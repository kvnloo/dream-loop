"""WebGPU / Three.js TSL Shader Craft static linter, PBR spec validator & limit planner.

Distilled from dgreenheck/webgpu-claude-skill into deterministic stdlib Python 3.12.

CLI protocol (VESL):
  python3 webgpu_tsl_craft.py <in_dir> <out_dir>
Reads <in_dir>/tsl_bundle.json and emits:
  - tsl_audit_report.json
  - material_uniform_manifest.json
  - webgpu_limits_plan.json
  - normalized_tsl_header.js
"""
from __future__ import annotations

import json
import math
import re
import sys
from pathlib import Path
from typing import Any

VALID_NODE_MATERIALS = {
    "MeshBasicNodeMaterial",
    "MeshStandardNodeMaterial",
    "MeshPhysicalNodeMaterial",
    "MeshPhongNodeMaterial",
    "MeshToonNodeMaterial",
    "MeshLambertNodeMaterial",
    "MeshNormalNodeMaterial",
    "MeshMatcapNodeMaterial",
    "PointsNodeMaterial",
    "LineBasicNodeMaterial",
    "LineDashedNodeMaterial",
    "SpriteNodeMaterial",
}

PHYSICAL_ONLY_PROPS = {
    "clearcoat",
    "clearcoatRoughness",
    "transmission",
    "thickness",
    "attenuationDistance",
    "attenuationColor",
    "iridescence",
    "iridescenceIOR",
    "iridescenceThickness",
    "sheen",
    "sheenRoughness",
    "sheenColor",
    "anisotropy",
    "anisotropyRotation",
    "ior",
    "dispersion",
}

PHYSICAL_NODE_PROPS_RE = re.compile(
    r"\.(clearcoatNode|clearcoatRoughnessNode|clearcoatNormalNode|transmissionNode|thicknessNode|"
    r"attenuationDistanceNode|attenuationColorNode|iridescenceNode|iridescenceIORNode|"
    r"iridescenceThicknessNode|sheenNode|sheenRoughnessNode|sheenColorNode|anisotropyNode|"
    r"anisotropyRotationNode|iorNode|dispersionNode)\s*="
)

TSL_TO_WGSL: dict[str, str] = {
    "float": "f32",
    "int": "i32",
    "uint": "u32",
    "bool": "bool",
    "vec2": "vec2<f32>",
    "vec3": "vec3<f32>",
    "vec4": "vec4<f32>",
    "color": "vec3<f32>",
    "mat3": "mat3x3<f32>",
    "mat4": "mat4x4<f32>",
}

# WGSL storage buffer alignment stride in bytes (vec3 aligns to 16 bytes in std430/WGSL)
WGSL_STRIDE_BYTES: dict[str, int] = {
    "float": 4,
    "int": 4,
    "uint": 4,
    "vec2": 8,
    "vec3": 16,
    "vec4": 16,
    "mat3": 48,
    "mat4": 64,
}

# WebGPU guaranteed minimum device limits
WEBGPU_DEFAULT_LIMITS: dict[str, int] = {
    "maxBufferSize": 256 * 1024 * 1024,                 # 256 MiB
    "maxStorageBufferBindingSize": 128 * 1024 * 1024,   # 128 MiB
    "maxStorageBuffersPerShaderStage": 8,
    "maxComputeWorkgroupSizeX": 128,
    "maxComputeWorkgroupSizeY": 128,
    "maxComputeWorkgroupSizeZ": 64,
    "maxComputeInvocationsPerWorkgroup": 128,
    "maxColorAttachments": 8,
}

VALID_UNIFORM_UPDATES = {"static", "manual", "onFrameUpdate", "onObjectUpdate", "onRenderUpdate"}
IDENT_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")


def _strip_js_comments(src: str) -> str:
    no_block = re.sub(r"/\*[\s\S]*?\*/", "", src)
    return re.sub(r"//[^\n]*", "", no_block)


def _extract_balanced_blocks(src: str, keyword: str) -> list[str]:
    """Extract callback bodies of TSL control-flow calls such as If(...) or Loop(...)."""
    blocks: list[str] = []
    pat = re.compile(rf"\b{keyword}\s*\(")
    for m in pat.finditer(src):
        idx = m.end() - 1
        depth = 0
        start = idx
        for pos in range(idx, len(src)):
            ch = src[pos]
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    blocks.append(src[start:pos + 1])
                    break
    return blocks


def lint_tsl_source(source_code: str) -> list[dict[str, Any]]:
    """Run deterministic WebGPU + TSL static idiom checks on JS/TS shader source."""
    findings: list[dict[str, Any]] = []
    if not source_code or not source_code.strip():
        return findings

    clean = _strip_js_comments(source_code)

    def add(code: str, severity: str, detail: str) -> None:
        findings.append({"scope": "tsl:source", "code": code, "severity": severity, "detail": detail})

    # 1. Wrong Three.js entry point for WebGPU / TSL
    uses_webgpu_api = bool(re.search(r"\b(WebGPURenderer|MeshStandardNodeMaterial|MeshPhysicalNodeMaterial|RenderPipeline)\b|from\s+['\"]three/tsl['\"]", clean))
    if uses_webgpu_api and re.search(r"from\s+['\"]three['\"]", clean):
        add("wrong_three_import", "error", "imports from 'three' instead of 'three/webgpu' while using WebGPU/TSL APIs")

    # 2. Missing await renderer.init() when WebGPURenderer is constructed
    if re.search(r"new\s+(?:THREE\.)?WebGPURenderer\s*\(", clean):
        if not re.search(r"await\s+[a-zA-Z_$][\w$]*\.init\s*\(", clean):
            add("missing_renderer_init", "error", "WebGPURenderer constructed without `await renderer.init()` before compute/render")

    # 3. Deprecated computeAsync() (r181+)
    if re.search(r"\.computeAsync\s*\(", clean):
        add("deprecated_compute_async", "error", "computeAsync() is deprecated since r181; await renderer.init() then call renderer.compute()")

    # 4. Deprecated PostProcessing (r183+ -> RenderPipeline)
    if re.search(r"\bnew\s+(?:THREE\.)?PostProcessing\s*\(", clean):
        add("deprecated_postprocessing", "error", "THREE.PostProcessing was renamed to THREE.RenderPipeline in r183")

    # 5. RenderPipeline configured but renderer.render() still called
    rp_match = re.search(r"(?:const|let|var)\s+([a-zA-Z_$][\w$]*)\s*=\s*new\s+(?:THREE\.)?RenderPipeline\s*\(", clean)
    if rp_match:
        rp_name = rp_match.group(1)
        if not re.search(rf"\b{re.escape(rp_name)}\.render\s*\(", clean):
            add("render_pipeline_not_invoked", "error", f"RenderPipeline '{rp_name}' created but {rp_name}.render() is never called")
        if re.search(r"\brenderer\.render\s*\(", clean):
            add("bypassed_render_pipeline", "error", "calls renderer.render() alongside RenderPipeline; call renderPipeline.render() instead")

    # 6. CRITICAL TSL bug: JS `let` scalar reassignment inside If() / Loop()
    let_vars = set(re.findall(r"\blet\s+([a-zA-Z_$][\w$]*)\s*=", clean))
    tovar_vars = set(re.findall(r"\b(?:const|let|var)\s+([a-zA-Z_$][\w$]*)\s*=[^\n;]*\.toVar\s*\(", clean))
    for kw in ("If", "Loop"):
        for blk in _extract_balanced_blocks(clean, kw):
            for v in sorted(let_vars):
                if v in tovar_vars:
                    continue
                # Matches `v = ...` (not `v ==`, not `v.x =`, not `v.assign(`)
                if re.search(rf"(?<![.\w$]){re.escape(v)}\s*=\s*(?!=)", blk):
                    add(
                        "js_var_reassignment_in_tsl_branch",
                        "error",
                        f"JS variable '{v}' reassigned inside {kw}() without .toVar()/.assign(); TSL silently ignores JS variable reassignment",
                    )

    # 7. Deprecated r178+ symbols
    if re.search(r"\bPI2\b", clean):
        add("deprecated_pi2", "error", "PI2 is deprecated since r178; import and use TWO_PI")
    if re.search(r"\btransformedNormalView\b", clean):
        add("deprecated_transformed_normal_view", "error", "transformedNormalView renamed to normalView in r178+")
    if re.search(r"\btransformedNormalWorld\b", clean):
        add("deprecated_transformed_normal_world", "error", "transformedNormalWorld renamed to normalWorld in r178+")

    # 8. Pre-r181 DOF options-object call
    if re.search(r"\bdof\s*\([^)]*,\s*[^)]*,\s*\{", clean):
        add("legacy_dof_options_object", "error", "r181+ dof() takes positional (colorNode, viewZNode, focusDistance, focalLength, bokehScale), not an options object")

    # 9. Blocking `await ...device.lost`
    if re.search(r"\bawait\b[^;\n]*\.lost\b", clean):
        add("blocking_await_device_lost", "error", "never `await device.lost` directly (blocks forever); attach `.lost.then(...)`")

    # 10. Device loss listener missing when WebGPURenderer is used
    if re.search(r"new\s+(?:THREE\.)?WebGPURenderer\s*\(", clean) and not re.search(r"\.lost\.then\s*\(", clean):
        add("missing_device_loss_handler", "warn", "WebGPURenderer lacks a `.backend.device.lost.then(...)` recovery listener")

    # 11. opacityNode assigned without transparent = true
    for m in re.finditer(r"([a-zA-Z_$][\w$]*)\.opacityNode\s*=", clean):
        mat_var = m.group(1)
        if not re.search(rf"\b{re.escape(mat_var)}\.transparent\s*=\s*true\b", clean) and not re.search(
            rf"{re.escape(mat_var)}\s*=\s*new\s+(?:THREE\.)?\w+NodeMaterial\s*\(\s*\{{[^}}]*transparent\s*:\s*true", clean
        ):
            add("opacity_without_transparent_flag", "error", f"{mat_var}.opacityNode set without {mat_var}.transparent = true")

    # 12. Physical-only node properties set on MeshStandardNodeMaterial
    std_mats = set(re.findall(r"(?:const|let|var)\s+([a-zA-Z_$][\w$]*)\s*=\s*new\s+(?:THREE\.)?MeshStandardNodeMaterial\b", clean))
    for mat_var in sorted(std_mats):
        for pm in re.finditer(rf"\b{re.escape(mat_var)}{PHYSICAL_NODE_PROPS_RE.pattern}", clean):
            add(
                "physical_node_on_standard_material",
                "error",
                f"{mat_var}.{pm.group(1)} requires MeshPhysicalNodeMaterial, not MeshStandardNodeMaterial",
            )

    # 13. Fn((a, b) => ...) missing array destructuring Fn(([a, b]) => ...)
    for m in re.finditer(r"\bFn\s*\(\s*\(([^)]+)\)\s*=>", clean):
        arg_str = m.group(1).strip()
        if "," in arg_str and not arg_str.startswith("[") and not arg_str.startswith("{"):
            add("fn_missing_param_destructure", "error", f"Fn(({arg_str}) => ...) must wrap positional params in array destructuring: Fn(([{arg_str}]) => ...)")

    # 14. Selective bloom check (warn if bloom on full output with no MRT)
    if re.search(r"\bbloom\s*\(", clean) and not re.search(r"\bmrt\s*\(", clean):
        add("non_selective_bloom", "warn", "bloom() applied without MRT emissive isolation; bright dielectrics may blow out")

    return findings


def validate_materials_and_uniforms(
    materials: list[dict[str, Any]], uniforms: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    norm_mats: list[dict[str, Any]] = []
    norm_uniforms: list[dict[str, Any]] = []

    for m in materials:
        mid = str(m.get("name", "material"))
        mcls = str(m.get("material_class", "MeshStandardNodeMaterial"))
        if mcls not in VALID_NODE_MATERIALS:
            findings.append({"scope": f"material:{mid}", "code": "invalid_node_material", "severity": "error", "detail": f"unknown TSL material class {mcls!r}"})

        rough = m.get("roughness")
        metal = m.get("metalness")
        ior = m.get("ior")
        trans = float(m.get("transmission", 0.0) or 0.0)
        opacity = float(m.get("opacity", 1.0) if m.get("opacity") is not None else 1.0)
        transparent = bool(m.get("transparent", False))

        if rough is not None:
            r = float(rough)
            if not (0.0 <= r <= 1.0):
                findings.append({"scope": f"material:{mid}", "code": "roughness_out_of_range", "severity": "error", "detail": f"roughness {r} outside [0, 1]"})
        if metal is not None:
            mt = float(metal)
            if not (0.0 <= mt <= 1.0):
                findings.append({"scope": f"material:{mid}", "code": "metalness_out_of_range", "severity": "error", "detail": f"metalness {mt} outside [0, 1]"})
            elif 0.15 < mt < 0.85 and not m.get("mixed_surface_mask"):
                findings.append({"scope": f"material:{mid}", "code": "ambiguous_mid_metalness", "severity": "warn", "detail": f"scalar metalness {mt} is neither dielectric (0) nor conductor (1) without a mask"})
        if ior is not None:
            iv = float(ior)
            if not (1.0 <= iv <= 2.5):
                findings.append({"scope": f"material:{mid}", "code": "ior_out_of_range", "severity": "error", "detail": f"IOR {iv} outside physical [1.0, 2.5]"})

        used_phys = [k for k in sorted(PHYSICAL_ONLY_PROPS) if m.get(k) is not None and float(m.get(k, 0) if isinstance(m.get(k), (int, float)) else 1) != 0]
        if used_phys and mcls != "MeshPhysicalNodeMaterial":
            findings.append({
                "scope": f"material:{mid}",
                "code": "physical_props_require_physical_material",
                "severity": "error",
                "detail": f"properties {used_phys} require MeshPhysicalNodeMaterial (got {mcls})",
            })

        if trans > 0.0:
            if metal is not None and float(metal) > 0.05:
                findings.append({"scope": f"material:{mid}", "code": "metallic_transmission_conflict", "severity": "error", "detail": f"transmission={trans} incompatible with metalness={metal}"})
            if m.get("thickness") is None or float(m.get("thickness", 0.0)) <= 0.0:
                findings.append({"scope": f"material:{mid}", "code": "transmission_missing_thickness", "severity": "warn", "detail": "transmissive material should specify positive thickness for refraction"})

        if opacity < 1.0 and not transparent:
            findings.append({"scope": f"material:{mid}", "code": "opacity_missing_transparent", "severity": "error", "detail": f"opacity={opacity} < 1.0 requires transparent=true"})

        base_rgb = m.get("base_color_linear")
        if isinstance(base_rgb, list) and len(base_rgb) == 3:
            if any(not (0.0 <= float(c) <= 1.0) for c in base_rgb):
                findings.append({"scope": f"material:{mid}", "code": "albedo_out_of_bounds", "severity": "error", "detail": f"base_color_linear {base_rgb} outside [0, 1]"})
            elif (metal is None or float(metal) < 0.5) and max(float(c) for c in base_rgb) > 0.92:
                findings.append({"scope": f"material:{mid}", "code": "dielectric_albedo_blowout_risk", "severity": "warn", "detail": f"dielectric linear albedo {base_rgb} > 0.92 risks white blowout"})

        norm_mats.append({
            "name": mid,
            "material_class": mcls,
            "roughness": float(rough) if rough is not None else 0.5,
            "metalness": float(metal) if metal is not None else 0.0,
            "transparent": transparent,
            "physical_features": used_phys,
        })

    seen_u: set[str] = set()
    for u in uniforms:
        uname = str(u.get("name", ""))
        utype = str(u.get("type", "float"))
        if not IDENT_RE.match(uname):
            findings.append({"scope": f"uniform:{uname}", "code": "invalid_uniform_name", "severity": "error", "detail": f"invalid identifier {uname!r}"})
        elif uname in seen_u:
            findings.append({"scope": f"uniform:{uname}", "code": "duplicate_uniform_name", "severity": "error", "detail": f"duplicate uniform {uname!r}"})
        seen_u.add(uname)

        if utype not in TSL_TO_WGSL:
            findings.append({"scope": f"uniform:{uname}", "code": "invalid_uniform_type", "severity": "error", "detail": f"unsupported TSL uniform type {utype!r}"})
        upd = str(u.get("update_mode", "manual"))
        if upd not in VALID_UNIFORM_UPDATES:
            findings.append({"scope": f"uniform:{uname}", "code": "invalid_update_mode", "severity": "error", "detail": f"invalid update_mode {upd!r}"})

        if utype in ("float", "int", "uint"):
            umin = float(u.get("min", 0.0))
            umax = float(u.get("max", 1.0))
            udef = float(u.get("default", umin))
            if not (math.isfinite(umin) and math.isfinite(umax) and math.isfinite(udef)):
                findings.append({"scope": f"uniform:{uname}", "code": "non_finite_uniform", "severity": "error", "detail": "uniform min/max/default must be finite"})
            elif umin > umax or not (umin <= udef <= umax):
                findings.append({"scope": f"uniform:{uname}", "code": "uniform_range_invalid", "severity": "error", "detail": f"default {udef} outside [{umin}, {umax}]"})

        norm_uniforms.append({
            "name": uname,
            "tsl_type": utype,
            "wgsl_type": TSL_TO_WGSL.get(utype, "unknown"),
            "default": u.get("default"),
            "min": u.get("min"),
            "max": u.get("max"),
            "update_mode": upd,
        })

    return findings, {
        "schema": "director.webgpu_tsl.manifest.v1",
        "materials": norm_mats,
        "uniforms": norm_uniforms,
    }


def validate_compute_limits(
    compute: dict[str, Any] | None, required_limits: dict[str, int] | None
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    req = {k: int(v) for k, v in (required_limits or {}).items()}
    effective = dict(WEBGPU_DEFAULT_LIMITS)
    effective.update(req)

    buffers_report: list[dict[str, Any]] = []
    total_bytes = 0
    max_single_bytes = 0
    storage_count = 0
    workgroup = [64]

    if compute:
        workgroup = [int(x) for x in (compute.get("workgroup_size") or [64])]
        invocations = 1
        for dim in workgroup:
            invocations *= max(dim, 1)
        if workgroup[0] > effective["maxComputeWorkgroupSizeX"]:
            findings.append({
                "scope": "compute:workgroup",
                "code": "workgroup_x_exceeds_limit",
                "severity": "error",
                "detail": f"workgroup X={workgroup[0]} > effective maxComputeWorkgroupSizeX={effective['maxComputeWorkgroupSizeX']}",
            })
        if invocations > effective["maxComputeInvocationsPerWorkgroup"]:
            findings.append({
                "scope": "compute:workgroup",
                "code": "workgroup_invocations_exceed_limit",
                "severity": "error",
                "detail": f"workgroup invocations={invocations} > effective limit {effective['maxComputeInvocationsPerWorkgroup']}",
            })

        for buf in compute.get("storage_buffers", []):
            bname = str(buf.get("name", "buf"))
            btype = str(buf.get("element_type", "float"))
            count = int(buf.get("count", 0))
            stride = WGSL_STRIDE_BYTES.get(btype)
            if stride is None:
                findings.append({"scope": f"compute:{bname}", "code": "unknown_buffer_type", "severity": "error", "detail": f"unknown storage buffer type {btype!r}"})
                continue
            nbytes = count * stride
            storage_count += 1
            total_bytes += nbytes
            max_single_bytes = max(max_single_bytes, nbytes)
            buffers_report.append({
                "name": bname,
                "element_type": btype,
                "wgsl_stride_bytes": stride,
                "count": count,
                "total_bytes": nbytes,
                "access": str(buf.get("access", "read_write")),
            })
            if nbytes > effective["maxStorageBufferBindingSize"]:
                findings.append({
                    "scope": f"compute:{bname}",
                    "code": "storage_binding_exceeds_limit",
                    "severity": "error",
                    "detail": f"buffer {bname} ({nbytes} B) exceeds effective maxStorageBufferBindingSize ({effective['maxStorageBufferBindingSize']} B); request higher requiredLimits",
                })
            if nbytes > effective["maxBufferSize"]:
                findings.append({
                    "scope": f"compute:{bname}",
                    "code": "buffer_exceeds_max_buffer_size",
                    "severity": "error",
                    "detail": f"buffer {bname} ({nbytes} B) exceeds effective maxBufferSize ({effective['maxBufferSize']} B)",
                })

        if storage_count > effective["maxStorageBuffersPerShaderStage"]:
            findings.append({
                "scope": "compute:buffers",
                "code": "too_many_storage_buffers",
                "severity": "error",
                "detail": f"{storage_count} storage buffers exceed effective maxStorageBuffersPerShaderStage ({effective['maxStorageBuffersPerShaderStage']})",
            })

    return findings, {
        "schema": "director.webgpu_limits_plan.v1",
        "workgroup_size": workgroup,
        "storage_buffer_count": storage_count,
        "total_storage_bytes": total_bytes,
        "max_single_buffer_bytes": max_single_bytes,
        "default_limits": WEBGPU_DEFAULT_LIMITS,
        "requested_limits": req,
        "effective_limits": effective,
        "buffers": buffers_report,
    }


def _render_tsl_header(manifest: dict[str, Any], limits_plan: dict[str, Any]) -> str:
    lines = [
        "// Auto-generated by threejs.shader.webgpu_tsl_craft (deterministic TSL header)",
        "import * as THREE from 'three/webgpu';",
        "import { color, float, int, uint, vec2, vec3, vec4, uniform, Fn, select } from 'three/tsl';",
        "",
        "export function createValidatedWebGPUUniforms() {",
        "  return {",
    ]
    for u in manifest["uniforms"]:
        val = u["default"]
        ut = u["tsl_type"]
        if ut == "color" and isinstance(val, str):
            expr = f"uniform(new THREE.Color('{val}'))"
        elif ut == "vec2" and isinstance(val, list):
            expr = f"uniform(new THREE.Vector2({val[0]}, {val[1]}))"
        elif ut == "vec3" and isinstance(val, list):
            expr = f"uniform(new THREE.Vector3({val[0]}, {val[1]}, {val[2]}))"
        elif ut == "vec4" and isinstance(val, list):
            expr = f"uniform(new THREE.Vector4({val[0]}, {val[1]}, {val[2]}, {val[3]}))"
        else:
            expr = f"uniform({json.dumps(val)})"
        lines.append(f"    {u['name']}: {expr}, // {u['wgsl_type']} ({u['update_mode']})")
    lines.append("  };")
    lines.append("}")
    lines.append("")
    lines.append("export const REQUIRED_WEBGPU_LIMITS = " + json.dumps(limits_plan["requested_limits"], sort_keys=True) + ";")
    return "\n".join(lines) + "\n"


def validate_tsl_bundle(bundle: dict[str, Any]) -> dict[str, Any]:
    src = str(bundle.get("source_code", ""))
    materials = bundle.get("materials") or []
    uniforms = bundle.get("uniforms") or []
    compute = bundle.get("compute")
    required_limits = bundle.get("required_limits")

    findings: list[dict[str, Any]] = []
    findings.extend(lint_tsl_source(src))
    m_findings, manifest = validate_materials_and_uniforms(materials, uniforms)
    findings.extend(m_findings)
    l_findings, limits_plan = validate_compute_limits(compute, required_limits)
    findings.extend(l_findings)

    errors = [f for f in findings if f["severity"] == "error"]
    warnings = [f for f in findings if f["severity"] == "warn"]
    header_js = _render_tsl_header(manifest, limits_plan)

    return {
        "report": {
            "schema": "director.webgpu_tsl.audit.v1",
            "ok": len(errors) == 0,
            "error_count": len(errors),
            "warning_count": len(warnings),
            "material_count": len(manifest["materials"]),
            "uniform_count": len(manifest["uniforms"]),
            "storage_buffer_count": limits_plan["storage_buffer_count"],
            "findings": findings,
        },
        "manifest": manifest,
        "limits_plan": limits_plan,
        "header_js": header_js,
    }


def run_webgpu_tsl_craft(in_dir: Path, out_dir: Path) -> dict[str, Any]:
    bundle_path = Path(in_dir) / "tsl_bundle.json"
    bundle = json.loads(bundle_path.read_text(encoding="utf-8"))
    res = validate_tsl_bundle(bundle)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "tsl_audit_report.json").write_text(json.dumps(res["report"], indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (out / "material_uniform_manifest.json").write_text(json.dumps(res["manifest"], indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (out / "webgpu_limits_plan.json").write_text(json.dumps(res["limits_plan"], indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (out / "normalized_tsl_header.js").write_text(res["header_js"], encoding="utf-8")
    return res["report"]


def main() -> None:
    if len(sys.argv) < 3:
        raise SystemExit("usage: webgpu_tsl_craft.py <in_dir> <out_dir>")
    rep = run_webgpu_tsl_craft(Path(sys.argv[1]), Path(sys.argv[2]))
    print(json.dumps({"ok": rep["ok"], "errors": rep["error_count"], "warnings": rep["warning_count"]}, sort_keys=True))
    raise SystemExit(0 if rep["ok"] else 2)


if __name__ == "__main__":
    main()

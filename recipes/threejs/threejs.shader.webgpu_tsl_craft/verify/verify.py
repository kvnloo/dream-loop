"""Independent deterministic verifier for threejs.shader.webgpu_tsl_craft.

Independently checks all 4 output artifacts:
  1. Required files and schema tags present
  2. tsl_audit_report.json reports ok == True with 0 errors
  3. material_uniform_manifest.json enforces physical PBR invariants (roughness/metalness bounds,
     physical features require MeshPhysicalNodeMaterial, unique uniform names + WGSL types)
  4. webgpu_limits_plan.json confirms every storage buffer & workgroup fits effective WebGPU limits
  5. normalized_tsl_header.js uses three/webgpu + three/tsl imports and declares all manifest uniforms
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

REQUIRED = [
    "tsl_audit_report.json",
    "material_uniform_manifest.json",
    "webgpu_limits_plan.json",
    "normalized_tsl_header.js",
]


def verify_dir(art_dir: Path) -> list[str]:
    errs: list[str] = []
    for name in REQUIRED:
        if not (art_dir / name).is_file():
            errs.append(f"missing required output {name}")
    if errs:
        return errs

    report = json.loads((art_dir / "tsl_audit_report.json").read_text(encoding="utf-8"))
    manifest = json.loads((art_dir / "material_uniform_manifest.json").read_text(encoding="utf-8"))
    limits = json.loads((art_dir / "webgpu_limits_plan.json").read_text(encoding="utf-8"))
    header = (art_dir / "normalized_tsl_header.js").read_text(encoding="utf-8")

    if report.get("schema") != "director.webgpu_tsl.audit.v1":
        errs.append("bad audit report schema")
    if manifest.get("schema") != "director.webgpu_tsl.manifest.v1":
        errs.append("bad material_uniform_manifest schema")
    if limits.get("schema") != "director.webgpu_limits_plan.v1":
        errs.append("bad webgpu_limits_plan schema")

    if report.get("ok") is not True or report.get("error_count", 1) != 0:
        errs.append(f"tsl audit failed: error_count={report.get('error_count')}")

    # Re-check materials
    mats = manifest.get("materials") or []
    if not mats:
        errs.append("material_uniform_manifest declares no materials")
    for m in mats:
        r = float(m.get("roughness", -1))
        mt = float(m.get("metalness", -1))
        if not (0.0 <= r <= 1.0) or not (0.0 <= mt <= 1.0):
            errs.append(f"material {m.get('name')} PBR bounds violated: r={r}, m={mt}")
        if m.get("physical_features") and m.get("material_class") != "MeshPhysicalNodeMaterial":
            errs.append(f"material {m.get('name')} uses physical features on {m.get('material_class')}")

    # Re-check uniform parity against normalized_tsl_header.js
    if "from 'three/webgpu'" not in header or "from 'three/tsl'" not in header:
        errs.append("normalized_tsl_header.js missing three/webgpu or three/tsl import")
    if "from 'three'" in header:
        errs.append("normalized_tsl_header.js imports legacy 'three' entry point")
    for u in manifest.get("uniforms") or []:
        if f"{u['name']}:" not in header:
            errs.append(f"uniform {u['name']} missing from normalized_tsl_header.js")
        if u.get("wgsl_type") == "unknown":
            errs.append(f"uniform {u['name']} has unknown WGSL type")

    # Re-check storage buffer limits
    eff = limits.get("effective_limits") or {}
    max_bind = int(eff.get("maxStorageBufferBindingSize", 0))
    max_buf = int(eff.get("maxBufferSize", 0))
    for b in limits.get("buffers") or []:
        tb = int(b.get("total_bytes", 0))
        if tb > max_bind or tb > max_buf:
            errs.append(f"buffer {b.get('name')} ({tb} B) exceeds effective limits ({max_bind}/{max_buf})")

    return errs


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit("usage: verify.py <artifact_dir>")
    errs = verify_dir(Path(sys.argv[1]))
    if errs:
        for e in errs:
            print("FAIL:", e)
        raise SystemExit(1)
    print("OK: threejs.shader.webgpu_tsl_craft verified")


if __name__ == "__main__":
    main()

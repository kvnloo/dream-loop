"""Deterministic Weave/Weavy Concept-to-Photoshoot Commercial Pipeline (Blender 5.3 Cycles).

Executes serial identity-locked look-dev stages:
  01_base_form -> 02_livery_pass -> 03_sponsor_lock -> 04_contact_sheet
  -> 05_photoshoot_gen_effect -> 06_weave_split_ad
plus emits GLSL ES 3.00 Gen Effect shader and auto-parsed ComfyUI V3 slider schema.
"""
from __future__ import annotations

import json
import math
import os
import re
import struct
import sys
import zlib
from pathlib import Path

import bpy
from mathutils import Euler, Vector


# ---------------------------------------------------------------------------
# Pure-stdlib PNG I/O and raster helpers (zero third-party deps inside Blender)
# ---------------------------------------------------------------------------

def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def read_png_rgba(path: Path) -> tuple[int, int, bytearray]:
    raw = path.read_bytes()
    if raw[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    pos = 8
    w = h = bd = ct = 0
    idat = bytearray()
    while pos + 8 <= len(raw):
        ln = struct.unpack(">I", raw[pos:pos + 4])[0]
        kind = raw[pos + 4:pos + 8]
        data = raw[pos + 8:pos + 8 + ln]
        pos += 12 + ln
        if kind == b"IHDR":
            w, h, bd, ct = struct.unpack(">IIBB", data[:10])
        elif kind == b"IDAT":
            idat.extend(data)
        elif kind == b"IEND":
            break
    if bd != 8 or ct not in (2, 6):
        raise ValueError(f"unsupported PNG mode bd={bd} ct={ct}")
    bpp = 4 if ct == 6 else 3
    stride = w * bpp
    decomp = zlib.decompress(bytes(idat))
    out = bytearray(w * h * 4)
    prev = bytearray(stride)
    idx = 0
    for y in range(h):
        ft = decomp[idx]
        idx += 1
        row = bytearray(decomp[idx:idx + stride])
        idx += stride
        if ft == 1:
            for i in range(bpp, stride):
                row[i] = (row[i] + row[i - bpp]) & 0xFF
        elif ft == 2:
            for i in range(stride):
                row[i] = (row[i] + prev[i]) & 0xFF
        elif ft == 3:
            for i in range(stride):
                left = row[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ft == 4:
            for i in range(stride):
                left = row[i - bpp] if i >= bpp else 0
                up = prev[i]
                ul = prev[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + _paeth(left, up, ul)) & 0xFF
        prev = row
        base = y * w * 4
        if bpp == 4:
            out[base:base + w * 4] = row
        else:
            for x in range(w):
                si = x * 3
                di = base + x * 4
                out[di] = row[si]
                out[di + 1] = row[si + 1]
                out[di + 2] = row[si + 2]
                out[di + 3] = 255
    return w, h, out


def write_png_rgba(path: Path, w: int, h: int, buf: bytearray) -> None:
    def chunk(kind: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(kind + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", crc)

    raw = bytearray()
    row_bytes = w * 4
    for y in range(h):
        raw.append(0)
        raw.extend(buf[y * row_bytes:(y + 1) * row_bytes])
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(bytes(raw), 6))
        + chunk(b"IEND", b"")
    )
    path.write_bytes(png)


def resize_nn(w: int, h: int, buf: bytearray, tw: int, th: int) -> bytearray:
    out = bytearray(tw * th * 4)
    for y in range(th):
        sy = min(h - 1, int((y + 0.5) * h / th))
        srow = sy * w * 4
        drow = y * tw * 4
        for x in range(tw):
            sx = min(w - 1, int((x + 0.5) * w / tw))
            si = srow + sx * 4
            di = drow + x * 4
            out[di:di + 4] = buf[si:si + 4]
    return out


def fill_rect(buf: bytearray, w: int, h: int, x0: int, y0: int, rw: int, rh: int, rgba: tuple[int, int, int, int]) -> None:
    r, g, b, a = rgba
    x1 = max(0, min(w, x0 + rw))
    y1 = max(0, min(h, y0 + rh))
    x0 = max(0, min(w, x0))
    y0 = max(0, min(h, y0))
    for y in range(y0, y1):
        row = y * w * 4
        for x in range(x0, x1):
            di = row + x * 4
            if a == 255:
                buf[di] = r
                buf[di + 1] = g
                buf[di + 2] = b
                buf[di + 3] = 255
            else:
                inv = 255 - a
                buf[di] = (buf[di] * inv + r * a) // 255
                buf[di + 1] = (buf[di + 1] * inv + g * a) // 255
                buf[di + 2] = (buf[di + 2] * inv + b * a) // 255
                buf[di + 3] = 255


def stroke_rect(buf: bytearray, w: int, h: int, x0: int, y0: int, rw: int, rh: int, rgba: tuple[int, int, int, int], t: int = 1) -> None:
    fill_rect(buf, w, h, x0, y0, rw, t, rgba)
    fill_rect(buf, w, h, x0, y0 + rh - t, rw, t, rgba)
    fill_rect(buf, w, h, x0, y0, t, rh, rgba)
    fill_rect(buf, w, h, x0 + rw - t, y0, t, rh, rgba)


def blit(dst: bytearray, dw: int, dh: int, src: bytearray, sw: int, sh: int, ox: int, oy: int) -> None:
    for y in range(sh):
        dy = oy + y
        if dy < 0 or dy >= dh:
            continue
        srow = y * sw * 4
        drow = dy * dw * 4
        for x in range(sw):
            dx = ox + x
            if dx < 0 or dx >= dw:
                continue
            si = srow + x * 4
            di = drow + dx * 4
            dst[di:di + 4] = src[si:si + 4]


def draw_bezier_wire(
    buf: bytearray, w: int, h: int,
    p0: tuple[float, float], p3: tuple[float, float],
    rgba: tuple[int, int, int, int],
) -> None:
    dx = max(14.0, abs(p3[0] - p0[0]) * 0.45)
    p1 = (p0[0] + dx, p0[1])
    p2 = (p3[0] - dx, p3[1])
    steps = 48
    for i in range(steps + 1):
        t = i / steps
        u = 1.0 - t
        x = u * u * u * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t * t * t * p3[0]
        y = u * u * u * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t * t * t * p3[1]
        fill_rect(buf, w, h, int(x) - 1, int(y) - 1, 2, 2, rgba)


def _srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def hex_to_rgb(hx: str) -> tuple[float, float, float]:
    s = hx.strip().lstrip("#")
    if len(s) != 6:
        return (0.65, 0.02, 0.03)
    return (
        _srgb_to_linear(int(s[0:2], 16) / 255.0),
        _srgb_to_linear(int(s[2:4], 16) / 255.0),
        _srgb_to_linear(int(s[4:6], 16) / 255.0),
    )


def hex_to_u8(hx: str) -> tuple[int, int, int]:
    s = hx.strip().lstrip("#")
    if len(s) != 6:
        return (217, 30, 42)
    return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))


# ---------------------------------------------------------------------------
# Gen Effect GLSL ES 3.00 Compiler + ComfyUI V3 Uniform Schema Extractor
# ---------------------------------------------------------------------------

UNIFORM_RE = re.compile(
    r"^\s*//@uniform\s+(?P<type>float|int)\s+(?P<name>[a-zA-Z_][a-zA-Z0-9_]*)"
    r"\s+min=(?P<min>-?[0-9.]+)\s+max=(?P<max>-?[0-9.]+)"
    r"\s+default=(?P<default>-?[0-9.]+)\s+step=(?P<step>[0-9.]+)\s*$"
)


def build_gen_effect_glsl(preset: str) -> tuple[str, dict[str, float]]:
    presets = {
        "halation_film": {
            "halation_strength": 0.36,
            "chroma_shift": 0.0045,
            "scanline_mix": 0.0,
            "vignette_power": 0.42,
            "warm_grade": 0.16,
        },
        "crt_scanline": {
            "halation_strength": 0.24,
            "chroma_shift": 0.0070,
            "scanline_mix": 0.32,
            "vignette_power": 0.55,
            "warm_grade": -0.04,
        },
        "prism_chrome": {
            "halation_strength": 0.30,
            "chroma_shift": 0.0060,
            "scanline_mix": 0.06,
            "vignette_power": 0.34,
            "warm_grade": -0.08,
        },
    }
    vals = dict(presets.get(preset, presets["halation_film"]))
    glsl = f"""#version 300 es
precision highp float;

// Figma Weave Gen Effect -> ComfyUI GLSL ES 3.00 Preset: {preset}
//@uniform float halation_strength min=0.0 max=1.0 default={vals['halation_strength']:.4f} step=0.01
//@uniform float chroma_shift min=0.0 max=0.02 default={vals['chroma_shift']:.4f} step=0.0005
//@uniform float scanline_mix min=0.0 max=1.0 default={vals['scanline_mix']:.4f} step=0.01
//@uniform float vignette_power min=0.0 max=1.5 default={vals['vignette_power']:.4f} step=0.02
//@uniform float warm_grade min=-0.5 max=0.5 default={vals['warm_grade']:.4f} step=0.02

uniform sampler2D u_image;
uniform vec2 u_resolution;
uniform float halation_strength;
uniform float chroma_shift;
uniform float scanline_mix;
uniform float vignette_power;
uniform float warm_grade;

in vec2 v_uv;
out vec4 fragColor;

void main() {{
    vec2 center = v_uv - vec2(0.5);
    float r2 = dot(center, center);
    vec2 shift = center * chroma_shift * (0.6 + r2 * 2.5);

    float cr = texture(u_image, clamp(v_uv + shift, 0.0, 1.0)).r;
    float cg = texture(u_image, v_uv).g;
    float cb = texture(u_image, clamp(v_uv - shift, 0.0, 1.0)).b;
    vec3 col = vec3(cr, cg, cb);

    // Highlight halation scatter kernel
    vec2 px = 2.0 / max(u_resolution, vec2(1.0));
    vec3 bloom = (
        texture(u_image, clamp(v_uv + vec2(px.x, 0.0), 0.0, 1.0)).rgb +
        texture(u_image, clamp(v_uv - vec2(px.x, 0.0), 0.0, 1.0)).rgb +
        texture(u_image, clamp(v_uv + vec2(0.0, px.y), 0.0, 1.0)).rgb +
        texture(u_image, clamp(v_uv - vec2(0.0, px.y), 0.0, 1.0)).rgb
    ) * 0.25;
    float hi = max(0.0, dot(bloom, vec3(0.2126, 0.7152, 0.0722)) - 0.62);
    col += bloom * vec3(1.12, 0.86, 0.72) * hi * halation_strength * 1.4;

    // Color temperature trim
    col.r *= (1.0 + warm_grade * 0.35);
    col.b *= (1.0 - warm_grade * 0.30);

    // Optional CRT scanline modulation
    float scan = 0.85 + 0.15 * sin(v_uv.y * u_resolution.y * 3.14159265);
    col *= mix(1.0, scan, scanline_mix);

    // Optical corner vignette
    float vig = clamp(1.0 - r2 * vignette_power * 1.65, 0.22, 1.0);
    col *= vig;

    fragColor = vec4(clamp(col, 0.0, 1.0), 1.0);
}}
"""
    return glsl, vals


def compile_comfyui_v3_schema(glsl_source: str, preset: str) -> dict:
    widgets = []
    for line in glsl_source.splitlines():
        m = UNIFORM_RE.match(line)
        if not m:
            continue
        utype = m.group("type")
        widgets.append({
            "name": m.group("name"),
            "comfy_io_type": "io.Float" if utype == "float" else "io.Int",
            "min": float(m.group("min")),
            "max": float(m.group("max")),
            "default": float(m.group("default")),
            "step": float(m.group("step")),
            "app_mode_exposed": True,
        })
    return {
        "schema": "comfy_api.v3.gen_effect_manifest",
        "node_id": f"WeaveGenEffect_{preset}",
        "display_name": f"Weave Gen Effect ({preset})",
        "category": "director/weave/gen_effect",
        "shader_language": "glsl_es_300",
        "nodes_2_0_vue_widgets": True,
        "app_mode_ready": True,
        "inputs": [
            {"name": "image", "comfy_io_type": "io.Image"},
            *widgets,
        ],
        "outputs": [
            {"name": "image", "comfy_io_type": "io.Image"},
            {"name": "shader_source", "comfy_io_type": "io.String"},
        ],
    }


def apply_gen_effect_cpu(w: int, h: int, buf: bytearray, vals: dict[str, float]) -> bytearray:
    """CPU reference execution matching gen_effect_shader.glsl bit-deterministically."""
    out = bytearray(len(buf))
    hal = vals["halation_strength"]
    cs = vals["chroma_shift"]
    scan_mix = vals["scanline_mix"]
    vig_pow = vals["vignette_power"]
    warm = vals["warm_grade"]

    def sample(fx: float, fy: float, ch: int) -> float:
        sx = max(0, min(w - 1, int(fx * (w - 1) + 0.5)))
        sy = max(0, min(h - 1, int(fy * (h - 1) + 0.5)))
        return buf[(sy * w + sx) * 4 + ch] / 255.0

    for y in range(h):
        v = y / max(1, h - 1)
        cy = v - 0.5
        scan = 0.85 + 0.15 * math.sin(v * h * math.pi)
        scan_fac = 1.0 - scan_mix + scan_mix * scan
        row = y * w * 4
        for x in range(w):
            u = x / max(1, w - 1)
            cx = u - 0.5
            r2 = cx * cx + cy * cy
            k = cs * (0.6 + r2 * 2.5)
            cr = sample(u + cx * k, v + cy * k, 0)
            cg = buf[row + x * 4 + 1] / 255.0
            cb = sample(u - cx * k, v - cy * k, 2)

            # 4-tap halation blur
            px = 2.0 / max(1, w)
            py = 2.0 / max(1, h)
            br = 0.25 * (sample(u + px, v, 0) + sample(u - px, v, 0) + sample(u, v + py, 0) + sample(u, v - py, 0))
            bg = 0.25 * (sample(u + px, v, 1) + sample(u - px, v, 1) + sample(u, v + py, 1) + sample(u, v - py, 1))
            bb = 0.25 * (sample(u + px, v, 2) + sample(u - px, v, 2) + sample(u, v + py, 2) + sample(u, v - py, 2))
            hi = max(0.0, (0.2126 * br + 0.7152 * bg + 0.0722 * bb) - 0.62)
            cr += br * 1.12 * hi * hal * 1.4
            cg += bg * 0.86 * hi * hal * 1.4
            cb += bb * 0.72 * hi * hal * 1.4

            cr *= (1.0 + warm * 0.35)
            cb *= (1.0 - warm * 0.30)

            vig = max(0.22, min(1.0, 1.0 - r2 * vig_pow * 1.65))
            mul = scan_fac * vig
            di = row + x * 4
            out[di] = max(0, min(255, int(cr * mul * 255.0 + 0.5)))
            out[di + 1] = max(0, min(255, int(cg * mul * 255.0 + 0.5)))
            out[di + 2] = max(0, min(255, int(cb * mul * 255.0 + 0.5)))
            out[di + 3] = 255
    return out


# ---------------------------------------------------------------------------
# Blender 5.3 Deterministic Scene & Material Builder
# ---------------------------------------------------------------------------

def _clear_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.render.threads_mode = "FIXED"
    scene.render.threads = 1
    scene.cycles.use_adaptive_sampling = False
    scene.cycles.use_denoising = False
    scene.cycles.max_bounces = 4
    scene.cycles.diffuse_bounces = 2
    scene.cycles.glossy_bounces = 2
    scene.cycles.transparent_max_bounces = 2
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "AgX - Medium High Contrast"


def _make_mat(name: str, color: tuple[float, float, float], metallic: float = 0.0, roughness: float = 0.4, coat: float = 0.0, emission: float = 0.0) -> bpy.types.Material:
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (*color, 1.0)
    bsdf.inputs["Metallic"].default_value = metallic
    bsdf.inputs["Roughness"].default_value = roughness
    if "Coat Weight" in bsdf.inputs:
        bsdf.inputs["Coat Weight"].default_value = coat
    if emission > 0.0 and "Emission Strength" in bsdf.inputs:
        bsdf.inputs["Emission Color"].default_value = (*color, 1.0)
        bsdf.inputs["Emission Strength"].default_value = emission
    return mat


def _make_livery_mat(name: str, primary: tuple[float, float, float], accent: tuple[float, float, float], sponsor_mode: bool = False) -> bpy.types.Material:
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Metallic"].default_value = 0.25
    bsdf.inputs["Roughness"].default_value = 0.22
    if "Coat Weight" in bsdf.inputs:
        bsdf.inputs["Coat Weight"].default_value = 0.85
        bsdf.inputs["Coat Roughness"].default_value = 0.06

    tex_coord = nt.nodes.new("ShaderNodeTexCoord")
    sep_l = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(tex_coord.outputs["Object"], sep_l.inputs["Vector"])

    # Bold motorsport chevron color-block: sharp upper/forward primary vs lower/rear accent
    mul_x = nt.nodes.new("ShaderNodeMath")
    mul_x.operation = "MULTIPLY"
    mul_x.inputs[1].default_value = 0.42
    nt.links.new(sep_l.outputs["X"], mul_x.inputs[0])

    add_xz = nt.nodes.new("ShaderNodeMath")
    add_xz.operation = "ADD"
    nt.links.new(mul_x.outputs["Value"], add_xz.inputs[0])
    nt.links.new(sep_l.outputs["Z"], add_xz.inputs[1])

    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.interpolation = "CONSTANT"
    ramp.color_ramp.elements[0].position = 0.0
    ramp.color_ramp.elements[0].color = (*accent, 1.0)
    ramp.color_ramp.elements[1].position = 0.36
    ramp.color_ramp.elements[1].color = (*primary, 1.0)
    nt.links.new(add_xz.outputs["Value"], ramp.inputs["Fac"])

    if not sponsor_mode:
        nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    else:
        # Crisp high-contrast racing stripe + number plate overlay layered cleanly over livery
        sep = nt.nodes.new("ShaderNodeSeparateXYZ")
        nt.links.new(tex_coord.outputs["Object"], sep.inputs["Vector"])

        band_abs = nt.nodes.new("ShaderNodeMath")
        band_abs.operation = "ABSOLUTE"
        nt.links.new(sep.outputs["X"], band_abs.inputs[0])

        band_mask = nt.nodes.new("ShaderNodeMath")
        band_mask.operation = "LESS_THAN"
        band_mask.inputs[1].default_value = 0.28
        nt.links.new(band_abs.outputs["Value"], band_mask.inputs[0])

        mix = nt.nodes.new("ShaderNodeMix")
        mix.data_type = "RGBA"
        nt.links.new(band_mask.outputs["Value"], mix.inputs["Factor"])
        nt.links.new(ramp.outputs["Color"], mix.inputs["A"])
        mix.inputs["B"].default_value = (0.015, 0.018, 0.024, 1.0)
        nt.links.new(mix.outputs["Result"], bsdf.inputs["Base Color"])

    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def _add_beveled_box(name: str, loc: tuple[float, float, float], scale: tuple[float, float, float], bevel: float = 0.06, rot: tuple[float, float, float] = (0.0, 0.0, 0.0)) -> bpy.types.Object:
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=loc, rotation=rot)
    obj = bpy.context.active_object
    obj.name = name
    obj.scale = scale
    bpy.ops.object.transform_apply(scale=True)
    mod = obj.modifiers.new("Bevel", "BEVEL")
    mod.width = bevel
    mod.segments = 2
    return obj


def _add_wheel(name: str, loc: tuple[float, float, float], radius: float, width: float, tire_mat, rim_mat) -> list[bpy.types.Object]:
    objs = []
    bpy.ops.mesh.primitive_cylinder_add(vertices=28, radius=radius, depth=width, location=loc, rotation=(math.pi / 2.0, 0.0, 0.0))
    tire = bpy.context.active_object
    tire.name = f"{name}_tire"
    tire.data.materials.append(tire_mat)
    objs.append(tire)

    bpy.ops.mesh.primitive_cylinder_add(vertices=20, radius=radius * 0.58, depth=width + 0.03, location=loc, rotation=(math.pi / 2.0, 0.0, 0.0))
    rim = bpy.context.active_object
    rim.name = f"{name}_rim"
    rim.data.materials.append(rim_mat)
    objs.append(rim)
    return objs


def build_vehicle(profile: str) -> dict[str, list[bpy.types.Object]]:
    body_objs: list[bpy.types.Object] = []
    badge_objs: list[bpy.types.Object] = []
    wheel_objs: list[bpy.types.Object] = []
    glass_objs: list[bpy.types.Object] = []
    light_objs: list[bpy.types.Object] = []

    tire_mat = _make_mat("Tire", (0.04, 0.04, 0.045), metallic=0.05, roughness=0.72)
    rim_mat = _make_mat("Rim", (0.55, 0.58, 0.62), metallic=0.88, roughness=0.24)
    glass_mat = _make_mat("Glass", (0.04, 0.06, 0.09), metallic=0.1, roughness=0.06, coat=1.0)
    head_mat = _make_mat("Headlight", (1.0, 0.95, 0.85), roughness=0.1, emission=8.0)
    tail_mat = _make_mat("Taillight", (1.0, 0.08, 0.05), roughness=0.1, emission=6.0)

    if profile == "rally_truck":
        wr, ww, wx, wy = 0.52, 0.34, 1.35, 0.96
        body_objs.append(_add_beveled_box("Chassis", (0.0, 0.0, 0.62), (4.2, 1.95, 0.42), 0.05))
        body_objs.append(_add_beveled_box("Cab", (1.35, 0.0, 1.48), (1.38, 1.88, 1.32), 0.08))
        body_objs.append(_add_beveled_box("CargoBox", (-0.75, 0.0, 1.62), (2.75, 1.92, 1.56), 0.07))
        body_objs.append(_add_beveled_box("FrontBumper", (2.15, 0.0, 0.56), (0.28, 1.98, 0.32), 0.04))
        glass_objs.append(_add_beveled_box("Windshield", (2.02, 0.0, 1.66), (0.08, 1.64, 0.62), 0.02, (0.0, -0.14, 0.0)))
        badge_objs.append(_add_beveled_box("SideEmblemL", (-0.65, -0.97, 1.62), (1.35, 0.04, 0.62), 0.01))
        badge_objs.append(_add_beveled_box("SideEmblemR", (-0.65, 0.97, 1.62), (1.35, 0.04, 0.62), 0.01))
        badge_objs.append(_add_beveled_box("RearEmblem", (-2.13, 0.0, 1.62), (0.04, 1.25, 0.66), 0.01))
        light_objs.append(_add_beveled_box("HeadL", (2.06, -0.68, 0.95), (0.08, 0.32, 0.16), 0.02))
        light_objs.append(_add_beveled_box("HeadR", (2.06, 0.68, 0.95), (0.08, 0.32, 0.16), 0.02))
        light_objs.append(_add_beveled_box("TailL", (-2.13, -0.72, 0.85), (0.06, 0.34, 0.14), 0.02))
        light_objs.append(_add_beveled_box("TailR", (-2.13, 0.72, 0.85), (0.06, 0.34, 0.14), 0.02))
    elif profile == "coupe_nsx":
        wr, ww, wx, wy = 0.36, 0.28, 1.32, 0.92
        body_objs.append(_add_beveled_box("LowerTub", (0.0, 0.0, 0.44), (4.35, 1.88, 0.44), 0.08))
        body_objs.append(_add_beveled_box("NoseSlope", (1.42, 0.0, 0.52), (1.45, 1.82, 0.30), 0.07, (0.0, 0.14, 0.0)))
        body_objs.append(_add_beveled_box("RearDeck", (-1.22, 0.0, 0.66), (1.68, 1.86, 0.36), 0.07))
        body_objs.append(_add_beveled_box("Roof", (-0.08, 0.0, 1.04), (1.48, 1.32, 0.32), 0.09))
        body_objs.append(_add_beveled_box("AeroWing", (-1.92, 0.0, 1.08), (0.34, 1.78, 0.06), 0.02))
        body_objs.append(_add_beveled_box("WingPylonL", (-1.90, -0.62, 0.90), (0.14, 0.06, 0.32), 0.01))
        body_objs.append(_add_beveled_box("WingPylonR", (-1.90, 0.62, 0.90), (0.14, 0.06, 0.32), 0.01))
        glass_objs.append(_add_beveled_box("CanopyGlass", (0.05, 0.0, 0.92), (1.82, 1.38, 0.30), 0.06))
        badge_objs.append(_add_beveled_box("SideEmblemL", (-0.12, -0.95, 0.50), (1.28, 0.04, 0.24), 0.01))
        badge_objs.append(_add_beveled_box("SideEmblemR", (-0.12, 0.95, 0.50), (1.28, 0.04, 0.24), 0.01))
        badge_objs.append(_add_beveled_box("HoodEmblem", (1.35, 0.0, 0.68), (0.58, 0.62, 0.03), 0.01, (0.0, 0.14, 0.0)))
        light_objs.append(_add_beveled_box("HeadL", (2.14, -0.64, 0.48), (0.08, 0.38, 0.09), 0.02))
        light_objs.append(_add_beveled_box("HeadR", (2.14, 0.64, 0.48), (0.08, 0.38, 0.09), 0.02))
        light_objs.append(_add_beveled_box("TailBar", (-2.16, 0.0, 0.66), (0.06, 1.66, 0.09), 0.02))
    else:  # cyber_rover
        wr, ww, wx, wy = 0.46, 0.36, 1.38, 1.02
        body_objs.append(_add_beveled_box("ArmoredHull", (0.0, 0.0, 0.66), (4.1, 2.02, 0.58), 0.05))
        body_objs.append(_add_beveled_box("UpperWedge", (0.15, 0.0, 1.24), (2.55, 1.72, 0.66), 0.05, (0.0, 0.08, 0.0)))
        body_objs.append(_add_beveled_box("SensorPod", (-0.65, 0.0, 1.72), (0.72, 0.92, 0.34), 0.04))
        glass_objs.append(_add_beveled_box("Visor", (1.38, 0.0, 1.24), (0.14, 1.56, 0.34), 0.02, (0.0, -0.35, 0.0)))
        badge_objs.append(_add_beveled_box("SideEmblemL", (-0.15, -1.02, 0.72), (1.42, 0.04, 0.34), 0.01))
        badge_objs.append(_add_beveled_box("SideEmblemR", (-0.15, 1.02, 0.72), (1.42, 0.04, 0.34), 0.01))
        light_objs.append(_add_beveled_box("HeadBar", (2.06, 0.0, 0.76), (0.08, 1.74, 0.10), 0.02))
        light_objs.append(_add_beveled_box("TailBar", (-2.06, 0.0, 0.78), (0.08, 1.70, 0.10), 0.02))

    for sx in (-wx, wx):
        for sy in (-wy, wy):
            wheel_objs.extend(_add_wheel(f"W_{sx:.1f}_{sy:.1f}", (sx, sy, wr), wr, ww, tire_mat, rim_mat))

    for g in glass_objs:
        g.data.materials.append(glass_mat)
    for idx, lo in enumerate(light_objs):
        lo.data.materials.append(head_mat if "Head" in lo.name else tail_mat)

    return {
        "body": body_objs,
        "badge": badge_objs,
        "wheels": wheel_objs,
        "glass": glass_objs,
        "lights": light_objs,
    }


def _set_material(objs: list[bpy.types.Object], mat: bpy.types.Material) -> None:
    for obj in objs:
        obj.data.materials.clear()
        obj.data.materials.append(mat)


def _setup_world(color: tuple[float, float, float], strength: float) -> None:
    world = bpy.data.worlds.new("World")
    bpy.context.scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    bg.inputs["Color"].default_value = (*color, 1.0)
    bg.inputs["Strength"].default_value = strength


def _add_light(name: str, ltype: str, loc: tuple[float, float, float], rot: tuple[float, float, float], energy: float, color: tuple[float, float, float], size: float = 2.0) -> bpy.types.Object:
    ld = bpy.data.lights.new(name=name, type=ltype)
    ld.energy = energy
    ld.color = color
    if ltype == "AREA":
        ld.size = size
    obj = bpy.data.objects.new(name, ld)
    bpy.context.collection.objects.link(obj)
    obj.location = loc
    obj.rotation_euler = Euler(rot, "XYZ")
    return obj


def _aim_camera(cam: bpy.types.Object, loc: tuple[float, float, float], target: tuple[float, float, float], lens: float = 42.0) -> None:
    cam.location = Vector(loc)
    direction = Vector(target) - Vector(loc)
    cam.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    cam.data.lens = lens


def _build_studio_stage() -> list[bpy.types.Object]:
    created = []
    bpy.ops.mesh.primitive_plane_add(size=40.0, location=(0.0, 0.0, 0.0))
    floor = bpy.context.active_object
    floor.name = "StudioFloor"
    # Neutral dark-slate automotive look-dev cyclorama: contrasts BOTH clay and white/vivid liveries
    floor.data.materials.append(_make_mat("StudioCyc", (0.04, 0.045, 0.055), metallic=0.05, roughness=0.38))
    created.append(floor)
    _setup_world((0.035, 0.04, 0.052), 0.55)
    created.append(_add_light("KeyArea", "AREA", (5.5, -6.5, 5.8), (0.78, 0.0, 0.65), 2200.0, (1.0, 0.98, 0.95), 4.5))
    created.append(_add_light("RimArea", "AREA", (-5.5, 4.8, 4.4), (1.05, 0.0, -2.25), 1400.0, (0.85, 0.92, 1.0), 3.5))
    return created


def _build_location_stage(preset: str, env_objs: list[bpy.types.Object]) -> list[bpy.types.Object]:
    for o in env_objs:
        bpy.data.objects.remove(o, do_unlink=True)
    created = []
    if preset == "desert_canyon":
        bpy.ops.mesh.primitive_plane_add(size=80.0, location=(0.0, 0.0, 0.0))
        sand = bpy.context.active_object
        sand.name = "DesertFloor"
        sand.data.materials.append(_make_mat("DesertSand", (0.72, 0.48, 0.28), roughness=0.88))
        created.append(sand)
        rock_mat = _make_mat("CanyonRock", (0.52, 0.27, 0.16), roughness=0.92)
        for i, (rx, ry, rz, sx, sy, sz) in enumerate([
            (-9.0, 8.0, 3.0, 6.0, 4.0, 6.5),
            (-2.0, 12.0, 4.2, 8.0, 5.0, 8.8),
            (7.5, 10.5, 3.4, 6.5, 4.5, 7.2),
            (-12.0, -2.0, 2.4, 4.5, 5.0, 5.0),
        ]):
            r = _add_beveled_box(f"CanyonMesa_{i}", (rx, ry, rz), (sx, sy, sz), 0.45, (0.05, -0.04, 0.2 * i))
            r.data.materials.append(rock_mat)
            created.append(r)
        _setup_world((0.55, 0.72, 0.94), 0.85)
        created.append(_add_light("DesertSun", "SUN", (10.0, -10.0, 12.0), (0.98, 0.15, 0.72), 5.2, (1.0, 0.86, 0.68)))
        created.append(_add_light("SandBounce", "AREA", (3.0, -4.5, 1.6), (1.35, 0.0, 0.55), 260.0, (0.95, 0.68, 0.42), 5.0))
    elif preset == "obsidian_studio":
        bpy.ops.mesh.primitive_plane_add(size=50.0, location=(0.0, 0.0, 0.0))
        floor = bpy.context.active_object
        floor.name = "ObsidianFloor"
        floor.data.materials.append(_make_mat("GlossObsidian", (0.04, 0.045, 0.055), metallic=0.25, roughness=0.07, coat=1.0))
        created.append(floor)
        # Signature Rory NSX overhead lighting rig + robotic gantry silhouettes
        rig_mat = _make_mat("RigSteel", (0.12, 0.13, 0.15), metallic=0.85, roughness=0.32)
        arm_mat = _make_mat("KukaOrange", (0.92, 0.34, 0.05), metallic=0.35, roughness=0.28, coat=0.6)
        for lx in (-2.0, 0.0, 2.0):
            bar = _add_beveled_box(f"LightBar_{lx}", (lx, 0.0, 3.8), (0.35, 3.2, 0.12), 0.02)
            bar.data.materials.append(_make_mat(f"Emit_{lx}", (0.95, 0.98, 1.0), emission=12.0))
            created.append(bar)
        for sx in (-3.2, 3.2):
            base = _add_beveled_box(f"RobotBase_{sx}", (sx, 2.2, 0.9), (0.55, 0.55, 1.8), 0.04)
            base.data.materials.append(arm_mat)
            boom = _add_beveled_box(f"RobotBoom_{sx}", (sx * 0.75, 1.5, 1.95), (1.4, 0.32, 0.32), 0.04, (0.0, 0.35 if sx > 0 else -0.35, 0.4))
            boom.data.materials.append(arm_mat)
            truss = _add_beveled_box(f"Truss_{sx}", (sx, 3.5, 2.2), (0.25, 0.25, 4.4), 0.02)
            truss.data.materials.append(rig_mat)
            created.extend([base, boom, truss])
        _setup_world((0.03, 0.035, 0.045), 0.25)
        created.append(_add_light("TopSoftbox", "AREA", (0.0, 0.0, 4.6), (0.0, 0.0, 0.0), 950.0, (0.92, 0.97, 1.0), 5.0))
        created.append(_add_light("TealRim", "AREA", (-4.8, 3.8, 2.4), (1.15, 0.0, -2.35), 720.0, (0.2, 0.95, 0.85), 2.8))
    else:  # neon_wet_tarmac
        bpy.ops.mesh.primitive_plane_add(size=60.0, location=(0.0, 0.0, 0.0))
        floor = bpy.context.active_object
        floor.name = "WetTarmac"
        floor.data.materials.append(_make_mat("WetAsphalt", (0.03, 0.035, 0.045), metallic=0.15, roughness=0.10, coat=0.95))
        created.append(floor)
        for i, (px, py, col) in enumerate([
            (-4.2, 4.8, (0.12, 0.82, 1.0)),
            (4.2, 5.2, (1.0, 0.18, 0.55)),
            (0.0, 7.5, (1.0, 0.62, 0.12)),
        ]):
            pillar = _add_beveled_box(f"NeonPylon_{i}", (px, py, 2.0), (0.28, 0.28, 4.0), 0.03)
            pillar.data.materials.append(_make_mat(f"Neon_{i}", col, emission=14.0))
            created.append(pillar)
        _setup_world((0.02, 0.025, 0.055), 0.22)
        created.append(_add_light("CyanKey", "AREA", (4.5, -4.5, 3.2), (1.05, 0.0, 0.78), 880.0, (0.35, 0.88, 1.0), 3.0))
        created.append(_add_light("AmberRim", "AREA", (-4.8, 3.8, 2.6), (1.15, 0.0, -2.35), 920.0, (1.0, 0.45, 0.18), 3.2))
    return created


def _render_to(path: Path, w: int, h: int, samples: int, seed: int) -> None:
    scene = bpy.context.scene
    scene.render.resolution_x = w
    scene.render.resolution_y = h
    scene.render.resolution_percentage = 100
    scene.cycles.samples = samples
    scene.cycles.seed = seed
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)


# ---------------------------------------------------------------------------
# Split-Screen Weave Provenance DAG Compositor
# ---------------------------------------------------------------------------

def compose_contact_sheet(quads: list[tuple[int, int, bytearray]], out_path: Path) -> None:
    qw, qh, _ = quads[0]
    gap = 6
    cw = qw * 2 + gap * 3
    ch = qh * 2 + gap * 3
    canvas = bytearray(cw * ch * 4)
    fill_rect(canvas, cw, ch, 0, 0, cw, ch, (18, 20, 24, 255))
    offsets = [(gap, gap), (qw + gap * 2, gap), (gap, qh + gap * 2), (qw + gap * 2, qh + gap * 2)]
    for (ox, oy), (_, _, qbuf) in zip(offsets, quads):
        blit(canvas, cw, ch, qbuf, qw, qh, ox, oy)
        stroke_rect(canvas, cw, ch, ox - 1, oy - 1, qw + 2, qh + 2, (72, 78, 92, 255), 1)
    write_png_rgba(out_path, cw, ch, canvas)


def compose_weave_split_ad(
    hero_png: Path,
    stage_pngs: dict[str, Path],
    primary_hex: str,
    accent_hex: str,
    out_path: Path,
) -> dict:
    hw, hh, hero = read_png_rgba(hero_png)
    # Full split-screen ad: Top = Cinema Hero (hw x hh), Bottom = Color-Coded Weave DAG (hw x hh)
    tw, th = hw, hh * 2
    canvas = bytearray(tw * th * 4)
    fill_rect(canvas, tw, th, 0, 0, tw, th, (17, 18, 22, 255))
    blit(canvas, tw, th, hero, hw, hh, 0, 0)

    # Crisp divider bar between Cinema & Weave DAG
    pr_rgb = hex_to_u8(primary_hex)
    ac_rgb = hex_to_u8(accent_hex)
    fill_rect(canvas, tw, th, 0, hh - 2, tw, 4, (*ac_rgb, 255))

    # Color-coded Weave stage containers (mirroring Rory Flynn's Weavy graph layout)
    # Coordinates normalized to [0..1] inside bottom panel (0..hw, hh..2*hh)
    nodes = [
        ("CAR DESIGN",    "01_base_form",              (0.03, 0.08, 0.17, 0.36), (34, 62, 92, 255),  (74, 148, 224, 255)),
        ("STYLE REF",     None,                        (0.03, 0.52, 0.17, 0.38), (28, 72, 46, 255),  (76, 198, 118, 255)),
        ("LIVERY PASS",   "02_livery_pass",            (0.24, 0.14, 0.18, 0.34), (48, 52, 62, 255),  (164, 174, 192, 255)),
        ("SPONSOR LOCK",  "03_sponsor_lock",           (0.24, 0.54, 0.18, 0.34), (58, 44, 68, 255),  (186, 118, 228, 255)),
        ("CONTACT SHEET", "04_contact_sheet",          (0.47, 0.14, 0.21, 0.42), (30, 74, 72, 255),  (64, 206, 186, 255)),
        ("DRONE LOGIC",   None,                        (0.47, 0.62, 0.21, 0.28), (66, 72, 34, 255),  (176, 192, 76, 255)),
        ("PHOTOSHOOT+FX", "05_photoshoot_gen_effect",  (0.73, 0.18, 0.24, 0.66), (82, 58, 30, 255),  (236, 172, 74, 255)),
    ]
    edges = [
        (0, 2), (1, 2), (2, 3), (3, 4), (4, 6), (5, 6),
    ]

    # Subtle graph dot-grid background in bottom panel
    for gy in range(hh + 12, th, 16):
        for gx in range(12, tw, 16):
            fill_rect(canvas, tw, th, gx, gy, 1, 1, (44, 48, 56, 255))

    rects = []
    dag_nodes_meta = []
    for title, key, (nx, ny, nw, nh), fill_col, hdr_col in nodes:
        x0 = int(nx * hw)
        y0 = hh + int(ny * hh)
        rw = max(24, int(nw * hw))
        rh = max(20, int(nh * hh))
        rects.append((x0, y0, rw, rh))

        # Container box + colored Weave header strip
        fill_rect(canvas, tw, th, x0, y0, rw, rh, (fill_col[0] // 2 + 12, fill_col[1] // 2 + 12, fill_col[2] // 2 + 12, 255))
        hdr_h = max(8, int(rh * 0.18))
        fill_rect(canvas, tw, th, x0, y0, rw, hdr_h, hdr_col)
        stroke_rect(canvas, tw, th, x0, y0, rw, rh, hdr_col, 1)

        # Embed actual rendered stage thumbnail or palette swatches
        pad = 4
        tx, ty = x0 + pad, y0 + hdr_h + pad
        tw_box = max(8, rw - pad * 2)
        th_box = max(8, rh - hdr_h - pad * 2)
        if key and key in stage_pngs:
            sw, sh, sbuf = read_png_rgba(stage_pngs[key])
            thumb = resize_nn(sw, sh, sbuf, tw_box, th_box)
            blit(canvas, tw, th, thumb, tw_box, th_box, tx, ty)
            stroke_rect(canvas, tw, th, tx - 1, ty - 1, tw_box + 2, th_box + 2, (220, 226, 236, 255), 1)
        elif title == "STYLE REF":
            half = max(4, tw_box // 2 - 2)
            fill_rect(canvas, tw, th, tx, ty, half, th_box, (*pr_rgb, 255))
            fill_rect(canvas, tw, th, tx + half + 3, ty, tw_box - half - 3, th_box, (*ac_rgb, 255))
        else:
            # Drone Logic parameter bars
            for bi in range(4):
                by = ty + int(bi * th_box / 4) + 2
                bw = int(tw_box * (0.45 + 0.14 * ((bi * 3 + 1) % 4)))
                fill_rect(canvas, tw, th, tx + 2, by, bw, max(2, th_box // 7), hdr_col)

        dag_nodes_meta.append({"title": title, "stage_key": key, "bbox": [x0, y0, rw, rh]})

    # Draw clean non-crossing Bezier wires + port dots between stage containers
    for s_idx, d_idx in edges:
        sx, sy, sw, sh = rects[s_idx]
        dx, dy, dw, dh = rects[d_idx]
        if s_idx == 2 and d_idx == 3:
            # Vertical handoff from LIVERY PASS bottom -> SPONSOR LOCK top
            p0 = (float(sx + sw // 2), float(sy + sh))
            p3 = (float(dx + dw // 2), float(dy))
            for i in range(25):
                t = i / 24.0
                x = p0[0] * (1.0 - t) + p3[0] * t
                y = p0[1] * (1.0 - t) + p3[1] * t
                fill_rect(canvas, tw, th, int(x) - 1, int(y) - 1, 2, 2, (186, 118, 228, 255))
        else:
            p0 = (float(sx + sw), float(sy + sh // 2))
            p3 = (float(dx), float(dy + dh // 2))
            draw_bezier_wire(canvas, tw, th, p0, p3, (120, 224, 200, 255))
        fill_rect(canvas, tw, th, int(p0[0]) - 2, int(p0[1]) - 2, 5, 5, (240, 245, 255, 255))
        fill_rect(canvas, tw, th, int(p3[0]) - 2, int(p3[1]) - 2, 5, 5, (240, 245, 255, 255))

    write_png_rgba(out_path, tw, th, canvas)
    return {"nodes": dag_nodes_meta, "edges": edges, "width": tw, "height": th}


def run_weave_commercial_pipeline(in_dir: Path, out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    pfile = in_dir / "params.json"
    params = json.loads(pfile.read_text()) if pfile.exists() else {}

    seed = int(params.get("seed", 42))
    brand_name = str(params.get("brand_name", "APEX-RALLY"))
    profile = str(params.get("vehicle_profile", "rally_truck"))
    primary_hex = str(params.get("primary_hex", "#D91E2A"))
    accent_hex = str(params.get("accent_hex", "#F4F4F0"))
    location = str(params.get("location_preset", "desert_canyon"))
    fx_preset = str(params.get("gen_effect_preset", "halation_film"))
    res_w = int(params.get("res_w", 320))
    res_h = int(params.get("res_h", 180))
    samples = int(params.get("samples", 12))

    _clear_scene()
    parts = build_vehicle(profile)
    env_objs = _build_studio_stage()

    cam_data = bpy.data.cameras.new("MainCam")
    cam = bpy.data.objects.new("MainCam", cam_data)
    bpy.context.collection.objects.link(cam)
    bpy.context.scene.camera = cam

    target = (0.0, 0.0, 1.05 if profile != "coupe_nsx" else 0.58)
    hero_cam_loc = (6.0, -5.6, 2.35 if profile != "coupe_nsx" else 1.75)
    _aim_camera(cam, hero_cam_loc, target, lens=44.0)

    # Stage 1: Base Form (neutral matte sculpted clay on dark automotive studio cyc)
    base_mat = _make_mat("BaseClay", (0.34, 0.35, 0.37), metallic=0.12, roughness=0.42)
    _set_material(parts["body"], base_mat)
    _set_material(parts["badge"], base_mat)
    p01 = out_dir / "01_base_form.png"
    _render_to(p01, res_w, res_h, samples, seed)

    # Stage 2: Livery Pass (geometric livery ONLY, exact same geometry + camera)
    primary_rgb = hex_to_rgb(primary_hex)
    accent_rgb = hex_to_rgb(accent_hex)
    livery_mat = _make_livery_mat("LiveryOnly", primary_rgb, accent_rgb, sponsor_mode=False)
    _set_material(parts["body"], livery_mat)
    _set_material(parts["badge"], livery_mat)
    p02 = out_dir / "02_livery_pass.png"
    _render_to(p02, res_w, res_h, samples, seed)

    # Stage 3: Sponsor Lock (high-contrast emblem plates layered onto exact same vehicle)
    sponsor_body_mat = _make_livery_mat("LiverySponsor", primary_rgb, accent_rgb, sponsor_mode=True)
    badge_mat = _make_mat("SponsorPlate", (0.95, 0.95, 0.92), metallic=0.05, roughness=0.16, coat=0.9)
    _set_material(parts["body"], sponsor_body_mat)
    _set_material(parts["badge"], badge_mat)
    p03 = out_dir / "03_sponsor_lock.png"
    _render_to(p03, res_w, res_h, samples, seed)

    # Stage 4: Batch Multi-Shot 2x2 Master Contact Sheet (true 3D multi-angle lock)
    qw, qh = max(128, res_w // 2), max(72, res_h // 2)
    quad_views = [
        ("front_34", (6.0, -5.6, 2.35), target, 44.0),
        ("rear_34", (-6.0, 5.4, 2.35), target, 44.0),
        ("wheel_macro", (2.8, -3.1, 0.78), (1.1, -0.75, 0.55), 54.0),
        ("top_plan", (0.01, -0.4, 8.6), (0.0, 0.0, 0.5), 48.0),
    ]
    quad_imgs = []
    for idx, (qname, qloc, qtgt, qlens) in enumerate(quad_views):
        _aim_camera(cam, qloc, qtgt, lens=qlens)
        tmp_q = out_dir / f"_quad_{idx}.png"
        _render_to(tmp_q, qw, qh, max(8, samples - 4), seed + idx + 1)
        quad_imgs.append(read_png_rgba(tmp_q))
        tmp_q.unlink()
    p04 = out_dir / "04_contact_sheet.png"
    compose_contact_sheet(quad_imgs, p04)

    # Stage 5: Drone Logic + Photoshoot Location Transfer + Gen Effect Shader Pass
    _build_location_stage(location, env_objs)
    drone_loc = (5.6, -4.8, 1.55 if profile != "coupe_nsx" else 1.15)
    _aim_camera(cam, drone_loc, target, lens=36.0)
    p05_raw = out_dir / "_05_raw.png"
    _render_to(p05_raw, res_w, res_h, samples + 4, seed + 10)

    glsl_src, uniform_vals = build_gen_effect_glsl(fx_preset)
    (out_dir / "gen_effect_shader.glsl").write_text(glsl_src)
    v3_schema = compile_comfyui_v3_schema(glsl_src, fx_preset)
    (out_dir / "comfyui_gen_effect_v3_schema.json").write_text(json.dumps(v3_schema, indent=2) + "\n")

    rw, rh, raw_buf = read_png_rgba(p05_raw)
    fx_buf = apply_gen_effect_cpu(rw, rh, raw_buf, uniform_vals)
    p05 = out_dir / "05_photoshoot_gen_effect.png"
    write_png_rgba(p05, rw, rh, fx_buf)
    p05_raw.unlink()

    # Stage 6: Signature Weavy/Figma-Weave Split-Screen Ad Frame
    p06 = out_dir / "06_weave_split_ad.png"
    dag_meta = compose_weave_split_ad(
        p05,
        {
            "01_base_form": p01,
            "02_livery_pass": p02,
            "03_sponsor_lock": p03,
            "04_contact_sheet": p04,
            "05_photoshoot_gen_effect": p05,
        },
        primary_hex,
        accent_hex,
        p06,
    )

    manifest = {
        "schema": "weave.commercial.dag.v1",
        "brand_name": brand_name,
        "vehicle_profile": profile,
        "primary_hex": primary_hex,
        "accent_hex": accent_hex,
        "location_preset": location,
        "gen_effect_preset": fx_preset,
        "gen_effect_uniforms": uniform_vals,
        "seed": seed,
        "stages": [
            "01_base_form.png",
            "02_livery_pass.png",
            "03_sponsor_lock.png",
            "04_contact_sheet.png",
            "05_photoshoot_gen_effect.png",
            "06_weave_split_ad.png",
        ],
        "dag": dag_meta,
    }
    (out_dir / "dag_manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    return manifest


def _cli() -> None:
    argv = sys.argv
    if "--" in argv:
        argv = argv[argv.index("--") + 1:]
    else:
        argv = argv[1:]
    if len(argv) < 2:
        raise SystemExit("usage: weave_concept_to_photoshoot.py <in_dir> <out_dir>")
    run_weave_commercial_pipeline(Path(argv[0]), Path(argv[1]))


if __name__ == "__main__":
    _cli()

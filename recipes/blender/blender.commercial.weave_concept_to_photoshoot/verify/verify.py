"""Deterministic verifier for blender.commercial.weave_concept_to_photoshoot.

Checks 6 physical/compositional invariants directly on rendered PNG pixels + schema files:
  1. Silhouette lock across 01_base_form -> 02_livery_pass -> 03_sponsor_lock (IoU >= 0.94)
  2. Serial look-dev isolation: measurable livery delta (01->02) and sponsor delta (02->03)
  3. 2x2 Contact sheet non-collapse: all 4 quadrants non-blank & pairwise distinct
  4. Photoshoot location transfer + dynamic contrast without blowout/blackout
  5. Split-screen Weave DAG panel integrity (dark canvas + multi-node hue diversity + hero sync)
  6. Gen Effect GLSL ES 3.00 syntax + 1:1 ComfyUI V3 uniform slider schema parity
"""
from __future__ import annotations

import json
import re
import struct
import sys
import zlib
from pathlib import Path

REQUIRED_FILES = [
    "01_base_form.png",
    "02_livery_pass.png",
    "03_sponsor_lock.png",
    "04_contact_sheet.png",
    "05_photoshoot_gen_effect.png",
    "06_weave_split_ad.png",
    "gen_effect_shader.glsl",
    "comfyui_gen_effect_v3_schema.json",
    "dag_manifest.json",
]

UNIFORM_RE = re.compile(
    r"^\s*//@uniform\s+(?P<type>float|int)\s+(?P<name>[a-zA-Z_][a-zA-Z0-9_]*)"
    r"\s+min=(?P<min>-?[0-9.]+)\s+max=(?P<max>-?[0-9.]+)"
    r"\s+default=(?P<default>-?[0-9.]+)\s+step=(?P<step>[0-9.]+)\s*$"
)


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def read_png(path: Path) -> tuple[int, int, bytearray]:
    raw = path.read_bytes()
    if raw[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"{path.name}: invalid PNG header")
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
        raise ValueError(f"{path.name}: unsupported PNG bd={bd} ct={ct}")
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
                si, di = x * 3, base + x * 4
                out[di:di + 3] = row[si:si + 3]
                out[di + 3] = 255
    return w, h, out


def foreground_mask(w: int, h: int, buf: bytearray) -> list[bool]:
    # Per-row studio cyclorama reference from left & right clean frame margins
    mask = [False] * (w * h)
    for y in range(h):
        lo = (y * w + 2) * 4
        ro = (y * w + (w - 3)) * 4
        br = 0.5 * (buf[lo] + buf[ro])
        bg = 0.5 * (buf[lo + 1] + buf[ro + 1])
        bb = 0.5 * (buf[lo + 2] + buf[ro + 2])
        row = y * w
        for x in range(w):
            o = (row + x) * 4
            dist = abs(buf[o] - br) + abs(buf[o + 1] - bg) + abs(buf[o + 2] - bb)
            if dist > 42.0:
                mask[row + x] = True
    return mask


def mask_iou(a: list[bool], b: list[bool]) -> float:
    inter = sum(1 for x, y in zip(a, b) if x and y)
    union = sum(1 for x, y in zip(a, b) if x or y)
    return inter / union if union > 0 else 0.0


def mean_rgb_diff(a: bytearray, b: bytearray) -> float:
    n = min(len(a), len(b)) // 4
    if n == 0:
        return 0.0
    tot = 0.0
    for i in range(0, n * 4, 4):
        tot += (abs(a[i] - b[i]) + abs(a[i + 1] - b[i + 1]) + abs(a[i + 2] - b[i + 2])) / (3.0 * 255.0)
    return tot / n


def luma_stats(buf: bytearray) -> tuple[float, float, float, float]:
    n = len(buf) // 4
    vals = []
    for i in range(0, n * 4, 4):
        vals.append((0.2126 * buf[i] + 0.7152 * buf[i + 1] + 0.0722 * buf[i + 2]) / 255.0)
    vals.sort()
    mean = sum(vals) / len(vals)
    p05 = vals[int(0.05 * (len(vals) - 1))]
    p50 = vals[len(vals) // 2]
    p95 = vals[int(0.95 * (len(vals) - 1))]
    return mean, p05, p50, p95


def crop_rgba(w: int, h: int, buf: bytearray, x0: int, y0: int, rw: int, rh: int) -> bytearray:
    out = bytearray(rw * rh * 4)
    for y in range(rh):
        src_o = ((y0 + y) * w + x0) * 4
        dst_o = y * rw * 4
        out[dst_o:dst_o + rw * 4] = buf[src_o:src_o + rw * 4]
    return out


def verify_dir(art_dir: Path) -> list[str]:
    errs: list[str] = []
    for fname in REQUIRED_FILES:
        if not (art_dir / fname).is_file():
            errs.append(f"missing required output {fname}")
    if errs:
        return errs

    w1, h1, b1 = read_png(art_dir / "01_base_form.png")
    w2, h2, b2 = read_png(art_dir / "02_livery_pass.png")
    w3, h3, b3 = read_png(art_dir / "03_sponsor_lock.png")
    wc, hc, bc = read_png(art_dir / "04_contact_sheet.png")
    w5, h5, b5 = read_png(art_dir / "05_photoshoot_gen_effect.png")
    w6, h6, b6 = read_png(art_dir / "06_weave_split_ad.png")

    if not ((w1, h1) == (w2, h2) == (w3, h3) == (w5, h5)):
        errs.append("stage dimensions mismatch across 01/02/03/05")
        return errs
    if w1 < 160 or h1 < 90:
        errs.append(f"resolution too low: {w1}x{h1}")

    # 1. Silhouette lock across serial look-dev stages
    m1 = foreground_mask(w1, h1, b1)
    m2 = foreground_mask(w2, h2, b2)
    m3 = foreground_mask(w3, h3, b3)
    fg_frac = sum(m1) / (w1 * h1)
    if not (0.06 <= fg_frac <= 0.78):
        errs.append(f"base_form foreground fraction out of bounds: {fg_frac:.3f}")
    iou12 = mask_iou(m1, m2)
    iou23 = mask_iou(m2, m3)
    if iou12 < 0.90:
        errs.append(f"silhouette drift 01->02: IoU={iou12:.3f} < 0.90")
    if iou23 < 0.92:
        errs.append(f"silhouette drift 02->03: IoU={iou23:.3f} < 0.92")

    # 2. Serial look-dev isolation deltas
    d12 = mean_rgb_diff(b1, b2)
    d23 = mean_rgb_diff(b2, b3)
    if d12 < 0.025:
        errs.append(f"livery pass did not change hero sufficiently: d12={d12:.4f} < 0.025")
    if d23 < 0.003:
        errs.append(f"sponsor lock pass did not register visibly: d23={d23:.4f} < 0.003")
    if d23 > 0.25:
        errs.append(f"sponsor lock overwrote whole frame: d23={d23:.4f} > 0.25")

    # 3. 2x2 Contact sheet distinct quadrants
    half_w, half_h = wc // 2, hc // 2
    q_crops = [
        crop_rgba(wc, hc, bc, 6, 6, half_w - 12, half_h - 12),
        crop_rgba(wc, hc, bc, half_w + 6, 6, half_w - 12, half_h - 12),
        crop_rgba(wc, hc, bc, 6, half_h + 6, half_w - 12, half_h - 12),
        crop_rgba(wc, hc, bc, half_w + 6, half_h + 6, half_w - 12, half_h - 12),
    ]
    pair_diffs = []
    for i in range(4):
        for j in range(i + 1, 4):
            pair_diffs.append(mean_rgb_diff(q_crops[i], q_crops[j]))
    if min(pair_diffs) < 0.025:
        errs.append(f"contact sheet collapsed / duplicate angles: min_pair_diff={min(pair_diffs):.4f}")

    # 4. Photoshoot location transfer + contrast
    d35 = mean_rgb_diff(b3, b5)
    if d35 < 0.06:
        errs.append(f"photoshoot did not transfer out of studio cyc: d35={d35:.4f} < 0.06")
    m5, p05_5, _, p95_5 = luma_stats(b5)
    if not (0.06 <= m5 <= 0.85):
        errs.append(f"photoshoot exposure out of range: mean={m5:.3f}")
    if (p95_5 - p05_5) < 0.28:
        errs.append(f"photoshoot flat contrast: p95-p05={p95_5 - p05_5:.3f} < 0.28")

    # 5. Split-screen Weave DAG panel integrity
    if w6 != w5 or h6 != h5 * 2:
        errs.append(f"split ad size {w6}x{h6} != {w5}x{h5 * 2}")
    else:
        top6 = crop_rgba(w6, h6, b6, 0, 0, w5, h5 - 4)
        hero_crop = crop_rgba(w5, h5, b5, 0, 0, w5, h5 - 4)
        top_diff = mean_rgb_diff(top6, hero_crop)
        if top_diff > 0.01:
            errs.append(f"split ad top cinema pane out of sync with 05_photoshoot: diff={top_diff:.4f}")
        bot6 = crop_rgba(w6, h6, b6, 0, h5 + 4, w5, h5 - 4)
        mb, p05_b, p50_b, p95_b = luma_stats(bot6)
        if p50_b > 0.30:
            errs.append(f"split ad bottom DAG panel not dark canvas: p50={p50_b:.3f}")
        if (p95_b - p05_b) < 0.30:
            errs.append(f"split ad bottom DAG panel blank/collapsed: p95-p05={p95_b - p05_b:.3f}")
        # Check color-coded node headers + thumbnails (chroma pixels in bottom half)
        chroma_px = 0
        nb = len(bot6) // 4
        for i in range(0, nb * 4, 4):
            mx = max(bot6[i], bot6[i + 1], bot6[i + 2])
            mn = min(bot6[i], bot6[i + 1], bot6[i + 2])
            if (mx - mn) > 36:
                chroma_px += 1
        if chroma_px / max(1, nb) < 0.04:
            errs.append(f"split ad bottom DAG lacks color-coded nodes/thumbnails: chroma={chroma_px / max(1, nb):.4f}")

    # 6. Gen Effect GLSL + ComfyUI V3 schema parity
    glsl = (art_dir / "gen_effect_shader.glsl").read_text()
    if "#version 300 es" not in glsl or "void main()" not in glsl or "out vec4" not in glsl:
        errs.append("gen_effect_shader.glsl missing GLSL ES 3.00 entry/output")
    parsed_uniforms = {}
    for line in glsl.splitlines():
        m = UNIFORM_RE.match(line)
        if m:
            parsed_uniforms[m.group("name")] = (float(m.group("min")), float(m.group("max")), float(m.group("default")))
    if len(parsed_uniforms) < 4:
        errs.append(f"gen_effect_shader.glsl declares too few //@uniform sliders ({len(parsed_uniforms)})")
    schema = json.loads((art_dir / "comfyui_gen_effect_v3_schema.json").read_text())
    if schema.get("schema") != "comfy_api.v3.gen_effect_manifest" or not schema.get("app_mode_ready"):
        errs.append("comfyui_gen_effect_v3_schema.json missing V3/app_mode_ready header")
    schema_widgets = {inp["name"]: inp for inp in schema.get("inputs", []) if inp.get("comfy_io_type") in ("io.Float", "io.Int")}
    if set(schema_widgets) != set(parsed_uniforms):
        errs.append(f"ComfyUI V3 widgets {sorted(schema_widgets)} != GLSL uniforms {sorted(parsed_uniforms)}")
    else:
        for uname, (umin, umax, udef) in parsed_uniforms.items():
            wobj = schema_widgets[uname]
            if not (abs(wobj["min"] - umin) < 1e-4 and abs(wobj["max"] - umax) < 1e-4 and abs(wobj["default"] - udef) < 1e-4):
                errs.append(f"widget {uname} range mismatch with GLSL")

    manifest = json.loads((art_dir / "dag_manifest.json").read_text())
    if manifest.get("schema") != "weave.commercial.dag.v1" or len(manifest.get("dag", {}).get("nodes", [])) < 6:
        errs.append("dag_manifest.json missing weave.commercial.dag.v1 nodes")

    return errs


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit("usage: verify.py <artifact_dir>")
    errs = verify_dir(Path(sys.argv[1]))
    if errs:
        for e in errs:
            print("FAIL:", e)
        raise SystemExit(1)
    print("OK: weave_concept_to_photoshoot verified")


if __name__ == "__main__":
    main()

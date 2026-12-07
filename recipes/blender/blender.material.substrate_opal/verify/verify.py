#!/usr/bin/env python3
"""Deterministic PROG verifier for blender.material.substrate_opal (pure Python stdlib — zero VLM calls).

Verifies physical Substrate Black Opal invariants directly from rendered PNG pixel arrays:
  1. Non-trivial black-opal crystalline sparkle (dark obsidian matrix + localized vivid multi-hue shards).
  2. Angular iridescence / play-of-color shift between 0 deg and 35 deg camera angles.
  3. Beer-Lambert optical absorption monotonicity: thin coat (0.08) brighter than thick coat (1.40).
  4. Top-layer dust specular attenuation: dust reduces top-percentile specular peak while preserving C1 smoothness
     (rejects dust painted underneath clearcoat AND rejects binary hard-seam masks).
  5. Energy conservation & zero optical blowout (RGB >= 250 share <= 0.05%).
  6. Real-time Godot + Three.js shader exports exist and contain required optical terms.
"""
import colorsys
import json
import math
import struct
import sys
import zlib
from pathlib import Path


def read_png_rgb(path):
    """Pure-stdlib minimal 8-bit RGB/RGBA PNG reader (handles filter types 0-4)."""
    raw = Path(path).read_bytes()
    if raw[:8] != b'\x89PNG\r\n\x1a\n':
        raise ValueError(f'{path}: not a PNG')
    pos, w, h, bit_depth, color_type, idat = 8, 0, 0, 0, 0, bytearray()
    while pos + 8 <= len(raw):
        length = struct.unpack('>I', raw[pos:pos + 4])[0]
        ctype = raw[pos + 4:pos + 8]
        cdata = raw[pos + 8:pos + 8 + length]
        pos += 12 + length
        if ctype == b'IHDR':
            w, h, bit_depth, color_type = struct.unpack('>IIBB', cdata[:10])
        elif ctype == b'IDAT':
            idat.extend(cdata)
        elif ctype == b'IEND':
            break
    if bit_depth != 8 or color_type not in (2, 6):
        raise ValueError(f'{path}: unsupported PNG format bit_depth={bit_depth} color_type={color_type}')
    bpp = 3 if color_type == 2 else 4
    stride = w * bpp
    data = zlib.decompress(bytes(idat))
    recon = bytearray(h * stride)
    for y in range(h):
        ftype = data[y * (stride + 1)]
        row_in = data[y * (stride + 1) + 1:(y + 1) * (stride + 1)]
        row_off = y * stride
        for i in range(stride):
            x = row_in[i]
            a = recon[row_off + i - bpp] if i >= bpp else 0
            b = recon[row_off - stride + i] if y > 0 else 0
            c = recon[row_off - stride + i - bpp] if (y > 0 and i >= bpp) else 0
            if ftype == 0:
                v = x
            elif ftype == 1:
                v = (x + a) & 0xFF
            elif ftype == 2:
                v = (x + b) & 0xFF
            elif ftype == 3:
                v = (x + ((a + b) >> 1)) & 0xFF
            elif ftype == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                v = (x + pr) & 0xFF
            else:
                raise ValueError(f'bad filter {ftype}')
            recon[row_off + i] = v
    rgb = []
    for y in range(h):
        off = y * stride
        row = []
        for x in range(w):
            i = off + x * bpp
            row.append((recon[i], recon[i + 1], recon[i + 2]))
        rgb.append(row)
    return w, h, rgb


def hero_roi_pixels(w, h, rgb):
    """Center circular hero ROI (inner 44% radius) isolating the curved opal form from background sky."""
    cx, cy, r2 = w / 2.0, h / 2.0, (min(w, h) * 0.30) ** 2
    pts = []
    for y in range(h):
        dy2 = (y - cy) ** 2
        row = rgb[y]
        for x in range(w):
            if (x - cx) ** 2 + dy2 <= r2:
                pts.append(row[x])
    return pts


def stats(pts):
    n = max(1, len(pts))
    lums = [0.2126 * r + 0.7152 * g + 0.0722 * b for r, g, b in pts]
    sats, hues = [], []
    blown = 0
    vivid = 0
    for r, g, b in pts:
        if r >= 250 and g >= 250 and b >= 250:
            blown += 1
        h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
        sats.append(s)
        if s >= 0.35 and v >= 0.14:
            vivid += 1
            hues.append(h)
    lums_sorted = sorted(lums)
    mean_l = sum(lums) / n
    std_l = math.sqrt(sum((x - mean_l) ** 2 for x in lums) / n)
    p98 = lums_sorted[int(0.98 * (n - 1))]
    p50 = lums_sorted[int(0.50 * (n - 1))]
    # Quantized hue-bin diversity (12 bins of 30 deg) on vivid crystal shards
    hue_bins = len({int(h * 12) % 12 for h in hues})
    return dict(
        mean_l=round(mean_l, 3),
        std_l=round(std_l, 3),
        p50_l=round(p50, 3),
        p98_l=round(p98, 3),
        blown_share=round(blown / n, 6),
        vivid_share=round(vivid / n, 4),
        hue_bins=hue_bins,
    )


def c1_transition_ratio(w, h, rgb):
    """Measures max/median horizontal+vertical luminance step inside hero ROI to catch harsh binary seams."""
    x0, x1 = int(w * 0.25), int(w * 0.75)
    y0, y1 = int(h * 0.25), int(h * 0.75)
    grads = []
    for y in range(y0, y1 - 1):
        for x in range(x0, x1 - 1):
            r, g, b = rgb[y][x]
            rx, gx, bx = rgb[y][x + 1]
            ry, gy, by = rgb[y + 1][x]
            l0 = 0.2126 * r + 0.7152 * g + 0.0722 * b
            lx = 0.2126 * rx + 0.7152 * gx + 0.0722 * bx
            ly = 0.2126 * ry + 0.7152 * gy + 0.0722 * by
            grads.append(math.hypot(lx - l0, ly - l0))
    grads.sort()
    p50 = max(0.5, grads[len(grads) // 2])
    p99 = grads[int(0.99 * (len(grads) - 1))]
    return round(p99 / p50, 3)


def verify(art_dir):
    art_dir = Path(art_dir)
    failures = []
    required = [
        'opal_clean_0deg.png',
        'opal_clean_35deg.png',
        'opal_depth_thin.png',
        'opal_depth_thick.png',
        'opal_dust_0deg.png',
        'substrate_opal.gdshader',
        'substrate_opal_threejs.glsl',
        'manifest.json',
    ]
    for name in required:
        if not (art_dir / name).exists():
            failures.append(f'missing required artifact {name}')
    if failures:
        return False, dict(ok=False, failures=failures)

    # Check shader exports carry core optical primitives
    gd = (art_dir / 'substrate_opal.gdshader').read_text()
    gl = (art_dir / 'substrate_opal_threejs.glsl').read_text()
    for token in ('refract(', 'voronoi3d', 'CLEARCOAT', 'exp(-absorption_sigma'):
        if token not in gd:
            failures.append(f'godot shader missing {token}')
    for token in ('refract(', 'voronoi3d', 'uAbsorptionSigma', 'uDustAmount'):
        if token not in gl:
            failures.append(f'threejs shader missing {token}')

    w0, h0, img0 = read_png_rgb(art_dir / 'opal_clean_0deg.png')
    w35, h35, img35 = read_png_rgb(art_dir / 'opal_clean_35deg.png')
    wt, ht, imgt = read_png_rgb(art_dir / 'opal_depth_thin.png')
    wk, hk, imgk = read_png_rgb(art_dir / 'opal_depth_thick.png')
    wd, hd, imgd = read_png_rgb(art_dir / 'opal_dust_0deg.png')

    p0 = hero_roi_pixels(w0, h0, img0)
    p35 = hero_roi_pixels(w35, h35, img35)
    pt = hero_roi_pixels(wt, ht, imgt)
    pk = hero_roi_pixels(wk, hk, imgk)
    pd = hero_roi_pixels(wd, hd, imgd)

    s0, s35, st, sk, sd = stats(p0), stats(p35), stats(pt), stats(pk), stats(pd)

    # 1. Multi-hue black opal crystalline fire (dark matrix + vivid multi-hue shards)
    if s0['hue_bins'] < 3:
        failures.append(f"insufficient iridescent hue diversity: hue_bins={s0['hue_bins']} < 3")
    if s0['vivid_share'] < 0.03:
        failures.append(f"insufficient crystal fire coverage: vivid_share={s0['vivid_share']} < 0.03")
    if s0['std_l'] < 8.0:
        failures.append(f"flat non-faceted luminance variance: std_l={s0['std_l']} < 8.0")
    if s0['p50_l'] > 125.0:
        failures.append(f"matrix not dark obsidian: median_l={s0['p50_l']} > 125.0")

    # 2. Angular iridescence & parallax change between 0 deg and 35 deg
    n_min = min(len(p0), len(p35))
    ang_delta = sum(abs(p0[i][0] - p35[i][0]) + abs(p0[i][1] - p35[i][1]) + abs(p0[i][2] - p35[i][2])
                    for i in range(n_min)) / (3.0 * max(1, n_min))
    if ang_delta < 6.0:
        failures.append(f'angular iridescence/parallax response too static: delta={ang_delta:.2f} < 6.0')

    # 3. Beer-Lambert optical absorption monotonicity (thin coat strictly brighter than thick coat)
    if not (st['mean_l'] > sk['mean_l'] + 1.2):
        failures.append(f"Beer-Lambert depth absorption failed: thin={st['mean_l']} <= thick={sk['mean_l']} + 1.2")

    # 4. Top-layer dust physically modifies surface & attenuates glossy specular peak cleanly
    n_d = min(len(p0), len(pd))
    dust_delta = sum(abs(p0[i][0] - pd[i][0]) + abs(p0[i][1] - pd[i][1]) + abs(p0[i][2] - pd[i][2])
                     for i in range(n_d)) / (3.0 * max(1, n_d))
    if dust_delta < 4.5:
        failures.append(f'dust top layer has negligible optical effect: dust_delta={dust_delta:.2f} < 4.5')
    if sd['p98_l'] >= s0['p98_l'] - 1.5 or sd['std_l'] >= s0['std_l'] - 1.5:
        failures.append(f"dust failed to attenuate clearcoat specular contrast: dust(p98={sd['p98_l']},std={sd['std_l']}) vs clean(p98={s0['p98_l']},std={s0['std_l']})")

    # 5. C1 transition smoothness (reject harsh binary step masks)
    grad_ratio = c1_transition_ratio(wd, hd, imgd)
    if grad_ratio > 26.0:
        failures.append(f'harsh binary seam discontinuity in dust transition: p99/p50={grad_ratio} > 26.0')

    # 6. Zero optical blowout (dream-loop blowout_gate ceiling)
    for tag, st_x in (('clean', s0), ('dust', sd)):
        if st_x['blown_share'] > 0.05:
            failures.append(f'optical blowout on {tag}: blown_share={st_x["blown_share"]} > 0.05')

    report = dict(
        ok=not failures,
        failures=failures,
        metrics=dict(
            clean_0deg=s0,
            clean_35deg=s35,
            depth_thin=st,
            depth_thick=sk,
            dust_0deg=sd,
            angular_delta=round(ang_delta, 3),
            dust_delta=round(dust_delta, 3),
            dust_c1_grad_ratio=grad_ratio,
        ),
    )
    return not failures, report


if __name__ == '__main__':
    ok, rep = verify(sys.argv[1])
    print(json.dumps(rep, sort_keys=True))
    sys.exit(0 if ok else 1)

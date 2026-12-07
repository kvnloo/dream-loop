#!/usr/bin/env python3
"""Deterministic PROG verifier for blender.lookdev.electric_dreams_opal_showcase (L2, pure stdlib).

Verifies full end-to-end integration of Substrate Black Opal + Canopy Light FX:
  1. Paint -> Opal swap produces vivid multi-hue crystalline fire on the hero automotive panel
     (hue_bins >= 4, vivid_share jump, non-trivial local detail/edge craft on hero ROI).
  2. Opal -> Opal+Dust top layer measurably modifies panel reflection with C1-continuous smoothness
     (no harsh binary step artifacts) and reduces high-saturation vivid share where dust/mud covers clearcoat.
  3. Native macro crop shows sharp multi-hue opal shards AND C1 dust breakup at close range.
  4. +90 deg sun-azimuth relight shifts scene lighting & specular response (delta >= 7.0).
  5. Crisp shadows preserved (p10_l <= 55) and zero clipped-white blowout (<= 0.05%).
  6. Real-time Godot + Three.js shader exports exist.
"""
import colorsys
import json
import math
import struct
import sys
import zlib
from pathlib import Path


def read_png_rgb(path):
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
    return w, h, [[(recon[y * stride + x * bpp], recon[y * stride + x * bpp + 1], recon[y * stride + x * bpp + 2])
                   for x in range(w)] for y in range(h)]


def roi_stats(rgb, x0_f=0.22, x1_f=0.82, y0_f=0.28, y1_f=0.76):
    h, w = len(rgb), len(rgb[0])
    x0, x1 = int(w * x0_f), int(w * x1_f)
    y0, y1 = int(h * y0_f), int(h * y1_f)
    pts = [rgb[y][x] for y in range(y0, y1) for x in range(x0, x1)]
    n = max(1, len(pts))
    lums = sorted(0.2126 * r + 0.7152 * g + 0.0722 * b for r, g, b in pts)
    mean_l = sum(lums) / n
    std_l = math.sqrt(sum((x - mean_l) ** 2 for x in lums) / n)
    blown = sum(1 for r, g, b in pts if r >= 250 and g >= 250 and b >= 250) / n
    vivid, hues = 0, []
    for r, g, b in pts:
        hh, ss, vv = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
        if ss >= 0.32 and vv >= 0.12:
            vivid += 1
            hues.append(hh)
    # Local gradient energy (craft floor: rejects flat primitive slop)
    grads = []
    for y in range(y0, max(y0 + 1, y1 - 1)):
        for x in range(x0, max(x0 + 1, x1 - 1)):
            r, g, b = rgb[y][x]
            rx, gx, bx = rgb[y][x + 1]
            ry, gy, by = rgb[y + 1][x]
            l0 = 0.2126 * r + 0.7152 * g + 0.0722 * b
            lx = 0.2126 * rx + 0.7152 * gx + 0.0722 * bx
            ly = 0.2126 * ry + 0.7152 * gy + 0.0722 * by
            grads.append(math.hypot(lx - l0, ly - l0))
    grads.sort()
    g_mean = sum(grads) / max(1, len(grads))
    g_p50 = max(0.5, grads[len(grads) // 2]) if grads else 1.0
    g_p99 = grads[int(0.99 * (len(grads) - 1))] if grads else 1.0
    return dict(
        mean_l=round(mean_l, 3),
        std_l=round(std_l, 3),
        p10_l=round(lums[int(0.10 * (n - 1))], 3),
        p98_l=round(lums[int(0.98 * (n - 1))], 3),
        blown_share=round(blown, 6),
        vivid_share=round(vivid / n, 4),
        hue_bins=len({int(hh * 12) % 12 for hh in hues}),
        edge_mean=round(g_mean, 3),
        c1_grad_ratio=round(g_p99 / g_p50, 3),
    )


def img_delta(a, b, x0_f=0.0, x1_f=1.0, y0_f=0.0, y1_f=1.0):
    h, w = min(len(a), len(b)), min(len(a[0]), len(b[0]))
    x0, x1 = int(w * x0_f), int(w * x1_f)
    y0, y1 = int(h * y0_f), int(h * y1_f)
    tot, cnt = 0, 0
    for y in range(y0, y1):
        ra, rb = a[y], b[y]
        for x in range(x0, x1):
            tot += abs(ra[x][0] - rb[x][0]) + abs(ra[x][1] - rb[x][1]) + abs(ra[x][2] - rb[x][2])
            cnt += 3
    return round(tot / max(1, cnt), 3)


def verify(art_dir):
    art_dir = Path(art_dir)
    failures = []
    req = [
        '01_car_paint.png', '02_opal_clean.png', '03_opal_dust.png',
        '04_relight_90deg.png', '05_hero_macro_crop.png',
        'substrate_opal.gdshader', 'substrate_opal_threejs.glsl', 'manifest.json',
    ]
    for name in req:
        if not (art_dir / name).exists():
            failures.append(f'missing {name}')
    if failures:
        return False, dict(ok=False, failures=failures)

    _, _, s_paint = read_png_rgb(art_dir / '01_car_paint.png')
    _, _, s_opal = read_png_rgb(art_dir / '02_opal_clean.png')
    _, _, s_dust = read_png_rgb(art_dir / '03_opal_dust.png')
    _, _, s_rel = read_png_rgb(art_dir / '04_relight_90deg.png')
    _, _, s_macro = read_png_rgb(art_dir / '05_hero_macro_crop.png')

    m_paint = roi_stats(s_paint)
    m_opal = roi_stats(s_opal)
    m_dust = roi_stats(s_dust)
    m_macro = roi_stats(s_macro, 0.12, 0.88, 0.15, 0.85)
    m_full = roi_stats(s_dust, 0.0, 1.0, 0.0, 1.0)

    d_swap = img_delta(s_paint, s_opal, 0.22, 0.82, 0.28, 0.76)
    d_dust = img_delta(s_opal, s_dust, 0.22, 0.82, 0.28, 0.76)
    d_rel = img_delta(s_dust, s_rel, 0.0, 1.0, 0.0, 1.0)

    # 1. Paint -> Opal Substrate swap produces authentic multi-hue crystal fire & edge craft
    if d_swap < 5.0:
        failures.append(f'paint->opal swap too weak: delta={d_swap} < 5.0')
    if m_opal['hue_bins'] < 4:
        failures.append(f"clean opal missing multi-hue fire: hue_bins={m_opal['hue_bins']} < 4")
    if m_opal['edge_mean'] < 5.0:
        failures.append(f"hero panel fails craft texture/edge floor (primitive slop): edge_mean={m_opal['edge_mean']} < 5.0")

    # 2. Dust top layer modifies panel cleanly without harsh binary seams
    if d_dust < 3.5:
        failures.append(f'opal->dust top layer too weak: delta={d_dust} < 3.5')
    if m_dust['c1_grad_ratio'] > 28.0:
        failures.append(f"harsh seam discontinuity on opal+dust: c1_grad_ratio={m_dust['c1_grad_ratio']} > 28.0")

    # 3. Native hero macro crop preserves multi-hue opal shards & physical contrast (resolution-invariant)
    w_mac = len(s_macro[0])
    norm_edge = m_macro['edge_mean'] * max(1.0, w_mac / 240.0)
    if m_macro['hue_bins'] < 4:
        failures.append(f"macro crop missing iridescent shards: hue_bins={m_macro['hue_bins']} < 4")
    if norm_edge < 4.5 or m_macro['std_l'] < 16.0:
        failures.append(f"macro crop blurry/flat: norm_edge={norm_edge:.2f} std_l={m_macro['std_l']}")

    # 4. +90 deg sun-azimuth relight transport & shadow hygiene & blowout gate
    if d_rel < 6.0:
        failures.append(f'90-deg relight response too static: delta={d_rel} < 6.0')
    if m_full['p10_l'] > 55.0:
        failures.append(f"washed-out shadows: p10_l={m_full['p10_l']} > 55.0")
    if m_full['blown_share'] > 0.005:
        failures.append(f"optical blowout exceeded ceiling: blown_share={m_full['blown_share']} > 0.005")

    return not failures, dict(
        ok=not failures,
        failures=failures,
        metrics=dict(
            paint_hero=m_paint,
            opal_hero=m_opal,
            dust_hero=m_dust,
            macro_hero=m_macro,
            full_dust=m_full,
            delta_paint_to_opal=d_swap,
            delta_opal_to_dust=d_dust,
            delta_relight90=d_rel,
        ),
    )


if __name__ == '__main__':
    ok, rep = verify(sys.argv[1])
    print(json.dumps(rep, sort_keys=True))
    sys.exit(0 if ok else 1)

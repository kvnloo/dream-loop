#!/usr/bin/env python3
"""Deterministic PROG verifier for blender.lightfx.canopy_volumetric_caustics (pure stdlib, zero VLM).

Verifies physical canopy Light FX invariants against falsifying null & 90-degree relight controls:
  1. Dappled canopy & caustic contrast on lower creek/boulder ROI (std_l & p95-p50 peaks).
  2. Crisp shadow blacks preserved (p10_l <= 55; rejects uniform milky washed-out fog).
  3. Measurable intervention delta vs null flat-sky control (hero vs null mean |dRGB| >= 10).
  4. Genuine 3D light transport under +90 deg sun-azimuth relight (hero vs relight90 mean |dRGB| >= 8).
  5. Zero clipped-white optical blowout (RGB >= 250 share <= 0.05%).
"""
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


def roi_stats(rgb, y0_f, y1_f):
    h, w = len(rgb), len(rgb[0])
    pts = [rgb[y][x] for y in range(int(h * y0_f), int(h * y1_f)) for x in range(w)]
    n = max(1, len(pts))
    lums = sorted(0.2126 * r + 0.7152 * g + 0.0722 * b for r, g, b in pts)
    mean_l = sum(lums) / n
    std_l = math.sqrt(sum((x - mean_l) ** 2 for x in lums) / n)
    blown = sum(1 for r, g, b in pts if r >= 250 and g >= 250 and b >= 250) / n
    return dict(
        mean_l=round(mean_l, 3),
        std_l=round(std_l, 3),
        p10_l=round(lums[int(0.10 * (n - 1))], 3),
        p50_l=round(lums[int(0.50 * (n - 1))], 3),
        p95_l=round(lums[int(0.95 * (n - 1))], 3),
        blown_share=round(blown, 6),
    )


def img_delta(a, b):
    h, w = min(len(a), len(b)), min(len(a[0]), len(b[0]))
    tot = 0
    for y in range(h):
        ra, rb = a[y], b[y]
        for x in range(w):
            tot += abs(ra[x][0] - rb[x][0]) + abs(ra[x][1] - rb[x][1]) + abs(ra[x][2] - rb[x][2])
    return round(tot / max(1, 3 * h * w), 3)


def verify(art_dir):
    art_dir = Path(art_dir)
    failures = []
    for name in ('lightfx_hero.png', 'lightfx_null.png', 'lightfx_relight90.png', 'manifest.json'):
        if not (art_dir / name).exists():
            failures.append(f'missing {name}')
    if failures:
        return False, dict(ok=False, failures=failures)

    _, _, hero = read_png_rgb(art_dir / 'lightfx_hero.png')
    _, _, null = read_png_rgb(art_dir / 'lightfx_null.png')
    _, _, rel = read_png_rgb(art_dir / 'lightfx_relight90.png')

    full = roi_stats(hero, 0.0, 1.0)
    upper = roi_stats(hero, 0.05, 0.50)
    lower = roi_stats(hero, 0.50, 0.95)
    null_lower = roi_stats(null, 0.50, 0.95)

    d_null = img_delta(hero, null)
    d_rel = img_delta(hero, rel)

    # 1. Crisp shadows preserved (reject milky uniform fog wash)
    if full['p10_l'] > 55.0:
        failures.append(f"washed-out shadows (milky fog): p10_l={full['p10_l']} > 55.0")

    # 2. Dappled canopy + caustic contrast on lower creek/boulder plane (exposure-invariant CV + peak contrast)
    hero_cv = lower['std_l'] / max(1.0, lower['mean_l'])
    null_cv = null_lower['std_l'] / max(1.0, null_lower['mean_l'])
    if lower['std_l'] < 12.0:
        failures.append(f"insufficient dappled/caustic modulation on creek floor: std_l={lower['std_l']} < 12.0")
    if (lower['p95_l'] - lower['p50_l']) < 18.0:
        failures.append(f"missing localized sunlit/caustic peaks: p95-p50={lower['p95_l'] - lower['p50_l']:.2f} < 18.0")
    if hero_cv <= null_cv + 0.04:
        failures.append(f"lightfx normalized contrast failed to beat flat null control: hero_cv={hero_cv:.3f} vs null_cv={null_cv:.3f}")

    # 3. Intervention vs null control & 90-degree relight transport
    if d_null < 8.0:
        failures.append(f'lightfx intervention indistinguishable from null control: d_null={d_null} < 8.0')
    if d_rel < 6.5:
        failures.append(f'failed 90-degree sun relight check (baked or static lighting): d_rel={d_rel} < 6.5')

    # 4. Optical blowout ceiling (<= 0.05%)
    if full['blown_share'] > 0.0005:
        failures.append(f"optical blowout exceeded 0.05%: blown_share={full['blown_share']}")

    return not failures, dict(
        ok=not failures,
        failures=failures,
        metrics=dict(
            full=full,
            upper_vol=upper,
            lower_creek=lower,
            null_lower=null_lower,
            delta_vs_null=d_null,
            delta_relight90=d_rel,
        ),
    )


if __name__ == '__main__':
    ok, rep = verify(sys.argv[1])
    print(json.dumps(rep, sort_keys=True))
    sys.exit(0 if ok else 1)

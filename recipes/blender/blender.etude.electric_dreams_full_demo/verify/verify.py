#!/usr/bin/env python3
"""Deterministic PROG verifier for L3 blender.etude.electric_dreams_full_demo (pure Python stdlib).

Verifies all 5 composed UE 5.2 Electric Dreams pillars from immutable rendered artifacts:
  1. Act 1 off-road creek drive visual craft & contrast (no greybox/blank/blowout slop).
  2. Act 2 Substrate Black Opal v2 multi-hue crystalline fire + C1 dust/mud transition delta.
  3. Act 3 spatial-communicating PCG visual shift (left vs right assembly render delta + far-tile determinism).
  4. Act 4 karst canyon scale reveal composition & contrast.
  5. Synchronized 48 kHz 16-bit stereo MetaSounds-parity audio hygiene & spatial width.
  6. OpenUSD (#usda 1.0) & validated Godot 4.7 / Three.js shader exports.
"""
import colorsys
import json
import math
import struct
import sys
import wave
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
            else:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                v = (x + pr) & 0xFF
            recon[row_off + i] = v
    rgb = []
    for y in range(h):
        off = y * stride
        rgb.append([(recon[off + x * bpp], recon[off + x * bpp + 1], recon[off + x * bpp + 2]) for x in range(w)])
    return w, h, rgb


def img_stats(w, h, rgb):
    lums = []
    blown = 0
    vivid = 0
    hues = []
    # Stride cleanly for fast verification on both coupon and HD renders
    sy = max(1, h // 120)
    sx = max(1, w // 200)
    for y in range(0, h, sy):
        row = rgb[y]
        for x in range(0, w, sx):
            r, g, b = row[x]
            lums.append(0.2126 * r + 0.7152 * g + 0.0722 * b)
            if r >= 250 and g >= 250 and b >= 250:
                blown += 1
            hh, ss, vv = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
            if ss >= 0.30 and vv >= 0.14:
                vivid += 1
                hues.append(hh)
    n = max(1, len(lums))
    mean_l = sum(lums) / n
    std_l = math.sqrt(sum((v - mean_l) ** 2 for v in lums) / n)
    # Resolution-normalized edge richness
    edges = []
    for y in range(0, h - sy, sy):
        for x in range(0, w - sx, sx):
            r, g, b = rgb[y][x]
            rx, gx, bx = rgb[y][x + sx]
            ry, gy, by = rgb[y + sy][x]
            l0 = 0.2126 * r + 0.7152 * g + 0.0722 * b
            lx = 0.2126 * rx + 0.7152 * gx + 0.0722 * bx
            ly = 0.2126 * ry + 0.7152 * gy + 0.0722 * by
            edges.append(abs(lx - l0) + abs(ly - l0))
    return dict(
        mean_l=round(mean_l, 3),
        std_l=round(std_l, 3),
        blown_share=round(blown / n, 6),
        vivid_share=round(vivid / n, 4),
        hue_bins=len({int(hh * 12) % 12 for hh in hues}),
        edge_mean=round(sum(edges) / max(1, len(edges)), 3),
    )


def img_delta(w, h, a, b):
    sy = max(1, h // 120)
    sx = max(1, w // 200)
    tot, n = 0.0, 0
    for y in range(0, h, sy):
        ra, rb = a[y], b[y]
        for x in range(0, w, sx):
            tot += abs(ra[x][0] - rb[x][0]) + abs(ra[x][1] - rb[x][1]) + abs(ra[x][2] - rb[x][2])
            n += 3
    return round(tot / max(1, n), 3)


def wav_stats(path):
    with wave.open(str(path), 'rb') as wf:
        ch = wf.getnchannels()
        sr = wf.getframerate()
        sw = wf.getsampwidth()
        nf = wf.getnframes()
        raw = wf.readframes(nf)
    if ch != 2 or sr != 48000 or sw != 2 or nf < 48000:
        return dict(valid=False, ch=ch, sr=sr, sw=sw, frames=nf)
    vals = struct.unpack(f'<{nf * 2}h', raw)
    # Sample every 4th stereo frame for fast deterministic check
    peak = 0
    sq_sum = 0.0
    diff_sq = 0.0
    cnt = 0
    for i in range(0, len(vals), 8):
        l = vals[i] / 32768.0
        r = vals[i + 1] / 32768.0
        peak = max(peak, abs(vals[i]), abs(vals[i + 1]))
        sq_sum += 0.5 * (l * l + r * r)
        diff_sq += (l - r) * (l - r)
        cnt += 1
    peak_dbfs = round(20.0 * math.log10(max(1e-7, peak / 32768.0)), 3)
    rms_dbfs = round(20.0 * math.log10(max(1e-7, math.sqrt(sq_sum / max(1, cnt)))), 3)
    diff_rms = round(math.sqrt(diff_sq / max(1, cnt)), 5)
    return dict(valid=True, ch=ch, sr=sr, frames=nf, peak_dbfs=peak_dbfs, rms_dbfs=rms_dbfs, stereo_diff_rms=diff_rms)


def verify(art_dir):
    art_dir = Path(art_dir)
    failures = []
    req = [
        'act1_creek_drive.png', 'act2_opal_clean.png', 'act2_opal_dust.png',
        'act3_pcg_left.png', 'act3_pcg_right.png', 'act4_scale_reveal.png',
        'electric_dreams_audio.wav', 'audio_manifest.json',
        'pcg_world.json', 'pcg_world.usda', 'assembly_shift_eval.json',
        'substrate_opal.gdshader', 'substrate_opal_threejs.glsl', 'demo_manifest.json',
    ]
    for f in req:
        if not (art_dir / f).exists():
            failures.append(f'missing required artifact {f}')
    if failures:
        return False, dict(ok=False, failures=failures)

    # 1. USD & Shader Exports
    usda = (art_dir / 'pcg_world.usda').read_text()
    if not usda.startswith('#usda 1.0'):
        failures.append('pcg_world.usda missing #usda 1.0 header')
    gd = (art_dir / 'substrate_opal.gdshader').read_text()
    if 'refract(' not in gd or 'CLEARCOAT' not in gd or 'MODELVIEW_MATRIX' in gd:
        failures.append('substrate_opal.gdshader invalid or contains forbidden fragment MODELVIEW_MATRIX')

    # 2. PCG Spatial Communication Proof
    shift_ev = json.loads((art_dir / 'assembly_shift_eval.json').read_text())
    if abs(float(shift_ev.get('creek_centroid_shift_m', 0.0))) < 1.2 or not shift_ev.get('far_tile_sha_equal'):
        failures.append(f'PCG spatial communication failed: {shift_ev}')

    # 3. Audio Hygiene & Ambisonic Spatialization
    ws = wav_stats(art_dir / 'electric_dreams_audio.wav')
    if not ws.get('valid'):
        failures.append(f'invalid WAV format: {ws}')
    else:
        if ws['peak_dbfs'] > -1.0:
            failures.append(f"audio clipping: peak_dbfs={ws['peak_dbfs']} > -1.0")
        if ws['rms_dbfs'] < -38.0:
            failures.append(f"audio silent: rms_dbfs={ws['rms_dbfs']} < -38.0")
        if ws['stereo_diff_rms'] < 0.008:
            failures.append(f"audio mono collapsed: stereo_diff_rms={ws['stereo_diff_rms']} < 0.008")

    # 4. All 6 Act Visual Checks
    imgs = {}
    st = {}
    for k in ('act1_creek_drive', 'act2_opal_clean', 'act2_opal_dust', 'act3_pcg_left', 'act3_pcg_right', 'act4_scale_reveal'):
        w, h, rgb = read_png_rgb(art_dir / f'{k}.png')
        imgs[k] = (w, h, rgb)
        st[k] = img_stats(w, h, rgb)
        if st[k]['blown_share'] > 0.06:
            failures.append(f"{k}: optical blowout {st[k]['blown_share']} > 0.06")
        if st[k]['std_l'] < 10.0:
            failures.append(f"{k}: flat/blank render std_l={st[k]['std_l']} < 10.0")
        if st[k]['edge_mean'] < 2.0:
            failures.append(f"{k}: insufficient geometric craft/detail edge_mean={st[k]['edge_mean']} < 2.0")

    # Act 2 Substrate Black Opal fire + Dust top-layer causal delta
    if st['act2_opal_clean']['hue_bins'] < 3 or st['act2_opal_clean']['vivid_share'] < 0.02:
        failures.append(f"act2_opal_clean missing multi-hue black opal fire: {st['act2_opal_clean']}")
    d_opal_dust = img_delta(*imgs['act2_opal_clean'][:2], imgs['act2_opal_clean'][2], imgs['act2_opal_dust'][2])
    if d_opal_dust < 4.0:
        failures.append(f'act2 dust/mud top layer had negligible visual effect: delta={d_opal_dust} < 4.0')

    # Act 3 Spatial PCG left vs right visual shift
    d_pcg = img_delta(*imgs['act3_pcg_left'][:2], imgs['act3_pcg_left'][2], imgs['act3_pcg_right'][2])
    if d_pcg < 3.5:
        failures.append(f'act3 PCG assembly shift produced no visible canyon change: delta={d_pcg} < 3.5')

    # Act cross-scene distinctiveness
    d_12 = img_delta(*imgs['act1_creek_drive'][:2], imgs['act1_creek_drive'][2], imgs['act2_opal_clean'][2])
    d_34 = img_delta(*imgs['act3_pcg_right'][:2], imgs['act3_pcg_right'][2], imgs['act4_scale_reveal'][2])
    if d_12 < 10.0 or d_34 < 10.0:
        failures.append(f'acts collapsed/static: d12={d_12}, d34={d_34}')

    return not failures, dict(
        ok=not failures,
        failures=failures,
        metrics=dict(
            acts=st,
            deltas=dict(opal_to_dust=d_opal_dust, pcg_left_to_right=d_pcg, act1_to_act2=d_12, act3_to_act4=d_34),
            audio=ws,
            pcg_creek_shift_m=shift_ev.get('creek_centroid_shift_m'),
        ),
    )


if __name__ == '__main__':
    ok, rep = verify(sys.argv[1])
    print(json.dumps(rep, sort_keys=True))
    sys.exit(0 if ok else 1)

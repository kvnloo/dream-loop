#!/usr/bin/env python3
"""MetaSounds-parity 4-wheel EV motor, creek foley, and 1st-order Ambisonics DSP synthesizer.

Usage:
    python3.12 impl/motor_ambisonics.py <in_dir> <out_dir>

Reads <in_dir>/params.json and optional <in_dir>/telemetry.json (60 Hz 4-wheel vehicle telemetry).
Writes deterministic 48 kHz 16-bit stereo WAV (<out_dir>/electric_dreams_audio.wav) and
<out_dir>/audio_manifest.json using pure Python 3.12 standard library only.
"""
import array
import json
import math
import random
import sys
import wave
from pathlib import Path

LUT_SIZE = 32768
LUT_MASK = LUT_SIZE - 1
INV_SQRT2 = 0.7071067811865476
TWO_PI = 2.0 * math.pi
BLOCK_SIZE = 64

# Precomputed sine lookup table (32768 entries -> < -85 dB phase quantization floor)
SIN_LUT = [math.sin(TWO_PI * i / LUT_SIZE) for i in range(LUT_SIZE)]


def _interp_curve(curve, t):
    """Piecewise-linear interpolation over sorted [[t, val], ...] points."""
    if not curve:
        return 1800.0
    if t <= curve[0][0]:
        return float(curve[0][1])
    if t >= curve[-1][0]:
        return float(curve[-1][1])
    lo = 0
    hi = len(curve) - 1
    while lo + 1 < hi:
        mid = (lo + hi) >> 1
        if curve[mid][0] <= t:
            lo = mid
        else:
            hi = mid
    t0, v0 = curve[lo]
    t1, v1 = curve[hi]
    if t1 <= t0:
        return float(v1)
    u = (t - t0) / (t1 - t0)
    return float(v0 + u * (v1 - v0))


def _smoothstep(edge0, edge1, x):
    if edge1 <= edge0:
        return 1.0 if x >= edge1 else 0.0
    u = (x - edge0) / (edge1 - edge0)
    if u <= 0.0:
        return 0.0
    if u >= 1.0:
        return 1.0
    return u * u * (3.0 - 2.0 * u)


def _encode_b_gains(az_deg, el_deg=0.0):
    """ACN/SN3D 1st-order Ambisonics encoding weights (W, X, Y, Z).

    Convention: az_deg > 0 is right of forward (+X front, +Y left, +Z up).
    """
    az = math.radians(az_deg)
    el = math.radians(el_deg)
    ce = math.cos(el)
    return (
        INV_SQRT2,
        math.cos(az) * ce,
        -math.sin(az) * ce,
        math.sin(el),
    )


def _parse_rock_impacts(raw_impacts):
    out = []
    if not raw_impacts:
        return out
    for item in raw_impacts:
        if isinstance(item, dict):
            t = float(item.get('t', item.get('time', item.get('time_s', 0.0))))
            inten = float(item.get('intensity', item.get('impulse', item.get('gain', 0.7))))
            out.append((t, max(0.05, min(1.5, inten))))
        elif isinstance(item, (list, tuple)) and len(item) >= 2:
            out.append((float(item[0]), max(0.05, min(1.5, float(item[1])))))
    out.sort(key=lambda x: x[0])
    return out


def _longest_span(times, flags, min_len=0.25):
    """Find longest contiguous time span [t0, t1] where flags[i] is True."""
    best = None
    best_len = -1.0
    start = None
    for i, fl in enumerate(flags):
        if fl and start is None:
            start = times[i]
        elif not fl and start is not None:
            end = times[i - 1]
            if end - start > best_len:
                best_len = end - start
                best = [round(start, 4), round(end, 4)]
            start = None
    if start is not None:
        end = times[-1]
        if end - start > best_len:
            best_len = end - start
            best = [round(start, 4), round(end, 4)]
    if best is not None and best_len >= min_len:
        return best
    return None


def _derive_dry_window(duration_s, creek_window):
    c0, c1 = float(creek_window[0]), float(creek_window[1])
    margin = 0.12
    cand_a = [0.08, max(0.08, c0 - margin)]
    cand_b = [min(duration_s - 0.08, c1 + margin), duration_s - 0.08]
    len_a = cand_a[1] - cand_a[0]
    len_b = cand_b[1] - cand_b[0]
    if len_a >= len_b and len_a >= 0.25:
        return [round(cand_a[0], 4), round(cand_a[1], 4)]
    if len_b >= 0.25:
        return [round(cand_b[0], 4), round(cand_b[1], 4)]
    if c0 >= duration_s - c1:
        return [0.05, max(0.30, c0 - 0.04)]
    return [min(duration_s - 0.30, c1 + 0.04), duration_s - 0.05]


def _load_telemetry(telem_path):
    """Load 60 Hz vehicle telemetry (godot.vehicle.jolt_offroad schema)."""
    raw = json.loads(telem_path.read_text())
    hz = 60.0
    top_impacts = []
    if isinstance(raw, list):
        frames = raw
    elif isinstance(raw, dict):
        hz = float(raw.get('hz', raw.get('fps', raw.get('sample_rate_hz', 60.0))))
        frames = raw.get('frames', raw.get('samples', raw.get('timeline', [])))
        top_impacts = _parse_rock_impacts(raw.get('rock_impacts', []))
    else:
        return None
    if not frames:
        return None

    parsed = []
    frame_impacts = list(top_impacts)
    wheel_keys = ('FL', 'FR', 'RL', 'RR')
    for idx, fr in enumerate(frames):
        if not isinstance(fr, dict):
            continue
        t = float(fr.get('t', fr.get('time', fr.get('time_s', idx / max(1.0, hz)))))
        wheels_raw = fr.get('wheels')
        rpms = []
        w_slips = []
        w_subs = []
        if isinstance(wheels_raw, list) and len(wheels_raw) >= 4:
            for w in wheels_raw[:4]:
                if isinstance(w, dict):
                    rpms.append(abs(float(w.get('rpm', fr.get('rpm', 1800.0)))))
                    if 'slip' in w:
                        w_slips.append(abs(float(w['slip'])))
                    if 'submersion' in w:
                        w_subs.append(max(0.0, min(1.0, float(w['submersion']))))
                else:
                    rpms.append(abs(float(w)))
        elif isinstance(wheels_raw, dict):
            for k in wheel_keys:
                w = wheels_raw.get(k, wheels_raw.get(k.lower(), {}))
                if isinstance(w, dict):
                    rpms.append(abs(float(w.get('rpm', fr.get('rpm', 1800.0)))))
                    if 'slip' in w:
                        w_slips.append(abs(float(w['slip'])))
                    if 'submersion' in w:
                        w_subs.append(max(0.0, min(1.0, float(w['submersion']))))
                else:
                    rpms.append(abs(float(w)) if isinstance(w, (int, float)) else abs(float(fr.get('rpm', 1800.0))))
        else:
            base_rpm = abs(float(fr.get('rpm', 1800.0)))
            rpms = [base_rpm * 0.997, base_rpm * 1.003, base_rpm * 0.9985, base_rpm * 1.0015]

        slip_raw = fr.get('slip')
        if isinstance(slip_raw, (list, tuple)) and slip_raw:
            slip = sum(abs(float(x)) for x in slip_raw) / len(slip_raw)
        elif isinstance(slip_raw, (int, float)):
            slip = abs(float(slip_raw))
        elif w_slips:
            slip = sum(w_slips) / len(w_slips)
        else:
            slip = 0.25
        slip = max(0.0, min(1.0, slip))

        sub_raw = fr.get('submersion')
        if isinstance(sub_raw, (list, tuple)) and sub_raw:
            sub = max(max(0.0, min(1.0, float(x))) for x in sub_raw)
        elif isinstance(sub_raw, (int, float)):
            sub = max(0.0, min(1.0, float(sub_raw)))
        elif w_subs:
            sub = max(w_subs)
        else:
            sub = 0.0

        speed_ms = abs(float(fr.get('speed_ms', fr.get('speed', (sum(rpms) / 4.0) / 300.0))))

        if 'rock_impact' in fr and fr['rock_impact']:
            val = fr['rock_impact']
            inten = float(val) if isinstance(val, (int, float)) and not isinstance(val, bool) else 0.75
            if inten > 0.05:
                frame_impacts.append((t, max(0.05, min(1.5, inten))))
        if 'rock_impacts' in fr and isinstance(fr['rock_impacts'], list):
            frame_impacts.extend(_parse_rock_impacts(fr['rock_impacts']))

        parsed.append((t, rpms[0], rpms[1], rpms[2], rpms[3], slip, sub, speed_ms))

    if not parsed:
        return None
    parsed.sort(key=lambda row: row[0])
    # Physical EV reduction gearbox coupling: if telemetry reports wheel-hub RPM (< 900 RPM peak,
    # e.g. Rivian R1T tire omega * 60 / 2pi from jolt_offroad), map through 12.6:1 reduction gear
    # plus 960 RPM inverter carrier floor so motor inverter f0 = motor_rpm * 0.25 sits in [240..2000 Hz].
    max_rpm = max(max(row[1], row[2], row[3], row[4]) for row in parsed)
    if max_rpm < 900.0:
        gear_ratio = 12.6
        idle_rpm = 960.0
        parsed = [
            (
                row[0],
                idle_rpm + row[1] * gear_ratio,
                idle_rpm + row[2] * gear_ratio,
                idle_rpm + row[3] * gear_ratio,
                idle_rpm + row[4] * gear_ratio,
                row[5],
                row[6],
                row[7],
            )
            for row in parsed
        ]
    # Deduplicate impacts closer than 30 ms
    frame_impacts.sort(key=lambda x: x[0])
    dedup_impacts = []
    for imp in frame_impacts:
        if not dedup_impacts or (imp[0] - dedup_impacts[-1][0]) >= 0.03:
            dedup_impacts.append(imp)
    return {
        'frames': parsed,
        'rock_impacts': dedup_impacts,
        'duration_s': max(0.5, parsed[-1][0]),
    }


def _sample_telemetry(frames, t):
    """Interpolate (rpm_fl, rpm_fr, rpm_rl, rpm_rr, slip, submersion, speed_ms) at time t."""
    if t <= frames[0][0]:
        f = frames[0]
        return f[1], f[2], f[3], f[4], f[5], f[6], f[7]
    if t >= frames[-1][0]:
        f = frames[-1]
        return f[1], f[2], f[3], f[4], f[5], f[6], f[7]
    lo = 0
    hi = len(frames) - 1
    while lo + 1 < hi:
        mid = (lo + hi) >> 1
        if frames[mid][0] <= t:
            lo = mid
        else:
            hi = mid
    a = frames[lo]
    b = frames[hi]
    dt = b[0] - a[0]
    u = (t - a[0]) / dt if dt > 1e-9 else 0.0
    om = 1.0 - u
    return (
        a[1] * om + b[1] * u,
        a[2] * om + b[2] * u,
        a[3] * om + b[3] * u,
        a[4] * om + b[4] * u,
        a[5] * om + b[5] * u,
        a[6] * om + b[6] * u,
        a[7] * om + b[7] * u,
    )


def _stamp_rock_impacts(bW, bX, bY, bZ, rock_impacts, sample_rate, rng):
    """Synthesize damped 3-mode rock clatter (180 + 520 + 1150 Hz) into B-format buffers."""
    n_samples = len(bW)
    lut = SIN_LUT
    mask = LUT_MASK
    lut_per_hz = LUT_SIZE / float(sample_rate)
    inv_sr = 1.0 / float(sample_rate)

    for idx_imp, (t_imp, intensity) in enumerate(rock_impacts):
        start = int(t_imp * sample_rate)
        if start < 0 or start >= n_samples:
            continue
        dur_n = min(int(0.22 * sample_rate), n_samples - start)
        if dur_n <= 8:
            continue
        az = (-34.0 if (idx_imp & 1) == 0 else 36.0) + rng.uniform(-12.0, 12.0)
        gw, gx, gy, gz = _encode_b_gains(az, -18.0)
        pitch_var = rng.uniform(0.94, 1.06)

        inc1 = (180.0 * pitch_var) * lut_per_hz
        inc2 = (520.0 * pitch_var) * lut_per_hz
        inc3 = (1150.0 * pitch_var) * lut_per_hz
        dec1 = math.exp(-inv_sr / 0.058)
        dec2 = math.exp(-inv_sr / 0.032)
        dec3 = math.exp(-inv_sr / 0.015)
        dec_tr = math.exp(-inv_sr / 0.0045)

        e1 = 0.145 * intensity
        e2 = 0.088 * intensity
        e3 = 0.048 * intensity
        etr = 0.095 * intensity
        p1 = p2 = p3 = 0.0
        ns = (rng.randrange(1, 0x7FFFFFFF) ^ (idx_imp * 2654435761)) & 0xFFFFFFFF

        for k in range(dur_n):
            ns = (ns * 1664525 + 1013904223) & 0xFFFFFFFF
            white = (ns * 4.656612873077393e-10) - 1.0
            s = (
                e1 * lut[int(p1) & mask]
                + e2 * lut[int(p2) & mask]
                + e3 * lut[int(p3) & mask]
                + etr * white
            )
            pos = start + k
            bW[pos] += s * gw
            bX[pos] += s * gx
            bY[pos] += s * gy
            bZ[pos] += s * gz
            p1 += inc1
            p2 += inc2
            p3 += inc3
            e1 *= dec1
            e2 *= dec2
            e3 *= dec3
            etr *= dec_tr


def _stamp_bird_chirps(bW, bX, bY, bZ, duration_s, sample_rate, jungle_gain, rng):
    """Synthesize echoing off-axis jungle bird calls (-65 deg and +70 deg) into B-format."""
    if jungle_gain <= 1e-4:
        return
    n_samples = len(bW)
    lut = SIN_LUT
    mask = LUT_MASK
    lut_per_hz = LUT_SIZE / float(sample_rate)
    inv_sr = 1.0 / float(sample_rate)
    echo_delay = int(0.112 * sample_rate)

    # Deterministic chirp schedule spanning the full duration (keeps 2650-4700 Hz clear of motor band)
    t_cursor = rng.uniform(0.28, 0.52)
    chirp_idx = 0
    while t_cursor < duration_s - 0.30:
        az = -65.0 if (chirp_idx & 1) == 0 else 70.0
        el = rng.uniform(18.0, 32.0)
        gw, gx, gy, gz = _encode_b_gains(az, el)
        # Opposite canyon wall echo (-8 dB)
        ew, ex, ey, ez = _encode_b_gains(-az * 0.85, el * 0.5)
        echo_scale = 0.40

        call_len_s = rng.uniform(0.11, 0.17)
        dur_n = int(call_len_s * sample_rate)
        start = int(t_cursor * sample_rate)
        f_start = rng.uniform(2900.0, 3900.0)
        f_end = f_start + rng.uniform(-750.0, 850.0)
        f_end = max(2700.0, min(4750.0, f_end))
        vib_rate = rng.uniform(22.0, 36.0) * lut_per_hz
        vib_depth = rng.uniform(65.0, 140.0)
        amp = 0.19 * jungle_gain * rng.uniform(0.75, 1.15)

        ph = 0.0
        ph_vib = 0.0
        inv_dur = 1.0 / max(1, dur_n)
        for k in range(dur_n):
            pos = start + k
            if pos >= n_samples:
                break
            u = k * inv_dur
            # Smooth double-syllable bird envelope
            env = math.sin(math.pi * u)
            env = env * env * (0.65 + 0.35 * math.sin(TWO_PI * 2.0 * u))
            if env < 0.0:
                env = 0.0
            freq = f_start + (f_end - f_start) * u + vib_depth * lut[int(ph_vib) & mask]
            ph += freq * lut_per_hz
            ph_vib += vib_rate
            s = amp * env * (0.86 * lut[int(ph) & mask] + 0.14 * lut[(int(ph) << 1) & mask])
            bW[pos] += s * gw
            bX[pos] += s * gx
            bY[pos] += s * gy
            bZ[pos] += s * gz
            epos = pos + echo_delay
            if epos < n_samples:
                es = s * echo_scale
                bW[epos] += es * ew
                bX[epos] += es * ex
                bY[epos] += es * ey
                bZ[epos] += es * ez

        chirp_idx += 1
        t_cursor += rng.uniform(0.75, 1.25)


def synthesize_electric_jungle_ambisonics(in_dir, out_dir):
    """Main skill entrypoint: synthesize 48 kHz 16-bit stereo WAV + audio_manifest.json."""
    in_path = Path(in_dir)
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    params_file = in_path / 'params.json'
    params = json.loads(params_file.read_text()) if params_file.is_file() else {}

    seed = int(params.get('seed', 42))
    sample_rate = int(params.get('sample_rate', 48000))
    slip_default = float(params.get('slip_level', 0.35))
    jungle_gain = float(params.get('ambisonic_jungle_gain', 0.35))
    rng = random.Random(seed)

    telem_file = in_path / 'telemetry.json'
    telemetry = _load_telemetry(telem_file) if telem_file.is_file() else None

    if telemetry is not None:
        duration_s = float(params.get('duration_s', telemetry['duration_s']))
        t_frames = telemetry['frames']
        times = [row[0] for row in t_frames]
        wet_flags = [row[6] > 0.2 for row in t_frames]
        dry_flags = [row[6] <= 0.1 for row in t_frames]
        creek_window = params.get('creek_window') or _longest_span(times, wet_flags) or [
            round(0.40 * duration_s, 4),
            round(0.75 * duration_s, 4),
        ]
        dry_window = params.get('dry_window') or _longest_span(times, dry_flags) or _derive_dry_window(
            duration_s, creek_window
        )
        rock_impacts = telemetry['rock_impacts']
        if 'rock_impacts' in params:
            rock_impacts = _parse_rock_impacts(params['rock_impacts'])
        rpm_curve = None
    else:
        duration_s = float(params.get('duration_s', 4.0))
        default_rpm = [
            [0.0, 1200.0],
            [round(0.375 * duration_s, 4), 4200.0],
            [round(0.75 * duration_s, 4), 6800.0],
            [round(duration_s, 4), 2400.0],
        ]
        rpm_curve = [[float(p[0]), float(p[1])] for p in params.get('rpm_curve', default_rpm)]
        rpm_curve.sort(key=lambda p: p[0])
        creek_window = [
            float(x)
            for x in params.get(
                'creek_window',
                [round(0.40 * duration_s, 4), round(0.75 * duration_s, 4)],
            )
        ]
        dry_window = (
            [float(x) for x in params['dry_window']]
            if 'dry_window' in params
            else _derive_dry_window(duration_s, creek_window)
        )
        if 'rock_impacts' in params:
            rock_impacts = _parse_rock_impacts(params['rock_impacts'])
        else:
            rock_impacts = []
            t_r = rng.uniform(0.35, 0.70)
            while t_r < duration_s - 0.35:
                rock_impacts.append((round(t_r, 4), round(rng.uniform(0.55, 0.95), 3)))
                t_r += rng.uniform(0.95, 1.45)

    n_samples = max(1, int(round(duration_s * sample_rate)))
    actual_duration_s = n_samples / float(sample_rate)

    # Pre-allocate sparse event B-format buffers (rock clatter + jungle bird chirps)
    bW = array.array('f', [0.0]) * n_samples
    bX = array.array('f', [0.0]) * n_samples
    bY = array.array('f', [0.0]) * n_samples
    bZ = array.array('f', [0.0]) * n_samples

    _stamp_rock_impacts(bW, bX, bY, bZ, rock_impacts, sample_rate, rng)
    _stamp_bird_chirps(bW, bX, bY, bZ, actual_duration_s, sample_rate, jungle_gain, rng)

    # Output float scratch buffers prior to studio master soft-limiter
    buf_l = array.array('f', [0.0]) * n_samples
    buf_r = array.array('f', [0.0]) * n_samples

    # Precompute static B-format encoding vectors for continuous spatial sources
    # 4-wheel EV motors (FL/FR/RL/RR)
    mw0, mx0, my0, mz0 = _encode_b_gains(-36.0, -8.0)   # FL
    mw1, mx1, my1, mz1 = _encode_b_gains(36.0, -8.0)    # FR
    mw2, mx2, my2, mz2 = _encode_b_gains(-26.0, -6.0)   # RL
    mw3, mx3, my3, mz3 = _encode_b_gains(26.0, -6.0)    # RR

    # Creek splash left/right wheel wells + deep bow wave
    swl_w, swl_x, swl_y, swl_z = _encode_b_gains(-42.0, -12.0)
    swr_w, swr_x, swr_y, swr_z = _encode_b_gains(45.0, -12.0)
    sd_w, sd_x, sd_y, sd_z = _encode_b_gains(0.0, -18.0)

    # Tire gravel left/right wheel tracks
    gl_w, gl_x, gl_y, gl_z = _encode_b_gains(-30.0, -22.0)
    gr_w, gr_x, gr_y, gr_z = _encode_b_gains(30.0, -22.0)

    # Ambisonic jungle chorus (+55 deg), canyon stream (-40 deg) + opposite wall reflection (+48 deg)
    cic_w, cic_x, cic_y, cic_z = _encode_b_gains(55.0, 15.0)
    str_w, str_x, str_y, str_z = _encode_b_gains(-40.0, -10.0)
    sref_w, sref_x, sref_y, sref_z = _encode_b_gains(48.0, -4.0)

    # Phase accumulators (in LUT units 0..LUT_SIZE): central HV inverter + 4 wheel-hub motors
    ph_inv = 0.0
    ph_fl = rng.uniform(0.0, LUT_SIZE)
    ph_fr = rng.uniform(0.0, LUT_SIZE)
    ph_rl = rng.uniform(0.0, LUT_SIZE)
    ph_rr = rng.uniform(0.0, LUT_SIZE)
    ph_pwm = 0.0
    inc_pwm = 4800.0 * (LUT_SIZE / float(sample_rate))

    # Cicada carriers (4400 Hz + 5150 Hz) + 14 Hz stridulation pulse
    ph_c1 = rng.uniform(0.0, LUT_SIZE)
    ph_c2 = rng.uniform(0.0, LUT_SIZE)
    ph_cp = rng.uniform(0.0, LUT_SIZE)
    inc_c1 = 4400.0 * (LUT_SIZE / float(sample_rate))
    inc_c2 = 5150.0 * (LUT_SIZE / float(sample_rate))
    inc_cp = 14.2 * (LUT_SIZE / float(sample_rate))

    # 2-pole State Variable Filter (Chamberlin SVF) states: (lp, bp)
    spl_l_lp = spl_l_bp = 0.0
    spl_h_lp = spl_h_bp = 0.0
    rush_lp = rush_bp = 0.0
    grav_l_lp = grav_l_bp = 0.0
    grav_r_lp = grav_r_bp = 0.0
    wind_lp = wind_bp = 0.0
    strm_lp = strm_bp = 0.0

    # Stream opposite-wall reflection delay line (~19 ms -> power-of-2 ring size 1024)
    sref_delay = min(1000, max(32, int(round(0.019 * sample_rate))))
    sref_ring = [0.0] * 1024
    sref_pos = 0

    # Binaural decoder state: 1-pole head-shadow ILD crossover on Y + fractional-sample ITD ring
    y_lp = 0.0
    y_xover_alpha = min(0.5, TWO_PI * 700.0 / float(sample_rate))
    shad_alpha = min(0.5, TWO_PI * 1650.0 / float(sample_rate))
    shad_l = 0.0
    shad_r = 0.0
    # Woodworth head-width ITD delay (~0.382 ms -> 18.35 samples at 48 kHz)
    itd_delay_f = 0.0003823 * sample_rate
    itd_d_int = int(itd_delay_f)
    itd_frac = itd_delay_f - itd_d_int
    itd_om_frac = 1.0 - itd_frac
    itd_ring_l = [0.0] * 64
    itd_ring_r = [0.0] * 64
    itd_pos = 0

    # 1-pole DC blocker state
    dc_r = 0.9992
    dc_xl = dc_yl = 0.0
    dc_xr = dc_yr = 0.0

    # Fast deterministic LCG noise states (seeded from rng)
    ns1 = rng.randrange(1, 0x7FFFFFFF)
    ns2 = rng.randrange(1, 0x7FFFFFFF)
    ns3 = rng.randrange(1, 0x7FFFFFFF)
    pebble_env_l = 0.0
    pebble_env_r = 0.0

    # Local bindings for CPython inner-loop speed
    lut = SIN_LUT
    mask = LUT_MASK
    lut_per_hz = LUT_SIZE / float(sample_rate)
    inv_sr = 1.0 / float(sample_rate)
    pi_over_sr = math.pi * inv_sr
    int_ = int
    sin_ = math.sin
    cos_ = math.cos
    c0, c1 = creek_window[0], creek_window[1]
    prev_mean_rpm = None
    raw_peak = 0.0

    # Pre-sample 10 Hz RPM reference curve for manifest
    rpm_ref_curve = []
    n_ref = max(2, int(round(actual_duration_s * 10.0)) + 1)
    for ri in range(n_ref):
        tr = min(actual_duration_s, ri * 0.1)
        if telemetry is not None:
            r0, r1, r2, r3, _, _, _ = _sample_telemetry(telemetry['frames'], tr)
            mean_rpm = 0.25 * (r0 + r1 + r2 + r3)
        else:
            mean_rpm = _interp_curve(rpm_curve, tr)
        rpm_ref_curve.append([round(tr, 3), round(mean_rpm * 0.25, 3)])

    # Unified block-rate control + sample-rate DSP loop
    for blk in range(0, n_samples, BLOCK_SIZE):
        blk_end = blk + BLOCK_SIZE
        if blk_end > n_samples:
            blk_end = n_samples
        t = (blk + 0.5 * (blk_end - blk)) * inv_sr

        if telemetry is not None:
            rpm_fl, rpm_fr, rpm_rl, rpm_rr, slip, submersion, speed_ms = _sample_telemetry(
                telemetry['frames'], t
            )
            mean_rpm = 0.25 * (rpm_fl + rpm_fr + rpm_rl + rpm_rr)
        else:
            mean_rpm = _interp_curve(rpm_curve, t)
            slip = slip_default
            speed_ms = max(1.5, mean_rpm / 290.0)
            # C1 smooth creek entry/exit envelope with natural wake surge
            enter = _smoothstep(c0 - 0.08, c0 + 0.08, t)
            exit_ = 1.0 - _smoothstep(c1 - 0.08, c1 + 0.08, t)
            submersion = enter * exit_
            # Subtle quad-motor micro-detuning (zero-mean across 4 wheels)
            s_var = 0.0012 * slip * sin_(5.3 * t)
            rpm_fl = mean_rpm * (0.9970 + s_var)
            rpm_fr = mean_rpm * (1.0030 - s_var)
            rpm_rl = mean_rpm * (0.9985 - 0.5 * s_var)
            rpm_rr = mean_rpm * (1.0015 + 0.5 * s_var)

        if prev_mean_rpm is None:
            d_rpm = 0.0
        else:
            d_rpm = abs(mean_rpm - prev_mean_rpm) / (BLOCK_SIZE * inv_sr)
        prev_mean_rpm = mean_rpm
        torque = min(1.0, 0.22 + 0.45 * (mean_rpm / 7000.0) + 0.35 * min(1.0, d_rpm / 3500.0))

        # Motor fundamental strictly f0(t) = rpm(t) * 0.25 (central HV inverter + 4 wheel hubs)
        inc_inv = (mean_rpm * 0.25) * lut_per_hz
        inc_fl = (rpm_fl * 0.25) * lut_per_hz
        inc_fr = (rpm_fr * 0.25) * lut_per_hz
        inc_rl = (rpm_rl * 0.25) * lut_per_hz
        inc_rr = (rpm_rr * 0.25) * lut_per_hz

        h2_gain = 0.20 * (0.65 + 0.35 * torque)
        h3_gain = 0.09 * (0.50 + 0.50 * torque)
        pwm_gain = 0.055 * torque
        inv_gain = 0.21
        motor_wheel_gain = 0.044

        # Interactive creek water turbulence gains & swept resonant filter freqs
        wake_lfo = 0.86 + 0.14 * sin_(TWO_PI * 3.4 * t) * cos_(TWO_PI * 1.15 * t)
        sub_eff = submersion * wake_lfo
        splash_gain_l = 0.28 * sub_eff
        splash_gain_h = 0.26 * sub_eff
        rush_gain = 0.22 * sub_eff

        f_spl_l = 2.0 * sin_(pi_over_sr * (820.0 + 240.0 * sin_(TWO_PI * 0.72 * t)))
        f_spl_h = 2.0 * sin_(pi_over_sr * (1620.0 + 320.0 * sin_(TWO_PI * 1.07 * t + 1.1)))
        f_rush = 2.0 * sin_(pi_over_sr * (215.0 + 42.0 * sin_(TWO_PI * 0.48 * t)))
        q_spl_l = 0.62
        q_spl_h = 0.56
        q_rush = 0.68

        # Tire-gravel foley (attenuated in deep water)
        dry_contact = 1.0 - 0.55 * submersion
        gravel_gain = 0.026 * (0.35 + 0.85 * slip) * min(1.4, 0.45 + 0.06 * speed_ms) * dry_contact
        f_grav = 2.0 * sin_(pi_over_sr * (1650.0 + 420.0 * slip))
        q_grav = 0.72
        pebble_prob = int_(0xFFFFFFFF * min(0.018, 0.0012 * (0.4 + slip) * (0.5 + 0.12 * speed_ms)))

        # Jungle canopy wind drifting azimuth (+30 deg elevation)
        wind_az = math.radians(28.0 * sin_(TWO_PI * 0.19 * t + 0.4))
        ce_w = 0.8660254037844387  # cos(30 deg)
        ww_w = INV_SQRT2
        ww_x = cos_(wind_az) * ce_w
        ww_y = -sin_(wind_az) * ce_w
        ww_z = 0.5  # sin(30 deg)
        wind_gain = 0.024 * jungle_gain * (0.72 + 0.28 * sin_(TWO_PI * 0.27 * t))
        f_wind = 2.0 * sin_(pi_over_sr * (560.0 + 210.0 * sin_(TWO_PI * 0.23 * t)))

        # Tropical cicada chorus (+55 deg) slow swell
        cic_gain = 0.145 * jungle_gain * (0.70 + 0.30 * sin_(TWO_PI * 0.62 * t + 0.8))

        # Background canyon stream (-40 deg) + opposite wall reflection (+48 deg)
        strm_gain = 0.028 * jungle_gain * (1.0 + 0.35 * submersion)
        f_strm = 2.0 * sin_(pi_over_sr * (780.0 + 160.0 * sin_(TWO_PI * 0.31 * t + 0.7)))

        for i in range(blk, blk_end):
            # --- 1. 4-Wheel Independent Electric Motor Synth + Central HV Inverter Carrier ---
            ii = int_(ph_inv) & mask
            i0 = int_(ph_fl) & mask
            i1 = int_(ph_fr) & mask
            i2 = int_(ph_rl) & mask
            i3 = int_(ph_rr) & mask
            pwm_car = lut[int_(ph_pwm) & mask] * pwm_gain

            m_inv = inv_gain * (
                lut[ii] + 0.18 * h2_gain * lut[(ii << 1) & mask] + 0.06 * lut[(ii * 3) & mask]
                + pwm_car * lut[ii]
            )
            m0 = motor_wheel_gain * (
                lut[i0] + h2_gain * lut[(i0 << 1) & mask] + h3_gain * lut[(i0 * 3) & mask] + pwm_car * lut[i0]
            )
            m1 = motor_wheel_gain * (
                lut[i1] + h2_gain * lut[(i1 << 1) & mask] + h3_gain * lut[(i1 * 3) & mask] + pwm_car * lut[i1]
            )
            m2 = motor_wheel_gain * (
                lut[i2] + h2_gain * lut[(i2 << 1) & mask] + h3_gain * lut[(i2 * 3) & mask] + pwm_car * lut[i2]
            )
            m3 = motor_wheel_gain * (
                lut[i3] + h2_gain * lut[(i3 << 1) & mask] + h3_gain * lut[(i3 * 3) & mask] + pwm_car * lut[i3]
            )

            ph_inv += inc_inv
            ph_fl += inc_fl
            ph_fr += inc_fr
            ph_rl += inc_rl
            ph_rr += inc_rr
            ph_pwm += inc_pwm

            # --- Deterministic decorrelated white noise channels ---
            ns1 = (ns1 * 1664525 + 1013904223) & 0xFFFFFFFF
            ns2 = (ns2 * 22695477 + 1) & 0xFFFFFFFF
            ns3 = (ns3 * 1103515245 + 12345) & 0xFFFFFFFF
            w1 = (ns1 * 4.656612873077393e-10) - 1.0
            w2 = (ns2 * 4.656612873077393e-10) - 1.0
            w3 = (ns3 * 4.656612873077393e-10) - 1.0

            # --- 2. Interactive Creek Water Splash & Bow-Wave Rush ---
            spl_l_hp = w1 - spl_l_lp - q_spl_l * spl_l_bp
            spl_l_bp += f_spl_l * spl_l_hp
            spl_l_lp += f_spl_l * spl_l_bp

            spl_h_hp = w2 - spl_h_lp - q_spl_h * spl_h_bp
            spl_h_bp += f_spl_h * spl_h_hp
            spl_h_lp += f_spl_h * spl_h_bp

            rush_hp = w3 - rush_lp - q_rush * rush_bp
            rush_bp += f_rush * rush_hp
            rush_lp += f_rush * rush_bp

            s_wl = splash_gain_l * spl_l_bp + 0.55 * splash_gain_h * spl_h_bp
            s_wr = splash_gain_h * spl_h_bp + 0.55 * splash_gain_l * spl_l_bp
            s_rush = rush_gain * rush_bp

            # --- 3. Tire-Gravel Crunch Foley ---
            if ns1 < pebble_prob:
                pebble_env_l = 1.0
            if ns2 < pebble_prob:
                pebble_env_r = 1.0
            pebble_env_l *= 0.992
            pebble_env_r *= 0.992

            gl_hp = w1 - grav_l_lp - q_grav * grav_l_bp
            grav_l_bp += f_grav * gl_hp
            grav_l_lp += f_grav * grav_l_bp

            gr_hp = w2 - grav_r_lp - q_grav * grav_r_bp
            grav_r_bp += f_grav * gr_hp
            grav_r_lp += f_grav * grav_r_bp

            s_gl = gravel_gain * (0.45 + 1.45 * pebble_env_l) * grav_l_bp
            s_gr = gravel_gain * (0.45 + 1.45 * pebble_env_r) * grav_r_bp

            # --- 4. Ambisonic Jungle Soundscape (Wind + Cicadas + Canyon Stream + Reflection) ---
            wi_hp = w3 - wind_lp - 0.82 * wind_bp
            wind_bp += f_wind * wi_hp
            wind_lp += f_wind * wind_bp
            s_wind = wind_gain * wind_bp

            pulse = 0.5 + 0.5 * lut[int_(ph_cp) & mask]
            s_cic = cic_gain * (pulse * pulse) * (
                0.62 * lut[int_(ph_c1) & mask] + 0.38 * lut[int_(ph_c2) & mask]
            )
            ph_c1 += inc_c1
            ph_c2 += inc_c2
            ph_cp += inc_cp

            st_hp = (0.5 * (w1 - w3)) - strm_lp - 0.72 * strm_bp
            strm_bp += f_strm * st_hp
            strm_lp += f_strm * strm_bp
            s_strm = strm_gain * strm_bp

            sref_ring[sref_pos] = s_strm
            s_sref = 0.50 * sref_ring[(sref_pos - sref_delay) & 1023]
            sref_pos = (sref_pos + 1) & 1023

            # --- Accumulate 1st-Order Ambisonics B-Format (W, X, Y, Z) ---
            w_tot = (
                bW[i] + m_inv * INV_SQRT2
                + m0 * mw0 + m1 * mw1 + m2 * mw2 + m3 * mw3
                + s_wl * swl_w + s_wr * swr_w + s_rush * sd_w
                + s_gl * gl_w + s_gr * gr_w
                + s_wind * ww_w + s_cic * cic_w + s_strm * str_w + s_sref * sref_w
            )
            x_tot = (
                bX[i] + m_inv * 0.96
                + m0 * mx0 + m1 * mx1 + m2 * mx2 + m3 * mx3
                + s_wl * swl_x + s_wr * swr_x + s_rush * sd_x
                + s_gl * gl_x + s_gr * gr_x
                + s_wind * ww_x + s_cic * cic_x + s_strm * str_x + s_sref * sref_x
            )
            y_tot = (
                bY[i]
                + m0 * my0 + m1 * my1 + m2 * my2 + m3 * my3
                + s_wl * swl_y + s_wr * swr_y + s_rush * sd_y
                + s_gl * gl_y + s_gr * gr_y
                + s_wind * ww_y + s_cic * cic_y + s_strm * str_y + s_sref * sref_y
            )
            z_tot = (
                bZ[i]
                + m0 * mz0 + m1 * mz1 + m2 * mz2 + m3 * mz3
                + s_wl * swl_z + s_wr * swr_z + s_rush * sd_z
                + s_gl * gl_z + s_gr * gr_z
                + s_wind * ww_z + s_cic * cic_z + s_strm * str_z + s_sref * sref_z
            )

            # --- Binaural Stereo Decode: Frequency-dependent ILD + Fractional-Sample ITD ---
            y_lp += y_xover_alpha * (y_tot - y_lp)
            y_ild = 0.85 * y_lp + 1.52 * (y_tot - y_lp)

            base_mono = INV_SQRT2 * w_tot + 0.36 * x_tot + 0.14 * z_tot
            sl = base_mono + 0.82 * y_ild
            sr = base_mono - 0.82 * y_ild

            # Head-shadowed contralateral crossfeed with fractional-sample ITD interpolation
            shad_l += shad_alpha * (sl - shad_l)
            shad_r += shad_alpha * (sr - shad_r)
            itd_ring_l[itd_pos] = shad_l
            itd_ring_r[itd_pos] = shad_r

            d0 = (itd_pos - itd_d_int) & 63
            d1 = (d0 - 1) & 63
            cross_l = itd_ring_r[d0] * itd_om_frac + itd_ring_r[d1] * itd_frac
            cross_r = itd_ring_l[d0] * itd_om_frac + itd_ring_l[d1] * itd_frac
            itd_pos = (itd_pos + 1) & 63

            out_l = sl + 0.22 * cross_l
            out_r = sr + 0.22 * cross_r

            # --- 1-pole DC blocker ---
            yl = out_l - dc_xl + dc_r * dc_yl
            dc_xl = out_l
            dc_yl = yl

            yr = out_r - dc_xr + dc_r * dc_yr
            dc_xr = out_r
            dc_yr = yr

            buf_l[i] = yl
            buf_r[i] = yr
            al = yl if yl >= 0.0 else -yl
            ar = yr if yr >= 0.0 else -yr
            if al > raw_peak:
                raw_peak = al
            if ar > raw_peak:
                raw_peak = ar

    # --- 5. Studio Master Bus: edge fades + smooth tanh soft-limiter targeting -2.5 dBFS ---
    # ceiling = -2.0 dBFS (0.7943), drive calibrated so peak lands near -2.5 dBFS (strictly <= -1.2 dBFS)
    ceiling = 0.7943282347242815
    inv_ceiling = 1.0 / ceiling
    if raw_peak > 1e-6:
        # tanh(1.68) = 0.9329 -> 0.7943 * 0.9329 = 0.7410 (-2.60 dBFS)
        drive = min(2.4, (1.68 * ceiling) / raw_peak)
    else:
        drive = 1.0

    fade_n = min(int(0.005 * sample_rate), n_samples // 10)
    inv_fade = 1.0 / max(1, fade_n)
    pcm = array.array('h', [0]) * (n_samples * 2)

    tanh_ = math.tanh
    floor_ = math.floor
    peak_abs = 0
    sum_sq = 0
    sum_l = 0
    sum_r = 0
    sum_diff_sq = 0
    clipped = 0
    k_drive = drive * inv_ceiling

    for i in range(n_samples):
        if i < fade_n:
            g_edge = i * inv_fade
        elif i >= n_samples - fade_n:
            g_edge = (n_samples - 1 - i) * inv_fade
        else:
            g_edge = 1.0

        vl = ceiling * tanh_(buf_l[i] * g_edge * k_drive)
        vr = ceiling * tanh_(buf_r[i] * g_edge * k_drive)

        il = int_(floor_(vl * 32767.0 + 0.5))
        ir = int_(floor_(vr * 32767.0 + 0.5))
        if il > 32767:
            il = 32767
        elif il < -32767:
            il = -32767
        if ir > 32767:
            ir = 32767
        elif ir < -32767:
            ir = -32767

        pcm[i << 1] = il
        pcm[(i << 1) | 1] = ir

        ail = il if il >= 0 else -il
        air = ir if ir >= 0 else -ir
        if ail > peak_abs:
            peak_abs = ail
        if air > peak_abs:
            peak_abs = air
        if ail >= 32760:
            clipped += 1
        if air >= 32760:
            clipped += 1

        sum_l += il
        sum_r += ir
        sum_sq += il * il + ir * ir
        diff = il - ir
        sum_diff_sq += diff * diff

    # Write deterministic 48 kHz 16-bit little-endian stereo WAV
    wav_name = 'electric_dreams_audio.wav'
    wav_path = out_path / wav_name
    if sys.byteorder == 'big':
        pcm.byteswap()
    with wave.open(str(wav_path), 'wb') as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.tobytes())

    peak_dbfs = 20.0 * math.log10(peak_abs / 32768.0) if peak_abs > 0 else -120.0
    rms_norm = math.sqrt(sum_sq / (2.0 * n_samples)) / 32768.0
    rms_dbfs = 20.0 * math.log10(rms_norm) if rms_norm > 1e-12 else -120.0
    stereo_diff_rms = math.sqrt(sum_diff_sq / float(n_samples)) / 32768.0
    dc_offset = max(abs(sum_l), abs(sum_r)) / (float(n_samples) * 32768.0)

    manifest = {
        'wav_file': wav_name,
        'sample_rate': sample_rate,
        'channels': 2,
        'duration_s': round(actual_duration_s, 6),
        'frame_count': n_samples,
        'peak_dbfs': round(peak_dbfs, 4),
        'rms_dbfs': round(rms_dbfs, 4),
        'stereo_diff_rms': round(stereo_diff_rms, 6),
        'dc_offset': round(dc_offset, 6),
        'clipped_samples': clipped,
        'rpm_ref_curve': rpm_ref_curve,
        'creek_window': [round(creek_window[0], 4), round(creek_window[1], 4)],
        'dry_window': [round(dry_window[0], 4), round(dry_window[1], 4)],
        'rock_impacts_count': len(rock_impacts),
        'telemetry_driven': telemetry is not None,
        'seed': seed,
    }
    (out_path / 'audio_manifest.json').write_text(json.dumps(manifest, sort_keys=True, indent=2) + '\n')
    return manifest


if __name__ == '__main__':
    if len(sys.argv) != 3:
        sys.stderr.write('usage: motor_ambisonics.py <in_dir> <out_dir>\n')
        sys.exit(2)
    synthesize_electric_jungle_ambisonics(sys.argv[1], sys.argv[2])

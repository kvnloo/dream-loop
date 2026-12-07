#!/usr/bin/env python3
"""Deterministic PROG verifier for audio.dsp.electric_jungle_ambisonics (pure Python 3.12 stdlib).

Verifies physical & acoustic invariants directly from WAV PCM16 samples + audio_manifest.json:
  1. Format & hygiene: 48 kHz 16-bit stereo WAV, duration match <= 0.05s, zero NaN, DC |mean| < 0.002,
     peak_dbfs <= -1.0, rms_dbfs >= -38.0, clipped samples (|s| >= 32760) == 0.
  2. Spectral RPM tracking: 16 evenly spaced 40 ms Hann windows scanned over [200..2400 Hz] via
     FFT + Goertzel peak refinement; Pearson r >= 0.94 and mean relative error <= 0.04 vs rpm_ref_curve.
  3. Creek submersion acoustic modulation: 400-2400 Hz band energy (notching motor harmonics)
     during creek_window vs dry_window boosts by >= +4.0 dB.
  4. Ambisonic binaural spatialization: stereo difference RMS(L - R) >= 0.008 (rejects mono collapse).
"""
import array
import json
import math
import sys
import wave
from pathlib import Path

FFT_N = 2048
FFT_BITS = 11
TWO_PI = 2.0 * math.pi


def _build_fft_tables():
    bitrev = [0] * FFT_N
    for i in range(FFT_N):
        r = 0
        x = i
        for _ in range(FFT_BITS):
            r = (r << 1) | (x & 1)
            x >>= 1
        bitrev[i] = r
    twiddles = []
    half = 1
    while half < FFT_N:
        ang = -math.pi / half
        twiddles.append([complex(math.cos(ang * j), math.sin(ang * j)) for j in range(half)])
        half <<= 1
    return bitrev, twiddles


_BITREV, _TWIDDLES = _build_fft_tables()


def _fft_2048(real_samples):
    """Iterative radix-2 Cooley-Tukey FFT of length 2048."""
    n = FFT_N
    buf = [0j] * n
    src_len = len(real_samples)
    br = _BITREV
    for i in range(src_len):
        buf[br[i]] = complex(real_samples[i], 0.0)
    half = 1
    stage = 0
    while half < n:
        step = half << 1
        tw = _TWIDDLES[stage]
        for k in range(0, n, step):
            for j in range(half):
                u = buf[k + j]
                v = buf[k + j + half] * tw[j]
                buf[k + j] = u + v
                buf[k + j + half] = u - v
        half = step
        stage += 1
    return buf


def _goertzel_power(windowed, freq_hz, sample_rate):
    """Goertzel single-frequency DFT power."""
    omega = TWO_PI * freq_hz / float(sample_rate)
    coeff = 2.0 * math.cos(omega)
    s1 = 0.0
    s2 = 0.0
    for x in windowed:
        s0 = x + coeff * s1 - s2
        s2 = s1
        s1 = s0
    return s1 * s1 + s2 * s2 - coeff * s1 * s2


def _interp_curve(curve, t):
    if not curve:
        return 0.0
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


def _pearson_r(xs, ys):
    n = len(xs)
    if n < 2:
        return 0.0
    mx = sum(xs) / n
    my = sum(ys) / n
    num = 0.0
    dx2 = 0.0
    dy2 = 0.0
    for x, y in zip(xs, ys):
        dx = x - mx
        dy = y - my
        num += dx * dy
        dx2 += dx * dx
        dy2 += dy * dy
    if dx2 <= 1e-12 or dy2 <= 1e-12:
        return 0.0
    return num / math.sqrt(dx2 * dy2)


def _extract_hann_mono(pcm, center_frame, win_n, nframes, hann):
    half = win_n >> 1
    start = max(0, min(nframes - win_n, center_frame - half))
    inv = 0.5 / 32768.0
    out = [0.0] * win_n
    base = start << 1
    for i in range(win_n):
        idx = base + (i << 1)
        out[i] = (pcm[idx] + pcm[idx + 1]) * inv * hann[i]
    return out


def _peak_freq_hz(windowed, sample_rate, f_min=200.0, f_max=2400.0):
    """Locate spectral peak in [f_min, f_max] via 2048-pt FFT + fine Goertzel scan."""
    spec = _fft_2048(windowed)
    bin_hz = float(sample_rate) / FFT_N
    k_lo = max(1, int(math.floor(f_min / bin_hz)))
    k_hi = min((FFT_N >> 1) - 1, int(math.ceil(f_max / bin_hz)))
    best_k = k_lo
    best_p = -1.0
    for k in range(k_lo, k_hi + 1):
        c = spec[k]
        p = c.real * c.real + c.imag * c.imag
        if p > best_p:
            best_p = p
            best_k = k
    coarse_f = best_k * bin_hz
    # Fine Goertzel refinement (+/- 25 Hz in 2.5 Hz steps)
    f_best = coarse_f
    p_best = -1.0
    lo_f = max(f_min, coarse_f - 25.0)
    hi_f = min(f_max, coarse_f + 25.0)
    steps = int(round((hi_f - lo_f) / 2.5)) + 1
    for s in range(steps):
        f_cand = lo_f + s * 2.5
        p = _goertzel_power(windowed, f_cand, sample_rate)
        if p > p_best:
            p_best = p
            f_best = f_cand
    return f_best


def _band_energy_notched(windowed, sample_rate, f0_hz, f_lo=400.0, f_hi=2400.0, notch_hz=75.0):
    """Mean non-motor spectral power across [f_lo, f_hi] excluding f0 and its 2nd/3rd harmonics."""
    spec = _fft_2048(windowed)
    bin_hz = float(sample_rate) / FFT_N
    k_lo = max(1, int(math.ceil(f_lo / bin_hz)))
    k_hi = min((FFT_N >> 1) - 1, int(math.floor(f_hi / bin_hz)))
    harmonics = (f0_hz, 2.0 * f0_hz, 3.0 * f0_hz)
    total = 0.0
    count = 0
    norm = 1.0 / (FFT_N * FFT_N)
    for k in range(k_lo, k_hi + 1):
        fk = k * bin_hz
        skip = False
        for fh in harmonics:
            if fh > 0.0 and abs(fk - fh) <= notch_hz:
                skip = True
                break
        if skip:
            continue
        c = spec[k]
        total += (c.real * c.real + c.imag * c.imag) * norm
        count += 1
    return total / max(1, count)


def verify(art_dir):
    art_dir = Path(art_dir)
    failures = []
    wav_path = art_dir / 'electric_dreams_audio.wav'
    man_path = art_dir / 'audio_manifest.json'
    if not wav_path.is_file():
        failures.append('missing required artifact electric_dreams_audio.wav')
    if not man_path.is_file():
        failures.append('missing required artifact audio_manifest.json')
    if failures:
        return False, dict(ok=False, failures=failures)

    try:
        manifest = json.loads(man_path.read_text())
    except (OSError, ValueError) as exc:
        return False, dict(ok=False, failures=[f'unreadable audio_manifest.json: {exc}'])

    for key in ('sample_rate', 'channels', 'duration_s', 'frame_count', 'peak_dbfs', 'rms_dbfs',
                'rpm_ref_curve', 'creek_window', 'dry_window', 'seed'):
        if key not in manifest:
            failures.append(f'manifest missing required field {key}')
    if failures:
        return False, dict(ok=False, failures=failures)

    # Check manifest numeric finiteness (zero NaN/Inf)
    for key in ('duration_s', 'peak_dbfs', 'rms_dbfs'):
        val = manifest[key]
        if not isinstance(val, (int, float)) or not math.isfinite(val):
            failures.append(f'manifest {key} non-finite: {val}')

    try:
        with wave.open(str(wav_path), 'rb') as wf:
            nchannels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            framerate = wf.getframerate()
            nframes = wf.getnframes()
            comptype = wf.getcomptype()
            raw = wf.readframes(nframes)
    except (OSError, wave.Error) as exc:
        return False, dict(ok=False, failures=[f'invalid WAV file: {exc}'])

    if nchannels != 2:
        failures.append(f'expected stereo (2 channels), got {nchannels}')
    if sampwidth != 2:
        failures.append(f'expected 16-bit PCM (sampwidth=2), got {sampwidth}')
    if framerate != 48000:
        failures.append(f'expected 48000 Hz sample rate, got {framerate}')
    if comptype != 'NONE':
        failures.append(f'expected uncompressed PCM WAV, got {comptype}')
    if nframes < 24000:
        failures.append(f'WAV too short: {nframes} frames (< 0.5s)')
    if len(raw) != nframes * nchannels * sampwidth:
        failures.append(f'WAV payload size mismatch: {len(raw)} != {nframes * nchannels * sampwidth}')
    if failures:
        return False, dict(ok=False, failures=failures)

    duration_s = nframes / float(framerate)
    man_dur = float(manifest['duration_s'])
    if abs(duration_s - man_dur) > 0.05:
        failures.append(f'duration mismatch: wav={duration_s:.4f}s vs manifest={man_dur:.4f}s (>0.05s)')

    pcm = array.array('h')
    pcm.frombytes(raw)
    if sys.byteorder == 'big':
        pcm.byteswap()

    # Pass 1: exact PCM hygiene & binaural spatialization metrics
    peak_abs = 0
    clipped = 0
    sum_l = 0
    sum_r = 0
    sum_sq = 0
    sum_diff_sq = 0
    for i in range(0, nframes << 1, 2):
        l = pcm[i]
        r = pcm[i + 1]
        al = l if l >= 0 else -l
        ar = r if r >= 0 else -r
        if al > peak_abs:
            peak_abs = al
        if ar > peak_abs:
            peak_abs = ar
        if al >= 32760:
            clipped += 1
        if ar >= 32760:
            clipped += 1
        sum_l += l
        sum_r += r
        sum_sq += l * l + r * r
        d = l - r
        sum_diff_sq += d * d

    peak_dbfs = 20.0 * math.log10(peak_abs / 32768.0) if peak_abs > 0 else -120.0
    rms_norm = math.sqrt(sum_sq / (2.0 * nframes)) / 32768.0
    rms_dbfs = 20.0 * math.log10(rms_norm) if rms_norm > 1e-12 else -120.0
    dc_l = abs(sum_l) / (float(nframes) * 32768.0)
    dc_r = abs(sum_r) / (float(nframes) * 32768.0)
    dc_offset = max(dc_l, dc_r)
    stereo_diff_rms = math.sqrt(sum_diff_sq / float(nframes)) / 32768.0

    if dc_offset >= 0.002:
        failures.append(f'excessive DC offset: {dc_offset:.6f} >= 0.002')
    if peak_dbfs > -1.0:
        failures.append(f'peak headroom violated: peak_dbfs={peak_dbfs:.3f} > -1.0')
    if rms_dbfs < -38.0:
        failures.append(f'track too quiet/silent: rms_dbfs={rms_dbfs:.3f} < -38.0')
    if clipped > 0:
        failures.append(f'clipped samples detected: {clipped} samples with |s| >= 32760')
    if stereo_diff_rms < 0.008:
        failures.append(f'mono-collapsed stereo field: RMS(L-R)={stereo_diff_rms:.6f} < 0.008')

    # Pass 2: Spectral RPM tracking over 16 evenly spaced 40 ms Hann windows
    win_n = int(round(0.040 * framerate))  # 1920 samples at 48 kHz
    hann = [0.5 * (1.0 - math.cos(TWO_PI * i / (win_n - 1))) for i in range(win_n)]

    rpm_ref_curve = manifest.get('rpm_ref_curve', [])
    if not isinstance(rpm_ref_curve, list) or len(rpm_ref_curve) < 4:
        failures.append('invalid or too-short rpm_ref_curve in manifest')
        pearson_r = 0.0
        mean_rel_err = 1.0
    else:
        rpm_ref_curve = sorted([[float(p[0]), float(p[1])] for p in rpm_ref_curve], key=lambda p: p[0])
        n_win = 16
        t_start = min(0.12, 0.06 * duration_s)
        t_end = max(t_start + 0.2, duration_s - min(0.12, 0.06 * duration_s))
        ref_freqs = []
        det_freqs = []
        for wi in range(n_win):
            tw = t_start + (t_end - t_start) * (wi / float(n_win - 1))
            f_ref = _interp_curve(rpm_ref_curve, tw)
            windowed = _extract_hann_mono(pcm, int(round(tw * framerate)), win_n, nframes, hann)
            f_det = _peak_freq_hz(windowed, framerate, 200.0, 2400.0)
            ref_freqs.append(f_ref)
            det_freqs.append(f_det)

        ref_mean = sum(ref_freqs) / len(ref_freqs)
        ref_std = math.sqrt(sum((x - ref_mean) ** 2 for x in ref_freqs) / len(ref_freqs))
        pearson_r = _pearson_r(ref_freqs, det_freqs)
        mean_rel_err = sum(
            abs(fd - fr) / max(1.0, fr) for fd, fr in zip(det_freqs, ref_freqs)
        ) / len(ref_freqs)

        if ref_std < 15.0:
            failures.append(f'degenerate flat rpm_ref_curve: std={ref_std:.2f} Hz < 15.0')
        if pearson_r < 0.94:
            failures.append(f'spectral RPM tracking failed: pearson_r={pearson_r:.4f} < 0.94')
        if mean_rel_err > 0.04:
            failures.append(f'spectral RPM frequency error too high: mean_rel_err={mean_rel_err:.4f} > 0.04')

    # Pass 3: Creek submersion acoustic modulation (400-2400 Hz excluding motor harmonics)
    cw = manifest.get('creek_window')
    dw = manifest.get('dry_window')
    creek_boost_db = -120.0
    e_creek = 0.0
    e_dry = 0.0
    if (
        not isinstance(cw, list) or len(cw) != 2
        or not isinstance(dw, list) or len(dw) != 2
    ):
        failures.append('invalid creek_window or dry_window in manifest')
    else:
        cw0, cw1 = float(cw[0]), float(cw[1])
        dw0, dw1 = float(dw[0]), float(dw[1])
        if (cw1 - cw0) < 0.25 or (dw1 - dw0) < 0.25:
            failures.append(f'creek/dry window too short: creek={cw}, dry={dw}')
        elif max(cw0, dw0) < min(cw1, dw1):
            failures.append(f'creek_window and dry_window overlap: creek={cw}, dry={dw}')
        elif cw0 < -1e-6 or cw1 > duration_s + 0.05 or dw0 < -1e-6 or dw1 > duration_s + 0.05:
            failures.append(f'creek/dry window out of bounds for duration {duration_s:.3f}s')
        else:
            def _window_band_energy(w0, w1):
                inset = min(0.12, 0.15 * (w1 - w0))
                a = w0 + inset
                b = w1 - inset
                n_s = 8
                acc = 0.0
                for si in range(n_s):
                    ts = a + (b - a) * (si / float(n_s - 1))
                    f0_ref = _interp_curve(rpm_ref_curve, ts) if rpm_ref_curve else 0.0
                    win_mono = _extract_hann_mono(pcm, int(round(ts * framerate)), win_n, nframes, hann)
                    acc += _band_energy_notched(win_mono, framerate, f0_ref, 400.0, 2400.0, 75.0)
                return acc / n_s

            e_creek = _window_band_energy(cw0, cw1)
            e_dry = _window_band_energy(dw0, dw1)
            creek_boost_db = 10.0 * math.log10((e_creek + 1e-18) / (e_dry + 1e-18))
            if e_creek <= 1e-9:
                failures.append(f'creek band energy near zero: {e_creek:.3e}')
            if creek_boost_db < 4.0:
                failures.append(
                    f'insufficient creek submersion boost (400-2400 Hz): {creek_boost_db:.2f} dB < +4.0 dB'
                )

    report = {
        'ok': not failures,
        'failures': failures,
        'metrics': {
            'duration_s': round(duration_s, 4),
            'sample_rate': framerate,
            'channels': nchannels,
            'peak_dbfs': round(peak_dbfs, 4),
            'rms_dbfs': round(rms_dbfs, 4),
            'dc_offset': round(dc_offset, 6),
            'clipped_samples': clipped,
            'stereo_diff_rms': round(stereo_diff_rms, 6),
            'rpm_pearson_r': round(pearson_r, 5),
            'rpm_mean_rel_err': round(mean_rel_err, 5),
            'creek_boost_db': round(creek_boost_db, 3),
            'creek_band_energy': round(e_creek, 9),
            'dry_band_energy': round(e_dry, 9),
        },
    }
    return not failures, report


if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.stderr.write('usage: verify.py <artifact_dir>\n')
        sys.exit(2)
    ok, rep = verify(sys.argv[1])
    print(json.dumps(rep, sort_keys=True))
    sys.exit(0 if ok else 1)

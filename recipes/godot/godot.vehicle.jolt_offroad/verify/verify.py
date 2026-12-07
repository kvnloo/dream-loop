#!/usr/bin/env python3
"""Deterministic PROG verifier for godot.vehicle.jolt_offroad (pure Python 3.12 stdlib).

Verifies real Godot 4.7 Jolt Physics off-road vehicle invariants directly from
telemetry.json and summary.json:
  1. Jolt Physics engine active, zero NaN/Inf values, >= 180 frames at 60 Hz.
  2. Real suspension dynamics (not kinematic rails): 0.05 <= mean_comp <= 0.92,
     std_comp >= 0.015, min_chassis_clearance_m >= 0.12, upright max_tilt_deg < 42.
  3. Independent-torque differential yaw probe: abs(torque_yaw_rate_rad_s) >= 0.12.
  4. Tire sidewall squish coupling: Pearson r(normal_force, tire_squish) >= 0.85.
  5. Dynamic tumbling creek boulders: >= 3 boulders displaced > 0.15m and
     max_boulder_vel < 25.0 m/s (no physics explosion).
  6. Coupled shallow-water creek wake & root-pivoted fern trample:
     max_creek_wake_rms >= 0.015, max_fern_bend_deg >= 18.0, elastic fern recovery <= 0.85.
  7. Forward off-road progress through creek & up climb ramp: end_z_m >= creek_z_end + 1.5.
"""
import json
import math
import sys
from pathlib import Path


def _count_nonfinite(obj):
    if isinstance(obj, bool):
        return 0
    if isinstance(obj, float):
        return 0 if math.isfinite(obj) else 1
    if isinstance(obj, dict):
        return sum(_count_nonfinite(v) for v in obj.values())
    if isinstance(obj, list):
        return sum(_count_nonfinite(v) for v in obj)
    return 0


def _pearson(xs, ys):
    n = min(len(xs), len(ys))
    if n < 2:
        return 0.0
    mx = sum(xs[:n]) / n
    my = sum(ys[:n]) / n
    num = 0.0
    dx2 = 0.0
    dy2 = 0.0
    for i in range(n):
        dx = xs[i] - mx
        dy = ys[i] - my
        num += dx * dy
        dx2 += dx * dx
        dy2 += dy * dy
    den = math.sqrt(dx2 * dy2)
    return (num / den) if den > 1e-9 else 0.0


def _smoothstep(edge0, edge1, x):
    t = max(0.0, min(1.0, (x - edge0) / max(edge1 - edge0, 1e-4)))
    return t * t * (3.0 - 2.0 * t)


def _terrain_h(x, z, creek_z_start, creek_z_end, incline_deg):
    h = 0.015 * math.sin(0.65 * x + 0.3) * math.cos(0.55 * z)
    dz_step = (z - 4.5) / 0.85
    h += 0.22 * math.exp(-dz_step * dz_step) * (0.85 + 0.25 * math.sin(1.3 * x + 0.5))
    creek_enter = _smoothstep(creek_z_start - 0.8, creek_z_start + 2.8, z)
    creek_exit = 1.0 - _smoothstep(creek_z_end - 2.6, creek_z_end + 1.4, z)
    creek_mask = creek_enter * creek_exit
    cobbles = (
        0.065 * math.sin(1.4 * z + 0.9 * x)
        + 0.045 * math.cos(2.3 * z - 1.7 * x)
        + 0.030 * math.sin(3.1 * x + 0.7 * z)
    )
    h += creek_mask * (-0.72 + cobbles)
    bank_excess = max(0.0, abs(x) - 5.0)
    h += 0.16 * bank_excess * (0.5 + 0.5 * creek_mask)
    dz_ramp = max(0.0, z - creek_z_end)
    if dz_ramp > 0.0:
        slope = math.tan(math.radians(incline_deg))
        blend_w = 3.2
        if dz_ramp < blend_w:
            h += slope * (dz_ramp * dz_ramp) / (2.0 * blend_w)
        else:
            h += slope * (dz_ramp - 0.5 * blend_w)
        ramp_mask = _smoothstep(creek_z_end, creek_z_end + 3.0, z)
        h += ramp_mask * (0.065 * math.sin(1.15 * z + 0.8 * x) + 0.04 * math.cos(1.85 * z - 1.35 * x))
    return h


def _quat_rotate(q, v):
    qx, qy, qz, qw = q
    vx, vy, vz = v
    # t = 2 * cross(q.xyz, v)
    tx = 2.0 * (qy * vz - qz * vy)
    ty = 2.0 * (qz * vx - qx * vz)
    tz = 2.0 * (qx * vy - qy * vx)
    # v' = v + qw * t + cross(q.xyz, t)
    return (
        vx + qw * tx + (qy * tz - qz * ty),
        vy + qw * ty + (qz * tx - qx * tz),
        vz + qw * tz + (qx * ty - qy * tx),
    )


def verify(art_dir):
    art_dir = Path(art_dir)
    failures = []

    tel_path = art_dir / 'telemetry.json'
    sum_path = art_dir / 'summary.json'
    if not tel_path.exists():
        failures.append('missing required artifact telemetry.json')
    if not sum_path.exists():
        failures.append('missing required artifact summary.json')
    if failures:
        return False, dict(ok=False, failures=failures)

    try:
        tel = json.loads(tel_path.read_text())
        summ = json.loads(sum_path.read_text())
    except (OSError, ValueError) as exc:
        return False, dict(ok=False, failures=[f'unreadable JSON: {exc}'])

    if not isinstance(tel, dict) or not isinstance(summ, dict):
        return False, dict(ok=False, failures=['telemetry.json and summary.json must be JSON objects'])

    # 1. Engine, NaN/Inf, frame count
    eng_tel = tel.get('physics_engine')
    eng_sum = summ.get('physics_engine')
    if eng_tel != 'Jolt Physics' or eng_sum != 'Jolt Physics':
        failures.append(f'physics_engine must be "Jolt Physics" (got tel={eng_tel!r}, sum={eng_sum!r})')

    nonfinite = _count_nonfinite(tel) + _count_nonfinite(summ)
    nan_count = int(summ.get('nan_count', 0)) if isinstance(summ.get('nan_count', 0), (int, float)) else 1
    if nonfinite > 0 or nan_count != 0:
        failures.append(f'non-finite/NaN telemetry detected: nonfinite={nonfinite}, summary.nan_count={nan_count}')

    frames = tel.get('frames')
    if not isinstance(frames, list) or len(frames) < 180:
        failures.append(f'insufficient frame count: {len(frames) if isinstance(frames, list) else 0} < 180')
        return False, dict(ok=False, failures=failures)

    fps = tel.get('fps', 0)
    if fps != 60:
        failures.append(f'expected fps=60, got {fps!r}')

    params = tel.get('params') or summ.get('params') or {}
    creek_z_start = float(params.get('creek_z_start', 6.0))
    creek_z_end = float(params.get('creek_z_end', 20.0))
    incline_deg = float(params.get('incline_deg', 16.0))

    # Recompute core physics metrics directly from frame stream
    comps = []
    normals = []
    squishes = []
    max_tilt_recomp = 0.0
    min_clr_recomp = 999.0
    max_wake_recomp = 0.0
    max_fern_recomp = 0.0
    fern_peaks = []
    fern_finals = []
    max_bvel_recomp = 0.0
    prev_t = -1.0
    prev_boulders = None
    bad_squish = 0

    corners_local = [
        (-1.0, -0.425, -2.45),
        (1.0, -0.425, -2.45),
        (-1.0, -0.425, 2.45),
        (1.0, -0.425, 2.45),
        (0.0, -0.425, 0.0),
    ]

    structural_err = False
    for fi, fr in enumerate(frames):
        t = float(fr.get('t', -1.0))
        if fi > 0 and t <= prev_t:
            failures.append(f'non-monotonic timestamp at frame {fi}: {t} <= {prev_t}')
            structural_err = True
            break
        prev_t = t

        cpos = fr.get('chassis_pos')
        crot = fr.get('chassis_rot_quat')
        if not (isinstance(cpos, list) and len(cpos) == 3 and isinstance(crot, list) and len(crot) == 4):
            failures.append(f'malformed chassis pose at frame {fi}')
            structural_err = True
            break

        # Tilt angle from chassis up vector
        up_vec = _quat_rotate(crot, (0.0, 1.0, 0.0))
        up_len = math.sqrt(up_vec[0] ** 2 + up_vec[1] ** 2 + up_vec[2] ** 2)
        up_y = max(-1.0, min(1.0, up_vec[1] / max(up_len, 1e-9)))
        tilt = math.degrees(math.acos(up_y))
        if tilt > max_tilt_recomp:
            max_tilt_recomp = tilt

        # Chassis bottom clearance over terrain
        for cl in corners_local:
            rc = _quat_rotate(crot, cl)
            wx, wy, wz = cpos[0] + rc[0], cpos[1] + rc[1], cpos[2] + rc[2]
            clr = wy - _terrain_h(wx, wz, creek_z_start, creek_z_end, incline_deg)
            if clr < min_clr_recomp:
                min_clr_recomp = clr

        wheels = fr.get('wheels')
        if not isinstance(wheels, list) or len(wheels) != 4:
            failures.append(f'expected 4 wheels at frame {fi}')
            structural_err = True
            break
        for w in wheels:
            comp = float(w.get('compression', 0.0))
            nf = float(w.get('normal_force', 0.0))
            sq = float(w.get('tire_squish', 0.0))
            comps.append(comp)
            normals.append(nf)
            squishes.append(sq)
            if sq < -1e-4 or sq > 0.0605:
                bad_squish += 1

        w_rms = float(fr.get('creek_wake_rms', 0.0))
        if w_rms > max_wake_recomp:
            max_wake_recomp = w_rms

        fb = fr.get('fern_bends') or []
        f_max = float(fr.get('max_fern_bend_deg', 0.0))
        if f_max > max_fern_recomp:
            max_fern_recomp = f_max
        if fi == 0 and isinstance(fb, list):
            fern_peaks = [0.0] * len(fb)
            fern_finals = [0.0] * len(fb)
        if isinstance(fb, list) and len(fb) == len(fern_peaks):
            for idx_f, item in enumerate(fb):
                bdeg = float(item[4])
                if bdeg > fern_peaks[idx_f]:
                    fern_peaks[idx_f] = bdeg
                if bdeg > max_fern_recomp:
                    max_fern_recomp = bdeg
                if fi == len(frames) - 1:
                    fern_finals[idx_f] = bdeg

        boulders = fr.get('boulders') or []
        if prev_boulders is not None and fi > 5 and len(boulders) == len(prev_boulders):
            for bi in range(len(boulders)):
                p0 = prev_boulders[bi]
                p1 = boulders[bi]
                vel = math.dist(p0[:3], p1[:3]) * 60.0
                if vel > max_bvel_recomp:
                    max_bvel_recomp = vel
        prev_boulders = boulders

    if structural_err:
        return False, dict(ok=False, failures=failures)

    # 2. Real suspension physics (not kinematic rails)
    mean_comp_recomp = sum(comps) / max(1, len(comps))
    std_comp_recomp = math.sqrt(sum((c - mean_comp_recomp) ** 2 for c in comps) / max(1, len(comps)))
    mean_comp_sum = float(summ.get('mean_comp', 0.0))
    std_comp_sum = float(summ.get('std_comp', 0.0))
    if not (0.05 <= mean_comp_recomp <= 0.92) or not (0.05 <= mean_comp_sum <= 0.92):
        failures.append(f'suspension mean_comp out of [0.05, 0.92]: recomp={mean_comp_recomp:.4f}, sum={mean_comp_sum:.4f}')
    if std_comp_recomp < 0.015 or std_comp_sum < 0.015:
        failures.append(f'kinematic/rigid suspension (std_comp < 0.015): recomp={std_comp_recomp:.4f}, sum={std_comp_sum:.4f}')

    min_clr_sum = float(summ.get('min_chassis_clearance_m', -999.0))
    if min_clr_sum < 0.12 or min_clr_recomp < 0.12:
        failures.append(f'chassis clearance too low / wheel tunneling (< 0.12m): sum={min_clr_sum:.4f}, recomp={min_clr_recomp:.4f}')

    max_tilt_sum = float(summ.get('max_tilt_deg', 999.0))
    if max_tilt_recomp >= 42.0 or max_tilt_sum >= 42.0:
        failures.append(f'truck exceeded upright tilt limit (>= 42 deg): recomp={max_tilt_recomp:.2f}, sum={max_tilt_sum:.2f}')

    # 3. Independent torque differential
    yaw_rate = float(summ.get('torque_yaw_rate_rad_s', 0.0))
    if abs(yaw_rate) < 0.12:
        failures.append(f'independent-torque differential yaw rate too low: abs({yaw_rate:.4f}) < 0.12 rad/s')

    # 4. Tire squish coupling
    pearson_recomp = _pearson(normals, squishes)
    pearson_sum = float(summ.get('tire_force_pearson_r', 0.0))
    if bad_squish > 0:
        failures.append(f'tire_squish out of physical [0, 0.06m] range on {bad_squish} samples')
    if pearson_recomp < 0.85 or pearson_sum < 0.85:
        failures.append(f'tire normal_force vs tire_squish correlation < 0.85: recomp={pearson_recomp:.4f}, sum={pearson_sum:.4f}')

    # 5. Dynamic tumbling creek boulders
    settle_idx = min(12, len(frames) - 1)
    b_start = frames[settle_idx].get('boulders') or []
    b_end = frames[-1].get('boulders') or []
    b_disp_recomp = 0
    if len(b_start) == len(b_end):
        for bi in range(len(b_start)):
            if math.dist(b_start[bi][:3], b_end[bi][:3]) > 0.15:
                b_disp_recomp += 1
    b_disp_sum = int(summ.get('boulders_displaced_gt_015m', 0))
    if b_disp_recomp < 3 or b_disp_sum < 3:
        failures.append(f'insufficient tumbling boulders displaced > 0.15m (< 3): recomp={b_disp_recomp}, sum={b_disp_sum}')

    max_bvel_sum = float(summ.get('max_boulder_vel', 999.0))
    if max_bvel_sum >= 25.0 or max_bvel_recomp >= 25.0:
        failures.append(f'boulder physics explosion (max_boulder_vel >= 25.0 m/s): sum={max_bvel_sum:.3f}, recomp={max_bvel_recomp:.3f}')

    # 6. Coupled creek wake & fern trample + elastic recovery
    max_wake_sum = float(summ.get('max_creek_wake_rms', 0.0))
    if max_wake_recomp < 0.015 or max_wake_sum < 0.015:
        failures.append(f'decoupled/flat creek water (max_creek_wake_rms < 0.015): recomp={max_wake_recomp:.4f}, sum={max_wake_sum:.4f}')

    max_fern_sum = float(summ.get('max_fern_bend_deg', 0.0))
    if max_fern_recomp < 18.0 or max_fern_sum < 18.0:
        failures.append(f'decoupled/static riverbank ferns (max_fern_bend_deg < 18.0): recomp={max_fern_recomp:.2f}, sum={max_fern_sum:.2f}')

    trampled_ratios = [
        fern_finals[i] / fern_peaks[i]
        for i in range(len(fern_peaks))
        if fern_peaks[i] >= 15.0
    ]
    fern_rec_recomp = (sum(trampled_ratios) / len(trampled_ratios)) if trampled_ratios else 1.0
    fern_rec_sum = float(summ.get('fern_recovery_ratio', 1.0))
    if fern_rec_recomp > 0.85 or fern_rec_sum > 0.85:
        failures.append(f'ferns failed to recover elastically (recovery_ratio > 0.85): recomp={fern_rec_recomp:.4f}, sum={fern_rec_sum:.4f}')

    # 7. Forward off-road progress through creek & up ramp
    end_z_recomp = float(frames[-1]['chassis_pos'][2])
    end_z_sum = float(summ.get('end_z_m', -999.0))
    req_z = creek_z_end + 1.5
    if end_z_recomp < req_z or end_z_sum < req_z:
        failures.append(f'insufficient off-road progress through creek & up ramp (< {req_z:.2f}m): recomp={end_z_recomp:.3f}, sum={end_z_sum:.3f}')

    metrics = dict(
        boulders_displaced_gt_015m=b_disp_recomp,
        end_z_m=round(end_z_recomp, 4),
        fern_recovery_ratio=round(fern_rec_recomp, 4),
        frame_count=len(frames),
        incline_climb_speed_ms=round(float(summ.get('incline_climb_speed_ms', 0.0)), 4),
        max_boulder_vel=round(max(max_bvel_sum, max_bvel_recomp), 4),
        max_creek_wake_rms=round(max_wake_recomp, 4),
        max_fern_bend_deg=round(max_fern_recomp, 4),
        max_tilt_deg=round(max_tilt_recomp, 4),
        mean_comp=round(mean_comp_recomp, 4),
        min_chassis_clearance_m=round(min(min_clr_sum, min_clr_recomp), 4),
        nan_count=nan_count + nonfinite,
        physics_engine=eng_tel,
        std_comp=round(std_comp_recomp, 4),
        tire_force_pearson_r=round(pearson_recomp, 4),
        torque_yaw_rate_rad_s=round(yaw_rate, 4),
    )
    return not failures, dict(ok=not failures, failures=failures, metrics=metrics)


if __name__ == '__main__':
    if len(sys.argv) < 2:
        print(json.dumps(dict(ok=False, failures=['usage: verify.py <artifact_dir>']), sort_keys=True))
        sys.exit(1)
    ok, report = verify(sys.argv[1])
    print(json.dumps(report, sort_keys=True))
    sys.exit(0 if ok else 1)

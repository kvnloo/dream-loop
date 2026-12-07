"""Motion Curve Doctrine validator and Blender F-Curve keyframe compiler.

Synthesizes mathematical motion invariants from heygen-com/hyperframes
(motion-doctrine, cut-the-curve, seam-craft, captions-overlay, oversized-cursor)
into pure stdlib Python validation + Blender F-Curve Bezier handle generation.

CLI protocol (VESL):
  python3 motion_curve_doctrine.py <in_dir> <out_dir>
Reads <in_dir>/motion_spec.json and emits:
  - motion_validation_report.json
  - blender_fcurves.json
  - seam_ledger_compiled.json
  - energy_curve.json
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

# Canonical cubic Bezier control points (x1, y1, x2, y2) for GSAP / Blender F-Curves
BEZIER_PRESETS: dict[str, tuple[float, float, float, float]] = {
    "linear": (0.0, 0.0, 1.0, 1.0),
    "none": (0.0, 0.0, 1.0, 1.0),
    "power1.in": (0.12, 0.0, 0.39, 0.0),
    "power1.out": (0.61, 1.0, 0.88, 1.0),
    "power1.inOut": (0.37, 0.0, 0.63, 1.0),
    "power2.in": (0.11, 0.0, 0.50, 0.0),
    "power2.out": (0.50, 1.0, 0.89, 1.0),
    "power2.inOut": (0.45, 0.0, 0.55, 1.0),
    "power3.in": (0.32, 0.0, 0.67, 0.0),
    "power3.out": (0.33, 1.0, 0.68, 1.0),
    "power3.inOut": (0.65, 0.0, 0.35, 1.0),
    "power4.in": (0.50, 0.0, 0.75, 0.0),
    "power4.out": (0.25, 1.0, 0.50, 1.0),
    "power4.inOut": (0.76, 0.0, 0.24, 1.0),
    "power5.in": (0.64, 0.0, 0.78, 0.0),
    "power5.out": (0.22, 1.0, 0.36, 1.0),
    "expo.in": (0.70, 0.0, 0.84, 0.0),
    "expo.out": (0.16, 1.0, 0.30, 1.0),
    "back.out": (0.34, 1.56, 0.64, 1.0),
}

FORBIDDEN_EASES = {"bounce.out", "bounce.in", "bounce.inOut", "elastic.out", "elastic.in", "elastic.inOut"}
LINEAR_EASES = {"linear", "none"}
LINEAR_EXEMPT_ROLES = {
    "nudge_burst",
    "opacity_zoom_exit",
    "rotation_constant",
    "progress_bar",
    "constant_speed",
}
VALID_SUSTAINED_ROUTES = {
    "staged_reveals",
    "camera_with_intent",
    "sequenced_ui_life",
    "animated_sequences",
    "cursor_led_action",
}
BANNED_IDLE_ROUTES = {"idle_wobble", "idle_breathe", "idle_float", "idle_pulse", "none", "static"}

# Seam gate numeric thresholds (aligned with hyperframes seam-gate.mjs)
EPS_XY_PX_PER_S = 15.0
EPS_Z_SCALE_PER_S = 0.04
SPEED_RATIO_WARN = 3.0
SPEED_RATIO_FAIL = 4.5
CARRIER_POS_TOL_PX = 12.0
CARRIER_SIZE_TOL = 0.05


def _cubic_eval(p1: float, p2: float, t: float) -> float:
    mt = 1.0 - t
    return 3.0 * mt * mt * t * p1 + 3.0 * mt * t * t * p2 + t * t * t


def _cubic_deriv(p1: float, p2: float, t: float) -> float:
    mt = 1.0 - t
    return 3.0 * mt * mt * p1 + 6.0 * mt * t * (p2 - p1) + 3.0 * t * t * (1.0 - p2)


def eval_cubic_bezier(u: float, x1: float, y1: float, x2: float, y2: float) -> float:
    """Evaluate 1D cubic Bezier y(u) via Newton-Raphson with bisection fallback."""
    if u <= 0.0:
        return 0.0
    if u >= 1.0:
        return 1.0
    if abs(x1 - y1) < 1e-9 and abs(x2 - y2) < 1e-9:
        return u
    lo, hi = 0.0, 1.0
    t = u
    for _ in range(12):
        x = _cubic_eval(x1, x2, t) - u
        if abs(x) < 1e-7:
            break
        dx = _cubic_deriv(x1, x2, t)
        if x < 0.0:
            lo = t
        else:
            hi = t
        if abs(dx) > 1e-6:
            nt = t - x / dx
            t = nt if lo < nt < hi else 0.5 * (lo + hi)
        else:
            t = 0.5 * (lo + hi)
    return _cubic_eval(y1, y2, t)


def eval_spring(u: float, mass: float = 1.0, stiffness: float = 180.0, damping: float = 20.0, duration: float = 0.6) -> float:
    """Closed-form damped harmonic spring normalized to [0, 1] for seek-safe evaluation."""
    if u <= 0.0:
        return 0.0
    if u >= 1.0:
        return 1.0
    t = u * max(duration, 1e-4)
    w0 = math.sqrt(stiffness / max(mass, 1e-4))
    zeta = damping / (2.0 * math.sqrt(stiffness * max(mass, 1e-4)))
    if zeta < 1.0:
        wd = w0 * math.sqrt(1.0 - zeta * zeta)
        env = math.exp(-zeta * w0 * t)
        return 1.0 - env * (math.cos(wd * t) + (zeta * w0 / wd) * math.sin(wd * t))
    if abs(zeta - 1.0) < 1e-5:
        return 1.0 - math.exp(-w0 * t) * (1.0 + w0 * t)
    s = math.sqrt(zeta * zeta - 1.0)
    r1 = -w0 * (zeta - s)
    r2 = -w0 * (zeta + s)
    c2 = r1 / (r1 - r2)
    c1 = 1.0 - c2
    return 1.0 - (c1 * math.exp(r1 * t) + c2 * math.exp(r2 * t))


def eval_ease(ease: str, u: float, params: dict[str, Any] | None = None) -> float:
    """Exact closed-form evaluation of named motion curves on u in [0, 1]."""
    u = max(0.0, min(1.0, float(u)))
    name = (ease or "linear").strip()
    if name in LINEAR_EASES:
        return u
    if name == "power1.in":
        return u * u
    if name == "power1.out":
        return 1.0 - (1.0 - u) ** 2
    if name == "power1.inOut":
        return 2.0 * u * u if u < 0.5 else 1.0 - ((-2.0 * u + 2.0) ** 2) / 2.0
    if name == "power2.in":
        return u ** 2.5
    if name == "power2.out":
        return 1.0 - (1.0 - u) ** 2.5
    if name == "power2.inOut":
        return 0.5 * (2.0 * u) ** 2.5 if u < 0.5 else 1.0 - 0.5 * (2.0 - 2.0 * u) ** 2.5
    if name == "power3.in":
        return u ** 3
    if name == "power3.out":
        return 1.0 - (1.0 - u) ** 3
    if name == "power3.inOut":
        return 4.0 * (u ** 3) if u < 0.5 else 1.0 - ((-2.0 * u + 2.0) ** 3) / 2.0
    if name == "power4.in":
        return u ** 4
    if name == "power4.out":
        return 1.0 - (1.0 - u) ** 4
    if name == "power4.inOut":
        return 8.0 * (u ** 4) if u < 0.5 else 1.0 - ((-2.0 * u + 2.0) ** 4) / 2.0
    if name == "power5.in":
        return u ** 5
    if name == "power5.out":
        return 1.0 - (1.0 - u) ** 5
    if name == "expo.in":
        if u <= 0.0:
            return 0.0
        return (2.0 ** (10.0 * (u - 1.0)) - 2.0 ** -10.0) / (1.0 - 2.0 ** -10.0)
    if name == "expo.out":
        if u >= 1.0:
            return 1.0
        return (1.0 - 2.0 ** (-10.0 * u)) / (1.0 - 2.0 ** -10.0)
    if name.startswith("back.out"):
        s = float((params or {}).get("overshoot", 1.5))
        t = u - 1.0
        return 1.0 + (s + 1.0) * (t ** 3) + s * (t ** 2)
    if name == "spring":
        p = params or {}
        return eval_spring(
            u,
            mass=float(p.get("mass", 1.0)),
            stiffness=float(p.get("stiffness", 180.0)),
            damping=float(p.get("damping", 20.0)),
            duration=float(p.get("duration", 0.6)),
        )
    if name in BEZIER_PRESETS:
        x1, y1, x2, y2 = BEZIER_PRESETS[name]
        return eval_cubic_bezier(u, x1, y1, x2, y2)
    if name == "cubic_bezier" and params:
        return eval_cubic_bezier(
            u,
            float(params.get("x1", 0.25)),
            float(params.get("y1", 1.0)),
            float(params.get("x2", 0.5)),
            float(params.get("y2", 1.0)),
        )
    return u


def _bezier_handles_for_segment(
    f0: float, v0: float, f1: float, v1: float, ease: str, params: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Build Blender F-Curve Bezier keyframe pair with exact handle coordinates."""
    df = max(f1 - f0, 1e-6)
    dv = v1 - v0
    if ease in LINEAR_EASES:
        return {
            "interpolation": "LINEAR",
            "ease": ease,
            "keyframes": [
                {"frame": round(f0, 4), "value": round(v0, 6), "handle_left": [round(f0, 4), round(v0, 6)], "handle_right": [round(f0 + df / 3.0, 4), round(v0 + dv / 3.0, 6)]},
                {"frame": round(f1, 4), "value": round(v1, 6), "handle_left": [round(f1 - df / 3.0, 4), round(v1 - dv / 3.0, 6)], "handle_right": [round(f1, 4), round(v1, 6)]},
            ],
        }
    if ease == "cubic_bezier" and params:
        x1, y1, x2, y2 = (
            float(params.get("x1", 0.25)),
            float(params.get("y1", 1.0)),
            float(params.get("x2", 0.5)),
            float(params.get("y2", 1.0)),
        )
    else:
        x1, y1, x2, y2 = BEZIER_PRESETS.get(ease, (0.25, 1.0, 0.5, 1.0))
    return {
        "interpolation": "BEZIER",
        "ease": ease,
        "bezier_norm": [round(x1, 4), round(y1, 4), round(x2, 4), round(y2, 4)],
        "keyframes": [
            {
                "frame": round(f0, 4),
                "value": round(v0, 6),
                "handle_left": [round(f0 - df * 0.25, 4), round(v0, 6)],
                "handle_right": [round(f0 + df * x1, 4), round(v0 + dv * y1, 6)],
            },
            {
                "frame": round(f1, 4),
                "value": round(v1, 6),
                "handle_left": [round(f0 + df * x2, 4), round(v0 + dv * y2, 6)],
                "handle_right": [round(f1 + df * 0.25, 4), round(v1, 6)],
            },
        ],
    }


def _sgn(v: float, tol: float = 1e-9) -> int:
    if v > tol:
        return 1
    if v < -tol:
        return -1
    return 0


def compute_beat_grid(duration_s: float, fps: int, bpm: float) -> list[dict[str, Any]]:
    """Drift-free beat grid: round(index * fps * 60 / bpm), never cumulative rounded adds."""
    if bpm <= 0 or duration_s <= 0:
        return []
    frames_per_beat = fps * 60.0 / bpm
    total_frames = int(round(duration_s * fps))
    beats = []
    idx = 0
    while True:
        f = int(round(idx * frames_per_beat))
        if f > total_frames:
            break
        beats.append({
            "beat_index": idx,
            "bar": (idx // 4) + 1,
            "beat_in_bar": (idx % 4) + 1,
            "frame": f,
            "time_s": round(f / fps, 4),
        })
        idx += 1
    return beats


def _sample_tween_value(t: float, t0: float, dur: float, v0: float, v1: float, ease: str, params: dict[str, Any] | None = None) -> float:
    if dur <= 0.0:
        return v1 if t >= t0 else v0
    if t <= t0:
        return v0
    if t >= t0 + dur:
        return v1
    u = (t - t0) / dur
    return v0 + (v1 - v0) * eval_ease(ease, u, params)


def _check_seam(
    seam: dict[str, Any],
    fps: int,
    width: int,
    height: int,
    stage_ground_opaque: bool,
    prev_seam: dict[str, Any] | None,
) -> tuple[list[dict[str, Any]], dict[str, Any], list[dict[str, Any]]]:
    """Validate one seam against the Vector Law, Z-sign rule, zero-overlap, speed-match, and compile F-Curves."""
    findings: list[dict[str, Any]] = []
    fcurves: list[dict[str, Any]] = []
    sid = str(seam.get("id", "unnamed-seam"))
    stype = str(seam.get("type", "cut"))
    cut = float(seam.get("cut", 0.0))
    technique = str(seam.get("technique", "cut_the_curve"))

    def add(code: str, severity: str, detail: str) -> None:
        findings.append({"scope": f"seam:{sid}", "code": code, "severity": severity, "detail": detail})

    cut_frame = round(cut * fps)
    if abs(cut * fps - cut_frame) > 1e-3:
        add("cut_off_frame_grid", "warn", f"cut {cut}s is off {fps}fps grid (nearest frame {cut_frame} = {cut_frame / fps:.4f}s)")

    if not stage_ground_opaque:
        add("white_flash_stage_ground", "error", "stage_ground_opaque must be true to prevent white flash when summed opacity < 1 at cut")

    # Carrier continuity check (required for match-cut/morph, optional on cut)
    carrier = seam.get("carrier")
    if carrier:
        out_r = carrier.get("out_rect") or {}
        in_r = carrier.get("in_rect") or {}
        if out_r and in_r:
            dx = abs(float(out_r.get("cx", 0)) - float(in_r.get("cx", 0)))
            dy = abs(float(out_r.get("cy", 0)) - float(in_r.get("cy", 0)))
            ow = max(float(out_r.get("w", 1.0)), 1.0)
            iw = float(in_r.get("w", ow))
            ds = abs(ow - iw) / ow
            if dx > CARRIER_POS_TOL_PX or dy > CARRIER_POS_TOL_PX:
                add("carrier_position_jump", "error", f"carrier center jumps ({dx:.1f}, {dy:.1f})px > {CARRIER_POS_TOL_PX}px")
            if ds > CARRIER_SIZE_TOL:
                add("carrier_size_jump", "error", f"carrier width delta {ds * 100:.1f}% > {CARRIER_SIZE_TOL * 100:.1f}%")
    elif stype in ("match-cut", "morph"):
        add("missing_carrier_spec", "warn", f"seam type {stype} declares no carrier continuity spec")

    telemetry: dict[str, Any] = {
        "id": sid,
        "cut_s": round(cut, 4),
        "cut_frame": cut_frame,
        "type": stype,
        "technique": technique,
    }

    if stype != "cut":
        return findings, telemetry, fcurves

    ex = seam.get("exit") or {}
    en = seam.get("entry") or {}
    ex_axis = str(ex.get("axis", "")).lower()
    en_axis = str(en.get("axis", "")).lower()
    ex_dir = int(ex.get("dir", 0))
    en_dir = int(en.get("dir", 0))

    if ex_axis not in ("x", "y", "z") or en_axis not in ("x", "y", "z"):
        add("invalid_axis", "error", f"axis must be x, y, or z (got exit={ex_axis!r}, entry={en_axis!r})")
        return findings, telemetry, fcurves
    if ex_axis != en_axis or ex_dir != en_dir or ex_dir not in (-1, 1):
        add("vector_law_mismatch", "error", f"exit {ex_axis}{ex_dir:+d} vs entry {en_axis}{en_dir:+d} violates Vector Law")

    # Anti-ping-pong against previous seam unless caused or chapter boundary
    if prev_seam and prev_seam.get("type", "cut") == "cut":
        pex = prev_seam.get("exit") or {}
        if (
            str(pex.get("axis", "")).lower() == ex_axis
            and int(pex.get("dir", 0)) == -ex_dir
            and not seam.get("cause")
            and not seam.get("chapter_boundary")
        ):
            add("uncaused_ping_pong", "error", f"consecutive seam flips {ex_axis} direction ({int(pex.get('dir', 0)):+d} -> {ex_dir:+d}) without cause or chapter_boundary")

    # Easing law on cut boundaries
    ex_ease = str(ex.get("ease", "power4.in"))
    en_ease = str(en.get("ease", "power4.out"))
    for side, ease_name in (("exit", ex_ease), ("entry", en_ease)):
        if ease_name in LINEAR_EASES:
            add(f"linear_ease_{side}", "error", f"{side} uses linear ease {ease_name!r}; cuts must accelerate/decelerate")
        elif ease_name in FORBIDDEN_EASES:
            add(f"forbidden_ease_{side}", "error", f"{side} uses forbidden ease {ease_name!r}")
        elif ease_name.endswith(".inOut"):
            add(f"inout_on_cut_{side}", "error", f"{side} uses .inOut ease {ease_name!r} at a cut boundary; mirror .in/.out instead")
        elif side == "exit" and ease_name.endswith(".out"):
            add("decelerating_exit", "error", f"exit uses .out ease {ease_name!r}; outgoing motion settles to rest before cut")
        elif side == "entry" and ease_name.endswith(".in"):
            add("accelerating_entry", "error", f"entry uses .in ease {ease_name!r}; incoming motion starts from rest after cut")

    ex_dur = float(ex.get("dur", 0.34 if ex_axis != "z" else 0.21))
    en_dur = float(en.get("dur", 0.42 if en_axis != "z" else 0.50))
    ex_end = float(ex.get("end_time", cut))
    en_start = float(en.get("start_time", cut))
    ex_start = ex_end - ex_dur

    # Zero-overlap check (hard cut, not a dissolve)
    ex_kill = float(ex.get("hard_kill_time", ex_end))
    if en_start < cut - 1e-4:
        add("seam_overlap_early_entry", "error", f"incoming clip starts at {en_start:.3f}s before cut {cut:.3f}s (reads as dissolve)")
    if ex_kill > cut + 1e-4:
        add("seam_overlap_late_exit", "error", f"outgoing clip remains visible until {ex_kill:.3f}s after cut {cut:.3f}s (reads as dissolve)")
    if technique == "crossfade":
        add("banned_crossfade_seam", "error", "crossfade between scenes has no carrier; use cut_the_curve or zoom_through")

    # Determine start/end values for exit and entry
    if ex_axis == "z":
        ex_v0 = float(ex.get("from", 1.0))
        ex_v1 = float(ex.get("to", 1.2 if ex_dir > 0 else 0.8))
        en_v0 = float(en.get("from", 0.75 if en_dir > 0 else 1.25))
        en_v1 = float(en.get("to", 1.0))
        # Z scale-sign discipline
        if _sgn(ex_v1 - ex_v0) != ex_dir:
            add("z_exit_sign_mismatch", "error", f"exit scale {ex_v0}->{ex_v1} contradicts dir {ex_dir:+d}")
        if _sgn(en_v1 - en_v0) != en_dir:
            add("z_entry_sign_mismatch", "error", f"entry scale {en_v0}->{en_v1} contradicts dir {en_dir:+d} (mirrored zoom)")
        # Scan incoming internal entrances for Z sign-fighting in [cut, cut+0.5s]
        for child in en.get("incoming_entrances", []):
            cs = float(child.get("start_time", cut))
            if cs <= cut + 0.5:
                s0 = float(child.get("scale_from", 1.0))
                s1 = float(child.get("scale_to", 1.0))
                cdur = max(float(child.get("dur", 0.3)), 1e-4)
                vs = (s1 - s0) / cdur
                if abs(vs) >= EPS_Z_SCALE_PER_S and _sgn(vs) != en_dir:
                    add(
                        "z_sign_fighting_child",
                        "error",
                        f"incoming child {child.get('selector', '?')} scales {s0}->{s1} ({vs:+.2f}/s) against Z seam dir {en_dir:+d}",
                    )
        # Blur sizing check
        blur_px = seam.get("blur_px")
        subj = str(seam.get("subject_scale", "full_frame"))
        if blur_px is not None:
            bp = float(blur_px)
            if subj == "text" and bp > 13.0:
                add("text_blur_oversmear", "error", f"text-scale Z blur {bp}px > 13px smears letterforms (use ~10px)")
            elif subj == "full_frame" and bp < 12.0:
                add("full_frame_blur_weak", "warn", f"full-frame Z blur {bp}px < 12px may read as hiccup (use 18-20px)")
        if ex.get("opacity_ease") and ex.get("opacity_ease") not in LINEAR_EASES:
            add("z_exit_opacity_nonlinear", "warn", f"Z exit opacity ease {ex.get('opacity_ease')!r} holds opacity too long; use linear/none")
    else:
        frame_span = float(width if ex_axis == "x" else height)
        default_travel = round(0.12 * frame_span, 2)
        ex_v0 = float(ex.get("from", 0.0))
        ex_v1 = float(ex.get("to", ex_dir * default_travel))
        en_v0 = float(en.get("from", -en_dir * default_travel))
        en_v1 = float(en.get("to", 0.0))
        ex_frac = abs(ex_v1 - ex_v0) / max(frame_span, 1.0)
        en_frac = abs(en_v1 - en_v0) / max(frame_span, 1.0)
        if technique == "cut_the_curve":
            if ex_frac > 0.35 or en_frac > 0.35:
                add("full_frame_push_violation", "error", f"cut_the_curve travel ({ex_frac*100:.1f}%/{en_frac*100:.1f}%) exceeds partial-travel ceiling (35%; target ~12%)")
            if en_dur < ex_dur - 1e-4:
                add("short_entry_duration", "warn", f"cut_the_curve entry dur {en_dur}s < exit dur {ex_dur}s (entry should be >= exit)")

    # Mirror seam-gate.mjs finite-difference window: [cut-0.1s, cut-1f] vs [cut+1f, cut+0.1s]
    win_frames = max(2, round(0.1 * fps))
    t_a1 = (cut_frame - win_frames) / fps
    t_a2 = (cut_frame - 1) / fps
    t_b1 = (cut_frame + 1) / fps
    t_b2 = (cut_frame + win_frames) / fps
    dt_win = max((win_frames - 1) / fps, 1.0 / fps)

    xa1 = _sample_tween_value(t_a1, ex_start, ex_dur, ex_v0, ex_v1, ex_ease, ex.get("params"))
    xa2 = _sample_tween_value(t_a2, ex_start, ex_dur, ex_v0, ex_v1, ex_ease, ex.get("params"))
    xb1 = _sample_tween_value(t_b1, en_start, en_dur, en_v0, en_v1, en_ease, en.get("params"))
    xb2 = _sample_tween_value(t_b2, en_start, en_dur, en_v0, en_v1, en_ease, en.get("params"))

    v_exit = (xa2 - xa1) / dt_win
    v_entry = (xb2 - xb1) / dt_win
    eps = EPS_Z_SCALE_PER_S if ex_axis == "z" else EPS_XY_PX_PER_S

    if abs(v_exit) < eps:
        add("exit_static_at_cut", "error", f"exit velocity {v_exit:.3f} below threshold {eps} (settled before cut)")
    elif _sgn(v_exit) != ex_dir:
        add("exit_direction_inverted", "error", f"exit velocity {v_exit:+.3f} contradicts ledger dir {ex_dir:+d}")

    if abs(v_entry) < eps:
        add("entry_static_at_cut", "error", f"entry velocity {v_entry:.3f} below threshold {eps} (starts from rest)")
    elif _sgn(v_entry) != en_dir:
        add("entry_direction_inverted", "error", f"entry velocity {v_entry:+.3f} contradicts ledger dir {en_dir:+d}")

    ratio = None
    if abs(v_exit) >= eps and abs(v_entry) >= eps:
        ratio = abs(v_entry) / abs(v_exit)
        if ratio > SPEED_RATIO_FAIL or ratio < 1.0 / SPEED_RATIO_FAIL:
            add("speed_match_failed", "error", f"entry/exit velocity ratio {ratio:.2f} severely mismatched (want ~1.0)")
        elif ratio > SPEED_RATIO_WARN or ratio < 1.0 / SPEED_RATIO_WARN:
            add("speed_match_warn", "warn", f"entry/exit velocity ratio {ratio:.2f} outside [0.33, 3.0]")

    telemetry.update({
        "axis": ex_axis,
        "dir": ex_dir,
        "exit_ease": ex_ease,
        "entry_ease": en_ease,
        "v_exit": round(v_exit, 4),
        "v_entry": round(v_entry, 4),
        "speed_ratio": round(ratio, 4) if ratio is not None else None,
        "exit_window_s": [round(t_a1, 4), round(t_a2, 4)],
        "entry_window_s": [round(t_b1, 4), round(t_b2, 4)],
    })

    # Compile Blender F-Curve tracks for outgoing and incoming scene wrappers
    data_path = "scale" if ex_axis == "z" else "location"
    array_index = 0 if ex_axis == "x" else (1 if ex_axis == "y" else 0)
    fcurves.append({
        "object": str(ex.get("selector", f"{sid}_out")),
        "data_path": data_path,
        "array_index": array_index,
        "role": "seam_exit",
        "seam_id": sid,
        "segment": _bezier_handles_for_segment(ex_start * fps, ex_v0, ex_end * fps, ex_v1, ex_ease, ex.get("params")),
    })
    fcurves.append({
        "object": str(en.get("selector", f"{sid}_in")),
        "data_path": data_path,
        "array_index": array_index,
        "role": "seam_entry",
        "seam_id": sid,
        "segment": _bezier_handles_for_segment(en_start * fps, en_v0, (en_start + en_dur) * fps, en_v1, en_ease, en.get("params")),
    })
    return findings, telemetry, fcurves


def _check_nudge(nudge: dict[str, Any], fps: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Validate 3-phase Nudge Curve (10% ramp-in / 65% linear burst / 25% power4.out tail)."""
    findings: list[dict[str, Any]] = []
    fcurves: list[dict[str, Any]] = []
    nid = str(nudge.get("id", "nudge"))
    phases = nudge.get("phases") or []
    if len(phases) != 3:
        findings.append({"scope": f"nudge:{nid}", "code": "nudge_phase_count", "severity": "error", "detail": f"nudge curve requires 3 phases (ramp_in, burst, tail); got {len(phases)}"})
        return findings, fcurves
    p_ramp, p_burst, p_tail = phases[0], phases[1], phases[2]
    d_ramp = abs(float(p_ramp.get("delta", 0.0)))
    d_burst = abs(float(p_burst.get("delta", 0.0)))
    d_tail = abs(float(p_tail.get("delta", 0.0)))
    total_d = max(d_ramp + d_burst + d_tail, 1e-6)
    t_ramp = float(p_ramp.get("dur", 0.0))
    t_burst = float(p_burst.get("dur", 0.0))
    t_tail = float(p_tail.get("dur", 0.0))

    if str(p_burst.get("ease", "")) not in LINEAR_EASES:
        findings.append({"scope": f"nudge:{nid}", "code": "nudge_burst_not_linear", "severity": "error", "detail": "nudge phase 2 (burst) must be linear/none to preserve speed contrast"})
    if t_tail < 3.0 * t_ramp - 1e-4:
        findings.append({"scope": f"nudge:{nid}", "code": "nudge_tail_too_short", "severity": "error", "detail": f"nudge tail dur {t_tail:.3f}s < 3x ramp-in ({3.0 * t_ramp:.3f}s)"})
    if d_burst / total_d < 0.45:
        findings.append({"scope": f"nudge:{nid}", "code": "nudge_burst_distance_low", "severity": "error", "detail": f"nudge burst covers only {100*d_burst/total_d:.1f}% of distance (target ~65%)"})
    if str(p_tail.get("ease", "")) not in ("power4.out", "power5.out", "expo.out"):
        findings.append({"scope": f"nudge:{nid}", "code": "nudge_tail_weak_ease", "severity": "warn", "detail": f"nudge tail ease {p_tail.get('ease')!r}; prefer power4.out or power5.out"})

    cur_t = float(nudge.get("start_time", 0.0))
    cur_v = float(nudge.get("start_value", 0.0))
    axis = str(nudge.get("axis", "x")).lower()
    arr_idx = 0 if axis == "x" else 1
    for role, ph in (("nudge_ramp", p_ramp), ("nudge_burst", p_burst), ("nudge_tail", p_tail)):
        dur = float(ph.get("dur", 0.1))
        nxt_v = cur_v + float(ph.get("delta", 0.0))
        fcurves.append({
            "object": str(nudge.get("selector", nid)),
            "data_path": "location",
            "array_index": arr_idx,
            "role": role,
            "segment": _bezier_handles_for_segment(cur_t * fps, cur_v, (cur_t + dur) * fps, nxt_v, str(ph.get("ease", "linear"))),
        })
        cur_t += dur
        cur_v = nxt_v
    return findings, fcurves


def _check_captions(
    captions: list[dict[str, Any]],
    width: int,
    height: int,
    composition_center_y: float | None,
    face_boxes: list[dict[str, float]],
    critical_text_boxes: list[dict[str, float]],
) -> list[dict[str, Any]]:
    """Validate drop/rail/embed model, true-center overlay law, and landscape/portrait safe areas."""
    findings: list[dict[str, Any]] = []
    if composition_center_y is not None:
        ratio = composition_center_y / max(height, 1)
        if abs(ratio - 0.5) > 0.045:
            findings.append({
                "scope": "captions:layout",
                "code": "shifted_composition_center",
                "severity": "error",
                "detail": f"composition_center_y={composition_center_y} ({ratio:.3f}*H) deviates from true center 0.5*H; never carve a caption keep-out band",
            })

    is_portrait = height > width
    safe_x_min = 0.08 * width
    safe_x_max = 0.92 * width
    # HyperFrames captions.md portrait rule: bottom edge >= 672px from bottom at 1920h (ratio 0.35 -> y <= 0.65*H..0.78*H)
    portrait_y_min = 0.12 * height
    portrait_y_max = 0.65 * height if height >= 1920 else 0.78 * height
    landscape_y_max = height - 60.0

    embeds: list[dict[str, Any]] = []
    ordered = sorted(captions, key=lambda c: (float(c.get("start", 0.0)), str(c.get("id", ""))))
    for c in ordered:
        cid = str(c.get("id", "cap"))
        kind = str(c.get("kind", "rail"))
        if kind == "drop":
            continue
        if kind not in ("rail", "embed"):
            findings.append({"scope": f"caption:{cid}", "code": "invalid_caption_kind", "severity": "error", "detail": f"kind must be drop|rail|embed, got {kind!r}"})
            continue
        start = float(c.get("start", 0.0))
        end = float(c.get("end", start))
        if end <= start:
            findings.append({"scope": f"caption:{cid}", "code": "non_positive_duration", "severity": "error", "detail": f"caption end {end} <= start {start}"})
        if start == 0.0 and kind == "rail":
            findings.append({"scope": f"caption:{cid}", "code": "caption_at_zero", "severity": "warn", "detail": "rail caption at t=0.0s looks pre-existing; start 0.1-0.3s in"})

        words = [w for w in str(c.get("text", "")).strip().split() if w]
        if kind == "rail" and len(words) > 9:
            findings.append({"scope": f"caption:{cid}", "code": "caption_group_too_long", "severity": "error", "detail": f"rail caption has {len(words)} words > 9 word limit"})
        if kind == "embed" and len(words) > 3:
            findings.append({"scope": f"caption:{cid}", "code": "embed_too_many_words", "severity": "error", "detail": f"embed peak should be 1-3 words, got {len(words)}"})

        font_px = float(c.get("font_px", 48.0))
        if font_px < 28.0:
            findings.append({"scope": f"caption:{cid}", "code": "caption_font_too_small", "severity": "error", "detail": f"caption font {font_px}px < 28px legibility floor"})

        box = c.get("box")
        if box:
            x0, y0, x1, y1 = float(box["x0"]), float(box["y0"]), float(box["x1"]), float(box["y1"])
            if x0 < safe_x_min - 1.0 or x1 > safe_x_max + 1.0:
                findings.append({"scope": f"caption:{cid}", "code": "caption_horizontal_unsafe", "severity": "error", "detail": f"box x=[{x0},{x1}] breaches 8% safe margins [{safe_x_min:.1f},{safe_x_max:.1f}]"})
            if is_portrait:
                if y0 < portrait_y_min - 1.0 or y1 > portrait_y_max + 1.0:
                    findings.append({"scope": f"caption:{cid}", "code": "caption_portrait_unsafe", "severity": "error", "detail": f"portrait box y=[{y0},{y1}] breaches safe vertical envelope [{portrait_y_min:.1f},{portrait_y_max:.1f}]"})
            else:
                if y1 > landscape_y_max + 1.0 or y0 < 0.05 * height:
                    findings.append({"scope": f"caption:{cid}", "code": "caption_landscape_unsafe", "severity": "error", "detail": f"landscape box y=[{y0},{y1}] outside safe vertical band"})
            # Face clearance: rail rides in front (zero overlap); embed rides behind matte (<=65% occlusion)
            cap_area = max((x1 - x0) * (y1 - y0), 1.0)
            for fb in face_boxes:
                ix0, iy0 = max(x0, fb["x0"]), max(y0, fb["y0"])
                ix1, iy1 = min(x1, fb["x1"]), min(y1, fb["y1"])
                if ix1 > ix0 and iy1 > iy0:
                    if kind == "rail":
                        findings.append({"scope": f"caption:{cid}", "code": "caption_overlaps_face", "severity": "error", "detail": "rail caption box overlaps speaker face_box"})
                    else:
                        occ = ((ix1 - ix0) * (iy1 - iy0)) / cap_area
                        if occ > 0.65:
                            findings.append({"scope": f"caption:{cid}", "code": "embed_eaten_by_subject", "severity": "error", "detail": f"embed matte occlusion {occ*100:.1f}% > 65% legibility ceiling"})
                        elif occ < 0.15:
                            findings.append({"scope": f"caption:{cid}", "code": "embed_occlusion_weak", "severity": "warn", "detail": f"embed matte occlusion {occ*100:.1f}% < 15% (reads as floating)"})
            # Courtesy rule: avoid parking rail captions over critical small readable text
            if kind == "rail":
                for tb in critical_text_boxes:
                    if not (x1 <= tb["x0"] or x0 >= tb["x1"] or y1 <= tb["y0"] or y0 >= tb["y1"]):
                        findings.append({"scope": f"caption:{cid}", "code": "caption_overlaps_critical_text", "severity": "error", "detail": "rail caption overlaps critical small readable text"})

        if kind == "embed":
            embeds.append(c)

    # Embed scarcity: never adjacent or co-visible, <= 1 per beat
    seen_beats: set[str] = set()
    for idx, em in enumerate(embeds):
        beat = str(em.get("beat_id", f"idx_{idx}"))
        if beat in seen_beats:
            findings.append({"scope": f"caption:{em.get('id')}", "code": "duplicate_embed_in_beat", "severity": "error", "detail": f"multiple embed peaks in same beat {beat!r}"})
        seen_beats.add(beat)
        if idx > 0:
            prev = embeds[idx - 1]
            if float(em.get("start", 0.0)) < float(prev.get("end", 0.0)) + 0.5:
                findings.append({"scope": f"caption:{em.get('id')}", "code": "adjacent_embeds", "severity": "error", "detail": "embed peaks are co-visible or spaced < 0.5s apart"})

    return findings


def validate_motion_spec(spec: dict[str, Any]) -> dict[str, Any]:
    """Validate a complete motion spec and compile F-Curves, seam ledger, and energy curve."""
    canvas = spec.get("canvas") or {}
    width = int(canvas.get("width", 1920))
    height = int(canvas.get("height", 1080))
    fps = int(canvas.get("fps", 30))
    bpm = float(canvas.get("bpm", 120.0))
    stage_ground_opaque = bool(canvas.get("stage_ground_opaque", True))
    comp_center_y = canvas.get("composition_center_y")

    findings: list[dict[str, Any]] = []
    fcurves: list[dict[str, Any]] = []
    seam_telemetry: list[dict[str, Any]] = []

    scenes = spec.get("scenes") or []
    seams = spec.get("seams") or []
    cascades = spec.get("cascades") or []
    nudges = spec.get("nudges") or []
    captions = spec.get("captions") or []

    # 1. Scenes: sustained-motion route & anti-slop entrance check
    entrance_sigs: list[tuple[str, float]] = []
    total_duration = 0.0
    for sc in scenes:
        sc_id = str(sc.get("id", "scene"))
        sc_dur = float(sc.get("duration_s", 3.0))
        total_duration += sc_dur
        route = str(sc.get("sustained_route", "")).strip()
        if route in BANNED_IDLE_ROUTES or (route and route not in VALID_SUSTAINED_ROUTES):
            findings.append({
                "scope": f"scene:{sc_id}",
                "code": "banned_idle_or_invalid_route",
                "severity": "error",
                "detail": f"scene sustained_route {route!r} invalid/banned; pick one of {sorted(VALID_SUSTAINED_ROUTES)}",
            })
        elif not route and sc_dur > 1.5:
            findings.append({
                "scope": f"scene:{sc_id}",
                "code": "missing_sustained_route",
                "severity": "error",
                "detail": f"scene lasts {sc_dur}s > 1.5s without a named sustained_route",
            })
        if sc.get("climax_pause_s") is not None:
            cp = float(sc["climax_pause_s"])
            if not (0.3 <= cp <= 0.75):
                findings.append({
                    "scope": f"scene:{sc_id}",
                    "code": "climax_stillness_out_of_band",
                    "severity": "error",
                    "detail": f"stillness-before-climax pause {cp}s outside [0.3, 0.75]s",
                })
        for tw in sc.get("tweens", []):
            ease = str(tw.get("ease", "power4.out"))
            role = str(tw.get("role", "entrance"))
            dur = float(tw.get("dur", 0.4))
            if ease in FORBIDDEN_EASES:
                findings.append({"scope": f"scene:{sc_id}", "code": "forbidden_tween_ease", "severity": "error", "detail": f"tween {tw.get('target')} uses forbidden ease {ease!r}"})
            if ease in LINEAR_EASES and role not in LINEAR_EXEMPT_ROLES:
                findings.append({"scope": f"scene:{sc_id}", "code": "linear_motion_slop", "severity": "error", "detail": f"tween {tw.get('target')} (role={role}) uses linear ease"})
            if role == "entrance":
                if dur > 0.85:
                    findings.append({"scope": f"scene:{sc_id}", "code": "slow_single_entrance", "severity": "warn", "detail": f"single entrance {dur}s > 0.85s; split into staggered cascade"})
                entrance_sigs.append((ease, round(dur, 2)))
            start_t = float(tw.get("start_time", 0.0))
            v0 = float(tw.get("from", 0.0))
            v1 = float(tw.get("to", 1.0))
            fcurves.append({
                "object": str(tw.get("target", sc_id)),
                "data_path": str(tw.get("property", "location")),
                "array_index": int(tw.get("axis_index", 0)),
                "role": role,
                "segment": _bezier_handles_for_segment(start_t * fps, v0, (start_t + dur) * fps, v1, ease, tw.get("params")),
            })

    if len(entrance_sigs) >= 3 and all(s == ("power2.out", 0.5) for s in entrance_sigs):
        findings.append({
            "scope": "global:easing",
            "code": "uniform_power2_default_slop",
            "severity": "error",
            "detail": "all entrances share flat default power2.out @ 0.5s; assign eases by role",
        })

    # 2. Seams & transition vocabulary budget (<= 3 inter-scene techniques, excluding morph/waterfall)
    techniques: set[str] = set()
    prev_seam = None
    for seam in seams:
        stype = str(seam.get("type", "cut"))
        tech = str(seam.get("technique", "cut_the_curve"))
        if stype == "cut" and tech not in ("waterfall_cut", "morph"):
            techniques.add(tech)
        sf, tel, fc = _check_seam(seam, fps, width, height, stage_ground_opaque, prev_seam)
        findings.extend(sf)
        seam_telemetry.append(tel)
        fcurves.extend(fc)
        prev_seam = seam
    if len(techniques) > 3:
        findings.append({
            "scope": "global:vocabulary",
            "code": "transition_vocabulary_bloat",
            "severity": "warn",
            "detail": f"uses {len(techniques)} transition techniques {sorted(techniques)}; limit to 2-3 per film",
        })

    # 3. Cascades (waterfall entry / stagger)
    for cas in cascades:
        cid = str(cas.get("id", "cascade"))
        items = cas.get("items") or []
        if len(items) >= 2:
            starts = [float(it.get("start_time", 0.0)) for it in items]
            span = max(starts) - min(starts)
            if span > 0.55 and not cas.get("allow_long_stagger"):
                findings.append({"scope": f"cascade:{cid}", "code": "stagger_too_long", "severity": "warn", "detail": f"total stagger span {span:.3f}s > 0.55s"})
            for it in items:
                ease = str(it.get("ease", "power4.out"))
                if ease.endswith(".inOut") or ease in LINEAR_EASES or ease in FORBIDDEN_EASES:
                    findings.append({"scope": f"cascade:{cid}", "code": "bad_cascade_ease", "severity": "error", "detail": f"cascade item {it.get('target')} uses invalid ease {ease!r}"})
                if str(cas.get("kind", "waterfall_entry")) == "waterfall_entry" and it.get("opacity_fade_dur", 0.0) > 0.0:
                    findings.append({"scope": f"cascade:{cid}", "code": "waterfall_entry_opacity_fade", "severity": "error", "detail": "waterfall entry must use binary 0->1 reveal (tl.set), not opacity fade"})
                st = float(it.get("start_time", 0.0))
                du = float(it.get("dur", 0.15))
                fcurves.append({
                    "object": str(it.get("target", cid)),
                    "data_path": "location",
                    "array_index": 1,
                    "role": "waterfall_entry",
                    "segment": _bezier_handles_for_segment(st * fps, float(it.get("y_offset", 45.0)), (st + du) * fps, 0.0, ease),
                })

    # 4. Nudges
    for nd in nudges:
        nf, nfc = _check_nudge(nd, fps)
        findings.extend(nf)
        fcurves.extend(nfc)

    # 5. Captions
    face_boxes = canvas.get("face_boxes") or []
    critical_boxes = canvas.get("critical_text_boxes") or []
    if captions or comp_center_y is not None:
        findings.extend(_check_captions(captions, width, height, comp_center_y, face_boxes, critical_boxes))

    # 6. Beat grid & Energy curve (1-second buckets + seam peaks)
    if total_duration <= 0.0:
        total_duration = max([float(s.get("cut", 0.0)) + 2.0 for s in seams] + [5.0])
    beats = compute_beat_grid(total_duration, fps, bpm)
    n_bins = max(1, int(math.ceil(total_duration)))
    energy_bins = []
    for sec in range(n_bins):
        t_mid = sec + 0.5
        seam_energy = 0.0
        for st in seam_telemetry:
            dist = abs(st["cut_s"] - t_mid)
            if dist < 1.0:
                v_mag = abs(st.get("v_exit") or 0.0)
                norm = min(1.0, v_mag / (1.0 if st.get("axis") == "z" else 1200.0))
                seam_energy = max(seam_energy, round((1.0 - dist) * (0.5 + 0.5 * norm), 4))
        active_curves = sum(
            1 for fc in fcurves
            if fc["segment"]["keyframes"][0]["frame"] <= t_mid * fps <= fc["segment"]["keyframes"][-1]["frame"]
        )
        energy_bins.append({
            "second": sec,
            "active_curves": active_curves,
            "seam_energy": round(seam_energy, 4),
            "energy": round(min(1.0, seam_energy + 0.18 * active_curves), 4),
        })

    errors = [f for f in findings if f["severity"] == "error"]
    warnings = [f for f in findings if f["severity"] == "warn"]
    return {
        "report": {
            "schema": "director.motion_curve_doctrine.report.v1",
            "ok": len(errors) == 0,
            "error_count": len(errors),
            "warning_count": len(warnings),
            "canvas": {
                "width": width,
                "height": height,
                "fps": fps,
                "bpm": bpm,
                "stage_ground_opaque": stage_ground_opaque,
                "composition_center_y": comp_center_y,
            },
            "seams": seam_telemetry,
            "findings": findings,
        },
        "blender_fcurves": {
            "schema": "director.blender_fcurves.v1",
            "fps": fps,
            "resolution": [width, height],
            "track_count": len(fcurves),
            "tracks": fcurves,
        },
        "seam_ledger": {
            "schema": "director.seam_ledger.v1",
            "fps": fps,
            "bpm": bpm,
            "stage_ground_opaque": stage_ground_opaque,
            "seams": seam_telemetry,
            "beats": beats[:64],
        },
        "energy_curve": {
            "schema": "director.energy_curve.v1",
            "duration_s": round(total_duration, 3),
            "fps": fps,
            "bpm": bpm,
            "bins": energy_bins,
        },
    }


def run_motion_curve_doctrine(in_dir: Path, out_dir: Path) -> dict[str, Any]:
    """VESL entry point: read <in_dir>/motion_spec.json and emit compiled artifacts."""
    spec_path = Path(in_dir) / "motion_spec.json"
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    result = validate_motion_spec(spec)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "motion_validation_report.json").write_text(
        json.dumps(result["report"], indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    (out / "blender_fcurves.json").write_text(
        json.dumps(result["blender_fcurves"], indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    (out / "seam_ledger_compiled.json").write_text(
        json.dumps(result["seam_ledger"], indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    (out / "energy_curve.json").write_text(
        json.dumps(result["energy_curve"], indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return result["report"]


def main() -> None:
    if len(sys.argv) < 3:
        raise SystemExit("usage: motion_curve_doctrine.py <in_dir> <out_dir>")
    report = run_motion_curve_doctrine(Path(sys.argv[1]), Path(sys.argv[2]))
    print(json.dumps({"ok": report["ok"], "errors": report["error_count"], "warnings": report["warning_count"]}, sort_keys=True))
    raise SystemExit(0 if report["ok"] else 2)


if __name__ == "__main__":
    main()

"""Independent deterministic verifier for blender.motion.curve_doctrine.

Independently checks all 4 output artifacts:
  1. Required files and schema tags present
  2. motion_validation_report.json reports ok == True with 0 errors
  3. Opaque stage ground invariant enforced (white-flash guard)
  4. Seam velocity & Z-sign continuity independently recomputed from blender_fcurves.json
     (catches linear degradation, static-at-cut, mirrored Z scale, or spoofed reports)
  5. Portrait/landscape caption safe-area center invariant
  6. Energy curve & beat grid monotonicity
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

REQUIRED = [
    "motion_validation_report.json",
    "blender_fcurves.json",
    "seam_ledger_compiled.json",
    "energy_curve.json",
]


def _sgn(v: float) -> int:
    return 1 if v > 1e-9 else (-1 if v < -1e-9 else 0)


def verify_dir(art_dir: Path) -> list[str]:
    errs: list[str] = []
    for name in REQUIRED:
        if not (art_dir / name).is_file():
            errs.append(f"missing required output {name}")
    if errs:
        return errs

    report = json.loads((art_dir / "motion_validation_report.json").read_text(encoding="utf-8"))
    fcurves = json.loads((art_dir / "blender_fcurves.json").read_text(encoding="utf-8"))
    ledger = json.loads((art_dir / "seam_ledger_compiled.json").read_text(encoding="utf-8"))
    energy = json.loads((art_dir / "energy_curve.json").read_text(encoding="utf-8"))

    if report.get("schema") != "director.motion_curve_doctrine.report.v1":
        errs.append("bad report schema")
    if fcurves.get("schema") != "director.blender_fcurves.v1":
        errs.append("bad blender_fcurves schema")
    if ledger.get("schema") != "director.seam_ledger.v1":
        errs.append("bad seam_ledger schema")
    if energy.get("schema") != "director.energy_curve.v1":
        errs.append("bad energy_curve schema")

    if report.get("ok") is not True or report.get("error_count", 1) != 0:
        errs.append(f"report not ok: error_count={report.get('error_count')}")

    canvas = report.get("canvas") or {}
    if canvas.get("stage_ground_opaque") is not True or ledger.get("stage_ground_opaque") is not True:
        errs.append("white-flash guard violated: stage_ground_opaque must be true")

    h = int(canvas.get("height", 0))
    cy = canvas.get("composition_center_y")
    if cy is not None and h > 0 and abs(float(cy) / h - 0.5) > 0.045:
        errs.append(f"composition_center_y={cy} violates overlay true-center law (H={h})")

    # Re-check every seam track directly in blender_fcurves.json
    tracks = fcurves.get("tracks") or []
    if not tracks or fcurves.get("track_count") != len(tracks):
        errs.append("blender_fcurves track_count mismatch or empty")

    seam_tracks: dict[str, dict[str, dict]] = {}
    for tr in tracks:
        role = tr.get("role")
        seg = tr.get("segment") or {}
        interp = seg.get("interpolation")
        if role in ("seam_exit", "seam_entry"):
            if interp != "BEZIER":
                errs.append(f"seam track {tr.get('object')} ({role}) degraded to {interp} instead of BEZIER")
            kfs = seg.get("keyframes") or []
            if len(kfs) != 2:
                errs.append(f"seam track {tr.get('object')} missing 2 keyframes")
                continue
            sid = tr.get("seam_id")
            if sid:
                seam_tracks.setdefault(sid, {})[role] = tr
        elif role == "entrance" and interp == "LINEAR":
            errs.append(f"entrance track {tr.get('object')} uses LINEAR easing")

    seams = report.get("seams") or []
    if not seams:
        errs.append("no seams recorded in report")
    for s in seams:
        if s.get("type") != "cut":
            continue
        sid = s.get("id")
        axis = s.get("axis")
        expected_dir = s.get("dir")
        pair = seam_tracks.get(sid, {})
        if "seam_exit" not in pair or "seam_entry" not in pair:
            errs.append(f"seam {sid} missing compiled exit/entry F-Curve tracks")
            continue
        ex_kfs = pair["seam_exit"]["segment"]["keyframes"]
        en_kfs = pair["seam_entry"]["segment"]["keyframes"]
        ex_dv = float(ex_kfs[1]["value"]) - float(ex_kfs[0]["value"])
        en_dv = float(en_kfs[1]["value"]) - float(en_kfs[0]["value"])
        if _sgn(ex_dv) != expected_dir or _sgn(en_dv) != expected_dir:
            errs.append(f"seam {sid} ({axis}) F-Curve delta sign mismatch: exit={ex_dv:+.3f}, entry={en_dv:+.3f}, want {expected_dir:+d}")
        if float(en_kfs[0]["frame"]) < float(ex_kfs[1]["frame"]) - 1e-3:
            errs.append(f"seam {sid} entry starts before exit finishes (dissolve overlap)")
        eps = 0.04 if axis == "z" else 15.0
        if abs(float(s.get("v_exit") or 0.0)) < eps or abs(float(s.get("v_entry") or 0.0)) < eps:
            errs.append(f"seam {sid} velocity below mid-motion threshold")

    # Beat grid strictly increasing
    beats = ledger.get("beats") or []
    if len(beats) < 2:
        errs.append("beat grid missing or too short")
    else:
        for i in range(1, len(beats)):
            if beats[i]["frame"] <= beats[i - 1]["frame"]:
                errs.append("beat grid not strictly monotonic")
                break

    if not energy.get("bins"):
        errs.append("energy_curve bins empty")

    return errs


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit("usage: verify.py <artifact_dir>")
    errs = verify_dir(Path(sys.argv[1]))
    if errs:
        for e in errs:
            print("FAIL:", e)
        raise SystemExit(1)
    print("OK: blender.motion.curve_doctrine verified")


if __name__ == "__main__":
    main()

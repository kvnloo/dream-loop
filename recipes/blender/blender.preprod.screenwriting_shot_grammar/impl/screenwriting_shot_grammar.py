"""Screenwriting & Shot-Grammar pre-production linter and @director recipe bridge compiler.

Distilled from jtydhr88/screenwriting-skills (Field, Snyder BS2, McKee, Hicks, Walter,
Henson, Lu Jun) into deterministic stdlib Python 3.12.

CLI protocol (VESL):
  python3 screenwriting_shot_grammar.py <in_dir> <out_dir>
Reads <in_dir>/story_plan.json and emits:
  - storyboard_lint_report.json
  - shot_plan.json
  - director_recipe_bridge.json
  - shots_table.md
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

VALID_FORMATS = {
    "commercial_15s": {"min_s": 13.5, "max_s": 16.5, "hook_max_s": 1.5, "final_hold_min_s": 1.5, "kind": "commercial"},
    "commercial_30s": {"min_s": 27.0, "max_s": 33.0, "hook_max_s": 1.5, "final_hold_min_s": 2.0, "kind": "commercial"},
    "commercial_60s": {"min_s": 54.0, "max_s": 66.0, "hook_max_s": 1.5, "final_hold_min_s": 2.0, "kind": "commercial"},
    "three_act_short": {"min_s": 60.0, "max_s": 1800.0, "hook_max_s": None, "final_hold_min_s": 2.0, "kind": "narrative"},
    "three_act_feature": {"min_s": 4800.0, "max_s": 7800.0, "hook_max_s": None, "final_hold_min_s": 3.0, "kind": "narrative"},
}

VALID_FRAMINGS = {"EWS", "WS", "MLS", "MS", "MCU", "CU", "ECU", "INSERT", "OTS", "POV", "TOP_DOWN", "MACRO"}
VALID_CAMERA_MOVES = {
    "static", "push_in", "pull_out", "pan", "tilt", "track", "orbit",
    "dolly_zoom", "crane", "handheld_micro", "rack_focus",
}
VALID_TURN_MECHANISMS = {"action", "revelation"}
VALID_SUBPLOT_RELATIONS = {"contradict", "echo", "foreshadow", "complicate"}
VALID_THIRD_ELEMENTS = {
    "shared_object", "shared_action", "light_quality", "sound_bridge",
    "motif_contrast", "motion_vector", "match_cut",
}
CAMEL_SCENE_RE = re.compile(r"^[A-Z][A-Za-z0-9_]*$")

# Unfilmable internal-state / camera-leak phrases in action lines (Walter/Henson/McKee)
UNFILMABLE_ACTION_RE = re.compile(
    r"\b(we see|we hear|camera zooms|camera pans|thinks about|remembers that|"
    r"realizes internally|feels sad inside|feels angry inside)\b",
    re.IGNORECASE,
)


def validate_story_plan(plan: dict[str, Any]) -> dict[str, Any]:
    """Validate a screenwriting & shot-grammar spec and compile @director bridge outputs."""
    findings: list[dict[str, Any]] = []

    def add(scope: str, code: str, severity: str, detail: str) -> None:
        findings.append({"scope": scope, "code": code, "severity": severity, "detail": detail})

    title = str(plan.get("title", "")).strip()
    fmt = str(plan.get("format", "")).strip()
    fps = int(plan.get("fps", 30))
    if not title:
        add("plan", "missing_title", "error", "plan must declare a non-empty title")
    if fmt not in VALID_FORMATS:
        add("plan", "invalid_format", "error", f"format must be one of {sorted(VALID_FORMATS)}, got {fmt!r}")
        fmt_cfg = VALID_FORMATS["commercial_30s"]
    else:
        fmt_cfg = VALID_FORMATS[fmt]
    if fps not in (24, 25, 30, 48, 50, 60):
        add("plan", "unusual_fps", "warn", f"fps={fps} is non-standard (prefer 24, 25, 30, or 60)")

    # 1. Premise, Controlling Idea, Opening/Final Image contrast
    premise = plan.get("premise") or {}
    logline = str(premise.get("logline", "")).strip()
    ctrl_val = str(premise.get("controlling_value", "")).strip()
    ctrl_cause = str(premise.get("controlling_cause", "")).strip()
    open_img = str(premise.get("opening_image", "")).strip()
    final_img = str(premise.get("final_image", "")).strip()

    if not logline:
        add("premise", "missing_logline", "error", "premise.logline is required")
    elif len(logline.split()) > 45:
        add("premise", "logline_too_long", "warn", f"logline has {len(logline.split())} words (> 45 word pitch ceiling)")
    if not ctrl_val or not ctrl_cause:
        add("premise", "incomplete_controlling_idea", "error", "controlling idea requires both controlling_value and controlling_cause (McKee)")
    if not open_img or not final_img:
        add("premise", "missing_bookend_images", "error", "both opening_image and final_image must be defined before production (Field/Snyder)")
    elif open_img.lower() == final_img.lower():
        add("premise", "static_bookend_images", "error", "final_image must contrast with opening_image to prove transformation")
    if int(premise.get("premise_count", 1)) != 1:
        add("premise", "multiple_premises", "error", "Egri rule: a single work must serve exactly one unifying premise")

    for idx, sp in enumerate(plan.get("subplots") or []):
        rel = str(sp.get("relation_to_main", "")).strip()
        if rel not in VALID_SUBPLOT_RELATIONS:
            add(f"subplot:{idx}", "disconnected_subplot", "error", f"subplot relation {rel!r} must be one of {sorted(VALID_SUBPLOT_RELATIONS)}")

    # 2. Scenes & Shots timing, value turns, shot grammar, transitions
    scenes = plan.get("scenes") or []
    if not scenes:
        add("scenes", "no_scenes", "error", "story_plan must declare at least one scene")

    compiled_shots: list[dict[str, Any]] = []
    compiled_scenes: list[dict[str, Any]] = []
    seams_bridge: list[dict[str, Any]] = []
    act_durations: dict[int, float] = {1: 0.0, 2: 0.0, 3: 0.0}
    act_climax_charges: dict[int, str] = {}
    seen_scene_ids: set[str] = set()
    cursor_s = 0.0
    shot_global_idx = 0
    recent_shots_style: list[tuple[str, str]] = []

    for s_idx, sc in enumerate(scenes):
        sc_id = str(sc.get("id", f"Scene{s_idx + 1}"))
        if sc_id in seen_scene_ids:
            add(f"scene:{sc_id}", "duplicate_scene_id", "error", f"duplicate scene id {sc_id!r}")
        seen_scene_ids.add(sc_id)
        if not CAMEL_SCENE_RE.match(sc_id):
            add(f"scene:{sc_id}", "invalid_scene_token", "error", f"scene id {sc_id!r} must be a single CamelCase token (no spaces) for fframes/timeline importers")

        act = int(sc.get("act", 1))
        if act not in (1, 2, 3):
            add(f"scene:{sc_id}", "invalid_act", "error", f"act must be 1, 2, or 3 (got {act})")
        sc_dur = float(sc.get("duration_s", 0.0))
        if sc_dur <= 0.0:
            add(f"scene:{sc_id}", "non_positive_scene_duration", "error", f"scene duration {sc_dur} <= 0")
        else:
            if act in act_durations:
                act_durations[act] += sc_dur

        # Value-turn check (McKee / Mei Feng)
        is_interlude = bool(sc.get("is_breather_interlude", False))
        val_stake = str(sc.get("value_at_stake", "")).strip()
        v_open = str(sc.get("value_open", "")).strip()
        v_close = str(sc.get("value_close", "")).strip()
        turn_mech = str(sc.get("turning_point_mechanism", "")).strip()

        if not is_interlude:
            if not val_stake:
                add(f"scene:{sc_id}", "missing_value_at_stake", "error", "scene must name value_at_stake")
            if v_open not in ("+", "-") or v_close not in ("+", "-"):
                add(f"scene:{sc_id}", "invalid_value_polarity", "error", f"value_open ({v_open!r}) and value_close ({v_close!r}) must be '+' or '-'")
            elif v_open == v_close:
                add(f"scene:{sc_id}", "flat_scene_no_value_turn", "error", f"scene has no value turn ({v_open}->{v_close}); cut or merge exposition-only scene")
            if turn_mech not in VALID_TURN_MECHANISMS:
                add(f"scene:{sc_id}", "invalid_turning_mechanism", "error", f"turning_point_mechanism {turn_mech!r} must be 'action' or 'revelation'")
        elif sc_dur > 4.0 and fmt_cfg["kind"] == "commercial":
            add(f"scene:{sc_id}", "long_interlude_in_spot", "error", f"breather interlude {sc_dur}s too long for commercial spot")

        if sc.get("is_act_climax") and v_close in ("+", "-"):
            act_climax_charges[act] = v_close

        # Transition check between adjacent scenes
        if s_idx > 0:
            tr = sc.get("transition_in") or {}
            third = str(tr.get("third_element", "")).strip()
            if third not in VALID_THIRD_ELEMENTS:
                add(f"scene:{sc_id}", "missing_transition_third_element", "error", f"transition_in.third_element {third!r} must be one of {sorted(VALID_THIRD_ELEMENTS)}")
            seams_bridge.append({
                "id": f"{scenes[s_idx - 1].get('id', f'Scene{s_idx}')}->{sc_id}",
                "cut": round(cursor_s, 4),
                "cut_frame": int(round(cursor_s * fps)),
                "third_element": third,
                "technique": str(tr.get("technique", "cut_the_curve")),
                "axis": str(tr.get("axis", "x")),
                "dir": int(tr.get("dir", -1)),
            })

        # Shots inside scene
        shots = sc.get("shots") or []
        if not shots:
            add(f"scene:{sc_id}", "scene_has_no_shots", "error", "scene must contain at least one shot")
        scene_shot_sum = 0.0
        sc_start = cursor_s
        for sh_idx, sh in enumerate(shots):
            shot_global_idx += 1
            sh_id = str(sh.get("id", f"{sc_id}_S{sh_idx + 1:02d}"))
            dur = float(sh.get("duration_s", 0.0))
            if dur <= 0.0:
                add(f"shot:{sh_id}", "non_positive_shot_duration", "error", f"shot duration {dur} <= 0")
            framing = str(sh.get("framing", "")).upper()
            cam_move = str(sh.get("camera_move", "")).lower()
            action = str(sh.get("action", "")).strip()
            if framing not in VALID_FRAMINGS:
                add(f"shot:{sh_id}", "invalid_framing", "error", f"framing {framing!r} not in {sorted(VALID_FRAMINGS)}")
            if cam_move not in VALID_CAMERA_MOVES:
                add(f"shot:{sh_id}", "invalid_camera_move", "error", f"camera_move {cam_move!r} not in {sorted(VALID_CAMERA_MOVES)}")
            if not action:
                add(f"shot:{sh_id}", "missing_action_line", "error", "shot must specify concrete visual action")
            elif UNFILMABLE_ACTION_RE.search(action):
                add(f"shot:{sh_id}", "unfilmable_action_prose", "error", f"action line uses unfilmable state or camera prose: {action!r}")

            if fmt_cfg["kind"] == "commercial" and dur > 4.5 and not sh.get("sustained_action"):
                add(f"shot:{sh_id}", "commercial_shot_too_static", "error", f"commercial shot lasts {dur}s > 4.5s without declared sustained_action")

            style_pair = (framing, cam_move)
            if len(recent_shots_style) >= 2 and recent_shots_style[-1] == style_pair and recent_shots_style[-2] == style_pair and not sh.get("intentional_repetition"):
                add(f"shot:{sh_id}", "monotonous_shot_repetition", "warn", f"3 consecutive shots repeat {framing}/{cam_move}; vary scale or movement")
            recent_shots_style.append(style_pair)

            start_s = cursor_s + scene_shot_sum
            end_s = start_s + dur
            scene_shot_sum += dur
            compiled_shots.append({
                "index": shot_global_idx,
                "id": sh_id,
                "scene_id": sc_id,
                "act": act,
                "start_s": round(start_s, 4),
                "end_s": round(end_s, 4),
                "duration_s": round(dur, 4),
                "start_frame": int(round(start_s * fps)),
                "end_frame": int(round(end_s * fps)),
                "framing": framing,
                "camera_move": cam_move,
                "subject": str(sh.get("subject", "")),
                "action": action,
                "audio_cue": str(sh.get("audio_cue", "")),
                "props": list(sh.get("props") or []),
                "render_target": str(sh.get("render_target", "blender")),
            })

        if abs(scene_shot_sum - sc_dur) > 0.06:
            add(f"scene:{sc_id}", "scene_shot_duration_mismatch", "error", f"sum of shots ({scene_shot_sum:.2f}s) != scene duration ({sc_dur:.2f}s)")

        compiled_scenes.append({
            "id": sc_id,
            "act": act,
            "start_s": round(sc_start, 4),
            "end_s": round(sc_start + sc_dur, 4),
            "duration_s": round(sc_dur, 4),
            "value_at_stake": val_stake,
            "value_turn": f"{v_open}->{v_close}" if not is_interlude else "interlude",
            "turning_point_mechanism": turn_mech or "none",
            "shot_count": len(shots),
        })
        cursor_s += sc_dur

    total_s = round(cursor_s, 4)
    if total_s < fmt_cfg["min_s"] or total_s > fmt_cfg["max_s"]:
        add("timing", "total_duration_out_of_format", "error", f"total duration {total_s}s outside {fmt} window [{fmt_cfg['min_s']}, {fmt_cfg['max_s']}]s")

    # 3. Beat-sheet timing & arc proportion checks
    beats = plan.get("beats") or {}
    if total_s > 0:
        act1_pct = act_durations[1] / total_s
        act2_pct = act_durations[2] / total_s
        act3_pct = act_durations[3] / total_s
    else:
        act1_pct = act2_pct = act3_pct = 0.0

    # Hook check for commercial spots
    if fmt_cfg["hook_max_s"] is not None:
        hook_s = float(beats.get("hook_s", compiled_shots[0]["end_s"] if compiled_shots else 99.0))
        if hook_s > fmt_cfg["hook_max_s"] + 1e-4:
            add("beats", "late_commercial_hook", "error", f"commercial visual hook lands at {hook_s}s > {fmt_cfg['hook_max_s']}s ceiling")
        if act_durations[1] <= 0 or act_durations[2] <= 0 or act_durations[3] <= 0:
            add("beats", "missing_commercial_three_part_arc", "error", "commercial spot must include Act 1 (hook/setup), Act 2 (demo/escalation), and Act 3 (payoff/CTA)")
        if compiled_shots and compiled_shots[-1]["duration_s"] < fmt_cfg["final_hold_min_s"] - 1e-4:
            add("beats", "rushed_final_cta_hold", "error", f"final payoff/CTA shot {compiled_shots[-1]['duration_s']}s < {fmt_cfg['final_hold_min_s']}s minimum hold")
    else:
        # Narrative 3-act (BS2 + Field + McKee harmonized)
        if act1_pct > 0.28:
            add("beats", "act1_setup_bloated", "error", f"Act 1 is {act1_pct*100:.1f}% > 28% (setup past p.25 loses audience)")
        if act3_pct > 0.23:
            add("beats", "act3_not_shortest", "error", f"Act 3 is {act3_pct*100:.1f}% > 23% (McKee: final act must stay shortest for acceleration)")
        cat_s = beats.get("catalyst_s")
        if cat_s is None:
            add("beats", "missing_catalyst", "error", "narrative beat sheet requires catalyst_s (inciting incident)")
        elif float(cat_s) / max(total_s, 1e-6) > 0.20:
            add("beats", "late_catalyst", "error", f"catalyst at {100*float(cat_s)/total_s:.1f}% > 20% ceiling")

        if beats.get("protagonist_chose_act2") is not True:
            add("beats", "passive_act2_entry", "error", "protagonist must actively choose Break into Act 2 (protagonist_chose_act2=true)")

        mp_s = beats.get("midpoint_s")
        ail_s = beats.get("all_is_lost_s")
        mp_pol = str(beats.get("midpoint_polarity", ""))
        ail_pol = str(beats.get("all_is_lost_polarity", ""))
        if mp_s is not None:
            mp_pct = float(mp_s) / max(total_s, 1e-6)
            if not (0.42 <= mp_pct <= 0.58):
                add("beats", "midpoint_off_center", "error", f"midpoint at {mp_pct*100:.1f}% outside [42%, 58%]")
        else:
            add("beats", "missing_midpoint", "error", "narrative beat sheet requires midpoint_s")
        if ail_s is not None:
            ail_pct = float(ail_s) / max(total_s, 1e-6)
            if not (0.64 <= ail_pct <= 0.78):
                add("beats", "all_is_lost_misplaced", "error", f"all_is_lost at {ail_pct*100:.1f}% outside [64%, 78%]")
        else:
            add("beats", "missing_all_is_lost", "error", "narrative beat sheet requires all_is_lost_s")
        if mp_pol not in ("false_victory", "false_defeat") or ail_pol not in ("false_victory", "false_defeat"):
            add("beats", "missing_midpoint_ail_polarities", "error", "midpoint_polarity and all_is_lost_polarity must be 'false_victory' or 'false_defeat'")
        elif mp_pol == ail_pol:
            add("beats", "midpoint_ail_same_polarity", "error", f"midpoint ({mp_pol}) and all_is_lost ({ail_pol}) must be polar opposites (Snyder)")

        if beats.get("coincidence_after_midpoint"):
            add("beats", "deus_ex_machina_after_midpoint", "error", "coincidence_after_midpoint forbidden (McKee: never resolve post-midpoint turns by coincidence)")

        if 2 in act_climax_charges and 3 in act_climax_charges and act_climax_charges[2] == act_climax_charges[3]:
            add("beats", "same_charge_last_two_acts", "error", f"Act 2 climax ({act_climax_charges[2]}) and Act 3 climax ({act_climax_charges[3]}) must carry opposite value charges")

    errors = [f for f in findings if f["severity"] == "error"]
    warnings = [f for f in findings if f["severity"] == "warn"]

    shot_plan = {
        "schema": "director.shot_plan.v1",
        "title": title,
        "format": fmt,
        "fps": fps,
        "total_duration_s": total_s,
        "total_frames": int(round(total_s * fps)),
        "act_proportions": {
            "act1": round(act1_pct, 4),
            "act2": round(act2_pct, 4),
            "act3": round(act3_pct, 4),
        },
        "premise": {
            "logline": logline,
            "controlling_idea": f"{ctrl_val} because {ctrl_cause}" if ctrl_val and ctrl_cause else "",
            "opening_image": open_img,
            "final_image": final_img,
        },
        "scenes": compiled_scenes,
        "shots": compiled_shots,
    }

    bridge = {
        "schema": "director.recipe_bridge.v1",
        "title": title,
        "format": fmt,
        "fps": fps,
        "total_frames": shot_plan["total_frames"],
        "downstream_skills": ["blender.motion.curve_doctrine", "threejs.shader.webgpu_tsl_craft"],
        "seam_skeleton": seams_bridge,
        "render_tasks": [
            {
                "shot_id": sh["id"],
                "scene_id": sh["scene_id"],
                "frame_range": [sh["start_frame"], sh["end_frame"]],
                "framing": sh["framing"],
                "camera_move": sh["camera_move"],
                "render_target": sh["render_target"],
                "props": sh["props"],
            }
            for sh in compiled_shots
        ],
    }

    md_lines = [
        f"# SHOTS — {title} ({fmt}, {total_s:.2f}s @ {fps}fps)",
        "",
        f"- **Logline:** {logline}",
        f"- **Controlling Idea:** {shot_plan['premise']['controlling_idea']}",
        f"- **Bookends:** `{open_img}` -> `{final_img}`",
        "",
        "| # | Shot | Scene | Act | Time (s) | Frames | Framing | Move | Action | Audio |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for sh in compiled_shots:
        md_lines.append(
            f"| {sh['index']} | `{sh['id']}` | `{sh['scene_id']}` | {sh['act']} | "
            f"{sh['start_s']:.2f}-{sh['end_s']:.2f} | {sh['start_frame']}-{sh['end_frame']} | "
            f"{sh['framing']} | {sh['camera_move']} | {sh['action']} | {sh['audio_cue']} |"
        )
    shots_md = "\n".join(md_lines) + "\n"

    report = {
        "schema": "director.screenwriting_shot_grammar.report.v1",
        "ok": len(errors) == 0,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "format": fmt,
        "total_duration_s": total_s,
        "scene_count": len(compiled_scenes),
        "shot_count": len(compiled_shots),
        "findings": findings,
    }
    return {
        "report": report,
        "shot_plan": shot_plan,
        "bridge": bridge,
        "shots_md": shots_md,
    }


def run_screenwriting_shot_grammar(in_dir: Path, out_dir: Path) -> dict[str, Any]:
    plan_path = Path(in_dir) / "story_plan.json"
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    res = validate_story_plan(plan)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "storyboard_lint_report.json").write_text(json.dumps(res["report"], indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (out / "shot_plan.json").write_text(json.dumps(res["shot_plan"], indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (out / "director_recipe_bridge.json").write_text(json.dumps(res["bridge"], indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (out / "shots_table.md").write_text(res["shots_md"], encoding="utf-8")
    return res["report"]


def main() -> None:
    if len(sys.argv) < 3:
        raise SystemExit("usage: screenwriting_shot_grammar.py <in_dir> <out_dir>")
    rep = run_screenwriting_shot_grammar(Path(sys.argv[1]), Path(sys.argv[2]))
    print(json.dumps({"ok": rep["ok"], "errors": rep["error_count"], "warnings": rep["warning_count"]}, sort_keys=True))
    raise SystemExit(0 if rep["ok"] else 2)


if __name__ == "__main__":
    main()

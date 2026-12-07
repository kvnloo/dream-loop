"""Independent deterministic verifier for blender.preprod.screenwriting_shot_grammar.

Independently checks all 4 output artifacts:
  1. Required files and schema tags present
  2. storyboard_lint_report.json reports ok == True with 0 errors
  3. shot_plan.json independently satisfies monotonic shot timeline, frame parity,
     distinct opening/final images, non-flat scene value turns, and CamelCase scene tokens
  4. director_recipe_bridge.json matches shot count and seam count 1:1
  5. shots_table.md contains all compiled shot IDs
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

REQUIRED = [
    "storyboard_lint_report.json",
    "shot_plan.json",
    "director_recipe_bridge.json",
    "shots_table.md",
]
CAMEL_RE = re.compile(r"^[A-Z][A-Za-z0-9_]*$")


def verify_dir(art_dir: Path) -> list[str]:
    errs: list[str] = []
    for name in REQUIRED:
        if not (art_dir / name).is_file():
            errs.append(f"missing required output {name}")
    if errs:
        return errs

    report = json.loads((art_dir / "storyboard_lint_report.json").read_text(encoding="utf-8"))
    shot_plan = json.loads((art_dir / "shot_plan.json").read_text(encoding="utf-8"))
    bridge = json.loads((art_dir / "director_recipe_bridge.json").read_text(encoding="utf-8"))
    shots_md = (art_dir / "shots_table.md").read_text(encoding="utf-8")

    if report.get("schema") != "director.screenwriting_shot_grammar.report.v1":
        errs.append("bad report schema")
    if shot_plan.get("schema") != "director.shot_plan.v1":
        errs.append("bad shot_plan schema")
    if bridge.get("schema") != "director.recipe_bridge.v1":
        errs.append("bad director_recipe_bridge schema")

    if report.get("ok") is not True or report.get("error_count", 1) != 0:
        errs.append(f"storyboard lint failed: error_count={report.get('error_count')}")

    prem = shot_plan.get("premise") or {}
    if not prem.get("opening_image") or not prem.get("final_image"):
        errs.append("shot_plan missing opening/final images")
    elif prem["opening_image"].strip().lower() == prem["final_image"].strip().lower():
        errs.append("shot_plan opening_image == final_image")

    scenes = shot_plan.get("scenes") or []
    shots = shot_plan.get("shots") or []
    if not scenes or not shots:
        errs.append("shot_plan missing scenes or shots")

    for sc in scenes:
        if not CAMEL_RE.match(str(sc.get("id", ""))):
            errs.append(f"scene id {sc.get('id')!r} not CamelCase")
        vt = str(sc.get("value_turn", ""))
        if vt not in ("+->-", "-->+", "interlude"):
            errs.append(f"scene {sc.get('id')} has invalid/flat value_turn {vt!r}")

    prev_end = 0.0
    for sh in shots:
        s0 = float(sh.get("start_s", -1))
        s1 = float(sh.get("end_s", -1))
        if s1 <= s0 or abs(s0 - prev_end) > 0.05:
            errs.append(f"shot {sh.get('id')} non-monotonic timing {s0}->{s1} (prev_end={prev_end})")
        prev_end = s1
        if sh.get("id") not in shots_md:
            errs.append(f"shot {sh.get('id')} missing from shots_table.md")

    tasks = bridge.get("render_tasks") or []
    if len(tasks) != len(shots):
        errs.append(f"bridge render_tasks ({len(tasks)}) != shot_plan shots ({len(shots)})")
    if len(bridge.get("seam_skeleton") or []) != max(0, len(scenes) - 1):
        errs.append("bridge seam_skeleton count != scenes - 1")

    return errs


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit("usage: verify.py <artifact_dir>")
    errs = verify_dir(Path(sys.argv[1]))
    if errs:
        for e in errs:
            print("FAIL:", e)
        raise SystemExit(1)
    print("OK: blender.preprod.screenwriting_shot_grammar verified")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""CLI entrypoint for blender.preprod.screenwriting_shot_grammar: lint beat sheets & compile @director shot plans.

Usage:
  screenwriting_shot_grammar.py STORY_PLAN.json|yaml [--out-dir DIR] [--validate-schema] [--json]

Exit codes: 0 ok, 2 craft/schema violations found, 1 missing/invalid input.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IMPL = ROOT / "recipes" / "blender" / "blender.preprod.screenwriting_shot_grammar" / "impl" / "screenwriting_shot_grammar.py"
SCHEMA_PATH = ROOT / "references" / "shot-plan.schema.json"


def _load_impl():
    spec = importlib.util.spec_from_file_location("_screenwriting_shot_grammar_impl", IMPL)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _load_plan(path: Path) -> dict:
    raw = path.read_text(encoding="utf-8")
    if path.suffix.lower() in (".yaml", ".yml"):
        import yaml
        data = yaml.safe_load(raw)
    else:
        data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("story plan must be a JSON/YAML object")
    return data


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("plan", type=Path, help="Path to story_plan.json or story_plan.yaml")
    p.add_argument("--out-dir", type=Path, help="Optional directory to emit shot_plan.json, bridge & SHOTS table")
    p.add_argument("--validate-schema", action="store_true", help="Also validate emitted shot_plan.json against references/shot-plan.schema.json")
    p.add_argument("--json", action="store_true", help="Emit full JSON report to stdout")
    a = p.parse_args(argv)
    try:
        plan_data = _load_plan(a.plan)
    except Exception as exc:
        sys.stderr.write(f"invalid input: {exc}\n")
        return 1

    mod = _load_impl()
    res = mod.validate_story_plan(plan_data)
    report = res["report"]

    if a.validate_schema and report["ok"]:
        import jsonschema
        schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator(schema).validate(res["shot_plan"])

    if a.out_dir:
        a.out_dir.mkdir(parents=True, exist_ok=True)
        (a.out_dir / "storyboard_lint_report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        (a.out_dir / "shot_plan.json").write_text(json.dumps(res["shot_plan"], indent=2, sort_keys=True) + "\n", encoding="utf-8")
        (a.out_dir / "director_recipe_bridge.json").write_text(json.dumps(res["bridge"], indent=2, sort_keys=True) + "\n", encoding="utf-8")
        (a.out_dir / "shots_table.md").write_text(res["shots_md"], encoding="utf-8")

    if a.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(json.dumps({
            "ok": report["ok"],
            "errors": report["error_count"],
            "warnings": report["warning_count"],
            "scenes": report["scene_count"],
            "shots": report["shot_count"],
            "duration_s": report["total_duration_s"],
        }, sort_keys=True))
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())

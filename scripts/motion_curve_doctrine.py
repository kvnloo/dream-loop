#!/usr/bin/env python3
"""CLI entrypoint for blender.motion.curve_doctrine: validate motion specs & compile Blender F-Curves.

Usage:
  motion_curve_doctrine.py SPEC.json [--out-dir DIR] [--json]

Exit codes: 0 ok, 2 craft violations found, 1 missing/invalid input.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IMPL = ROOT / "recipes" / "blender" / "blender.motion.curve_doctrine" / "impl" / "motion_curve_doctrine.py"


def _load_impl():
    spec = importlib.util.spec_from_file_location("_motion_curve_doctrine_impl", IMPL)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _load_spec(path: Path) -> dict:
    raw = path.read_text(encoding="utf-8")
    if path.suffix.lower() in (".yaml", ".yml"):
        import yaml  # optional dependency already in requirements-test.txt
        data = yaml.safe_load(raw)
    else:
        data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("motion spec must be a JSON/YAML object")
    return data


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("spec", type=Path, help="Path to motion_spec.json (or .yaml)")
    p.add_argument("--out-dir", type=Path, help="Optional directory to emit compiled F-Curves & ledger")
    p.add_argument("--json", action="store_true", help="Emit full JSON report to stdout")
    a = p.parse_args(argv)
    try:
        spec_data = _load_spec(a.spec)
    except Exception as exc:
        sys.stderr.write(f"invalid input: {exc}\n")
        return 1

    mod = _load_impl()
    result = mod.validate_motion_spec(spec_data)
    report = result["report"]
    if a.out_dir:
        a.out_dir.mkdir(parents=True, exist_ok=True)
        (a.out_dir / "motion_validation_report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        (a.out_dir / "blender_fcurves.json").write_text(json.dumps(result["blender_fcurves"], indent=2, sort_keys=True) + "\n", encoding="utf-8")
        (a.out_dir / "seam_ledger_compiled.json").write_text(json.dumps(result["seam_ledger"], indent=2, sort_keys=True) + "\n", encoding="utf-8")
        (a.out_dir / "energy_curve.json").write_text(json.dumps(result["energy_curve"], indent=2, sort_keys=True) + "\n", encoding="utf-8")

    if a.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(json.dumps({
            "ok": report["ok"],
            "errors": report["error_count"],
            "warnings": report["warning_count"],
            "tracks": result["blender_fcurves"]["track_count"],
            "seams": len(report["seams"]),
        }, sort_keys=True))
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""CLI entrypoint for threejs.shader.webgpu_tsl_craft: lint TSL shader idioms, PBR materials & WebGPU limits.

Usage:
  webgpu_tsl_craft.py BUNDLE.json [--source SHADER.js] [--out-dir DIR] [--json]

Exit codes: 0 ok, 2 craft violations found, 1 missing/invalid input.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IMPL = ROOT / "recipes" / "threejs" / "threejs.shader.webgpu_tsl_craft" / "impl" / "webgpu_tsl_craft.py"


def _load_impl():
    spec = importlib.util.spec_from_file_location("_webgpu_tsl_craft_impl", IMPL)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("bundle", type=Path, help="Path to tsl_bundle.json (or .js shader file)")
    p.add_argument("--source", type=Path, help="Optional JS/TS TSL shader file to inject as source_code")
    p.add_argument("--out-dir", type=Path, help="Optional directory to emit audit report, manifest & header")
    p.add_argument("--json", action="store_true", help="Emit full JSON report to stdout")
    a = p.parse_args(argv)
    try:
        if a.bundle.suffix.lower() in (".js", ".mjs", ".ts", ".tsx"):
            bundle = {"source_code": a.bundle.read_text(encoding="utf-8"), "materials": [], "uniforms": []}
        else:
            bundle = json.loads(a.bundle.read_text(encoding="utf-8"))
        if not isinstance(bundle, dict):
            raise ValueError("bundle must be a JSON object")
        if a.source:
            bundle["source_code"] = a.source.read_text(encoding="utf-8")
    except Exception as exc:
        sys.stderr.write(f"invalid input: {exc}\n")
        return 1

    mod = _load_impl()
    res = mod.validate_tsl_bundle(bundle)
    report = res["report"]
    if a.out_dir:
        a.out_dir.mkdir(parents=True, exist_ok=True)
        (a.out_dir / "tsl_audit_report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        (a.out_dir / "material_uniform_manifest.json").write_text(json.dumps(res["manifest"], indent=2, sort_keys=True) + "\n", encoding="utf-8")
        (a.out_dir / "webgpu_limits_plan.json").write_text(json.dumps(res["limits_plan"], indent=2, sort_keys=True) + "\n", encoding="utf-8")
        (a.out_dir / "normalized_tsl_header.js").write_text(res["header_js"], encoding="utf-8")

    if a.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(json.dumps({
            "ok": report["ok"],
            "errors": report["error_count"],
            "warnings": report["warning_count"],
            "materials": report["material_count"],
            "uniforms": report["uniform_count"],
        }, sort_keys=True))
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())

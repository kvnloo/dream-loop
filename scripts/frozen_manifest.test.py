#!/usr/bin/env python3
"""Freeze check: gate scripts, gate docs, gate config and their tests may not change without re-approval.

Re-approval = `python3 scripts/mutation_test.py --freeze`, which only rewrites FROZEN.json after a full
mutation run still kills >= min_score of mutants. So weakening a threshold, a test, or a doc line fails here
until the mutation suite has been re-run and its score committed next to the change.
This test hashes files, so mutation_test.py never uses it to kill mutants.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
FROZEN = HERE / "FROZEN.json"


def _mutation_module():
    spec = importlib.util.spec_from_file_location("mutation_test", HERE / "mutation_test.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class FrozenManifest(unittest.TestCase):
    def setUp(self) -> None:
        self.m = json.loads(FROZEN.read_text(encoding="utf-8"))

    def test_every_frozen_file_matches(self):
        drift = [f for f, h in self.m["files"].items()
                 if not (ROOT / f).is_file() or hashlib.sha256((ROOT / f).read_bytes()).hexdigest() != h]
        self.assertEqual(drift, [], "frozen gate files changed: re-run `python3 scripts/mutation_test.py --freeze` "
                                    "and commit FROZEN.json + MUTATION_REPORT.md with the change")

    def test_manifest_covers_every_gate_and_test(self):
        self.assertEqual(sorted(self.m["files"]), _mutation_module().frozen_files(),
                         "mutation targets changed: re-freeze so the new set is pinned")
        gates = json.loads((HERE / "gates.json").read_text())["gates"]
        for g in gates:
            self.assertIn(f"scripts/{g['script']}", self.m["files"], g["id"])
            self.assertIn(f"scripts/{g['test']}", self.m["files"], g["id"])

    def test_frozen_score_meets_floor(self):
        self.assertGreaterEqual(self.m["min_score"], 0.90)
        self.assertGreaterEqual(self.m["mutation_score"], self.m["min_score"])
        self.assertGreater(self.m["mutants"]["total"], 0)


if __name__ == "__main__":
    unittest.main()

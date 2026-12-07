"""End-to-end VESL contract, verifier known_good/known_bad, and skill_preflight integration tests."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
PREFLIGHT = ROOT / "scripts" / "skill_preflight.py"

CRAFT_MODULES = [
    ("blender", "blender.motion.curve_doctrine", ROOT / "recipes/blender/blender.motion.curve_doctrine"),
    ("blender", "blender.preprod.screenwriting_shot_grammar", ROOT / "recipes/blender/blender.preprod.screenwriting_shot_grammar"),
    ("threejs", "threejs.shader.webgpu_tsl_craft", ROOT / "recipes/threejs/threejs.shader.webgpu_tsl_craft"),
]


class CraftSkillsIntegrationTests(unittest.TestCase):
    def test_all_craft_modules_pass_known_good_and_reject_all_known_bad(self):
        for _dom, sid, mod in CRAFT_MODULES:
            vpy = mod / "verify" / "verify.py"
            self.assertTrue(vpy.is_file(), f"missing verifier for {sid}")
            # Admission receipt exists
            receipts = list((mod / "receipts").glob("admission-*.json"))
            self.assertGreaterEqual(len(receipts), 1, f"missing admission receipt for {sid}")
            rec = json.loads(receipts[0].read_text(encoding="utf-8"))
            self.assertTrue(rec.get("ok"), f"admission receipt not ok for {sid}")
            self.assertEqual(rec["gates"]["G4"]["evidence"]["lift"], 3)

            # Known good passes
            for kg in sorted((mod / "fixtures" / "known_good").iterdir()):
                if kg.is_dir():
                    r = subprocess.run([sys.executable, str(vpy), str(kg)], capture_output=True, text=True)
                    self.assertEqual(r.returncode, 0, f"{sid} known_good {kg.name} failed: {r.stdout}{r.stderr}")

            # Every known bad fails
            bad_dirs = [p for p in sorted((mod / "fixtures" / "known_bad").iterdir()) if p.is_dir()]
            self.assertGreaterEqual(len(bad_dirs), 4, f"{sid} needs >=4 known_bad cases")
            for kb in bad_dirs:
                r = subprocess.run([sys.executable, str(vpy), str(kb)], capture_output=True, text=True)
                self.assertNotEqual(r.returncode, 0, f"{sid} verifier falsely accepted known_bad {kb.name}")

    def test_preflight_passes_clean_receipts_and_rejects_sabotaged_receipts(self):
        for dom, rec_rel, lib_rel in [
            ("blender", "recipes/blender/curriculum/preflight_receipts.jsonl", "recipes/blender"),
            ("threejs", "recipes/threejs/curriculum/preflight_receipts.jsonl", "recipes/threejs"),
        ]:
            r_ok = subprocess.run(
                [sys.executable, str(PREFLIGHT), "--domain", dom, "--receipts", str(ROOT / rec_rel), "--lib-root", str(ROOT / lib_rel)],
                capture_output=True, text=True,
            )
            self.assertEqual(r_ok.returncode, 0, f"preflight failed for {dom}: {r_ok.stdout}{r_ok.stderr}")
            self.assertEqual(json.loads(r_ok.stdout)["result"], "ok")

        # Sabotage: tampered SHA must exit 4 (NO_SKILL_RECEIPT)
        with tempfile.TemporaryDirectory() as td:
            tampered = Path(td) / "tampered.jsonl"
            tampered.write_text(
                json.dumps({
                    "task_id": "sabotage",
                    "domain": "threejs",
                    "skills": [{"id": "threejs.shader.webgpu_tsl_craft", "version": "1.0.0", "content_sha256": "0" * 64}],
                    "method": "vesl-admitted",
                }) + "\n",
                encoding="utf-8",
            )
            r_bad = subprocess.run(
                [sys.executable, str(PREFLIGHT), "--domain", "threejs", "--receipts", str(tampered), "--lib-root", str(ROOT / "recipes/threejs")],
                capture_output=True, text=True,
            )
            self.assertEqual(r_bad.returncode, 4)
            self.assertEqual(json.loads(r_bad.stdout)["result"], "NO_SKILL_RECEIPT")


if __name__ == "__main__":
    unittest.main()

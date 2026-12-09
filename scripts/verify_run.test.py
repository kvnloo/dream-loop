"""Regression tests for verify_run.py (reproduces t_8a5d89d6 failure + budget/waiver/audio gates)."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).parent
SCRIPT = HERE / "verify_run.py"


def run_verify(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class VerifyRunTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.run_dir = self.root / ".dream-loop"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _seed_valid_run(self, budget_cap: float = 100.0) -> Path:
        r = run_verify("init", "--run-dir", str(self.run_dir), "--domain", "generative-video", "--budget-cap-usd", str(budget_cap))
        self.assertEqual(r.returncode, 0, r.stderr)

        target = self.root / "target.png"
        target.write_bytes(b"fake-png-target-bytes")
        (self.run_dir / "TARGET.json").write_text(
            json.dumps({"path": str(target), "sha256": sha256_bytes(target.read_bytes())})
        )
        (self.run_dir / "EXAMPLES_LOG.md").write_text(
            "# Examples Checked\n- https://github.com/GoogleCloudPlatform/generative-ai/blob/main/vision/getting-started/veo3_advanced_controls.ipynb\n"
        )
        (self.run_dir / "RUBRIC.md").write_text(
            "# Calibrated Rubric\n- Reference anchor Cofounder 3 scores 9/10; stills must reach >=8/10 before Veo.\n"
        )
        pf = self.run_dir / "r01_prefilter.json"
        pf.write_text(json.dumps({"ok": True, "tool": "prefilter_gate.py"}))
        cs = self.run_dir / "r01_cinema.json"
        cs.write_text(json.dumps({"ok": True, "tool": "cinema_slop_gate.py"}))
        sheet = self.run_dir / "r01_compare.png"
        sheet.write_bytes(b"compare-sheet")
        judges = self.run_dir / "r01_judges.json"
        judges.write_text(json.dumps({
            "swapped_orders": 2,
            "null_pair_result": "tie/tie",
            "verdicts": [{"order": "A/B", "winner": "candidate"}, {"order": "B/A", "winner": "candidate"}],
        }))
        (self.run_dir / "rounds.jsonl").write_text(json.dumps({
            "round": 1,
            "candidate_sha256": "a" * 64,
            "gap_class": "STYLE",
            "outcome": "keep",
            "receipts": {
                "prefilter": str(pf),
                "cinema_slop": str(cs),
                "compare_sheet": str(sheet),
                "judges": str(judges),
            },
        }) + "\n")
        (self.run_dir / "WATCH.md").write_text("0:00 opening canal hold\n0:04 mag-lev push off\n")
        (self.run_dir / "AUDIO.md").write_text("Music: original VSCO-2 CE chamber piano + strings.\nVoice: kyutai-pocket-jean.\n")
        (self.run_dir / "audio_receipt.json").write_text(json.dumps({"integrated_lufs": -14.2, "true_peak_dbtp": -1.8}))
        deliverable = self.root / "final.mp4"
        deliverable.write_bytes(b"mp4-bytes")
        return deliverable

    def test_t_8a5d89d6_failure_fixture_fails_closed(self) -> None:
        # Reproduce t_8a5d89d6: no TARGET.json, no rounds.jsonl, ad-hoc critic receipt saying scores not persisted
        self.run_dir.mkdir(parents=True)
        (self.run_dir / "critic-receipt.json").write_text(json.dumps({"note": "vision critic scores not persisted"}))
        r = run_verify("done", "--run-dir", str(self.run_dir))
        self.assertEqual(r.returncode, 4)
        rep = json.loads(r.stdout)
        self.assertIn("TARGET.json", rep["missing"])
        self.assertIn("rounds.jsonl", rep["missing"])
        self.assertIn("EXAMPLES_LOG.md", rep["missing"])

    def test_pre_generate_issues_ticket_and_enforces_budget_cap(self) -> None:
        self._seed_valid_run(budget_cap=10.0)
        r_ok = run_verify("pre-generate", "--run-dir", str(self.run_dir), "--provider", "veo", "--est-usd", "4.5")
        self.assertEqual(r_ok.returncode, 0, r_ok.stdout + r_ok.stderr)
        self.assertTrue((self.run_dir / "GENERATE_TICKET.json").is_file())

        r_over = run_verify("pre-generate", "--run-dir", str(self.run_dir), "--provider", "veo", "--est-usd", "15.0")
        self.assertEqual(r_over.returncode, 6)
        self.assertTrue(any("BUDGET_EXCEEDED" in f for f in json.loads(r_over.stdout)["failed"]))

    def test_missing_examples_blocks_pre_generate(self) -> None:
        self._seed_valid_run()
        (self.run_dir / "EXAMPLES_LOG.md").unlink()
        r = run_verify("pre-generate", "--run-dir", str(self.run_dir), "--provider", "veo", "--est-usd", "1.0")
        self.assertEqual(r.returncode, 4)
        self.assertIn("EXAMPLES_LOG.md", json.loads(r.stdout)["missing"])

    def test_valid_run_passes_done_and_placeholder_synth_fails(self) -> None:
        deliverable = self._seed_valid_run()
        r_ok = run_verify("done", "--run-dir", str(self.run_dir), "--deliverable", str(deliverable))
        self.assertEqual(r_ok.returncode, 0, r_ok.stdout + r_ok.stderr)

        (self.run_dir / "AUDIO.md").write_text("Audio: stand-in synth, not heard by ear.\n")
        r_bad = run_verify("done", "--run-dir", str(self.run_dir), "--deliverable", str(deliverable))
        self.assertEqual(r_bad.returncode, 6)
        self.assertIn("AUDIO_PLACEHOLDER_SYNTH_FORBIDDEN", json.loads(r_bad.stdout)["failed"])

    def test_waiver_never_exits_zero(self) -> None:
        deliverable = self._seed_valid_run()
        (self.run_dir / "WAIVER.json").write_text(json.dumps({"owner_quote": "ship preview", "msg_id": "m1"}))
        r = run_verify("done", "--run-dir", str(self.run_dir), "--deliverable", str(deliverable))
        self.assertEqual(r.returncode, 3)


if __name__ == "__main__":
    unittest.main()

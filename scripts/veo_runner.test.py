"""Offline unit tests for veo_runner.py (ticket gating, USD budget cap, first-last & r2v payload)."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).parent
RUNNER = HERE / "veo_runner.py"
VERIFY = HERE / "verify_run.py"


def run_cmd(script: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(script), *args], capture_output=True, text=True)


class VeoRunnerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.run_dir = self.root / ".dream-loop"
        self.img1 = self.root / "start.png"
        self.img2 = self.root / "end.png"
        self.img1.write_bytes(b"\x89PNG\r\n\x1a\nstart")
        self.img2.write_bytes(b"\x89PNG\r\n\x1a\nend")
        run_cmd(VERIFY, "init", "--run-dir", str(self.run_dir), "--domain", "generative-video", "--budget-cap-usd", "5.0")
        run_meta = json.loads((self.run_dir / "RUN.json").read_text())
        self.ticket = self.run_dir / "GENERATE_TICKET.json"
        self.ticket.write_text(json.dumps({"nonce": run_meta["nonce"], "provider": "veo"}))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_first_last_dry_run_payload_and_cost(self) -> None:
        r = run_cmd(
            RUNNER,
            "--run-dir", str(self.run_dir),
            "--ticket", str(self.ticket),
            "--name", "shot01",
            "--model", "veo-3.1-fast-generate-001",
            "--mode", "first-last",
            "--image", str(self.img1),
            "--last-frame", str(self.img2),
            "--duration", "6",
            "--prompt", "Low-angle tracking shot, wheels rolling on sunlit asphalt.",
            "--negative-prompt", "neon glow, sparkles, chibi",
            "--out", str(self.root / "out.mp4"),
            "--dry-run",
        )
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        d = json.loads(r.stdout)
        inst = d["payload"]["instances"][0]
        self.assertIn("image", inst)
        self.assertIn("lastFrame", inst)
        self.assertEqual(inst["negativePrompt"], "neon glow, sparkles, chibi")
        self.assertAlmostEqual(d["est_usd"], 0.9, places=3)

    def test_r2v_requires_8s_and_builds_asset_references(self) -> None:
        r_bad = run_cmd(
            RUNNER, "--run-dir", str(self.run_dir), "--ticket", str(self.ticket),
            "--name", "shot02", "--model", "veo-3.1-lite-generate-001", "--mode", "r2v",
            "--ref-image", str(self.img1), "--duration", "6", "--prompt", "test",
            "--out", str(self.root / "out.mp4"), "--dry-run",
        )
        self.assertEqual(r_bad.returncode, 1)

        r_ok = run_cmd(
            RUNNER, "--run-dir", str(self.run_dir), "--ticket", str(self.ticket),
            "--name", "shot02", "--model", "veo-3.1-lite-generate-001", "--mode", "r2v",
            "--ref-image", str(self.img1), "--ref-image", str(self.img2), "--duration", "8",
            "--prompt", "Medium shot.", "--out", str(self.root / "out.mp4"), "--dry-run",
        )
        self.assertEqual(r_ok.returncode, 0, r_ok.stdout + r_ok.stderr)
        refs = json.loads(r_ok.stdout)["payload"]["instances"][0]["referenceImages"]
        self.assertEqual(len(refs), 2)
        self.assertEqual(refs[0]["referenceType"], "asset")

    def test_refuses_missing_ticket_and_over_budget(self) -> None:
        r_no_ticket = run_cmd(
            RUNNER, "--run-dir", str(self.run_dir), "--ticket", str(self.root / "missing.json"),
            "--name", "s", "--model", "veo-3.1-lite-generate-001", "--mode", "t2v",
            "--duration", "4", "--prompt", "test", "--out", str(self.root / "out.mp4"), "--dry-run",
        )
        self.assertEqual(r_no_ticket.returncode, 4)

        # Spend 4.5 of 5.0 cap, then try a 3.20 USD clip (8s veo-3.1-generate-001)
        bp = self.run_dir / "BUDGET.json"
        b = json.loads(bp.read_text())
        b["spent_usd"] = 4.5
        bp.write_text(json.dumps(b))
        r_over = run_cmd(
            RUNNER, "--run-dir", str(self.run_dir), "--ticket", str(self.ticket),
            "--name", "s", "--model", "veo-3.1-generate-001", "--mode", "t2v",
            "--duration", "8", "--prompt", "test", "--out", str(self.root / "out.mp4"), "--dry-run",
        )
        self.assertEqual(r_over.returncode, 6)

    def test_parallel_record_spend_atomic_preserves_all_calls_and_reconciles(self) -> None:
        # Bump cap to 50.0 and simulate 6 concurrent workers recording spend simultaneously
        bp = self.run_dir / "BUDGET.json"
        b = json.loads(bp.read_text())
        b["budget_cap_usd"] = 50.0
        bp.write_text(json.dumps(b))

        worker_code = (
            "import json, sys\n"
            "from pathlib import Path\n"
            f"sys.path.insert(0, {str(HERE)!r})\n"
            "import veo_runner\n"
            "idx = sys.argv[1]\n"
            "veo_runner.record_spend_atomic(Path(sys.argv[2]), {\n"
            "  'name': f's{idx}', 'model': 'veo-3.1-generate-001', 'mode': 'i2v',\n"
            "  'duration_s': 6, 'resolution': '1080p', 'generate_audio': True,\n"
            "  'est_usd': 2.4, 'gcs_uri': f'gs://b/s{idx}.mp4', 'local_out': f's{idx}.mp4',\n"
            "  'timestamp': f'2026-12-10T00:00:0{idx}+00:00',\n"
            "})\n"
        )
        procs = [
            subprocess.Popen([sys.executable, "-c", worker_code, str(i), str(self.run_dir)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            for i in range(6)
        ]
        for proc in procs:
            out, err = proc.communicate(timeout=15)
            self.assertEqual(proc.returncode, 0, out + err)

        final_budget = json.loads(bp.read_text())
        self.assertEqual(len(final_budget["calls"]), 6)
        self.assertAlmostEqual(final_budget["spent_usd"], 14.4, places=3)
        receipts = [json.loads(l) for l in (self.run_dir / "VEO_RECEIPTS.jsonl").read_text().splitlines() if l.strip()]
        self.assertEqual(len(receipts), 6)

        # Even if BUDGET.json is corrupted/stale, validate_ticket_and_budget reconciles against VEO_RECEIPTS.jsonl
        final_budget["spent_usd"] = 2.4
        final_budget["calls"] = final_budget["calls"][:1]
        final_budget["budget_cap_usd"] = 15.0
        bp.write_text(json.dumps(final_budget))
        r_blocked = run_cmd(
            RUNNER, "--run-dir", str(self.run_dir), "--ticket", str(self.ticket),
            "--name", "s9", "--model", "veo-3.1-generate-001", "--mode", "t2v",
            "--duration", "6", "--prompt", "test", "--out", str(self.root / "out.mp4"), "--dry-run",
        )
        self.assertEqual(r_blocked.returncode, 6)


if __name__ == "__main__":
    unittest.main()

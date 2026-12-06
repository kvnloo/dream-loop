"""Behavioral tests for scripts/blowout_gate.py on synthetic PNG inputs."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw


SCRIPT = Path(__file__).with_name("blowout_gate.py")


def _run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def _write_solid(path: Path, size: tuple[int, int], color: tuple[int, int, int]) -> None:
    Image.new("RGB", size, color).save(path)


class BlowoutGateTests(unittest.TestCase):
    def test_midtone_passes(self) -> None:
        with tempfile.TemporaryDirectory(prefix="blowout-pass-") as tmp:
            img = Path(tmp) / "midtone.png"
            _write_solid(img, (100, 100), (110, 130, 145))
            proc = _run_cli(str(img))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["clipped_pixels"], 0)
            self.assertEqual(payload["evaluated_pixels"], 10000)
            self.assertEqual(payload["clipped_white_share"], 0.0)

    def test_clipped_white_block_fails_and_writes_preview(self) -> None:
        with tempfile.TemporaryDirectory(prefix="blowout-fail-") as tmp:
            root = Path(tmp)
            img = root / "blown.png"
            out_dir = root / "out"
            im = Image.new("RGB", (100, 100), (40, 50, 60))
            ImageDraw.Draw(im).rectangle((10, 10, 19, 19), fill=(255, 255, 255))
            im.save(img)

            proc = _run_cli(str(img), "--out-dir", str(out_dir))
            self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertFalse(payload["ok"])
            self.assertEqual(payload["clipped_pixels"], 100)
            self.assertEqual(payload["evaluated_pixels"], 10000)
            self.assertAlmostEqual(payload["clipped_white_share"], 0.01, places=6)
            self.assertIn("BLOWOUT FAIL", proc.stderr)

            preview = Path(payload["preview"])
            self.assertTrue(preview.is_file())
            self.assertEqual(preview.name, "blowout_map.png")
            with Image.open(preview) as pv:
                self.assertEqual(pv.size, (100, 100))

    def test_exact_threshold_boundary(self) -> None:
        with tempfile.TemporaryDirectory(prefix="blowout-thresh-") as tmp:
            root = Path(tmp)
            below = root / "below_249.png"
            at_edge = root / "at_250.png"
            _write_solid(below, (100, 100), (249, 249, 249))
            im = Image.new("RGB", (100, 100), (100, 100, 100))
            # 10 pixels at exact (250, 250, 250) => 0.001 share > default 0.0005.
            ImageDraw.Draw(im).rectangle((0, 0, 9, 0), fill=(250, 250, 250))
            im.save(at_edge)

            p_ok = _run_cli(str(below), "--threshold", "250")
            self.assertEqual(p_ok.returncode, 0, p_ok.stderr)
            self.assertEqual(json.loads(p_ok.stdout)["clipped_white_share"], 0.0)

            p_fail = _run_cli(str(at_edge), "--threshold", "250")
            self.assertEqual(p_fail.returncode, 2, p_fail.stderr)
            res = json.loads(p_fail.stdout)
            self.assertFalse(res["ok"])
            self.assertEqual(res["clipped_pixels"], 10)
            self.assertAlmostEqual(res["clipped_white_share"], 0.001, places=6)

    def test_mask_ignores_blown_region_and_rejects_mismatch(self) -> None:
        with tempfile.TemporaryDirectory(prefix="blowout-mask-") as tmp:
            root = Path(tmp)
            img = root / "capture.png"
            mask_ok = root / "mask_ok.png"
            mask_bad = root / "mask_bad.png"

            im = Image.new("RGB", (100, 100), (80, 90, 100))
            ImageDraw.Draw(im).rectangle((20, 20, 39, 39), fill=(255, 255, 255))
            im.save(img)

            m = Image.new("L", (100, 100), 0)
            ImageDraw.Draw(m).rectangle((20, 20, 39, 39), fill=255)
            m.save(mask_ok)

            Image.new("L", (50, 50), 0).save(mask_bad)

            p_pass = _run_cli(str(img), "--mask", str(mask_ok))
            self.assertEqual(p_pass.returncode, 0, p_pass.stderr)
            res = json.loads(p_pass.stdout)
            self.assertTrue(res["ok"])
            self.assertEqual(res["clipped_pixels"], 0)
            self.assertEqual(res["evaluated_pixels"], 9600)

            p_bad = _run_cli(str(img), "--mask", str(mask_bad))
            self.assertEqual(p_bad.returncode, 1)
            self.assertIn("mask dimensions", p_bad.stderr)

    def test_missing_input_exits_one(self) -> None:
        with tempfile.TemporaryDirectory(prefix="blowout-missing-") as tmp:
            missing = Path(tmp) / "does-not-exist.png"
            proc = _run_cli(str(missing))
            self.assertEqual(proc.returncode, 1)
            self.assertIn("image not found", proc.stderr)


if __name__ == "__main__":
    unittest.main()

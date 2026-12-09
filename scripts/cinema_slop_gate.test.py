"""Regression tests for cinema_slop_gate.py (anti-AI-slop, mask separation, temporal motion)."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import numpy as np
from PIL import Image

HERE = Path(__file__).parent
SCRIPT = HERE / "cinema_slop_gate.py"


def run_gate(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True)


def save_rgb(path: Path, arr: np.ndarray) -> Path:
    Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), mode="RGB").save(path)
    return path


def make_filmic_frame(w: int = 256, h: int = 144, seed: int = 1) -> np.ndarray:
    rng = np.random.default_rng(seed)
    y = np.linspace(0, 1, h, dtype=np.float32)[:, None]
    # Soft desaturated sky gradient on top, mild muted ground below
    arr = np.zeros((h, w, 3), dtype=np.float32)
    arr[:, :, 0] = 145 + 30 * (1 - y)
    arr[:, :, 1] = 158 + 25 * (1 - y)
    arr[:, :, 2] = 175 + 20 * (1 - y)
    arr[int(h * 0.55):, :, 0] = 132
    arr[int(h * 0.55):, :, 1] = 144
    arr[int(h * 0.55):, :, 2] = 122
    arr += rng.normal(0, 1.5, arr.shape).astype(np.float32)
    return arr


class CinemaSlopGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_filmic_reference_passes_against_itself(self) -> None:
        ref = save_rgb(self.root / "ref.png", make_filmic_frame(seed=1))
        cand = save_rgb(self.root / "cand.png", make_filmic_frame(seed=2))
        r = run_gate("--target", str(ref), "--candidate", str(cand))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        data = json.loads(r.stdout)
        self.assertTrue(data["ok"])
        self.assertEqual(data["reasons"], [])

    def test_hdr_oversaturated_tacksharp_slop_is_rejected(self) -> None:
        ref = save_rgb(self.root / "ref.png", make_filmic_frame(seed=1))
        slop = make_filmic_frame(seed=3)
        # Crank top half to electric cyan/blue + checkerboard high-frequency postcard noise
        slop[:60, :, 0] = 5
        slop[:60, :, 1] = 225
        slop[:60, :, 2] = 252
        yy, xx = np.indices((60, 256))
        slop[:60, :, 1] += ((xx + yy) % 2) * 40 - 20
        cand = save_rgb(self.root / "slop.png", slop)
        out = self.root / "out.json"
        r = run_gate("--target", str(ref), "--candidate", str(cand), "--out", str(out))
        self.assertEqual(r.returncode, 2)
        data = json.loads(out.read_text())
        self.assertIn("AI_HDR_OVERSATURATION", data["reasons"])
        self.assertIn("FLAT_TACKSHARP_POSTCARD", data["reasons"])

    def test_masked_variant_catches_weak_and_leaky_passes_clean(self) -> None:
        base = make_filmic_frame(seed=1)
        parent = save_rgb(self.root / "parent.png", base)
        mask = np.zeros((144, 256), dtype=np.uint8)
        mask[:60, :] = 255
        mask_p = self.root / "mask.png"
        Image.fromarray(mask, mode="L").save(mask_p)

        # Dead/too-weak variant (delta ~1/255)
        weak = base.copy()
        weak[:60] += 1.0
        r_weak = run_gate("--parent", str(parent), "--candidate", str(save_rgb(self.root / "weak.png", weak)), "--mask", str(mask_p))
        self.assertEqual(r_weak.returncode, 2)
        self.assertIn("VARIANT_TOO_WEAK_IN_MASK", json.loads(r_weak.stdout)["reasons"])

        # Leaky full-frame wash (changes both inside and outside mask equally)
        leaky = base + 8.0
        r_leak = run_gate("--parent", str(parent), "--candidate", str(save_rgb(self.root / "leaky.png", leaky)), "--mask", str(mask_p))
        self.assertEqual(r_leak.returncode, 2)
        self.assertIn("VARIANT_MASK_LEAKAGE", json.loads(r_leak.stdout)["reasons"])

        # Clean mask-scoped swirl (+7 inside mask, 0 outside)
        clean = base.copy()
        clean[:60] += 7.0
        r_ok = run_gate("--parent", str(parent), "--candidate", str(save_rgb(self.root / "clean.png", clean)), "--mask", str(mask_p))
        self.assertEqual(r_ok.returncode, 0)

    def test_frozen_frames_rejected_and_real_motion_passes(self) -> None:
        frozen_dir = self.root / "frozen"
        frozen_dir.mkdir()
        base = make_filmic_frame(seed=1)
        for i in range(4):
            save_rgb(frozen_dir / f"f{i:02d}.png", base)
        r_frz = run_gate("--cand-frames", str(frozen_dir))
        self.assertEqual(r_frz.returncode, 2)
        self.assertIn("RIGID_SLIDE_OR_FROZEN_MOTION", json.loads(r_frz.stdout)["reasons"])

        move_dir = self.root / "moving"
        move_dir.mkdir()
        for i in range(4):
            frame = base.copy()
            frame[30:110, 40 + i * 18 : 100 + i * 18] = [40 + i * 25, 190 - i * 15, 90]
            save_rgb(move_dir / f"f{i:02d}.png", frame)
        r_mov = run_gate("--cand-frames", str(move_dir))
        self.assertEqual(r_mov.returncode, 0)


if __name__ == "__main__":
    unittest.main()

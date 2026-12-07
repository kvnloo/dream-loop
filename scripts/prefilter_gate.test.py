#!/usr/bin/env python3
"""Offline unit tests for scripts/prefilter_gate.py."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

SCRIPT = Path(__file__).resolve().with_name("prefilter_gate.py")


def _save_img(path: Path, arr: np.ndarray) -> Path:
    Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), mode="RGB").save(path)
    return path


def _make_textured_scene(seed: int = 1, shift: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    h, w = 256, 256
    yy, xx = np.mgrid[0:h, 0:w]
    base = np.zeros((h, w, 3), dtype=np.float32)
    # Stratified canyon + detailed mechanical silhouette + panel seams
    base[:, :, 0] = 95 + 35 * np.sin((yy + shift) * 0.22) + 25 * np.cos(xx * 0.17)
    base[:, :, 1] = 68 + 24 * np.sin((yy + shift) * 0.27) + 18 * np.sin(xx * 0.21)
    base[:, :, 2] = 52 + 18 * np.cos((yy + shift) * 0.19) + 20 * np.cos((xx + yy) * 0.14)
    # Fine panel seams & microtexture
    base[::16, :, :] -= 28
    base[:, ::24, :] -= 22
    base += rng.normal(0, 14, size=(h, w, 3))
    return np.clip(base, 12, 225)


def _make_flat_primitive_slop() -> np.ndarray:
    arr = np.full((256, 256, 3), [110.0, 75.0, 55.0], dtype=np.float32)
    arr[90:170, 80:180] = [160.0, 120.0, 60.0]
    return arr


class PrefilterGateTests(unittest.TestCase):
    def _run(self, *args: str) -> tuple[int, dict]:
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            capture_output=True,
            text=True,
            check=False,
        )
        return proc.returncode, json.loads(proc.stdout)

    def test_rejects_sameness_or_tint_sweep(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            t = _save_img(d / "target.png", _make_textured_scene(1))
            p = _save_img(d / "parent.png", _make_textured_scene(2))
            c = _save_img(d / "cand.png", _make_textured_scene(2) + 0.8)  # tiny tint sweep
            rc, data = self._run(str(t), str(c), "--parent", str(p))
            self.assertEqual(rc, 2)
            self.assertFalse(data["allow_paid_critic"])
            self.assertIn("SAMENESS_OR_TINT_SWEEP", data["failures"])

    def test_rejects_flat_primitive_slop_against_textured_target(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            t = _save_img(d / "target.png", _make_textured_scene(1))
            c = _save_img(d / "cand.png", _make_flat_primitive_slop())
            rc, data = self._run(str(t), str(c))
            self.assertEqual(rc, 2)
            self.assertIn("PRIMITIVE_SLOP_BELOW_TARGET_CRAFT", data["failures"])
            self.assertLess(data["metrics"]["midband_texture_ratio"], 0.35)

    def test_rejects_flat_hero_masked_by_busy_background(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            t = _save_img(d / "target.png", _make_textured_scene(1))
            # Noisy/textured border background, but untextured flat hero ROI in center
            arr = _make_textured_scene(4)
            arr[40:225, 40:220] = [135.0, 95.0, 58.0]
            c = _save_img(d / "cand.png", arr)
            rc, data = self._run(str(t), str(c))
            self.assertEqual(rc, 2)
            self.assertIn("PRIMITIVE_SLOP_BELOW_TARGET_CRAFT", data["failures"])
            self.assertLess(data["metrics"]["hero_midband_ratio"], 0.35)

    def test_rejects_clipped_white_blowout(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            t = _save_img(d / "target.png", _make_textured_scene(1))
            blown = _make_textured_scene(3)
            blown[0:60, 0:60] = 255.0
            c = _save_img(d / "cand.png", blown)
            rc, data = self._run(str(t), str(c))
            self.assertEqual(rc, 2)
            self.assertIn("OPTICAL_BLOWOUT", data["failures"])

    def test_passes_substantive_textured_candidate(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            t = _save_img(d / "target.png", _make_textured_scene(1, shift=0))
            p = _save_img(d / "parent.png", _make_textured_scene(2, shift=4))
            c = _save_img(d / "cand.png", _make_textured_scene(3, shift=1))
            rc, data = self._run(str(t), str(c), "--parent", str(p))
            self.assertEqual(rc, 0)
            self.assertTrue(data["allow_paid_critic"])
            self.assertEqual(data["failures"], [])

    def test_triggers_two_strike_mechanism_escalation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            t = _save_img(d / "target.png", _make_textured_scene(1))
            c = _save_img(d / "cand.png", _make_textured_scene(2))
            ledger = d / "rounds.jsonl"
            ledger.write_text(
                "\n".join([
                    json.dumps({"round": 1, "gap_class": "FORM", "mechanism": "GRADE", "outcome": "reject"}),
                    json.dumps({"round": 2, "gap_class": "FORM", "mechanism": "MATERIAL_PBR", "outcome": "tie"}),
                ]) + "\n",
                encoding="utf-8",
            )
            rc, data = self._run(str(t), str(c), "--rounds-jsonl", str(ledger), "--gap-class", "FORM")
            self.assertEqual(rc, 2)
            self.assertIn("TWO_STRIKE_STALL_ESCALATE_MECHANISM", data["failures"])
            self.assertEqual(data["stall_check"]["next_mechanism"], "FORM_SUBD")

    def test_character_crop_rejects_flat_black_cutout_inside_rich_background(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            t = _save_img(d / "target.png", _make_textured_scene(1))
            # Rich textured world background, but stiff flat-black cutout hero inside character bbox
            arr = _make_textured_scene(5)
            arr[60:190, 96:160] = [10.0, 10.0, 12.0]
            c = _save_img(d / "cand.png", arr)
            rc, data = self._run(str(t), str(c), "--character-crop", "96,60,160,190", "--require-closeup")
            self.assertEqual(rc, 2)
            self.assertIn("CHARACTER_PRIMITIVE_OR_CUTOUT_FAIL", data["failures"])
            self.assertNotIn("CHARACTER_TOO_SMALL_FOR_INSPECTION", data["failures"])
            self.assertLess(data["metrics"]["char_luma_std"], 10.0)

    def test_character_crop_rejects_tiny_hero_when_closeup_required(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            t = _save_img(d / "target.png", _make_textured_scene(1))
            c = _save_img(d / "cand.png", _make_textured_scene(3))
            # Only 40px tall out of 256px (15.6% < 40%)
            rc, data = self._run(str(t), str(c), "--character-crop", "100,150,140,190", "--require-closeup")
            self.assertEqual(rc, 2)
            self.assertIn("CHARACTER_TOO_SMALL_FOR_INSPECTION", data["failures"])
            self.assertLess(data["metrics"]["char_height_share"], 0.40)

    def test_character_crop_passes_framed_detailed_hero(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            t = _save_img(d / "target.png", _make_textured_scene(1))
            c = _save_img(d / "cand.png", _make_textured_scene(3))
            # 128px tall out of 256px (50% >= 40%) with rich shading & texture
            rc, data = self._run(str(t), str(c), "--character-crop", "88,64,168,192", "--require-closeup")
            self.assertEqual(rc, 0)
            self.assertEqual(data["failures"], [])
            self.assertGreaterEqual(data["metrics"]["char_height_share"], 0.40)


if __name__ == "__main__":
    unittest.main()

"""Unit & sabotage tests for scripts/motion_curve_doctrine.py and blender.motion.curve_doctrine."""
from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts" / "motion_curve_doctrine.py"
IMPL = ROOT / "recipes" / "blender" / "blender.motion.curve_doctrine" / "impl" / "motion_curve_doctrine.py"
COUPON = ROOT / "recipes" / "blender" / "blender.motion.curve_doctrine" / "fixtures" / "coupon" / "motion_spec.json"
T1 = ROOT / "recipes" / "blender" / "blender.motion.curve_doctrine" / "fixtures" / "heldout" / "t1" / "input" / "motion_spec.json"


def _load_impl():
    spec = importlib.util.spec_from_file_location("mcd_impl_test", IMPL)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


class MotionCurveDoctrineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mcd = _load_impl()
        cls.base = json.loads(COUPON.read_text(encoding="utf-8"))
        cls.portrait = json.loads(T1.read_text(encoding="utf-8"))

    def _error_codes(self, spec: dict) -> set[str]:
        res = self.mcd.validate_motion_spec(spec)
        return {f["code"] for f in res["report"]["findings"] if f["severity"] == "error"}

    def test_clean_coupon_passes_and_emits_bezier_fcurves(self):
        res = self.mcd.validate_motion_spec(self.base)
        self.assertTrue(res["report"]["ok"], res["report"]["findings"])
        self.assertEqual(res["report"]["error_count"], 0)
        self.assertGreaterEqual(res["blender_fcurves"]["track_count"], 5)
        seam_tracks = [t for t in res["blender_fcurves"]["tracks"] if t["role"] in ("seam_exit", "seam_entry")]
        self.assertEqual(len(seam_tracks), 4)
        for tr in seam_tracks:
            self.assertEqual(tr["segment"]["interpolation"], "BEZIER")
            self.assertEqual(len(tr["segment"]["keyframes"]), 2)

    def test_drift_free_beat_grid_at_128_bpm_30_fps(self):
        beats = self.mcd.compute_beat_grid(20.0, fps=30, bpm=128.0)
        # Beat 32 exact frame = round(32 * 30 * 60 / 128) = round(450.0) = 450
        # Naive cumulative rounded beat = 32 * round(14.0625) = 32 * 14 = 448 (2-frame drift!)
        b32 = next(b for b in beats if b["beat_index"] == 32)
        self.assertEqual(b32["frame"], 450)

    def test_closed_form_easing_and_spring_boundaries(self):
        for name in ("power4.in", "power4.out", "expo.out", "power3.in", "spring"):
            self.assertAlmostEqual(self.mcd.eval_ease(name, 0.0), 0.0, places=5)
            self.assertAlmostEqual(self.mcd.eval_ease(name, 1.0), 1.0, places=5)
        # power4.in starts slow and accelerates; power4.out starts fast and settles
        self.assertLess(self.mcd.eval_ease("power4.in", 0.5), 0.1)
        self.assertGreater(self.mcd.eval_ease("power4.out", 0.5), 0.9)

    def test_sabotage_linear_seam_and_forbidden_ease(self):
        bad = copy.deepcopy(self.base)
        bad["seams"][0]["exit"]["ease"] = "linear"
        bad["seams"][0]["entry"]["ease"] = "bounce.out"
        codes = self._error_codes(bad)
        self.assertIn("linear_ease_exit", codes)
        self.assertIn("forbidden_ease_entry", codes)

    def test_sabotage_inout_on_cut_boundary(self):
        bad = copy.deepcopy(self.base)
        bad["seams"][0]["exit"]["ease"] = "power4.inOut"
        bad["seams"][0]["entry"]["ease"] = "power4.inOut"
        codes = self._error_codes(bad)
        self.assertIn("inout_on_cut_exit", codes)
        self.assertIn("inout_on_cut_entry", codes)

    def test_sabotage_z_sign_mirror_and_sign_fighting_child(self):
        bad = copy.deepcopy(self.base)
        bad["seams"][1]["entry"]["from"] = 0.75
        bad["seams"][1]["entry"]["to"] = 1.0
        bad["seams"][1]["entry"]["incoming_entrances"] = [
            {"selector": "#hero-card", "start_time": 10.1, "dur": 0.35, "scale_from": 0.85, "scale_to": 1.0}
        ]
        codes = self._error_codes(bad)
        self.assertIn("z_entry_sign_mismatch", codes)
        self.assertIn("z_sign_fighting_child", codes)

    def test_sabotage_white_flash_and_dissolve_overlap(self):
        bad = copy.deepcopy(self.base)
        bad["canvas"]["stage_ground_opaque"] = False
        bad["seams"][0]["entry"]["start_time"] = 3.7
        bad["seams"][0]["exit"]["hard_kill_time"] = 4.2
        codes = self._error_codes(bad)
        self.assertIn("white_flash_stage_ground", codes)
        self.assertIn("seam_overlap_early_entry", codes)
        self.assertIn("seam_overlap_late_exit", codes)

    def test_sabotage_uncaused_ping_pong_and_full_frame_push(self):
        bad = copy.deepcopy(self.base)
        bad["seams"][0]["exit"]["to"] = -1920.0
        bad["seams"][0]["entry"]["from"] = 1920.0
        bad["seams"].append({
            "id": "payoff->flip", "cut": 13.0, "type": "cut", "technique": "cut_the_curve",
            "exit": {"selector": "#a", "axis": "x", "dir": 1, "dur": 0.34, "ease": "power4.in", "from": 0.0, "to": 230.0},
            "entry": {"selector": "#b", "axis": "x", "dir": 1, "dur": 0.42, "ease": "power4.out", "from": -230.0, "to": 0.0},
        })
        # Make seam[1] also x:-1 so seam[2] x:+1 directly opposes it without cause
        bad["seams"][1] = {
            "id": "demo->payoff", "cut": 10.0, "type": "cut", "technique": "cut_the_curve",
            "exit": {"selector": "#el-demo", "axis": "x", "dir": -1, "dur": 0.34, "ease": "power4.in", "from": 0.0, "to": -230.0},
            "entry": {"selector": "#el-payoff", "axis": "x", "dir": -1, "dur": 0.42, "ease": "power4.out", "from": 230.0, "to": 0.0},
        }
        codes = self._error_codes(bad)
        self.assertIn("full_frame_push_violation", codes)
        self.assertIn("uncaused_ping_pong", codes)

    def test_sabotage_nudge_curve_and_idle_wobble_and_uniform_slop(self):
        bad = copy.deepcopy(self.base)
        bad["scenes"][0]["sustained_route"] = "idle_wobble"
        bad["scenes"][1]["climax_pause_s"] = 0.05
        for sc in bad["scenes"]:
            sc["tweens"][0]["ease"] = "power2.out"
            sc["tweens"][0]["dur"] = 0.5
        bad["nudges"][0]["phases"][1]["ease"] = "power2.inOut"
        bad["nudges"][0]["phases"][2]["dur"] = 0.20  # < 3x ramp-in (0.12*3=0.36)
        codes = self._error_codes(bad)
        self.assertIn("banned_idle_or_invalid_route", codes)
        self.assertIn("climax_stillness_out_of_band", codes)
        self.assertIn("uniform_power2_default_slop", codes)
        self.assertIn("nudge_burst_not_linear", codes)
        self.assertIn("nudge_tail_too_short", codes)

    def test_sabotage_captions_portrait_unsafe_and_overlay_center_and_embeds(self):
        bad = copy.deepcopy(self.portrait)
        bad["canvas"]["composition_center_y"] = 800.0  # 0.417*H keep-out bug
        bad["captions"][0]["box"] = {"x0": 20, "y0": 1750, "x1": 1060, "y1": 1880}
        bad["captions"].append({"id": "e1", "kind": "embed", "beat_id": "b1", "start": 4.0, "end": 5.0, "text": "PEAK", "font_px": 90})
        bad["captions"].append({"id": "e2", "kind": "embed", "beat_id": "b1", "start": 4.8, "end": 5.6, "text": "DOUBLE", "font_px": 90})
        bad["cascades"][0]["items"][0]["opacity_fade_dur"] = 0.15
        codes = self._error_codes(bad)
        self.assertIn("shifted_composition_center", codes)
        self.assertIn("caption_horizontal_unsafe", codes)
        self.assertIn("caption_portrait_unsafe", codes)
        self.assertIn("duplicate_embed_in_beat", codes)
        self.assertIn("adjacent_embeds", codes)
        self.assertIn("waterfall_entry_opacity_fade", codes)

    def test_sabotage_embed_eaten_by_face_matte(self):
        bad = copy.deepcopy(self.base)
        # Shrink embed box completely inside face_box [760,180,1160,620] -> 100% occluded (>65%)
        bad["captions"][1]["box"] = {"x0": 800, "y0": 350, "x1": 1100, "y1": 500}
        codes = self._error_codes(bad)
        self.assertIn("embed_eaten_by_subject", codes)

    def test_cli_exit_codes_0_2_1(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "out"
            r_ok = subprocess.run([sys.executable, str(CLI), str(COUPON), "--out-dir", str(out)], capture_output=True, text=True)
            self.assertEqual(r_ok.returncode, 0, r_ok.stdout + r_ok.stderr)
            self.assertTrue((out / "blender_fcurves.json").is_file())

            bad_p = Path(td) / "bad.json"
            bad = copy.deepcopy(self.base)
            bad["seams"][0]["exit"]["ease"] = "linear"
            bad_p.write_text(json.dumps(bad), encoding="utf-8")
            r_fail = subprocess.run([sys.executable, str(CLI), str(bad_p)], capture_output=True, text=True)
            self.assertEqual(r_fail.returncode, 2)

            r_bad_in = subprocess.run([sys.executable, str(CLI), str(Path(td) / "missing.json")], capture_output=True, text=True)
            self.assertEqual(r_bad_in.returncode, 1)


if __name__ == "__main__":
    unittest.main()

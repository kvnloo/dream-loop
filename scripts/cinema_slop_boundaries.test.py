#!/usr/bin/env python3
"""Boundary tests that kill mutants of cinema_slop_gate.py (see scripts/mutation_test.py).

Every fixture is synthesised (fixed seeds, solid colours / exact pixel fractions) so
metrics are known in closed form and each threshold can be straddled on both sides.
"""
import contextlib
import hashlib
import importlib.util
import io
import json
import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).parent
SCRIPT = HERE / "cinema_slop_gate.py"

_spec = importlib.util.spec_from_file_location("cinema_slop_gate_under_test", SCRIPT)
gate = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = gate
_spec.loader.exec_module(gate)

DEFAULTS = dict(
    max_sat_ratio=1.85,
    max_sat_floor=0.14,
    max_neon_margin=0.08,
    max_bg_sharp_ratio=2.25,
    min_mask_delta=3.0,
    max_leak_ratio=0.55,
    min_frame_diff=1.2,
    min_subject_motion_ratio=0.35,
)


def save(path, arr, mode="RGB"):
    Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), mode=mode).save(path)
    return Path(path)


def solid(h, w, rgb):
    arr = np.zeros((h, w, 3), dtype=np.float32)
    arr[:, :] = rgb
    return arr


def with_share(h, w, base_rgb, rgb, rows):
    """Last `rows` rows painted `rgb` (kept below the top-35% background band)."""
    arr = solid(h, w, base_rgb)
    if rows:
        arr[h - rows:] = rgb
    return arr


def run_cli(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True)


def run_main(*args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = gate.main(list(args))
    return rc, out.getvalue(), err.getvalue()


GRAY = (120, 120, 120)
HISAT = (200, 0, 0)  # sat 1.0, cmax .78, NOT neon (max < 248)
NEON_ONLY = (248, 115, 200)  # neon (max>=248, min<=115) but sat .536 (not high-sat)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def ev(self, **kw):
        return gate.evaluate(**kw)


# --------------------------------------------------------------------------- helpers
class HsvMetricTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.n = 0

    def arr_metrics(self, arr):
        self.n += 1
        p = save(Path(self.tmp.name) / f"h{self.n}.png", arr)
        return gate.evaluate(target_path=p, candidate_path=p)["metrics"]["chroma"]["candidate"]

    def m(self, pixels):
        return self.arr_metrics(np.array([pixels], dtype=np.float32))

    def test_known_pixels_and_rounding(self):
        r = self.m([(200, 100, 50), (0, 0, 0), (100, 100, 100), (255, 0, 0)])
        # sats: .75, 0, 0, 1 -> mean .4375 ; high-sat: first and last
        self.assertEqual(r["mean_sat"], 0.4375)
        self.assertEqual(r["high_sat_share"], 0.5)
        self.assertEqual(r["neon_clip_share"], 0.25)

    def test_rounding_to_four_places(self):
        r = self.m([(255, 0, 0)] * 1 + [(0, 0, 0)] * 2)
        self.assertEqual(r["high_sat_share"], 0.3333)
        self.assertEqual(r["mean_sat"], 0.3333)
        self.assertEqual(r["neon_clip_share"], 0.3333)

    def test_high_sat_threshold_072_exact_and_straddle(self):
        # float32 sat of (100,28,28) is exactly float32(0.72): >= counts it, > would not
        self.assertEqual(self.m([(100, 28, 28)])["high_sat_share"], 1.0)
        self.assertEqual(self.m([(100, 29, 29)])["high_sat_share"], 0.0)  # sat .71
        self.assertEqual(self.m([(100, 27, 27)])["high_sat_share"], 1.0)  # sat .73

    def test_high_sat_requires_cmax_035(self):
        # 8-bit values only: cmax 80/255=.31, 88=.345, 89=.349 are below .35; 90=.353 and 100 are not
        for v, expect in ((80, 0.0), (88, 0.0), (89, 0.0), (90, 1.0), (100, 1.0)):
            self.assertEqual(self.m([(v, 0, 0)])["high_sat_share"], expect, v)

    def test_neon_clip_boundaries(self):
        self.assertEqual(self.m([(248, 115, 0)])["neon_clip_share"], 1.0)
        self.assertEqual(self.m([(247, 115, 0)])["neon_clip_share"], 0.0)
        self.assertEqual(self.m([(248, 116, 116)])["neon_clip_share"], 0.0)
        self.assertEqual(self.m([(255, 115, 200)])["neon_clip_share"], 1.0)
        # neon uses both bounds with AND
        self.assertEqual(self.m([(255, 255, 255)])["neon_clip_share"], 0.0)
        self.assertEqual(self.m([(10, 10, 10)])["neon_clip_share"], 0.0)

    def test_black_and_dimmest_nonzero_pixels(self):
        self.assertEqual(self.m([(0, 0, 0)])["mean_sat"], 0.0)
        self.assertEqual(self.m([(1, 0, 0)])["mean_sat"], 1.0)  # smallest 8-bit non-black

    def test_channel_axis_is_rgb_axis(self):
        # max/min must be taken across channels per pixel, not across columns
        arr = np.zeros((1, 3, 3), dtype=np.float32)
        arr[0, 0] = (200, 0, 0)
        arr[0, 1] = (0, 200, 0)
        arr[0, 2] = (0, 0, 200)
        self.assertEqual(self.arr_metrics(arr)["high_sat_share"], 1.0)
        arr2 = np.zeros((3, 1, 3), dtype=np.float32)
        arr2[:, 0, :] = (200, 200, 200)
        self.assertEqual(self.arr_metrics(arr2)["mean_sat"], 0.0)


class SharpnessTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.n = 0

    def bg(self, arr):
        """Candidate background sharpness as reported by evaluate()."""
        self.n += 1
        p = save(Path(self.tmp.name) / f"s{self.n}.png", arr)
        return gate.evaluate(target_path=p, candidate_path=p)["metrics"]["background_sharpness"]["candidate_bg_rms"]

    @staticmethod
    def sine_img(h, w, amp, period):
        x = np.arange(w, dtype=np.float32)
        line = 128 + amp * np.sin(2 * np.pi * x / period)
        arr = np.zeros((h, w, 3), dtype=np.float32)
        arr[:] = line[None, :, None]
        return arr

    def test_uniform_is_zero(self):
        self.assertEqual(gate._sharpness_rms(solid(20, 20, (90, 90, 90))), 0.0)

    def test_matches_analytic_gaussian_highpass(self):
        # residual of sine after Gaussian(sigma=1.5): amp/sqrt2 * (1-exp(-2 pi^2 s^2 f^2))
        for period in (8, 12):
            f = 1.0 / period
            exp = 60 / math.sqrt(2) * (1 - math.exp(-2 * math.pi**2 * 1.5**2 * f**2))
            got = gate._sharpness_rms(self.sine_img(32, 240, 60, period))
            self.assertAlmostEqual(got, exp, delta=exp * 0.08)

    def test_luma_weights(self):
        def checker(ch):
            arr = np.zeros((16, 16, 3), dtype=np.float32)
            yy, xx = np.indices((16, 16))
            arr[:, :, ch] = ((xx + yy) % 2) * 200
            return gate._sharpness_rms(arr)

        r, g, b = checker(0), checker(1), checker(2)
        self.assertAlmostEqual(g / r, 0.7152 / 0.2126, delta=0.2)
        self.assertAlmostEqual(r / b, 0.2126 / 0.0722, delta=0.25)
        self.assertGreater(g, r)
        self.assertGreater(r, b)

    def test_bg_band_is_top_35_percent(self):
        rng = np.random.default_rng(5)
        noise = rng.integers(0, 255, size=(1, 64, 3)).astype(np.float32)
        a = solid(100, 64, (128, 128, 128))
        a[34] = noise  # last row of the 35-row band
        b = solid(100, 64, (128, 128, 128))
        b[35] = noise  # first row outside the band
        self.assertGreater(self.bg(a), 1.0)
        self.assertEqual(self.bg(b), 0.0)

    def test_bg_band_min_four_rows(self):
        rng = np.random.default_rng(6)
        noise = rng.integers(0, 255, size=(1, 64, 3)).astype(np.float32)
        a = solid(8, 64, (128, 128, 128))
        a[3] = noise  # inside min 4-row band (int(8*.35)=2 alone would miss it)
        b = solid(8, 64, (128, 128, 128))
        b[4] = noise
        self.assertGreater(self.bg(a), 1.0)
        self.assertEqual(self.bg(b), 0.0)

    def test_bg_is_rounded_to_four_places(self):
        rng = np.random.default_rng(7)
        arr = rng.integers(0, 255, size=(40, 40, 3)).astype(np.float32)
        v = self.bg(arr)
        self.assertGreater(v, 1.0)
        self.assertEqual(v, round(v, 4))  # at most four decimals
        self.assertNotEqual(v, round(v, 3))  # ...and the 4th decimal is really kept


class LoadAndResizeTests(Base):
    def test_load_missing_raises(self):
        with self.assertRaises(FileNotFoundError):
            gate._load_rgb(self.root / "nope.png")

    def test_load_directory_is_not_a_file(self):
        with self.assertRaises(FileNotFoundError):
            gate._load_rgb(self.root)

    def test_evaluate_directory_raises_not_found_with_message(self):
        img = save(self.root / "ok.png", solid(8, 8, GRAY))
        for t, c in ((self.root, img), (img, self.root)):
            with self.assertRaises(FileNotFoundError) as cm:
                gate.evaluate(target_path=t, candidate_path=c)
            self.assertIn("image not found", str(cm.exception))

    def test_cli_directory_input_exit_one_with_message(self):
        img = save(self.root / "ok.png", solid(8, 8, GRAY))
        r = run_cli("--target", str(self.root), "--candidate", str(img))
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout, "")
        self.assertIn("image not found", json.loads(r.stderr)["error"])

    def test_load_without_max_side_keeps_size_and_dtype(self):
        p = save(self.root / "a.png", solid(40, 1000, (10, 20, 30)))
        a = gate._load_rgb(p)
        self.assertEqual(a.shape, (40, 1000, 3))
        self.assertEqual(a.dtype, np.float32)
        self.assertEqual(tuple(a[0, 0]), (10, 20, 30))

    def test_load_converts_to_rgb(self):
        p = self.root / "g.png"
        Image.fromarray(np.full((4, 4), 77, dtype=np.uint8), mode="L").save(p)
        a = gate._load_rgb(p)
        self.assertEqual(a.shape, (4, 4, 3))
        self.assertEqual(tuple(a[1, 1]), (77, 77, 77))

    def test_max_side_downscale_rounding_and_box_filter(self):
        yy, xx = np.indices((603, 1000))
        chk = (((xx + yy) % 2) * 200).astype(np.float32)
        arr = np.repeat(chk[:, :, None], 3, axis=2)
        p = save(self.root / "big.png", arr)
        a = gate._load_rgb(p, max_side=512)
        # 603 * 0.512 = 308.7 -> round() = 309 (int() would give 308)
        self.assertEqual(a.shape, (309, 512, 3))
        # BOX filter averages the checker; NEAREST would leave 0 or 200
        self.assertAlmostEqual(float(a.mean()), 100.0, delta=3.0)
        self.assertLess(float(a.std()), 40.0)

    def test_max_side_not_applied_when_not_larger(self):
        p = save(self.root / "eq.png", solid(300, 512, (1, 2, 3)))
        self.assertEqual(gate._load_rgb(p, max_side=512).shape, (300, 512, 3))
        p2 = save(self.root / "sm.png", solid(100, 200, (1, 2, 3)))
        self.assertEqual(gate._load_rgb(p2, max_side=512).shape, (100, 200, 3))
        p3 = save(self.root / "one.png", solid(300, 513, (1, 2, 3)))
        self.assertEqual(gate._load_rgb(p3, max_side=512).shape[1], 512)

    def test_max_side_never_collapses_to_zero(self):
        p = save(self.root / "thin.png", solid(2, 4000, (5, 5, 5)))
        a = gate._load_rgb(p, max_side=512)
        self.assertEqual(a.shape, (1, 512, 3))
        p2 = save(self.root / "tall.png", solid(4000, 2, (5, 5, 5)))
        self.assertEqual(gate._load_rgb(p2, max_side=512).shape, (512, 1, 3))

    def test_match_working_size_downscales_to_smaller_common(self):
        a = solid(100, 300, (50, 50, 50))
        b = solid(200, 200, (50, 50, 50))
        ra, rb = gate._match_working_size(a, b)
        # long_side = min(300, 200, 1024) = 200 ; tw = min(300,200,200) ; th = min(100,200,200)
        self.assertEqual(ra.shape, (100, 200, 3))
        self.assertEqual(rb.shape, (100, 200, 3))

    def test_match_working_size_height_driven(self):
        a = solid(300, 100, (1, 1, 1))
        b = solid(150, 150, (1, 1, 1))
        ra, rb = gate._match_working_size(a, b)
        self.assertEqual(ra.shape, (150, 100, 3))
        self.assertEqual(rb.shape, (150, 100, 3))

    def test_match_working_size_cap_1024(self):
        a = np.full((1100, 1300, 3), 7, dtype=np.float32)
        ra, rb = gate._match_working_size(a, a.copy())
        self.assertEqual(ra.shape, (1024, 1024, 3))
        self.assertEqual(rb.shape, (1024, 1024, 3))
        at = np.full((1024, 1024, 3), 7, dtype=np.float32)
        ra, rb = gate._match_working_size(at, at.copy())
        self.assertEqual(ra.shape, (1024, 1024, 3))
        # wide image: long side 1500 > cap
        w = np.full((300, 1500, 3), 7, dtype=np.float32)
        ra, _ = gate._match_working_size(w, w.copy())
        self.assertEqual(ra.shape[1], 1024)
        self.assertEqual(ra.shape[0], 300)

    def test_match_working_size_custom_cap_and_box(self):
        yy, xx = np.indices((64, 64))
        chk = (((xx + yy) % 2) * 200).astype(np.float32)
        a = np.repeat(chk[:, :, None], 3, axis=2)
        ra, rb = gate._match_working_size(a, a.copy(), cap=32)
        self.assertEqual(ra.shape, (32, 32, 3))
        self.assertAlmostEqual(float(ra.mean()), 100.0, delta=2.0)
        self.assertLess(float(ra.max()), 160.0)

    def test_match_working_size_equal_sizes_unchanged(self):
        a = np.random.default_rng(1).uniform(0, 255, (20, 30, 3)).astype(np.float32)
        ra, rb = gate._match_working_size(a, a.copy())
        np.testing.assert_array_equal(ra, a)
        np.testing.assert_array_equal(rb, a)

    def test_match_working_size_clips_and_returns_float32(self):
        a = np.full((20, 40, 3), 300.0, dtype=np.float32)
        b = np.full((10, 20, 3), -20.0, dtype=np.float32)
        ra, rb = gate._match_working_size(a, b)
        self.assertEqual(ra.dtype, np.float32)
        self.assertEqual(rb.dtype, np.float32)
        self.assertEqual(float(ra.max()), 255.0)


# --------------------------------------------------------------------------- saturation
class SaturationBoundaryTests(Base):
    def run_pair(self, target_arr, cand_arr, **kw):
        t = save(self.root / "t.png", target_arr)
        c = save(self.root / "c.png", cand_arr)
        return self.ev(target_path=t, candidate_path=c, **kw)

    def cand(self, rows, rgb=HISAT, h=100):
        return with_share(h, 40, GRAY, rgb, rows)

    def test_floor_boundary_exactly_14_percent(self):
        tgt = solid(100, 40, GRAY)
        ok = self.run_pair(tgt, self.cand(14))
        self.assertTrue(ok["ok"], ok["reasons"])
        self.assertEqual(ok["metrics"]["chroma"]["candidate"]["high_sat_share"], 0.14)
        self.assertEqual(ok["metrics"]["chroma"]["high_sat_limit"], 0.14)
        bad = self.run_pair(tgt, self.cand(15))
        self.assertEqual(bad["reasons"], ["AI_HDR_OVERSATURATION"])
        self.assertFalse(bad["ok"])

    def test_floor_kwarg_moves_limit(self):
        tgt = solid(100, 40, GRAY)
        self.assertIn("AI_HDR_OVERSATURATION", self.run_pair(tgt, self.cand(13), max_sat_floor=0.10)["reasons"])
        self.assertTrue(self.run_pair(tgt, self.cand(19), max_sat_floor=0.20)["ok"])
        self.assertFalse(self.run_pair(tgt, self.cand(21), max_sat_floor=0.20)["ok"])
        self.assertEqual(self.run_pair(tgt, self.cand(13), max_sat_floor=0.10)["metrics"]["chroma"]["high_sat_limit"], 0.1)

    def test_ratio_limit_from_target_share(self):
        # target high-sat share 10% -> limit .10*1.85 + .04 = .225 (> floor .14)
        tgt = with_share(100, 40, GRAY, HISAT, 10)
        r = self.run_pair(tgt, self.cand(22))
        self.assertTrue(r["ok"], r["reasons"])
        self.assertEqual(r["metrics"]["chroma"]["high_sat_limit"], 0.225)
        r = self.run_pair(tgt, self.cand(23))
        self.assertEqual(r["reasons"], ["AI_HDR_OVERSATURATION"])
        self.assertEqual(r["metrics"]["chroma"]["target"]["high_sat_share"], 0.1)

    def test_ratio_kwarg_scales_limit(self):
        tgt = with_share(100, 40, GRAY, HISAT, 10)
        # ratio 1.0 -> max(.14, .14) -> 22% fails ; ratio 3.0 -> .34 -> 33% passes, 35% fails
        self.assertFalse(self.run_pair(tgt, self.cand(22), max_sat_ratio=1.0)["ok"])
        self.assertTrue(self.run_pair(tgt, self.cand(33), max_sat_ratio=3.0)["ok"])
        self.assertFalse(self.run_pair(tgt, self.cand(35), max_sat_ratio=3.0)["ok"])
        r = self.run_pair(tgt, self.cand(22), max_sat_ratio=3.0)
        self.assertEqual(r["metrics"]["chroma"]["high_sat_limit"], 0.34)

    def test_limit_is_max_of_ratio_and_floor(self):
        # low target share (2%): ratio path .077 < floor .14 -> floor wins
        tgt = with_share(100, 40, GRAY, HISAT, 2)
        self.assertTrue(self.run_pair(tgt, self.cand(14))["ok"])
        self.assertFalse(self.run_pair(tgt, self.cand(15))["ok"])
        # high target share (30%): ratio path .595 > floor
        tgt = with_share(100, 40, GRAY, HISAT, 30)
        self.assertTrue(self.run_pair(tgt, self.cand(55))["ok"])
        self.assertFalse(self.run_pair(tgt, self.cand(60))["ok"])

    def test_neon_margin_boundary_8_percent(self):
        tgt = solid(100, 40, GRAY)
        r = self.run_pair(tgt, self.cand(8, NEON_ONLY))
        self.assertTrue(r["ok"], r["reasons"])
        self.assertEqual(r["metrics"]["chroma"]["neon_clip_limit"], 0.08)
        self.assertEqual(r["metrics"]["chroma"]["candidate"]["neon_clip_share"], 0.08)
        r = self.run_pair(tgt, self.cand(9, NEON_ONLY))
        self.assertEqual(r["reasons"], ["AI_HDR_OVERSATURATION"])

    def test_neon_margin_kwarg_and_target_offset(self):
        tgt = solid(100, 40, GRAY)
        self.assertTrue(self.run_pair(tgt, self.cand(12, NEON_ONLY), max_neon_margin=0.12)["ok"])
        self.assertFalse(self.run_pair(tgt, self.cand(13, NEON_ONLY), max_neon_margin=0.12)["ok"])
        self.assertFalse(self.run_pair(tgt, self.cand(5, NEON_ONLY), max_neon_margin=0.04)["ok"])
        # target contributes its own neon share to the limit (10% + 8% = 18%)
        tgt = with_share(100, 40, GRAY, NEON_ONLY, 10)
        r = self.run_pair(tgt, self.cand(18, NEON_ONLY))
        self.assertTrue(r["ok"], r["reasons"])
        self.assertEqual(r["metrics"]["chroma"]["neon_clip_limit"], 0.18)
        self.assertFalse(self.run_pair(tgt, self.cand(19, NEON_ONLY))["ok"])

    def test_neon_alone_triggers_without_high_sat(self):
        tgt = solid(100, 40, GRAY)
        r = self.run_pair(tgt, self.cand(30, NEON_ONLY))
        self.assertEqual(r["metrics"]["chroma"]["candidate"]["high_sat_share"], 0.0)
        self.assertIn("AI_HDR_OVERSATURATION", r["reasons"])

    def test_high_sat_alone_triggers_without_neon(self):
        tgt = solid(100, 40, GRAY)
        r = self.run_pair(tgt, self.cand(30, HISAT))
        self.assertEqual(r["metrics"]["chroma"]["candidate"]["neon_clip_share"], 0.0)
        self.assertIn("AI_HDR_OVERSATURATION", r["reasons"])

    def test_near_neon_pixels_are_not_neon(self):
        tgt = solid(100, 40, GRAY)
        for rgb in [(247, 115, 200), (248, 116, 200)]:
            r = self.run_pair(tgt, self.cand(50, rgb))
            self.assertEqual(r["metrics"]["chroma"]["candidate"]["neon_clip_share"], 0.0, rgb)
            self.assertTrue(r["ok"], (rgb, r["reasons"]))

    def test_mismatched_resolution_is_normalised_before_measuring(self):
        tgt = solid(300, 120, GRAY)
        cand = with_share(100, 40, GRAY, HISAT, 14)
        r = self.run_pair(tgt, cand)
        self.assertTrue(r["ok"], r["reasons"])
        self.assertEqual(r["metrics"]["chroma"]["candidate"]["high_sat_share"], 0.14)

    def test_gray_candidate_passes_and_reports_inputs(self):
        tgt = save(self.root / "t.png", solid(40, 40, GRAY))
        c = save(self.root / "c.png", solid(40, 40, GRAY))
        r = self.ev(target_path=tgt, candidate_path=c)
        self.assertTrue(r["ok"])
        self.assertTrue(r["allow_paid_critic"])
        self.assertEqual(r["tool"], "cinema_slop_gate.py")
        self.assertEqual(r["reasons"], [])
        self.assertEqual(r["inputs"]["target"], str(tgt))
        self.assertEqual(r["inputs"]["candidate"], str(c))
        self.assertEqual(r["inputs"]["target_sha256"], hashlib.sha256(tgt.read_bytes()).hexdigest())
        self.assertEqual(r["inputs"]["candidate_sha256"], hashlib.sha256(c.read_bytes()).hexdigest())
        self.assertIsNone(r["inputs"]["parent"])
        self.assertIsNone(r["inputs"]["mask"])
        self.assertIsNone(r["inputs"]["cand_frames"])
        self.assertNotIn("masked_variant", r["metrics"])
        self.assertNotIn("temporal_motion", r["metrics"])

    def test_rejected_result_flags(self):
        tgt = solid(100, 40, GRAY)
        r = self.run_pair(tgt, self.cand(60))
        self.assertFalse(r["ok"])
        self.assertFalse(r["allow_paid_critic"])


# --------------------------------------------------------------------------- bg sharpness
class BackgroundSharpnessBoundaryTests(Base):
    @staticmethod
    def striped(amp, h=100, w=128, period=8):
        x = np.arange(w)
        line = 128 + amp * np.where((x // (period // 2)) % 2 == 0, 1.0, -1.0)
        arr = np.full((h, w, 3), 128, dtype=np.float32)
        arr[:35] = line[None, :, None]
        return arr

    def run_pair(self, t_amp, c_amp, **kw):
        t = save(self.root / "t.png", self.striped(t_amp))
        c = save(self.root / "c.png", self.striped(c_amp))
        return self.ev(target_path=t, candidate_path=c, **kw)

    def test_ratio_straddles_default_2_25(self):
        lo = self.run_pair(20, 43)  # ratio ~2.15
        hi = self.run_pair(20, 47)  # ratio ~2.35
        self.assertLess(lo["metrics"]["background_sharpness"]["ratio"], 2.25)
        self.assertGreater(hi["metrics"]["background_sharpness"]["ratio"], 2.25)
        self.assertNotIn("FLAT_TACKSHARP_POSTCARD", lo["reasons"])
        self.assertEqual(hi["reasons"], ["FLAT_TACKSHARP_POSTCARD"])
        self.assertEqual(lo["metrics"]["background_sharpness"]["max_ratio"], 2.25)

    def test_ratio_kwarg_equal_is_not_rejected_and_above_is(self):
        r = self.run_pair(20, 47)
        ratio = r["metrics"]["background_sharpness"]["ratio"]
        t_bg = r["metrics"]["background_sharpness"]["target_bg_rms"]
        c_bg = r["metrics"]["background_sharpness"]["candidate_bg_rms"]
        self.assertEqual(ratio, round(c_bg / t_bg, 3))
        exact = c_bg / t_bg
        self.assertTrue(self.run_pair(20, 47, max_bg_sharp_ratio=exact)["ok"])
        self.assertFalse(self.run_pair(20, 47, max_bg_sharp_ratio=exact - 0.01)["ok"])
        self.assertTrue(self.run_pair(20, 47, max_bg_sharp_ratio=exact + 0.01)["ok"])
        self.assertEqual(self.run_pair(20, 47, max_bg_sharp_ratio=5.0)["metrics"]["background_sharpness"]["max_ratio"], 5.0)

    def test_candidate_must_exceed_6_absolute(self):
        # flat target -> denominator floors at 0.5 ; ratio is huge either way
        flat = solid(100, 128, (128, 128, 128))
        t = save(self.root / "t.png", flat)
        weak = save(self.root / "weak.png", self.striped(8))
        strong = save(self.root / "strong.png", self.striped(14))
        rw = self.ev(target_path=t, candidate_path=weak)
        rs = self.ev(target_path=t, candidate_path=strong)
        self.assertLess(rw["metrics"]["background_sharpness"]["candidate_bg_rms"], 6.0)
        self.assertGreater(rw["metrics"]["background_sharpness"]["ratio"], 2.25)
        self.assertNotIn("FLAT_TACKSHARP_POSTCARD", rw["reasons"])
        self.assertGreater(rs["metrics"]["background_sharpness"]["candidate_bg_rms"], 6.0)
        self.assertEqual(rs["reasons"], ["FLAT_TACKSHARP_POSTCARD"])

    def test_candidate_bg_exactly_6_is_not_flagged(self):
        # one 104-grey impulse on black -> candidate bg rms is exactly 6.0 (strict '>')
        cand = solid(20, 39, (0, 0, 0))
        cand[1, 4] = 104
        t = save(self.root / "t.png", solid(20, 39, (0, 0, 0)))
        c = save(self.root / "c.png", cand)
        r = self.ev(target_path=t, candidate_path=c)
        bg = r["metrics"]["background_sharpness"]
        self.assertEqual(bg["candidate_bg_rms"], 6.0)
        self.assertGreater(bg["ratio"], 2.25)
        self.assertEqual(r["reasons"], [])

    def test_target_denominator_floors_at_half(self):
        flat = solid(100, 128, (128, 128, 128))
        t = save(self.root / "t.png", flat)
        c = save(self.root / "c.png", self.striped(14))
        r = self.ev(target_path=t, candidate_path=c)
        bg = r["metrics"]["background_sharpness"]
        self.assertEqual(bg["target_bg_rms"], 0.0)
        self.assertEqual(bg["ratio"], round(bg["candidate_bg_rms"] / 0.5, 3))

    def test_target_with_sharpness_below_half_uses_half(self):
        # target bg rms in (0, 0.5): ratio must use 0.5 not the tiny measured value
        arr = solid(100, 128, (128, 128, 128))
        arr[10, ::8] += 4
        t = save(self.root / "t.png", arr)
        c = save(self.root / "c.png", self.striped(14))
        bg = self.ev(target_path=t, candidate_path=c)["metrics"]["background_sharpness"]
        self.assertGreater(bg["target_bg_rms"], 0.0)
        self.assertLess(bg["target_bg_rms"], 0.5)
        self.assertEqual(bg["ratio"], round(bg["candidate_bg_rms"] / 0.5, 3))

    def test_texture_below_bg_band_is_ignored(self):
        flat = solid(100, 128, (128, 128, 128))
        low = flat.copy()
        low[40:] = self.striped(40)[:60]  # heavy texture only in lower 60%
        t = save(self.root / "t.png", flat)
        c = save(self.root / "c.png", low)
        r = self.ev(target_path=t, candidate_path=c)
        self.assertEqual(r["metrics"]["background_sharpness"]["candidate_bg_rms"], 0.0)
        self.assertNotIn("FLAT_TACKSHARP_POSTCARD", r["reasons"])

    def test_both_slop_reasons_ordered(self):
        t = solid(100, 128, GRAY)
        slop = np.full((100, 128, 3), 128, dtype=np.float32)
        stripes = (np.arange(128) // 4) % 2 == 0
        slop[:35, :, 0] = np.where(stripes, 200, 0)[None, :]
        slop[:35, :, 1:] = 0
        r = self.ev(target_path=save(self.root / "t.png", t), candidate_path=save(self.root / "c.png", slop))
        self.assertEqual(r["reasons"], ["AI_HDR_OVERSATURATION", "FLAT_TACKSHARP_POSTCARD"])


# --------------------------------------------------------------------------- masked variant
class MaskedVariantBoundaryTests(Base):
    H, W = 40, 40

    def setUp(self):
        super().setUp()
        self.base = np.full((self.H, self.W, 3), 100, dtype=np.float32)
        self.parent = save(self.root / "parent.png", self.base)
        m = np.zeros((self.H, self.W), dtype=np.uint8)
        m[:20] = 255
        self.mask_arr = m
        self.mask = save(self.root / "mask.png", m, mode="L")

    def run_delta(self, inside, outside=0, **kw):
        cand = self.base.copy()
        cand[:20] += inside
        cand[20:] += outside
        c = save(self.root / "cand.png", cand)
        return self.ev(parent_path=self.parent, candidate_path=c, mask_path=self.mask, **kw)

    def test_weak_boundary_exactly_3(self):
        r = self.run_delta(3)
        self.assertTrue(r["ok"], r["reasons"])
        self.assertEqual(r["metrics"]["masked_variant"]["in_mask_mean_delta"], 3.0)
        self.assertEqual(r["metrics"]["masked_variant"]["min_mask_delta"], 3.0)
        r = self.run_delta(2)
        self.assertEqual(r["reasons"], ["VARIANT_TOO_WEAK_IN_MASK"])

    def test_weak_boundary_with_kwarg(self):
        self.assertTrue(self.run_delta(5, min_mask_delta=5.0)["ok"])
        self.assertIn("VARIANT_TOO_WEAK_IN_MASK", self.run_delta(4, min_mask_delta=5.0)["reasons"])
        r = self.run_delta(2, min_mask_delta=1.0)
        self.assertTrue(r["ok"])
        self.assertEqual(r["metrics"]["masked_variant"]["min_mask_delta"], 1.0)

    def test_leak_floor_of_2(self):
        # in=3 -> ratio path 1.65 < 2 floor. out=2 ok, out=3 leaks
        self.assertTrue(self.run_delta(3, 2)["ok"])
        r = self.run_delta(3, 3)
        self.assertEqual(r["reasons"], ["VARIANT_MASK_LEAKAGE"])

    def test_leak_ratio_boundary_default(self):
        # in=20 -> 11.0 limit
        self.assertTrue(self.run_delta(20, 10)["ok"])
        r = self.run_delta(20, 12)
        self.assertEqual(r["reasons"], ["VARIANT_MASK_LEAKAGE"])
        self.assertEqual(r["metrics"]["masked_variant"]["leak_ratio"], 0.6)

    def test_leak_ratio_equal_is_not_leak(self):
        self.assertTrue(self.run_delta(20, 10, max_leak_ratio=0.5)["ok"])
        self.assertIn("VARIANT_MASK_LEAKAGE", self.run_delta(20, 11, max_leak_ratio=0.5)["reasons"])
        self.assertTrue(self.run_delta(20, 15, max_leak_ratio=0.8)["ok"])
        self.assertIn("VARIANT_MASK_LEAKAGE", self.run_delta(20, 17, max_leak_ratio=0.8)["reasons"])
        self.assertIn("VARIANT_MASK_LEAKAGE", self.run_delta(20, 6, max_leak_ratio=0.2)["reasons"])

    def test_leak_uses_in_delta_multiplication(self):
        # big in_delta makes a bigger absolute leak tolerable
        self.assertTrue(self.run_delta(100, 50)["ok"])
        self.assertIn("VARIANT_MASK_LEAKAGE", self.run_delta(100, 60)["reasons"])

    def test_metrics_values_and_rounding(self):
        r = self.run_delta(20, 10)
        mv = r["metrics"]["masked_variant"]
        self.assertEqual(mv["in_mask_mean_delta"], 20.0)
        self.assertEqual(mv["out_mask_mean_delta"], 10.0)
        self.assertEqual(mv["leak_ratio"], 0.5)

    def test_weak_and_leaky_together_in_order(self):
        r = self.run_delta(1, 5)
        self.assertEqual(r["reasons"], ["VARIANT_TOO_WEAK_IN_MASK", "VARIANT_MASK_LEAKAGE"])

    def test_delta_is_absolute_and_mean_over_channels(self):
        cand = self.base.copy()
        cand[:20, :, 0] -= 9  # darker, single channel -> mean 3.0
        r = self.ev(parent_path=self.parent, candidate_path=save(self.root / "d.png", cand), mask_path=self.mask)
        self.assertEqual(r["metrics"]["masked_variant"]["in_mask_mean_delta"], 3.0)
        self.assertTrue(r["ok"], r["reasons"])
        cand = self.base.copy()
        cand[:20] -= 7
        r = self.ev(parent_path=self.parent, candidate_path=save(self.root / "d2.png", cand), mask_path=self.mask)
        self.assertEqual(r["metrics"]["masked_variant"]["in_mask_mean_delta"], 7.0)

    def test_mask_threshold_128(self):
        m = np.zeros((self.H, self.W), dtype=np.uint8)
        m[:10] = 128  # counted
        m[10:20] = 127  # not counted
        mask = save(self.root / "m128.png", m, mode="L")
        cand = self.base.copy()
        cand[:10] += 10
        cand[10:20] += 30
        r = self.ev(parent_path=self.parent, candidate_path=save(self.root / "c.png", cand), mask_path=mask)
        mv = r["metrics"]["masked_variant"]
        self.assertEqual(mv["in_mask_mean_delta"], 10.0)
        # outside = 10 rows of +30 + 20 rows of 0 over 30 rows
        self.assertEqual(mv["out_mask_mean_delta"], 10.0)

    def test_mask_is_nonbinary_grayscale_and_rgb_converted(self):
        m = np.zeros((self.H, self.W, 3), dtype=np.uint8)
        m[:20] = 255
        mask = save(self.root / "mrgb.png", m)
        cand = self.base.copy()
        cand[:20] += 7
        r = self.ev(parent_path=self.parent, candidate_path=save(self.root / "c.png", cand), mask_path=mask)
        self.assertEqual(r["metrics"]["masked_variant"]["in_mask_mean_delta"], 7.0)
        self.assertEqual(r["metrics"]["masked_variant"]["out_mask_mean_delta"], 0.0)

    def test_empty_mask_is_weak_with_zero_in_delta(self):
        empty = save(self.root / "empty.png", np.zeros((self.H, self.W), dtype=np.uint8), mode="L")
        cand = save(self.root / "c.png", self.base + 9)
        r = self.ev(parent_path=self.parent, candidate_path=cand, mask_path=empty)
        mv = r["metrics"]["masked_variant"]
        self.assertEqual(mv["in_mask_mean_delta"], 0.0)
        self.assertEqual(mv["out_mask_mean_delta"], 9.0)
        self.assertEqual(mv["leak_ratio"], 90000.0)
        self.assertIn("VARIANT_TOO_WEAK_IN_MASK", r["reasons"])
        self.assertIn("VARIANT_MASK_LEAKAGE", r["reasons"])

    def test_full_mask_has_zero_out_delta(self):
        full = save(self.root / "full.png", np.full((self.H, self.W), 255, dtype=np.uint8), mode="L")
        cand = save(self.root / "c.png", self.base + 9)
        r = self.ev(parent_path=self.parent, candidate_path=cand, mask_path=full)
        mv = r["metrics"]["masked_variant"]
        self.assertEqual(mv["in_mask_mean_delta"], 9.0)
        self.assertEqual(mv["out_mask_mean_delta"], 0.0)
        self.assertEqual(mv["leak_ratio"], 0.0)
        self.assertTrue(r["ok"])

    def test_identical_images_zero_everything(self):
        r = self.ev(parent_path=self.parent, candidate_path=self.parent, mask_path=self.mask)
        mv = r["metrics"]["masked_variant"]
        self.assertEqual((mv["in_mask_mean_delta"], mv["out_mask_mean_delta"], mv["leak_ratio"]), (0.0, 0.0, 0.0))
        self.assertEqual(r["reasons"], ["VARIANT_TOO_WEAK_IN_MASK"])

    def test_mismatched_parent_candidate_sizes_and_mask_resize(self):
        big_parent = save(self.root / "bp.png", np.full((40, 40, 3), 100, dtype=np.float32))
        cand = np.full((20, 20, 3), 100, dtype=np.float32)
        cand[:, :10] += 10  # left half
        c = save(self.root / "c20.png", cand)
        m = np.zeros((40, 40), dtype=np.uint8)
        m[:, :20] = 255  # left half at 40x40 -> must be resized to 20x20
        mask = save(self.root / "m40.png", m, mode="L")
        r = self.ev(parent_path=big_parent, candidate_path=c, mask_path=mask)
        mv = r["metrics"]["masked_variant"]
        self.assertEqual(mv["in_mask_mean_delta"], 10.0)
        self.assertEqual(mv["out_mask_mean_delta"], 0.0)
        self.assertTrue(r["ok"], r["reasons"])

    def test_mask_resize_uses_nearest_not_smoothing(self):
        # 4x4 mask with a single 255 pixel scaled to 2x2 target keeps hard 0/255 values
        m = np.zeros((4, 4), dtype=np.uint8)
        m[:2, :2] = 255
        mask = save(self.root / "m4.png", m, mode="L")
        parent = save(self.root / "p2.png", np.full((2, 2, 3), 100, dtype=np.float32))
        cand = np.full((2, 2, 3), 100, dtype=np.float32)
        cand[0, 0] += 10
        r = self.ev(parent_path=parent, candidate_path=save(self.root / "c2.png", cand), mask_path=mask)
        mv = r["metrics"]["masked_variant"]
        self.assertEqual(mv["in_mask_mean_delta"], 10.0)
        self.assertEqual(mv["out_mask_mean_delta"], 0.0)

    def test_mask_path_requires_all_three(self):
        with self.assertRaises(ValueError):
            self.ev(parent_path=self.parent, candidate_path=self.parent)
        with self.assertRaises(ValueError):
            self.ev(candidate_path=self.parent, mask_path=self.mask)
        with self.assertRaises(ValueError):
            self.ev(parent_path=self.parent, mask_path=self.mask)

    def test_inputs_record_parent_and_mask(self):
        r = self.run_delta(7)
        self.assertEqual(r["inputs"]["parent"], str(self.parent))
        self.assertEqual(r["inputs"]["mask"], str(self.mask))
        self.assertIsNone(r["inputs"]["target"])
        self.assertIsNone(r["inputs"]["target_sha256"])
        self.assertNotIn("chroma", r["metrics"])

    def test_both_target_and_mask_modes_combine(self):
        cand = self.base.copy()
        cand[:20] += 7
        c = save(self.root / "cand.png", cand)
        r = self.ev(target_path=self.parent, candidate_path=c, parent_path=self.parent, mask_path=self.mask)
        self.assertIn("chroma", r["metrics"])
        self.assertIn("masked_variant", r["metrics"])


# --------------------------------------------------------------------------- temporal motion
class FrameSeq(Base):
    def make(self, steps, name="frames", size=10, ext="png"):
        """steps: list of 'F' (frozen), 'B' (+/-10 uniform), ('S', k) (k px +/-1)."""
        d = self.root / name
        d.mkdir(exist_ok=True)
        cur = np.full((size, size, 3), 120, dtype=np.float32)
        frames = [cur.copy()]
        big_sign, small_sign = 1, 1
        for s in steps:
            if s == "F":
                pass
            elif s == "B":
                cur = cur + 10 * big_sign
                big_sign = -big_sign
            else:
                k = s[1]
                flat = cur.reshape(-1, 3)
                flat[:k] += small_sign
                small_sign = -small_sign
                cur = flat.reshape(size, size, 3)
            frames.append(cur.copy())
        for i, f in enumerate(frames):
            save(d / f"f{i:03d}.{ext}", f)
        return d


class TemporalBoundaryTests(FrameSeq):
    def test_mean_diff_boundary_with_exact_uniform_steps(self):
        d1 = self.root / "s1"
        d2 = self.root / "s2"
        for d, step in ((d1, 1), (d2, 2)):
            d.mkdir()
            for i in range(4):
                save(d / f"f{i}.png", solid(8, 8, (100 + step * i,) * 3))
        r1 = self.ev(cand_frames_dir=d1)
        r2 = self.ev(cand_frames_dir=d2)
        self.assertEqual(r1["reasons"], ["RIGID_SLIDE_OR_FROZEN_MOTION"])
        self.assertEqual(r1["metrics"]["temporal_motion"]["mean_interframe_diff"], 1.0)
        self.assertEqual(r2["reasons"], [])
        self.assertEqual(r2["metrics"]["temporal_motion"]["mean_interframe_diff"], 2.0)
        # exactly at the kwarg: '<' means equality passes
        self.assertTrue(self.ev(cand_frames_dir=d2, min_frame_diff=2.0)["ok"])
        self.assertFalse(self.ev(cand_frames_dir=d2, min_frame_diff=2.01)["ok"])
        self.assertTrue(self.ev(cand_frames_dir=d1, min_frame_diff=0.5)["ok"])
        self.assertFalse(self.ev(cand_frames_dir=d1, min_frame_diff=1.01)["ok"])

    def test_mean_diff_just_around_1_2(self):
        # 10x10 frame, 11 of 100 pixels toggled by 10 => 1.1 ; 13 => 1.3
        for k, expect_ok in ((11, False), (13, True)):
            d = self.root / f"k{k}"
            d.mkdir()
            a = np.full((10, 10, 3), 100, dtype=np.float32)
            b = a.copy()
            b.reshape(-1, 3)[:k] += 10
            for i in range(4):
                save(d / f"f{i}.png", a if i % 2 == 0 else b)
            r = self.ev(cand_frames_dir=d)
            self.assertEqual(r["ok"], expect_ok, (k, r))

    def test_near_frozen_threshold_035(self):
        # diffs: 2 steps at .34 (frozen) + one big step -> 2 frozen => reject
        r = self.ev(cand_frames_dir=self.make([("S", 34), ("S", 34), "B"], "a"))
        self.assertEqual(r["metrics"]["temporal_motion"]["near_frozen_steps"], 2)
        self.assertEqual(r["reasons"], ["RIGID_SLIDE_OR_FROZEN_MOTION"])
        # at .36 they are real motion
        r = self.ev(cand_frames_dir=self.make([("S", 36), ("S", 36), "B"], "b"))
        self.assertEqual(r["metrics"]["temporal_motion"]["near_frozen_steps"], 0)
        self.assertEqual(r["reasons"], [])

    def test_frozen_count_limit_by_diff_count(self):
        cases = [
            # (steps, expect_reject)
            (["F", "B", "B"], False),  # 3 diffs: threshold max(2,1)=2 ; 1 frozen
            (["F", "F", "B"], True),  # 2 frozen >= 2
            (["F", "B"], False),  # 2 diffs: threshold 2 ; 1 frozen
            (["F", "F"], True),
            (["F", "F", "B", "B", "B", "B"], False),  # 6 diffs: threshold 3 ; 2 frozen
            (["F", "F", "F", "B", "B", "B"], True),  # 3 frozen >= 3
            (["F", "F", "F", "B", "B", "B", "B"], True),  # 7 diffs: threshold 3 ; 3 frozen
            (["F", "F", "B", "B", "B", "B", "B"], False),
            (["F", "F", "F", "F", "B", "B", "B", "B"], True),  # 8 diffs: threshold 4
            (["F", "F", "F", "B", "B", "B", "B", "B"], False),
        ]
        for i, (steps, reject) in enumerate(cases):
            r = self.ev(cand_frames_dir=self.make(steps, f"c{i}"))
            self.assertEqual("RIGID_SLIDE_OR_FROZEN_MOTION" in r["reasons"], reject, (steps, r["metrics"]))
            self.assertEqual(r["metrics"]["temporal_motion"]["near_frozen_steps"], steps.count("F"))
            self.assertEqual(r["metrics"]["temporal_motion"]["frames_checked"], len(steps) + 1)

    def test_two_frames_minimum_one_frame_rejected_as_input(self):
        d = self.make(["B"], "two")
        r = self.ev(cand_frames_dir=d)
        self.assertEqual(r["metrics"]["temporal_motion"]["frames_checked"], 2)
        self.assertEqual(r["metrics"]["temporal_motion"]["mean_interframe_diff"], 10.0)
        self.assertTrue(r["ok"])
        one = self.root / "one"
        one.mkdir()
        save(one / "a.png", solid(4, 4, GRAY))
        with self.assertRaises(ValueError):
            self.ev(cand_frames_dir=one)
        empty = self.root / "empty"
        empty.mkdir()
        with self.assertRaises(ValueError):
            self.ev(cand_frames_dir=empty)

    def test_only_first_32_frames_checked(self):
        d = self.root / "many"
        d.mkdir()
        for i in range(40):
            save(d / f"f{i:03d}.png", solid(4, 4, (100 + (i % 2) * 10,) * 3))
        r = self.ev(cand_frames_dir=d)
        self.assertEqual(r["metrics"]["temporal_motion"]["frames_checked"], 32)
        d33 = self.root / "d33"
        d33.mkdir()
        for i in range(33):
            save(d33 / f"f{i:03d}.png", solid(4, 4, (100 + (i % 2) * 10,) * 3))
        self.assertEqual(self.ev(cand_frames_dir=d33)["metrics"]["temporal_motion"]["frames_checked"], 32)
        d32 = self.root / "d32"
        d32.mkdir()
        for i in range(32):
            save(d32 / f"f{i:03d}.png", solid(4, 4, (100 + (i % 2) * 10,) * 3))
        self.assertEqual(self.ev(cand_frames_dir=d32)["metrics"]["temporal_motion"]["frames_checked"], 32)

    def test_frames_after_32nd_do_not_affect_result(self):
        d = self.root / "tail"
        d.mkdir()
        for i in range(32):
            save(d / f"f{i:03d}.png", solid(4, 4, (100 + (i % 2) * 10,) * 3))
        for i in range(32, 40):
            save(d / f"f{i:03d}.png", solid(4, 4, (100,) * 3))  # frozen tail would add frozen steps
        r = self.ev(cand_frames_dir=d)
        self.assertEqual(r["metrics"]["temporal_motion"]["near_frozen_steps"], 0)
        self.assertEqual(r["metrics"]["temporal_motion"]["mean_interframe_diff"], 10.0)

    def test_extension_filter_and_case(self):
        d = self.root / "ext"
        d.mkdir()
        for name in ("a.png", "b.PNG", "c.jpg", "d.jpeg", "e.JPG"):
            fmt = "PNG" if name.lower().endswith("png") else "JPEG"
            Image.fromarray(np.full((8, 8, 3), 100, dtype=np.uint8)).save(d / name, format=fmt)
        (d / "z.txt").write_text("not an image")
        (d / "y.gif").write_bytes(b"GIF89a")
        (d / "sub.png").mkdir()  # directory named like an image would raise if opened -> but is_file not checked
        # (directory suffix .png would be loaded -> OSError) so remove to keep the check about extensions
        (d / "sub.png").rmdir()
        r = self.ev(cand_frames_dir=d)
        self.assertEqual(r["metrics"]["temporal_motion"]["frames_checked"], 5)

    def test_frames_are_processed_in_sorted_name_order(self):
        d = self.root / "ord"
        d.mkdir()
        # sorted: a=0, b=100, c=10 -> diffs 100, 90
        for name, v in (("c.png", 10), ("a.png", 0), ("b.png", 100)):
            save(d / name, solid(4, 4, (v,) * 3))
        r = self.ev(cand_frames_dir=d)
        self.assertEqual(r["metrics"]["temporal_motion"]["mean_interframe_diff"], 95.0)

    def test_large_frames_are_downscaled_to_512(self):
        d = self.root / "big"
        d.mkdir()
        # 1100x20 frames: a 1-px wide column flips -> after BOX 512 scaling diff is diluted
        a = np.full((20, 1100, 3), 100, dtype=np.float32)
        b = a.copy()
        b[:, 0:2] += 100
        save(d / "a.png", a)
        save(d / "b.png", b)
        r = self.ev(cand_frames_dir=d, subject_bbox=(0, 0, 511, 20))
        # full-res mean would be 100*2/1100=.18; resized columns keep the same mean (~.18)
        self.assertAlmostEqual(r["metrics"]["temporal_motion"]["mean_interframe_diff"], 0.182, delta=0.02)
        # bbox is expressed in the downscaled (512 wide) frame: covers 511 columns ->
        # nearly the whole motion, so subject mean ~= whole mean
        self.assertAlmostEqual(r["metrics"]["temporal_motion"]["subject_mean_diff"], 0.18, delta=0.05)

    def test_inputs_record_frames_dir_and_missing_dir(self):
        d = self.make(["B"], "rec")
        r = self.ev(cand_frames_dir=d)
        self.assertEqual(r["inputs"]["cand_frames"], str(d))
        with self.assertRaises(FileNotFoundError):
            self.ev(cand_frames_dir=self.root / "missing")
        (self.root / "afile").write_text("x")
        with self.assertRaises(FileNotFoundError):
            self.ev(cand_frames_dir=self.root / "afile")

    def test_motion_metrics_rounded_to_three_places(self):
        d = self.root / "rnd"
        d.mkdir()
        a = np.full((9, 9, 3), 100, dtype=np.float32)
        b = a.copy()
        b.reshape(-1, 3)[:7] += 10  # 70/81 = .864197...
        save(d / "a.png", a)
        save(d / "b.png", b)
        r = self.ev(cand_frames_dir=d, min_frame_diff=0.0)
        self.assertEqual(r["metrics"]["temporal_motion"]["mean_interframe_diff"], 0.864)


class SubjectMotionTests(Base):
    SIZE = 40
    BBOX = (10, 10, 30, 30)  # 400 of 1600 px = 1/4 of frame

    def frames(self, inside, outside, name="sub", bbox=None, n=4):
        d = self.root / name
        d.mkdir(exist_ok=True)
        x0, y0, x1, y1 = bbox or self.BBOX
        delta = np.full((self.SIZE, self.SIZE, 3), float(outside), dtype=np.float32)
        delta[y0:y1, x0:x1] = inside
        base = np.full((self.SIZE, self.SIZE, 3), 100, dtype=np.float32)
        for i in range(n):
            save(d / f"f{i}.png", base + (delta if i % 2 else 0))
        return d

    def test_ratio_straddles_default_035(self):
        # ratio = in / (in/4 + 3*out/4)
        low = self.ev(cand_frames_dir=self.frames(3, 12), subject_bbox=self.BBOX)
        hi = self.ev(cand_frames_dir=self.frames(2, 6, "hi"), subject_bbox=self.BBOX)
        self.assertEqual(low["metrics"]["temporal_motion"]["subject_to_frame_ratio"], 0.308)
        self.assertEqual(low["reasons"], ["RIGID_SLIDE_OR_FROZEN_MOTION"])
        self.assertEqual(hi["metrics"]["temporal_motion"]["subject_to_frame_ratio"], 0.4)
        self.assertEqual(hi["reasons"], [])
        self.assertEqual(hi["metrics"]["temporal_motion"]["subject_mean_diff"], 2.0)
        self.assertEqual(hi["metrics"]["temporal_motion"]["mean_interframe_diff"], 5.0)

    def test_ratio_equal_to_kwarg_is_not_rejected(self):
        d = self.frames(2, 6)
        self.assertTrue(self.ev(cand_frames_dir=d, subject_bbox=self.BBOX, min_subject_motion_ratio=0.4)["ok"])
        self.assertFalse(self.ev(cand_frames_dir=d, subject_bbox=self.BBOX, min_subject_motion_ratio=0.41)["ok"])
        self.assertTrue(self.ev(cand_frames_dir=d, subject_bbox=self.BBOX, min_subject_motion_ratio=0.2)["ok"])

    def test_motion_only_outside_bbox_is_rigid(self):
        r = self.ev(cand_frames_dir=self.frames(0, 8), subject_bbox=self.BBOX)
        self.assertEqual(r["metrics"]["temporal_motion"]["subject_mean_diff"], 0.0)
        self.assertEqual(r["metrics"]["temporal_motion"]["subject_to_frame_ratio"], 0.0)
        self.assertEqual(r["reasons"], ["RIGID_SLIDE_OR_FROZEN_MOTION"])

    def test_motion_only_inside_bbox_passes(self):
        r = self.ev(cand_frames_dir=self.frames(8, 0), subject_bbox=self.BBOX)
        self.assertEqual(r["metrics"]["temporal_motion"]["subject_to_frame_ratio"], 4.0)
        self.assertTrue(r["ok"], r["reasons"])

    def test_no_bbox_means_no_subject_metrics(self):
        r = self.ev(cand_frames_dir=self.frames(0, 8))
        self.assertTrue(r["ok"])
        self.assertNotIn("subject_to_frame_ratio", r["metrics"]["temporal_motion"])
        self.assertNotIn("subject_mean_diff", r["metrics"]["temporal_motion"])

    def test_rigid_reason_not_duplicated(self):
        d = self.root / "frz"
        d.mkdir()
        for i in range(4):
            save(d / f"f{i}.png", solid(self.SIZE, self.SIZE, GRAY))
        r = self.ev(cand_frames_dir=d, subject_bbox=self.BBOX)
        self.assertEqual(r["reasons"], ["RIGID_SLIDE_OR_FROZEN_MOTION"])
        self.assertEqual(r["metrics"]["temporal_motion"]["subject_to_frame_ratio"], 0.0)

    def test_bbox_edges_are_half_open(self):
        # motion in a 1px rim just inside / just outside the bbox
        d = self.root / "rim"
        d.mkdir()
        base = np.full((self.SIZE, self.SIZE, 3), 100, dtype=np.float32)
        moved = base.copy()
        moved[10:30, 10:30] += 10  # exactly the bbox
        moved[9, 9:31] += 100  # row above
        moved[30, 9:31] += 100  # row below
        moved[9:31, 9] += 100  # col left
        moved[9:31, 30] += 100  # col right
        for i in range(4):
            save(d / f"f{i}.png", base if i % 2 == 0 else moved)
        r = self.ev(cand_frames_dir=d, subject_bbox=self.BBOX)
        self.assertEqual(r["metrics"]["temporal_motion"]["subject_mean_diff"], 10.0)

    def test_bbox_clamped_to_frame(self):
        d = self.frames(4, 4, "clamp")
        r = self.ev(cand_frames_dir=d, subject_bbox=(-50, -50, 500, 500))
        self.assertEqual(r["metrics"]["temporal_motion"]["subject_mean_diff"], 4.0)
        self.assertEqual(r["metrics"]["temporal_motion"]["subject_to_frame_ratio"], 1.0)

    def test_bbox_partially_outside_is_clipped(self):
        # inside=8 on 10..30 box; bbox (20,20,60,60) clipped to (20,20,40,40) -> 100 px of box, 300 px outside
        d = self.frames(8, 0, "part")
        r = self.ev(cand_frames_dir=d, subject_bbox=(20, 20, 60, 60))
        # region 20..40 x 20..40 = 400 px ; 10x10 of them (20..30) have diff 8 -> 100*8/400 = 2.0
        self.assertEqual(r["metrics"]["temporal_motion"]["subject_mean_diff"], 2.0)
        r = self.ev(cand_frames_dir=d, subject_bbox=(-10, -10, 20, 20))
        # region 0..20: the box 10..20 x 10..20 -> 100 px *8 / 400 = 2.0
        self.assertEqual(r["metrics"]["temporal_motion"]["subject_mean_diff"], 2.0)

    def test_bbox_fully_outside_degenerates_to_corner_pixel(self):
        d = self.root / "corner"
        d.mkdir()
        base = np.full((self.SIZE, self.SIZE, 3), 100, dtype=np.float32)
        moved = base.copy()
        moved[39, 39] += 50
        moved[38, 38] += 99
        for i in range(4):
            save(d / f"f{i}.png", base if i % 2 == 0 else moved)
        r = self.ev(cand_frames_dir=d, subject_bbox=(100, 100, 200, 200))
        self.assertEqual(r["metrics"]["temporal_motion"]["subject_mean_diff"], 50.0)
        # zero-area-after-clamp on lower side: x1<=x0 after clamp still yields 1 px at origin
        d2 = self.root / "corner2"
        d2.mkdir()
        moved2 = base.copy()
        moved2[0, 0] += 30
        for i in range(4):
            save(d2 / f"f{i}.png", base if i % 2 == 0 else moved2)
        r = self.ev(cand_frames_dir=d2, subject_bbox=(-30, -30, -10, -10))
        self.assertEqual(r["metrics"]["temporal_motion"]["subject_mean_diff"], 30.0)

    def test_bbox_uses_x_for_columns_and_y_for_rows(self):
        d = self.root / "xy"
        d.mkdir()
        base = np.full((20, 60, 3), 100, dtype=np.float32)
        moved = base.copy()
        moved[2:6, 40:50] += 10  # rows 2-5, cols 40-49
        for i in range(4):
            save(d / f"f{i}.png", base if i % 2 == 0 else moved)
        r = self.ev(cand_frames_dir=d, subject_bbox=(40, 2, 50, 6))
        self.assertEqual(r["metrics"]["temporal_motion"]["subject_mean_diff"], 10.0)
        r = self.ev(cand_frames_dir=d, subject_bbox=(2, 40, 6, 50))  # swapped -> clamped to bottom-right-ish
        self.assertLess(r["metrics"]["temporal_motion"]["subject_mean_diff"], 10.0)

    def test_subject_rounding(self):
        d = self.root / "rnd"
        d.mkdir()
        base = np.full((9, 9, 3), 100, dtype=np.float32)
        moved = base.copy()
        moved[0:2, 0:2] += 10  # 4 px
        moved[5:8, 5:8] += 10  # 9 px outside the bbox
        for i in range(2):
            save(d / f"f{i}.png", base if i == 0 else moved)
        r = self.ev(cand_frames_dir=d, subject_bbox=(0, 0, 3, 3), min_frame_diff=0.0)
        m = r["metrics"]["temporal_motion"]
        # subject: 4*10/9 = 4.4444 ; frame: 13*10/81 = 1.6049 ; ratio 2.769
        self.assertEqual(m["subject_mean_diff"], 4.444)
        self.assertEqual(m["mean_interframe_diff"], 1.605)
        self.assertEqual(m["subject_to_frame_ratio"], 2.769)


# --------------------------------------------------------------------------- bbox parsing
class ParseBboxTests(unittest.TestCase):
    def test_none_and_empty(self):
        self.assertIsNone(gate._parse_bbox(None))
        self.assertIsNone(gate._parse_bbox(""))

    def test_valid_with_spaces_and_negatives(self):
        self.assertEqual(gate._parse_bbox("1,2,3,4"), (1, 2, 3, 4))
        self.assertEqual(gate._parse_bbox(" 5 , 6 , 70 , 80 "), (5, 6, 70, 80))
        self.assertEqual(gate._parse_bbox("-5,-6,7,8"), (-5, -6, 7, 8))
        self.assertEqual(gate._parse_bbox("0,0,1,1"), (0, 0, 1, 1))

    def test_invalid_shapes(self):
        for raw in ["1,2,3", "1,2,3,4,5", "5,0,5,10", "6,0,5,10", "0,5,10,5", "0,6,10,5"]:
            with self.assertRaises(ValueError, msg=raw):
                gate._parse_bbox(raw)
        with self.assertRaises(ValueError):
            gate._parse_bbox("a,b,c,d")
        with self.assertRaises(ValueError) as cm:
            gate._parse_bbox("1,2,3")
        self.assertIn("1,2,3", str(cm.exception))
        self.assertIn("x0,y0,x1,y1", str(cm.exception))


# --------------------------------------------------------------------------- CLI
class CliBehaviourTests(Base):
    def setUp(self):
        super().setUp()
        self.gray = save(self.root / "g.png", solid(40, 40, GRAY))

    # Every default threshold is pinned by real CLI runs whose verdict flips between
    # just-inside and just-outside the documented default; every flag by a run whose
    # verdict differs from the default-flag run on the same inputs.
    def verdict(self, *args):
        rc, out, err = run_main(*args)
        self.assertIn(rc, (0, 2), (args, out, err))
        return rc

    def pair(self, tgt_arr, cand_arr):
        t = save(self.root / "t.png", tgt_arr)
        c = save(self.root / "c.png", cand_arr)
        return ["--target", str(t), "--candidate", str(c)]

    def sat(self, cand_rows, tgt_rows=0, rgb=HISAT):
        return self.pair(with_share(100, 40, GRAY, rgb, tgt_rows), with_share(100, 40, GRAY, rgb, cand_rows))

    def bg(self, c_amp):
        st = BackgroundSharpnessBoundaryTests.striped
        return self.pair(st(20), st(c_amp))

    def mask(self, inside, outside=0):
        base = np.full((40, 40, 3), 100, dtype=np.float32)
        cand = base.copy()
        cand[:20] += inside
        cand[20:] += outside
        m = np.zeros((40, 40), dtype=np.uint8)
        m[:20] = 255
        return [
            "--parent", str(save(self.root / "p.png", base)),
            "--candidate", str(save(self.root / "c.png", cand)),
            "--mask", str(save(self.root / "m.png", m, mode="L")),
        ]

    def uniform_frames(self, step):
        d = self.root / f"u{step}"
        d.mkdir(exist_ok=True)
        for i in range(4):
            save(d / f"f{i}.png", solid(8, 8, (100 + step * i,) * 3))
        return ["--cand-frames", str(d)]

    def subject_frames(self, inside, outside):
        # 40x40 frames alternate between base and base+delta; subject bbox is 1/4 of the frame
        d = self.root / f"s{inside}_{outside}"
        d.mkdir(exist_ok=True)
        delta = np.full((40, 40, 3), float(outside), dtype=np.float32)
        delta[10:30, 10:30] = inside
        base = np.full((40, 40, 3), 100, dtype=np.float32)
        for i in range(4):
            save(d / f"f{i}.png", base + (delta if i % 2 else 0))
        return ["--cand-frames", str(d), "--subject-bbox", "10,10,30,30"]

    def test_max_sat_floor_default_and_flag(self):
        self.assertEqual(self.verdict(*self.sat(14)), 0)
        self.assertEqual(self.verdict(*self.sat(15)), 2)
        self.assertEqual(self.verdict(*self.sat(19), "--max-sat-floor", "0.20"), 0)
        self.assertEqual(self.verdict(*self.sat(21), "--max-sat-floor", "0.20"), 2)
        self.assertEqual(self.verdict(*self.sat(13), "--max-sat-floor", "0.10"), 2)

    def test_max_sat_ratio_default_and_flag(self):
        # target share 10% -> limit .10*ratio + .04 (default 1.85 -> .225)
        self.assertEqual(self.verdict(*self.sat(22, 10)), 0)
        self.assertEqual(self.verdict(*self.sat(23, 10)), 2)
        self.assertEqual(self.verdict(*self.sat(22, 10), "--max-sat-ratio", "1.0"), 2)
        self.assertEqual(self.verdict(*self.sat(33, 10), "--max-sat-ratio", "3.0"), 0)
        self.assertEqual(self.verdict(*self.sat(35, 10), "--max-sat-ratio", "3.0"), 2)

    def test_max_neon_margin_default_and_flag(self):
        self.assertEqual(self.verdict(*self.sat(8, rgb=NEON_ONLY)), 0)
        self.assertEqual(self.verdict(*self.sat(9, rgb=NEON_ONLY)), 2)
        self.assertEqual(self.verdict(*self.sat(12, rgb=NEON_ONLY), "--max-neon-margin", "0.12"), 0)
        self.assertEqual(self.verdict(*self.sat(13, rgb=NEON_ONLY), "--max-neon-margin", "0.12"), 2)
        self.assertEqual(self.verdict(*self.sat(5, rgb=NEON_ONLY), "--max-neon-margin", "0.04"), 2)

    def test_max_bg_sharp_ratio_default_and_flag(self):
        self.assertEqual(self.verdict(*self.bg(43)), 0)  # ratio ~2.15
        self.assertEqual(self.verdict(*self.bg(47)), 2)  # ratio ~2.35
        self.assertEqual(self.verdict(*self.bg(47), "--max-bg-sharp-ratio", "2.5"), 0)
        self.assertEqual(self.verdict(*self.bg(43), "--max-bg-sharp-ratio", "2.0"), 2)

    def test_min_mask_delta_default_and_flag(self):
        self.assertEqual(self.verdict(*self.mask(3)), 0)
        self.assertEqual(self.verdict(*self.mask(2)), 2)
        self.assertEqual(self.verdict(*self.mask(2), "--min-mask-delta", "1.0"), 0)
        self.assertEqual(self.verdict(*self.mask(4), "--min-mask-delta", "5.0"), 2)
        self.assertEqual(self.verdict(*self.mask(5), "--min-mask-delta", "5.0"), 0)

    def test_max_leak_ratio_default_and_flag(self):
        # in-mask delta 20 -> leak limit max(2, 20*ratio); default .55 -> 11
        self.assertEqual(self.verdict(*self.mask(20, 10)), 0)
        self.assertEqual(self.verdict(*self.mask(20, 12)), 2)
        self.assertEqual(self.verdict(*self.mask(20, 15), "--max-leak-ratio", "0.8"), 0)
        self.assertEqual(self.verdict(*self.mask(20, 17), "--max-leak-ratio", "0.8"), 2)
        self.assertEqual(self.verdict(*self.mask(20, 11), "--max-leak-ratio", "0.5"), 2)

    def test_min_frame_diff_default_and_flag(self):
        self.assertEqual(self.verdict(*self.uniform_frames(2)), 0)  # mean diff 2.0
        self.assertEqual(self.verdict(*self.uniform_frames(1)), 2)  # mean diff 1.0
        self.assertEqual(self.verdict(*self.uniform_frames(1), "--min-frame-diff", "0.5"), 0)
        self.assertEqual(self.verdict(*self.uniform_frames(2), "--min-frame-diff", "2.5"), 2)
        for k, expect in ((11, 2), (13, 0)):  # default straddles 1.2: mean diff 1.1 / 1.3
            d = self.root / f"k{k}"
            d.mkdir()
            a = np.full((10, 10, 3), 100, dtype=np.float32)
            b = a.copy()
            b.reshape(-1, 3)[:k] += 10
            for i in range(4):
                save(d / f"f{i}.png", a if i % 2 == 0 else b)
            self.assertEqual(self.verdict("--cand-frames", str(d)), expect, k)

    def test_min_subject_motion_ratio_default_and_flag(self):
        # ratio = in / (in/4 + 3*out/4): (3,12) -> .308 ; (2,6) -> .4
        self.assertEqual(self.verdict(*self.subject_frames(2, 6)), 0)
        self.assertEqual(self.verdict(*self.subject_frames(3, 12)), 2)
        self.assertEqual(self.verdict(*self.subject_frames(3, 12), "--min-subject-motion-ratio", "0.3"), 0)
        self.assertEqual(self.verdict(*self.subject_frames(2, 6), "--min-subject-motion-ratio", "0.5"), 2)

    def test_subject_bbox_flag_changes_verdict(self):
        # without --subject-bbox the same frames are judged on whole-frame motion only
        args = self.subject_frames(3, 12)
        self.assertEqual(self.verdict(*args), 2)
        self.assertEqual(self.verdict(*args[:2]), 0)

    def test_parent_and_mask_flags_enable_masked_checks(self):
        args = self.mask(2)  # --parent P --candidate C --mask M
        self.assertEqual(self.verdict(*args), 2)
        # dropping --mask / --parent leaves no valid input mode -> usage error, not a verdict
        self.assertEqual(run_main(*args[:4])[0], 1)
        self.assertEqual(run_main(*args[2:])[0], 1)

    def test_pass_exit_zero_and_reject_exit_two(self):
        r = run_cli("--target", str(self.gray), "--candidate", str(self.gray))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(json.loads(r.stdout)["ok"])
        slop = save(self.root / "s.png", with_share(100, 40, GRAY, HISAT, 60))
        tgt = save(self.root / "t.png", solid(100, 40, GRAY))
        r = run_cli("--target", str(tgt), "--candidate", str(slop))
        self.assertEqual(r.returncode, 2)
        self.assertEqual(json.loads(r.stdout)["reasons"], ["AI_HDR_OVERSATURATION"])
        self.assertEqual(r.stderr, "")

    def test_cli_threshold_flags_change_verdict(self):
        tgt = save(self.root / "t.png", solid(100, 40, GRAY))
        c = save(self.root / "c.png", with_share(100, 40, GRAY, HISAT, 20))
        r = run_cli("--target", str(tgt), "--candidate", str(c))
        self.assertEqual(r.returncode, 2)
        r = run_cli("--target", str(tgt), "--candidate", str(c), "--max-sat-floor", "0.25")
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_missing_image_error_json_on_stderr_exit_one(self):
        r = run_cli("--target", str(self.root / "nope.png"), "--candidate", str(self.gray))
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout, "")
        err = json.loads(r.stderr)
        self.assertEqual(set(err), {"ok", "error"})
        self.assertIs(err["ok"], False)
        self.assertIn("nope.png", err["error"])

    def test_invalid_inputs_exit_one(self):
        for args, needle in [
            ([], "provide"),
            (["--target", str(self.gray)], "provide"),
            (["--cand-frames", str(self.root / "missing_dir")], "frames dir not found"),
            (["--cand-frames", str(self.root)], "at least 2 frames"),
            (["--cand-frames", str(self.root), "--subject-bbox", "5,5,5,9"], "invalid bbox"),
        ]:
            r = run_cli(*args)
            self.assertEqual(r.returncode, 1, args)
            self.assertEqual(r.stdout, "")
            err = json.loads(r.stderr)
            self.assertFalse(err["ok"])
            self.assertIn(needle, err["error"], args)

    def test_out_file_matches_stdout_and_creates_parents(self):
        out = self.root / "deep" / "er" / "res.json"
        r = run_cli("--target", str(self.gray), "--candidate", str(self.gray), "--out", str(out))
        self.assertEqual(r.returncode, 0)
        self.assertEqual(out.read_text(encoding="utf-8"), r.stdout)
        self.assertEqual(json.loads(out.read_text()), json.loads(r.stdout))
        self.assertTrue(r.stdout.endswith("}\n"))
        self.assertFalse(r.stdout.endswith("\n\n"))
        self.assertIn('\n  "tool"', r.stdout)  # indent=2

    def test_out_written_on_reject_too(self):
        tgt = save(self.root / "t.png", solid(100, 40, GRAY))
        slop = save(self.root / "s.png", with_share(100, 40, GRAY, HISAT, 60))
        out = self.root / "rej.json"
        r = run_cli("--target", str(tgt), "--candidate", str(slop), "--out", str(out))
        self.assertEqual(r.returncode, 2)
        self.assertEqual(out.read_text(), r.stdout)

    def test_no_out_file_on_error(self):
        out = self.root / "err.json"
        r = run_cli("--target", str(self.root / "nope.png"), "--candidate", str(self.gray), "--out", str(out))
        self.assertEqual(r.returncode, 1)
        self.assertFalse(out.exists())

    def test_main_in_process_return_codes(self):
        rc, out, err = run_main("--target", str(self.gray), "--candidate", str(self.gray))
        self.assertEqual(rc, 0)
        self.assertTrue(json.loads(out)["ok"])
        rc, out, err = run_main("--target", str(self.root / "x.png"), "--candidate", str(self.gray))
        self.assertEqual((rc, out), (1, ""))
        self.assertFalse(json.loads(err)["ok"])

    def test_frames_cli_end_to_end_with_bbox(self):
        d = self.root / "frames"
        d.mkdir()
        base = np.full((40, 40, 3), 100, dtype=np.float32)
        moved = base.copy()
        moved[:, :10] += 20
        for i in range(4):
            save(d / f"f{i}.png", base if i % 2 == 0 else moved)
        r = run_cli("--cand-frames", str(d), "--subject-bbox", "30,0,40,40")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(json.loads(r.stdout)["reasons"], ["RIGID_SLIDE_OR_FROZEN_MOTION"])
        r = run_cli("--cand-frames", str(d), "--subject-bbox", "0,0,10,40")
        self.assertEqual(r.returncode, 0, r.stdout)
        r = run_cli("--cand-frames", str(d), "--subject-bbox", "30,0,40,40", "--min-subject-motion-ratio", "0")
        self.assertEqual(r.returncode, 0)


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""Boundary tests that kill mutants of prefilter_gate.py (see scripts/mutation_test.py).

Every test drives evaluate() or main() on synthetic PNGs and asserts on ``ok``, exact failure
codes, exit codes or reported metric values. Thresholds are probed just inside / just outside
their boundary so both comparator flips (< vs <=) and x2 / /2 loosening are caught, and each
rejecting fixture has an honest counterpart that must pass (a gate that over-rejects fails too).
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
_spec = importlib.util.spec_from_file_location("prefilter_gate_under_test", HERE / "prefilter_gate.py")
pg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pg)

EPS = 0.006  # metrics are rounded to 3 decimals

PRIM = "PRIMITIVE_SLOP_BELOW_TARGET_CRAFT"
CHAR = "CHARACTER_PRIMITIVE_OR_CUTOUT_FAIL"
SMALL = "CHARACTER_TOO_SMALL_FOR_INSPECTION"
SAME = "SAMENESS_OR_TINT_SWEEP"
BLOW = "OPTICAL_BLOWOUT"
STALL = "TWO_STRIKE_STALL_ESCALATE_MECHANISM"


def scene(seed: int = 1, h: int = 128, w: int = 128) -> np.ndarray:
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:h, 0:w]
    b = np.zeros((h, w, 3), np.float32)
    b[:, :, 0] = 95 + 35 * np.sin(yy * 0.22) + 25 * np.cos(xx * 0.17)
    b[:, :, 1] = 68 + 24 * np.sin(yy * 0.27) + 18 * np.sin(xx * 0.21)
    b[:, :, 2] = 52 + 18 * np.cos(yy * 0.19) + 20 * np.cos((xx + yy) * 0.14)
    b += rng.normal(0, 14, b.shape)
    return np.clip(b, 12, 225)


def stripes(amp: float, h: int = 128, w: int = 128) -> np.ndarray:
    s = np.where((np.arange(w) // 2) % 2 == 0, 1.0, -1.0)
    return np.zeros((h, w, 3), np.float32) + 128 + amp * s[None, :, None]


def ramp(span: float, h: int = 128, w: int = 128) -> np.ndarray:
    return np.zeros((h, w, 3), np.float32) + 100 + np.linspace(0, span, w)[None, :, None]


def flat(v: float = 128.0, h: int = 128, w: int = 128) -> np.ndarray:
    return np.full((h, w, 3), v, np.float32)


def lines(cols: list[int], amp: float = 40.0, h: int = 128, w: int = 300) -> np.ndarray:
    a = flat(100.0, h, w)
    for c in cols:
        a[:, c, :] += amp
    return a


T = scene(1)
MEAN = T.mean((0, 1))


class Base(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.d = Path(self._td.name)
        self.addCleanup(self._td.cleanup)
        self._n = 0

    def save(self, arr: np.ndarray) -> Path:
        self._n += 1
        p = self.d / f"img{self._n}.png"
        Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), mode="RGB").save(p)
        return p

    def ev(self, target: np.ndarray, cand: np.ndarray, parent: np.ndarray | None = None, **kw) -> dict:
        t, c = self.save(target), self.save(cand)
        p = self.save(parent) if parent is not None else None
        return pg.evaluate(t, c, parent_path=p, **kw)

    def cli(self, target: np.ndarray, cand: np.ndarray, *args: str, parent: np.ndarray | None = None):
        argv = [str(self.save(target)), str(self.save(cand))]
        if parent is not None:
            argv += ["--parent", str(self.save(parent))]
        argv += list(args)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = pg.main(argv)
        data = json.loads(out.getvalue()) if out.getvalue().strip() else None
        return rc, data, err.getvalue()


# ---------------------------------------------------------------- sameness
class SamenessBoundary(Base):
    def test_delta_exactly_at_default_floor_passes_just_below_fails(self) -> None:
        t = scene(2)
        base = scene(3)
        at = self.ev(t, base + 3.0, parent=base)
        self.assertEqual(at["metrics"]["parent_delta_rgb"], 3.0)
        self.assertNotIn(SAME, at["failures"])
        below = self.ev(t, base + 2.0, parent=base)
        self.assertEqual(below["metrics"]["parent_delta_rgb"], 2.0)
        self.assertIn(SAME, below["failures"])
        self.assertFalse(below["ok"])
        self.assertFalse(below["allow_paid_critic"])

    def test_min_delta_rgb_kwarg_moves_the_boundary(self) -> None:
        t, base = scene(2), scene(3)
        cand = base + 5.0
        self.assertNotIn(SAME, self.ev(t, cand, parent=base, min_delta_rgb=5.0)["failures"])
        self.assertIn(SAME, self.ev(t, cand, parent=base, min_delta_rgb=5.01)["failures"])
        self.assertNotIn(SAME, self.ev(t, cand, parent=base, min_delta_rgb=4.99)["failures"])

    def test_no_parent_means_no_sameness_check(self) -> None:
        r = self.ev(scene(2), scene(3))
        self.assertIsNone(r["metrics"]["parent_delta_rgb"])
        self.assertNotIn(SAME, r["failures"])

    def test_parent_delta_is_mean_abs_difference_both_signs(self) -> None:
        base = scene(3)
        cand = base.copy()
        cand[:64] += 8.0
        cand[64:] -= 4.0
        r = self.ev(scene(2), cand, parent=base)
        self.assertAlmostEqual(r["metrics"]["parent_delta_rgb"], 6.0, places=3)

    def test_parent_of_other_size_is_resized_to_candidate(self) -> None:
        small = flat(100.0, 32, 32)
        cand = flat(110.0, 64, 64)
        r = self.ev(flat(100.0, 16, 16), cand, parent=small)
        self.assertEqual(r["metrics"]["candidate_size"], [64, 64])
        self.assertAlmostEqual(r["metrics"]["parent_delta_rgb"], 10.0, places=2)
        self.assertAlmostEqual(r["metrics"]["target_delta_rgb"], 10.0, places=2)

    def test_parent_compared_inside_crop_only(self) -> None:
        base = scene(3)
        cand = base.copy()
        cand[:, 64:] += 30.0  # differs only right of the crop
        r = self.ev(scene(2), cand, parent=base, crop=(0, 0, 64, 128))
        self.assertEqual(r["metrics"]["parent_delta_rgb"], 0.0)
        self.assertIn(SAME, r["failures"])
        r2 = self.ev(scene(2), cand, parent=base, crop=(64, 0, 128, 128))
        self.assertAlmostEqual(r2["metrics"]["parent_delta_rgb"], 30.0, places=2)
        self.assertNotIn(SAME, r2["failures"])


# ---------------------------------------------------------------- crop clamping
class DirectoryInput(Base):
    """Guard on non-files: a directory must raise FileNotFoundError('image not found'), not IsADirectoryError."""

    def test_evaluate_directory_raises_not_found_with_message(self) -> None:
        img = self.save(flat())
        for t, c in ((self.d, img), (img, self.d)):
            with self.assertRaises(FileNotFoundError) as cm:
                pg.evaluate(t, c)
            self.assertIn("image not found", str(cm.exception))

    def test_cli_directory_exit_one_with_message(self) -> None:
        img = self.save(flat())
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = pg.main([str(self.d), str(img)])
        self.assertEqual(rc, 1)
        self.assertEqual(out.getvalue(), "")
        self.assertIn("image not found", err.getvalue())


class CropClamping(Base):
    def setUp(self) -> None:
        super().setUp()
        rng = np.random.default_rng(7)
        self.t = np.full((20, 30, 3), 100.0, np.float32)
        # gray noise (same on all channels) so luma == channel value and the std is plain numpy
        self.c = self.t + np.repeat(rng.integers(-30, 30, size=(20, 30, 1)).astype(np.float32), 3, axis=2)
        self.cu = np.asarray(Image.open(self.save(self.c)), dtype=np.float32)

    def delta(self, crop, ys, xs) -> None:
        r = self.ev(self.t, self.c, crop=crop)
        exp = float(np.mean(np.abs(self.cu - 100.0)[ys, xs]))
        self.assertAlmostEqual(r["metrics"]["target_delta_rgb"], exp, places=3, msg=str(crop))

    def test_in_bounds_crop(self) -> None:
        self.delta((5, 3, 17, 11), slice(3, 11), slice(5, 17))

    def test_crop_exactly_full_frame(self) -> None:
        self.delta((0, 0, 30, 20), slice(0, 20), slice(0, 30))

    def test_oversized_and_negative_crop_clamped_to_frame(self) -> None:
        self.delta((-9, -7, 99, 77), slice(0, 20), slice(0, 30))

    def test_negative_origin_only(self) -> None:
        self.delta((-5, -4, 10, 8), slice(0, 8), slice(0, 10))

    def test_far_end_overflow_only(self) -> None:
        self.delta((10, 6, 500, 400), slice(6, 20), slice(10, 30))

    def test_origin_past_frame_clamps_to_last_pixel(self) -> None:
        self.delta((40, 50, 60, 70), slice(19, 20), slice(29, 30))

    def test_inverted_box_collapses_to_one_pixel(self) -> None:
        self.delta((12, 9, 3, 2), slice(9, 10), slice(12, 13))

    def test_zero_area_box_is_one_pixel(self) -> None:
        self.delta((12, 9, 12, 9), slice(9, 10), slice(12, 13))

    def test_last_row_and_col_included_when_edge_is_frame_edge(self) -> None:
        self.delta((29, 19, 30, 20), slice(19, 20), slice(29, 30))
        self.delta((28, 18, 30, 20), slice(18, 20), slice(28, 30))

    def test_character_crop_clamped_same_way(self) -> None:
        r = self.ev(self.t, self.c, character_crop=(-5, -4, 10, 8))
        # char_luma_std only over clamped crop rows 0..8 / cols 0..10 of the candidate
        exp = float(np.std(self.cu[0:8, 0:10, 0]))
        self.assertAlmostEqual(r["metrics"]["char_luma_std"], exp, places=2)
        r = self.ev(self.t, self.c, character_crop=(40, 50, 60, 70))
        exp = float(np.std(self.cu[19:20, 29:30, 0]))
        self.assertAlmostEqual(r["metrics"]["char_luma_std"], exp, places=2)
        r = self.ev(self.t, self.c, character_crop=(5, 3, 17, 11))
        exp = float(np.std(self.cu[3:11, 5:17, 0]))
        self.assertAlmostEqual(r["metrics"]["char_luma_std"], exp, places=2)


# ---------------------------------------------------------------- metrics / blend
class ReportedMetrics(Base):
    def test_identical_images_report_perfect_agreement(self) -> None:
        r = self.ev(T, T)
        m = r["metrics"]
        self.assertTrue(r["ok"])
        self.assertEqual(r["allow_paid_critic"], True)
        self.assertEqual(m["candidate_size"], [128, 128])
        self.assertEqual(m["target_delta_rgb"], 0.0)
        self.assertEqual(m["midband_texture_ratio"], 1.0)
        self.assertEqual(m["hero_midband_ratio"], 1.0)
        self.assertEqual(m["edge_density_ratio"], 1.0)
        self.assertEqual(m["hero_edge_ratio"], 1.0)
        self.assertAlmostEqual(m["coarse_structure_corr"], 1.0, places=3)
        self.assertEqual(m["target_midband_rms"], m["candidate_midband_rms"])
        self.assertEqual(m["target_edge_density"], m["candidate_edge_density"])
        self.assertGreater(m["target_midband_rms"], 10.0)
        self.assertGreater(m["target_edge_density"], 0.15)
        self.assertEqual(r["recommended_actions"], [])

    def test_target_of_other_size_is_resized_to_candidate(self) -> None:
        big = flat(90.0, 256, 200)
        r = self.ev(big, flat(100.0, 64, 48))
        self.assertEqual(r["metrics"]["candidate_size"], [48, 64])
        self.assertAlmostEqual(r["metrics"]["target_delta_rgb"], 10.0, places=2)

    def test_target_delta_rgb_value(self) -> None:
        r = self.ev(flat(100.0), flat(107.0))
        self.assertAlmostEqual(r["metrics"]["target_delta_rgb"], 7.0, places=3)
        r = self.ev(flat(100.0), flat(93.0))
        self.assertAlmostEqual(r["metrics"]["target_delta_rgb"], 7.0, places=3)

    def test_structure_corr_flat_is_zero_and_unrelated_is_below_identical(self) -> None:
        r = self.ev(flat(), flat(90.0))
        self.assertEqual(r["metrics"]["coarse_structure_corr"], 0.0)
        r = self.ev(T, scene(9))
        self.assertLess(r["metrics"]["coarse_structure_corr"], 0.9)
        self.assertGreater(r["metrics"]["coarse_structure_corr"], -0.5)

    def test_structure_corr_anticorrelated_negative_and_resolution_independent(self) -> None:
        a = np.zeros((64, 256, 3), np.float32) + 50
        a[:, 100:140] = 200
        b = np.zeros((64, 256, 3), np.float32) + 50
        b[:, 40:80] = 200
        r = self.ev(a, b)
        self.assertLess(r["metrics"]["coarse_structure_corr"], 0.2)
        r = self.ev(a, a)
        self.assertAlmostEqual(r["metrics"]["coarse_structure_corr"], 1.0, places=3)

    def test_structure_corr_uses_both_axes(self) -> None:
        a = np.zeros((128, 128, 3), np.float32) + 60
        a[40:90, :] = 200  # horizontal band: only vertical gradient
        b = np.zeros((128, 128, 3), np.float32) + 60
        b[:, 40:90] = 200  # vertical band: only horizontal gradient
        r = self.ev(a, b)
        self.assertLess(r["metrics"]["coarse_structure_corr"], 0.1)
        # half-width versions overlap on their own gradient axis only: each axis must contribute
        a_half = np.zeros((128, 128, 3), np.float32) + 60
        a_half[40:90, :64] = 200
        self.assertGreater(self.ev(a, a_half)["metrics"]["coarse_structure_corr"], 0.5)
        b_half = np.zeros((128, 128, 3), np.float32) + 60
        b_half[:64, 40:90] = 200
        self.assertGreater(self.ev(b, b_half)["metrics"]["coarse_structure_corr"], 0.5)

    def test_luma_weights_reported_via_mean_luma(self) -> None:
        for rgb, exp in (((255, 0, 0), 0.2126 * 255), ((0, 255, 0), 0.7152 * 255), ((0, 0, 255), 0.0722 * 255)):
            r = self.ev(flat(), np.broadcast_to(np.array(rgb, np.float32), (64, 64, 3)).copy())
            self.assertAlmostEqual(r["metrics"]["mean_luma"], exp, places=2)

    def test_luma_weights_used_in_midband_measure(self) -> None:
        # Same-amplitude stripes in a single colour channel: rms must scale with channel luma weight.
        vals = []
        for ch in range(3):
            a = flat(100.0)
            a[:, ::2, ch] += 120
            vals.append(self.ev(a, a)["metrics"]["target_midband_rms"])
        self.assertLess(vals[2], vals[0])
        self.assertLess(vals[0], vals[1])
        # luma weights give G:R = 3.36 and R:B = 2.94 (uint8 luma quantisation blurs this a little)
        self.assertAlmostEqual(vals[1] / vals[0], 0.7152 / 0.2126, delta=1.0)
        self.assertGreater(vals[0] / vals[2], 2.0)

    def test_midband_is_band_between_sigma1_and_sigma6(self) -> None:
        # Slow gradient (below band) and very fine 1px checker (above band) carry little mid energy,
        # while 4px stripes of the same amplitude carry a lot.
        fine = flat(128.0)
        fine[::2, ::2] += 30
        fine[1::2, 1::2] += 30
        mid = stripes(30)
        slow = ramp(30)
        rf = self.ev(fine, fine)["metrics"]["target_midband_rms"]
        rm = self.ev(mid, mid)["metrics"]["target_midband_rms"]
        rs = self.ev(slow, slow)["metrics"]["target_midband_rms"]
        self.assertGreater(rm, 4 * rf)
        self.assertGreater(rm, 10 * rs)
        self.assertAlmostEqual(rm, 9.43, delta=0.5)

    def test_edge_density_counts_only_magnitude_at_least_14(self) -> None:
        # a single bright column of amplitude A gives gradient A/2 on its two neighbours
        w = 300
        for amp, expect in ((26.0, 0.0), (27.0, 0.0), (29.0, 2 / w), (30.0, 2 / w), (60.0, 2 / w)):
            r = self.ev(lines([100], amp), lines([100], amp))
            self.assertAlmostEqual(r["metrics"]["candidate_edge_density"], expect, places=4, msg=f"amp={amp}")

    def test_edge_density_uses_both_gradient_axes(self) -> None:
        v = flat(100.0, 128, 128)
        v[60, :, :] += 40  # horizontal line -> gy only
        r = self.ev(v, v)
        self.assertAlmostEqual(r["metrics"]["candidate_edge_density"], 2 / 128, places=4)
        both = v.copy()
        both[:, 30, :] += 40
        r = self.ev(both, both)
        self.assertAlmostEqual(r["metrics"]["candidate_edge_density"], (2 * 128 + 2 * 128 - 4) / 128**2, places=3)

    def test_edge_gradient_is_central_difference_half_scaled(self) -> None:
        # step of 28 across a 2px-wide plateau-free edge: central diff = 28/2 = 14 -> counted;
        # a 1px bump of 30 gives 15 (counted) but 26 gives 13 (not counted)
        r = self.ev(lines([100], 29.0), lines([100], 29.0))
        self.assertGreater(r["metrics"]["candidate_edge_density"], 0.0)
        r = self.ev(lines([100], 27.5), lines([100], 27.5))
        self.assertEqual(r["metrics"]["candidate_edge_density"], 0.0)
        # border columns have no horizontal gradient (not edges) even for a huge step
        a = flat(100.0, 128, 300)
        a[:, 0, :] = 250
        r = self.ev(a, a)
        self.assertLess(r["metrics"]["candidate_edge_density"], 2 / 300 + 1e-9)


# ---------------------------------------------------------------- ratio gates
class RatioGates(Base):
    def blend(self, a: float) -> np.ndarray:
        return MEAN + a * (T - MEAN)

    def test_flat_candidate_vs_textured_target_rejected_and_counterpart_passes(self) -> None:
        bad = self.ev(T, flat(100.0))
        self.assertEqual(bad["failures"], [PRIM])
        self.assertFalse(bad["ok"])
        self.assertEqual(len(bad["recommended_actions"]), 1)
        self.assertEqual(bad["metrics"]["midband_texture_ratio"], 0.0)
        good = self.ev(T, scene(5))
        self.assertTrue(good["ok"], good["failures"])

    def test_default_edge_floor_rejects_partial_texture_and_admits_half(self) -> None:
        def part(f: float) -> np.ndarray:
            c = MEAN + 0 * T
            rows = int(128 * f)
            c[:rows] = T[:rows]
            return c

        # edge ratio .32 / hero .19 : rejected on edge although mid ratios are > .43
        low = self.ev(T, part(0.3))
        self.assertGreater(low["metrics"]["midband_texture_ratio"], 0.43)
        self.assertGreater(low["metrics"]["hero_midband_ratio"], 0.43)
        self.assertIn(PRIM, low["failures"])
        high = self.ev(T, part(0.5))
        self.assertGreater(high["metrics"]["edge_density_ratio"], 0.35)
        self.assertGreater(high["metrics"]["hero_edge_ratio"], 0.35)
        self.assertEqual(high["failures"], [])
        # a mid-heavy mutant floor (0.7) would reject this one
        self.assertLess(high["metrics"]["hero_midband_ratio"], 0.7)

    def test_default_midband_floor_with_edge_rich_candidate(self) -> None:
        # stripes keep edge density high (ratio ~5) so only the midband ratio decides
        c = np.zeros((128, 128, 3), np.float32) + 128
        s = np.where((np.arange(128) // 2) % 2 == 0, 1.0, -1.0)
        c[:77] += 14 * s[None, :, None]
        low = self.ev(T, c)
        self.assertLess(low["metrics"]["midband_texture_ratio"], 0.35)
        self.assertGreater(low["metrics"]["edge_density_ratio"], 0.35)
        self.assertGreater(low["metrics"]["hero_edge_ratio"], 0.35)
        self.assertEqual(low["failures"], [PRIM])
        ok = self.ev(T, stripes(14))
        self.assertGreater(ok["metrics"]["midband_texture_ratio"], 0.35)
        self.assertEqual(ok["failures"], [])

    def test_each_of_four_ratios_is_individually_enforced(self) -> None:
        center_flat = T.copy()
        center_flat[20:110, 24:100] = MEAN  # hero low, full higher
        border_flat = MEAN + 0 * T
        border_flat[20:110, 24:100] = T[20:110, 24:100]  # full low, hero higher
        cases = (
            (center_flat, "hero_midband_ratio", "min_midband_ratio", "min_edge_ratio"),
            (center_flat, "hero_edge_ratio", "min_edge_ratio", "min_midband_ratio"),
            (border_flat, "midband_texture_ratio", "min_midband_ratio", "min_edge_ratio"),
            (border_flat, "edge_density_ratio", "min_edge_ratio", "min_midband_ratio"),
        )
        for cand, key, floor_kw, other_kw in cases:
            m = self.ev(T, cand)["metrics"]
            val = m[key]
            self.assertTrue(0.05 < val < 0.9, (key, val))
            # the metric being probed must be the smallest of its pair so the min() is exercised
            pair = ("midband_texture_ratio", "hero_midband_ratio") if "mid" in key else ("edge_density_ratio", "hero_edge_ratio")
            self.assertEqual(val, min(m[p] for p in pair), key)
            off = {other_kw: 0.0}
            fail = self.ev(T, cand, **off, **{floor_kw: val + EPS})
            self.assertEqual(fail["failures"], [PRIM], (key, "just above"))
            ok = self.ev(T, cand, **off, **{floor_kw: val - EPS})
            self.assertEqual(ok["failures"], [], (key, "just below"))

    def test_either_ratio_alone_is_sufficient_to_fail(self) -> None:
        # mid satisfied (floor 0) but edge failing, and vice versa: OR, not AND
        r = self.ev(T, stripes(14), min_midband_ratio=0.0, min_edge_ratio=50.0)
        self.assertIn(PRIM, r["failures"])
        r = self.ev(T, stripes(14), min_midband_ratio=0.5, min_edge_ratio=0.0)
        self.assertIn(PRIM, r["failures"])
        r = self.ev(T, stripes(14), min_midband_ratio=0.0, min_edge_ratio=0.0)
        self.assertEqual(r["failures"], [])

    def test_ratio_floor_flags_reach_the_gate(self) -> None:
        cand = self.blend(0.5)  # mid ratios ~0.50, edge ratios ~0.01
        self.assertEqual(self.cli(T, cand)[0], 2)
        self.assertEqual(self.cli(T, cand, "--min-midband-ratio", "0.0")[0], 2)  # edge still fails
        self.assertEqual(self.cli(T, cand, "--min-midband-ratio", "0.0", "--min-edge-ratio", "0.0")[0], 0)
        self.assertEqual(self.cli(T, cand, "--min-midband-ratio", "0.45", "--min-edge-ratio", "0.0")[0], 0)
        self.assertEqual(self.cli(T, cand, "--min-midband-ratio", "0.55", "--min-edge-ratio", "0.0")[0], 2)
        self.assertEqual(self.cli(T, cand, "--min-midband-ratio", "0.0", "--min-edge-ratio", "0.005")[0], 0)
        self.assertEqual(self.cli(T, cand, "--min-midband-ratio", "0.0", "--min-edge-ratio", "0.05")[0], 2)

    def test_target_midband_must_exceed_3_to_enforce_craft(self) -> None:
        # a target of rms 3.3 (a=.3) vs 2.8 (a=.25): flat candidate rejected only for the first
        t_hi = MEAN + 0.30 * (T - MEAN)
        t_lo = MEAN + 0.25 * (T - MEAN)
        hi = self.ev(t_hi, flat(100.0))
        self.assertGreater(hi["metrics"]["target_midband_rms"], 3.0)
        self.assertEqual(hi["failures"], [PRIM])
        lo = self.ev(t_lo, flat(100.0))
        self.assertLess(lo["metrics"]["target_midband_rms"], 3.0)
        self.assertEqual(lo["failures"], [])

    def test_ratio_defaults_to_one_when_target_midband_below_1_5(self) -> None:
        t_lo = MEAN + 0.13 * (T - MEAN)  # rms ~1.4
        t_hi = MEAN + 0.16 * (T - MEAN)  # rms ~1.7
        lo = self.ev(t_lo, flat(100.0))
        self.assertLess(lo["metrics"]["target_midband_rms"], 1.5)
        self.assertEqual(lo["metrics"]["midband_texture_ratio"], 1.0)
        self.assertEqual(lo["metrics"]["hero_midband_ratio"], 1.0)
        hi = self.ev(t_hi, flat(100.0))
        self.assertGreater(hi["metrics"]["target_midband_rms"], 1.5)
        self.assertEqual(hi["metrics"]["midband_texture_ratio"], 0.0)
        self.assertEqual(hi["metrics"]["hero_midband_ratio"], 0.0)

    def test_ratio_is_candidate_over_target(self) -> None:
        r = self.ev(T, self.blend(0.5))
        self.assertAlmostEqual(r["metrics"]["midband_texture_ratio"], 0.506, delta=0.02)
        r = self.ev(self.blend(0.5), T)
        self.assertAlmostEqual(r["metrics"]["midband_texture_ratio"], 1 / 0.506, delta=0.1)

    def test_edge_ratio_defaults_to_one_when_target_edges_sparse(self) -> None:
        # full-frame density 0.0133 (<= .015) vs 0.02 (> .015)
        flat_c = flat(100.0, 128, 300)
        sparse = lines([60, 240])
        r = self.ev(sparse, flat_c)
        self.assertAlmostEqual(r["metrics"]["target_edge_density"], 4 / 300, places=4)
        self.assertEqual(r["metrics"]["edge_density_ratio"], 1.0)
        dense = lines([40, 100, 200])
        r = self.ev(dense, flat_c)
        self.assertAlmostEqual(r["metrics"]["target_edge_density"], 6 / 300, places=4)
        self.assertEqual(r["metrics"]["edge_density_ratio"], 0.0)

    def test_hero_edge_ratio_sparse_rule_uses_hero_density(self) -> None:
        # two centre lines: full density 4/300 (<=.015 -> ratio 1.0), hero density 4/192 (>.015 -> 0.0)
        r = self.ev(lines([140, 160]), flat(100.0, 128, 300))
        self.assertEqual(r["metrics"]["edge_density_ratio"], 1.0)
        self.assertEqual(r["metrics"]["hero_edge_ratio"], 0.0)
        # three lines outside hero cols (54..246): full 6/300 > .015 -> 0.0 ; hero 0 -> 1.0
        r = self.ev(lines([5, 20, 280]), flat(100.0, 128, 300))
        self.assertEqual(r["metrics"]["edge_density_ratio"], 0.0)
        self.assertEqual(r["metrics"]["hero_edge_ratio"], 1.0)

    def test_hero_window_geometry(self) -> None:
        # detail only inside rows 18..85% / cols 18..82% counts toward hero metrics
        w = 200
        inside = flat(100.0, 200, w)
        inside[40:160, 40:160] = flat(100.0, 120, 120) + stripes(30, 120, 120) - 128
        r = self.ev(inside, inside)
        self.assertEqual(r["metrics"]["hero_edge_ratio"], 1.0)
        # candidate that is flat only in the hero window except the extreme margin ring
        cand = inside.copy()
        cand[37:171, 37:165] = 100.0  # wipes detail; keeps nothing in hero
        r = self.ev(inside, cand)
        self.assertEqual(r["metrics"]["hero_midband_ratio"], 0.0)
        self.assertEqual(r["metrics"]["hero_edge_ratio"], 0.0)
        # detail only in the margins just outside the hero window: hero target sees nothing
        margin = flat(100.0, 200, 200)
        margin[:, :30] = stripes(30, 200, 30)
        margin[:, 170:] = stripes(30, 200, 30)
        r = self.ev(margin, flat(100.0, 200, 200))
        self.assertEqual(r["metrics"]["hero_midband_ratio"], 1.0)
        self.assertEqual(r["metrics"]["hero_edge_ratio"], 1.0)
        self.assertEqual(r["metrics"]["midband_texture_ratio"], 0.0)


# ---------------------------------------------------------------- character crop
class CharacterCrop(Base):
    H = 100

    def img(self, seed: int = 1) -> np.ndarray:
        return scene(seed, 100, 100)

    def test_height_share_is_reported_and_closeup_boundary_is_inclusive(self) -> None:
        t, c = self.img(1), self.img(3)
        at = self.ev(t, c, character_crop=(10, 0, 90, 40), require_closeup=True)
        self.assertEqual(at["metrics"]["char_height_share"], 0.4)
        self.assertNotIn(SMALL, at["failures"])
        below = self.ev(t, c, character_crop=(10, 0, 90, 39), require_closeup=True)
        self.assertEqual(below["metrics"]["char_height_share"], 0.39)
        self.assertIn(SMALL, below["failures"])
        self.assertFalse(below["ok"])
        self.assertEqual(self.ev(t, c, character_crop=(10, 0, 90, 41), require_closeup=True)["failures"], [])

    def test_closeup_only_enforced_when_required(self) -> None:
        t, c = self.img(1), self.img(3)
        r = self.ev(t, c, character_crop=(10, 0, 90, 20))
        self.assertEqual(r["metrics"]["char_height_share"], 0.2)
        self.assertEqual(r["failures"], [])
        r = self.ev(t, c, character_crop=(10, 0, 90, 20), require_closeup=True)
        self.assertIn(SMALL, r["failures"])

    def test_min_char_height_share_kwarg(self) -> None:
        t, c = self.img(1), self.img(3)
        crop = (10, 20, 90, 70)  # share .5
        self.assertNotIn(SMALL, self.ev(t, c, character_crop=crop, require_closeup=True, min_char_height_share=0.5)["failures"])
        self.assertIn(SMALL, self.ev(t, c, character_crop=crop, require_closeup=True, min_char_height_share=0.51)["failures"])
        self.assertNotIn(SMALL, self.ev(t, c, character_crop=crop, require_closeup=True, min_char_height_share=0.49)["failures"])
        self.assertIn(SMALL, self.ev(t, c, character_crop=crop, require_closeup=True, min_char_height_share=0.9)["failures"])

    def test_height_share_clamps_to_frame_and_not_below_zero(self) -> None:
        t, c = self.img(1), self.img(3)
        self.assertEqual(self.ev(t, c, character_crop=(0, -30, 90, 40))["metrics"]["char_height_share"], 0.4)
        self.assertEqual(self.ev(t, c, character_crop=(0, 60, 90, 300))["metrics"]["char_height_share"], 0.4)
        self.assertEqual(self.ev(t, c, character_crop=(0, -50, 90, 300))["metrics"]["char_height_share"], 1.0)
        # inverted box: no negative share, and closeup is then (correctly) too small
        r = self.ev(t, c, character_crop=(0, 60, 90, 20), require_closeup=True)
        self.assertEqual(r["metrics"]["char_height_share"], 0.0)
        self.assertIn(SMALL, r["failures"])

    def test_height_share_divides_by_frame_height_not_width(self) -> None:
        t, c = scene(1, 100, 200), scene(3, 100, 200)
        r = self.ev(t, c, character_crop=(0, 0, 200, 30))
        self.assertEqual(r["metrics"]["char_height_share"], 0.3)

    def test_no_character_crop_reports_none_metrics(self) -> None:
        r = self.ev(self.img(1), self.img(3))
        for k in ("char_height_share", "char_midband_ratio", "char_edge_ratio", "char_luma_std", "target_char_luma_std"):
            self.assertIsNone(r["metrics"][k], k)
        # require_closeup without a crop does nothing
        self.assertEqual(self.ev(self.img(1), self.img(3), require_closeup=True)["failures"], [])

    def test_char_metric_values(self) -> None:
        t = self.img(1)
        r = self.ev(t, t, character_crop=(0, 0, 100, 100))
        m = r["metrics"]
        self.assertEqual(m["char_midband_ratio"], 1.0)
        self.assertEqual(m["char_edge_ratio"], 1.0)
        self.assertEqual(m["char_luma_std"], m["target_char_luma_std"])
        # closed form: left half black | right half pure red 255 -> luma 0 | 0.2126*255, std = half the gap
        red = np.zeros((100, 100, 3), np.float32)
        red[:, 50:, 0] = 255.0
        rm = self.ev(red, red, character_crop=(0, 0, 100, 100))["metrics"]
        self.assertAlmostEqual(rm["char_luma_std"], 27.1065, places=2)
        # gray 0 | 80 -> std exactly 40
        g = np.zeros((100, 100, 3), np.float32)
        g[:, 50:] = 80.0
        self.assertAlmostEqual(self.ev(g, g, character_crop=(0, 0, 100, 100))["metrics"]["char_luma_std"], 40.0, places=2)
        r = self.ev(t, flat(100.0, 100, 100), character_crop=(0, 0, 100, 100))
        m = r["metrics"]
        self.assertEqual(m["char_luma_std"], 0.0)
        self.assertGreater(m["target_char_luma_std"], 12.0)
        self.assertEqual(m["char_midband_ratio"], 0.0)
        self.assertEqual(m["char_edge_ratio"], 0.0)

    def test_flat_cutout_in_textured_world_is_rejected_honest_hero_passes(self) -> None:
        t = self.img(1)
        c = self.img(5)
        c[20:80, 30:70] = [10, 10, 12]
        bad = self.ev(t, c, character_crop=(30, 20, 70, 80))
        self.assertEqual(bad["failures"], [CHAR])
        self.assertLess(bad["metrics"]["char_luma_std"], 10.0)
        good = self.ev(t, self.img(5), character_crop=(30, 20, 70, 80))
        self.assertEqual(good["failures"], [])
        self.assertFalse(good["metrics"]["char_luma_std"] is None)

    def test_char_ratio_floors_each_enforced(self) -> None:
        t = self.img(1)
        c = MEAN + 0.5 * (t - MEAN)
        c = c.astype(np.float32)
        crop = (0, 0, 100, 100)
        m = self.ev(t, c, character_crop=crop)["metrics"]
        mid, edge = m["char_midband_ratio"], m["char_edge_ratio"]
        self.assertGreater(mid, 0.3)
        self.assertLess(edge, 0.3)
        # isolate mid: edge & luma floors off
        kw = dict(character_crop=crop, min_edge_ratio=0.0, min_char_luma_std=0.0)
        r_fail = self.ev(t, c, min_midband_ratio=mid + EPS, **kw)
        self.assertIn(CHAR, r_fail["failures"])
        r_ok = self.ev(t, c, min_midband_ratio=mid - EPS, **kw)
        self.assertNotIn(CHAR, r_ok["failures"])
        # isolate edge
        kw = dict(character_crop=crop, min_midband_ratio=0.0, min_char_luma_std=0.0)
        self.assertIn(CHAR, self.ev(t, c, min_edge_ratio=edge + EPS, **kw)["failures"])
        self.assertNotIn(CHAR, self.ev(t, c, min_edge_ratio=edge - EPS, **kw)["failures"])

    def test_char_luma_floor_boundary_via_kwarg_and_default(self) -> None:
        # smooth ramps: no midband / edge content, so only the luma-std floor can decide
        tgt = ramp(60.0, 100, 100)  # std ~17 (> 12) arms the gate
        crop = (0, 0, 100, 100)
        c = ramp(35.0, 100, 100)
        r0 = self.ev(tgt, c, character_crop=crop)
        s = r0["metrics"]["char_luma_std"]
        self.assertAlmostEqual(s, 10.1, delta=0.4)
        self.assertGreater(r0["metrics"]["target_char_luma_std"], 12.0)
        # default floor 10.0: 10.1 passes, 9.3 fails
        self.assertEqual(r0["failures"], [])
        c_lo = ramp(32.0, 100, 100)
        r1 = self.ev(tgt, c_lo, character_crop=crop)
        self.assertLess(r1["metrics"]["char_luma_std"], 10.0)
        self.assertEqual(r1["failures"], [CHAR])
        # explicit floor right above / below the measured value
        self.assertIn(CHAR, self.ev(tgt, c, character_crop=crop, min_char_luma_std=s + EPS)["failures"])
        self.assertNotIn(CHAR, self.ev(tgt, c, character_crop=crop, min_char_luma_std=s - EPS)["failures"])
        # x2 loosening: floor 20 must reject, floor 5 must admit the 9.x candidate
        self.assertIn(CHAR, self.ev(tgt, c, character_crop=crop, min_char_luma_std=20.0)["failures"])
        self.assertNotIn(CHAR, self.ev(tgt, c_lo, character_crop=crop, min_char_luma_std=5.0)["failures"])

    def test_target_luma_std_arms_the_character_gate_at_12(self) -> None:
        crop = (0, 0, 100, 100)
        flat_c = flat(100.0, 100, 100)
        hi = self.ev(ramp(43.0, 100, 100), flat_c, character_crop=crop)  # std ~12.4
        self.assertGreater(hi["metrics"]["target_char_luma_std"], 12.0)
        self.assertLess(hi["metrics"]["target_char_luma_std"], 13.0)
        self.assertEqual(hi["failures"], [CHAR])
        lo = self.ev(ramp(39.0, 100, 100), flat_c, character_crop=crop)  # std ~11.3
        self.assertLess(lo["metrics"]["target_char_luma_std"], 12.0)
        self.assertGreater(lo["metrics"]["target_char_luma_std"], 11.0)
        self.assertEqual(lo["failures"], [])

    def test_target_midband_arms_the_character_gate_at_2_5(self) -> None:
        crop = (0, 0, 100, 100)
        hi_t = (MEAN + 0.25 * (scene(1, 100, 100) - MEAN)).astype(np.float32)  # rms ~2.8, std < 12
        lo_t = (MEAN + 0.20 * (scene(1, 100, 100) - MEAN)).astype(np.float32)  # rms ~2.3
        hi = self.ev(hi_t, flat(100.0, 100, 100), character_crop=crop)
        self.assertGreater(hi["metrics"]["target_midband_rms"], 2.5)
        self.assertLess(hi["metrics"]["target_char_luma_std"], 12.0)
        self.assertIn(CHAR, hi["failures"])
        lo = self.ev(lo_t, flat(100.0, 100, 100), character_crop=crop)
        self.assertLess(lo["metrics"]["target_midband_rms"], 2.5)
        self.assertLess(lo["metrics"]["target_char_luma_std"], 12.0)
        self.assertNotIn(CHAR, lo["failures"])

    def test_char_ratio_sentinels_for_dull_target_crop(self) -> None:
        # char target mid rms <1.5 -> ratio 1.0 ; >1.5 -> 0.0 against a flat candidate
        base = scene(1, 100, 100)
        t_lo = (MEAN + 0.12 * (base - MEAN)).astype(np.float32)
        t_hi = (MEAN + 0.16 * (base - MEAN)).astype(np.float32)
        crop = (0, 0, 100, 100)
        c = flat(100.0, 100, 100)
        lo = self.ev(t_lo, c, character_crop=crop)
        hi = self.ev(t_hi, c, character_crop=crop)
        self.assertLess(lo["metrics"]["target_midband_rms"], 1.5)
        self.assertGreater(hi["metrics"]["target_midband_rms"], 1.5)
        self.assertEqual(lo["metrics"]["char_midband_ratio"], 1.0)
        self.assertEqual(hi["metrics"]["char_midband_ratio"], 0.0)

    def test_char_edge_sparse_rule(self) -> None:
        crop = (0, 0, 300, 128)
        flat_c = flat(100.0, 128, 300)
        sparse = self.ev(lines([60, 240]), flat_c, character_crop=crop)  # 4/300 <= .015
        self.assertEqual(sparse["metrics"]["char_edge_ratio"], 1.0)
        dense = self.ev(lines([40, 100, 200]), flat_c, character_crop=crop)  # 6/300 > .015
        self.assertEqual(dense["metrics"]["char_edge_ratio"], 0.0)

    def test_char_metrics_use_unclamped_target_resize_and_crop_independence(self) -> None:
        # character_crop is independent of --crop: ROI crop must not change char metrics
        t, c = self.img(1), self.img(3)
        a = self.ev(t, c, character_crop=(10, 10, 60, 60))["metrics"]
        b = self.ev(t, c, crop=(50, 50, 100, 100), character_crop=(10, 10, 60, 60))["metrics"]
        for k in ("char_height_share", "char_midband_ratio", "char_edge_ratio", "char_luma_std", "target_char_luma_std"):
            self.assertEqual(a[k], b[k], k)


# ---------------------------------------------------------------- blowout
class BlowoutBoundary(Base):
    def with_white(self, n: int, v: float = 255.0) -> np.ndarray:
        c = scene(2, 100, 100)
        flat_idx = np.arange(n)
        c[flat_idx // 100, flat_idx % 100] = v
        return c

    def test_exact_share_at_default_limit_passes_one_more_fails(self) -> None:
        t = scene(1, 100, 100)
        at = self.ev(t, self.with_white(5))
        self.assertEqual(at["metrics"]["clipped_white_share"], 0.0005)
        self.assertNotIn(BLOW, at["failures"])
        self.assertTrue(at["ok"], at["failures"])
        over = self.ev(t, self.with_white(6))
        self.assertEqual(over["metrics"]["clipped_white_share"], 0.0006)
        self.assertEqual(over["failures"], [BLOW])
        self.assertFalse(over["allow_paid_critic"])
        clean = self.ev(t, self.with_white(0))
        self.assertEqual(clean["metrics"]["clipped_white_share"], 0.0)

    def test_max_blowout_share_kwarg_moves_limit(self) -> None:
        t = scene(1, 100, 100)
        self.assertNotIn(BLOW, self.ev(t, self.with_white(20), max_blowout_share=0.002)["failures"])
        self.assertIn(BLOW, self.ev(t, self.with_white(21), max_blowout_share=0.002)["failures"])
        self.assertIn(BLOW, self.ev(t, self.with_white(5), max_blowout_share=0.0004)["failures"])
        self.assertNotIn(BLOW, self.ev(t, self.with_white(5), max_blowout_share=0.0005)["failures"])

    def test_near_white_below_250_is_not_clipped(self) -> None:
        t = scene(1, 100, 100)
        self.assertEqual(self.ev(t, self.with_white(500, 249.0))["failures"], [])
        self.assertIn(BLOW, self.ev(t, self.with_white(500, 250.0))["failures"])

    def test_blowout_measured_on_full_candidate_not_crop(self) -> None:
        t = scene(1, 100, 100)
        c = self.with_white(600)  # whites in the top rows only
        r = self.ev(t, c, crop=(0, 60, 100, 100))
        self.assertIn(BLOW, r["failures"])

    def test_blowout_action_text_reports_percentages(self) -> None:
        r = self.ev(scene(1, 100, 100), self.with_white(100), max_blowout_share=0.0005)
        txt = " ".join(r["recommended_actions"])
        self.assertIn("1.000%", txt)
        self.assertIn("0.050%", txt)


# ---------------------------------------------------------------- stall
class StallBoundary(Base):
    def stall(self, rows, gap=None, raw=None) -> dict:
        p = self.d / "rounds.jsonl"
        text = raw if raw is not None else "\n".join(json.dumps(r) for r in rows) + "\n"
        p.write_text(text, encoding="utf-8")
        t = scene(1, 64, 64)
        r = self.ev(t, scene(2, 64, 64), rounds_jsonl=p, gap_class=gap)
        self.last = r
        return r["stall_check"]

    def test_missing_or_absent_ledger_is_unchecked(self) -> None:
        r = self.ev(scene(1, 64, 64), scene(2, 64, 64))
        self.assertEqual(r["stall_check"], {"checked": False, "streak": 0, "escalate": False, "next_mechanism": None})
        r = self.ev(scene(1, 64, 64), scene(2, 64, 64), rounds_jsonl=self.d / "nope.jsonl")
        self.assertEqual(r["stall_check"], {"checked": False, "streak": 0, "escalate": False, "next_mechanism": None})
        self.assertNotIn(STALL, r["failures"])

    def test_empty_ledger_is_checked_with_zero_streak(self) -> None:
        s = self.stall([])
        self.assertEqual(s, {"checked": True, "streak": 0, "last_mechanism": "GRADE", "escalate": False, "next_mechanism": None})

    def test_one_strike_does_not_escalate_two_do(self) -> None:
        s = self.stall([{"gap_class": "FORM", "mechanism": "GRADE", "outcome": "reject"}], "FORM")
        self.assertEqual((s["streak"], s["escalate"], s["next_mechanism"]), (1, False, None))
        self.assertNotIn(STALL, self.last["failures"])
        self.assertTrue(self.last["ok"], self.last["failures"])
        s = self.stall([{"gap_class": "FORM", "mechanism": "GRADE", "outcome": "reject"}] * 2, "FORM")
        self.assertEqual((s["streak"], s["escalate"], s["next_mechanism"]), (2, True, "MATERIAL_PBR"))
        self.assertIn(STALL, self.last["failures"])
        self.assertFalse(self.last["ok"])
        self.assertFalse(self.last["allow_paid_critic"])
        s = self.stall([{"gap_class": "FORM", "outcome": "reject"}] * 5, "FORM")
        self.assertEqual(s["streak"], 5)

    def test_action_text_names_streak_class_and_next_mechanism(self) -> None:
        self.stall([{"gap_class": "FORM", "mechanism": "FORM_SUBD", "outcome": "tie"}] * 3, "FORM")
        txt = " ".join(self.last["recommended_actions"])
        self.assertIn("3 consecutive", txt)
        self.assertIn("FORM class", txt)
        self.assertIn("REAL_ASSET_CAD_OR_HUNYUAN", txt)
        self.stall([{"outcome": "reject"}] * 2, None)
        self.assertIn("current class", " ".join(self.last["recommended_actions"]))

    def test_every_win_word_resets_and_every_loss_word_counts(self) -> None:
        for win in ("keep", "accept", "accepted", "win", "pass"):
            s = self.stall([{"outcome": "reject"}, {"outcome": "reject"}, {"outcome": win}, {"outcome": "reject"}])
            self.assertEqual((s["streak"], s["escalate"]), (1, False), win)
        for loss in ("reject", "rejected", "tie", "nonwin", "fail", "revert"):
            s = self.stall([{"outcome": loss}, {"outcome": loss}])
            self.assertEqual((s["streak"], s["escalate"]), (2, True), loss)

    def test_unknown_outcomes_neither_count_nor_reset(self) -> None:
        s = self.stall([{"outcome": "reject"}, {"outcome": "pending"}, {"outcome": "reject"}, {"outcome": ""}, {}])
        self.assertEqual(s["streak"], 2)
        self.assertTrue(s["escalate"])
        s = self.stall([{"outcome": "reject"}, {"outcome": "reject"}, {"outcome": "pending"}])
        self.assertEqual(s["streak"], 2)

    def test_outcome_case_insensitive_and_decision_fallback(self) -> None:
        s = self.stall([{"outcome": "REJECT"}, {"decision": "Tie"}])
        self.assertEqual(s["streak"], 2)
        s = self.stall([{"decision": "reject"}, {"decision": "reject"}, {"decision": "KEEP"}])
        self.assertEqual(s["streak"], 0)
        # outcome wins over decision when both exist
        s = self.stall([{"outcome": "keep", "decision": "reject"}, {"outcome": "reject", "decision": "keep"}])
        self.assertEqual(s["streak"], 1)

    def test_win_resets_to_zero_exactly(self) -> None:
        s = self.stall([{"outcome": "reject"}] * 3 + [{"outcome": "keep"}])
        self.assertEqual((s["streak"], s["escalate"], s["next_mechanism"]), (0, False, None))

    def test_gap_class_filter(self) -> None:
        rows = [
            {"gap_class": "FORM", "outcome": "reject"},
            {"gap_class": "COLOR", "outcome": "reject"},
            {"gap_class": "COLOR", "outcome": "reject"},
            {"gap_class": "FORM", "outcome": "keep"},
        ]
        self.assertEqual(self.stall(rows, "COLOR")["streak"], 2)
        self.assertEqual(self.stall(rows, "color")["streak"], 2)
        self.assertEqual(self.stall(rows, "FORM")["streak"], 0)
        self.assertEqual(self.stall(rows, None)["streak"], 0)
        rows2 = [{"gap_class": "form", "outcome": "reject"}, {"gap_class": "COLOR", "outcome": "reject"}]
        self.assertEqual(self.stall(rows2, "FORM")["streak"], 1)
        self.assertEqual(self.stall(rows2, None)["streak"], 2)
        # a row without gap_class counts for any requested class
        rows3 = [{"outcome": "reject"}, {"gap_class": None, "outcome": "reject"}, {"gap_class": "", "outcome": "reject"}]
        self.assertEqual(self.stall(rows3, "FORM")["streak"], 3)
        # a skipped-class row does not reset the streak or change the mechanism
        rows4 = [
            {"gap_class": "FORM", "mechanism": "MATERIAL_PBR", "outcome": "reject"},
            {"gap_class": "COLOR", "mechanism": "BLENDER_CYCLES_OR_PLATE", "outcome": "keep"},
            {"gap_class": "FORM", "outcome": "reject"},
        ]
        s = self.stall(rows4, "FORM")
        self.assertEqual((s["streak"], s["last_mechanism"], s["next_mechanism"]), (2, "MATERIAL_PBR", "FORM_SUBD"))

    def test_mechanism_ladder_steps_and_clamps(self) -> None:
        ladder = ["GRADE", "MATERIAL_PBR", "FORM_SUBD", "REAL_ASSET_CAD_OR_HUNYUAN", "BLENDER_CYCLES_OR_PLATE"]
        for i, m in enumerate(ladder):
            s = self.stall([{"mechanism": m, "outcome": "reject"}] * 2)
            self.assertEqual(s["last_mechanism"], m)
            self.assertEqual(s["next_mechanism"], ladder[min(i + 1, 4)], m)

    def test_unknown_mechanism_jumps_to_real_asset_and_default_is_grade(self) -> None:
        s = self.stall([{"mechanism": "sorcery", "outcome": "reject"}] * 2)
        self.assertEqual((s["last_mechanism"], s["next_mechanism"]), ("SORCERY", "REAL_ASSET_CAD_OR_HUNYUAN"))
        s = self.stall([{"outcome": "reject"}] * 2)
        self.assertEqual((s["last_mechanism"], s["next_mechanism"]), ("GRADE", "MATERIAL_PBR"))

    def test_mechanism_uppercased_latest_wins_and_falsy_ignored(self) -> None:
        s = self.stall([
            {"mechanism": "grade", "outcome": "reject"},
            {"mechanism": "form_subd", "outcome": "reject"},
            {"mechanism": "", "outcome": "reject"},
            {"mechanism": None, "outcome": "reject"},
        ])
        self.assertEqual((s["last_mechanism"], s["next_mechanism"]), ("FORM_SUBD", "REAL_ASSET_CAD_OR_HUNYUAN"))
        # mechanism on a winning row is still recorded
        s = self.stall([{"mechanism": "FORM_SUBD", "outcome": "keep"}, {"outcome": "reject"}, {"outcome": "reject"}])
        self.assertEqual(s["last_mechanism"], "FORM_SUBD")

    def test_malformed_and_blank_lines_are_skipped(self) -> None:
        raw = "\n".join([
            "",
            json.dumps({"outcome": "reject"}),
            "   ",
            "{not json",
            json.dumps({"outcome": "reject"}),
            "",
        ])
        s = self.stall(None, raw=raw)
        self.assertEqual((s["streak"], s["escalate"]), (2, True))
        s = self.stall(None, raw="{bad\n" + json.dumps({"outcome": "reject"}) + "\n")
        self.assertEqual((s["streak"], s["escalate"]), (1, False))

    def test_stall_stacks_with_other_failures(self) -> None:
        p = self.d / "r.jsonl"
        p.write_text("\n".join([json.dumps({"outcome": "reject"})] * 2), encoding="utf-8")
        r = self.ev(T, flat(100.0), rounds_jsonl=p)
        self.assertEqual(r["failures"], [PRIM, STALL])
        self.assertEqual(len(r["recommended_actions"]), 2)


# ---------------------------------------------------------------- CLI
class CliContract(Base):
    def test_exit_codes_and_receipt(self) -> None:
        rc, data, _ = self.cli(T, scene(5))
        self.assertEqual((rc, data["ok"]), (0, True))
        rc, data, _ = self.cli(T, flat(100.0))
        self.assertEqual((rc, data["ok"], data["failures"]), (2, False, [PRIM]))
        out = self.d / "sub" / "receipt.json"
        rc, data, _ = self.cli(T, scene(5), "--out", str(out))
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out.read_text(encoding="utf-8")), data)
        self.assertTrue(out.read_text(encoding="utf-8").endswith("\n"))

    def test_missing_files_and_bad_crop_exit_one(self) -> None:
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(pg.main([str(self.d / "a.png"), str(self.d / "b.png")]), 1)
        self.assertIn("prefilter_gate error", err.getvalue())
        rc, data, err = self.cli(T, scene(5), "--crop", "1,2,3")
        self.assertEqual((rc, data), (1, None))
        self.assertIn("x0,y0,x1,y1", err)
        rc, data, err = self.cli(T, scene(5), "--character-crop", "1,2,3,4,5")
        self.assertEqual((rc, data), (1, None))
        t = self.save(T)
        c = self.save(scene(5))
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(pg.main([str(t), str(c), "--parent", str(self.d / "gone.png")]), 1)

    def test_parse_crop(self) -> None:
        rc, data, _ = self.cli(T, scene(5), "--crop", " 0, 0 ,64,128 ")
        self.assertEqual(rc, 0)
        self.assertEqual(data["metrics"]["target_delta_rgb"], self.ev(T, scene(5), crop=(0, 0, 64, 128))["metrics"]["target_delta_rgb"])
        rc, data, _ = self.cli(T, scene(5), "--crop", "")
        self.assertEqual(rc, 0)
        self.assertEqual(data["metrics"]["target_delta_rgb"], self.ev(T, scene(5))["metrics"]["target_delta_rgb"])

    def test_cli_defaults_match_documented_thresholds(self) -> None:
        base = scene(3)
        # sameness default 3.0
        rc, d, _ = self.cli(scene(2), base + 3.0, parent=base)
        self.assertNotIn(SAME, d["failures"])
        rc, d, _ = self.cli(scene(2), base + 2.0, parent=base)
        self.assertIn(SAME, d["failures"])
        # closeup default 0.40
        t, c = scene(1, 100, 100), scene(3, 100, 100)
        rc, d, _ = self.cli(t, c, "--character-crop", "10,0,90,40", "--require-closeup")
        self.assertNotIn(SMALL, d["failures"])
        rc, d, _ = self.cli(t, c, "--character-crop", "10,0,90,39", "--require-closeup")
        self.assertIn(SMALL, d["failures"])
        # blowout default .0005
        w5 = scene(2, 100, 100)
        w5[0, :5] = 255
        rc, d, _ = self.cli(t, w5)
        self.assertEqual(rc, 0)
        w6 = w5.copy()
        w6[0, 5] = 255
        rc, d, _ = self.cli(t, w6)
        self.assertEqual((rc, d["failures"]), (2, [BLOW]))
        # char luma default 10.0
        tgt, c1, c2 = ramp(60.0, 100, 100), ramp(35.0, 100, 100), ramp(32.0, 100, 100)
        rc, d, _ = self.cli(tgt, c1, "--character-crop", "0,0,100,100")
        self.assertEqual(rc, 0)
        rc, d, _ = self.cli(tgt, c2, "--character-crop", "0,0,100,100")
        self.assertEqual((rc, d["failures"]), (2, [CHAR]))
        # edge / midband defaults
        def part(f):
            cc = MEAN + 0 * T
            cc[: int(128 * f)] = T[: int(128 * f)]
            return cc
        self.assertEqual(self.cli(T, part(0.3))[0], 2)
        self.assertEqual(self.cli(T, part(0.5))[0], 0)
        self.assertEqual(self.cli(T, stripes(14))[0], 0)

    def test_cli_flags_reach_evaluate(self) -> None:
        base = scene(3)
        rc, d, _ = self.cli(scene(2), base + 5.0, "--min-delta-rgb", "5.5", parent=base)
        self.assertIn(SAME, d["failures"])
        rc, d, _ = self.cli(scene(2), base + 5.0, "--min-delta-rgb", "4.5", parent=base)
        self.assertNotIn(SAME, d["failures"])
        t, c = scene(1, 100, 100), scene(3, 100, 100)
        rc, d, _ = self.cli(t, c, "--character-crop", "10,0,90,50", "--require-closeup", "--min-char-height-share", "0.6")
        self.assertIn(SMALL, d["failures"])
        rc, d, _ = self.cli(t, c, "--character-crop", "10,0,90,50", "--require-closeup", "--min-char-height-share", "0.4")
        self.assertNotIn(SMALL, d["failures"])
        rc, d, _ = self.cli(t, c, "--character-crop", "10,0,90,50", "--min-char-height-share", "0.9")
        self.assertNotIn(SMALL, d["failures"])  # closeup not required
        w = scene(2, 100, 100)
        w[0, :20] = 255
        self.assertEqual(self.cli(t, w)[0], 2)
        self.assertEqual(self.cli(t, w, "--max-blowout-share", "0.01")[0], 0)
        tgt, c1 = ramp(60.0, 100, 100), ramp(35.0, 100, 100)
        rc, d, _ = self.cli(tgt, c1, "--character-crop", "0,0,100,100", "--min-char-luma-std", "20")
        self.assertEqual(d["failures"], [CHAR])
        rc, d, _ = self.cli(T, flat(100.0), "--min-midband-ratio", "0", "--min-edge-ratio", "0")
        self.assertEqual(rc, 0)
        p = self.d / "r.jsonl"
        p.write_text(json.dumps({"gap_class": "X", "outcome": "reject"}) + "\n" + json.dumps({"gap_class": "X", "outcome": "reject"}) + "\n")
        rc, d, _ = self.cli(T, scene(5), "--rounds-jsonl", str(p), "--gap-class", "X")
        self.assertEqual((rc, d["failures"]), (2, [STALL]))
        rc, d, _ = self.cli(T, scene(5), "--rounds-jsonl", str(p), "--gap-class", "Y")
        self.assertEqual(rc, 0)
        rc, d, _ = self.cli(T, scene(5), "--crop", "0,0,64,64", "--character-crop", "0,0,100,100")
        self.assertEqual(d["metrics"]["char_height_share"], 0.7812)


# ---------------------------------------------------------------- exact-equality boundaries
class ExactBoundaries(Base):
    """Inputs on each side of every threshold, asserted through public output only (evaluate()/CLI)."""

    FULL = (0, 0, 128, 128)

    # ---- helpers: image builders only (no gate internals)
    @staticmethod
    def sine(amp: float, per: int = 12, h: int = 128, w: int = 128) -> np.ndarray:
        x = np.sin(2 * np.pi * np.arange(w) / per)
        return np.zeros((h, w, 3), np.float32) + 128 + amp * x[None, :, None]

    @staticmethod
    def step(v: float, h: int = 128, w: int = 128) -> np.ndarray:
        a = np.zeros((h, w, 3), np.float32)
        a[:, w // 2:] = v  # gray 0 | v: luma std is exactly v/2 (smooth => tiny mid-band)
        return a

    def test_char_floors_met_exactly_are_admitted_and_epsilon_above_is_not(self) -> None:
        # candidate == target => midband/edge ratios are exactly 1.0 and luma std equal to the target's.
        off = dict(min_midband_ratio=0.0, min_edge_ratio=0.0, min_char_luma_std=0.0)
        for name, img, key, exact in (
            ("midband", scene(1), "min_midband_ratio", 1.0),
            ("edge", scene(1), "min_edge_ratio", 1.0),
            ("luma_std", self.step(40.0), "min_char_luma_std", 20.0),  # std exactly 20.0 (0 | 40 halves)
        ):
            tp, cp = self.save(img), self.save(img)
            kw = dict(off)
            kw[key] = exact
            ok = pg.evaluate(tp, cp, character_crop=self.FULL, **kw)
            self.assertNotIn(CHAR, ok["failures"], name)
            kw[key] = exact * (1 + 1e-9)
            bad = pg.evaluate(tp, cp, character_crop=self.FULL, **kw)
            self.assertIn(CHAR, bad["failures"], name)

    def test_craft_floors_met_exactly_are_admitted_and_epsilon_above_is_not(self) -> None:
        off = dict(min_midband_ratio=0.0, min_edge_ratio=0.0)
        for key in ("min_midband_ratio", "min_edge_ratio"):
            kw = dict(off)
            kw[key] = 1.0
            self.assertNotIn(PRIM, self.ev(scene(1), scene(1), **kw)["failures"], key)
            kw[key] = 1.0 + 1e-9
            self.assertIn(PRIM, self.ev(scene(1), scene(1), **kw)["failures"], key)

    def test_edge_magnitude_exactly_14_counts_as_edge(self) -> None:
        # luma of (14, 15, 198) is exactly 28.0 in float32 -> central difference exactly 14.0
        a = np.zeros((16, 40, 3), np.float32)
        a[:, 20] = [14, 15, 198]
        r = self.ev(a, a)
        self.assertEqual(r["metrics"]["candidate_edge_density"], round(2 / 40, 4))
        b = np.zeros((16, 40, 3), np.float32)
        b[:, 20] = [14, 15, 190]  # luma 26.6 -> below 14 after halving
        self.assertEqual(self.ev(b, b)["metrics"]["candidate_edge_density"], 0.0)

    def test_character_gate_arms_on_target_luma_std_above_12(self) -> None:
        # smooth 0|v steps: luma std exactly v/2, mid-band energy stays below the 2.5 arm, flat candidate
        for v, std, armed in ((20, 10.0, False), (24, 12.0, False), (26, 13.0, True), (40, 20.0, True)):
            r = self.ev(self.step(v), flat(128.0), character_crop=self.FULL)
            self.assertEqual(r["metrics"]["target_char_luma_std"], std)
            if v < 40:  # isolate the std arm from the mid-band arm
                self.assertLessEqual(r["metrics"]["target_midband_rms"], 2.5, v)
            self.assertEqual(CHAR in r["failures"], armed, v)

    def test_character_gate_arms_on_target_midband_above_2_5(self) -> None:
        # low-amplitude sine texture (luma std far below 12), flat candidate => only the mid-band arm can fire
        for amp, mid_range, armed in (
            (2.0, (1.25, 2.5), False),   # 1.364: above a halved arm (1.25), below the real one
            (3.25, (2.0, 2.5), False),   # 2.226: just under 2.5
            (3.5, (2.5, 5.0), True),     # 2.921: just over 2.5, below a doubled arm (5.0)
            (5.0, (2.5, 9.0), True),     # 3.584: well over
        ):
            r = self.ev(self.sine(amp), flat(128.0), character_crop=self.FULL)
            self.assertLess(mid_range[0], r["metrics"]["target_midband_rms"], amp)
            self.assertLess(r["metrics"]["target_midband_rms"], mid_range[1], amp)
            self.assertLess(r["metrics"]["target_char_luma_std"], 12.0)
            self.assertEqual(CHAR in r["failures"], armed, amp)

    def test_midband_ratio_sentinel_around_1_5(self) -> None:
        # flat candidate: a measured ratio is 0.0, the "target too smooth" default is 1.0
        for amp, rms, want in ((1.5, 1.09, 1.0), (2.0, 1.364, 1.0), (2.25, 1.546, 0.0), (3.0, 2.101, 0.0), (3.5, 2.921, 0.0)):
            m = self.ev(self.sine(amp), flat(128.0), character_crop=self.FULL)["metrics"]
            self.assertAlmostEqual(m["target_midband_rms"], rms, 2, amp)
            self.assertEqual((m["midband_texture_ratio"], m["hero_midband_ratio"], m["char_midband_ratio"]), (want,) * 3, amp)

    def test_edge_ratio_sentinel_around_0_015(self) -> None:
        # N unit-width lines (edge pixels left+right of each) => density exactly 2N/W over the measured region
        def lines_at(cols, w, h=40):
            return lines(cols, 40.0, h, w)

        cases = ((2, 1.0), (3, 1.0), (4, 0.0))  # density 0.010 / exactly 0.015 / 0.020
        for n, want in cases:
            cols = [50, 150, 250, 350][:n]
            # full frame: W=400
            im = lines_at(cols, 400)
            m = self.ev(im, flat(100.0, 40, 400))["metrics"]
            self.assertEqual(m["target_edge_density"], round(2 * n / 400, 4))
            self.assertEqual(m["edge_density_ratio"], want, n)
            # character crop (400 of 500 columns, lines strictly inside)
            m = self.ev(lines_at(cols, 500), flat(100.0, 40, 500), character_crop=(0, 0, 400, 40))["metrics"]
            self.assertEqual(m["char_edge_ratio"], want, n)
            # hero region: w=625 -> hero columns [112, 512) = 400 wide; lines inside it
            hc = [150, 250, 350, 450][:n]
            m = self.ev(lines_at(hc, 625), flat(100.0, 40, 625))["metrics"]
            self.assertEqual(m["hero_edge_ratio"], want, n)

    def test_craft_gate_arms_on_target_midband_above_3(self) -> None:
        # flat candidate => mid-band ratio 0.0 < floor; only the target_mid > 3.0 arm decides
        for amp, armed in (
            (2.0, False),  # 1.364: below the ratio sentinel
            (3.0, False),  # 2.101: above a halved arm (1.5), below the real one
            (3.5, False),  # 2.921: just under 3
            (4.0, True),   # 3.136: just over 3
            (5.0, True),   # 3.584: and still armed (a doubled arm of 6.0 would miss it)
        ):
            r = self.ev(self.sine(amp), flat(128.0))
            self.assertEqual(PRIM in r["failures"], armed, amp)
        self.assertGreater(self.ev(self.sine(4.0), flat(128.0))["metrics"]["target_midband_rms"], 3.0)
        self.assertLess(self.ev(self.sine(3.5), flat(128.0))["metrics"]["target_midband_rms"], 3.0)

    @staticmethod
    def gray(rows: list[list[int]]) -> np.ndarray:
        return np.repeat(np.array(rows, np.float32)[:, :, None], 3, 2)

    # Tiny integer-valued images whose mid-band RMS is *exactly* 1.5 / 2.5 / 3.0 (sum of squares = k*N),
    # found by search; the tests assert the public rounded metric so a drift in the fixture is visible.
    EXACT_1_5 = [[100, 109, 100, 109], [109, 100, 100, 100], [109, 109, 109, 100], [100, 109, 109, 100]]
    EXACT_2_5 = [[100, 122, 100, 122], [100, 122, 100, 100], [100, 122, 100, 122], [100, 100, 122, 100]]
    EXACT_3_0 = [[111, 111, 100, 111], [100, 111, 100, 100], [111, 100, 100, 111], [111, 100, 111, 111]]
    HERO_1_5 = [[110, 110, 100, 110, 110, 100], [110, 110, 110, 110, 110, 100], [100, 110, 100, 100, 110, 100],
                [110, 110, 110, 100, 110, 110], [110, 100, 110, 100, 110, 100], [100, 110, 110, 100, 110, 110]]

    def test_exact_equality_at_midband_arms_and_sentinels(self) -> None:
        flat4 = flat(128.0, 4, 4)
        # full-frame sentinel: target mid-band == 1.5 exactly -> not "> 1.5" -> ratio defaults to 1.0
        m = self.ev(self.gray(self.EXACT_1_5), flat4, character_crop=(0, 0, 4, 4))["metrics"]
        self.assertEqual(m["target_midband_rms"], 1.5)
        self.assertEqual((m["midband_texture_ratio"], m["char_midband_ratio"]), (1.0, 1.0))
        # hero-region sentinel: only the hero slice sits exactly on 1.5 (full frame is 0.957)
        m = self.ev(self.gray(self.HERO_1_5), flat(128.0, 6, 6))["metrics"]
        self.assertLess(m["target_midband_rms"], 1.5)
        self.assertEqual(m["hero_midband_ratio"], 1.0)
        # craft arm: target mid-band == 3.0 exactly -> not armed
        r = self.ev(self.gray(self.EXACT_3_0), flat4)
        self.assertEqual(r["metrics"]["target_midband_rms"], 3.0)
        self.assertNotIn(PRIM, r["failures"])
        # character arm: crop mid-band == 2.5 exactly (luma std ~9 < 12) -> not armed
        r = self.ev(self.gray(self.EXACT_2_5), flat4, character_crop=(0, 0, 4, 4))
        self.assertEqual(r["metrics"]["target_midband_rms"], 2.5)
        self.assertLess(r["metrics"]["target_char_luma_std"], 12.0)
        self.assertNotIn(CHAR, r["failures"])

    def test_cli_default_midband_floor_rejects_edge_rich_candidate_at_quarter(self) -> None:
        c = np.zeros((128, 128, 3), np.float32) + 128
        s = np.where((np.arange(128) // 2) % 2 == 0, 1.0, -1.0)
        c[:77] += 14 * s[None, :, None]
        m = self.ev(T, c)["metrics"]
        self.assertGreater(min(m["midband_texture_ratio"], m["hero_midband_ratio"]), 0.175)
        self.assertLess(min(m["midband_texture_ratio"], m["hero_midband_ratio"]), 0.35)
        rc, data, _ = self.cli(T, c)
        self.assertEqual((rc, data["failures"]), (2, [PRIM]))

    def test_hero_edge_sentinel_real_density_between_half_and_full_floor(self) -> None:
        # one centre line: hero edge density 2/192 = 0.0104 (<= 0.015): ratio defaults to 1.0
        r = self.ev(lines([150]), flat(100.0, 128, 300))
        self.assertEqual(r["metrics"]["hero_edge_ratio"], 1.0)
        self.assertEqual(r["metrics"]["edge_density_ratio"], 1.0)


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""Historical failure-case invariants for the Director / dream-loop gate stack.

Each test class is a past incident turned into an executable fixture. A test fails if the
gate that should have caught that incident no longer catches it, or if it starts rejecting
the honest counterpart (so a gate cannot "pass" this suite by rejecting everything).

Incidents covered (ids are kanban cards / lane findings):
  t_8a5d89d6   missing TARGET.json / rounds.jsonl, unpersisted critic receipt, HDR postcard,
               dead masked variants B/C, leaky variant D, placeholder synth audio
  t_6edfc537   "Target: none" / no approved reference
  t_b694e50c   primitive stand-ins and flat-black cutout heroes (DLF-0033)
  kf-r1 / A11  locked inputs overwritten; WAIVER.json passing as exit 0
  temple-guard / A1  motion judged from stills; frozen or rigid-slide clips
  paid-spend   veo_runner without a ticket, wrong nonce, over budget_cap_usd
  L04          pre-generate without EXAMPLES_LOG.md or primary sources
  L10 lives in kvnloo/home tests/test_director_invariants.py (vendored copy drift).

Mutation testing (scripts/mutation_test.py) runs this file against every mutant of the gate
scripts, so assertions here pin exact reason codes and exit codes, not just "non-zero".
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
SKILL_ROOT = HERE.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"inv_{name}", HERE / f"{name}.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


verify_run = _load("verify_run")
veo_runner = _load("veo_runner")
cinema = _load("cinema_slop_gate")
prefilter = _load("prefilter_gate")
blowout = _load("blowout_gate")
preflight = _load("skill_preflight")


def run(script: str, *args: object) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(HERE / script), *map(str, args)], capture_output=True, text=True)


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def save(path: Path, arr: np.ndarray) -> Path:
    Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), mode="RGB").save(path)
    return path


def filmic(w: int = 256, h: int = 144, seed: int = 1) -> np.ndarray:
    """Muted, soft, low-saturation plate (the calibrated reference look)."""
    rng = np.random.default_rng(seed)
    y = np.linspace(0, 1, h, dtype=np.float32)[:, None]
    a = np.zeros((h, w, 3), np.float32)
    a[:, :, 0] = 145 + 30 * (1 - y)
    a[:, :, 1] = 158 + 25 * (1 - y)
    a[:, :, 2] = 175 + 20 * (1 - y)
    a[int(h * 0.55):] = (132, 144, 122)
    return a + rng.normal(0, 1.5, a.shape).astype(np.float32)


def textured(w: int = 192, h: int = 144, seed: int = 3) -> np.ndarray:
    """Busy mid-band texture with real edges (stands in for a crafted PBR scene)."""
    rng = np.random.default_rng(seed)
    base = rng.normal(120, 38, (h, w, 1)).astype(np.float32)
    a = np.repeat(base, 3, axis=2)
    a[::6, :, :] += 60
    a[:, ::7, :] -= 50
    a[:, :, 0] += 15
    return np.clip(a, 10, 235)


# --------------------------------------------------------------------------------------------
# Run-directory builder: a fully honest generative-video run that `verify_run.py done` accepts.
# Each incident test breaks exactly one thing in it.
# --------------------------------------------------------------------------------------------
class RunDir:
    def __init__(self, root: Path, domain: str = "generative-video", cap: float = 20.0):
        self.d = root / "run"
        r = run("verify_run.py", "init", "--run-dir", self.d, "--domain", domain, "--budget-cap-usd", cap)
        assert r.returncode == 0, r.stderr
        self.run_meta = json.loads((self.d / "RUN.json").read_text())

    def w(self, name: str, text: str) -> Path:
        p = self.d / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def wj(self, name: str, data) -> Path:
        return self.w(name, json.dumps(data))

    def honest_pre(self) -> "RunDir":
        tgt = save(self.d / "target.png", filmic())
        self.wj("TARGET.json", {"path": "target.png", "sha256": sha(tgt)})
        self.w("EXAMPLES_LOG.md", "Veo 3.1 first+last docs: https://cloud.google.com/vertex-ai/generative-ai/docs/video\n")
        self.w("RUBRIC.md", "Rubric calibrated on 3 reference clips: motion arcs, optics, audio, 10 point scale.\n")
        self.wj("receipts/prefilter.json", {"ok": True})
        self.wj("receipts/cinema.json", {"ok": True})
        self.w("rounds.jsonl", json.dumps({"round": 1, "candidate_sha256": "kf" * 32,
                                          "receipts": {"prefilter": "receipts/prefilter.json",
                                                       "cinema_slop": "receipts/cinema.json"}}) + "\n")
        return self

    def honest_done(self) -> "RunDir":
        self.honest_pre()
        self.wj("receipts/judges.json", {"swapped_orders": 2, "null_pair_result": "tie/tie",
                                         "verdicts": [{"winner": "B"}, {"winner": "B"}]})
        self.w("compare.png", "x")
        rows = [json.loads(self.d.joinpath("rounds.jsonl").read_text())]
        rows[0]["receipts"].update({"judges": "receipts/judges.json", "compare_sheet": "compare.png"})
        self.w("rounds.jsonl", "\n".join(json.dumps(r) for r in rows) + "\n")
        self.w("WATCH.md", "Watched end to end. 0:03 arc lands; 0:07 cut holds.\n")
        self.w("AUDIO.md", "music: CC0 cue; voice: kyutai-pocket-jean; foley recorded.\n")
        self.wj("audio_receipt.json", {"integrated_lufs": -14.2, "true_peak_dbtp": -1.8})
        self.w("final.mp4", "mp4")
        return self

    def done(self, deliverable: bool = True) -> tuple[int, dict]:
        args = ["done", "--run-dir", self.d] + (["--deliverable", self.d / "final.mp4"] if deliverable else [])
        r = run("verify_run.py", *args)
        return r.returncode, json.loads(r.stdout)

    def pre(self, est: float = 1.0) -> tuple[int, dict]:
        r = run("verify_run.py", "pre-generate", "--run-dir", self.d, "--provider", "veo", "--est-usd", est)
        return r.returncode, json.loads(r.stdout)


class Base(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="dl-inv-")
        self.tmp = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()


class HonestBaselines(Base):
    """Controls: honest runs pass. Without these, a gate that rejects everything would 'pass'."""

    def test_honest_done_exits_zero(self):
        code, rep = RunDir(self.tmp).honest_done().done()
        self.assertEqual((code, rep["missing"], rep["failed"]), (0, [], []))
        self.assertTrue(rep["ok"])
        self.assertEqual(rep["deliverable_sha256"], sha(self.tmp / "run" / "final.mp4"))

    def test_honest_pre_generate_issues_ticket_bound_to_run(self):
        rd = RunDir(self.tmp).honest_pre()
        code, rep = rd.pre(2.5)
        self.assertEqual((code, rep["missing"], rep["failed"]), (0, [], []))
        t = json.loads((rd.d / "GENERATE_TICKET.json").read_text())
        self.assertEqual(t["nonce"], rd.run_meta["nonce"])
        self.assertEqual(t["run_id"], rd.run_meta["run_id"])
        self.assertEqual(t["approved_keyframe_sha256"], "kf" * 32)
        self.assertEqual((t["est_usd"], t["budget_cap_usd"]), (2.5, 20.0))

    def test_init_rejects_bad_domain_and_nonpositive_cap(self):
        self.assertEqual(run("verify_run.py", "init", "--run-dir", self.tmp / "a", "--domain", "poster",
                             "--budget-cap-usd", 5).returncode, 1)
        self.assertEqual(run("verify_run.py", "init", "--run-dir", self.tmp / "b", "--domain", "still",
                             "--budget-cap-usd", 0).returncode, 1)
        self.assertFalse((self.tmp / "b" / "RUN.json").exists())

    def test_init_records_gate_hashes_and_fresh_nonce(self):
        a, b = RunDir(self.tmp / "1"), RunDir(self.tmp / "2")
        self.assertNotEqual(a.run_meta["nonce"], b.run_meta["nonce"])
        self.assertEqual(a.run_meta["script_sha256"]["verify_run.py"], sha(HERE / "verify_run.py"))
        self.assertEqual(set(a.run_meta["script_sha256"]),
                         {"prefilter_gate.py", "blowout_gate.py", "cinema_slop_gate.py", "verify_run.py", "veo_runner.py"})
        bud = json.loads((a.d / "BUDGET.json").read_text())
        self.assertEqual((bud["budget_cap_usd"], bud["spent_usd"], bud["calls"]), (20.0, 0.0, []))


class T8a5d89d6_MissingStateAndUnpersistedCritics(Base):
    def test_missing_target_and_rounds_blocks_done_with_exit_4(self):
        rd = RunDir(self.tmp).honest_done()
        (rd.d / "TARGET.json").unlink()
        (rd.d / "rounds.jsonl").unlink()
        code, rep = rd.done()
        self.assertEqual(code, 4)
        self.assertIn("TARGET.json", rep["missing"])
        self.assertIn("rounds.jsonl", rep["missing"])
        self.assertIn("passing_still_or_gate_round", rep["missing"])
        self.assertFalse(rep["ok"])

    def test_empty_or_corrupt_rounds_file_is_not_progress(self):
        rd = RunDir(self.tmp).honest_done()
        rd.w("rounds.jsonl", "\n\n")
        code, rep = rd.done()
        self.assertEqual(code, 4)
        self.assertIn("rounds.jsonl:empty", rep["missing"])
        rd.w("rounds.jsonl", "{not json\n")
        code, rep = rd.done()
        self.assertIn("ROUNDS_JSONL_LINE_1_INVALID", rep["failed"])
        self.assertNotEqual(code, 0)

    def test_critic_receipt_saying_not_persisted_fails(self):
        for note in ("vision critic scores not persisted", "Verdicts NOT SAVED to disk"):
            rd = RunDir(self.tmp / note[:6]).honest_done()
            rd.wj("receipts/judges.json", {"note": note, "swapped_orders": 2, "null_pair_result": "tie/tie",
                                           "verdicts": [{}, {}]})
            code, rep = rd.done()
            # The unpersisted manifest never counts as a verified judge, so `missing` (exit 4) wins.
            self.assertEqual(code, 4, note)
            self.assertIn("CRITIC_VERDICTS_NOT_PERSISTED", rep["failed"])
            self.assertIn("verified_swapped_blind_judge_manifest", rep["missing"])

    def test_blind_judge_protocol_requires_two_swaps_null_control_two_verdicts(self):
        good = {"swapped_orders": 2, "null_pair_result": "tie/tie", "verdicts": [{}, {}]}
        for bad in ({"swapped_orders": 1}, {"null_pair_result": "A/B"}, {"verdicts": [{}]}):
            rd = RunDir(self.tmp / str(len(list(self.tmp.iterdir())))).honest_done()
            rd.wj("receipts/judges.json", {**good, **bad})
            code, rep = rd.done()
            self.assertIn("BLIND_JUDGE_PROTOCOL_INCOMPLETE", rep["failed"], bad)
            self.assertIn("verified_swapped_blind_judge_manifest", rep["missing"], bad)
            self.assertEqual(code, 4, bad)
        rd = RunDir(self.tmp / "pass").honest_done()
        rd.wj("receipts/judges.json", {**good, "null_pair_result": "PASS"})
        self.assertEqual(rd.done()[0], 0)

    def test_missing_or_corrupt_judge_manifest_blocks_done(self):
        rd = RunDir(self.tmp).honest_done()
        (rd.d / "receipts/judges.json").unlink()
        code, rep = rd.done()
        self.assertEqual(code, 4)
        self.assertIn("judges:receipts/judges.json", rep["missing"])
        rd.w("receipts/judges.json", "{")
        code, rep = rd.done()
        self.assertIn("JUDGES_MANIFEST_INVALID", rep["failed"])
        self.assertNotEqual(code, 0)
        (rd.d / "compare.png").unlink()
        self.assertIn("compare_sheet:compare.png", rd.done()[1]["missing"])

    def test_rejected_or_missing_gate_receipt_is_not_a_passing_round(self):
        rd = RunDir(self.tmp).honest_done()
        rd.wj("receipts/prefilter.json", {"ok": False})
        rd.wj("receipts/cinema.json", {"ok": "true"})  # truthy string is not True
        code, rep = rd.done()
        self.assertIn("GATE_REJECTED:prefilter", rep["failed"])
        self.assertIn("GATE_REJECTED:cinema_slop", rep["failed"])
        self.assertIn("passing_still_or_gate_round", rep["missing"])
        self.assertEqual(code, 4)
        (rd.d / "receipts/prefilter.json").unlink()
        rd.w("receipts/cinema.json", "{")
        rep = rd.done()[1]
        self.assertIn("receipt:prefilter:receipts/prefilter.json", rep["missing"])
        self.assertIn("RECEIPT_INVALID:cinema_slop", rep["failed"])

    def test_passing_round_needs_candidate_hash(self):
        rd = RunDir(self.tmp).honest_done()
        row = json.loads((rd.d / "rounds.jsonl").read_text())
        row.pop("candidate_sha256")
        rd.w("rounds.jsonl", json.dumps(row) + "\n")
        code, rep = rd.done()
        self.assertEqual(code, 4)
        self.assertIn("passing_still_or_gate_round", rep["missing"])

    def test_one_passing_gate_receipt_is_enough_for_the_keyframe(self):
        rd = RunDir(self.tmp).honest_done()
        row = json.loads((rd.d / "rounds.jsonl").read_text())
        row["receipts"].pop("prefilter")
        rd.w("rounds.jsonl", json.dumps(row) + "\n")
        self.assertEqual(rd.done()[0], 0)

    def test_receipt_paths_resolve_relative_to_run_dir_parent(self):
        rd = RunDir(self.tmp).honest_done()
        (self.tmp / "shared.json").write_text(json.dumps({"ok": True}))
        row = json.loads((rd.d / "rounds.jsonl").read_text())
        row["receipts"] = {**row["receipts"], "prefilter": "shared.json", "cinema_slop": str(self.tmp / "shared.json")}
        rd.w("rounds.jsonl", json.dumps(row) + "\n")
        self.assertEqual(rd.done()[0], 0)

    def test_placeholder_synth_audio_fails(self):
        for txt in ("Score: placeholder synth pad until real cue", "stand-in synth drone"):
            rd = RunDir(self.tmp / txt[:5]).honest_done()
            rd.w("AUDIO.md", txt)
            code, rep = rd.done()
            self.assertEqual(code, 6, txt)
            self.assertIn("AUDIO_PLACEHOLDER_SYNTH_FORBIDDEN", rep["failed"])

    def test_denied_voice_and_loudness_out_of_spec_fail(self):
        rd = RunDir(self.tmp).honest_done()
        rd.w("AUDIO.md", "Voice: kokoro\nused: edge-tts")
        rd.wj("audio_receipt.json", {"integrated_lufs": -16.5, "true_peak_dbtp": -0.4})
        code, rep = rd.done()
        self.assertEqual(code, 6)
        for f in ("DENIED_VOICE_USED:kokoro", "DENIED_VOICE_USED:edge-tts",
                  "AUDIO_LUFS_OUT_OF_RANGE:-16.5", "AUDIO_TRUE_PEAK_OVER:-0.4"):
            self.assertIn(f, rep["failed"])

    def test_loudness_window_edges(self):
        cases = {(-15.0, -1.5): 0, (-13.0, -1.5): 0, (-15.2, -1.5): 6, (-12.8, -1.5): 6, (-14.0, -1.4): 6}
        for (lufs, tp), want in cases.items():
            rd = RunDir(self.tmp / f"{lufs}{tp}").honest_done()
            rd.wj("audio_receipt.json", {"integrated_lufs": lufs, "true_peak_dbtp": tp})
            self.assertEqual(rd.done()[0], want, (lufs, tp))

    def test_audio_receipt_must_exist_and_carry_numbers(self):
        rd = RunDir(self.tmp).honest_done()
        rd.wj("audio_receipt.json", {})
        rep = rd.done()[1]
        self.assertIn("AUDIO_LUFS_OUT_OF_RANGE:None", rep["failed"])
        self.assertIn("AUDIO_TRUE_PEAK_OVER:None", rep["failed"])
        rd.w("audio_receipt.json", "{")
        self.assertIn("AUDIO_RECEIPT_INVALID", rd.done()[1]["failed"])
        for f in ("audio_receipt.json", "AUDIO.md", "WATCH.md"):
            (rd.d / f).unlink(missing_ok=True)
        code, rep = rd.done()
        self.assertEqual(code, 4)
        self.assertTrue({"audio_receipt.json", "AUDIO.md", "WATCH.md"} <= set(rep["missing"]))

    def test_audio_defaults_hold_without_targets_file(self):
        with mock.patch.object(verify_run, "AUDIO_TARGETS_PATH", self.tmp / "absent.json"):
            t = verify_run._load_audio_targets()
        self.assertEqual((t["integrated_lufs"], t["lufs_tolerance"], t["true_peak_max_dbtp"]), (-14.0, 1.0, -1.5))
        self.assertIn("kokoro", t["voice_deny"])
        shipped = json.loads((SKILL_ROOT / "references" / "audio-targets.json").read_text())
        self.assertEqual({k: shipped[k] for k in ("integrated_lufs", "lufs_tolerance", "true_peak_max_dbtp")},
                         {"integrated_lufs": -14.0, "lufs_tolerance": 1.0, "true_peak_max_dbtp": -1.5})

    def test_watch_md_needs_timestamps_and_deliverable_must_exist(self):
        rd = RunDir(self.tmp).honest_done()
        rd.w("WATCH.md", "watched it, looks great")
        (rd.d / "final.mp4").unlink()
        code, rep = rd.done()
        self.assertIn("WATCH_MD_MISSING_TIMESTAMPS", rep["failed"])
        self.assertIn(f"deliverable:{rd.d / 'final.mp4'}", rep["missing"])
        self.assertEqual(code, 4)

    def test_video_deliverable_forces_video_checks_in_still_domain(self):
        rd = RunDir(self.tmp, domain="still").honest_done()
        for f in ("WATCH.md", "AUDIO.md", "audio_receipt.json"):
            (rd.d / f).unlink()
        code, rep = rd.done(deliverable=True)
        self.assertEqual(code, 4)
        self.assertIn("WATCH.md", rep["missing"])
        code, rep = rd.done(deliverable=False)
        self.assertEqual((code, rep["missing"]), (0, []))

    def test_hdr_postcard_rejected_against_filmic_target(self):
        tgt = save(self.tmp / "t.png", filmic())
        hdr = filmic()
        hdr[: int(144 * 0.55)] = (20, 140, 255)                 # neon-clipped cyan sky
        hdr[int(144 * 0.55):] = (255, 120, 20)                  # saturated orange ground
        rng = np.random.default_rng(9)
        hdr[: int(144 * 0.35)] += rng.normal(0, 40, (int(144 * 0.35), 256, 3))  # tack-sharp sky detail
        cand = save(self.tmp / "c.png", hdr)
        r = run("cinema_slop_gate.py", "--target", tgt, "--candidate", cand)
        self.assertEqual(r.returncode, 2, r.stderr)
        res = json.loads(r.stdout)
        self.assertIn("AI_HDR_OVERSATURATION", res["reasons"])
        self.assertIn("FLAT_TACKSHARP_POSTCARD", res["reasons"])
        self.assertFalse(res["allow_paid_critic"])
        ok = run("cinema_slop_gate.py", "--target", tgt, "--candidate", save(self.tmp / "o.png", filmic(seed=2)))
        self.assertEqual(ok.returncode, 0, ok.stdout)
        self.assertEqual(json.loads(ok.stdout)["reasons"], [])

    def test_dead_and_leaky_masked_variants(self):
        parent = filmic()
        mask = np.zeros((144, 256), np.uint8)
        mask[40:100, 80:180] = 255
        mp = self.tmp / "m.png"
        Image.fromarray(mask, "L").save(mp)
        pp = save(self.tmp / "p.png", parent)
        dead = parent.copy()
        dead[40:100, 80:180] += 1.0
        leaky = parent + 12.0
        live = parent.copy()
        live[40:100, 80:180] += 20.0
        for name, arr, want in (("B", dead, ["VARIANT_TOO_WEAK_IN_MASK"]),
                                ("D", leaky, ["VARIANT_MASK_LEAKAGE"]),
                                ("A", live, [])):
            r = run("cinema_slop_gate.py", "--parent", pp, "--candidate", save(self.tmp / f"{name}.png", arr), "--mask", mp)
            res = json.loads(r.stdout)
            self.assertEqual(res["reasons"], want, (name, res["metrics"]))
            self.assertEqual(r.returncode, 2 if want else 0, name)


class T6edfc537_TargetNone(Base):
    def test_target_none_or_missing_blocks_pre_generate_without_ticket(self):
        rd = RunDir(self.tmp).honest_pre()
        rd.wj("TARGET.json", {"path": "none", "sha256": "0" * 64})
        code, rep = rd.pre()
        self.assertEqual(code, 4)
        self.assertIn("target_file:none", rep["missing"])
        self.assertFalse((rd.d / "GENERATE_TICKET.json").exists())
        (rd.d / "TARGET.json").unlink()
        code, rep = rd.pre()
        self.assertEqual(code, 4)
        self.assertIn("TARGET.json", rep["missing"])

    def test_target_without_hash_or_path_fails(self):
        for body in ({"path": "target.png"}, {"sha256": "ab" * 32}, {"target": "none"}):
            rd = RunDir(self.tmp / str(len(list(self.tmp.iterdir())))).honest_pre()
            rd.wj("TARGET.json", body)
            code, rep = rd.pre()
            self.assertEqual(code, 6, body)
            self.assertIn("TARGET_JSON_MISSING_HASH_OR_PATH", rep["failed"])
        rd.w("TARGET.json", "none")
        code, rep = rd.pre()
        self.assertIn("TARGET_JSON_INVALID", rep["failed"])
        self.assertEqual(code, 6)

    def test_alternate_target_keys_are_honoured(self):
        rd = RunDir(self.tmp).honest_pre()
        rd.wj("TARGET.json", {"target_path": "target.png", "target_sha256": sha(rd.d / "target.png")})
        self.assertEqual(rd.pre()[0], 0)

    def test_missing_run_json_blocks(self):
        rd = RunDir(self.tmp).honest_done()
        (rd.d / "RUN.json").unlink()
        code, rep = rd.done()
        self.assertEqual(code, 4)
        self.assertIn("RUN.json", rep["missing"])
        self.assertEqual(rep["domain"], "generative-video")  # absent domain defaults to strictest
        code, rep = rd.pre()
        self.assertEqual(code, 4)
        self.assertIn("RUN.json", rep["missing"])


class Tb694e50c_PrimitiveStandIns(Base):
    def test_flat_primitive_scene_rejected_against_textured_target(self):
        tgt = save(self.tmp / "t.png", textured())
        flat = np.full((144, 192, 3), 90.0, np.float32)
        flat[40:110, 60:130] = (200, 60, 60)      # one flat box
        r = run("prefilter_gate.py", tgt, save(self.tmp / "c.png", flat))
        self.assertEqual(r.returncode, 2)
        res = json.loads(r.stdout)
        self.assertIn("PRIMITIVE_SLOP_BELOW_TARGET_CRAFT", res["failures"])
        self.assertFalse(res["allow_paid_critic"])
        ok = run("prefilter_gate.py", tgt, save(self.tmp / "ok.png", textured(seed=4)))
        self.assertEqual(ok.returncode, 0, ok.stdout)
        self.assertEqual(json.loads(ok.stdout)["failures"], [])

    def test_flat_black_cutout_hero_inside_textured_world(self):
        tgt = textured()
        cand = textured(seed=5)
        cand[30:130, 80:120] = 8.0                # flat-black silhouette hero
        tp, cp = save(self.tmp / "t.png", tgt), save(self.tmp / "c.png", cand)
        r = run("prefilter_gate.py", tp, cp, "--character-crop", "80,30,120,130", "--require-closeup")
        res = json.loads(r.stdout)
        self.assertEqual(r.returncode, 2)
        self.assertIn("CHARACTER_PRIMITIVE_OR_CUTOUT_FAIL", res["failures"])
        self.assertNotIn("CHARACTER_TOO_SMALL_FOR_INSPECTION", res["failures"])   # 100/144 = 69% height
        good = run("prefilter_gate.py", tp, save(self.tmp / "g.png", textured(seed=6)),
                   "--character-crop", "80,30,120,130", "--require-closeup")
        self.assertEqual(json.loads(good.stdout)["failures"], [])

    def test_closeup_floor_is_forty_percent_height(self):
        tp, cp = save(self.tmp / "t.png", textured()), save(self.tmp / "c.png", textured(seed=6))
        small = json.loads(run("prefilter_gate.py", tp, cp, "--character-crop", "80,60,120,110",
                               "--require-closeup").stdout)
        self.assertIn("CHARACTER_TOO_SMALL_FOR_INSPECTION", small["failures"])   # 50/144 = 34.7%
        edge = json.loads(run("prefilter_gate.py", tp, cp, "--character-crop", "80,40,120,98",
                              "--require-closeup").stdout)
        self.assertNotIn("CHARACTER_TOO_SMALL_FOR_INSPECTION", edge["failures"])  # 58/144 = 40.3%
        nofloor = json.loads(run("prefilter_gate.py", tp, cp, "--character-crop", "80,60,120,110").stdout)
        self.assertNotIn("CHARACTER_TOO_SMALL_FOR_INSPECTION", nofloor["failures"])

    def test_sameness_tint_sweep_vs_parent(self):
        tp = save(self.tmp / "t.png", textured())
        parent = textured(seed=7)
        pp = save(self.tmp / "p.png", parent)
        tint = save(self.tmp / "tint.png", parent + 2.0)
        res = json.loads(run("prefilter_gate.py", tp, tint, "--parent", pp).stdout)
        self.assertIn("SAMENESS_OR_TINT_SWEEP", res["failures"])
        moved = save(self.tmp / "mv.png", textured(seed=8))
        res = json.loads(run("prefilter_gate.py", tp, moved, "--parent", pp).stdout)
        self.assertNotIn("SAMENESS_OR_TINT_SWEEP", res["failures"])

    def test_two_strike_stall_escalates_mechanism(self):
        tp, cp = save(self.tmp / "t.png", textured()), save(self.tmp / "c.png", textured(seed=4))
        rj = self.tmp / "rounds.jsonl"
        rows = [{"gap_class": "FORM", "mechanism": "material_pbr", "outcome": "reject"},
                {"gap_class": "LIGHT", "outcome": "reject"},
                {"gap_class": "FORM", "outcome": "tie"}]
        rj.write_text("\n".join(json.dumps(r) for r in rows) + "\nnot json\n")
        res = json.loads(run("prefilter_gate.py", tp, cp, "--rounds-jsonl", rj, "--gap-class", "form").stdout)
        self.assertIn("TWO_STRIKE_STALL_ESCALATE_MECHANISM", res["failures"])
        self.assertEqual(res["stall_check"]["streak"], 2)
        self.assertEqual(res["stall_check"]["next_mechanism"], "FORM_SUBD")
        rj.write_text(rj.read_text() + json.dumps({"gap_class": "FORM", "outcome": "keep"}) + "\n")
        res = json.loads(run("prefilter_gate.py", tp, cp, "--rounds-jsonl", rj, "--gap-class", "FORM").stdout)
        self.assertEqual((res["stall_check"]["streak"], res["stall_check"]["escalate"]), (0, False))
        self.assertEqual(res["failures"], [])

    def test_stall_ladder_tops_out_and_unknown_mechanism_jumps_to_real_assets(self):
        rj = self.tmp / "r.jsonl"
        rj.write_text("".join(json.dumps({"mechanism": "BLENDER_CYCLES_OR_PLATE", "outcome": o}) + "\n"
                              for o in ("fail", "revert")))
        self.assertEqual(prefilter._check_two_strike_stall(rj, None)["next_mechanism"], "BLENDER_CYCLES_OR_PLATE")
        rj.write_text("".join(json.dumps({"mechanism": "vibes", "outcome": "nonwin"}) + "\n" for _ in range(2)))
        self.assertEqual(prefilter._check_two_strike_stall(rj, None)["next_mechanism"], "REAL_ASSET_CAD_OR_HUNYUAN")
        rj.write_text(json.dumps({"outcome": "rejected"}) + "\n")
        self.assertEqual(prefilter._check_two_strike_stall(rj, None),
                         {"checked": True, "streak": 1, "last_mechanism": "GRADE", "escalate": False,
                          "next_mechanism": None})
        self.assertEqual(prefilter._check_two_strike_stall(self.tmp / "nope", "FORM")["checked"], False)

    def test_blowout_inside_prefilter_and_alone(self):
        img = textured()
        img[:20, :40] = 255.0                     # 800 / 27648 = 2.9% clipped
        tp, cp = save(self.tmp / "t.png", textured()), save(self.tmp / "c.png", img)
        res = json.loads(run("prefilter_gate.py", tp, cp).stdout)
        self.assertIn("OPTICAL_BLOWOUT", res["failures"])
        r = run("blowout_gate.py", cp)
        self.assertEqual(r.returncode, 2)
        self.assertIn("BLOWOUT FAIL", r.stderr)

    def test_prefilter_invalid_inputs_exit_1(self):
        tp = save(self.tmp / "t.png", textured())
        self.assertEqual(run("prefilter_gate.py", tp, self.tmp / "missing.png").returncode, 1)
        self.assertEqual(run("prefilter_gate.py", tp, tp, "--crop", "1,2,3").returncode, 1)


class BlowoutThresholds(Base):
    def _img(self, n_clipped: int, value: int = 255) -> Path:
        a = np.full((100, 100, 3), 120, np.uint8)
        a.reshape(-1, 3)[:n_clipped] = value
        p = self.tmp / f"b{n_clipped}_{value}.png"
        Image.fromarray(a, "RGB").save(p)
        return p

    def test_default_share_is_point_zero_five_percent_inclusive(self):
        self.assertEqual((blowout.DEFAULT_THRESHOLD, blowout.DEFAULT_MAX_SHARE), (250, 0.0005))
        self.assertTrue(blowout.gate(self._img(5))["ok"])          # 5/10000 = 0.0005 -> pass (<=)
        self.assertFalse(blowout.gate(self._img(6))["ok"])         # 0.0006 -> fail
        self.assertEqual(run("blowout_gate.py", self._img(5)).returncode, 0)
        self.assertEqual(run("blowout_gate.py", self._img(6)).returncode, 2)

    def test_threshold_is_inclusive_on_every_channel(self):
        self.assertFalse(blowout.gate(self._img(50, 250))["ok"])
        self.assertTrue(blowout.gate(self._img(50, 249))["ok"])
        a = np.full((10, 10, 3), 120, np.uint8)
        a[:5, :, :2] = 255                       # two channels clipped, blue not
        p = self.tmp / "rg.png"
        Image.fromarray(a, "RGB").save(p)
        self.assertEqual(blowout.gate(p)["clipped_pixels"], 0)

    def test_mask_excludes_and_parameter_validation(self):
        img = self._img(100)
        m = np.zeros((100, 100), np.uint8)
        m[0, :] = 255
        mp = self.tmp / "m.png"
        Image.fromarray(m, "L").save(mp)
        res = blowout.gate(img, mask_path=mp)
        self.assertEqual((res["clipped_pixels"], res["evaluated_pixels"], res["ok"]), (0, 9900, True))
        Image.fromarray(np.full((100, 100), 255, np.uint8), "L").save(mp)
        res = blowout.gate(img, mask_path=mp)
        self.assertEqual((res["evaluated_pixels"], res["clipped_white_share"], res["mean_luma"]), (0, 0.0, 0.0))
        for kw in ({"threshold": 256}, {"threshold": -1}, {"max_share": 1.5}, {"max_share": -0.1}):
            with self.assertRaises(ValueError):
                blowout.gate(img, **kw)
        blowout.gate(img, threshold=0, max_share=1.0)
        blowout.gate(img, threshold=255, max_share=0.0)
        self.assertEqual(run("blowout_gate.py", img, "--threshold", "300").returncode, 1)

    def test_preview_written_on_request(self):
        res = blowout.gate(self._img(6), out_dir=self.tmp / "prev")
        self.assertTrue(Path(res["preview"]).is_file())


class KfR1_A11_LockedInputsAndWaivers(Base):
    def test_waiver_never_exits_zero_even_on_a_perfect_run(self):
        rd = RunDir(self.tmp).honest_done()
        self.assertEqual(rd.done()[0], 0)
        rd.wj("WAIVER.json", {"reason": "owner said ship it", "scope": "audio"})
        code, rep = rd.done()
        self.assertEqual(code, 3)
        self.assertFalse(rep["ok"])
        self.assertEqual(rep["waiver"]["reason"], "owner said ship it")
        self.assertEqual(json.loads((rd.d / "VERIFY.json").read_text())["exit_code"], 3)

    def test_overwritten_locked_target_is_a_hash_mismatch_exit_5(self):
        rd = RunDir(self.tmp).honest_done()
        save(rd.d / "target.png", filmic(seed=99))          # someone re-rendered the locked target
        code, rep = rd.done()
        self.assertEqual(code, 5)
        self.assertIn("TARGET_SHA256_MISMATCH", rep["failed"])
        code, rep = rd.pre()
        self.assertEqual(code, 5)
        self.assertFalse((rd.d / "GENERATE_TICKET.json").exists())

    def test_mismatch_outranks_missing_outranks_failed(self):
        rd = RunDir(self.tmp).honest_done()
        save(rd.d / "target.png", filmic(seed=99))
        (rd.d / "WATCH.md").unlink()
        rd.w("AUDIO.md", "placeholder synth")
        self.assertEqual(rd.done()[0], 5)
        rd.wj("TARGET.json", {"path": "target.png", "sha256": sha(rd.d / "target.png")})
        self.assertEqual(rd.done()[0], 4)
        rd.w("WATCH.md", "0:01 ok")
        self.assertEqual(rd.done()[0], 6)

    def test_skill_preflight_waiver_is_recorded_not_silent(self):
        r = run("skill_preflight.py", "--domain", "blender", "--receipts", self.tmp / "none.jsonl",
                "--lib-root", self.tmp, "--waive", "owner: legacy scene")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(json.loads(r.stdout), {"domain": "blender", "result": "waived", "waiver": "owner: legacy scene"})

    def test_skill_preflight_blocks_gated_domains_without_matching_receipt(self):
        lib = self.tmp / "lib" / "blender-mod"
        lib.mkdir(parents=True)
        (lib / "skill.contract.json").write_text(json.dumps({"id": "blender.core", "status": "x", "content_sha256": "y"}))
        (lib / "SKILL.md").write_text("real module")
        good = preflight.module_sha(lib)
        rec = self.tmp / "r.jsonl"
        for dom in sorted(preflight.GATED):
            self.assertEqual(preflight.check(dom, [], self.tmp / "lib")[0], 4, dom)
        self.assertEqual(preflight.GATED, {"blender", "threejs", "godot", "video", "generative-video", "veo", "fframes"})
        self.assertEqual(preflight.check("still", [], self.tmp / "lib"), (0, {"result": "not_gated", "domain": "still"}))
        rows = [{"task_id": "t1", "domain": "godot", "skills": [{"id": "blender.core", "content_sha256": good}]},
                {"task_id": "t2", "domain": "blender", "skills": []},
                {"task_id": "t3", "domain": "blender", "skills": [{"id": "blender.core", "content_sha256": "0" * 64}]}]
        self.assertEqual(preflight.check("blender", rows, self.tmp / "lib")[0], 4)
        rows.append({"task_id": "t4", "domain": "blender", "skills": [{"id": "blender.core", "content_sha256": good},
                                                                     {"id": "ghost", "content_sha256": good}]})
        self.assertEqual(preflight.check("blender", rows, self.tmp / "lib")[0], 4)
        rows.append({"task_id": "t5", "domain": "blender", "skills": [{"id": "blender.core", "content_sha256": good}]})
        self.assertEqual(preflight.check("blender", rows, self.tmp / "lib"), (0, {"result": "ok", "domain": "blender", "task_id": "t5"}))
        rec.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
        r = run("skill_preflight.py", "--domain", "blender", "--receipts", rec, "--lib-root", self.tmp / "lib")
        self.assertEqual((r.returncode, json.loads(r.stdout)["task_id"]), (0, "t5"))
        rec.write_text("{bad\n")
        self.assertEqual(run("skill_preflight.py", "--domain", "blender", "--receipts", rec,
                             "--lib-root", self.tmp / "lib").returncode, 2)
        rec.write_text("")
        r = run("skill_preflight.py", "--domain", "blender", "--receipts", rec, "--lib-root", self.tmp / "lib")
        self.assertEqual((r.returncode, json.loads(r.stdout)["result"]), (4, "NO_SKILL_RECEIPT"))

    def test_module_hash_covers_content_but_not_status(self):
        lib = self.tmp / "m"
        (lib / "tests").mkdir(parents=True)
        (lib / "skill.contract.json").write_text(json.dumps({"id": "a", "status": "draft", "content_sha256": "1"}))
        (lib / "impl.py").write_text("x = 1\n")
        h0 = preflight.module_sha(lib)
        (lib / "skill.contract.json").write_text(json.dumps({"content_sha256": "2", "id": "a", "status": "frozen"}))
        (lib / "tests" / "t.py").write_text("ignored")
        self.assertEqual(preflight.module_sha(lib), h0)
        (lib / "impl.py").write_text("x = 2\n")
        self.assertNotEqual(preflight.module_sha(lib), h0)


class TempleGuard_A1_MotionNotStills(Base):
    def _frames(self, name: str, frames: list[np.ndarray]) -> Path:
        d = self.tmp / name
        d.mkdir()
        for i, f in enumerate(frames):
            save(d / f"f{i:03d}.png", f)
        return d

    def test_frozen_clip_rejected(self):
        f = filmic()
        d = self._frames("frozen", [f + 0.1 * i for i in range(6)])
        r = run("cinema_slop_gate.py", "--cand-frames", d)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(json.loads(r.stdout)["reasons"], ["RIGID_SLIDE_OR_FROZEN_MOTION"])

    def test_half_frozen_steps_rejected_even_with_one_big_jump(self):
        f = filmic()
        frames = [f, f, f, f + 40, f + 40]       # mean diff ok (10), but 3 of 4 steps frozen
        r = run("cinema_slop_gate.py", "--cand-frames", self._frames("stutter", frames))
        self.assertIn("RIGID_SLIDE_OR_FROZEN_MOTION", json.loads(r.stdout)["reasons"])

    def test_rigid_slide_subject_static_while_background_moves(self):
        rng = np.random.default_rng(4)
        frames = []
        for i in range(6):
            f = filmic() + rng.normal(0, 6, (144, 256, 3))   # background churn
            f[40:100, 100:160] = 128.0                        # subject frozen solid
            frames.append(f)
        d = self._frames("slide", frames)
        r = run("cinema_slop_gate.py", "--cand-frames", d, "--subject-bbox", "100,40,160,100")
        res = json.loads(r.stdout)
        self.assertEqual(res["reasons"], ["RIGID_SLIDE_OR_FROZEN_MOTION"], res["metrics"])
        self.assertLess(res["metrics"]["temporal_motion"]["subject_to_frame_ratio"], 0.35)
        r2 = run("cinema_slop_gate.py", "--cand-frames", d)
        self.assertEqual(json.loads(r2.stdout)["reasons"], [])

    def test_articulated_motion_passes(self):
        rng = np.random.default_rng(5)
        frames = [filmic() + rng.normal(0, 6, (144, 256, 3)) for _ in range(6)]
        r = run("cinema_slop_gate.py", "--cand-frames", self._frames("live", frames), "--subject-bbox", "100,40,160,100")
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_stills_cannot_stand_in_for_motion(self):
        d = self.tmp / "one"
        d.mkdir()
        save(d / "f0.png", filmic())
        r = run("cinema_slop_gate.py", "--cand-frames", d)
        self.assertEqual(r.returncode, 1)
        self.assertIn("at least 2 frames", r.stderr)
        self.assertEqual(run("cinema_slop_gate.py", "--cand-frames", self.tmp / "nodir").returncode, 1)
        self.assertEqual(run("cinema_slop_gate.py").returncode, 1)
        self.assertEqual(run("cinema_slop_gate.py", "--cand-frames", d, "--subject-bbox", "5,5,1,1").returncode, 1)


class CinemaThresholdPins(Base):
    """Boundary probes on evaluate() so loosened defaults (x2 / /2) or flipped comparisons are caught."""

    def _pair(self, tgt: np.ndarray, cand: np.ndarray, **kw) -> dict:
        return cinema.evaluate(target_path=save(self.tmp / "t.png", tgt), candidate_path=save(self.tmp / "c.png", cand), **kw)

    def test_saturation_floor_band(self):
        grey = np.full((100, 100, 3), 128.0, np.float32)
        def with_sat(n_rows: int) -> np.ndarray:
            a = grey.copy()
            a[:n_rows] = (230, 40, 40)
            return a
        self.assertNotIn("AI_HDR_OVERSATURATION", self._pair(grey, with_sat(13))["reasons"])   # 0.13 <= 0.14
        self.assertIn("AI_HDR_OVERSATURATION", self._pair(grey, with_sat(15))["reasons"])      # 0.15 > 0.14
        m = self._pair(grey, with_sat(15))["metrics"]["chroma"]
        self.assertEqual(m["high_sat_limit"], 0.14)

    def test_saturation_scales_with_target(self):
        def with_sat(n: int) -> np.ndarray:
            a = np.full((100, 100, 3), 128.0, np.float32)
            a[:n] = (40, 40, 230)
            return a
        res = self._pair(with_sat(20), with_sat(38))     # limit = 0.2*1.85+0.04 = 0.41
        self.assertNotIn("AI_HDR_OVERSATURATION", res["reasons"])
        self.assertEqual(res["metrics"]["chroma"]["high_sat_limit"], 0.41)
        self.assertIn("AI_HDR_OVERSATURATION", self._pair(with_sat(20), with_sat(43))["reasons"])

    def test_neon_margin(self):
        grey = np.full((100, 100, 3), 128.0, np.float32)
        def neon(n: int) -> np.ndarray:
            a = grey.copy()
            a[:n] = (252, 140, 110)      # clipped red, low blue, sat < .72 so only neon counts
            return a
        self.assertEqual(self._pair(grey, neon(7))["reasons"], [])     # 0.07 <= 0.08
        self.assertEqual(self._pair(grey, neon(10))["reasons"], ["AI_HDR_OVERSATURATION"])
        self.assertEqual(self._pair(grey, neon(10))["metrics"]["chroma"]["neon_clip_limit"], 0.08)
        hsv = cinema._hsv_metrics(neon(10))
        self.assertEqual((hsv["neon_clip_share"], hsv["high_sat_share"]), (0.1, 0.0))
        dim = grey.copy()
        dim[:30] = (247, 100, 100)
        self.assertEqual(cinema._hsv_metrics(dim)["neon_clip_share"], 0.0)
        hi_floor = grey.copy()
        hi_floor[:30] = (252, 116, 116)
        self.assertEqual(cinema._hsv_metrics(hi_floor)["neon_clip_share"], 0.0)

    def test_high_sat_requires_bright_and_saturated(self):
        a = np.full((10, 10, 3), 128.0, np.float32)
        a[:5] = (80, 10, 10)            # saturated but dark (cmax .31 < .35)
        self.assertEqual(cinema._hsv_metrics(a)["high_sat_share"], 0.0)
        a[:5] = (200, 80, 80)           # bright, sat 0.6 < 0.72
        self.assertEqual(cinema._hsv_metrics(a)["high_sat_share"], 0.0)
        a[:5] = (200, 50, 50)           # sat .75
        self.assertEqual(cinema._hsv_metrics(a)["high_sat_share"], 0.5)

    def test_background_sharpness_ratio_and_absolute_floor(self):
        rng = np.random.default_rng(1)
        soft = np.full((100, 100, 3), 128.0, np.float32)
        noisy = soft + rng.normal(0, 30, soft.shape)
        res = self._pair(soft, noisy)
        self.assertIn("FLAT_TACKSHARP_POSTCARD", res["reasons"])
        self.assertEqual(res["metrics"]["background_sharpness"]["max_ratio"], 2.25)
        faint = soft + rng.normal(0, 3, soft.shape)        # ratio huge but c_bg < 6 -> allowed
        self.assertNotIn("FLAT_TACKSHARP_POSTCARD", self._pair(soft, faint)["reasons"])
        tgt = soft + rng.normal(0, 14, soft.shape)
        self.assertNotIn("FLAT_TACKSHARP_POSTCARD", self._pair(tgt, soft + rng.normal(0, 26, soft.shape))["reasons"])
        self.assertIn("FLAT_TACKSHARP_POSTCARD", self._pair(tgt, soft + rng.normal(0, 40, soft.shape))["reasons"])

    def test_mask_delta_and_leak_boundaries(self):
        p = np.full((100, 100, 3), 100.0, np.float32)
        pp = save(self.tmp / "p.png", p)
        m = np.zeros((100, 100), np.uint8)
        m[:50] = 255
        mp = self.tmp / "m.png"
        Image.fromarray(m, "L").save(mp)
        def ev(inside: float, outside: float) -> list[str]:
            c = p.copy()
            c[:50] += inside
            c[50:] += outside
            return cinema.evaluate(parent_path=pp, candidate_path=save(self.tmp / "c.png", c), mask_path=mp)["reasons"]
        self.assertEqual(ev(3, 0), [])
        self.assertEqual(ev(2, 0), ["VARIANT_TOO_WEAK_IN_MASK"])
        self.assertEqual(ev(10, 2), [])                       # leak floor is 2.0
        self.assertEqual(ev(10, 5), [])                       # 5 <= 10*0.55
        self.assertEqual(ev(10, 6), ["VARIANT_MASK_LEAKAGE"])
        self.assertEqual(ev(4, 3), ["VARIANT_MASK_LEAKAGE"])  # 3 > max(2, 2.2)
        m2 = np.zeros((50, 50), np.uint8)                      # lower-res mask gets resized, not rejected
        m2[:25] = 255
        Image.fromarray(m2, "L").save(mp)
        self.assertEqual(ev(10, 0), [])

    def test_frame_diff_floor(self):
        d = self.tmp / "fr"
        d.mkdir()
        base = np.full((64, 64, 3), 100.0, np.float32)
        for i in range(4):
            save(d / f"{i}.png", base + i * 1.0)       # diff 1.0 < 1.2
        self.assertEqual(cinema.evaluate(cand_frames_dir=d)["reasons"], ["RIGID_SLIDE_OR_FROZEN_MOTION"])
        for i in range(4):
            save(d / f"{i}.png", base + i * 2.0)
        res = cinema.evaluate(cand_frames_dir=d)
        self.assertEqual((res["reasons"], res["ok"], res["allow_paid_critic"]), ([], True, True))
        self.assertEqual(res["metrics"]["temporal_motion"]["near_frozen_steps"], 0)

    def test_subject_ratio_boundary(self):
        d = self.tmp / "sr"
        d.mkdir()
        base = np.full((40, 100, 3), 100.0, np.float32)
        # Whole-frame step 10; subject (left 20 cols) step s -> ratio s/10 (frame mean is dominated by bg).
        def frames(s: float):
            for i in range(4):
                f = base + 10.0 * i
                f[:, :20] = 100.0 + s * i
                save(d / f"{i}.png", f)
            return cinema.evaluate(cand_frames_dir=d, subject_bbox=(0, 0, 20, 40))
        hi = frames(4.0)
        self.assertEqual(hi["reasons"], [], hi["metrics"])
        lo = frames(2.0)
        self.assertEqual(lo["reasons"], ["RIGID_SLIDE_OR_FROZEN_MOTION"], lo["metrics"])

    def test_bbox_parser(self):
        self.assertIsNone(cinema._parse_bbox(None))
        self.assertEqual(cinema._parse_bbox("1, 2, 3, 4"), (1, 2, 3, 4))
        for bad in ("1,2,3", "3,0,1,5", "0,5,4,5", "0,0,0,1"):
            with self.assertRaises(ValueError):
                cinema._parse_bbox(bad)

    def test_receipt_hashes_inputs_and_out_file(self):
        tp, cp = save(self.tmp / "t.png", filmic()), save(self.tmp / "c.png", filmic(seed=3))
        out = self.tmp / "o" / "r.json"
        r = run("cinema_slop_gate.py", "--target", tp, "--candidate", cp, "--out", out)
        res = json.loads(out.read_text())
        self.assertEqual(res, json.loads(r.stdout))
        self.assertEqual((res["inputs"]["target_sha256"], res["inputs"]["candidate_sha256"]), (sha(tp), sha(cp)))

    def test_working_size_never_upsamples(self):
        a = np.zeros((100, 200, 3), np.float32)
        b = np.zeros((50, 80, 3), np.float32)
        x, y = cinema._match_working_size(a, b)
        self.assertEqual((x.shape, y.shape), ((50, 80, 3), (50, 80, 3)))
        big = np.zeros((40, 2000, 3), np.float32)
        x, y = cinema._match_working_size(big, big.copy())
        self.assertEqual(x.shape, (40, 1024, 3))


class PaidSpend_TicketAndBudget(Base):
    def _ready(self, cap: float = 5.0, spent: float = 0.0) -> RunDir:
        rd = RunDir(self.tmp, cap=cap).honest_pre()
        self.assertEqual(rd.pre(0.1)[0], 0)
        b = json.loads((rd.d / "BUDGET.json").read_text())
        b["spent_usd"] = spent
        rd.wj("BUDGET.json", b)
        return rd

    def veo(self, rd: RunDir, *extra: str, ticket: Path | None = None) -> subprocess.CompletedProcess:
        return run("veo_runner.py", "--run-dir", rd.d, "--ticket", ticket or rd.d / "GENERATE_TICKET.json",
                   "--name", "s01", "--mode", "t2v", "--prompt", "a heron lifts off", "--out", rd.d / "s01.mp4",
                   "--dry-run", *extra)

    def test_no_ticket_flag_is_a_usage_error(self):
        rd = self._ready()
        r = run("veo_runner.py", "--run-dir", rd.d, "--name", "s", "--mode", "t2v", "--prompt", "p",
                "--out", rd.d / "o.mp4", "--dry-run")
        self.assertEqual(r.returncode, 2)
        self.assertIn("--ticket", r.stderr)

    def test_missing_ticket_file_or_run_state_exit_4(self):
        rd = self._ready()
        r = self.veo(rd, ticket=rd.d / "forged.json")
        self.assertEqual(r.returncode, 4)
        self.assertEqual(json.loads(r.stderr)["code"], "MISSING_OR_INVALID_TICKET")
        (rd.d / "BUDGET.json").unlink()
        self.assertEqual(self.veo(rd).returncode, 4)

    def test_nonce_mismatch_exit_4(self):
        rd = self._ready()
        t = json.loads((rd.d / "GENERATE_TICKET.json").read_text())
        t["nonce"] = "0" * 24
        rd.wj("forged.json", t)
        r = self.veo(rd, ticket=rd.d / "forged.json")
        self.assertEqual(r.returncode, 4)
        self.assertIn("nonce mismatch", r.stderr)

    def test_over_cap_exit_6_and_at_cap_allowed(self):
        # fast, with audio: 0.15 $/s * 6 s = 0.90
        self.assertEqual(veo_runner.estimate_cost_usd("veo-3.1-fast-generate-001", 6, True), 0.9)
        rd = self._ready(cap=5.0, spent=4.1)
        r = self.veo(rd)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["est_usd"], 0.9)
        b = json.loads((rd.d / "BUDGET.json").read_text())
        b["spent_usd"] = 4.11
        rd.wj("BUDGET.json", b)
        r = self.veo(rd)
        self.assertEqual(r.returncode, 6)
        self.assertEqual(json.loads(r.stderr)["code"], "BUDGET_EXCEEDED")

    def test_zero_or_negative_cap_refuses(self):
        rd = self._ready()
        for cap in (0.0, -3.0):
            b = json.loads((rd.d / "BUDGET.json").read_text())
            b["budget_cap_usd"] = cap
            rd.wj("BUDGET.json", b)
            self.assertEqual(self.veo(rd).returncode, 6, cap)
            with self.assertRaises(RuntimeError):
                veo_runner.validate_ticket_and_budget(rd.d, rd.d / "GENERATE_TICKET.json", 0.0)

    def test_cost_table_pins(self):
        self.assertEqual(veo_runner.MODEL_RATES_USD_PER_SEC, {
            "veo-3.1-lite-generate-001": (0.05, 0.03),
            "veo-3.1-fast-generate-001": (0.15, 0.10),
            "veo-3.1-generate-001": (0.40, 0.20)})
        self.assertEqual(veo_runner.estimate_cost_usd("veo-3.1-generate-001", 8, False), 1.6)
        self.assertEqual(veo_runner.estimate_cost_usd("unknown", 8, True), 3.2)   # unknown model priced at the top rate

    def test_pre_generate_budget_gate_matches_runner(self):
        rd = self._ready(cap=5.0, spent=4.0)
        code, rep = rd.pre(1.0)
        self.assertEqual(code, 0)
        code, rep = rd.pre(1.01)
        self.assertEqual(code, 6)
        self.assertIn("BUDGET_EXCEEDED:5.01>5.00", rep["failed"])
        for bad in ({"budget_cap_usd": 0}, {}):
            rd.wj("BUDGET.json", bad)
            self.assertIn("BUDGET_CAP_INVALID", rd.pre(0.0)[1]["failed"])
        rd.w("BUDGET.json", "{")
        self.assertIn("BUDGET_JSON_INVALID", rd.pre(0.0)[1]["failed"])
        (rd.d / "BUDGET.json").unlink()
        code, rep = rd.pre(0.0)
        self.assertEqual(code, 4)
        self.assertIn("BUDGET.json", rep["missing"])

    def test_done_rechecks_budget_after_spend(self):
        rd = RunDir(self.tmp, cap=2.0).honest_done()
        b = json.loads((rd.d / "BUDGET.json").read_text())
        b["spent_usd"] = 2.5
        rd.wj("BUDGET.json", b)
        code, rep = rd.done()
        self.assertEqual(code, 6)
        self.assertEqual((rep["spent_usd"], rep["budget_cap_usd"]), (2.5, 2.0))

    def test_live_call_records_spend_and_receipt(self):
        rd = self._ready(cap=5.0, spent=1.0)
        calls = []
        def fake_http(url, project, body):
            calls.append(url.rsplit(":", 1)[1])
            if url.endswith(":predictLongRunning"):
                return {"name": "ops/1"}
            return {"done": len(calls) >= 3, "response": {"videos": [{"gcsUri": "gs://b/s01.mp4"}]}}
        with mock.patch.object(veo_runner, "_http_json", fake_http), \
             mock.patch.object(veo_runner.time, "sleep", lambda s: None), \
             mock.patch.object(veo_runner.subprocess, "check_call") as cp:
            code = veo_runner.main(["--run-dir", str(rd.d), "--ticket", str(rd.d / "GENERATE_TICKET.json"),
                                    "--name", "s01", "--mode", "t2v", "--prompt", "p", "--duration", "8",
                                    "--no-audio", "--out", str(rd.d / "clips" / "s01.mp4")])
        self.assertEqual(code, 0)
        self.assertEqual(calls, ["predictLongRunning", "fetchPredictOperation", "fetchPredictOperation"])
        cp.assert_called_once_with(["gcloud", "storage", "cp", "gs://b/s01.mp4", str(rd.d / "clips" / "s01.mp4")])
        b = json.loads((rd.d / "BUDGET.json").read_text())
        self.assertEqual(b["spent_usd"], 1.8)                           # 0.10 $/s * 8 s, no audio
        self.assertEqual(len(b["calls"]), 1)
        self.assertEqual((b["calls"][0]["est_usd"], b["calls"][0]["generate_audio"]), (0.8, False))
        rec = [json.loads(l) for l in (rd.d / "VEO_RECEIPTS.jsonl").read_text().splitlines()]
        self.assertEqual([r["gcs_uri"] for r in rec], ["gs://b/s01.mp4"])

    def test_live_call_without_video_spends_nothing(self):
        rd = self._ready(cap=5.0, spent=1.0)
        with mock.patch.object(veo_runner, "_http_json",
                               lambda u, p, b: {"name": "o"} if "predictLong" in u else {"done": True, "response": {}}), \
             mock.patch.object(veo_runner.time, "sleep", lambda s: None):
            code = veo_runner.main(["--run-dir", str(rd.d), "--ticket", str(rd.d / "GENERATE_TICKET.json"),
                                    "--name", "s", "--mode", "t2v", "--prompt", "p", "--out", str(rd.d / "o.mp4")])
        self.assertEqual(code, 6)
        self.assertEqual(json.loads((rd.d / "BUDGET.json").read_text())["spent_usd"], 1.0)

    def test_live_call_times_out(self):
        rd = self._ready()
        clock = iter([0.0, 0.0, 1e9])
        with mock.patch.object(veo_runner, "_http_json", lambda u, p, b: {"name": "o", "done": False}), \
             mock.patch.object(veo_runner.time, "sleep", lambda s: None), \
             mock.patch.object(veo_runner.time, "monotonic", lambda: next(clock)):
            with self.assertRaises(TimeoutError):
                veo_runner.main(["--run-dir", str(rd.d), "--ticket", str(rd.d / "GENERATE_TICKET.json"),
                                 "--name", "s", "--mode", "t2v", "--prompt", "p", "--out", str(rd.d / "o.mp4")])

    def test_payload_contract(self):
        img = save(self.tmp / "i.png", filmic(32, 32))
        p = veo_runner.build_payload("first-last", " p ", 6, "720p", "16:9", False, "gs://x/", negative_prompt=" n ",
                                     image_path=img, last_frame_path=img, seed=7)
        inst, par = p["instances"][0], p["parameters"]
        self.assertEqual((inst["prompt"], inst["negativePrompt"]), ("p", "n"))
        self.assertEqual(set(inst), {"prompt", "negativePrompt", "image", "lastFrame"})
        self.assertEqual(par, {"aspectRatio": "16:9", "durationSeconds": 6, "sampleCount": 1, "generateAudio": False,
                               "resolution": "720p", "storageUri": "gs://x/", "personGeneration": "allow_adult", "seed": 7})
        r2v = veo_runner.build_payload("r2v", "p", 8, "1080p", "9:16", True, "gs://x/", ref_images=[img, img, img])
        self.assertEqual(len(r2v["instances"][0]["referenceImages"]), 3)
        self.assertNotIn("seed", r2v["parameters"])
        self.assertNotIn("negativePrompt", r2v["instances"][0])
        bad = [dict(mode="v2v"), dict(duration_s=5), dict(resolution="480p"),
               dict(mode="i2v"), dict(mode="first-last", image_path=img),
               dict(mode="first-last", image_path=img, last_frame_path=img, ref_images=[img]),
               dict(mode="first-last", image_path=img, last_frame_path=img, duration_s=4),
               dict(mode="r2v", duration_s=8), dict(mode="r2v", duration_s=8, ref_images=[img] * 4),
               dict(mode="r2v", duration_s=8, ref_images=[img], last_frame_path=img),
               dict(mode="r2v", duration_s=6, ref_images=[img])]
        for kw in bad:
            args = dict(mode="t2v", prompt="p", duration_s=6, resolution="720p", aspect_ratio="16:9",
                        generate_audio=True, storage_uri="gs://x/")
            args.update(kw)
            with self.assertRaises(ValueError, msg=kw):
                veo_runner.build_payload(**args)
        for ok in (dict(mode="first-last", image_path=img, last_frame_path=img, duration_s=8),
                   dict(mode="i2v", image_path=img, duration_s=4), dict(mode="t2v", resolution="4k")):
            args = dict(mode="t2v", prompt="p", duration_s=6, resolution="720p", aspect_ratio="16:9",
                        generate_audio=True, storage_uri="gs://x/")
            args.update(ok)
            veo_runner.build_payload(**args)
        with self.assertRaises(FileNotFoundError):
            veo_runner._encode_image(self.tmp / "nope.png")
        self.assertEqual(veo_runner._encode_image(img)["mimeType"], "image/png")
        txt = self.tmp / "x.txt"
        txt.write_text("not an image")
        self.assertEqual(veo_runner._encode_image(txt)["mimeType"], "image/png")
        jpg = self.tmp / "x.jpg"
        Image.fromarray(np.zeros((4, 4, 3), np.uint8)).save(jpg)
        self.assertEqual(veo_runner._encode_image(jpg)["mimeType"], "image/jpeg")

    def test_invalid_payload_exit_1_after_ticket_check(self):
        rd = self._ready()
        r = self.veo(rd, "--duration", "5")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(json.loads(r.stderr)["code"], "INVALID_PAYLOAD")

    def test_dry_run_redacts_image_bytes(self):
        rd = self._ready()
        img = save(self.tmp / "i.png", filmic(32, 32))
        r = run("veo_runner.py", "--run-dir", rd.d, "--ticket", rd.d / "GENERATE_TICKET.json", "--name", "s",
                "--mode", "first-last", "--image", img, "--last-frame", img, "--prompt", "@" + str(rd.d / "RUBRIC.md"),
                "--out", rd.d / "o.mp4", "--dry-run")
        out = json.loads(r.stdout)
        inst = out["payload"]["instances"][0]
        self.assertEqual((inst["image"]["bytesBase64Encoded"], inst["lastFrame"]["bytesBase64Encoded"]), ("<base64>",) * 2)
        self.assertTrue(inst["prompt"].startswith("Rubric calibrated"))
        r2 = run("veo_runner.py", "--run-dir", rd.d, "--ticket", rd.d / "GENERATE_TICKET.json", "--name", "s",
                 "--mode", "r2v", "--ref-image", img, "--duration", "8", "--prompt", "p", "--out", rd.d / "o.mp4", "--dry-run")
        self.assertEqual(json.loads(r2.stdout)["payload"]["instances"][0]["referenceImages"][0]["image"]["bytesBase64Encoded"], "<base64>")


class L04_ExamplesFirst(Base):
    def test_pre_generate_without_examples_log_issues_no_ticket(self):
        rd = RunDir(self.tmp).honest_pre()
        (rd.d / "EXAMPLES_LOG.md").unlink()
        code, rep = rd.pre()
        self.assertEqual(code, 4)
        self.assertIn("EXAMPLES_LOG.md", rep["missing"])
        self.assertFalse((rd.d / "GENERATE_TICKET.json").exists())
        self.assertEqual(json.loads((rd.d / "VERIFY.json").read_text())["exit_code"], 4)

    def test_examples_log_stub_counts_as_missing(self):
        rd = RunDir(self.tmp).honest_pre()
        rd.w("EXAMPLES_LOG.md", "https://x.y  " + " " * 50 + "\n")   # < 40 chars once stripped
        self.assertIn("EXAMPLES_LOG.md", rd.pre()[1]["missing"])
        rd.w("EXAMPLES_LOG.md", "https://a.example/" + "x" * 22)       # exactly 40 chars
        self.assertEqual(rd.pre()[0], 0)

    def test_examples_log_without_primary_sources_fails(self):
        rd = RunDir(self.tmp).honest_pre()
        rd.w("EXAMPLES_LOG.md", "I remember the Veo API takes a prompt and a duration, should be fine.\n")
        code, rep = rd.pre()
        self.assertEqual(code, 6)
        self.assertIn("EXAMPLES_LOG_NO_PRIMARY_SOURCES", rep["failed"])
        self.assertFalse((rd.d / "GENERATE_TICKET.json").exists())
        for src in ("see github.com/google/veo-samples", "notebook veo_first_last.ipynb studied",
                    "per references/domains/generative-video.md", "launch-videos/heron shot list"):
            rd.w("EXAMPLES_LOG.md", f"Studied primary example before writing code: {src}\n")
            self.assertEqual(rd.pre()[0], 0, src)

    def test_rubric_required_and_stub_rejected(self):
        rd = RunDir(self.tmp).honest_pre()
        rd.w("RUBRIC.md", "TBD")
        self.assertIn("RUBRIC.md", rd.pre()[1]["missing"])
        (rd.d / "RUBRIC.md").unlink()
        code, rep = rd.pre()
        self.assertEqual(code, 4)
        self.assertIn("RUBRIC.md", rep["missing"])

    def test_examples_gate_applies_to_all_video_domains_only(self):
        for dom in ("video", "fframes", "generative-video"):
            rd = RunDir(self.tmp / dom, domain=dom).honest_pre()
            (rd.d / "EXAMPLES_LOG.md").unlink()
            self.assertIn("EXAMPLES_LOG.md", rd.pre()[1]["missing"], dom)
        for dom in ("still", "web", "3d", "game"):
            rd = RunDir(self.tmp / dom, domain=dom).honest_pre()
            (rd.d / "EXAMPLES_LOG.md").unlink()
            (rd.d / "RUBRIC.md").unlink()
            self.assertEqual(rd.pre()[0], 0, dom)

    def test_pre_generate_does_not_require_judges(self):
        rd = RunDir(self.tmp).honest_pre()
        code, rep = rd.pre()
        self.assertEqual(code, 0)
        self.assertNotIn("verified_swapped_blind_judge_manifest", rep["missing"])


class SkillContract(unittest.TestCase):
    """The skill docs must keep pointing agents at the gates (a doc edit can silently disable a gate)."""

    def test_skill_md_routes_through_every_gate(self):
        txt = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
        for needle in ("verify_run.py pre-generate", "verify_run.py done", "veo_runner.py --run-dir",
                       "--ticket", "cinema_slop_gate.py", "prefilter_gate.py", "blowout_gate.py",
                       "EXAMPLES_LOG.md", "RUBRIC.md", "BUDGET.json"):
            self.assertIn(needle, txt, needle)
        # the done-gate sentence must still tie a non-zero exit to BLOCKED (wording-agnostic)
        self.assertTrue(any("non-zero" in ln and "BLOCKED" in ln for ln in txt.splitlines()))

    def test_generative_video_pack_keeps_examples_first_and_ticket(self):
        txt = (SKILL_ROOT / "references" / "domains" / "generative-video.md").read_text(encoding="utf-8")
        for needle in ("EXAMPLES_LOG.md", "verify_run.py pre-generate", "veo_runner.py", "cinema_slop_gate.py"):
            self.assertIn(needle, txt, needle)

    def test_gates_registry_lists_every_gate_with_its_test(self):
        g = json.loads((HERE / "gates.json").read_text())
        self.assertEqual(g["exit_codes"], {"pass": 0, "invalid_input": 1, "reject": 2, "waived": 3,
                                           "missing_receipt": 4, "receipt_mismatch": 5, "gate_failed": 6})
        ids = {x["id"]: x for x in g["gates"]}
        self.assertEqual(set(ids), {"prefilter", "blowout", "cinema_slop", "verify_run", "veo_runner", "skill_preflight"})
        for x in ids.values():
            self.assertTrue((HERE / x["script"]).is_file(), x)
            self.assertTrue((HERE / x["test"]).is_file(), x)

    def test_gates_registry_routes_every_domain_to_its_gates(self):
        """Dropping a domain from a gate's route silently stops agents running that gate in that domain."""
        routes = {x["id"]: x["domains"] for x in json.loads((HERE / "gates.json").read_text())["gates"]}
        core = ["still", "web", "3d", "game", "video", "generative-video"]
        # Every run domain is scored by the image gates and closed by verify_run done.
        for gid in ("prefilter", "blowout", "verify_run"):
            self.assertEqual(routes[gid], core, gid)
        # Motion-capable domains plus the hero still go through the cinema-slop gate.
        self.assertEqual(routes["cinema_slop"], ["video", "generative-video", "still"])
        # Paid spend happens only in generative-video.
        self.assertEqual(routes["veo_runner"], ["generative-video"])
        # The registry and the preflight code must gate exactly the same domains: each listed domain is
        # blocked without a skill receipt and an unlisted one is not.
        with tempfile.TemporaryDirectory() as td:
            for dom in routes["skill_preflight"]:
                r = run("skill_preflight.py", "--domain", dom, "--receipts", Path(td) / "none.jsonl",
                        "--lib-root", td)
                self.assertEqual((r.returncode, json.loads(r.stdout)["result"]), (4, "NO_SKILL_RECEIPT"), dom)
            r = run("skill_preflight.py", "--domain", "web", "--receipts", Path(td) / "none.jsonl", "--lib-root", td)
            self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual(sorted(routes["skill_preflight"]),
                         ["blender", "fframes", "generative-video", "godot", "threejs", "veo", "video"])

    def test_generative_video_spend_order_is_intact(self):
        """The spend-order hard gate: lock target, examples and rubric; pass stills through both image gates;
        only then pre-generate. Each step must stay in the block, in this order."""
        txt = (SKILL_ROOT / "references" / "domains" / "generative-video.md").read_text(encoding="utf-8")
        start = txt.index("**Spend order (hard gate):**")
        nxt = txt.find("\n2. ", start)
        block = txt[start:nxt if nxt != -1 else len(txt)]
        order = ["TARGET.json", "EXAMPLES_LOG.md", "RUBRIC.md",  # lock
                 "prefilter_gate.py", "cinema_slop_gate.py", "tie/tie",  # image gates
                 "verify_run.py pre-generate", "GENERATE_TICKET.json", "budget_cap_usd"]  # then spend
        pos = []
        for n in order:
            self.assertIn(n, block, f"spend-order block lost {n!r}")
            pos.append(block.index(n))
        lock, gates, spend = pos[0:3], pos[3:6], pos[6:9]
        self.assertLess(max(lock), min(gates), "lock must precede the image gates")
        self.assertLess(max(gates), min(spend), "image gates must precede pre-generate")


class CleanImport(unittest.TestCase):
    """Importing a gate by file path from a clean interpreter (no scripts/ on sys.path, foreign cwd) must
    work: prefilter_gate imports its sibling blowout_gate through its own sys.path guard."""

    def test_prefilter_loads_by_path_without_scripts_on_sys_path(self):
        code = ("import importlib.util, sys; p = sys.argv[1]; "
                "s = importlib.util.spec_from_file_location('pg_clean', p); m = importlib.util.module_from_spec(s); "
                "s.loader.exec_module(m); print(m.blowout_gate.__name__)")
        with tempfile.TemporaryDirectory() as td:
            r = subprocess.run([sys.executable, "-I", "-c", code, str(HERE / "prefilter_gate.py")],
                               capture_output=True, text=True, cwd=td)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "blowout_gate"), r.stderr)


if __name__ == "__main__":
    unittest.main()

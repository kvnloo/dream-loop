#!/usr/bin/env python3
"""Boundary tests for the run gates: verify_run.py, veo_runner.py, blowout_gate.py, skill_preflight.py.

Every test drives real behaviour (CLI exit codes, stdout/stderr JSON, files written, payloads, estimates) just
inside and just outside each threshold. veo_runner network paths are exercised with in-process fakes only.
"""
from __future__ import annotations

import base64
import contextlib
import hashlib
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from datetime import datetime
from pathlib import Path
from unittest import mock

from PIL import Image

HERE = Path(__file__).resolve().parent


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"_rgb_{name}", HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


VR = _load("verify_run")
VEO = _load("veo_runner")
BLOW = _load("blowout_gate")


def call(mod, argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            rc = mod.main([str(a) for a in argv])
        except SystemExit as e:  # argparse
            rc = e.code
    return rc, out.getvalue(), err.getvalue()


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


GOOD_EX = "# Examples\n- https://github.com/example/repo/blob/main/x.ipynb\n"
GOOD_RUBRIC = "# Rubric\n- anchor scores 9/10; stills must reach >=8/10 before Veo.\n"


class Base(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.root = Path(self._t.name)
        self.addCleanup(self._t.cleanup)


# ----------------------------------------------------------------------------------------------- verify_run
class VR_Base(Base):
    def setUp(self):
        super().setUp()
        self.d = self.root / ".dream-loop"

    def seed(self, domain="generative-video", cap=100.0):
        rc, out, err = call(VR, ["init", "--run-dir", self.d, "--domain", domain, "--budget-cap-usd", cap])
        self.assertEqual(rc, 0, err)
        self.target = self.root / "target.png"
        self.target.write_bytes(b"target-bytes")
        self.wj("TARGET.json", {"path": str(self.target), "sha256": sha(b"target-bytes")})
        self.w("EXAMPLES_LOG.md", GOOD_EX)
        self.w("RUBRIC.md", GOOD_RUBRIC)
        self.wj("r01_prefilter.json", {"ok": True})
        self.wj("r01_cinema.json", {"ok": True})
        self.w("r01_compare.png", "sheet")
        self.wj("r01_judges.json", {"swapped_orders": 2, "null_pair_result": "tie/tie", "verdicts": [{}, {}]})
        self.rounds([self.row()])
        self.w("WATCH.md", "0:00 open\n0:04 push\n")
        self.w("AUDIO.md", "Music: original piano.\nVoice: kyutai-pocket-jean.\n")
        self.wj("audio_receipt.json", {"integrated_lufs": -14.2, "true_peak_dbtp": -1.8})
        self.deliv = self.root / "final.mp4"
        self.deliv.write_bytes(b"mp4-bytes")
        return self

    def row(self, **kw):
        r = {"round": 1, "candidate_sha256": "a" * 64, "receipts": {
            "prefilter": str(self.d / "r01_prefilter.json"), "cinema_slop": str(self.d / "r01_cinema.json"),
            "compare_sheet": str(self.d / "r01_compare.png"), "judges": str(self.d / "r01_judges.json")}}
        r.update(kw)
        return r

    def w(self, name, text):
        (self.d / name).write_text(text, encoding="utf-8")

    def wj(self, name, obj):
        self.w(name, json.dumps(obj))

    def rounds(self, rows):
        self.w("rounds.jsonl", "".join(json.dumps(r) + "\n" for r in rows))

    def done(self, deliverable="default", *extra):
        args = ["done", "--run-dir", self.d]
        dv = self.deliv if deliverable == "default" else deliverable
        if dv is not None:
            args += ["--deliverable", dv]
        rc, out, err = call(VR, args + list(extra))
        return rc, json.loads(out), err

    def pre(self, est="1.0", provider="veo"):
        rc, out, err = call(VR, ["pre-generate", "--run-dir", self.d, "--provider", provider, "--est-usd", est])
        return rc, json.loads(out), err


class VerifyInit(VR_Base):
    def test_success_output_and_files(self):
        rc, out, err = call(VR, ["init", "--run-dir", self.d / "deep" / "x", "--domain", "web", "--budget-cap-usd", "1.239"])
        self.assertEqual(rc, 0)
        rep = json.loads(out)
        self.assertIs(rep["ok"], True)
        self.assertEqual(rep["run"]["domain"], "web")
        self.assertEqual(rep["run"]["schema"], "dream-loop.run/1")
        self.assertEqual(rep["run"]["budget_cap_usd"], 1.24)
        self.assertEqual(rep["budget"], {"schema": "dream-loop.budget/1", "budget_cap_usd": 1.24, "spent_usd": 0.0, "calls": []})
        run = json.loads((self.d / "deep" / "x" / "RUN.json").read_text())
        self.assertEqual(run, rep["run"])
        self.assertEqual(json.loads((self.d / "deep" / "x" / "BUDGET.json").read_text()), rep["budget"])
        self.assertTrue(run["run_id"].startswith("dl-") and len(run["run_id"]) == 15)
        self.assertEqual(len(run["nonce"]), 24)
        self.assertTrue(run["created_at"].startswith("20") and "T" in run["created_at"])
        for name, h in run["script_sha256"].items():
            self.assertEqual(h, sha((HERE / name).read_bytes()))
        self.assertIn("verify_run.py", run["script_sha256"])
        self.assertIn("veo_runner.py", run["script_sha256"])

    def test_reinit_existing_dir_and_fresh_nonce(self):
        call(VR, ["init", "--run-dir", self.d, "--domain", "still", "--budget-cap-usd", 1])
        n1 = json.loads((self.d / "RUN.json").read_text())["nonce"]
        rc, _, _ = call(VR, ["init", "--run-dir", self.d, "--domain", "still", "--budget-cap-usd", 1])
        self.assertEqual(rc, 0)
        self.assertNotEqual(n1, json.loads((self.d / "RUN.json").read_text())["nonce"])

    def test_all_valid_domains_accepted(self):
        for dom in ["still", "web", "3d", "game", "video", "fframes", "generative-video"]:
            with self.subTest(dom=dom):
                rc, out, err = call(VR, ["init", "--run-dir", self.root / dom, "--domain", dom, "--budget-cap-usd", 5])
                self.assertEqual(rc, 0, err)

    def test_invalid_domain_exit1_ok_false_nothing_written(self):
        rc, out, err = call(VR, ["init", "--run-dir", self.d, "--domain", "poster", "--budget-cap-usd", 5])
        self.assertEqual((rc, out), (1, ""))
        e = json.loads(err)
        self.assertIs(e["ok"], False)
        self.assertIn("invalid domain poster", e["error"])
        self.assertFalse(self.d.exists())

    def test_budget_cap_must_be_positive(self):
        for cap in ("0", "-1", "-0.01", "0.0"):
            with self.subTest(cap=cap):
                rc, out, err = call(VR, ["init", "--run-dir", self.d, "--domain", "still", "--budget-cap-usd", cap])
                self.assertEqual((rc, out), (1, ""))
                e = json.loads(err)
                self.assertIs(e["ok"], False)
                self.assertIn("budget_cap_usd must be > 0", e["error"])
                self.assertFalse(self.d.exists())
        rc, _, _ = call(VR, ["init", "--run-dir", self.d, "--domain", "still", "--budget-cap-usd", "0.01"])
        self.assertEqual(rc, 0)

    def test_argparse_usage_errors_exit_2(self):
        for argv in ([], ["init"], ["init", "--run-dir", self.d, "--domain", "still"],
                     ["init", "--run-dir", self.d, "--domain", "still", "--budget-cap-usd", "abc"],
                     ["pre-generate", "--run-dir", self.d, "--provider", "veo"],
                     ["pre-generate", "--run-dir", self.d, "--est-usd", "1"],
                     ["pre-generate", "--provider", "veo", "--est-usd", "1"],
                     ["done"], ["bogus"]):
            with self.subTest(argv=argv):
                self.assertEqual(call(VR, argv)[0], 2)

    def test_cli_script_exit_codes(self):
        r = subprocess.run([sys.executable, str(HERE / "verify_run.py"), "init", "--run-dir", str(self.d),
                            "--domain", "nope", "--budget-cap-usd", "1"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertIs(json.loads(r.stderr)["ok"], False)
        r = subprocess.run([sys.executable, str(HERE / "verify_run.py"), "init", "--run-dir", str(self.d),
                            "--domain", "web", "--budget-cap-usd", "1"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0)
        self.assertIs(json.loads(r.stdout)["ok"], True)
        r = subprocess.run([sys.executable, str(HERE / "verify_run.py")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)


class VerifyTextFiles(VR_Base):
    def test_examples_and_rubric_40_char_boundary(self):
        for fname in ("EXAMPLES_LOG.md", "RUBRIC.md"):
            pad = "https://x.io/" if fname == "EXAMPLES_LOG.md" else "r"
            for n, ok in ((39, False), (40, True), (41, True)):
                with self.subTest(file=fname, n=n):
                    self.seed()
                    self.w(fname, "   \n" + pad + "a" * (n - len(pad)) + "\n  \n")   # strip() ignores padding
                    rc, rep, _ = self.pre()
                    if ok:
                        self.assertEqual((rc, rep["missing"], rep["failed"]), (0, [], []))
                    else:
                        self.assertEqual((rc, rep["missing"]), (4, [fname]))
        self.seed()
        self.w("EXAMPLES_LOG.md", "")
        self.assertEqual(self.pre()[1]["missing"], ["EXAMPLES_LOG.md"])

    def test_examples_need_primary_source(self):
        self.seed()
        self.w("EXAMPLES_LOG.md", "plain prose without any link at all, long enough to pass the length floor")
        rc, rep, _ = self.pre()
        self.assertEqual((rc, rep["missing"], rep["failed"]), (6, [], ["EXAMPLES_LOG_NO_PRIMARY_SOURCES"]))
        for ok_text in ("see http://a.b/c for details and more padding text here to pass",
                        "see https://a.b/c for details and more padding text here to pass",
                        "see github.com/org/repo and pad pad pad pad pad pad pad pad pad",
                        "see notebook.ipynb and pad pad pad pad pad pad pad pad pad pad",
                        "see references/foo.md and pad pad pad pad pad pad pad pad pad pad",
                        "see launch-videos and pad pad pad pad pad pad pad pad pad pad pad"):
            with self.subTest(t=ok_text):
                self.w("EXAMPLES_LOG.md", ok_text)
                self.assertEqual(self.pre()[0], 0)

    def test_domains_that_skip_examples_and_rubric(self):
        for dom in ("still", "web", "3d", "game", "video", "fframes", "generative-video"):
            with self.subTest(dom=dom):
                d = self.root / dom
                call(VR, ["init", "--run-dir", d, "--domain", dom, "--budget-cap-usd", 10])
                self.d = d
                (self.root / "t.bin").write_bytes(b"t")
                self.wj("TARGET.json", {"path": str(self.root / "t.bin"), "sha256": sha(b"t")})
                self.wj("p.json", {"ok": True})
                self.rounds([{"candidate_sha256": "b" * 64, "receipts": {"prefilter": str(d / "p.json")}}])
                rc, rep, _ = self.pre()
                if dom in ("video", "fframes", "generative-video"):
                    self.assertEqual((rc, rep["missing"]), (4, ["EXAMPLES_LOG.md", "RUBRIC.md"]))
                else:
                    self.assertEqual((rc, rep["missing"], rep["failed"]), (0, [], []))

    def test_missing_run_json_defaults_to_video_requirements(self):
        self.seed()
        (self.d / "RUN.json").unlink()
        (self.d / "EXAMPLES_LOG.md").unlink()
        rc, rep, _ = self.pre()
        self.assertEqual(rc, 4)
        self.assertEqual(rep["missing"], ["RUN.json", "EXAMPLES_LOG.md"])
        rc, rep, _ = self.done()
        self.assertEqual(rc, 4)
        self.assertEqual(rep["domain"], "generative-video")
        self.assertIn("RUN.json", rep["missing"])
        self.assertIn("EXAMPLES_LOG.md", rep["missing"])


class VerifyTarget(VR_Base):
    def test_target_cases(self):
        self.seed()
        (self.d / "TARGET.json").unlink()
        rc, rep, _ = self.pre()
        self.assertEqual((rc, rep["missing"]), (4, ["TARGET.json"]))
        self.w("TARGET.json", "{nope")
        rc, rep, _ = self.pre()
        self.assertEqual((rc, rep["missing"], rep["failed"]), (6, [], ["TARGET_JSON_INVALID"]))
        for body in ({"path": str(self.target)}, {"sha256": sha(b"target-bytes")}, {}):
            self.wj("TARGET.json", body)
            rc, rep, _ = self.pre()
            self.assertEqual((rc, rep["failed"]), (6, ["TARGET_JSON_MISSING_HASH_OR_PATH"]))
        self.wj("TARGET.json", {"target_path": str(self.target), "target_sha256": sha(b"target-bytes")})
        self.assertEqual(self.pre()[0], 0)
        self.wj("TARGET.json", {"path": str(self.root / "gone.png"), "sha256": "0" * 64})
        rc, rep, _ = self.pre()
        self.assertEqual((rc, rep["missing"]), (4, [f"target_file:{self.root / 'gone.png'}"]))
        self.wj("TARGET.json", {"path": str(self.target), "sha256": "0" * 64})
        rc, rep, _ = self.pre()
        self.assertEqual((rc, rep["failed"]), (5, ["TARGET_SHA256_MISMATCH"]))

    def test_mismatch_beats_missing_and_missing_beats_failed(self):
        self.seed()
        self.wj("TARGET.json", {"path": str(self.target), "sha256": "0" * 64})
        (self.d / "rounds.jsonl").unlink()
        rc, rep, _ = self.pre()
        self.assertEqual(rc, 5)
        self.assertEqual(rep["missing"], ["rounds.jsonl", "passing_still_or_gate_round"])
        rc, rep, _ = self.done()
        self.assertEqual(rc, 5)
        self.assertEqual(rep["exit_code"], 5)
        # missing + failed (non-mismatch) -> 4
        self.seed()
        self.w("EXAMPLES_LOG.md", "x")
        self.wj("BUDGET.json", {"budget_cap_usd": 1.0, "spent_usd": 5.0})
        rc, rep, _ = self.pre()
        self.assertEqual(rc, 4)
        self.assertTrue(rep["failed"][0].startswith("BUDGET_EXCEEDED"))
        self.assertEqual(rep["missing"], ["EXAMPLES_LOG.md"])

    def test_relative_target_resolution_run_dir_first_then_parent(self):
        self.seed()
        (self.d / "t.bin").write_bytes(b"inside")
        (self.root / "t.bin").write_bytes(b"outside")
        self.wj("TARGET.json", {"path": "t.bin", "sha256": sha(b"inside")})
        self.assertEqual(self.pre()[0], 0)
        self.wj("TARGET.json", {"path": "t.bin", "sha256": sha(b"outside")})
        self.assertEqual(self.pre()[0], 5)
        (self.d / "t.bin").unlink()
        self.assertEqual(self.pre()[0], 0)               # falls back to parent of run dir
        (self.root / "t.bin").unlink()
        rc, rep, _ = self.pre()
        self.assertEqual((rc, rep["missing"]), (4, ["target_file:t.bin"]))


class VerifyRounds(VR_Base):
    def test_rounds_cases(self):
        self.seed()
        (self.d / "rounds.jsonl").unlink()
        rc, rep, _ = self.pre()
        self.assertEqual((rc, rep["missing"]), (4, ["rounds.jsonl", "passing_still_or_gate_round"]))
        self.w("rounds.jsonl", "\n  \n")
        rc, rep, _ = self.pre()
        self.assertEqual(rep["missing"], ["rounds.jsonl:empty", "passing_still_or_gate_round"])
        good = json.dumps(self.row())
        self.w("rounds.jsonl", good + "\n\n{bad\n" + good + "\n[1,\n")
        rc, rep, _ = self.pre()
        self.assertEqual((rc, rep["missing"]), (6, []))
        self.assertEqual(rep["failed"], ["ROUNDS_JSONL_LINE_3_INVALID", "ROUNDS_JSONL_LINE_5_INVALID"])
        self.w("rounds.jsonl", "{bad\n")
        rc, rep, _ = self.pre()
        self.assertEqual(rep["failed"], ["ROUNDS_JSONL_LINE_1_INVALID"])
        self.assertEqual(rep["missing"], ["rounds.jsonl:empty", "passing_still_or_gate_round"])

    def test_receipt_cases(self):
        self.seed()
        d = self.d
        gone = str(d / "nope.json")
        self.rounds([self.row(receipts={"prefilter": gone})])
        rc, rep, _ = self.pre()
        self.assertEqual((rc, rep["missing"]), (4, [f"receipt:prefilter:{gone}", "passing_still_or_gate_round"]))
        self.w("bad.json", "{x")
        self.rounds([self.row(receipts={"blowout": str(d / "bad.json")})])
        rc, rep, _ = self.pre()
        self.assertEqual((rc, rep["failed"], rep["missing"]), (4, ["RECEIPT_INVALID:blowout"], ["passing_still_or_gate_round"]))
        for key in ("prefilter", "cinema_slop", "blowout"):
            self.wj("rej.json", {"ok": False})
            self.rounds([self.row(receipts={key: str(d / "rej.json")})])
            rc, rep, _ = self.pre()
            self.assertEqual((rc, rep["failed"]), (4, [f"GATE_REJECTED:{key}"]), key)
            self.wj("rej.json", {"ok": "true"})                 # only boolean True counts
            rc, rep, _ = self.pre()
            self.assertEqual(rep["failed"], [f"GATE_REJECTED:{key}"])
            self.wj("rej.json", {"ok": True})
            self.assertEqual(self.pre()[0], 0, key)
        # one gate ok + one rejecting: still a failure
        self.wj("rej.json", {"ok": False})
        self.rounds([self.row(receipts={"prefilter": str(d / "r01_prefilter.json"), "cinema_slop": str(d / "rej.json")})])
        rc, rep, _ = self.pre()
        self.assertEqual((rc, rep["failed"], rep["missing"]), (6, ["GATE_REJECTED:cinema_slop"], []))

    def test_row_filters_and_keyframe_selection(self):
        self.seed()
        d = self.d
        self.w("blank.json", "{}")
        # rows without usable receipts are skipped; empty-string receipt refs are ignored (no phantom missing)
        self.rounds([{"candidate_sha256": "c" * 64}, {"receipts": []}, {"receipts": "str"}, {"receipts": {}},
                     {"candidate_sha256": "d" * 64, "receipts": {"prefilter": "", "blowout": str(d / "r01_prefilter.json")}}])
        rc, rep, _ = self.pre()
        self.assertEqual((rc, rep["missing"], rep["failed"]), (0, [], []))
        self.assertEqual(json.loads((d / "GENERATE_TICKET.json").read_text())["approved_keyframe_sha256"], "d" * 64)
        # latest passing round wins; failing/no-sha rows do not override
        self.rounds([self.row(candidate_sha256="1" * 64), self.row(candidate_sha256="2" * 64),
                     {"candidate_sha256": "3" * 64, "receipts": {"prefilter": str(d / "blank.json")}}, self.row(candidate_sha256=None)])
        rc, rep, _ = self.pre()
        self.assertEqual(rc, 6)   # the {} receipt is a rejection
        self.rounds([self.row(candidate_sha256="1" * 64), self.row(candidate_sha256="2" * 64), self.row(candidate_sha256=None)])
        rc, rep, _ = self.pre()
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads((d / "GENERATE_TICKET.json").read_text())["approved_keyframe_sha256"], "2" * 64)
        # no candidate sha anywhere -> missing
        self.rounds([self.row(candidate_sha256=None)])
        rc, rep, _ = self.pre()
        self.assertEqual((rc, rep["missing"]), (4, ["passing_still_or_gate_round"]))
        self.rounds([{"candidate_sha256": "e" * 64}])
        self.assertEqual(self.pre()[1]["missing"], ["passing_still_or_gate_round"])

    def test_receipt_resolution_run_dir_then_parent_then_absolute(self):
        self.seed()
        d = self.d
        self.wj("rel.json", {"ok": False})                       # in run dir -> rejects
        (self.root / "rel.json").write_text(json.dumps({"ok": True}))
        self.rounds([self.row(receipts={"prefilter": "rel.json"})])
        rc, rep, _ = self.pre()
        self.assertEqual(rep["failed"], ["GATE_REJECTED:prefilter"])
        (d / "rel.json").unlink()                                # now only parent copy -> ok
        self.assertEqual(self.pre()[0], 0)
        (self.root / "rel.json").unlink()
        rc, rep, _ = self.pre()
        self.assertEqual(rep["missing"], ["receipt:prefilter:rel.json", "passing_still_or_gate_round"])

    def test_pre_generate_ignores_judges_but_done_requires_them(self):
        self.seed()
        self.w("r01_judges.json", "{bad")
        (self.d / "r01_compare.png").unlink()
        self.assertEqual(self.pre()[0], 0)
        rc, rep, _ = self.done()
        self.assertEqual(rc, 4)
        self.assertEqual(rep["failed"], ["JUDGES_MANIFEST_INVALID"])
        self.assertEqual(rep["missing"], [f"compare_sheet:{self.d / 'r01_compare.png'}", "verified_swapped_blind_judge_manifest"])
        (self.d / "r01_judges.json").unlink()
        rc, rep, _ = self.done()
        self.assertEqual(rep["missing"], [f"compare_sheet:{self.d / 'r01_compare.png'}", f"judges:{self.d / 'r01_judges.json'}",
                                          "verified_swapped_blind_judge_manifest"])

    def test_judge_manifest_protocol_table(self):
        self.seed()
        v2 = [{"o": "A/B"}, {"o": "B/A"}]
        cases = [
            ({"swapped_orders": 2, "null_pair_result": "tie/tie", "verdicts": v2}, 0, None),
            ({"swapped_orders": 3, "null_pair_result": "Tie/Tie", "verdicts": v2 + v2}, 0, None),
            ({"swapped_orders": 2, "null_pair_result": "PASS", "verdicts": v2, "note": "all persisted"}, 0, None),
            ({"swapped_orders": 1, "null_pair_result": "tie/tie", "verdicts": v2}, 4, "BLIND_JUDGE_PROTOCOL_INCOMPLETE"),
            ({"swapped_orders": 0, "null_pair_result": "tie/tie", "verdicts": v2}, 4, "BLIND_JUDGE_PROTOCOL_INCOMPLETE"),
            ({"null_pair_result": "tie/tie", "verdicts": v2}, 4, "BLIND_JUDGE_PROTOCOL_INCOMPLETE"),
            ({"swapped_orders": 2, "null_pair_result": "fail", "verdicts": v2}, 4, "BLIND_JUDGE_PROTOCOL_INCOMPLETE"),
            ({"swapped_orders": 2, "verdicts": v2}, 4, "BLIND_JUDGE_PROTOCOL_INCOMPLETE"),
            ({"swapped_orders": 2, "null_pair_result": "tie/tie", "verdicts": v2[:1]}, 4, "BLIND_JUDGE_PROTOCOL_INCOMPLETE"),
            ({"swapped_orders": 2, "null_pair_result": "tie/tie", "verdicts": []}, 4, "BLIND_JUDGE_PROTOCOL_INCOMPLETE"),
            ({"swapped_orders": 2, "null_pair_result": "tie/tie"}, 4, "BLIND_JUDGE_PROTOCOL_INCOMPLETE"),
            ({"note": "scores Not Persisted", "swapped_orders": 2, "null_pair_result": "tie/tie", "verdicts": v2}, 4, "CRITIC_VERDICTS_NOT_PERSISTED"),
            ({"note": "NOT SAVED", "swapped_orders": 2, "null_pair_result": "tie/tie", "verdicts": v2}, 4, "CRITIC_VERDICTS_NOT_PERSISTED"),
        ]
        for manifest, want_rc, want_fail in cases:
            with self.subTest(manifest=manifest):
                self.wj("r01_judges.json", manifest)
                rc, rep, _ = self.done()
                self.assertEqual(rc, want_rc, rep)
                if want_fail is None:
                    self.assertEqual((rep["missing"], rep["failed"]), ([], []))
                else:
                    self.assertEqual(rep["failed"], [want_fail])
                    self.assertEqual(rep["missing"], ["verified_swapped_blind_judge_manifest"])

    def test_one_verified_judge_row_among_incomplete_still_fails_on_failure(self):
        self.seed()
        self.wj("bad_judges.json", {"swapped_orders": 1})
        self.rounds([self.row(), self.row(receipts={"prefilter": str(self.d / "r01_prefilter.json"), "judges": str(self.d / "bad_judges.json")})])
        rc, rep, _ = self.done()
        self.assertEqual((rc, rep["missing"], rep["failed"]), (6, [], ["BLIND_JUDGE_PROTOCOL_INCOMPLETE"]))


class VerifyBudget(VR_Base):
    def test_pre_generate_budget_slack_boundary(self):
        self.seed(cap=10.0)
        self.wj("BUDGET.json", {"budget_cap_usd": 10.0, "spent_usd": 5.0})
        for est, rc_want in (("5.0", 0), ("5.0000005", 0), ("5.00001", 6), ("5.5", 6), ("0", 0), ("4.99", 0)):
            with self.subTest(est=est):
                rc, rep, _ = self.pre(est)
                self.assertEqual(rc, rc_want, rep)
        rc, rep, _ = self.pre("10.0")
        self.assertEqual(rep["failed"], ["BUDGET_EXCEEDED:15.00>10.00"])
        self.assertEqual((rep["spent_usd"], rep["budget_cap_usd"], rep["est_usd"]), (5.0, 10.0, 10.0))

    def test_cap_invalid_cases(self):
        self.seed()
        for body in ({"budget_cap_usd": 0, "spent_usd": 0}, {"budget_cap_usd": -3, "spent_usd": -9}, {"spent_usd": 1.0}):
            with self.subTest(body=body):
                self.wj("BUDGET.json", body)
                rc, rep, _ = self.pre("0")
                self.assertEqual((rc, rep["failed"]), (6, ["BUDGET_CAP_INVALID"]))
                self.assertFalse((self.d / "GENERATE_TICKET.json").exists())
        self.wj("BUDGET.json", {"budget_cap_usd": 0.01})
        self.assertEqual(self.pre("0.01")[0], 0)
        self.assertEqual(self.pre("0.02")[0], 6)

    def test_budget_missing_and_invalid(self):
        self.seed()
        (self.d / "BUDGET.json").unlink()
        rc, rep, _ = self.pre()
        self.assertEqual((rc, rep["missing"], rep["spent_usd"], rep["budget_cap_usd"]), (4, ["BUDGET.json"], None, None))
        self.w("BUDGET.json", "{x")
        rc, rep, _ = self.pre()
        self.assertEqual((rc, rep["failed"], rep["spent_usd"]), (6, ["BUDGET_JSON_INVALID"], None))
        rc, rep, _ = self.done()
        self.assertEqual((rc, rep["failed"]), (6, ["BUDGET_JSON_INVALID"]))

    def test_done_budget_boundary_and_report(self):
        self.seed()
        self.wj("BUDGET.json", {"budget_cap_usd": 10.0, "spent_usd": 10.0})
        rc, rep, _ = self.done()
        self.assertEqual((rc, rep["failed"], rep["spent_usd"], rep["budget_cap_usd"]), (0, [], 10.0, 10.0))
        self.wj("BUDGET.json", {"budget_cap_usd": 10.0, "spent_usd": 10.00001})
        rc, rep, _ = self.done()
        self.assertEqual((rc, rep["failed"]), (6, ["BUDGET_EXCEEDED:10.00>10.00"]))
        self.wj("BUDGET.json", {"budget_cap_usd": 10.0, "spent_usd": 10.0000005})
        self.assertEqual(self.done()[0], 0)
        self.wj("BUDGET.json", {"budget_cap_usd": 0})
        self.assertEqual(self.done()[1]["failed"], ["BUDGET_CAP_INVALID"])
        self.wj("BUDGET.json", {"budget_cap_usd": 4.5})
        rep = self.done()[1]
        self.assertEqual((rep["spent_usd"], rep["budget_cap_usd"]), (0.0, 4.5))


class VerifyPreGenerateOutputs(VR_Base):
    def test_ticket_and_report_contents(self):
        self.seed(cap=10.0)
        run = json.loads((self.d / "RUN.json").read_text())
        rc, rep, _ = self.pre("4.123456", provider="veo")
        self.assertEqual(rc, 0)
        self.assertEqual((rep["stage"], rep["ok"], rep["exit_code"], rep["provider"]), ("pre-generate", True, 0, "veo"))
        self.assertEqual((rep["est_usd"], rep["spent_usd"], rep["budget_cap_usd"]), (4.123456, 0.0, 10.0))
        self.assertEqual((rep["missing"], rep["failed"]), ([], []))
        datetime.fromisoformat(rep["checked_at"])
        t = json.loads((self.d / "GENERATE_TICKET.json").read_text())
        self.assertEqual(rep["ticket"], str(self.d / "GENERATE_TICKET.json"))
        self.assertEqual(t["schema"], "dream-loop.generate-ticket/1")
        self.assertEqual((t["nonce"], t["run_id"]), (run["nonce"], run["run_id"]))
        self.assertEqual((t["provider"], t["est_usd"], t["budget_cap_usd"]), ("veo", 4.1235, 10.0))
        self.assertEqual(t["approved_keyframe_sha256"], "a" * 64)
        datetime.fromisoformat(t["issued_at"])
        ver = json.loads((self.d / "VERIFY.json").read_text())
        self.assertEqual(ver["stage"], "pre-generate")
        self.assertIs(ver["ok"], True)
        self.assertNotIn("ticket", ver)
        self.assertTrue((self.d / "VERIFY.json").read_text().endswith("}\n"))

    def test_failure_writes_verify_without_ticket(self):
        self.seed(cap=10.0)
        rc, rep, _ = self.pre("50")
        self.assertEqual((rc, rep["ok"], rep["exit_code"]), (6, False, 6))
        self.assertNotIn("ticket", rep)
        self.assertFalse((self.d / "GENERATE_TICKET.json").exists())
        ver = json.loads((self.d / "VERIFY.json").read_text())
        self.assertEqual((ver["ok"], ver["exit_code"], ver["failed"]), (False, 6, ["BUDGET_EXCEEDED:50.00>10.00"]))

    def test_pre_generate_runs_without_run_dir_files(self):
        self.d.mkdir()
        rc, rep, _ = self.pre()
        self.assertEqual(rc, 4)
        self.assertEqual(rep["missing"][:2], ["RUN.json", "TARGET.json"])
        self.assertEqual(rep["spent_usd"], None)
        self.assertTrue((self.d / "VERIFY.json").is_file())


class VerifyDone(VR_Base):
    def test_valid_done_report(self):
        self.seed()
        rc, rep, _ = self.done()
        self.assertEqual(rc, 0, rep)
        self.assertEqual((rep["stage"], rep["ok"], rep["exit_code"], rep["domain"]), ("done", True, 0, "generative-video"))
        self.assertEqual(rep["deliverable"], str(self.deliv))
        self.assertEqual(rep["deliverable_sha256"], sha(b"mp4-bytes"))
        self.assertEqual((rep["missing"], rep["failed"]), ([], []))
        self.assertEqual(json.loads((self.d / "VERIFY.json").read_text())["deliverable_sha256"], sha(b"mp4-bytes"))
        rc, rep, _ = self.done(None)
        self.assertEqual((rc, rep["deliverable"], rep["deliverable_sha256"]), (0, None, None))

    def test_waiver_exit_3_even_when_everything_missing(self):
        self.d.mkdir()
        self.wj("WAIVER.json", {"owner_quote": "ship", "msg_id": "m1"})
        rc, rep, _ = self.done(None)
        self.assertEqual(rc, 3)
        self.assertEqual((rep["stage"], rep["ok"], rep["exit_code"]), ("done", False, 3))
        self.assertEqual(rep["waiver"], {"owner_quote": "ship", "msg_id": "m1"})
        ver = json.loads((self.d / "VERIFY.json").read_text())
        self.assertEqual((ver["ok"], ver["exit_code"], ver["waiver"]["msg_id"]), (False, 3, "m1"))
        self.assertNotIn("missing", rep)

    def test_missing_deliverable_file(self):
        self.seed()
        gone = self.root / "gone.mp4"
        rc, rep, _ = self.done(gone)
        self.assertEqual((rc, rep["missing"], rep["deliverable_sha256"]), (4, [f"deliverable:{gone}"], None))

    def test_video_detection_by_domain_and_suffix(self):
        self.seed(domain="still")
        for name in ("WATCH.md", "AUDIO.md", "audio_receipt.json"):
            (self.d / name).unlink()
        still = self.root / "x.png"
        still.write_bytes(b"png")
        rc, rep, _ = self.done(still)
        self.assertEqual((rc, rep["missing"]), (0, []))
        self.assertEqual(self.done(None)[0], 0)
        for suffix in (".mp4", ".MOV", ".webm", ".Mp4"):
            with self.subTest(suffix=suffix):
                f = self.root / f"clip{suffix}"
                f.write_bytes(b"v")
                rc, rep, _ = self.done(f)
                self.assertEqual((rc, rep["missing"]), (4, ["WATCH.md", "AUDIO.md", "audio_receipt.json"]))
        f = self.root / "clip.gif"
        f.write_bytes(b"v")
        self.assertEqual(self.done(f)[0], 0)
        for dom in ("video", "fframes"):
            with self.subTest(dom=dom):
                self.seed(domain=dom)
                (self.d / "WATCH.md").unlink()
                rc, rep, _ = self.done(None)
                self.assertEqual((rc, rep["missing"]), (4, ["WATCH.md"]))
        self.seed(domain="web")
        (self.d / "WATCH.md").unlink()
        self.assertEqual(self.done(None)[0], 0)

    def test_watch_timestamps(self):
        self.seed()
        for text, ok in (("0:00 a", True), ("see 12:34 here", True), ("1:23", True), ("0:4 x", False),
                         ("0:123 x", False), ("no stamps", False), ("", False), ("a1:23", False)):
            with self.subTest(text=text):
                self.w("WATCH.md", text)
                rc, rep, _ = self.done()
                if ok:
                    self.assertEqual((rc, rep["failed"]), (0, []))
                else:
                    self.assertEqual((rc, rep["failed"]), (6, ["WATCH_MD_MISSING_TIMESTAMPS"]))

    def test_audio_md_policy(self):
        self.seed()
        for text in ("Audio: STAND-IN SYNTH here", "this is a Placeholder Synth track"):
            self.w("AUDIO.md", text)
            rc, rep, _ = self.done()
            self.assertEqual((rc, rep["failed"]), (6, ["AUDIO_PLACEHOLDER_SYNTH_FORBIDDEN"]))
        for voice in ("kokoro", "edge-tts", "kyutai-1.6b", "unnamed-synth"):
            for pre in ("used: ", "voice: ", "Voice: ", "USED: "):
                with self.subTest(voice=voice, pre=pre):
                    self.w("AUDIO.md", f"Music ok\n{pre}{voice}\n")
                    rc, rep, _ = self.done()
                    self.assertEqual((rc, rep["failed"]), (6, [f"DENIED_VOICE_USED:{voice}"]))
        for ok in ("voice: kyutai-pocket-jean", "voice: real-human", "kokoro is mentioned but not used", "used: kyutai"):
            self.w("AUDIO.md", ok)
            self.assertEqual(self.done()[0], 0, ok)
        (self.d / "AUDIO.md").unlink()
        rc, rep, _ = self.done()
        self.assertEqual((rc, rep["missing"]), (4, ["AUDIO.md"]))

    def test_audio_receipt_loudness_boundaries(self):
        self.seed()
        cases = [(-14.0, -1.5, 0), (-13.0, -1.6, 0), (-15.0, -3.0, 0), (-12.99, -2, 6), (-12.9, -2, 6), (-15.01, -2, 6),
                 (-15.5, -2, 6), (-14.0, -1.49, 6), (-14.0, -1.4, 6), (-14.0, 0.0, 6), (-14, -20, 0)]
        for lufs, tp, want in cases:
            with self.subTest(lufs=lufs, tp=tp):
                self.wj("audio_receipt.json", {"integrated_lufs": lufs, "true_peak_dbtp": tp})
                rc, rep, _ = self.done()
                self.assertEqual(rc, want, rep)
                if want:
                    expected = []
                    if abs(lufs + 14.0) > 1.0:
                        expected.append(f"AUDIO_LUFS_OUT_OF_RANGE:{lufs}")
                    if tp > -1.5:
                        expected.append(f"AUDIO_TRUE_PEAK_OVER:{tp}")
                    self.assertEqual(rep["failed"], expected)
        self.wj("audio_receipt.json", {"true_peak_dbtp": -2})
        self.assertEqual(self.done()[1]["failed"], ["AUDIO_LUFS_OUT_OF_RANGE:None"])
        self.wj("audio_receipt.json", {"integrated_lufs": -14})
        self.assertEqual(self.done()[1]["failed"], ["AUDIO_TRUE_PEAK_OVER:None"])
        self.w("audio_receipt.json", "{bad")
        rc, rep, _ = self.done()
        self.assertEqual((rc, rep["failed"]), (6, ["AUDIO_RECEIPT_INVALID"]))
        (self.d / "audio_receipt.json").unlink()
        rc, rep, _ = self.done()
        self.assertEqual((rc, rep["missing"]), (4, ["audio_receipt.json"]))

    def test_fallback_audio_targets_when_reference_file_absent(self):
        self.seed()
        with mock.patch.object(VR, "AUDIO_TARGETS_PATH", self.root / "absent.json"):
            for lufs, tp, want in ((-14.0, -1.5, 0), (-13.0, -2, 0), (-15.0, -2, 0), (-12.9, -2, 6), (-15.1, -2, 6), (-14, -1.4, 6)):
                self.wj("audio_receipt.json", {"integrated_lufs": lufs, "true_peak_dbtp": tp})
                self.assertEqual(self.done()[0], want, (lufs, tp))
            self.wj("audio_receipt.json", {"integrated_lufs": -14, "true_peak_dbtp": -2})
            for voice in ("kokoro", "edge-tts", "kyutai-1.6b", "unnamed-synth"):
                self.w("AUDIO.md", f"voice: {voice}")
                self.assertEqual(self.done()[1]["failed"], [f"DENIED_VOICE_USED:{voice}"])
            self.w("AUDIO.md", "voice: kyutai-pocket-jean")
            self.assertEqual(self.done()[0], 0)

    def test_done_exit_code_precedence(self):
        self.seed()
        self.w("AUDIO.md", "stand-in synth")
        self.assertEqual(self.done()[0], 6)
        (self.d / "WATCH.md").unlink()
        self.assertEqual(self.done()[0], 4)
        self.wj("TARGET.json", {"path": str(self.target), "sha256": "f" * 64})
        rc, rep, _ = self.done()
        self.assertEqual((rc, rep["exit_code"], rep["ok"]), (5, 5, False))
        self.assertEqual(json.loads((self.d / "VERIFY.json").read_text())["exit_code"], 5)


# ----------------------------------------------------------------------------------------------- veo_runner
class VeoBase(Base):
    def setUp(self):
        super().setUp()
        self.d = self.root / "run"
        call(VR, ["init", "--run-dir", self.d, "--domain", "generative-video", "--budget-cap-usd", 5.0])
        self.nonce = json.loads((self.d / "RUN.json").read_text())["nonce"]
        self.ticket = self.root / "T.json"
        self.ticket.write_text(json.dumps({"nonce": self.nonce}))
        self.img1 = self.root / "a.png"
        self.img2 = self.root / "b.jpg"
        self.img3 = self.root / "c.webp"
        self.img4 = self.root / "d.bin"
        self.img1.write_bytes(b"AAA")
        self.img2.write_bytes(b"BBBB")
        self.img3.write_bytes(b"CC")
        self.img4.write_bytes(b"D")

    def set_budget(self, spent=None, cap=None):
        p = self.d / "BUDGET.json"
        b = json.loads(p.read_text())
        if spent is not None:
            b["spent_usd"] = spent
        if cap is not None:
            b["budget_cap_usd"] = cap
        p.write_text(json.dumps(b))

    def args(self, *extra, mode="t2v", model=None, duration=None, name="shot"):
        a = ["--run-dir", self.d, "--ticket", self.ticket, "--name", name, "--mode", mode, "--prompt", "A shot.",
             "--out", self.root / "o" / "out.mp4"]
        if model:
            a += ["--model", model]
        if duration is not None:
            a += ["--duration", duration]
        return a + list(extra)

    def runner(self, *a, **k):
        return call(VEO, self.args(*a, **k))


class VeoEstimate(unittest.TestCase):
    def test_rates_table(self):
        table = {
            "veo-3.1-lite-generate-001": (0.05, 0.03),
            "veo-3.1-fast-generate-001": (0.15, 0.10),
            "veo-3.1-generate-001": (0.40, 0.20),
            "something-unknown": (0.40, 0.20),
        }
        for model, (aud, noaud) in table.items():
            for dur in (4, 6, 8):
                with self.subTest(model=model, dur=dur):
                    self.assertAlmostEqual(VEO.estimate_cost_usd(model, dur, True), aud * dur, places=6)
                    self.assertAlmostEqual(VEO.estimate_cost_usd(model, dur, False), noaud * dur, places=6)
        self.assertEqual(VEO.estimate_cost_usd("veo-3.1-lite-generate-001", 6, True), 0.3)
        self.assertEqual(VEO.estimate_cost_usd("veo-3.1-fast-generate-001", 8, True), 1.2)
        self.assertEqual(VEO.estimate_cost_usd("veo-3.1-generate-001", 8, True), 3.2)
        self.assertEqual(VEO.estimate_cost_usd("veo-3.1-generate-001", 8, False), 1.6)

    def test_rounded_to_four_places(self):
        self.assertEqual(VEO.estimate_cost_usd("veo-3.1-lite-generate-001", 7, True), 0.35)
        self.assertEqual(VEO.estimate_cost_usd("veo-3.1-lite-generate-001", 3, False), 0.09)
        self.assertEqual(VEO.estimate_cost_usd("veo-3.1-fast-generate-001", 1, False), 0.1)
        self.assertEqual(VEO.estimate_cost_usd("m", 3, False), 0.6)
        self.assertEqual(VEO.estimate_cost_usd("m", 7, True), 2.8)


class VeoPayload(VeoBase):
    def bp(self, **kw):
        base = dict(mode="t2v", prompt="  hello  ", duration_s=6, resolution="720p", aspect_ratio="16:9",
                    generate_audio=True, storage_uri="gs://b/x/")
        base.update(kw)
        return VEO.build_payload(**base)

    def test_t2v_exact_payload(self):
        self.assertEqual(self.bp(), {
            "instances": [{"prompt": "hello"}],
            "parameters": {"aspectRatio": "16:9", "durationSeconds": 6, "sampleCount": 1, "generateAudio": True,
                           "resolution": "720p", "storageUri": "gs://b/x/", "personGeneration": "allow_adult"}})
        p = self.bp(generate_audio=False, negative_prompt="  bad  ", seed=0, aspect_ratio="9:16", duration_s=4, resolution="4k")
        self.assertEqual(p["instances"][0], {"prompt": "hello", "negativePrompt": "bad"})
        self.assertIs(p["parameters"]["generateAudio"], False)
        self.assertEqual(p["parameters"]["seed"], 0)
        self.assertEqual((p["parameters"]["aspectRatio"], p["parameters"]["durationSeconds"], p["parameters"]["resolution"]),
                         ("9:16", 4, "4k"))
        self.assertNotIn("seed", self.bp()["parameters"])
        self.assertEqual(self.bp(seed=7)["parameters"]["seed"], 7)
        for neg in (None, ""):
            self.assertNotIn("negativePrompt", self.bp(negative_prompt=neg)["instances"][0])

    def test_duration_whitelist(self):
        for dur in (4, 6, 8):
            self.assertEqual(self.bp(duration_s=dur)["parameters"]["durationSeconds"], dur)
        for dur in (0, 1, 2, 3, 5, 7, 9, 10, 12, -4):
            with self.subTest(dur=dur):
                with self.assertRaisesRegex(ValueError, r"duration must be 4, 6, or 8 seconds"):
                    self.bp(duration_s=dur)

    def test_resolution_and_mode_whitelist(self):
        for res in ("720p", "1080p", "4k"):
            self.assertEqual(self.bp(resolution=res)["parameters"]["resolution"], res)
        for res in ("480p", "4K", "1440p", "", "2160p"):
            with self.assertRaisesRegex(ValueError, "unsupported resolution"):
                self.bp(resolution=res)
        for mode in ("video", "T2V", "", "ref"):
            with self.assertRaisesRegex(ValueError, "unsupported mode"):
                self.bp(mode=mode)
        with self.assertRaisesRegex(ValueError, "unsupported mode"):
            self.bp(mode="bogus", duration_s=5)          # mode is validated before duration

    def test_i2v(self):
        with self.assertRaisesRegex(ValueError, "i2v mode requires --image"):
            self.bp(mode="i2v")
        p = self.bp(mode="i2v", image_path=self.img1)
        self.assertEqual(p["instances"][0]["image"], {"bytesBase64Encoded": base64.b64encode(b"AAA").decode(), "mimeType": "image/png"})
        self.assertNotIn("lastFrame", p["instances"][0])
        for path, mime in ((self.img2, "image/jpeg"), (self.img3, "image/webp"), (self.img4, "image/png")):
            self.assertEqual(self.bp(mode="i2v", image_path=path)["instances"][0]["image"]["mimeType"], mime)
        with self.assertRaises(FileNotFoundError):
            self.bp(mode="i2v", image_path=self.root / "missing.png")
        self.bp(mode="i2v", image_path=self.img1, duration_s=4)

    def test_first_last(self):
        kw = dict(mode="first-last", image_path=self.img1, last_frame_path=self.img2)
        for dur in (6, 8):
            inst = self.bp(duration_s=dur, **kw)["instances"][0]
            self.assertEqual(inst["image"]["bytesBase64Encoded"], base64.b64encode(b"AAA").decode())
            self.assertEqual(inst["lastFrame"], {"bytesBase64Encoded": base64.b64encode(b"BBBB").decode(), "mimeType": "image/jpeg"})
        with self.assertRaisesRegex(ValueError, "first-last interpolation requires duration 6 or 8"):
            self.bp(duration_s=4, **kw)
        with self.assertRaisesRegex(ValueError, "requires both --image and --last-frame"):
            self.bp(mode="first-last", image_path=self.img1)
        with self.assertRaisesRegex(ValueError, "requires both --image and --last-frame"):
            self.bp(mode="first-last", last_frame_path=self.img1)
        with self.assertRaisesRegex(ValueError, "does not allow combining"):
            self.bp(ref_images=[self.img3], **kw)
        self.bp(ref_images=[], **kw)                     # empty list is not a conflict

    def test_r2v(self):
        refs = [self.img1, self.img2, self.img3]
        for n in (1, 2, 3):
            inst = self.bp(mode="r2v", duration_s=8, ref_images=refs[:n])["instances"][0]
            self.assertEqual(len(inst["referenceImages"]), n)
            self.assertEqual(inst["referenceImages"][0], {"referenceType": "asset", "image": {
                "bytesBase64Encoded": base64.b64encode(b"AAA").decode(), "mimeType": "image/png"}})
            self.assertEqual(inst["referenceImages"][n - 1]["image"]["bytesBase64Encoded"],
                             base64.b64encode([b"AAA", b"BBBB", b"CC"][n - 1]).decode())
        for bad in ([], None, refs + [self.img4]):
            with self.assertRaisesRegex(ValueError, "1 to 3"):
                self.bp(mode="r2v", duration_s=8, ref_images=bad)
        with self.assertRaisesRegex(ValueError, "does not allow combining"):
            self.bp(mode="r2v", duration_s=8, ref_images=refs[:1], last_frame_path=self.img2)
        for dur in (4, 6):
            with self.assertRaisesRegex(ValueError, "requires duration_s=8"):
                self.bp(mode="r2v", duration_s=dur, ref_images=refs[:1])


class VeoTicketAndDryRun(VeoBase):
    def test_validate_ticket_and_budget_direct(self):
        run_meta, budget = VEO.validate_ticket_and_budget(self.d, self.ticket, 5.0)
        self.assertEqual(run_meta["nonce"], self.nonce)
        self.assertEqual(budget["budget_cap_usd"], 5.0)
        with self.assertRaisesRegex(RuntimeError, r"BUDGET_EXCEEDED: spent=0.00 \+ est=5.50 > cap=5.00"):
            VEO.validate_ticket_and_budget(self.d, self.ticket, 5.5)
        self.set_budget(spent=4.0)
        VEO.validate_ticket_and_budget(self.d, self.ticket, 1.0)
        VEO.validate_ticket_and_budget(self.d, self.ticket, 1.0000005)
        for est in (1.00001, 1.01, 3):
            with self.assertRaisesRegex(RuntimeError, "BUDGET_EXCEEDED: spent=4.00"):
                VEO.validate_ticket_and_budget(self.d, self.ticket, est)
        for cap in (0, -5):
            self.set_budget(spent=-10, cap=cap)
            with self.assertRaises(RuntimeError):
                VEO.validate_ticket_and_budget(self.d, self.ticket, 0.0)
        self.ticket.write_text(json.dumps({"nonce": self.nonce + "x"}))
        with self.assertRaisesRegex(PermissionError, "nonce mismatch"):
            VEO.validate_ticket_and_budget(self.d, self.ticket, 0.0)
        self.ticket.write_text(json.dumps({}))
        with self.assertRaisesRegex(PermissionError, "nonce mismatch"):
            VEO.validate_ticket_and_budget(self.d, self.ticket, 0.0)
        for victim in ("RUN.json", "BUDGET.json"):
            keep = (self.d / victim).read_text()
            (self.d / victim).unlink()
            with self.assertRaisesRegex(PermissionError, "missing RUN.json"):
                VEO.validate_ticket_and_budget(self.d, self.ticket, 0.0)
            (self.d / victim).write_text(keep)
        self.ticket.unlink()
        with self.assertRaisesRegex(PermissionError, "GENERATE_TICKET.json"):
            VEO.validate_ticket_and_budget(self.d, self.ticket, 0.0)

    def test_cli_ticket_refusals_exit_4(self):
        def check(rc_out_err):
            rc, out, err = rc_out_err
            self.assertEqual((rc, out), (4, ""))
            e = json.loads(err)
            self.assertIs(e["ok"], False)
            self.assertEqual(e["code"], "MISSING_OR_INVALID_TICKET")
        self.ticket.write_text(json.dumps({"nonce": "wrong"}))
        check(self.runner("--dry-run"))
        self.ticket.unlink()
        check(self.runner("--dry-run"))
        self.ticket.write_text(json.dumps({"nonce": self.nonce}))
        (self.d / "BUDGET.json").unlink()
        check(self.runner("--dry-run"))
        (self.d / "RUN.json").unlink()
        check(self.runner("--dry-run"))

    def test_cli_budget_boundary_dry_run(self):
        # fast, 6s, audio = 0.90 USD
        for spent, want in ((4.1, 0), (4.1000005, 0), (4.100002, 6), (4.5, 6), (0.0, 0)):
            with self.subTest(spent=spent):
                self.set_budget(spent=spent)
                rc, out, err = self.runner("--dry-run")
                self.assertEqual(rc, want, err)
                if want:
                    self.assertEqual(out, "")
                    e = json.loads(err)
                    self.assertIs(e["ok"], False)
                    self.assertEqual(e["code"], "BUDGET_EXCEEDED")
                    self.assertIn("BUDGET_EXCEEDED", e["error"])
        self.set_budget(spent=0.0, cap=0)
        self.assertEqual(self.runner("--dry-run")[0], 6)
        self.set_budget(cap=0.9)
        self.assertEqual(self.runner("--dry-run")[0], 0)

    def test_dry_run_output_defaults_and_redaction(self):
        rc, out, err = self.runner("--dry-run")
        self.assertEqual(rc, 0, err)
        d = json.loads(out)
        self.assertEqual((d["ok"], d["dry_run"], d["model"], d["est_usd"]), (True, True, "veo-3.1-fast-generate-001", 0.9))
        self.assertEqual(d["payload"], {"instances": [{"prompt": "A shot."}], "parameters": {
            "aspectRatio": "16:9", "durationSeconds": 6, "sampleCount": 1, "generateAudio": True, "resolution": "720p",
            "storageUri": "gs://kraj-gpu-credits-phase0/dream-loop-veo/shot/", "personGeneration": "allow_adult"}})
        rc, out, _ = self.runner("--dry-run", "--no-audio", "--seed", "0", "--negative-prompt", "bad",
                                 "--gcs-prefix", "gs://bk/p///", "--resolution", "1080p", "--aspect-ratio", "9:16",
                                 model="veo-3.1-lite-generate-001", duration=8, mode="t2v")
        d = json.loads(out)
        self.assertEqual((d["est_usd"], d["model"]), (0.24, "veo-3.1-lite-generate-001"))
        p = d["payload"]
        self.assertEqual(p["instances"][0], {"prompt": "A shot.", "negativePrompt": "bad"})
        self.assertEqual(p["parameters"], {"aspectRatio": "9:16", "durationSeconds": 8, "sampleCount": 1, "generateAudio": False,
                                           "resolution": "1080p", "storageUri": "gs://bk/p/shot/", "personGeneration": "allow_adult",
                                           "seed": 0})
        for m, dur, aud, est in (("veo-3.1-generate-001", 8, True, 3.2), ("veo-3.1-generate-001", 4, False, 0.8),
                                 ("veo-3.1-fast-generate-001", 4, False, 0.4)):
            rc, out, _ = self.runner("--dry-run", *([] if aud else ["--no-audio"]), model=m, duration=dur)
            self.assertEqual(json.loads(out)["est_usd"], est)

    def test_dry_run_redacts_base64_and_does_not_touch_state(self):
        for mode, extra in (("i2v", ["--image", self.img1]),
                            ("first-last", ["--image", self.img1, "--last-frame", self.img2]),
                            ("r2v", ["--ref-image", self.img1, "--ref-image", self.img3])):
            with self.subTest(mode=mode):
                rc, out, err = self.runner("--dry-run", *extra, mode=mode, duration=8)
                self.assertEqual(rc, 0, err)
                inst = json.loads(out)["payload"]["instances"][0]
                self.assertNotIn(base64.b64encode(b"AAA").decode(), out)
                self.assertNotIn(base64.b64encode(b"BBBB").decode(), out)
                for k in ("image", "lastFrame"):
                    if k in inst:
                        self.assertEqual(inst[k]["bytesBase64Encoded"], "<base64>")
                        self.assertIn("mimeType", inst[k])
                for r in inst.get("referenceImages", []):
                    self.assertEqual(r["image"]["bytesBase64Encoded"], "<base64>")
                    self.assertEqual(r["referenceType"], "asset")
                self.assertEqual(sorted(k for k in inst if k in ("image", "lastFrame", "referenceImages")),
                                 {"i2v": ["image"], "first-last": ["image", "lastFrame"], "r2v": ["referenceImages"]}[mode])
        self.assertFalse((self.d / "VEO_RECEIPTS.jsonl").exists())
        self.assertEqual(json.loads((self.d / "BUDGET.json").read_text())["spent_usd"], 0.0)

    def test_prompt_from_file(self):
        pf_ = self.root / "p.txt"
        pf_.write_text("  from file \n")
        a = self.args("--dry-run")
        a[a.index("--prompt") + 1] = "@" + str(pf_)
        rc, out, _ = call(VEO, a)
        self.assertEqual(json.loads(out)["payload"]["instances"][0]["prompt"], "from file")
        a[a.index("--prompt") + 1] = "mail@x"
        rc, out, _ = call(VEO, a)
        self.assertEqual(json.loads(out)["payload"]["instances"][0]["prompt"], "mail@x")

    def test_invalid_payload_exit_1(self):
        cases = [
            dict(duration=5), dict(duration=7), dict(duration=3), dict(duration=9),
            dict(extra=["--resolution", "480p"]), dict(extra=["--resolution", "4K"]),
            dict(mode="i2v"), dict(mode="i2v", extra=["--image", str(self.root / "no.png")]),
            dict(mode="first-last", extra=["--image", str(self.img1)]),
            dict(mode="first-last", duration=4, extra=["--image", str(self.img1), "--last-frame", str(self.img2)]),
            dict(mode="r2v", duration=6, extra=["--ref-image", str(self.img1)]),
            dict(mode="r2v", duration=8),
            dict(mode="r2v", duration=8, extra=["--ref-image", str(self.img1), "--last-frame", str(self.img2)]),
            dict(mode="r2v", duration=8, extra=sum((["--ref-image", str(self.img1)] for _ in range(4)), [])),
        ]
        for c in cases:
            with self.subTest(c=c):
                rc, out, err = self.runner("--dry-run", *c.get("extra", []), mode=c.get("mode", "t2v"), duration=c.get("duration"))
                self.assertEqual((rc, out), (1, ""))
                e = json.loads(err)
                self.assertIs(e["ok"], False)
                self.assertEqual(e["code"], "INVALID_PAYLOAD")
        for dur in (4, 6, 8):
            self.assertEqual(self.runner("--dry-run", duration=dur)[0], 0)
        for res in ("720p", "1080p", "4k"):
            self.assertEqual(self.runner("--dry-run", "--resolution", res)[0], 0)

    def test_argparse_errors_exit_2(self):
        base = self.args("--dry-run")
        for bad in (["--model", "veo-9"], ["--mode", "x"], ["--duration", "six"], ["--bogus"]):
            with self.subTest(bad=bad):
                self.assertEqual(call(VEO, base + bad)[0], 2)
        for flag in ("--run-dir", "--ticket", "--name", "--mode", "--prompt", "--out"):
            a = list(base)
            i = a.index(flag)
            del a[i:i + 2]
            self.assertEqual(call(VEO, a)[0], 2, flag)

    def test_script_cli(self):
        a = [sys.executable, str(HERE / "veo_runner.py")] + [str(x) for x in self.args("--dry-run")]
        r = subprocess.run(a, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIs(json.loads(r.stdout)["ok"], True)
        self.ticket.unlink()
        r = subprocess.run(a, capture_output=True, text=True)
        self.assertEqual(r.returncode, 4)


class FakeClock:
    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def monotonic(self):
        return self.now

    def sleep(self, s):
        self.sleeps.append(s)
        self.now += s


class FakeVertex:
    def __init__(self, done_on=1, videos=True):
        self.calls = []
        self.fetches = 0
        self.done_on = done_on
        self.videos = videos

    def __call__(self, url, project, body):
        self.calls.append((url, project, body))
        if url.endswith(":predictLongRunning"):
            return {"name": "operations/op-1"}
        self.fetches += 1
        if self.done_on is not None and self.fetches >= self.done_on:
            resp = {"videos": [{"gcsUri": "gs://out/v.mp4"}]} if self.videos else {}
            return {"done": True, "response": resp}
        return {"done": False}


class VeoNetworkPath(VeoBase):
    def go(self, vertex, clock, extra=(), **k):
        cp = mock.Mock()
        with mock.patch.object(VEO, "_http_json", vertex), mock.patch.object(VEO, "time", clock), \
                mock.patch.object(VEO.subprocess, "check_call", cp):
            rc, out, err = self.runner(*extra, **k)
        return rc, out, err, cp

    def test_success_records_budget_and_receipt(self):
        v, c = FakeVertex(done_on=2), FakeClock()
        self.set_budget(spent=1.0)
        rc, out, err, cp = self.go(v, c, ["--project", "proj", "--location", "europe-west4", "--gcs-prefix", "gs://b/p/"],
                                   model="veo-3.1-lite-generate-001", duration=8)
        self.assertEqual(rc, 0, err)
        base = ("https://europe-west4-aiplatform.googleapis.com/v1/projects/proj/locations/europe-west4/"
                "publishers/google/models/veo-3.1-lite-generate-001")
        self.assertEqual([x[0] for x in v.calls], [base + ":predictLongRunning", base + ":fetchPredictOperation", base + ":fetchPredictOperation"])
        self.assertEqual({x[1] for x in v.calls}, {"proj"})
        self.assertEqual(v.calls[0][2]["parameters"]["storageUri"], "gs://b/p/shot/")
        self.assertEqual(v.calls[0][2]["instances"][0]["prompt"], "A shot.")
        self.assertEqual(v.calls[1][2], {"operationName": "operations/op-1"})
        self.assertEqual(c.sleeps, [15, 15])
        cp.assert_called_once_with(["gcloud", "storage", "cp", "gs://out/v.mp4", str(self.root / "o" / "out.mp4")])
        self.assertTrue((self.root / "o").is_dir())
        rep = json.loads(out)
        self.assertIs(rep["ok"], True)
        self.assertEqual(rep["budget_spent_usd"], 1.4)
        e = rep["entry"]
        self.assertEqual((e["name"], e["model"], e["mode"], e["duration_s"], e["resolution"], e["generate_audio"], e["est_usd"],
                          e["gcs_uri"], e["local_out"]),
                         ("shot", "veo-3.1-lite-generate-001", "t2v", 8, "720p", True, 0.4, "gs://out/v.mp4",
                          str(self.root / "o" / "out.mp4")))
        datetime.fromisoformat(e["timestamp"])
        b = json.loads((self.d / "BUDGET.json").read_text())
        self.assertEqual((b["spent_usd"], b["calls"], b["budget_cap_usd"]), (1.4, [e], 5.0))
        lines = (self.d / "VEO_RECEIPTS.jsonl").read_text().splitlines()
        self.assertEqual([json.loads(x) for x in lines], [e])

    def test_second_run_accumulates_and_appends(self):
        for i in (1, 2):
            rc, out, err, cp = self.go(FakeVertex(), FakeClock(), ["--no-audio"], duration=4, name=f"s{i}")
            self.assertEqual(rc, 0, err)
        b = json.loads((self.d / "BUDGET.json").read_text())
        self.assertEqual(b["spent_usd"], 0.8)
        self.assertEqual([c["name"] for c in b["calls"]], ["s1", "s2"])
        self.assertIs(b["calls"][0]["generate_audio"], False)
        lines = (self.d / "VEO_RECEIPTS.jsonl").read_text().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertEqual([json.loads(x)["name"] for x in lines], ["s1", "s2"])

    def test_budget_cap_enforced_before_network(self):
        self.set_budget(spent=4.5)
        v = FakeVertex()
        rc, out, err, cp = self.go(v, FakeClock())
        self.assertEqual(rc, 6)
        self.assertEqual(v.calls, [])
        cp.assert_not_called()

    def test_no_video_returned_exit_6_no_spend(self):
        v = FakeVertex(videos=False)
        rc, out, err, cp = self.go(v, FakeClock())
        self.assertEqual((rc, out), (6, ""))
        e = json.loads(err)
        self.assertIs(e["ok"], False)
        self.assertEqual(e["error"], "no video returned")
        cp.assert_not_called()
        self.assertEqual(json.loads((self.d / "BUDGET.json").read_text())["spent_usd"], 0.0)
        self.assertFalse((self.d / "VEO_RECEIPTS.jsonl").exists())

    def test_poll_timeout_boundary(self):
        # clock advances 15s per poll; with poll_timeout=30 the third fetch is still allowed (30 > 30 is False)
        v, c = FakeVertex(done_on=None), FakeClock()
        with self.assertRaisesRegex(TimeoutError, r"timed out after 30s: operations/op-1"):
            self.go(v, c, ["--poll-timeout", "30"])
        self.assertEqual(v.fetches, 3)
        self.assertEqual(c.sleeps, [15, 15, 15])
        self.assertFalse((self.d / "VEO_RECEIPTS.jsonl").exists())
        self.assertEqual(json.loads((self.d / "BUDGET.json").read_text())["spent_usd"], 0.0)
        v, c = FakeVertex(done_on=3), FakeClock()
        rc, out, err, cp = self.go(v, c, ["--poll-timeout", "30"])
        self.assertEqual(rc, 0, err)
        v, c = FakeVertex(done_on=4), FakeClock()
        with self.assertRaises(TimeoutError):
            self.go(v, c, ["--poll-timeout", "30"])
        self.assertEqual(v.fetches, 3)
        v, c = FakeVertex(done_on=None), FakeClock()
        with self.assertRaises(TimeoutError):
            self.go(v, c, ["--poll-timeout", "1"])
        self.assertEqual(v.fetches, 1)

    def test_http_json_request_shape(self):
        seen = {}

        class Resp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def fake_urlopen(req, timeout=None):
            seen["req"], seen["timeout"] = req, timeout
            return Resp(b'{"name": "x"}')

        with mock.patch.object(VEO, "_gcloud_token", return_value="TOK"), mock.patch.object(VEO.urllib.request, "urlopen", fake_urlopen):
            self.assertEqual(VEO._http_json("https://u/", "projX", {"a": 1}), {"name": "x"})
        req = seen["req"]
        self.assertEqual(req.full_url, "https://u/")
        self.assertEqual(json.loads(req.data), {"a": 1})
        h = {k.lower(): v for k, v in req.header_items()}
        self.assertEqual(h["authorization"], "Bearer TOK")
        self.assertEqual(h["x-goog-user-project"], "projX")
        self.assertEqual(h["content-type"], "application/json")
        self.assertEqual(seen["timeout"], 120)

    def test_http_json_error_wrapping(self):
        err = urllib.error.HTTPError("https://u/", 403, "Forbidden", {}, io.BytesIO(b"x" * 2000))
        with mock.patch.object(VEO, "_gcloud_token", return_value="T"), \
                mock.patch.object(VEO.urllib.request, "urlopen", side_effect=err):
            with self.assertRaises(RuntimeError) as cm:
                VEO._http_json("https://u/", "p", {})
        self.assertEqual(str(cm.exception), "Vertex HTTP 403: " + "x" * 1500)

    def test_gcloud_token_strips_output(self):
        with mock.patch.object(VEO.subprocess, "check_output", return_value="  tok123\n") as co:
            self.assertEqual(VEO._gcloud_token(), "tok123")
        co.assert_called_once_with(["gcloud", "auth", "print-access-token"], text=True)


# ----------------------------------------------------------------------------------------------- blowout_gate
def make_img(path, size=(100, 100), fill=(100, 100, 100), n_clipped=0, clip=(255, 255, 255), mode="RGB"):
    im = Image.new("RGB", size, fill)
    px = im.load()
    w = size[0]
    for i in range(n_clipped):
        px[i % w, i // w] = clip
    if mode != "RGB":
        im = im.convert(mode)
    im.save(path)
    return Path(path)


class BlowoutBoundaries(Base):
    def p(self, name="i.png", **kw):
        return make_img(self.root / name, **kw)

    def test_share_boundary_and_exit_codes(self):
        for n, want in ((0, 0), (5, 0), (6, 2)):
            with self.subTest(n=n):
                img = self.p(n_clipped=n)
                rc, out, err = call(BLOW, [img])
                self.assertEqual(rc, want)
                res = json.loads(out)
                self.assertEqual((res["ok"], res["clipped_pixels"], res["evaluated_pixels"]), (n <= 5, n, 10000))
                self.assertEqual((res["threshold"], res["max_share"]), (250, 0.0005))
                self.assertEqual(res["clipped_white_share"], round(n / 10000, 6))
                if want:
                    self.assertEqual(err, "BLOWOUT FAIL: clipped_white_share=0.000600 > max_share=0.000500; re-light or cap albedo before handoff.\n")
                else:
                    self.assertEqual(err, "")
        self.assertEqual(call(BLOW, [self.p(n_clipped=100), "--max-share", "0.01"])[0], 0)
        self.assertEqual(call(BLOW, [self.p(n_clipped=101), "--max-share", "0.01"])[0], 2)
        self.assertEqual(call(BLOW, [self.p(n_clipped=1), "--max-share", "0"])[0], 2)
        self.assertEqual(call(BLOW, [self.p(n_clipped=0), "--max-share", "0"])[0], 0)
        self.assertEqual(call(BLOW, [self.p(n_clipped=10000), "--max-share", "1"])[0], 0)
        self.assertEqual(call(BLOW, [self.p(n_clipped=9999), "--max-share", "0.9999"])[0], 0)
        self.assertEqual(call(BLOW, [self.p(n_clipped=9999), "--max-share", "0.9998"])[0], 2)
        self.assertEqual(call(BLOW, [self.p(n_clipped=10000), "--max-share", "0.9999"])[0], 2)

    def test_threshold_is_inclusive_and_per_channel(self):
        base = dict(size=(10, 10))
        self.assertEqual(BLOW.gate(self.p(fill=(250, 250, 250), **base))["clipped_pixels"], 100)
        self.assertEqual(BLOW.gate(self.p(fill=(249, 249, 249), **base))["clipped_pixels"], 0)
        for ch in range(3):
            c = [250, 250, 250]
            c[ch] = 249
            with self.subTest(ch=ch):
                self.assertEqual(BLOW.gate(self.p(fill=tuple(c), **base))["clipped_pixels"], 0)
            c = [100, 100, 100]
            c[ch] = 255
            self.assertEqual(BLOW.gate(self.p(fill=tuple(c), **base))["clipped_pixels"], 0)
        for th, want in ((200, 100), (201, 0), (0, 100), (1, 100)):
            with self.subTest(th=th):
                self.assertEqual(BLOW.gate(self.p(fill=(200, 200, 200), **base), threshold=th)["clipped_pixels"], want)
        self.assertEqual(BLOW.gate(self.p(fill=(255, 255, 255), **base), threshold=255)["clipped_pixels"], 100)
        self.assertEqual(BLOW.gate(self.p(fill=(254, 255, 255), **base), threshold=255)["clipped_pixels"], 0)
        self.assertEqual(call(BLOW, [self.p(n_clipped=6, clip=(250, 250, 250)), "--threshold", "250"])[0], 2)
        self.assertEqual(call(BLOW, [self.p(n_clipped=6, clip=(249, 249, 249)), "--threshold", "250"])[0], 0)
        self.assertEqual(call(BLOW, [self.p(n_clipped=6, clip=(240, 240, 240)), "--threshold", "240"])[0], 2)

    def test_argument_validation(self):
        img = self.p()
        for kw in (dict(threshold=-1), dict(threshold=256), dict(max_share=-0.0001), dict(max_share=1.0001)):
            with self.subTest(kw=kw):
                with self.assertRaises(ValueError):
                    BLOW.gate(img, **kw)
        BLOW.gate(img, threshold=0, max_share=0.0)
        BLOW.gate(img, threshold=255, max_share=1.0)
        for argv in (["--threshold", "256"], ["--threshold", "-1"], ["--max-share", "1.5"], ["--max-share", "-0.1"]):
            rc, out, err = call(BLOW, [img] + argv)
            self.assertEqual((rc, out), (1, ""))
            self.assertTrue(err.startswith("blowout_gate error: "))
        rc, out, err = call(BLOW, [self.root / "gone.png"])
        self.assertEqual((rc, out), (1, ""))
        self.assertIn("image not found", err)
        self.assertEqual(call(BLOW, [img, "--threshold", "0"])[0], 2)    # everything is clipped at 0
        self.assertEqual(call(BLOW, [img, "--threshold", "255", "--max-share", "1.0"])[0], 0)
        self.assertEqual(call(BLOW, [])[0], 2)

    def test_mask_semantics(self):
        img = self.p(n_clipped=100)                                       # first 1 row blown (100 px)
        m = Image.new("L", (100, 100), 0)
        px = m.load()
        for x in range(100):
            px[x, 0] = 128
        m.save(self.root / "m128.png")
        res = BLOW.gate(img, mask_path=self.root / "m128.png")
        self.assertEqual((res["ok"], res["clipped_pixels"], res["evaluated_pixels"]), (True, 0, 9900))
        for x in range(100):
            px[x, 0] = 127
        m.save(self.root / "m127.png")
        res = BLOW.gate(img, mask_path=self.root / "m127.png")
        self.assertEqual((res["ok"], res["clipped_pixels"], res["evaluated_pixels"]), (False, 100, 10000))
        for x in range(100):
            px[x, 0] = 255
        m.save(self.root / "m255.png")
        self.assertEqual(call(BLOW, [img, "--mask", self.root / "m255.png"])[0], 0)
        rc, out, err = call(BLOW, [img, "--mask", self.root / "nomask.png"])
        self.assertEqual((rc, out), (1, ""))
        self.assertIn("mask not found", err)
        Image.new("L", (100, 99), 0).save(self.root / "bad.png")
        rc, out, err = call(BLOW, [img, "--mask", self.root / "bad.png"])
        self.assertEqual((rc, out), (1, ""))
        self.assertIn("mask dimensions", err)
        img2 = self.p("wide.png", size=(40, 20))
        Image.new("L", (20, 40), 0).save(self.root / "tr.png")
        self.assertEqual(call(BLOW, [img2, "--mask", self.root / "tr.png"])[0], 1)
        Image.new("L", (40, 20), 0).save(self.root / "ok.png")
        self.assertEqual(call(BLOW, [img2, "--mask", self.root / "ok.png"])[0], 0)

    def test_fully_masked_image_passes_with_zero_stats(self):
        img = self.p(n_clipped=10000)
        Image.new("L", (100, 100), 255).save(self.root / "all.png")
        res = BLOW.gate(img, mask_path=self.root / "all.png")
        self.assertEqual((res["ok"], res["clipped_pixels"], res["evaluated_pixels"], res["clipped_white_share"],
                          res["mean_luma"], res["p99_luma"]), (True, 0, 0, 0.0, 0.0, 0.0))

    def test_luma_stats_and_rounding(self):
        for color, want in (((255, 0, 0), 54.213), ((0, 255, 0), 182.376), ((0, 0, 255), 18.411), ((100, 200, 50), 167.91)):
            res = BLOW.gate(self.p(fill=color, size=(4, 4)), threshold=255)
            self.assertEqual((res["mean_luma"], res["p99_luma"]), (want, want), color)
        res = BLOW.gate(self.p(n_clipped=1))                              # 99 mid + 1 white
        self.assertEqual(res["mean_luma"], 100.016)      # 100 + 155/10000
        self.assertEqual(res["p99_luma"], 100.0)
        res = BLOW.gate(self.p(fill=(0, 0, 0), n_clipped=5000), max_share=1.0)   # half black half white
        self.assertEqual(res["mean_luma"], 127.5)
        self.assertEqual(res["p99_luma"], 255.0)
        res = BLOW.gate(self.p(size=(3, 1), n_clipped=1, fill=(0, 0, 0)), max_share=1.0)
        self.assertEqual(res["clipped_white_share"], 0.333333)
        self.assertEqual(res["mean_luma"], 85.0)
        # masked pixels are excluded from luma stats too
        m = Image.new("L", (100, 100), 0)
        for x in range(100):
            for y in range(50):
                m.putpixel((x, y), 255)
        m.save(self.root / "half.png")
        res = BLOW.gate(self.p(fill=(0, 0, 0), n_clipped=6000), mask_path=self.root / "half.png", max_share=1.0)
        self.assertEqual((res["mean_luma"], res["evaluated_pixels"], res["clipped_pixels"]), (51.0, 5000, 1000))
        self.assertEqual(res["p99_luma"], 255.0)

    def test_non_rgb_inputs_are_converted(self):
        for mode in ("L", "RGBA"):
            res = BLOW.gate(self.p(f"{mode}.png", fill=(255, 255, 255), size=(5, 5), mode=mode), max_share=1.0)
            self.assertEqual(res["clipped_pixels"], 25, mode)

    def test_preview_overlay_pixels(self):
        out = self.root / "a" / "b"
        img = make_img(self.root / "p.png", size=(400, 100), fill=(100, 100, 100))
        im = Image.open(img).convert("RGB")
        im.putpixel((10, 50), (255, 255, 255))
        im.putpixel((11, 50), (200, 200, 200))
        im.save(img)
        mk = Image.new("L", (400, 100), 0)
        mk.putpixel((11, 50), 255)
        mk.save(self.root / "pm.png")
        res = BLOW.gate(img, out_dir=out, mask_path=self.root / "pm.png", max_share=1.0)
        self.assertEqual(res["preview"], str(out / "blowout_map.png"))
        pv = Image.open(res["preview"]).convert("RGB")
        self.assertEqual(pv.size, (400, 100))
        self.assertEqual(pv.getpixel((10, 50)), (255, 0, 128))          # clipped -> magenta
        self.assertEqual(pv.getpixel((9, 50)), (45, 45, 45))            # 100 * 0.45
        self.assertEqual(pv.getpixel((11, 50)), (31, 31, 31))           # 200 * 0.45 * 0.35 ignored
        self.assertEqual(pv.getpixel((200, 90)), (45, 45, 45))
        self.assertEqual(pv.getpixel((3, 3)), (12, 12, 16))
        self.assertEqual(pv.getpixel((3, 24)), (12, 12, 16))
        self.assertEqual(pv.getpixel((3, 25)), (45, 45, 45))
        self.assertNotIn("preview", BLOW.gate(img, max_share=1.0))

    def test_preview_header_box_width(self):
        res = BLOW.gate(make_img(self.root / "n.png", size=(120, 60)), out_dir=self.root / "pv")
        pv = Image.open(res["preview"]).convert("RGB")
        self.assertEqual(pv.getpixel((119, 3)), (12, 12, 16))
        self.assertEqual(pv.getpixel((60, 40)), (45, 45, 45))
        res = BLOW.gate(make_img(self.root / "w.png", size=(600, 60)), out_dir=self.root / "pv2")
        pv = Image.open(res["preview"]).convert("RGB")
        self.assertEqual(pv.getpixel((330, 3)), (12, 12, 16))
        self.assertEqual(pv.getpixel((345, 3)), (45, 45, 45))

    def test_script_exit_codes(self):
        s = str(HERE / "blowout_gate.py")
        img = self.p(n_clipped=6)
        r = subprocess.run([sys.executable, s, str(img)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertIs(json.loads(r.stdout)["ok"], False)
        r = subprocess.run([sys.executable, s, str(self.p(n_clipped=5))], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0)
        r = subprocess.run([sys.executable, s, str(self.root / "no.png")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)


# ----------------------------------------------------------------------------------------------- skill_preflight
PF = HERE / "skill_preflight.py"
SP = _load("skill_preflight")


def pf(*a):
    return subprocess.run([sys.executable, str(PF), *[str(x) for x in a]], capture_output=True, text=True)


class PreflightBoundaries(Base):
    def setUp(self):
        super().setUp()
        self.lib = self.root / "lib"
        self.rec = self.root / "r.jsonl"
        self.m = self.module("blender.gate.crop")

    def module(self, sid, impl="print(1)\n"):
        m = self.lib / sid
        (m / "impl").mkdir(parents=True, exist_ok=True)
        (m / "skill.contract.json").write_text(json.dumps({"id": sid, "version": "1"}))
        (m / "impl" / "run.py").write_text(impl)
        return m

    def sha_of(self, m):
        return SP.module_sha(m)

    def receipt(self, *skills, domain="blender", task="t"):
        return {"task_id": task, "domain": domain, "method": "forced",
                "skills": [{"id": i, "version": "1", "content_sha256": s} for i, s in skills]}

    def put(self, *rows, raw=None):
        self.rec.write_text(raw if raw is not None else "".join(json.dumps(r) + "\n" for r in rows))

    def go(self, domain="blender", *extra):
        return pf("--domain", domain, "--receipts", self.rec, "--lib-root", self.lib, *extra)

    def test_gated_domains_block_and_ungated_pass(self):
        for dom in ("blender", "threejs", "godot", "video", "generative-video", "veo", "fframes"):
            with self.subTest(dom=dom):
                r = self.go(dom)
                self.assertEqual(r.returncode, 4)
                self.assertEqual(r.stdout, json.dumps({"domain": dom, "result": "NO_SKILL_RECEIPT"}, sort_keys=True) + "\n")
        for dom in ("sme", "still", "web", "Blender", "", "3d"):
            with self.subTest(dom=dom):
                r = self.go(dom)
                self.assertEqual(r.returncode, 0)
                self.assertEqual(json.loads(r.stdout), {"result": "not_gated", "domain": dom})
        r = self.go("sme", "--waive", "why")                 # ungated wins over waiver
        self.assertEqual(json.loads(r.stdout), {"result": "not_gated", "domain": "sme"})

    def test_waiver_only_for_gated_and_non_empty(self):
        r = self.go("veo", "--waive", "owner ok")
        self.assertEqual((r.returncode, json.loads(r.stdout)), (0, {"result": "waived", "domain": "veo", "waiver": "owner ok"}))
        self.assertEqual(self.go("veo", "--waive", "").returncode, 4)

    def test_valid_receipt_ok_and_output(self):
        self.put(self.receipt(("blender.gate.crop", self.sha_of(self.m)), task="task-9"))
        r = self.go()
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout, json.dumps({"domain": "blender", "result": "ok", "task_id": "task-9"}, sort_keys=True) + "\n")

    def test_receipt_matching_rules(self):
        good = self.sha_of(self.m)
        other = self.module("blender.gate.other", "print(2)\n")
        og = self.sha_of(other)
        cases = [
            ("wrong sha", [self.receipt(("blender.gate.crop", "0" * 64))], 4),
            ("wrong domain", [self.receipt(("blender.gate.crop", good), domain="godot")], 4),
            ("no skills", [{"task_id": "t", "domain": "blender", "skills": []}], 4),
            ("missing skills key", [{"task_id": "t", "domain": "blender"}], 4),
            ("unknown skill id", [self.receipt(("blender.gate.nope", good))], 4),
            ("bad then good", [self.receipt(("blender.gate.crop", "0" * 64)), self.receipt(("blender.gate.crop", good), task="t2")], 0),
            ("good then bad", [self.receipt(("blender.gate.crop", good)), self.receipt(("blender.gate.crop", "1" * 64))], 0),
            ("two skills both good", [self.receipt(("blender.gate.crop", good), ("blender.gate.other", og))], 0),
            ("two skills, first bad", [self.receipt(("blender.gate.crop", "0" * 64), ("blender.gate.other", og))], 4),
            ("two skills, second bad", [self.receipt(("blender.gate.crop", good), ("blender.gate.other", "0" * 64))], 4),
            ("crossed shas", [self.receipt(("blender.gate.crop", og))], 4),
        ]
        for label, rows, want in cases:
            with self.subTest(label=label):
                self.put(*rows)
                self.assertEqual(self.go().returncode, want)
        self.put(self.receipt(("blender.gate.crop", "0" * 64)), self.receipt(("blender.gate.crop", good), task="t2"))
        self.assertEqual(json.loads(self.go().stdout)["task_id"], "t2")
        self.put(raw="\n   \n" + json.dumps(self.receipt(("blender.gate.crop", good))) + "\n\n")
        self.assertEqual(self.go().returncode, 0)
        self.rec.unlink()
        self.assertEqual(self.go().returncode, 4)                      # missing receipts file == no receipts
        self.put(raw="")
        self.assertEqual(self.go().returncode, 4)

    def test_invalid_input_exit_2(self):
        self.put(raw="{broken\n")
        r = self.go()
        self.assertEqual((r.returncode, r.stdout), (2, ""))
        self.assertIn("invalid input", r.stderr)
        for bad in ({"domain": "blender", "skills": [{"version": "1"}]}, {"domain": "blender", "skills": 5}):
            self.put(bad)
            self.assertEqual(self.go().returncode, 2, bad)
        self.put(self.receipt(("blender.gate.crop", self.sha_of(self.m))))
        (self.lib / "blender.gate.other").mkdir()
        (self.lib / "blender.gate.other" / "skill.contract.json").write_text("{not json")
        self.assertEqual(self.go().returncode, 2)
        self.assertEqual(pf("--receipts", self.rec, "--lib-root", self.lib).returncode, 2)
        self.assertEqual(pf("--domain", "blender", "--lib-root", self.lib).returncode, 2)
        self.assertEqual(pf("--domain", "blender", "--receipts", self.rec).returncode, 2)

    def test_hash_ignores_status_content_sha_key_order_and_excluded_dirs(self):
        self.put(self.receipt(("blender.gate.crop", self.sha_of(self.m))))
        self.assertEqual(self.go().returncode, 0)
        contract = self.m / "skill.contract.json"
        contract.write_text(json.dumps({"version": "1", "status": "approved", "id": "blender.gate.crop", "content_sha256": "zz"}))
        self.assertEqual(self.go().returncode, 0)                      # status/content_sha256 excluded, key order irrelevant
        for rel in ("receipts/x.json", "tests/t.py", "impl/tests/t.py", "__pycache__/a.pyc", "impl/__pycache__/b.pyc"):
            f = self.m / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text("ignored")
            with self.subTest(rel=rel):
                self.assertEqual(self.go().returncode, 0)

    def test_hash_covers_everything_else(self):
        good = self.sha_of(self.m)
        self.put(self.receipt(("blender.gate.crop", good)))
        edits = {
            "new file": lambda: (self.m / "impl" / "extra.py").write_text("x"),
            "impl edit": lambda: (self.m / "impl" / "run.py").write_text("print(3)\n"),
            "contract version": lambda: (self.m / "skill.contract.json").write_text(json.dumps({"id": "blender.gate.crop", "version": "2"})),
            "SKILL.md": lambda: (self.m / "SKILL.md").write_text("doc"),
            "fixtures": lambda: ((self.m / "fixtures").mkdir(), (self.m / "fixtures" / "f.json").write_text("{}")),
        }
        for label, edit in edits.items():
            with self.subTest(label=label):
                edit()
                self.assertEqual(self.go().returncode, 4)
                self.assertNotEqual(self.sha_of(self.m), good)
                (self.m / "skill.contract.json").write_text(json.dumps({"id": "blender.gate.crop", "version": "1"}))
                (self.m / "impl" / "run.py").write_text("print(1)\n")
                for extra in (self.m / "impl" / "extra.py", self.m / "SKILL.md", self.m / "fixtures" / "f.json"):
                    if extra.exists():
                        extra.unlink()
                if (self.m / "fixtures").exists():
                    (self.m / "fixtures").rmdir()
                self.assertEqual(self.go().returncode, 0)

    def test_hash_golden_and_path_name_binding(self):
        m = self.root / "g" / "mod"
        (m / "impl").mkdir(parents=True)
        (m / "impl" / "a.py").write_text("A")
        (m / "skill.contract.json").write_text(json.dumps({"id": "g", "z": 1, "a": 2, "status": "x", "content_sha256": "y"}))
        h = hashlib.sha256()
        h.update(b"impl/a.py\0A\0")
        h.update(b"skill.contract.json\0" + json.dumps({"a": 2, "id": "g", "z": 1}).encode() + b"\0")
        self.assertEqual(SP.module_sha(m), h.hexdigest())
        before = SP.module_sha(m)
        (m / "impl" / "a.py").rename(m / "impl" / "b.py")
        self.assertNotEqual(SP.module_sha(m), before)             # relative path is hashed


# --------------------------------------------------------------------------- round-2 survivor kills
def _exact_slack_cap(est: float) -> float:
    """A cap with cap + 1e-6 == est exactly, so `>` vs `>=` on the slack boundary is observable."""
    import math
    c = est - 1e-6
    for _ in range(64):
        if c + 1e-6 == est:
            return c
        c = math.nextafter(c, math.inf if c + 1e-6 < est else -math.inf)
    raise AssertionError("no exact slack cap")


class RequiredArgs(Base):
    """A missing required flag is a usage error (exit 2), not a crash deeper in the gate."""

    def test_verify_init_requires_run_dir_and_domain(self):
        d = self.root / "r"
        for argv in (["init", "--domain", "web", "--budget-cap-usd", 1],
                     ["init", "--run-dir", d, "--budget-cap-usd", 1]):
            with self.subTest(argv=argv):
                self.assertEqual(call(VR, argv)[0], 2)
                self.assertFalse((d / "RUN.json").exists())

    def test_preflight_requires_lib_root(self):
        r = pf("--domain", "blender", "--receipts", self.root / "none.jsonl")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("--lib-root", r.stderr)


class SlackBoundaries(VR_Base):
    def test_verify_budget_exactly_at_cap_plus_slack_passes(self):
        est = 1.0 + 3e-7
        self.seed(cap=1.0)
        cap = _exact_slack_cap(est)
        self.wj("BUDGET.json", {"budget_cap_usd": cap, "spent_usd": 0.0})
        rc, rep, _ = self.pre(repr(est))
        self.assertEqual((rc, rep["failed"]), (0, []))


class VeoSlackAndDefaults(VeoBase):
    def test_veo_budget_exactly_at_cap_plus_slack_passes(self):
        est = VEO.estimate_cost_usd("veo-3.1-fast-generate-001", 6, True)
        self.set_budget(spent=0.0, cap=_exact_slack_cap(est))
        rc, out, err = self.runner("--dry-run", model="veo-3.1-fast-generate-001", duration=6)
        self.assertEqual(rc, 0, err)

    def test_default_poll_timeout_is_600s(self):
        # 15 s per poll: 600 s allows exactly 41 fetches before the deadline trips.
        v, c = FakeVertex(done_on=None), FakeClock()
        cp = mock.Mock()
        with mock.patch.object(VEO, "_http_json", v), mock.patch.object(VEO, "time", c), \
                mock.patch.object(VEO.subprocess, "check_call", cp), \
                self.assertRaisesRegex(TimeoutError, r"timed out after 600s"):
            self.runner()
        self.assertEqual(v.fetches, 41)
        cp.assert_not_called()

    def test_missing_image_names_the_file(self):
        gone = self.root / "gone.png"
        rc, out, err = self.runner("--image", gone, mode="i2v")
        self.assertEqual(rc, 1)
        e = json.loads(err)
        self.assertEqual(e["code"], "INVALID_PAYLOAD")
        self.assertEqual(e["error"], f"image not found: {gone}")


class AudioTargetsSource(VR_Base):
    def test_reference_file_is_the_source_of_truth(self):
        """Loudness and denied voices come from references/audio-targets.json, not the built-in fallback."""
        self.seed()
        custom = self.root / "audio-targets.json"
        custom.write_text(json.dumps({"integrated_lufs": -23.0, "lufs_tolerance": 1.0, "true_peak_max_dbtp": -1.0,
                                      "voice_deny": ["custom-bot"]}))
        with mock.patch.object(VR, "AUDIO_TARGETS_PATH", custom):
            self.assertEqual(self.done()[1]["failed"], ["AUDIO_LUFS_OUT_OF_RANGE:-14.2"])
            self.wj("audio_receipt.json", {"integrated_lufs": -23.0, "true_peak_dbtp": -1.8})
            self.w("AUDIO.md", "voice: kokoro\n")                     # only denied by the fallback list
            self.assertEqual(self.done()[0], 0)
            self.w("AUDIO.md", "voice: custom-bot\n")
            self.assertEqual(self.done()[1]["failed"], ["DENIED_VOICE_USED:custom-bot"])


if __name__ == "__main__":
    unittest.main()

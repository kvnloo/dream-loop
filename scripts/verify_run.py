#!/usr/bin/env python3
"""Fail-closed Dream-Loop run, pre-generate spend, and done-gate verifier.

Prevents agents from skipping TARGET.json, EXAMPLES_LOG.md, calibrated rubrics,
deterministic gates, swapped blind critics, USD budget caps, or audio provenance.

Subcommands:
  verify_run.py init         --run-dir .dream-loop --domain generative-video --budget-cap-usd 100
  verify_run.py pre-generate --run-dir .dream-loop --provider veo --est-usd 4.8
  verify_run.py done         --run-dir .dream-loop [--deliverable final.mp4]

Exit codes (aligned with scripts/gates.json):
  0 = PASS
  1 = INVALID_INPUT
  3 = WAIVED (WAIVER.json present; never treated as clean exit 0)
  4 = MISSING_RECEIPT
  5 = RECEIPT_MISMATCH
  6 = GATE_FAILED (including BUDGET_EXCEEDED or AUDIO_POLICY_FAIL)
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import re
import secrets
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent
AUDIO_TARGETS_PATH = SKILL_ROOT / "references" / "audio-targets.json"
VALID_DOMAINS = {"still", "web", "3d", "game", "video", "fframes", "generative-video"}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _load_audio_targets() -> dict:
    if AUDIO_TARGETS_PATH.is_file():
        return _load_json(AUDIO_TARGETS_PATH)
    return {
        "integrated_lufs": -14.0,
        "lufs_tolerance": 1.0,
        "true_peak_max_dbtp": -1.5,
        "voice_deny": ["kokoro", "edge-tts", "kyutai-1.6b", "unnamed-synth"],
    }


def _resolve_ref(run_dir: Path, raw: str) -> Path:
    p = Path(raw)
    if p.is_absolute():
        return p
    cand = run_dir / p
    if cand.exists():
        return cand
    return run_dir.parent / p


def _check_target(run_dir: Path, missing: list[str], failed: list[str]) -> str | None:
    tp = run_dir / "TARGET.json"
    if not tp.is_file():
        missing.append("TARGET.json")
        return None
    try:
        td = _load_json(tp)
    except (OSError, ValueError):
        failed.append("TARGET_JSON_INVALID")
        return None
    raw_path = td.get("path") or td.get("target_path")
    want_sha = td.get("sha256") or td.get("target_sha256")
    if not raw_path or not want_sha:
        failed.append("TARGET_JSON_MISSING_HASH_OR_PATH")
        return None
    img = _resolve_ref(run_dir, str(raw_path))
    if not img.is_file():
        missing.append(f"target_file:{raw_path}")
        return None
    actual = _sha256(img)
    if actual != want_sha:
        failed.append("TARGET_SHA256_MISMATCH")
        return None
    return actual


def _load_rounds(run_dir: Path, missing: list[str], failed: list[str]) -> list[dict]:
    rp = run_dir / "rounds.jsonl"
    if not rp.is_file():
        missing.append("rounds.jsonl")
        return []
    rows = []
    for idx, line in enumerate(rp.read_text(encoding="utf-8").splitlines(), 1):
        s = line.strip()
        if not s:
            continue
        try:
            rows.append(json.loads(s))
        except ValueError:
            failed.append(f"ROUNDS_JSONL_LINE_{idx}_INVALID")
    if not rows:
        missing.append("rounds.jsonl:empty")
    return rows


def _check_budget(run_dir: Path, extra_usd: float, missing: list[str], failed: list[str]) -> dict:
    bp = run_dir / "BUDGET.json"
    if not bp.is_file():
        missing.append("BUDGET.json")
        return {}
    try:
        bd = _load_json(bp)
    except (OSError, ValueError):
        failed.append("BUDGET_JSON_INVALID")
        return {}
    cap = float(bd.get("budget_cap_usd", -1))
    spent = float(bd.get("spent_usd", 0.0))
    if cap <= 0:
        failed.append("BUDGET_CAP_INVALID")
    elif spent + extra_usd > cap + 1e-6:
        failed.append(f"BUDGET_EXCEEDED:{spent + extra_usd:.2f}>{cap:.2f}")
    return bd


def _check_examples_and_rubric(run_dir: Path, domain: str, missing: list[str], failed: list[str]) -> None:
    if domain in {"generative-video", "video", "fframes"}:
        ex = run_dir / "EXAMPLES_LOG.md"
        if not ex.is_file() or len(ex.read_text(encoding="utf-8").strip()) < 40:
            missing.append("EXAMPLES_LOG.md")
        else:
            txt = ex.read_text(encoding="utf-8")
            if not re.search(r"(https?://|github\.com|\.ipynb|references/|launch-videos)", txt):
                failed.append("EXAMPLES_LOG_NO_PRIMARY_SOURCES")
        rub = run_dir / "RUBRIC.md"
        if not rub.is_file() or len(rub.read_text(encoding="utf-8").strip()) < 40:
            missing.append("RUBRIC.md")


def _check_round_receipts(run_dir: Path, rows: list[dict], require_judges: bool, missing: list[str], failed: list[str]) -> str | None:
    passed_keyframe_sha: str | None = None
    has_verified_judge = False
    for r in rows:
        receipts = r.get("receipts") or {}
        if not isinstance(receipts, dict) or not receipts:
            continue
        gate_ok = False
        for key in ("prefilter", "cinema_slop", "blowout"):
            raw = receipts.get(key)
            if not raw:
                continue
            p = _resolve_ref(run_dir, str(raw))
            if not p.is_file():
                missing.append(f"receipt:{key}:{raw}")
                continue
            try:
                rd = _load_json(p)
            except (OSError, ValueError):
                failed.append(f"RECEIPT_INVALID:{key}")
                continue
            if rd.get("ok") is True:
                gate_ok = True
            else:
                failed.append(f"GATE_REJECTED:{key}")
        if gate_ok and r.get("candidate_sha256"):
            passed_keyframe_sha = str(r["candidate_sha256"])

        if require_judges:
            comp = receipts.get("compare_sheet")
            if comp and not _resolve_ref(run_dir, str(comp)).is_file():
                missing.append(f"compare_sheet:{comp}")
            jref = receipts.get("judges")
            if jref:
                jp = _resolve_ref(run_dir, str(jref))
                if not jp.is_file():
                    missing.append(f"judges:{jref}")
                else:
                    try:
                        jd = _load_json(jp)
                    except (OSError, ValueError):
                        failed.append("JUDGES_MANIFEST_INVALID")
                        continue
                    note = str(jd.get("note", "")).lower()
                    if "not persisted" in note or "not saved" in note:
                        failed.append("CRITIC_VERDICTS_NOT_PERSISTED")
                        continue
                    swapped = int(jd.get("swapped_orders", 0))
                    null_ok = str(jd.get("null_pair_result", "")).lower() in {"tie/tie", "pass"}
                    verdicts = jd.get("verdicts") or []
                    if swapped >= 2 and null_ok and len(verdicts) >= 2:
                        has_verified_judge = True
                    else:
                        failed.append("BLIND_JUDGE_PROTOCOL_INCOMPLETE")

    if passed_keyframe_sha is None:
        missing.append("passing_still_or_gate_round")
    if require_judges and not has_verified_judge:
        missing.append("verified_swapped_blind_judge_manifest")
    return passed_keyframe_sha


def _check_video_done(run_dir: Path, deliverable: Path | None, missing: list[str], failed: list[str]) -> None:
    watch = run_dir / "WATCH.md"
    if not watch.is_file():
        missing.append("WATCH.md")
    else:
        wtxt = watch.read_text(encoding="utf-8")
        if not re.search(r"\b\d+:\d{2}\b", wtxt):
            failed.append("WATCH_MD_MISSING_TIMESTAMPS")

    audio_md = run_dir / "AUDIO.md"
    if not audio_md.is_file():
        missing.append("AUDIO.md")
    else:
        atxt = audio_md.read_text(encoding="utf-8").lower()
        targets = _load_audio_targets()
        if "stand-in synth" in atxt or "placeholder synth" in atxt:
            failed.append("AUDIO_PLACEHOLDER_SYNTH_FORBIDDEN")
        for denied in targets.get("voice_deny", []):
            if f"used: {denied}" in atxt or f"voice: {denied}" in atxt:
                failed.append(f"DENIED_VOICE_USED:{denied}")

    ar = run_dir / "audio_receipt.json"
    if not ar.is_file():
        missing.append("audio_receipt.json")
    else:
        try:
            ad = _load_json(ar)
        except (OSError, ValueError):
            failed.append("AUDIO_RECEIPT_INVALID")
            return
        targets = _load_audio_targets()
        lufs = ad.get("integrated_lufs")
        dbtp = ad.get("true_peak_dbtp")
        if lufs is None or abs(float(lufs) - float(targets["integrated_lufs"])) > float(targets["lufs_tolerance"]):
            failed.append(f"AUDIO_LUFS_OUT_OF_RANGE:{lufs}")
        if dbtp is None or float(dbtp) > float(targets["true_peak_max_dbtp"]):
            failed.append(f"AUDIO_TRUE_PEAK_OVER:{dbtp}")

    if deliverable is not None and not deliverable.is_file():
        missing.append(f"deliverable:{deliverable}")


def cmd_init(args: argparse.Namespace) -> int:
    if args.domain not in VALID_DOMAINS:
        print(json.dumps({"ok": False, "error": f"invalid domain {args.domain}"}), file=sys.stderr)
        return 1
    if args.budget_cap_usd <= 0:
        print(json.dumps({"ok": False, "error": "budget_cap_usd must be > 0"}), file=sys.stderr)
        return 1
    run_dir: Path = args.run_dir
    run_dir.mkdir(parents=True, exist_ok=True)
    script_hashes = {}
    for name in ("prefilter_gate.py", "blowout_gate.py", "cinema_slop_gate.py", "verify_run.py", "veo_runner.py"):
        sp = SCRIPT_DIR / name
        if sp.is_file():
            script_hashes[name] = _sha256(sp)
    run_meta = {
        "schema": "dream-loop.run/1",
        "run_id": f"dl-{secrets.token_hex(6)}",
        "nonce": secrets.token_hex(12),
        "domain": args.domain,
        "budget_cap_usd": round(float(args.budget_cap_usd), 2),
        "created_at": _now_iso(),
        "script_sha256": script_hashes,
    }
    _write_json(run_dir / "RUN.json", run_meta)
    budget = {
        "schema": "dream-loop.budget/1",
        "budget_cap_usd": round(float(args.budget_cap_usd), 2),
        "spent_usd": 0.0,
        "calls": [],
    }
    _write_json(run_dir / "BUDGET.json", budget)
    print(json.dumps({"ok": True, "run": run_meta, "budget": budget}, indent=2))
    return 0


def cmd_pre_generate(args: argparse.Namespace) -> int:
    run_dir: Path = args.run_dir
    missing: list[str] = []
    failed: list[str] = []

    run_p = run_dir / "RUN.json"
    if not run_p.is_file():
        missing.append("RUN.json")
        run_meta = {}
    else:
        run_meta = _load_json(run_p)

    domain = str(run_meta.get("domain") or "generative-video")
    _check_target(run_dir, missing, failed)
    _check_examples_and_rubric(run_dir, domain, missing, failed)
    rows = _load_rounds(run_dir, missing, failed)
    kf_sha = _check_round_receipts(run_dir, rows, require_judges=False, missing=missing, failed=failed)
    budget = _check_budget(run_dir, float(args.est_usd), missing, failed)

    exit_code = 0
    if any("MISMATCH" in f for f in failed):
        exit_code = 5
    elif missing:
        exit_code = 4
    elif failed:
        exit_code = 6

    report = {
        "stage": "pre-generate",
        "ok": exit_code == 0,
        "exit_code": exit_code,
        "provider": args.provider,
        "est_usd": float(args.est_usd),
        "spent_usd": float(budget.get("spent_usd", 0.0)) if budget else None,
        "budget_cap_usd": float(budget.get("budget_cap_usd", 0.0)) if budget else None,
        "missing": missing,
        "failed": failed,
        "checked_at": _now_iso(),
    }
    _write_json(run_dir / "VERIFY.json", report)

    if exit_code == 0:
        ticket = {
            "schema": "dream-loop.generate-ticket/1",
            "nonce": run_meta["nonce"],
            "run_id": run_meta["run_id"],
            "provider": args.provider,
            "est_usd": round(float(args.est_usd), 4),
            "budget_cap_usd": budget["budget_cap_usd"],
            "approved_keyframe_sha256": kf_sha,
            "issued_at": _now_iso(),
        }
        _write_json(run_dir / "GENERATE_TICKET.json", ticket)
        report["ticket"] = str(run_dir / "GENERATE_TICKET.json")

    print(json.dumps(report, indent=2))
    return exit_code


def cmd_done(args: argparse.Namespace) -> int:
    run_dir: Path = args.run_dir
    missing: list[str] = []
    failed: list[str] = []

    if (run_dir / "WAIVER.json").is_file():
        waiver = _load_json(run_dir / "WAIVER.json")
        rep = {"stage": "done", "ok": False, "exit_code": 3, "waiver": waiver, "checked_at": _now_iso()}
        _write_json(run_dir / "VERIFY.json", rep)
        print(json.dumps(rep, indent=2))
        return 3

    run_p = run_dir / "RUN.json"
    if not run_p.is_file():
        missing.append("RUN.json")
        run_meta = {}
    else:
        run_meta = _load_json(run_p)

    domain = str(run_meta.get("domain") or "generative-video")
    _check_target(run_dir, missing, failed)
    _check_examples_and_rubric(run_dir, domain, missing, failed)
    rows = _load_rounds(run_dir, missing, failed)
    _check_round_receipts(run_dir, rows, require_judges=True, missing=missing, failed=failed)
    budget = _check_budget(run_dir, 0.0, missing, failed)

    is_video = domain in {"video", "fframes", "generative-video"} or (
        args.deliverable is not None and args.deliverable.suffix.lower() in {".mp4", ".mov", ".webm"}
    )
    if is_video:
        _check_video_done(run_dir, args.deliverable, missing, failed)

    exit_code = 0
    if any("MISMATCH" in f for f in failed):
        exit_code = 5
    elif missing:
        exit_code = 4
    elif failed:
        exit_code = 6

    report = {
        "stage": "done",
        "ok": exit_code == 0,
        "exit_code": exit_code,
        "domain": domain,
        "deliverable": str(args.deliverable) if args.deliverable else None,
        "deliverable_sha256": _sha256(args.deliverable) if args.deliverable and args.deliverable.is_file() else None,
        "spent_usd": float(budget.get("spent_usd", 0.0)) if budget else None,
        "budget_cap_usd": float(budget.get("budget_cap_usd", 0.0)) if budget else None,
        "missing": missing,
        "failed": failed,
        "checked_at": _now_iso(),
    }
    _write_json(run_dir / "VERIFY.json", report)
    print(json.dumps(report, indent=2))
    return exit_code


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init")
    p_init.add_argument("--run-dir", type=Path, required=True)
    p_init.add_argument("--domain", required=True)
    p_init.add_argument("--budget-cap-usd", type=float, required=True)

    p_pre = sub.add_parser("pre-generate")
    p_pre.add_argument("--run-dir", type=Path, required=True)
    p_pre.add_argument("--provider", required=True)
    p_pre.add_argument("--est-usd", type=float, required=True)

    p_done = sub.add_parser("done")
    p_done.add_argument("--run-dir", type=Path, required=True)
    p_done.add_argument("--deliverable", type=Path)

    args = p.parse_args(argv)
    if args.cmd == "init":
        return cmd_init(args)
    if args.cmd == "pre-generate":
        return cmd_pre_generate(args)
    return cmd_done(args)


if __name__ == "__main__":
    raise SystemExit(main())

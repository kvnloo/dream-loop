#!/usr/bin/env python3
"""Ticket-gated, budget-capped Vertex AI Veo 3.1 runner (1st-party Google SKUs only).

Replaces ad-hoc throwaway veo.py scripts. Supports all verified GA Vertex AI Veo 3.1 modes:
  - t2v        : text-to-video
  - i2v        : single starting frame (for tight macro/ma holds only)
  - first-last : first + last frame interpolation (image + lastFrame; 6s or 8s)
  - r2v        : reference-to-video (up to 3 asset referenceImages; requires 8s)

Refuses to spend without a valid GENERATE_TICKET.json from verify_run.py pre-generate
and refuses any call that would push BUDGET.json spent_usd above budget_cap_usd.
"""
from __future__ import annotations

import argparse
import base64
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import mimetypes
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX
    fcntl = None  # type: ignore[assignment]

# Conservative 1st-party Vertex AI Veo 3.1 list-rate USD/second estimates (with audio / without audio)
MODEL_RATES_USD_PER_SEC: dict[str, tuple[float, float]] = {
    "veo-3.1-lite-generate-001": (0.05, 0.03),
    "veo-3.1-fast-generate-001": (0.15, 0.10),
    "veo-3.1-generate-001": (0.40, 0.20),
}


def estimate_cost_usd(model: str, duration_s: int, generate_audio: bool) -> float:
    with_audio, no_audio = MODEL_RATES_USD_PER_SEC.get(model, (0.40, 0.20))
    rate = with_audio if generate_audio else no_audio
    return round(rate * duration_s, 4)


def _encode_image(path: Path) -> dict:
    if not path.is_file():
        raise FileNotFoundError(f"image not found: {path}")
    mime, _ = mimetypes.guess_type(str(path))
    if mime not in {"image/png", "image/jpeg", "image/webp"}:
        mime = "image/png"
    return {
        "bytesBase64Encoded": base64.b64encode(path.read_bytes()).decode("ascii"),
        "mimeType": mime,
    }


def build_payload(
    mode: str,
    prompt: str,
    duration_s: int,
    resolution: str,
    aspect_ratio: str,
    generate_audio: bool,
    storage_uri: str,
    negative_prompt: str | None = None,
    image_path: Path | None = None,
    last_frame_path: Path | None = None,
    ref_images: list[Path] | None = None,
    seed: int | None = None,
) -> dict:
    if mode not in {"t2v", "i2v", "first-last", "r2v"}:
        raise ValueError(f"unsupported mode: {mode}")
    if duration_s not in {4, 6, 8}:
        raise ValueError(f"duration must be 4, 6, or 8 seconds (got {duration_s})")
    if resolution not in {"720p", "1080p", "4k"}:
        raise ValueError(f"unsupported resolution: {resolution}")

    instance: dict = {"prompt": prompt.strip()}
    if negative_prompt:
        instance["negativePrompt"] = negative_prompt.strip()

    if mode == "i2v":
        if image_path is None:
            raise ValueError("i2v mode requires --image")
        instance["image"] = _encode_image(image_path)
    elif mode == "first-last":
        if image_path is None or last_frame_path is None:
            raise ValueError("first-last mode requires both --image and --last-frame")
        if ref_images:
            raise ValueError("Veo 3.1 does not allow combining referenceImages with lastFrame")
        if duration_s not in {6, 8}:
            raise ValueError("first-last interpolation requires duration 6 or 8 seconds")
        instance["image"] = _encode_image(image_path)
        instance["lastFrame"] = _encode_image(last_frame_path)
    elif mode == "r2v":
        refs = ref_images or []
        if not (1 <= len(refs) <= 3):
            raise ValueError("r2v mode requires 1 to 3 --ref-image paths")
        if last_frame_path is not None:
            raise ValueError("Veo 3.1 does not allow combining referenceImages with lastFrame")
        if duration_s != 8:
            raise ValueError("r2v referenceImages mode requires duration_s=8")
        instance["referenceImages"] = [
            {"referenceType": "asset", "image": _encode_image(p)} for p in refs
        ]

    params: dict = {
        "aspectRatio": aspect_ratio,
        "durationSeconds": duration_s,
        "sampleCount": 1,
        "generateAudio": bool(generate_audio),
        "resolution": resolution,
        "storageUri": storage_uri,
        "personGeneration": "allow_adult",
    }
    if seed is not None:
        params["seed"] = int(seed)

    return {"instances": [instance], "parameters": params}


@contextmanager
def _budget_lock(run_dir: Path):
    lock_p = run_dir / ".budget.lock"
    lock_p.parent.mkdir(parents=True, exist_ok=True)
    with lock_p.open("a+", encoding="utf-8") as fh:
        if fcntl is not None:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            if fcntl is not None:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def _entry_key(entry: dict) -> tuple[str, str, str, str]:
    return (
        str(entry.get("name", "")),
        str(entry.get("timestamp", "")),
        str(entry.get("gcs_uri", "")),
        str(entry.get("local_out", "")),
    )


def _load_reconciled_budget(run_dir: Path) -> dict:
    budget_p = run_dir / "BUDGET.json"
    budget = json.loads(budget_p.read_text(encoding="utf-8"))
    calls = list(budget.get("calls") or [])
    seen = {_entry_key(c) for c in calls}
    receipts_p = run_dir / "VEO_RECEIPTS.jsonl"
    if receipts_p.is_file():
        for line in receipts_p.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if not s:
                continue
            try:
                rec = json.loads(s)
            except ValueError:
                continue
            k = _entry_key(rec)
            if k not in seen:
                calls.append(rec)
                seen.add(k)
    budget["calls"] = calls
    calls_sum = round(sum(float(c.get("est_usd", 0.0)) for c in calls), 4)
    budget["spent_usd"] = round(max(float(budget.get("spent_usd", 0.0)), calls_sum), 4)
    return budget


def record_spend_atomic(run_dir: Path, entry: dict) -> dict:
    """Atomically record a completed Veo call into BUDGET.json and VEO_RECEIPTS.jsonl."""
    with _budget_lock(run_dir):
        budget = _load_reconciled_budget(run_dir)
        base_spent = float(budget.get("spent_usd", 0.0))
        calls = list(budget.get("calls") or [])
        seen = {_entry_key(c) for c in calls}
        if _entry_key(entry) not in seen:
            calls.append(entry)
            base_spent += float(entry.get("est_usd", 0.0))
        calls_sum = round(sum(float(c.get("est_usd", 0.0)) for c in calls), 4)
        budget["calls"] = calls
        budget["spent_usd"] = round(max(base_spent, calls_sum), 4)
        budget_p = run_dir / "BUDGET.json"
        tmp_p = run_dir / f".BUDGET.json.tmp.{os.getpid()}"
        tmp_p.write_text(json.dumps(budget, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp_p, budget_p)
        with (run_dir / "VEO_RECEIPTS.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")
        return budget


def validate_ticket_and_budget(run_dir: Path, ticket_path: Path, est_usd: float) -> tuple[dict, dict]:
    run_p = run_dir / "RUN.json"
    budget_p = run_dir / "BUDGET.json"
    if not run_p.is_file() or not budget_p.is_file() or not ticket_path.is_file():
        raise PermissionError("missing RUN.json, BUDGET.json, or GENERATE_TICKET.json (run verify_run.py pre-generate)")
    with _budget_lock(run_dir):
        run_meta = json.loads(run_p.read_text(encoding="utf-8"))
        budget = _load_reconciled_budget(run_dir)
        ticket = json.loads(ticket_path.read_text(encoding="utf-8"))
    if ticket.get("nonce") != run_meta.get("nonce"):
        raise PermissionError("ticket nonce mismatch vs RUN.json")
    cap = float(budget.get("budget_cap_usd", 0.0))
    spent = float(budget.get("spent_usd", 0.0))
    if cap <= 0 or spent + est_usd > cap + 1e-6:
        raise RuntimeError(f"BUDGET_EXCEEDED: spent={spent:.2f} + est={est_usd:.2f} > cap={cap:.2f}")
    return run_meta, budget


def _gcloud_token() -> str:
    return subprocess.check_output(["gcloud", "auth", "print-access-token"], text=True).strip()


def _http_json(url: str, project: str, body: dict) -> dict:
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Authorization": "Bearer " + _gcloud_token(),
            "x-goog-user-project": project,
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:1500]
        raise RuntimeError(f"Vertex HTTP {exc.code}: {detail}") from exc


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run-dir", type=Path, required=True)
    p.add_argument("--ticket", type=Path, required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--model", default="veo-3.1-fast-generate-001", choices=sorted(MODEL_RATES_USD_PER_SEC))
    p.add_argument("--mode", required=True, choices=["t2v", "i2v", "first-last", "r2v"])
    p.add_argument("--prompt", required=True, help="Prompt text or @/path/to/prompt.txt")
    p.add_argument("--negative-prompt", default="")
    p.add_argument("--image", type=Path)
    p.add_argument("--last-frame", type=Path)
    p.add_argument("--ref-image", type=Path, action="append", default=[])
    p.add_argument("--duration", type=int, default=6)
    p.add_argument("--resolution", default="720p")
    p.add_argument("--aspect-ratio", default="16:9")
    p.add_argument("--no-audio", action="store_true")
    p.add_argument("--seed", type=int)
    p.add_argument("--project", default="kraj-gpu-credits")
    p.add_argument("--location", default="us-central1")
    p.add_argument("--gcs-prefix", default="gs://kraj-gpu-credits-phase0/dream-loop-veo")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--poll-timeout", type=int, default=600)
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args(argv)

    prompt_text = Path(args.prompt[1:]).read_text(encoding="utf-8") if args.prompt.startswith("@") else args.prompt
    gen_audio = not args.no_audio
    est_usd = estimate_cost_usd(args.model, args.duration, gen_audio)

    try:
        _, budget = validate_ticket_and_budget(args.run_dir, args.ticket, est_usd)
    except PermissionError as exc:
        print(json.dumps({"ok": False, "code": "MISSING_OR_INVALID_TICKET", "error": str(exc)}), file=sys.stderr)
        return 4
    except RuntimeError as exc:
        print(json.dumps({"ok": False, "code": "BUDGET_EXCEEDED", "error": str(exc)}), file=sys.stderr)
        return 6

    storage_uri = f"{args.gcs_prefix.rstrip('/')}/{args.name}/"
    try:
        payload = build_payload(
            mode=args.mode,
            prompt=prompt_text,
            duration_s=args.duration,
            resolution=args.resolution,
            aspect_ratio=args.aspect_ratio,
            generate_audio=gen_audio,
            storage_uri=storage_uri,
            negative_prompt=args.negative_prompt or None,
            image_path=args.image,
            last_frame_path=args.last_frame,
            ref_images=args.ref_image or None,
            seed=args.seed,
        )
    except (OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "code": "INVALID_PAYLOAD", "error": str(exc)}), file=sys.stderr)
        return 1

    if args.dry_run:
        # Strip base64 strings for clean readable dry-run output
        redacted = json.loads(json.dumps(payload))
        inst = redacted["instances"][0]
        for k in ("image", "lastFrame"):
            if k in inst:
                inst[k]["bytesBase64Encoded"] = "<base64>"
        for r in inst.get("referenceImages", []):
            r["image"]["bytesBase64Encoded"] = "<base64>"
        print(json.dumps({"ok": True, "dry_run": True, "model": args.model, "est_usd": est_usd, "payload": redacted}, indent=2))
        return 0

    base = f"https://{args.location}-aiplatform.googleapis.com/v1/projects/{args.project}/locations/{args.location}/publishers/google/models/{args.model}"
    op = _http_json(base + ":predictLongRunning", args.project, payload)
    op_name = op["name"]
    deadline = time.monotonic() + args.poll_timeout
    status = {}
    while True:
        if time.monotonic() > deadline:
            raise TimeoutError(f"Veo operation timed out after {args.poll_timeout}s: {op_name}")
        time.sleep(15)
        status = _http_json(base + ":fetchPredictOperation", args.project, {"operationName": op_name})
        if status.get("done"):
            break

    vids = status.get("response", {}).get("videos", [])
    if not vids:
        print(json.dumps({"ok": False, "error": "no video returned", "operation": status}), file=sys.stderr)
        return 6

    gcs_uri = vids[0]["gcsUri"]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.check_call(["gcloud", "storage", "cp", gcs_uri, str(args.out)])

    # Record spend atomically into BUDGET.json + VEO_RECEIPTS.jsonl under file lock
    entry = {
        "name": args.name,
        "model": args.model,
        "mode": args.mode,
        "duration_s": args.duration,
        "resolution": args.resolution,
        "generate_audio": gen_audio,
        "est_usd": est_usd,
        "gcs_uri": gcs_uri,
        "local_out": str(args.out),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    budget = record_spend_atomic(args.run_dir, entry)

    print(json.dumps({"ok": True, "entry": entry, "budget_spent_usd": budget["spent_usd"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

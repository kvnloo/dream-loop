#!/usr/bin/env python3
"""Zero-token reference-calibrated anti-AI-slop & cinema optics gate.

Complements prefilter_gate.py (which blocks under-crafted primitives) by catching
over-crafted AI-filter slop and broken motion/mask variants relative to a locked
reference target:
  1. AI_HDR_OVERSATURATION: excessive high-saturation pixel share or single-channel
     neon clipping compared against the reference target's calibrated band.
  2. FLAT_TACKSHARP_POSTCARD: over-textured/tack-sharp background lacking aerial
     perspective or optical DoF compared against the reference target.
  3. VARIANT_TOO_WEAK_IN_MASK / VARIANT_MASK_LEAKAGE: when evaluating a masked
     post-process pass (--parent + --mask), verifies real visible change inside
     the mask (>= min_mask_delta) without leaking heavily outside the mask.
  4. RIGID_SLIDE_OR_FROZEN_MOTION: when given a frame sequence directory
     (--cand-frames), blocks frozen frames and low-articulation rigid slides.

Exit codes:
  0 = PASS
  2 = REJECT (failed one or more cinema-slop checks)
  1 = invalid input
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_rgb(path: Path, max_side: int | None = None) -> np.ndarray:
    if not path.is_file():
        raise FileNotFoundError(f"image not found: {path}")
    with Image.open(path) as im:
        rgb = im.convert("RGB")
        if max_side is not None and max(rgb.size) > max_side:
            w, h = rgb.size
            scale = max_side / float(max(w, h))
            rgb = rgb.resize((max(1, int(round(w * scale))), max(1, int(round(h * scale)))), Image.Resampling.BOX)
        return np.asarray(rgb, dtype=np.float32)


def _match_working_size(a: np.ndarray, b: np.ndarray, cap: int = 1024) -> tuple[np.ndarray, np.ndarray]:
    """Box-resize both images to a shared neutral working size so neither is upsampled."""
    ha, wa = a.shape[:2]
    hb, wb = b.shape[:2]
    long_side = min(max(ha, wa), max(hb, wb), cap)
    def _resize(arr: np.ndarray, tw: int, th: int) -> np.ndarray:
        if arr.shape[1] == tw and arr.shape[0] == th:
            return arr
        im = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), mode="RGB")
        return np.asarray(im.resize((tw, th), Image.Resampling.BOX), dtype=np.float32)
    tw = min(wa, wb, long_side)
    th = min(ha, hb, long_side)
    return _resize(a, tw, th), _resize(b, tw, th)


def _hsv_metrics(arr: np.ndarray) -> dict[str, float]:
    rgb = np.clip(arr, 0.0, 255.0) / 255.0
    cmax = rgb.max(axis=2)
    cmin = rgb.min(axis=2)
    delta = cmax - cmin
    sat = np.where(cmax > 1e-6, delta / np.maximum(cmax, 1e-6), 0.0)
    high_sat_share = float(np.mean((sat >= 0.72) & (cmax >= 0.35)))
    neon_clip_share = float(np.mean((arr.max(axis=2) >= 248.0) & (arr.min(axis=2) <= 115.0)))
    mean_sat = float(np.mean(sat))
    return {
        "mean_sat": round(mean_sat, 4),
        "high_sat_share": round(high_sat_share, 4),
        "neon_clip_share": round(neon_clip_share, 4),
    }


def _sharpness_rms(arr: np.ndarray) -> float:
    luma = 0.2126 * arr[:, :, 0] + 0.7152 * arr[:, :, 1] + 0.0722 * arr[:, :, 2]
    u8 = np.clip(luma, 0, 255).astype(np.uint8)
    im = Image.fromarray(u8, mode="L")
    blur = np.asarray(im.filter(ImageFilter.GaussianBlur(radius=1.5)), dtype=np.float32)
    hi = luma - blur
    return float(np.sqrt(np.mean(hi * hi)))


def _bg_sharpness(arr: np.ndarray) -> float:
    """Upper 35% of frame (sky / distant skyline) sharpness energy."""
    h = arr.shape[0]
    band = arr[: max(4, int(h * 0.35)), :, :]
    return round(_sharpness_rms(band), 4)


def _parse_bbox(raw: str | None) -> tuple[int, int, int, int] | None:
    if not raw:
        return None
    parts = [int(p.strip()) for p in raw.split(",")]
    if len(parts) != 4 or parts[2] <= parts[0] or parts[3] <= parts[1]:
        raise ValueError(f"invalid bbox (expected x0,y0,x1,y1): {raw}")
    return parts[0], parts[1], parts[2], parts[3]


def evaluate(
    target_path: Path | None = None,
    candidate_path: Path | None = None,
    parent_path: Path | None = None,
    mask_path: Path | None = None,
    cand_frames_dir: Path | None = None,
    subject_bbox: tuple[int, int, int, int] | None = None,
    max_sat_ratio: float = 1.85,
    max_sat_floor: float = 0.14,
    max_neon_margin: float = 0.08,
    max_bg_sharp_ratio: float = 2.25,
    min_mask_delta: float = 3.0,
    max_leak_ratio: float = 0.55,
    min_frame_diff: float = 1.2,
    min_subject_motion_ratio: float = 0.35,
) -> dict:
    reasons: list[str] = []
    metrics: dict = {}

    if target_path is not None and candidate_path is not None:
        t_raw = _load_rgb(target_path)
        c_raw = _load_rgb(candidate_path)
        t, c = _match_working_size(t_raw, c_raw)

        t_hsv = _hsv_metrics(t)
        c_hsv = _hsv_metrics(c)
        sat_limit = max(t_hsv["high_sat_share"] * max_sat_ratio + 0.04, max_sat_floor)
        neon_limit = t_hsv["neon_clip_share"] + max_neon_margin
        if c_hsv["high_sat_share"] > sat_limit or c_hsv["neon_clip_share"] > neon_limit:
            reasons.append("AI_HDR_OVERSATURATION")

        t_bg = _bg_sharpness(t)
        c_bg = _bg_sharpness(c)
        bg_ratio = c_bg / max(t_bg, 0.5)
        if bg_ratio > max_bg_sharp_ratio and c_bg > 6.0:
            reasons.append("FLAT_TACKSHARP_POSTCARD")

        metrics["chroma"] = {
            "target": t_hsv,
            "candidate": c_hsv,
            "high_sat_limit": round(sat_limit, 4),
            "neon_clip_limit": round(neon_limit, 4),
        }
        metrics["background_sharpness"] = {
            "target_bg_rms": t_bg,
            "candidate_bg_rms": c_bg,
            "ratio": round(bg_ratio, 3),
            "max_ratio": max_bg_sharp_ratio,
        }

    if parent_path is not None and candidate_path is not None and mask_path is not None:
        p_arr = _load_rgb(parent_path)
        c_arr = _load_rgb(candidate_path)
        if p_arr.shape != c_arr.shape:
            p_arr, c_arr = _match_working_size(p_arr, c_arr)
        with Image.open(mask_path) as mim:
            m_im = mim.convert("L")
            if m_im.size != (c_arr.shape[1], c_arr.shape[0]):
                m_im = m_im.resize((c_arr.shape[1], c_arr.shape[0]), Image.Resampling.NEAREST)
            mask = np.asarray(m_im, dtype=np.float32) >= 128.0
        diff = np.abs(c_arr - p_arr).mean(axis=2)
        in_delta = float(diff[mask].mean()) if np.any(mask) else 0.0
        out_delta = float(diff[~mask].mean()) if np.any(~mask) else 0.0
        if in_delta < min_mask_delta:
            reasons.append("VARIANT_TOO_WEAK_IN_MASK")
        if out_delta > max(2.0, in_delta * max_leak_ratio):
            reasons.append("VARIANT_MASK_LEAKAGE")
        metrics["masked_variant"] = {
            "in_mask_mean_delta": round(in_delta, 3),
            "out_mask_mean_delta": round(out_delta, 3),
            "min_mask_delta": min_mask_delta,
            "leak_ratio": round(out_delta / max(in_delta, 1e-4), 3),
        }

    if cand_frames_dir is not None:
        if not cand_frames_dir.is_dir():
            raise FileNotFoundError(f"frames dir not found: {cand_frames_dir}")
        frame_paths = sorted(
            [p for p in cand_frames_dir.iterdir() if p.suffix.lower() in {".png", ".jpg", ".jpeg"}]
        )
        if len(frame_paths) < 2:
            raise ValueError("need at least 2 frames in --cand-frames")
        frames = [_load_rgb(p, max_side=512) for p in frame_paths[:32]]
        diffs = [float(np.abs(frames[i + 1] - frames[i]).mean()) for i in range(len(frames) - 1)]
        mean_diff = float(np.mean(diffs))
        zero_run = sum(1 for d in diffs if d < 0.35)
        motion_info: dict = {
            "frames_checked": len(frames),
            "mean_interframe_diff": round(mean_diff, 3),
            "near_frozen_steps": zero_run,
        }
        if mean_diff < min_frame_diff or zero_run >= max(2, len(diffs) // 2):
            reasons.append("RIGID_SLIDE_OR_FROZEN_MOTION")
        if subject_bbox is not None:
            x0, y0, x1, y1 = subject_bbox
            h, w = frames[0].shape[:2]
            sx0, sy0 = max(0, min(w - 1, x0)), max(0, min(h - 1, y0))
            sx1, sy1 = max(sx0 + 1, min(w, x1)), max(sy0 + 1, min(h, y1))
            subj_diffs = [
                float(np.abs(frames[i + 1][sy0:sy1, sx0:sx1] - frames[i][sy0:sy1, sx0:sx1]).mean())
                for i in range(len(frames) - 1)
            ]
            subj_mean = float(np.mean(subj_diffs))
            ratio = subj_mean / max(mean_diff, 1e-4)
            motion_info["subject_mean_diff"] = round(subj_mean, 3)
            motion_info["subject_to_frame_ratio"] = round(ratio, 3)
            if ratio < min_subject_motion_ratio and "RIGID_SLIDE_OR_FROZEN_MOTION" not in reasons:
                reasons.append("RIGID_SLIDE_OR_FROZEN_MOTION")
        metrics["temporal_motion"] = motion_info

    if not metrics:
        raise ValueError("provide (--target and --candidate), (--parent, --candidate, --mask), or --cand-frames")

    ok = len(reasons) == 0
    return {
        "tool": "cinema_slop_gate.py",
        "ok": ok,
        "allow_paid_critic": ok,
        "reasons": reasons,
        "inputs": {
            "target": str(target_path) if target_path else None,
            "target_sha256": _sha256(target_path) if target_path and target_path.is_file() else None,
            "candidate": str(candidate_path) if candidate_path else None,
            "candidate_sha256": _sha256(candidate_path) if candidate_path and candidate_path.is_file() else None,
            "parent": str(parent_path) if parent_path else None,
            "mask": str(mask_path) if mask_path else None,
            "cand_frames": str(cand_frames_dir) if cand_frames_dir else None,
        },
        "metrics": metrics,
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--target", type=Path)
    p.add_argument("--candidate", type=Path)
    p.add_argument("--parent", type=Path)
    p.add_argument("--mask", type=Path)
    p.add_argument("--cand-frames", type=Path)
    p.add_argument("--subject-bbox")
    p.add_argument("--max-sat-ratio", type=float, default=1.85)
    p.add_argument("--max-sat-floor", type=float, default=0.14)
    p.add_argument("--max-neon-margin", type=float, default=0.08)
    p.add_argument("--max-bg-sharp-ratio", type=float, default=2.25)
    p.add_argument("--min-mask-delta", type=float, default=3.0)
    p.add_argument("--max-leak-ratio", type=float, default=0.55)
    p.add_argument("--min-frame-diff", type=float, default=1.2)
    p.add_argument("--min-subject-motion-ratio", type=float, default=0.35)
    p.add_argument("--out", type=Path)
    args = p.parse_args(argv)

    try:
        res = evaluate(
            target_path=args.target,
            candidate_path=args.candidate,
            parent_path=args.parent,
            mask_path=args.mask,
            cand_frames_dir=args.cand_frames,
            subject_bbox=_parse_bbox(args.subject_bbox),
            max_sat_ratio=args.max_sat_ratio,
            max_sat_floor=args.max_sat_floor,
            max_neon_margin=args.max_neon_margin,
            max_bg_sharp_ratio=args.max_bg_sharp_ratio,
            min_mask_delta=args.min_mask_delta,
            max_leak_ratio=args.max_leak_ratio,
            min_frame_diff=args.min_frame_diff,
            min_subject_motion_ratio=args.min_subject_motion_ratio,
        )
    except (OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}), file=sys.stderr)
        return 1

    payload = json.dumps(res, indent=2) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(payload, encoding="utf-8")
    print(payload, end="")
    return 0 if res["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())

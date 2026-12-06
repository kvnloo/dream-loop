#!/usr/bin/env python3
"""Optical clipped-white blowout gate.

Detects over-exposed clipped white regions where all RGB channels reach or exceed
a configurable threshold (default >= 250 out of 255) and fails when the clipped
fraction of evaluated pixels exceeds max_share (default 0.0005 = 0.05%).

Usage:
  blowout_gate.py capture.png [--threshold 250] [--max-share 0.0005] [--mask ignore.png] [--out-dir rounds/r01/blowout]

Exit codes:
  0 = PASS (clipped_white_share <= max_share)
  2 = FAIL (optical blowout exceeds max_share; re-light or cap albedo)
  1 = invalid arguments, missing file, or mask dimension mismatch
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageOps


DEFAULT_THRESHOLD = 250
DEFAULT_MAX_SHARE = 0.0005


def _load_rgb(path: Path) -> Image.Image:
    if not path.is_file():
        raise FileNotFoundError(f"image not found: {path}")
    with Image.open(path) as im:
        return im.convert("RGB")


def _load_ignore_mask(mask_path: Path, expected_size: tuple[int, int]) -> np.ndarray:
    if not mask_path.is_file():
        raise FileNotFoundError(f"mask not found: {mask_path}")
    with Image.open(mask_path) as m:
        gray = m.convert("L")
        if gray.size != expected_size:
            raise ValueError(
                f"mask dimensions {gray.size} do not match image dimensions {expected_size}"
            )
        # White-ignore convention (>= 128 ignored), matching tile_splitter.py / structure_gate.py.
        return np.asarray(gray, dtype=np.uint8) >= 128


def _render_preview(
    img: Image.Image,
    clipped: np.ndarray,
    ignored: np.ndarray,
    clipped_white_share: float,
    clipped_pixels: int,
    evaluated_pixels: int,
    ok: bool,
    out_dir: Path,
) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    gray = np.asarray(ImageOps.grayscale(img), dtype=np.float32)
    base = np.stack([gray * 0.45, gray * 0.45, gray * 0.45], axis=-1)
    if ignored.any():
        base[ignored] = base[ignored] * 0.35
    if clipped.any():
        base[clipped] = np.array([255.0, 0.0, 128.0], dtype=np.float32)

    vis = Image.fromarray(np.clip(base, 0, 255).astype(np.uint8), mode="RGB")
    draw = ImageDraw.Draw(vis)
    status = "PASS" if ok else "FAIL"
    label = (
        f"blowout_gate {status} "
        f"share={clipped_white_share * 100:.3f}% "
        f"clipped={clipped_pixels}/{evaluated_pixels}"
    )
    box_w = min(vis.width, max(240, len(label) * 7 + 16))
    draw.rectangle((0, 0, box_w, 24), fill=(12, 12, 16))
    draw.text((8, 6), label, fill=(255, 255, 255))
    out_path = out_dir / "blowout_map.png"
    vis.save(out_path)
    return out_path


def gate(
    image_path: Path,
    threshold: int = DEFAULT_THRESHOLD,
    max_share: float = DEFAULT_MAX_SHARE,
    mask_path: Path | None = None,
    out_dir: Path | None = None,
) -> dict:
    """Measure clipped-white pixel share and optionally save blowout_map.png."""
    if not (0 <= threshold <= 255):
        raise ValueError(f"threshold must be in [0, 255], got {threshold}")
    if not (0.0 <= max_share <= 1.0):
        raise ValueError(f"max_share must be in [0.0, 1.0], got {max_share}")

    img = _load_rgb(Path(image_path))
    arr = np.asarray(img, dtype=np.uint8)
    h, w, _ = arr.shape

    if mask_path is not None:
        ignored = _load_ignore_mask(Path(mask_path), (w, h))
        eval_mask = ~ignored
    else:
        ignored = np.zeros((h, w), dtype=bool)
        eval_mask = np.ones((h, w), dtype=bool)

    clipped = (
        (arr[:, :, 0] >= threshold)
        & (arr[:, :, 1] >= threshold)
        & (arr[:, :, 2] >= threshold)
        & eval_mask
    )
    evaluated_pixels = int(eval_mask.sum())
    clipped_pixels = int(clipped.sum())
    clipped_white_share = float(clipped_pixels / evaluated_pixels) if evaluated_pixels > 0 else 0.0
    ok = clipped_white_share <= max_share

    if evaluated_pixels > 0:
        f = arr.astype(np.float64)
        luma_full = 0.2126 * f[:, :, 0] + 0.7152 * f[:, :, 1] + 0.0722 * f[:, :, 2]
        eval_luma = luma_full[eval_mask]
        mean_luma = float(eval_luma.mean())
        p99_luma = float(np.percentile(eval_luma, 99))
    else:
        mean_luma = 0.0
        p99_luma = 0.0

    result = {
        "ok": ok,
        "clipped_white_share": round(clipped_white_share, 6),
        "clipped_pixels": clipped_pixels,
        "evaluated_pixels": evaluated_pixels,
        "threshold": threshold,
        "max_share": max_share,
        "mean_luma": round(mean_luma, 3),
        "p99_luma": round(p99_luma, 3),
    }
    if out_dir is not None:
        preview = _render_preview(
            img,
            clipped,
            ignored,
            clipped_white_share,
            clipped_pixels,
            evaluated_pixels,
            ok,
            Path(out_dir),
        )
        result["preview"] = str(preview)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path, help="Capture PNG/RGB image to inspect")
    parser.add_argument(
        "--threshold",
        type=int,
        default=DEFAULT_THRESHOLD,
        help=f"Per-channel RGB clip floor (0-255, default {DEFAULT_THRESHOLD})",
    )
    parser.add_argument(
        "--max-share",
        type=float,
        default=DEFAULT_MAX_SHARE,
        help=f"Maximum allowed clipped-white pixel fraction (default {DEFAULT_MAX_SHARE})",
    )
    parser.add_argument(
        "--mask",
        type=Path,
        default=None,
        help="Optional white-ignore mask PNG matching capture dimensions",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help="Optional output directory for blowout_map.png diagnostic overlay",
    )
    args = parser.parse_args(argv)

    try:
        result = gate(
            args.capture,
            threshold=args.threshold,
            max_share=args.max_share,
            mask_path=args.mask,
            out_dir=args.out_dir,
        )
    except (FileNotFoundError, ValueError, OSError) as exc:
        print(f"blowout_gate error: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(result))
    if not result["ok"]:
        print(
            f"BLOWOUT FAIL: clipped_white_share={result['clipped_white_share']:.6f} "
            f"> max_share={result['max_share']:.6f}; re-light or cap albedo before handoff.",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

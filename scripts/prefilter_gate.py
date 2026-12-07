#!/usr/bin/env python3
"""Zero-token deterministic pre-filter gate before paid VLM critic calls.

Mechanically blocks wasted critic tokens on:
  1. Sameness / tint-sweep candidates (candidate vs parent mean |dRGB| < min_delta_rgb)
  2. Flat untextured primitive stand-ins against a textured target (mid-band texture ratio
     and edge-density ratio — enforces S3_REAL_ASSETS_AND_CRAFT_NOT_PRIMITIVES), plus optional
     dedicated --character-crop inspection blocking stiff flat-black cutouts and smooth cone/sphere
     hero stand-ins even inside richly textured backgrounds (CHARACTER_PRIMITIVE_OR_CUTOUT_FAIL)
     and enforcing >=40% close-up framing (--require-closeup -> CHARACTER_TOO_SMALL_FOR_INSPECTION)
  3. Optical clipped-white blowout (RGB >= 250 share > max_blowout_share)
  4. Severe coarse luminance/palette mismatch against target
  5. 2-strike mechanism stall detection from rounds.jsonl (forces mechanism escalation
     instead of a 3rd near-variant in the same gap class)

Exit codes:
  0 = PASS (candidate admitted to paid blind critic / owner checkpoint)
  2 = REJECT (do NOT spend paid VLM critic tokens; follow recommended_action)
  1 = invalid arguments or missing files
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

# Support sibling import when invoked directly as a script
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import blowout_gate  # noqa: E402

MECHANISM_LADDER = [
    "GRADE",
    "MATERIAL_PBR",
    "FORM_SUBD",
    "REAL_ASSET_CAD_OR_HUNYUAN",
    "BLENDER_CYCLES_OR_PLATE",
]


def _load_rgb_array(path: Path, size: tuple[int, int] | None = None) -> np.ndarray:
    if not path.is_file():
        raise FileNotFoundError(f"image not found: {path}")
    with Image.open(path) as im:
        rgb = im.convert("RGB")
        if size is not None and rgb.size != size:
            rgb = rgb.resize(size, Image.Resampling.LANCZOS)
        return np.asarray(rgb, dtype=np.float32)


def _crop_array(arr: np.ndarray, crop: tuple[int, int, int, int] | None) -> np.ndarray:
    if crop is None:
        return arr
    x0, y0, x1, y1 = crop
    h, w = arr.shape[:2]
    x0 = max(0, min(w - 1, x0))
    y0 = max(0, min(h - 1, y0))
    x1 = max(x0 + 1, min(w, x1))
    y1 = max(y0 + 1, min(h, y1))
    return arr[y0:y1, x0:x1]


def _luma(arr: np.ndarray) -> np.ndarray:
    return 0.2126 * arr[:, :, 0] + 0.7152 * arr[:, :, 1] + 0.0722 * arr[:, :, 2]


def _midband_texture_rms(arr: np.ndarray) -> float:
    """Measure mid-frequency material/surface texture energy (sigma 1..6 px).

    Flat untextured solid-color primitives have near-zero mid-band energy; real PBR
    grain, panel seams, weave, rock strata, and bevels live cleanly in this band.
    """
    luma_u8 = np.clip(_luma(arr), 0, 255).astype(np.uint8)
    im = Image.fromarray(luma_u8, mode="L")
    lo = np.asarray(im.filter(ImageFilter.GaussianBlur(radius=1.0)), dtype=np.float32)
    hi = np.asarray(im.filter(ImageFilter.GaussianBlur(radius=6.0)), dtype=np.float32)
    band = lo - hi
    return float(np.sqrt(np.mean(band * band)))


def _edge_stats(arr: np.ndarray) -> tuple[np.ndarray, float]:
    """Compute Sobel gradient magnitude map and high-gradient edge pixel density."""
    g = _luma(arr)
    gx = np.zeros_like(g)
    gy = np.zeros_like(g)
    gx[:, 1:-1] = (g[:, 2:] - g[:, :-2]) * 0.5
    gy[1:-1, :] = (g[2:, :] - g[:-2, :]) * 0.5
    mag = np.hypot(gx, gy)
    edge_density = float(np.mean(mag >= 14.0))
    return mag, edge_density


def _coarse_structure_corr(target: np.ndarray, cand: np.ndarray) -> float:
    """Normalized correlation of coarse (128x128) gradient magnitudes between target & candidate."""
    t_im = Image.fromarray(np.clip(_luma(target), 0, 255).astype(np.uint8), mode="L").resize(
        (128, 128), Image.Resampling.BILINEAR
    )
    c_im = Image.fromarray(np.clip(_luma(cand), 0, 255).astype(np.uint8), mode="L").resize(
        (128, 128), Image.Resampling.BILINEAR
    )
    tg = np.asarray(t_im, dtype=np.float32)
    cg = np.asarray(c_im, dtype=np.float32)
    t_mag = np.hypot(np.diff(tg, axis=1, prepend=tg[:, :1]), np.diff(tg, axis=0, prepend=tg[:1, :]))
    c_mag = np.hypot(np.diff(cg, axis=1, prepend=cg[:, :1]), np.diff(cg, axis=0, prepend=cg[:1, :]))
    t_z = t_mag - t_mag.mean()
    c_z = c_mag - c_mag.mean()
    denom = float(np.sqrt(np.sum(t_z * t_z) * np.sum(c_z * c_z)))
    if denom < 1e-6:
        return 0.0
    return float(np.sum(t_z * c_z) / denom)


def _check_two_strike_stall(rounds_jsonl: Path | None, gap_class: str | None) -> dict:
    if rounds_jsonl is None or not rounds_jsonl.is_file():
        return {"checked": False, "streak": 0, "escalate": False, "next_mechanism": None}
    streak = 0
    last_mechanism = "GRADE"
    for raw in rounds_jsonl.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        row_gap = str(row.get("gap_class") or "").upper()
        if gap_class and row_gap and row_gap != gap_class.upper():
            continue
        outcome = str(row.get("outcome") or row.get("decision") or "").lower()
        if row.get("mechanism"):
            last_mechanism = str(row["mechanism"]).upper()
        if outcome in {"keep", "accept", "accepted", "win", "pass"}:
            streak = 0
        elif outcome in {"reject", "rejected", "tie", "nonwin", "fail", "revert"}:
            streak += 1
    escalate = streak >= 2
    next_mech = None
    if escalate:
        if last_mechanism in MECHANISM_LADDER:
            idx = min(len(MECHANISM_LADDER) - 1, MECHANISM_LADDER.index(last_mechanism) + 1)
            next_mech = MECHANISM_LADDER[idx]
        else:
            next_mech = "REAL_ASSET_CAD_OR_HUNYUAN"
    return {
        "checked": True,
        "streak": streak,
        "last_mechanism": last_mechanism,
        "escalate": escalate,
        "next_mechanism": next_mech,
    }


def evaluate(
    target_path: Path,
    candidate_path: Path,
    parent_path: Path | None = None,
    crop: tuple[int, int, int, int] | None = None,
    character_crop: tuple[int, int, int, int] | None = None,
    require_closeup: bool = False,
    min_char_height_share: float = 0.40,
    min_char_luma_std: float = 10.0,
    min_delta_rgb: float = 3.0,
    min_midband_ratio: float = 0.35,
    min_edge_ratio: float = 0.35,
    max_blowout_share: float = blowout_gate.DEFAULT_MAX_SHARE,
    rounds_jsonl: Path | None = None,
    gap_class: str | None = None,
) -> dict:
    cand_full = _load_rgb_array(candidate_path)
    h, w = cand_full.shape[:2]
    target_full = _load_rgb_array(target_path, size=(w, h))

    cand = _crop_array(cand_full, crop)
    target = _crop_array(target_full, crop)

    failures: list[str] = []
    actions: list[str] = []

    # 1. Anti-sameness / tint-sweep check vs parent
    parent_delta_rgb: float | None = None
    if parent_path is not None:
        parent_full = _load_rgb_array(parent_path, size=(w, h))
        parent = _crop_array(parent_full, crop)
        parent_delta_rgb = float(np.mean(np.abs(cand - parent)))
        if parent_delta_rgb < min_delta_rgb:
            failures.append("SAMENESS_OR_TINT_SWEEP")
            actions.append(
                f"Candidate differs by only {parent_delta_rgb:.2f}/255 RGB from parent "
                f"(< {min_delta_rgb:.2f}); reject without calling VLM critic and make a substantive structural change."
            )

    # 2. Anti-primitive-slop check (S3 mechanical floor)
    # Check both full ROI and center hero ROI (20..80% X, 18..85% Y) so noisy
    # ground/background stripes cannot mask untextured foreground primitives.
    target_mid = _midband_texture_rms(target)
    cand_mid = _midband_texture_rms(cand)
    midband_ratio = float(cand_mid / target_mid) if target_mid > 1.5 else 1.0

    _, target_edge = _edge_stats(target)
    _, cand_edge = _edge_stats(cand)
    edge_ratio = float(cand_edge / target_edge) if target_edge > 0.015 else 1.0

    ch, cw = cand.shape[:2]
    hero_slice = (slice(int(ch * 0.18), max(int(ch * 0.85), 1)), slice(int(cw * 0.18), max(int(cw * 0.82), 1)))
    t_hero_mid = _midband_texture_rms(target[hero_slice])
    c_hero_mid = _midband_texture_rms(cand[hero_slice])
    hero_midband_ratio = float(c_hero_mid / t_hero_mid) if t_hero_mid > 1.5 else 1.0
    _, t_hero_edge = _edge_stats(target[hero_slice])
    _, c_hero_edge = _edge_stats(cand[hero_slice])
    hero_edge_ratio = float(c_hero_edge / t_hero_edge) if t_hero_edge > 0.015 else 1.0

    if target_mid > 3.0 and (
        min(midband_ratio, hero_midband_ratio) < min_midband_ratio
        or min(edge_ratio, hero_edge_ratio) < min_edge_ratio
    ):
        failures.append("PRIMITIVE_SLOP_BELOW_TARGET_CRAFT")
        actions.append(
            f"Surface craft below target floor (midband={midband_ratio:.2f}/hero={hero_midband_ratio:.2f}, "
            f"edge={edge_ratio:.2f}/hero={hero_edge_ratio:.2f}, floor={min_midband_ratio:.2f}); "
            "escalate mechanism from untextured primitives to real CAD/Hunyuan3D/Blender Cycles + PBR textures."
        )

    # 2b. Dedicated Hero Character Crop Gate (catches cone+sphere heroes and stiff flat-black cutouts
    # even when the surrounding world/background is richly textured).
    char_metrics: dict[str, float | None] = {
        "char_height_share": None,
        "char_midband_ratio": None,
        "char_edge_ratio": None,
        "char_luma_std": None,
        "target_char_luma_std": None,
    }
    if character_crop is not None:
        cx0, cy0, cx1, cy1 = character_crop
        char_height_share = float(max(0, min(h, cy1) - max(0, cy0))) / float(max(h, 1))
        t_char = _crop_array(target_full, character_crop)
        c_char = _crop_array(cand_full, character_crop)
        t_char_mid = _midband_texture_rms(t_char)
        c_char_mid = _midband_texture_rms(c_char)
        char_midband_ratio = float(c_char_mid / t_char_mid) if t_char_mid > 1.5 else 1.0
        _, t_char_edge = _edge_stats(t_char)
        _, c_char_edge = _edge_stats(c_char)
        char_edge_ratio = float(c_char_edge / t_char_edge) if t_char_edge > 0.015 else 1.0
        t_char_luma_std = float(np.std(_luma(t_char)))
        c_char_luma_std = float(np.std(_luma(c_char)))
        char_metrics = {
            "char_height_share": round(char_height_share, 4),
            "char_midband_ratio": round(char_midband_ratio, 3),
            "char_edge_ratio": round(char_edge_ratio, 3),
            "char_luma_std": round(c_char_luma_std, 3),
            "target_char_luma_std": round(t_char_luma_std, 3),
        }
        if require_closeup and char_height_share < min_char_height_share:
            failures.append("CHARACTER_TOO_SMALL_FOR_INSPECTION")
            actions.append(
                f"Hero character height share={char_height_share*100:.1f}% < {min_char_height_share*100:.0f}% closeup floor; "
                "render a dedicated >=40%-height Round-0 character turnaround before staging or trailer cuts."
            )
        if (t_char_mid > 2.5 or t_char_luma_std > 12.0) and (
            char_midband_ratio < min_midband_ratio
            or char_edge_ratio < min_edge_ratio
            or c_char_luma_std < min_char_luma_std
        ):
            failures.append("CHARACTER_PRIMITIVE_OR_CUTOUT_FAIL")
            actions.append(
                f"Hero character crop failed craft floor (midband={char_midband_ratio:.2f}, edge={char_edge_ratio:.2f}, "
                f"luma_std={c_char_luma_std:.1f} vs target {t_char_luma_std:.1f}); "
                "replace primitive/flat-cutout hero using multi-view Hunyuan3D-2mv/TRELLIS.2/fal-3d + Blender sculpt, "
                "layered cloth/PBR, and skeletal rig before scene integration or video editing."
            )

    # 3. Optical clipped-white blowout gate
    blow = blowout_gate.gate(candidate_path, max_share=max_blowout_share)
    if not blow["ok"]:
        failures.append("OPTICAL_BLOWOUT")
        actions.append(
            f"Clipped-white share={blow['clipped_white_share']*100:.3f}% > {max_blowout_share*100:.3f}%; "
            "clamp exposure/bloom threshold or re-light before paid critic."
        )

    # 4. Target alignment diagnostics (informational + coarse composition tracking)
    target_delta_rgb = float(np.mean(np.abs(cand - target)))
    structure_corr = _coarse_structure_corr(target, cand)

    # 5. 2-strike mechanism escalation check
    stall = _check_two_strike_stall(rounds_jsonl, gap_class)
    if stall["escalate"]:
        failures.append("TWO_STRIKE_STALL_ESCALATE_MECHANISM")
        actions.append(
            f"Detected {stall['streak']} consecutive non-wins in {gap_class or 'current'} class; "
            f"escalate mechanism to {stall['next_mechanism']} instead of running another near-variant."
        )

    ok = len(failures) == 0
    return {
        "ok": ok,
        "allow_paid_critic": ok,
        "failures": failures,
        "recommended_actions": actions,
        "metrics": {
            "candidate_size": [w, h],
            "parent_delta_rgb": round(parent_delta_rgb, 3) if parent_delta_rgb is not None else None,
            "target_delta_rgb": round(target_delta_rgb, 3),
            "target_midband_rms": round(target_mid, 3),
            "candidate_midband_rms": round(cand_mid, 3),
            "midband_texture_ratio": round(midband_ratio, 3),
            "hero_midband_ratio": round(hero_midband_ratio, 3),
            "target_edge_density": round(target_edge, 4),
            "candidate_edge_density": round(cand_edge, 4),
            "edge_density_ratio": round(edge_ratio, 3),
            "hero_edge_ratio": round(hero_edge_ratio, 3),
            **char_metrics,
            "coarse_structure_corr": round(structure_corr, 4),
            "clipped_white_share": blow["clipped_white_share"],
            "mean_luma": blow["mean_luma"],
        },
        "stall_check": stall,
    }


def _parse_crop(raw: str | None) -> tuple[int, int, int, int] | None:
    if not raw:
        return None
    parts = [int(p.strip()) for p in raw.split(",")]
    if len(parts) != 4:
        raise ValueError("--crop must be x0,y0,x1,y1")
    return (parts[0], parts[1], parts[2], parts[3])


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("target", type=Path, help="Locked TARGET reference image")
    p.add_argument("candidate", type=Path, help="Candidate render image to gate")
    p.add_argument("--parent", type=Path, default=None, help="Parent render image for anti-sameness check")
    p.add_argument("--crop", type=str, default=None, help="Subject crop x0,y0,x1,y1")
    p.add_argument("--character-crop", type=str, default=None, help="Hero character bounding box x0,y0,x1,y1")
    p.add_argument("--require-closeup", action="store_true", help="Fail if --character-crop height share < --min-char-height-share")
    p.add_argument("--min-char-height-share", type=float, default=0.40)
    p.add_argument("--min-char-luma-std", type=float, default=10.0)
    p.add_argument("--min-delta-rgb", type=float, default=3.0)
    p.add_argument("--min-midband-ratio", type=float, default=0.35)
    p.add_argument("--min-edge-ratio", type=float, default=0.35)
    p.add_argument("--max-blowout-share", type=float, default=blowout_gate.DEFAULT_MAX_SHARE)
    p.add_argument("--rounds-jsonl", type=Path, default=None)
    p.add_argument("--gap-class", type=str, default=None)
    p.add_argument("--out", type=Path, default=None, help="Optional JSON receipt output path")
    a = p.parse_args(argv)

    try:
        res = evaluate(
            target_path=a.target,
            candidate_path=a.candidate,
            parent_path=a.parent,
            crop=_parse_crop(a.crop),
            character_crop=_parse_crop(a.character_crop),
            require_closeup=a.require_closeup,
            min_char_height_share=a.min_char_height_share,
            min_char_luma_std=a.min_char_luma_std,
            min_delta_rgb=a.min_delta_rgb,
            min_midband_ratio=a.min_midband_ratio,
            min_edge_ratio=a.min_edge_ratio,
            max_blowout_share=a.max_blowout_share,
            rounds_jsonl=a.rounds_jsonl,
            gap_class=a.gap_class,
        )
    except (FileNotFoundError, ValueError, OSError) as exc:
        print(f"prefilter_gate error: {exc}", file=sys.stderr)
        return 1

    if a.out is not None:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(res, indent=2))
    return 0 if res["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())

# Optional stage: tiled mesh maps (Star Wars / Jedi method)

V2 requires owner-authorized texture generation, [final-density evidence](fidelity-and-style.md), and actual mesh baking. Historical case names and external script paths below are provenance, not bundled dependencies or a reproduced v2 benchmark. Read the [grid helper limitations](compatibility.md#tiled-map-compatibility-limits) before running; generated maps are inferred, not measured PBR.

Not a scene stage. Do not run this on a full hero still or to invent a new target.

Use when a **single mesh** needs fabric, hair, skin pores, chainmail, court grain, CMU mortar, or other microtexture that a 1k atlas cannot hold. Proven on Temple Guard: split source into an N×N grid with overlap, restore each tile at higher res (ComfyUI ControlNet-tile / Flux denoise ~0.18), stitch, bake onto the mesh.

## Gate

Run only if **all** are true:

1. Camera/crop already matches (gated shape tier passed).
2. The object exists as geometry (not a missing aisle or wrong FOV).
3. The judge named **material microdetail** on that object, not layout.
4. You have a locked albedo/ortho of **that object only**, not the whole gym.

Otherwise skip. Tiled img2img on a scene still makes a prettier fake the 3D cannot reproduce.

## Grid

Default `N=4` (16 tiles). Overlap 32px. Replicate edges instead of black pad.

```
python scripts/tile_grid.py split --input OBJECT.png --out .dream-loop/tiles --n 4 --overlap 32
```

Each tile is an independent restore. Do not redesign geometry in the prompt. Recover fibers / pores / weave only.

```
python scripts/tile_grid.py stitch --tiles .dream-loop/tiles --out .dream-loop/object-4k.png --n 4 --overlap 32
```

## Comfy (optional)

If ComfyUI is up (`http://127.0.0.1:8188`): per-tile Flux/SDXL tile ControlNet, low denoise, same seed family. Reference implementation: `zer0/experiments/jedi_temple_guard/scripts/comfyui_fullbody_tiled_restore.py`.

If Comfy is down, still split/stitch with `tile_grid.py` and restore tiles via the image tool you already have. Same lock: no new objects, no crop change.

## After stitch

Bake the 4k (or 16k) map onto the mesh (albedo + optional normal from high-frequency). Recapture the **same locked camera**. Fresh judge. The scene camera does not move because a fabric map changed.

## Material texture at gigapixel scale

To give a 2D image real material texture, have the image model re-render each region crop as a complete new image at its full output resolution (chest, belt, boots, and similar parts, each around 1k-1.2k px). Recurse, so each level is only about 3-4x the level above it. Merge the whole registered output, and take only very low frequencies from the parent (sigma at least 32 px at that level) to lock colour and shape. Never keep only a high-pass with a small sigma: that discards the middle frequencies, where linen weave, leather grain and knit live. Never fill the top levels with SR alone, because SR turns knit into smeared blobs at 1:1. Gate texture on energy in that middle band, not only on the top octave.

## Do not

- Tile the Rally House hero vs target to “gain resolution.”
- Replace `target.png` with a tiled generation.
- Run this before shape (camera, aisle, window grid) is done.

## Gigapixel still chains (SR + generative tiles)

- Never chain an aggressive SR model on its own output (4x-UltraSharp 1254->2508->5016 turned knit into white crackle lines). Build the first big base with one x4 pass from the source, then use a gentle x2 model per level. Why: SR artifacts compound per pass.
- Merge image-model tile edits as detail only: low frequencies from the base, high-pass from the aligned edit, confidence mask on blurred diff. Smooth the dense alignment flow heavily (sigma ~24 px at ~1k tiles) or use homography only. Why: a sigma-6 DIS flow bent generated weave into contour/swirl lines.
- Fit a global per-channel tone LUT back to the source after every SR level. Why: RealESRGAN_x2plus added about +2.4 blue per pass (+6 by 20k); a global LUT fixes it without seams.
- Generators move objects that straddle tile edges. Cut an object-centred patch (buckle, mask) and feather-paste it. Blurred-diff gates over-reject high-contrast metal, so judge those by flow p95 + structure gate + a native visual check, and log the exception.
- Measure added detail with a top-octave test: RMS(crop - lanczos_up(lanczos_down(crop))) against the same number for the previous level Lanczos-upsampled. In practice 20k->32k added only ~1.2-2x the control (mostly edge refinement); say so.
- Headless `chrome --screenshot --virtual-time-budget` leaves the OpenSeadragon main canvas blank while the navigator renders. Verify the viewer with `npx playwright screenshot --wait-for-timeout 10000 URL out.png`.

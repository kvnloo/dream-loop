# Domain Pack: Still Images, Product Mockups & Gigapixel Art

When to load: iterating generated stills, photoreal desk/device product mockups, editorial illustrations, material lookdev stills, or deep-zoom gigapixel tiling chains.

## Contents

- [1. Round 0 Look Pass & Self-Check Floors](#1-round-0-look-pass--self-check-floors)
- [2. Spec-Driven Prompts (Zero Hallucinated Facts)](#2-spec-driven-prompts-zero-hallucinated-facts)
- [3. Photoreal Product & Device Mockups](#3-photoreal-product--device-mockups)
- [4. Gigapixel & Tiled-Detail Pipelines](#4-gigapixel--tiled-detail-pipelines)
- [5. LOOK vs. CLEAR Dual Review & Optical Gates](#5-look-vs-clear-dual-review--optical-gates)

---

## 1. Round 0 Look Pass & Self-Check Floors

- Follow [look-pass](../look-pass.md): build three substantive mechanisms (`A`, `B`, `C`) rather than tint/exposure/seed sweeps. Keep the hero subject at `>= 40%` crop height (using a preregistered close-up crop alongside the full frame).
- Enforce `>= 3/255` mean absolute RGB channel diff across every pair (`A/B`, `A/C`, `B/C`) and between candidate and parent, plus a failing duplicate/no-change control (`< 1/255`).
- Run fresh read-only vision verification on native crops to confirm actual visual differences match intent before showing picks to the owner.

## 2. Spec-Driven Prompts (Zero Hallucinated Facts)

- Never hand-type quantitative domain facts (counts, lane widths, arrows, totals, architectural storeys) into generation prompts. Derive prompts programmatically from verified structured specs, lint prompts for physical sanity first, and verify every rendered image against the spec before scoring aesthetics.
- When removing mass or height in an image edit, state the subtraction explicitly (*"draw the roof flat, 1 floor lower, with no wireframe/volume box above"*) and verify countable features in a fresh vision read.

## 3. Photoreal Product & Device Mockups

- **Never ask raw `txt2img` to invent photoreal rooms:** Start from high-resolution real photo plates (`>= 2400 px` clean stock or user-supplied photos) saved as lossless PNG (`>= 2K`), avoiding muddy `1K` JPEG outputs and oversized toy 3D pointers.
- **Blank-glass edit -> inset detection -> pixel-exact fill:** Generate or edit empty/black monitor glass at the exact aspect ratio of the UI/footage you will insert; detect inner screen bounds programmatically inside the bezel and shrink a few pixels inward so UI never leaks onto bezels.
- **Match perspective honestly:** Use clean masked scaling for straight-on screens, and perspective-aware image edits for angled monitors so reflections and screen edges sit naturally inside the glass (never slap flat axis-aligned rectangles onto angled monitors).
- **Keep OS pointers realistic:** Draw crisp `24–32 px` cursors strictly inside the screen glass (verify pointer placement in pixels before delivery) and validate static still mockups before rendering animated glass video loops.

## 4. Gigapixel & Tiled-Detail Pipelines

For high-resolution zooms, garments, textures, and tiled image chains (see [tiled mesh maps](../tiled-mesh.md) and [fidelity and style](../fidelity-and-style.md)):

- **Gentle super-resolution escalation:** Build the large base with a single `x4` pass from source, then step gently (`x2`) per recursion level — never chain aggressive sharpen-heavy SR models recursively onto their own outputs (which introduces white crackle/ringing artifacts).
- **Preserve mid-band texture frequency:** Re-render region crops at native model output resolution (`~3–4x` step per level) and blend using a **large low-pass (`sigma >= 32–48 px`)** from the parent rather than narrow high-pass filtering (which erases cloth weave, knit loops, and leather grain).
- **Color & edge discipline:** Fit a global per-channel tone LUT back to the parent after each SR pass to prevent cumulative blue/green color drift; clip foreground updates cleanly to parent silhouette masks to avoid halos; gate added detail on top-octave and mid-band RMS energy above a Lanczos control.
- **Verify deep-zoom viewers reliably:** Validate interactive pyramid/OpenSeadragon canvases with Playwright wait hooks (`--wait-for-timeout`), not headless browser flags that capture blank canvas tiles while only the minimap renders.

## 5. LOOK vs. CLEAR Dual Review & Optical Gates

- Review candidates twice: a **LOOK** version (camera/optics, bokeh, bloom, haze matched to reference) judged for target appearance, and a **CLEAR** version (optics disabled) judged for surface craft, seam errors, and true texel coverage (`>= 1` effective source texel per final pixel).
- Run `scripts/blowout_gate.py` (`RGB >= 250` share `<= 0.05%`) and inspect native `1:1` comparison sheets (`scripts/compare_sheet.py`) before owner review.

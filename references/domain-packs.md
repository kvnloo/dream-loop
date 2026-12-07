# Domain packs: choose craft rules without changing loop policy

Dream-loop owns target/brief locking, baseline controls, gate evidence, fresh blind judging, lineage, and owner checkpoints. **Load the single Domain Pack matching your deliverable** one level deep before writing renders, shaders, HTML, or video code; companion packs add technical craft checks without overriding owner intent or release policy.

## Active domain packs

| Domain | Load pack | Covers |
| --- | --- | --- |
| **Video & Motion** | [domains/video-fframes.md](domains/video-fframes.md) | [`fframestudio`](https://github.com/kvnloo/fframestudio) (`fframes`), deterministic `renderAt(t)` / Playwright capture, full-range BT.709 plates, pacing, captions, audio `-14 LUFS`, people animation, mandatory full-watch gate |
| **Websites & UI** | [domains/websites-ui.md](domains/websites-ui.md) | Concept-first 3-target gate, `.dream-loop/themes/` parallel branching, Plate-First hero architecture, easing/glass motion rules, blowout & nav contrast QA, two-part UI cohesion checks |
| **Still Images & Mockups** | [domains/still-images.md](domains/still-images.md) | Round 0 look pass (`>=3/255` diff), spec-driven factual prompts, photoreal desk/device glass mockups, gentle `x4`/`x2` gigapixel tiling + mid-band low-pass merges, LOOK vs. CLEAR review |
| **3D Assets, Blender & Digital Twins** | [domains/three-d-and-twins.md](domains/three-d-and-twins.md) | GLB/Blender generator floor, rigged human realism + native `>=40%` crops, photorealistic lookdev order, code-only Three.js sets, camera-edited `TARGET.json`, in-world telemetry, real GPU receipts |
| **Games & Key Art** | [domains/games.md](domains/games.md) | Structure-first key-art judging, in-page deterministic warps + `10 fps` glitch scans, capped-`dt` reveals, exhaustive difficulty solvers, clip motion checks & swapped-order noise controls |

## Craft companion packs (VESL-admitted)

- **Motion curve doctrine:** [craft/motion-curve-doctrine.md](craft/motion-curve-doctrine.md) — seam vector law, cut-the-curve velocity matching, anti-linear easing, 10/65/25 nudge curves, captions overlay & portrait safe areas, and Blender F-Curve compilation ([`blender.motion.curve_doctrine`](../recipes/blender/blender.motion.curve_doctrine/SKILL.md)).
- **WebGPU & Three.js TSL craft:** [craft/webgpu-tsl-craft.md](craft/webgpu-tsl-craft.md) — TSL node-graph static linting, PBR physical material invariants, MRT selective bloom, device-loss recovery, and WGSL storage-limit budgeting ([`threejs.shader.webgpu_tsl_craft`](../recipes/threejs/threejs.shader.webgpu_tsl_craft/SKILL.md)).
- **Screenwriting & shot grammar:** [craft/screenwriting-shot-grammar.md](craft/screenwriting-shot-grammar.md) — single-premise/controlling-idea lock, 15s/30s/60s commercial & 3-act beat proportions, scene value-turn enforcement, filmable action prose, and `@director` shot-plan schema compilation ([`blender.preprod.screenwriting_shot_grammar`](../recipes/blender/blender.preprod.screenwriting_shot_grammar/SKILL.md)).
- **Programmatic video / `fframes` bridge:** [craft/fframes-video-bridge.md](craft/fframes-video-bridge.md) — deterministic handoff from Blender/Three.js plates into fast Rust `fframes` (Skia GPU + SVG + sample-accurate audio) assembly and pre-encode diagnostics.

## Companion Blender & local discovery notes

- **Blender:** Load installed `blender-reference-match-loop` (when available) for camera/edge consistency, object-local edits, render-visible ray probes, projection/UV separation, direct mesh isolation, material ownership, and sibling transplants; load `blender-lookdev-recipes` for HDR core/sheath/halo, refracting cornea, wet reflection/dew, bioluminescence, clear coat, pigment/tangent detail, moss/ivy, single bloom/exposure, and camera projection. Numeric recipe values are coupon starting points, not universal constants.
- **Image generation:** When generating concept targets or material proposals, verify live access and actual output dimensions rather than assuming API defaults; retain raw originals, exact prompts, and SHA-256 hashes alongside `TARGET.json`.

## Retained offline helpers

Retain `polyhaven_pbr.py`, Fal batch preflight/submission (`fal-batch.mjs`), localhost capture/compare server (`preview-server.py`), overlay, crop, structure, and blowout gates ([helper contracts](scripts.md)). External asset/service choices always depend on owner authorization, privacy, and licensing rather than a fixed model hierarchy. [Legacy 3D lessons](3d-what-works.md) and [creative sources](creative-3d.md) preserve historical provenance (not current model benchmarks).

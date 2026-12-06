# Replay-Hardening Gates (Visual Success vs. Failure Synthesis)

Hard-won quality, optical, and judging gates derived from replaying historical visual iteration loops across stills, Blender lookdev, Three.js interactive twins, and showcase sites.

## 1. Real-Asset, PBR & Human-Realism Floor (Ban Primitive Stand-Ins)

- Never ship untextured solid-color primitive props (flat cubes, matte drywall slabs, solid-color monitor rectangles, cone lamps) or blurry vertex-baked humans and capsule mannequins in hero frames.
- Use real rigged human assets with properly fitted accessories (straps, gaskets, eyewear) and grounded foot contact shadows, real PBR texture maps (albedo, normal/bump, roughness variation), or isolated lookdev coupons calibrated in the target renderer.
- Always capture and visually inspect a native close-up crop of every human figure and key mechanical assembly (subject height >= 40% of crop height) before accepting a round.

## 2. Optical Blowout & Full-Frame QA Before Handoff

- **Clipped-white blowout ceiling:** Run `scripts/blowout_gate.py` (`R,G,B >= 250`); fail and re-light or clamp albedo whenever clipped-white pixel share exceeds `0.05%` (`0.0005`) on hero or twin views.
- **Frame-boundary & set integrity check:** Inspect every viewport/chapter full-bleed PNG before handoff. Reject sky planes poking into void above walls, floors ending in diagonal void, stray foreground corner geometry, or unexplained empty black cells in comparison sheets.
- **Nav contrast & Copy-vs-UI consistency check:** Verify top navigation bars and mobile titles never wash out over bright backgrounds or collide with hero subjects; verify every interactive claim in copy (e.g. *"gauges are live"*) maps to a rendered, working control in that exact view.

## 3. Plate-First ("Read First, Play Last") vs. Live-3D-Set Architecture

- **Showcase and editorial sites:** Lead with art-directed widescreen hero plates (for example 2.39:1 plates cleanly upscaled from high-detail source renders), full-bleed editorial typography, one accent color per featured subject, and zero dark glass cards obscuring hero artwork. Dock interactive 3D canvases together in a dedicated interactive section ("read first, play last").
- **Interactive digital twins:** Keep telemetry inside the world via pinned 3D part callout tags, physical clipboard/legend cards, and an explicit `SIMULATED` stamp whenever telemetry is synthetic. Never cover 3D scene chapters with stock dark dashboard overlays.

## 4. Per-Round Camera-Edited `TARGET` + Swapped Blind Panel with Null Control

- Lock a camera-edited `TARGET.json` (with SHA-256) per round/view and inspect a side-by-side `TARGET | PARENT | CANDIDATE` comparison sheet on every round.
- Require **2-order swapped blind A/B judging** in fresh read-only sessions alongside a **byte-identical parent-vs-parent null pair** (expecting `tie/tie`) to prove judges detect real visual gains above rating noise.
- After two focused rounds without a blind-panel win, escalate to a new mechanism class (`GRADE -> FORM / ASSET / SET / PLATE`) rather than dispatching a third near-variant.

## 5. Real-Device Mobile GPU Performance vs. Headless Capture

- Never cite headless software WebGL / SwiftShader frame rates as mobile GPU performance. Measure real device frame rate (`>= 30 fps` target) or serve a pre-rendered loop/video hero on mobile with one-tap launch into the interactive 3D scene.

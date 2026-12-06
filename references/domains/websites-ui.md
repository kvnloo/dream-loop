# Domain Pack: Websites, Showcase Sites & Interactive UI

When to load: building or refining landing pages, editorial showcase sites, design systems, interactive web apps, or multi-surface UI cohesion passes.

## Contents

- [1. Concept-First Target Locking & Multi-Theme Branching](#1-concept-first-target-locking--multi-theme-branching)
- [2. Architecture: Plate-First vs. App Chrome & Scene Separation](#2-architecture-plate-first-vs-app-chrome--scene-separation)
- [3. Interface Motion & Glass Surface Craft](#3-interface-motion--glass-craft)
- [4. Full-Frame QA, Cohesion & Real Viewport Checks](#4-full-frame-qa-cohesion--real-viewport-checks)

---

## 1. Concept-First Target Locking & Multi-Theme Branching

- **Never code blind (`Target: none` fails):** Lock at least `3` genuinely distinct visual concept targets (`A`, `B`, `C`) via image generation or camera-edited captures before writing product HTML/CSS/Three.js code. Measuring inter-variant RGB delta (`>= 3/255`) confirms only difference, not craft or cohesion.
- **Isolate parallel visual tracks:** Use the directory layout in [multi-theme branching](../multi-theme.md) (`.dream-loop/themes/theme-{a,b,c}/`) with zero cross-contamination of tokens, shaders, or post-process settings. Expose a clean query switcher (`?theme=a|b|c`) when iterating parallel themes on shared app state.

## 2. Architecture: Plate-First vs. App Chrome & Scene Separation

- **Showcase / editorial pages ("Read first, play last"):** Lead with art-directed widescreen hero plates (e.g. `2.39:1` renders cleanly upscaled via `x4` SR from high-detail plates), full-bleed editorial typography, one accent color per featured section, and zero dark translucent glass boxes covering hero artwork. Group interactive 3D scenes cleanly in a dedicated interactive section below the narrative beats.
- **Separate scene art from DOM chrome:** In apps combining WebGL/canvas with UI controls, freeze scene state/camera/lighting separately from DOM stylesheets and typography. Never sacrifice semantic HTML or accessibility to match a bitmap mockup.
- **No pasted-in stock overlays:** On visual or interactive workspaces, keep status/telemetry grounded in the scene's own typography and tokens rather than dropping generic dark SaaS cards over artwork.

## 3. Interface Motion & Glass Craft

- **Curves:** Use strong ease-out (`cubic-bezier(.23, 1, .32, 1)`) for anything triggered by user input; reserve ease-in-out (`(.77, 0, .175, 1)`) for autonomous on-screen travel (line drawing); never `ease-in`, and use `linear` only for determinate progress bars.
- **Timings:** `120–200 ms` for UI feedback, `350–500 ms` for sheets/drawers/pills, and never `> 700 ms` on interactive user actions.
- **Tactile states:** Press feedback (`:active { transform: scale(.96); }`), switch knobs subtly stretching during activation, exit transitions faster than entrances, and zero sudden "pops" (enter softly with opacity + small translate/blur/scale offsets).
- **Origin-aware & interruptible:** Anchor popovers/docks to their trigger (`transform-origin`), animate tabs with `transform`/`width` rather than layout thrashing, and prefer retargetable CSS transitions over uninterruptible keyframes. Drag-to-dismiss sheets follow pointer input (`transition: none`) before springing back.
- **Glass surfaces & accessibility:** When using translucent glass (`backdrop-filter: blur(22px) saturate(1.5)`), include a 1 px inner top highlight + hairline border, keep text contrast `>= 4.5:1` over worst-case backdrop colors, and honor `@media (prefers-reduced-motion: reduce)`.

## 4. Full-Frame QA, Cohesion & Real Viewport Checks

- **Optical blowout & nav contrast:** Run `scripts/blowout_gate.py` (`clipped_white_share <= 0.05%` at `RGB >= 250`) and inspect desktop (`1440x900`) and phone (`390x844`) captures to confirm navigation links and mobile headers never wash out over bright heroes or collide with subjects.
- **Copy-vs-UI truthfulness:** Verify every capability claimed in visible UI copy (e.g. *"live gauges"* or *"interactive controls"*) is visibly rendered and interactive in that exact view.
- **Two-part cohesion judging:** In multi-surface visual cohesion passes, present `BEFORE | NOW` sheets and ask two separate questions: *(1) Did visual cohesion improve? (2) Did any surface lose content, data clarity, or its signature diagram/chart?* Restyle signature visuals cleanly in flat theme tokens rather than deleting them to game cohesion.
- **Debug CSS specificity directly:** If vision critics repeatedly spot unwanted boxes/pills/shadows that component styles do not emit, inspect the full computed stylesheet order (`<style>` precedence) rather than re-running vision prompts.
- **Real browser interaction pass:** Capture rest, mid-interaction (drawer open, theme toggled), and post-action (toast/feedback) screenshots with `0` console/runtime errors and touch targets `>= 44 px`. See [replay-hardening gates](../replay-hardening-gates.md).

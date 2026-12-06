# Domain Pack: 3D Assets, Blender Lookdev & Digital Twins

When to load: building or refining GLB/Blender 3D props and characters, photo-grounded PBR lookdev, procedural Three.js worlds, or interactive digital twins.

## Contents

- [1. Real-Asset, PBR & Human-Realism Floor](#1-real-asset-pbr--human-realism-floor)
- [2. Lookdev Order & Photorealistic Sets](#2-lookdev-order--photorealistic-sets)
- [3. Zero-Asset Procedural Three.js Worlds](#3-zero-asset-procedural-threejs-worlds)
- [4. Interactive Digital Twins & In-World Telemetry](#4-interactive-digital-twins--in-world-telemetry)
- [5. Real GPU Performance & Frame Integrity Receipts](#5-real-gpu-performance--frame-integrity-receipts)

---

## 1. Real-Asset, PBR & Human-Realism Floor

- **"Photorealistic X from my photos" means a real 3D mesh (GLB/Blender), never 2D cutouts:** Pick the appropriate generator ladder in [3D what works](../3d-what-works.md#pick-the-generator-before-you-model) before masking or segmentation.
- **Ban untextured stand-ins:** Never ship flat solid-color primitive cubes/slabs/cones or blurry vertex-baked/capsule mannequins in hero frames. Use rigged humans with properly fitted accessories (e.g. straps, eyewear) and grounded foot contact shadows, real PBR maps (albedo/diffuse in sRGB; roughness, normal, metalness as linear data), or isolated lookdev coupons calibrated in the target renderer.
- **Inspect close-up hero crops:** Capture and visually verify a native crop of every human figure and key mechanical assembly (subject height `>= 40%` of frame) alongside the wide hero shot.

## 2. Lookdev Order & Photorealistic Sets

Fix scene realism in strict causal order so fine detail isn't wasted on broken fundamentals:

1. **Scale, joints & weight-bearing contact:** Establish real reference dimensions; build continuous bends, welds/fasteners, material wall thickness, and contact shadows/feet meeting the ground with actual occlusion.
2. **Material response & broad lighting:** Start with one primary directional/key light source plus broad fill so roughness bands read clearly at final camera distance before scaling texture resolution.
3. **Localized wear & environment grounding:** Place scuffs, polish, and accumulated dust at real touch points and protected seams with independent frequency scales; vary wear across adjacent copies. Add subtle wall/plaster variation and architectural reveals explained by real occluders.
4. **Calibrated camera & isolated coupons:** Measure placement and bounding proportions in code (projected anchor points), never by visual guess; prove material/shader fixes in isolated lookdev coupons before integrating via deterministic stage order ([owner loop](../owner-loop.md), [photo material grounding](../photo-material-grounding.md)).

## 3. Zero-Asset Procedural Three.js Worlds

When building pure-code WebGL/Three.js architectural sets, flythroughs, or arenas without external texture packs:

- **Lighting stack:** Directional sun with tuned shadow map (`2048+`, clean `normalBias`) + hemisphere fill + exponential horizon-matched `FogExp2` + ACES Filmic tone mapping. Keep sun direction favoring the primary camera approach so key subjects are sculpted rather than buried in flat silhouette shadows.
- **Procedural `<canvas>` textures & instancing:** Generate repeatable stone/plaster/metal/foliage/glow maps in seeded offscreen `<canvas>` textures (always attach a radial alpha/color texture to `THREE.Sprite` markers so they never draw white squares). Group repeated houses, foliage, and trim via `InstancedMesh` with per-instance tinting.
- **Unified terrain & planar reflections:** Share one `terrainH(x, z)` heightfield across structure placement, harbor/water carving, and camera height clamping. Keep planar reflection UV distortion small (`< 0.005`) so interiors/water don't smear. Verify `#include <tonemapping_fragment>` sits on its own GLSL line in custom shaders.

## 4. Interactive Digital Twins & In-World Telemetry

- **Camera-edited `TARGET.json` per view:** Capture real viewports from the product's locked camera and have the image model edit only the target subject, shadow, and local ground while explicitly preserving countable structures. Save SHA-256 hashes per view in `TARGET.json` and inspect `TARGET | PARENT | CANDIDATE` sheets every round.
- **Keep telemetry inside the world:** Render part callout tags pinned in 3D space, physical clipboard/legend cards, and an explicit `SIMULATED` stamp whenever telemetry is synthetic. Never cover 3D twin viewports with stock dark glass SaaS dashboard overlays.
- **Audit full-bleed frame boundaries & optics:** Inspect every camera/viewport PNG before handoff: reject sky planes peeking into void above walls, floors ending in diagonal empty space, stray foreground corner blockers, blank cells in montage sheets, and clipped-white blowout (`scripts/blowout_gate.py`, `<= 0.05%` at `RGB >= 250`).

## 5. Real GPU Performance & Frame Integrity Receipts

- **Never cite headless software WebGL (`SwiftShader` / `llvmpipe`) FPS as mobile GPU performance.** Verify real hardware renderer/adapter identity (WebGL debug renderer strings / WebGPU `adapterInfo`) and zero console/shader errors on desktop and phone viewports (`390x844` touch controls unobstructed).
- **Motion stability & mobile fallback:** Inspect a short camera pan/orbit clip for flickering shadows, floating feet, or highlight popping (`>= 30 fps` real-device target; if heavy 3D threatens mobile responsiveness, serve a pre-rendered loop/video hero on mobile with a one-tap launch into the interactive 3D twin).
- **2-order blind judging + escalation:** Run fresh swapped A/B sessions plus a byte-identical parent-vs-parent null pair (`tie/tie`). After two non-winning rounds in the same class, escalate mechanism (`GRADE -> FORM / ASSET / SET / PLATE`). See [replay-hardening gates](../replay-hardening-gates.md).

---
name: blender-commercial-weave-concept-to-photoshoot
id: blender.commercial.weave_concept_to_photoshoot
version: 1.0.0
level: 1
domain: blender
runtime: blender-bpy
requires: []
---

# Weave Concept-to-Photoshoot Commercial DAG & Gen Effect Pipeline (L1)

Distilled from frame-by-frame deconstruction of bookmarked Weavy / Figma Weave commercial spots (`@Ror_Fly` Marlboro Dakar T5 `2011863130062930274`, Acura NSX `2039363611873706458`) and Figma Weave's 2026 `Gen Effect` + `App Mode` architecture.

## Why This Beats Pure 2D Node Graphs
2D image-only node graphs drift in wheelbase, proportions, and decal placement across angles. This skill locks **true 3D geometry and camera matrices in Blender 5.3 Cycles first**, then applies Rory Flynn's exact serial look-dev DAG and splits cinema + provenance onto one verifiable frame:

1. **`01_base_form.png` (`CAR DESIGN`)** — Neutral matte clay/obsidian silhouette on seamless studio cyc (`z = 0` tire contact locked).
2. **`02_livery_pass.png` (`LIVERY PASS`)** — Geometric brand color-blocking applied onto the exact locked mesh (silhouette IoU `>= 0.94`).
3. **`03_sponsor_lock.png` (`SPONSOR LOCK`)** — High-contrast vector-sharp emblem/badge graphics layered without shifting form or livery.
4. **`04_contact_sheet.png` (`BATCH MULTI-SHOT / CONTACT SHEET`)** — 2×2 synchronized studio turntable (`front_34`, `rear_34`, `wheel_macro`, `top_plan`) rendered from the single 3D master.
5. **`05_photoshoot_gen_effect.png` (`DRONE LOGIC + PHOTOSHOOT + GEN EFFECT`)** — Location transfer (`desert_canyon`, `obsidian_studio`, `neon_wet_tarmac`) + deterministic parametric post-FX pass.
6. **`06_weave_split_ad.png` (`WEAVE SPLIT-SCREEN AD`)** — Top cinema frame + bottom color-coded live provenance DAG embedding actual stage thumbnails and cubic Bézier wires.
7. **`gen_effect_shader.glsl` + `comfyui_gen_effect_v3_schema.json`** — GLSL ES 3.00 fragment shader with `//@uniform` annotations auto-compiled into a ComfyUI V3 (`comfy_api.latest`) + Nodes 2.0 / App Mode slider manifest.

## Call Example
```bash
blender --background --factory-startup --python impl/weave_concept_to_photoshoot.py -- <in_dir> <out_dir>
```

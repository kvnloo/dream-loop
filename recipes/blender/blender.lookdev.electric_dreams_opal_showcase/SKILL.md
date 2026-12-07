---
name: blender-lookdev-electric-dreams-opal-showcase
id: blender.lookdev.electric_dreams_opal_showcase
version: 1.0.0
level: 2
domain: blender
runtime: blender-bpy
requires:
  - blender.material.substrate_opal
  - blender.lightfx.canopy_volumetric_caustics
---

# Electric Dreams Substrate Opal & Canopy Light FX Showcase (L2)

Composes `blender.material.substrate_opal` (L1) and `blender.lightfx.canopy_volumetric_caustics` (L1) onto a continuous Catmull-Clark Sub-D automotive fender/door + wheel-arch + mossy creek diorama with foreground jungle foliage.

## 5-Shot Deterministic Progression
1. `01_car_paint.png` — Metallic forest-teal automotive clearcoat in dappled jungle canopy light & volumetric beams.
2. `02_opal_clean.png` — Live Substrate swap to 3-depth parallax Black Opal with Beer-Lambert clearcoat reflections.
3. `03_opal_dust.png` — Physical powdery dust + directional off-road mud streaks layered ON TOP of clearcoat (C1 zero-seam transition).
4. `04_relight_90deg.png` — `+90°` sun-azimuth relight proving genuine raytraced crystal facet response & volumetric shadow transport.
5. `05_hero_macro_crop.png` — Native macro close-up (`>=40%` height) matching UE 5.2's Rivian door/fender Opal + Dust close-up.

Also exports real-time parity shaders (`substrate_opal.gdshader`, `substrate_opal_threejs.glsl`).

## Call Example
```bash
blender --background --factory-startup --python impl/electric_dreams_showcase.py -- <in_dir> <out_dir>
```

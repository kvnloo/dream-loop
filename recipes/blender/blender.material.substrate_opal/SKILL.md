---
name: blender-material-substrate-opal
id: blender.material.substrate_opal
version: 1.0.0
level: 1
domain: blender
runtime: blender-bpy
---

# Substrate Multi-Slab Black Opal + Clearcoat + C1 Dust/Mud

Builds Epic *Electric Dreams* (UE 5.2 Substrate) Black Opal in Blender 5.3 Cycles/EEVEE and exports matching Godot 4.7 `.gdshader` and Three.js GLSL shaders.

## Optical Architecture (3 Physical Slabs)
1. **Slab 0 — Obsidian Matrix + 3-Depth Snell-Refracted Crystal Flakes:** Exact Snell internal parallax (`IOR 1.48`) samples 3 stacked 3D Voronoi crystalline strata. Each shard carries a unique random 3D facet normal + view-shifted diffraction phase (cyan, cobalt, magenta, rose, emerald, rare gold) lit physically by Cycles raytracing (never flat unlit emission).
2. **Slab 1 — Variable-Depth Optical Clearcoat:** Smooth `Coat Weight=1.0`, `Coat IOR=1.52`, `Coat Roughness=0.035` with Beer-Lambert absorption `exp(-sigma_a * coat_depth)` attenuating deeper strata and darkening thicker glaze monotonically.
3. **Slab 2 — Physical Dust & Directional Mud Streaks ON TOP of Clearcoat:** BSDF-level `Mix Shader` with C1-continuous masks (upward/FBM powdery dust + anisotropic lower-panel brush-scrape mud) that diffuses specular highlights with zero hard seam artifacts.

## Call Example
```bash
blender --background --factory-startup --python impl/substrate_opal.py -- <in_dir> <out_dir>
```
`in_dir/params.json`: `seed`, `opal_mode` (`paint|opal|opal_dust`), `flake_scale`, `parallax_depth`, `coat_depth`, `dust_amount`, `mud_streak_amount`, `resolution`, `samples`, `sun_azimuth_deg`, `render_strip` (bool).

## Failure Modes Caught by Verifier
- Flat diffuse or single-layer tinted paint (fails angular iridescence shift & sparkle variance).
- Dust painted *under* clearcoat (fails specular highlight attenuation on dusty region).
- Binary step dust mask (fails C1 transition continuity gradient ratio).
- Non-monotonic Beer-Lambert depth absorption or clipped-white blowout (`>0.05%`).

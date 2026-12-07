---
name: blender-lightfx-canopy-volumetric-caustics
id: blender.lightfx.canopy_volumetric_caustics
version: 1.0.0
level: 1
domain: blender
runtime: blender-bpy
---

# Jungle Canopy Light FX: Dappled Sun, Anisotropic God-Rays & RGB Caustics

Builds Epic *Electric Dreams* atmospheric light FX in Blender 5.3 Cycles/EEVEE:
1. **Physical Multiple-Scattering Sky + Warm Golden Sun** (`MULTIPLE_SCATTERING`) with controllable azimuth/elevation.
2. **3D Overhead Canopy Leaf-Gobo Rig** with backlit translucent foliage casting crisp dappled sun patterns and emerald bounce light.
3. **Anisotropic Volumetric God-Rays & Humid Mist** (`Principled Volume`, `Anisotropy=0.72`, height-exponential + FBM density falloff keeping foreground blacks crisp).
4. **Chromatic-Dispersed Creek Caustics Projector** (RGB-offset Voronoi `DISTANCE_TO_EDGE` filaments) + **Wet-Rim Mossy Rock Shader**.
5. **Single-Owner Filmic AgX + Subtle Physical Fog-Glow Compositor** (`blowout <= 0.05%`) + M5 Max Metal JIT fix.

## Call Example
```bash
blender --background --factory-startup --python impl/canopy_lightfx.py -- <in_dir> <out_dir>
```

## Failure Modes Caught by Verifier
- Uniform milky fog washing out shadows (`p10_l > 65`) or zero volumetric beam lift vs null.
- Flat un-dappled floodlight missing canopy gobo shadow modulation (`dapple_std`).
- Missing caustic peak highlights on wet creek rocks or static baked lighting failing 90° relight.
- Clipped-white optical blowout (`RGB >= 250` share `> 0.05%`).

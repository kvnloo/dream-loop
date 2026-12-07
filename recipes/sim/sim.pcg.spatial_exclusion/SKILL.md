---
name: sim-pcg-spatial-exclusion
id: sim.pcg.spatial_exclusion
version: 1.0.0
level: 1
domain: sim
runtime: python3.12
---

# Spatial-Communicating PCG Canyon & Exclusion Kernel

Deterministic 1km x 1km (8x8 x 125m tiles) procedural canyon generator with a 100m x 100m handcrafted hero core modeled after UE 5.2 *Electric Dreams*, exporting world IR (`pcg_world.json`), causal assembly-shift proof (`assembly_shift_eval.json`), and OpenUSD `PointInstancer` manifest (`pcg_world.usda`).

## Spatial Architecture
1. **Analytical + Deterministic Noise Canyon Terrain:** Sinuous canyon valley along `Z` with carved creek depression (`-0.85m` to `-1.4m`, ~`6.5m` width), steep limestone valley walls (`|x| > 16m`), and undulating outer karst highlands exported at hero (`48x48` over `[-60, 60]`) and coarse (`32x32` over `[-500, 500]`) resolutions.
2. **C2 Compactly-Supported Assembly Communication:** A movable PCG assembly `(assembly_x, assembly_z, assembly_radius_m)` exerts a smooth C2 compactly-supported repulsion on the creek centerline and drivable vehicle corridor (`min_clearance_m >= 3.4m`), shifting local channel geometry and local spawns while keeping distant tiles (`dist > 48m`) bit-identical (`far_tile_sha_equal: true`).
3. **Zero-Overlap Ecological Spawning:** Per-cell deterministically seeded spatial scatter across 7 classes (`karst_spires`, `trees`, `boulders`, `ferns`, `fallen_trees`, `fog_cards`, `ambient_fauna`) obeying origin hero-core exclusion (`r < 12m`), vehicle corridor exclusion (`dist >= 2.2m + radius`), assembly exclusion (`dist >= 0.75 * assembly_radius`), heightfield grounding (`|y - h| <= 0.02m`), and slope laws (trees `<= 38 deg`, karst spires `>= 26 deg`).

## Call Example
```bash
python3.12 impl/spatial_pcg.py <in_dir> <out_dir>
```
`in_dir/params.json`: `seed`, `world_size_m`, `hero_core_m`, `assembly_x`, `assembly_z`, `assembly_radius_m`, `rockslide_bias`, `tree_density`, `cliff_density`, `enable_fallen_trees`.

## Failure Modes Caught by Verifier
- Floating/sunk ground instances (`|y - sampled_height| > 0.05m`) or obstacles intruding into the drivable vehicle corridor (`dist < 2.0m`).
- Static creek that fails to shift causally when the PCG assembly moves (`|creek_centroid_shift_m| < 1.2m` or far tiles mutated).
- Slope-law violations (trees on steep cliff faces `> 38 deg`, karst spires on flat creek floor `< 24 deg` inside `|x| < 18m`).
- Clumped distributions (`> 85%` in one quadrant) or missing ecological / hero / procedural classes.

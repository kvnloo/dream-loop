#!/usr/bin/env python3
"""Deterministic PROG verifier for sim.pcg.spatial_exclusion (pure Python 3.12 stdlib).

Checks:
  1. Required artifacts present (pcg_world.json, assembly_shift_eval.json, pcg_world.usda with #usda 1.0 + PointInstancers).
  2. Ecological completeness (non-zero karst_spires, trees, boulders, ferns, fog_cards, ambient_fauna; both hero & procedural).
  3. Zero-overlap invariants (0 trees/karst_spires/boulders in vehicle corridor < 2.0m, origin hero exclusion, assembly cylinder).
  4. Grounding & slope law (100% of ground instances |y - sampled_height| <= 0.05m; 0 trees slope > 38 deg; 0 cliffs on flat creek floor).
  5. Causal spatial communication (|creek_centroid_shift_m| >= 1.2, local_delta_instances >= 3, far_tile_sha_equal is True).
  6. Spatial distribution sanity (max quadrant share <= 0.85).
"""
import json
import math
import sys
from pathlib import Path

REQUIRED_FILES = ('pcg_world.json', 'assembly_shift_eval.json', 'pcg_world.usda')
REQUIRED_NONZERO_CLASSES = ('karst_spires', 'trees', 'boulders', 'ferns', 'fog_cards', 'ambient_fauna')
ALL_CLASSES = ('karst_spires', 'trees', 'boulders', 'ferns', 'fallen_trees', 'fog_cards', 'ambient_fauna')
GROUND_CLASSES = ('karst_spires', 'trees', 'boulders', 'ferns', 'fallen_trees')
OBSTACLE_CLASSES = ('trees', 'karst_spires', 'boulders')
AIRBORNE_CLASSES = ('fog_cards', 'ambient_fauna')
REQUIRED_INSTANCE_KEYS = ('id', 'kind', 'x', 'y', 'z', 'yaw', 'scale', 'radius', 'slope_deg', 'tile_id', 'is_procedural')


def _clamp(val, lo, hi):
    return lo if val < lo else (hi if val > hi else val)


def _point_to_segment_dist_2d(px, pz, ax, az, bx, bz):
    vx = bx - ax
    vz = bz - az
    wx = px - ax
    wz = pz - az
    len2 = vx * vx + vz * vz
    if len2 <= 1e-12:
        return math.hypot(wx, wz)
    t = _clamp((wx * vx + wz * vz) / len2, 0.0, 1.0)
    return math.hypot(px - (ax + t * vx), pz - (az + t * vz))


def _dist_to_polyline_2d(px, pz, pts):
    if len(pts) < 2:
        return 1e9
    best = 1e9
    for i in range(len(pts) - 1):
        a = pts[i]
        b = pts[i + 1]
        d = _point_to_segment_dist_2d(px, pz, float(a['x']), float(a['z']), float(b['x']), float(b['z']))
        if d < best:
            best = d
    return best


def _extract_grid(raw):
    if isinstance(raw, dict) and isinstance(raw.get('heights'), list):
        return raw['heights']
    return raw


def _sample_grid_bilinear(grid, bounds_min, bounds_max, x, z):
    res = len(grid)
    span = bounds_max - bounds_min
    step = span / (res - 1)
    fx = _clamp((x - bounds_min) / step, 0.0, res - 1.000001)
    fz = _clamp((z - bounds_min) / step, 0.0, res - 1.000001)
    ix = int(math.floor(fx))
    iz = int(math.floor(fz))
    tx = fx - ix
    tz = fz - iz
    h00 = float(grid[iz][ix])
    h10 = float(grid[iz][ix + 1])
    h01 = float(grid[iz + 1][ix])
    h11 = float(grid[iz + 1][ix + 1])
    h = (
        h00 * (1.0 - tx) * (1.0 - tz)
        + h10 * tx * (1.0 - tz)
        + h01 * (1.0 - tx) * tz
        + h11 * tx * tz
    )
    dh_dx = ((h10 - h00) * (1.0 - tz) + (h11 - h01) * tz) / step
    dh_dz = ((h01 - h00) * (1.0 - tx) + (h11 - h10) * tx) / step
    slope_deg = math.degrees(math.atan(math.hypot(dh_dx, dh_dz)))
    return h, slope_deg


def _is_sha256_hex(val):
    if not isinstance(val, str) or len(val) != 64:
        return False
    return all(ch in '0123456789abcdef' for ch in val)


def verify(art_dir):
    art = Path(art_dir)
    failures = []

    # 1. Required files present & valid USD header
    for name in REQUIRED_FILES:
        if not (art / name).is_file():
            failures.append(f'missing required artifact {name}')
    if failures:
        return False, dict(ok=False, failures=failures)

    usda_text = (art / 'pcg_world.usda').read_text(encoding='utf-8')
    if not usda_text.startswith('#usda 1.0'):
        failures.append('pcg_world.usda does not start with #usda 1.0')
    for cls_name in REQUIRED_NONZERO_CLASSES:
        if f'def PointInstancer "{cls_name}"' not in usda_text:
            failures.append(f'pcg_world.usda missing PointInstancer "{cls_name}"')
    if 'float3[] extent' not in usda_text:
        failures.append('pcg_world.usda missing extent bounds')

    try:
        world = json.loads((art / 'pcg_world.json').read_text(encoding='utf-8'))
        shift_eval = json.loads((art / 'assembly_shift_eval.json').read_text(encoding='utf-8'))
    except (OSError, ValueError) as e:
        return False, dict(ok=False, failures=[f'unreadable json artifact: {e}'])

    hero_hm = _extract_grid(world.get('hero_heightmap'))
    coarse_hm = _extract_grid(world.get('coarse_heightmap'))
    if not (isinstance(hero_hm, list) and len(hero_hm) == 48 and all(isinstance(r, list) and len(r) == 48 for r in hero_hm)):
        failures.append('hero_heightmap must be a 48x48 float grid')
    if not (isinstance(coarse_hm, list) and len(coarse_hm) == 32 and all(isinstance(r, list) and len(r) == 32 for r in coarse_hm)):
        failures.append('coarse_heightmap must be a 32x32 float grid')

    creek_spline = world.get('creek_spline')
    vehicle_spline = world.get('vehicle_spline')
    if not (isinstance(creek_spline, list) and len(creek_spline) == 48):
        failures.append('creek_spline must have 48 points')
    if not (isinstance(vehicle_spline, list) and len(vehicle_spline) == 48):
        failures.append('vehicle_spline must have 48 points')

    assembly = world.get('assembly')
    if not isinstance(assembly, dict) or not all(k in assembly for k in ('x', 'z', 'radius_m')):
        failures.append('assembly missing required x/z/radius_m fields')

    instances = world.get('instances')
    if not isinstance(instances, dict):
        failures.append('instances must be an object grouped by class')

    if failures:
        return False, dict(ok=False, failures=failures)

    hm_meta = world.get('heightmap_meta') or {}
    hero_bounds = hm_meta.get('hero_bounds_m', [-60.0, 60.0])
    world_size_m = float(world.get('world_size_m', 1000.0))
    coarse_bounds = hm_meta.get('coarse_bounds_m', [-world_size_m * 0.5, world_size_m * 0.5])
    hero_lo, hero_hi = float(hero_bounds[0]), float(hero_bounds[1])
    coarse_lo, coarse_hi = float(coarse_bounds[0]), float(coarse_bounds[1])

    def sample_surface(x, z):
        if hero_lo <= x <= hero_hi and hero_lo <= z <= hero_hi:
            return _sample_grid_bilinear(hero_hm, hero_lo, hero_hi, x, z)
        return _sample_grid_bilinear(coarse_hm, coarse_lo, coarse_hi, x, z)

    # 2. Ecological completeness & schema checks
    counts = {}
    all_insts = []
    missing_keys_count = 0
    for cls_name in ALL_CLASSES:
        arr = instances.get(cls_name, [])
        if not isinstance(arr, list):
            failures.append(f'instances.{cls_name} is not a list')
            arr = []
        counts[cls_name] = len(arr)
        for item in arr:
            if not isinstance(item, dict) or any(k not in item for k in REQUIRED_INSTANCE_KEYS):
                missing_keys_count += 1
            else:
                all_insts.append((cls_name, item))

    for cls_name in REQUIRED_NONZERO_CLASSES:
        if counts.get(cls_name, 0) <= 0:
            failures.append(f'missing or empty required ecological class: {cls_name}')

    if missing_keys_count > 0:
        failures.append(f'{missing_keys_count} instances missing required schema keys')

    hero_count = sum(1 for _, item in all_insts if item['is_procedural'] is False)
    proc_count = sum(1 for _, item in all_insts if item['is_procedural'] is True)
    if hero_count < 1:
        failures.append('no hero-core (is_procedural=false) instances present')
    if proc_count < 1:
        failures.append('no tiled procedural (is_procedural=true) instances present')

    # 3. Zero-overlap invariants
    ax = float(assembly['x'])
    az = float(assembly['z'])
    ar = float(assembly['radius_m'])
    asm_excl = ar * 0.75

    corridor_intrusions = 0
    origin_intrusions = 0
    assembly_intrusions = 0
    for cls_name in OBSTACLE_CLASSES:
        for item in instances.get(cls_name, []):
            if not isinstance(item, dict) or any(k not in item for k in REQUIRED_INSTANCE_KEYS):
                continue
            x = float(item['x'])
            z = float(item['z'])
            d_veh = _dist_to_polyline_2d(x, z, vehicle_spline)
            if d_veh < 2.0:
                corridor_intrusions += 1
            if item['is_procedural'] is True and math.hypot(x, z) < 12.0:
                origin_intrusions += 1
            if math.hypot(x - ax, z - az) < asm_excl:
                assembly_intrusions += 1

    if corridor_intrusions > 0:
        failures.append(f'vehicle corridor overlap: {corridor_intrusions} obstacles with dist_to_spline < 2.0m')
    if origin_intrusions > 0:
        failures.append(f'hero core origin exclusion violated: {origin_intrusions} procedural obstacles inside r < 12.0m')
    if assembly_intrusions > 0:
        failures.append(f'assembly exclusion cylinder violated: {assembly_intrusions} obstacles inside r < {asm_excl:.2f}m')

    veh_asm_dist = _dist_to_polyline_2d(ax, az, vehicle_spline)
    veh_asm_clearance = veh_asm_dist - ar
    if veh_asm_clearance < 3.4:
        failures.append(f'vehicle spline clearance around assembly too tight: {veh_asm_clearance:.3f}m < 3.4m')

    # 4. Grounding & slope law
    ground_errors = []
    ground_violations = 0
    airborne_underground = 0
    tree_slope_violations = 0
    cliff_flat_floor_violations = 0

    for cls_name in GROUND_CLASSES:
        for item in instances.get(cls_name, []):
            if not isinstance(item, dict) or any(k not in item for k in REQUIRED_INSTANCE_KEYS):
                continue
            x = float(item['x'])
            y = float(item['y'])
            z = float(item['z'])
            rep_slope = float(item['slope_deg'])
            sh, sslope = sample_surface(x, z)
            err = abs(y - sh)
            ground_errors.append(err)
            if err > 0.05:
                ground_violations += 1
            if cls_name == 'trees':
                if rep_slope > 38.0 or sslope > 40.0:
                    tree_slope_violations += 1
            elif cls_name == 'karst_spires':
                if abs(x) < 18.0 and (rep_slope < 24.0 or sslope < 22.0):
                    cliff_flat_floor_violations += 1

    for cls_name in AIRBORNE_CLASSES:
        for item in instances.get(cls_name, []):
            if not isinstance(item, dict) or any(k not in item for k in REQUIRED_INSTANCE_KEYS):
                continue
            sh, _ = sample_surface(float(item['x']), float(item['z']))
            if float(item['y']) < sh - 0.05:
                airborne_underground += 1

    if ground_violations > 0:
        failures.append(
            f'grounding violated on {ground_violations} ground instances (max_err={max(ground_errors, default=0.0):.4f}m > 0.05m)'
        )
    if airborne_underground > 0:
        failures.append(f'{airborne_underground} airborne instances buried below terrain surface')
    if tree_slope_violations > 0:
        failures.append(f'tree slope law violated: {tree_slope_violations} trees on slope > 38.0 deg')
    if cliff_flat_floor_violations > 0:
        failures.append(f'cliff slope law violated: {cliff_flat_floor_violations} karst_spires on flat creek floor (slope < 24.0 deg, |x| < 18m)')

    # 5. Causal spatial communication
    creek_shift = float(shift_eval.get('creek_centroid_shift_m', 0.0))
    local_deltas = int(shift_eval.get('local_delta_instances', 0))
    far_sha_eq = shift_eval.get('far_tile_sha_equal')
    far_sha_base = shift_eval.get('far_tile_sha_base')
    far_sha_shift = shift_eval.get('far_tile_sha_shifted')

    if abs(creek_shift) < 1.2:
        failures.append(f'insufficient causal creek communication: |creek_centroid_shift_m|={abs(creek_shift):.4f} < 1.2m')
    if local_deltas < 3:
        failures.append(f'insufficient local PCG adaptation: local_delta_instances={local_deltas} < 3')
    if far_sha_eq is not True:
        failures.append(f'far-tile invariance violated: far_tile_sha_equal={far_sha_eq!r}')
    if far_sha_base is not None or far_sha_shift is not None:
        if not (_is_sha256_hex(far_sha_base) and _is_sha256_hex(far_sha_shift) and far_sha_base == far_sha_shift):
            failures.append('far_tile_sha_base and far_tile_sha_shifted must be identical valid SHA-256 digests')

    # 6. Spatial distribution sanity
    quads = {'pp': 0, 'np': 0, 'nn': 0, 'pn': 0}
    for _, item in all_insts:
        qx = 'p' if float(item['x']) >= 0.0 else 'n'
        qz = 'p' if float(item['z']) >= 0.0 else 'n'
        quads[qx + qz] += 1
    total_n = max(1, len(all_insts))
    quad_shares = {k: round(v / total_n, 4) for k, v in quads.items()}
    max_quad_share = max(quad_shares.values()) if quad_shares else 0.0
    if max_quad_share > 0.85:
        failures.append(f'spatial clumping detected: max quadrant share {max_quad_share:.4f} > 0.85')

    report = {
        'ok': not failures,
        'failures': failures,
        'metrics': {
            'total_instances': len(all_insts),
            'hero_count': hero_count,
            'procedural_count': proc_count,
            'counts_by_class': counts,
            'corridor_intrusions': corridor_intrusions,
            'origin_intrusions': origin_intrusions,
            'assembly_intrusions': assembly_intrusions,
            'min_vehicle_clearance_m': round(veh_asm_clearance, 4),
            'max_grounding_error_m': round(max(ground_errors, default=0.0), 6),
            'tree_slope_violations': tree_slope_violations,
            'cliff_flat_floor_violations': cliff_flat_floor_violations,
            'creek_centroid_shift_m': round(creek_shift, 4),
            'local_delta_instances': local_deltas,
            'far_tile_sha_equal': bool(far_sha_eq is True),
            'quadrant_shares': quad_shares,
            'max_quadrant_share': max_quad_share,
        },
    }
    return not failures, report


if __name__ == '__main__':
    if len(sys.argv) < 2:
        print(json.dumps(dict(ok=False, failures=['usage: verify.py <artifact_dir>']), sort_keys=True))
        sys.exit(1)
    ok, rep = verify(sys.argv[1])
    print(json.dumps(rep, sort_keys=True))
    sys.exit(0 if ok else 1)

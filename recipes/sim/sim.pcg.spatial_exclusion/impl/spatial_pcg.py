#!/usr/bin/env python3
"""Deterministic spatial-communicating PCG canyon kernel for UE 5.2 Electric Dreams.

CLI:
    python3.12 impl/spatial_pcg.py <in_dir> <out_dir>

Reads optional <in_dir>/params.json and emits:
  - pcg_world.json
  - assembly_shift_eval.json
  - pcg_world.usda
"""
import hashlib
import json
import math
import random
import sys
from pathlib import Path

DEFAULT_PARAMS = {
    'seed': 42,
    'world_size_m': 1000.0,
    'hero_core_m': 100.0,
    'assembly_x': 4.5,
    'assembly_z': 12.0,
    'assembly_radius_m': 7.5,
    'rockslide_bias': 0.35,
    'tree_density': 1.0,
    'cliff_density': 1.0,
    'enable_fallen_trees': True,
}

HERO_HALF_M = 60.0
HERO_RES = 48
COARSE_RES = 32
SPLINE_PTS = 48
ASSEMBLY_Z_INFLUENCE_M = 21.0
FAR_TILE_RADIUS_M = 48.0

CLASS_ORDER = (
    'karst_spires',
    'trees',
    'boulders',
    'ferns',
    'fallen_trees',
    'fog_cards',
    'ambient_fauna',
)

GROUND_CLASSES = frozenset({'karst_spires', 'trees', 'boulders', 'ferns', 'fallen_trees'})


def _clamp(val, lo, hi):
    return lo if val < lo else (hi if val > hi else val)


def _smoothstep(edge0, edge1, x):
    if edge1 <= edge0:
        return 1.0 if x >= edge1 else 0.0
    t = _clamp((x - edge0) / (edge1 - edge0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def smooth_bump_c2(dist, radius):
    """Compactly supported C2 bump kernel on [0, radius); strictly 0 for dist >= radius."""
    if radius <= 0.0 or dist >= radius:
        return 0.0
    t = dist / radius
    s = 1.0 - t * t
    return s * s * s


def _hash_u32(ix, iz, seed):
    h = (ix * 374761393 + iz * 668265263 + seed * 1442695041) & 0xFFFFFFFF
    h = ((h ^ (h >> 13)) * 1274126177) & 0xFFFFFFFF
    h = (h ^ (h >> 16)) & 0xFFFFFFFF
    return h


def _value_noise_2d(x, z, seed):
    ix = math.floor(x)
    iz = math.floor(z)
    fx = x - ix
    fz = z - iz
    # C2 quintic fade
    ux = fx * fx * fx * (fx * (fx * 6.0 - 15.0) + 10.0)
    uz = fz * fz * fz * (fz * (fz * 6.0 - 15.0) + 10.0)
    v00 = (_hash_u32(ix, iz, seed) / 4294967295.0) * 2.0 - 1.0
    v10 = (_hash_u32(ix + 1, iz, seed) / 4294967295.0) * 2.0 - 1.0
    v01 = (_hash_u32(ix, iz + 1, seed) / 4294967295.0) * 2.0 - 1.0
    v11 = (_hash_u32(ix + 1, iz + 1, seed) / 4294967295.0) * 2.0 - 1.0
    a = v00 + (v10 - v00) * ux
    b = v01 + (v11 - v01) * ux
    return a + (b - a) * uz


def _fbm_2d(x, z, seed, octaves=2):
    total = 0.0
    amp = 0.5
    freq = 1.0
    norm = 0.0
    for oct_i in range(octaves):
        total += amp * _value_noise_2d(x * freq, z * freq, seed + oct_i * 1013)
        norm += amp
        amp *= 0.5
        freq *= 2.03
    return total / max(norm, 1e-9)


def _cell_rng(seed, tag, cx, cz):
    key = f'{seed}:{tag}:{cx}:{cz}'.encode('utf-8')
    digest = hashlib.sha256(key).digest()
    return random.Random(int.from_bytes(digest[:8], 'big'))


def _base_creek_x(z, seed):
    phase = ((seed % 997) / 997.0) * 2.0 * math.pi
    return 2.6 * math.sin(z * 0.028 + phase * 0.15) + 1.05 * math.cos(z * 0.063 + 0.5)


def creek_center_x(z, assembly_x, assembly_z, assembly_radius, seed):
    """Creek centerline with smooth C2 compactly-supported repulsion from the movable assembly."""
    base_here = _base_creek_x(z, seed)
    dz = abs(z - assembly_z)
    if dz >= ASSEMBLY_Z_INFLUENCE_M:
        return base_here
    wz = smooth_bump_c2(dz, ASSEMBLY_Z_INFLUENCE_M)
    base_at_az = _base_creek_x(assembly_z, seed)
    side = -1.0 if assembly_x >= base_at_az else 1.0
    target_clear = assembly_radius + 5.6
    gap_needed = max(0.0, target_clear - side * (base_here - assembly_x))
    return base_here + side * gap_needed * wz


def _base_vehicle_x(z, seed):
    return _base_creek_x(z, seed) - 2.0 + 1.0 * math.cos(z * 0.041 + 0.3)


def vehicle_center_x(z, assembly_x, assembly_z, assembly_radius, seed):
    """Drivable vehicle corridor spline maintaining >= 3.4m clearance outside assembly radius."""
    base_here = _base_vehicle_x(z, seed)
    dz = abs(z - assembly_z)
    if dz >= ASSEMBLY_Z_INFLUENCE_M:
        return base_here
    wz = smooth_bump_c2(dz, ASSEMBLY_Z_INFLUENCE_M)
    base_at_az = _base_vehicle_x(assembly_z, seed)
    side = -1.0 if assembly_x >= base_at_az else 1.0
    target_clear = assembly_radius + 5.4
    gap_needed = max(0.0, target_clear - side * (base_here - assembly_x))
    return base_here + side * gap_needed * wz


def terrain_height(x, z, assembly_x, assembly_z, assembly_radius, seed):
    """Analytical + deterministic noise canyon terrain height (meters, Y-up)."""
    bx = _base_creek_x(z, seed)
    u = abs(x - bx)

    # Gentle rolling canyon valley floor
    floor_h = (
        0.58 * _fbm_2d(x * 0.032, z * 0.032, seed + 11, octaves=2)
        + 0.22 * math.sin(z * 0.048) * math.cos(x * 0.065)
    )

    # Steep canyon walls rising sharply beyond |x - bx| > 16m
    t_wall = _clamp((u - 16.0) / 36.0, 0.0, 1.0)
    s_wall = t_wall * t_wall * (3.0 - 2.0 * t_wall)
    wall_h = 30.0 * s_wall

    # Outer karst highlands (smooth macro limestone ridges + jungle terraces)
    w_outer = _smoothstep(46.0, 74.0, u)
    if w_outer > 0.0:
        ridge_a = math.sin(x * 0.038 + 0.4 * math.sin(z * 0.021 + seed * 0.17))
        ridge_b = math.cos(z * 0.036 - 0.35 * math.cos(x * 0.023 + seed * 0.29))
        highland_h = (
            19.0 * ridge_a * ridge_b
            + 14.5 * math.sin((x + z) * 0.025 + seed * 0.13)
            + 11.5 * _fbm_2d(x * 0.009, z * 0.009, seed + 73, octaves=2)
        )
    else:
        highland_h = 0.0

    # Carved creek bed depression (-0.94m to -1.30m, ~6.5m width, strictly compact)
    cx = creek_center_x(z, assembly_x, assembly_z, assembly_radius, seed)
    dc = abs(x - cx)
    creek_depth = 0.0
    if dc < 6.8:
        depth_amp = 1.12 + 0.18 * math.sin(z * 0.085 + seed * 0.11)
        creek_depth = -depth_amp * smooth_bump_c2(dc, 6.8)

    # Movable assembly mossy boulder / cliff shoulder mound (compact 2D C2 bump)
    da = math.hypot(x - assembly_x, z - assembly_z)
    mound_r = assembly_radius + 4.5
    assembly_mound = 1.65 * smooth_bump_c2(da, mound_r) if da < mound_r else 0.0

    return floor_h + wall_h + w_outer * highland_h + creek_depth + assembly_mound


def _build_heightmap(bounds_min, bounds_max, res, ax, az, ar, seed):
    span = bounds_max - bounds_min
    step = span / (res - 1)
    grid = []
    for iz in range(res):
        z = bounds_min + iz * step
        row = []
        for ix in range(res):
            x = bounds_min + ix * step
            h = terrain_height(x, z, ax, az, ar, seed)
            row.append(round(h, 4))
        grid.append(row)
    return grid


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
    h00 = grid[iz][ix]
    h10 = grid[iz][ix + 1]
    h01 = grid[iz + 1][ix]
    h11 = grid[iz + 1][ix + 1]
    h = (
        h00 * (1.0 - tx) * (1.0 - tz)
        + h10 * tx * (1.0 - tz)
        + h01 * (1.0 - tx) * tz
        + h11 * tx * tz
    )
    dh_dx = ((h10 - h00) * (1.0 - tz) + (h11 - h01) * tz) / step
    dh_dz = ((h01 - h00) * (1.0 - tx) + (h11 - h10) * tx) / step
    slope_deg = math.degrees(math.atan(math.hypot(dh_dx, dh_dz)))
    return h, slope_deg, dh_dx, dh_dz


def _sample_surface(x, z, hero_hm, coarse_hm, world_half_m):
    if -HERO_HALF_M <= x <= HERO_HALF_M and -HERO_HALF_M <= z <= HERO_HALF_M:
        return _sample_grid_bilinear(hero_hm, -HERO_HALF_M, HERO_HALF_M, x, z)
    return _sample_grid_bilinear(coarse_hm, -world_half_m, world_half_m, x, z)


def _point_to_segment_dist_2d(px, pz, ax, az, bx, bz):
    vx = bx - ax
    vz = bz - az
    wx = px - ax
    wz = pz - az
    len2 = vx * vx + vz * vz
    if len2 <= 1e-12:
        return math.hypot(wx, wz)
    t = _clamp((wx * vx + wz * vz) / len2, 0.0, 1.0)
    proj_x = ax + t * vx
    proj_z = az + t * vz
    return math.hypot(px - proj_x, pz - proj_z)


def _dist_to_polyline_2d(px, pz, spline_pts):
    best = 1e9
    for i in range(len(spline_pts) - 1):
        a = spline_pts[i]
        b = spline_pts[i + 1]
        d = _point_to_segment_dist_2d(px, pz, a['x'], a['z'], b['x'], b['z'])
        if d < best:
            best = d
    return best


def _dist_to_vehicle_corridor(x, z, vehicle_spline, ax, az, ar, seed):
    cont_d = abs(x - vehicle_center_x(z, ax, az, ar, seed))
    if abs(z) <= HERO_HALF_M + 2.0:
        poly_d = _dist_to_polyline_2d(x, z, vehicle_spline)
        return min(cont_d, poly_d)
    return cont_d


def _tile_id_for(x, z, world_size_m):
    half = world_size_m * 0.5
    tile_sz = world_size_m / 8.0
    ix = int(_clamp(math.floor((x + half) / tile_sz), 0, 7))
    iz = int(_clamp(math.floor((z + half) / tile_sz), 0, 7))
    return f'tile_{ix}_{iz}'


def _make_instance(inst_id, kind, x, y, z, yaw, scale, radius, slope_deg, tile_id, is_procedural, extra=None):
    rec = {
        'id': inst_id,
        'kind': kind,
        'x': round(x, 4),
        'y': round(y, 4),
        'z': round(z, 4),
        'yaw': round(yaw, 4),
        'scale': round(scale, 4),
        'radius': round(radius, 4),
        'slope_deg': round(slope_deg, 3),
        'tile_id': tile_id,
        'is_procedural': bool(is_procedural),
    }
    if extra:
        rec.update(extra)
    return rec


def normalize_params(raw_params):
    p = dict(DEFAULT_PARAMS)
    if isinstance(raw_params, dict):
        for k in DEFAULT_PARAMS:
            if k in raw_params and raw_params[k] is not None:
                p[k] = raw_params[k]
    return {
        'seed': int(p['seed']),
        'world_size_m': float(_clamp(float(p['world_size_m']), 200.0, 4000.0)),
        'hero_core_m': float(_clamp(float(p['hero_core_m']), 40.0, 200.0)),
        'assembly_x': float(p['assembly_x']),
        'assembly_z': float(p['assembly_z']),
        'assembly_radius_m': float(_clamp(float(p['assembly_radius_m']), 3.0, 18.0)),
        'rockslide_bias': float(_clamp(float(p['rockslide_bias']), -1.0, 1.0)),
        'tree_density': float(_clamp(float(p['tree_density']), 0.1, 2.0)),
        'cliff_density': float(_clamp(float(p['cliff_density']), 0.2, 2.0)),
        'enable_fallen_trees': bool(p['enable_fallen_trees']),
    }


def _solve_world(params):
    seed = params['seed']
    world_size_m = params['world_size_m']
    world_half = world_size_m * 0.5
    hero_core_m = params['hero_core_m']
    ax = params['assembly_x']
    az = params['assembly_z']
    ar = params['assembly_radius_m']
    rockslide_bias = params['rockslide_bias']
    tree_density = params['tree_density']
    cliff_density = params['cliff_density']
    enable_fallen_trees = params['enable_fallen_trees']

    hero_hm = _build_heightmap(-HERO_HALF_M, HERO_HALF_M, HERO_RES, ax, az, ar, seed)
    coarse_hm = _build_heightmap(-world_half, world_half, COARSE_RES, ax, az, ar, seed)

    # Build 48-pt creek spline and vehicle corridor spline over z in [-60, 60]
    creek_spline = []
    vehicle_spline = []
    for i in range(SPLINE_PTS):
        z = -HERO_HALF_M + (2.0 * HERO_HALF_M) * (i / (SPLINE_PTS - 1))
        cx = creek_center_x(z, ax, az, ar, seed)
        cy, _, _, _ = _sample_surface(cx, z, hero_hm, coarse_hm, world_half)
        creek_w = 6.2 + 0.6 * math.sin(z * 0.11 + seed * 0.07)
        creek_spline.append({
            'x': round(cx, 4),
            'y': round(cy, 4),
            'z': round(z, 4),
            'width_m': round(creek_w, 3),
        })

        vx = vehicle_center_x(z, ax, az, ar, seed)
        vy, _, _, _ = _sample_surface(vx, z, hero_hm, coarse_hm, world_half)
        vehicle_spline.append({
            'x': round(vx, 4),
            'y': round(vy, 4),
            'z': round(z, 4),
            'corridor_half_width_m': 2.2,
        })

    ay, _, _, _ = _sample_surface(ax, az, hero_hm, coarse_hm, world_half)
    min_veh_center_dist = _dist_to_polyline_2d(ax, az, vehicle_spline)
    min_veh_clearance = min_veh_center_dist - ar
    min_creek_center_dist = _dist_to_polyline_2d(ax, az, creek_spline)
    min_creek_clearance = min_creek_center_dist - ar

    instances = {k: [] for k in CLASS_ORDER}
    asm_excl = ar * 0.75

    # --- 1. Handcrafted Hero-Core Props (is_procedural = False) ---
    # Hero mossy creek boulders inside hero core (r < 12m allowed for hero-tagged props,
    # strictly respecting vehicle corridor and assembly exclusion)
    hero_boulder_specs = [
        (-7.2, -6.5, 1.15, 0.4),
        (5.4, -8.2, 0.95, 1.3),
        (-6.0, 2.5, 1.05, 2.2),
        (6.8, -2.0, 1.25, 3.1),
        (5.8, 5.5, 0.90, 4.0),
        (-8.4, 7.2, 1.10, 5.1),
    ]
    for idx, (ox, oz, rad, yaw) in enumerate(hero_boulder_specs):
        cx_local = creek_center_x(oz, ax, az, ar, seed)
        side = 1.0 if ox >= 0.0 else -1.0
        bx = cx_local + side * (3.6 + 0.45 * (idx % 3))
        bz = oz
        # Keep inside hero core and strictly outside vehicle corridor & assembly
        dv = _dist_to_vehicle_corridor(bx, bz, vehicle_spline, ax, az, ar, seed)
        if dv < 2.4 + rad:
            bx = cx_local - side * (4.0 + 0.45 * (idx % 3))
            dv = _dist_to_vehicle_corridor(bx, bz, vehicle_spline, ax, az, ar, seed)
        da = math.hypot(bx - ax, bz - az)
        if dv >= 2.4 + rad and da >= asm_excl + rad + 0.5:
            hy, slope_deg, _, _ = _sample_surface(bx, bz, hero_hm, coarse_hm, world_half)
            instances['boulders'].append(_make_instance(
                f'hero_creek_boulder_{idx:02d}',
                'boulder',
                bx, hy, bz,
                yaw, round(rad * 0.95, 4), rad, slope_deg,
                _tile_id_for(bx, bz, world_size_m),
                False,
            ))

    # Hero riverbank fern clusters inside hero core
    hero_fern_specs = [
        (-1.0, -9.0), (1.0, -7.0), (-1.0, -4.0), (1.0, -1.5),
        (-1.0, 1.5), (1.0, 4.0), (-1.0, 7.0), (1.0, 9.5),
    ]
    for idx, (side, fz) in enumerate(hero_fern_specs):
        cx_local = creek_center_x(fz, ax, az, ar, seed)
        rad = 0.65 + 0.05 * (idx % 3)
        fx = cx_local + side * (3.1 + 0.35 * (idx % 2))
        dv = _dist_to_vehicle_corridor(fx, fz, vehicle_spline, ax, az, ar, seed)
        if dv < 1.65:
            fx = cx_local - side * (3.4 + 0.35 * (idx % 2))
            dv = _dist_to_vehicle_corridor(fx, fz, vehicle_spline, ax, az, ar, seed)
        da = math.hypot(fx - ax, fz - az)
        if dv >= 1.65 and da >= asm_excl + rad + 0.3:
            hy, slope_deg, _, _ = _sample_surface(fx, fz, hero_hm, coarse_hm, world_half)
            if slope_deg <= 36.0:
                instances['ferns'].append(_make_instance(
                    f'hero_creek_fern_{idx:02d}',
                    'fern',
                    fx, hy, fz,
                    round((idx * 1.17) % (2.0 * math.pi), 4),
                    round(0.95 + 0.1 * (idx % 3), 4),
                    rad, slope_deg,
                    _tile_id_for(fx, fz, world_size_m),
                    False,
                ))

    # Hero mossy fallen-tree portal spanning the creek near z = 26.0m
    portal_z = 26.0
    portal_cx = creek_center_x(portal_z, ax, az, ar, seed)
    portal_rad = 1.2
    portal_x = portal_cx + 4.4
    if _dist_to_vehicle_corridor(portal_x, portal_z, vehicle_spline, ax, az, ar, seed) < 2.6 + portal_rad:
        portal_x = portal_cx - 4.4
    if math.hypot(portal_x - ax, portal_z - az) < asm_excl + portal_rad + 0.5:
        portal_z = 29.0
        portal_cx = creek_center_x(portal_z, ax, az, ar, seed)
        portal_x = portal_cx + 4.4
        if _dist_to_vehicle_corridor(portal_x, portal_z, vehicle_spline, ax, az, ar, seed) < 2.6 + portal_rad:
            portal_x = portal_cx - 4.4
    py, pslope, _, _ = _sample_surface(portal_x, portal_z, hero_hm, coarse_hm, world_half)
    instances['fallen_trees'].append(_make_instance(
        'hero_fallen_tree_portal_00',
        'fallen_tree',
        portal_x, py, portal_z,
        round(math.pi * 0.5 + 0.14, 4),
        1.45,
        portal_rad,
        pslope,
        _tile_id_for(portal_x, portal_z, world_size_m),
        False,
        extra={'span_m': 9.8, 'role': 'creek_portal'},
    ))

    # --- 2. Procedural Karst Spires (inner canyon walls + outer 1km highlands) ---
    # Inner canyon rim spires (cell_size = 20m in [-60, 60] x [-60, 60])
    inner_spire_cell = 18.0
    n_is = int(math.floor(HERO_HALF_M / inner_spire_cell))
    for cz in range(-n_is, n_is):
        for cx in range(-n_is, n_is):
            rng = _cell_rng(seed, 'karst_inner', cx, cz)
            x = (cx + rng.uniform(0.18, 0.82)) * inner_spire_cell
            z = (cz + rng.uniform(0.18, 0.82)) * inner_spire_cell
            if abs(x) > HERO_HALF_M - 1.0 or abs(z) > HERO_HALF_M - 1.0:
                continue
            prob = _clamp(0.45 * cliff_density, 0.12, 0.92)
            if rng.random() > prob:
                continue
            height_m = rng.uniform(22.0, 48.0)
            rad = rng.uniform(3.6, 7.2)
            yaw = rng.uniform(0.0, 2.0 * math.pi)
            if math.hypot(x, z) < 14.0 + rad:
                continue
            if math.hypot(x - ax, z - az) < asm_excl + rad + 0.5:
                continue
            if _dist_to_vehicle_corridor(x, z, vehicle_spline, ax, az, ar, seed) < 2.6 + rad:
                continue
            hy, slope_deg, _, _ = _sample_surface(x, z, hero_hm, coarse_hm, world_half)
            if slope_deg < 26.5:
                continue
            tid = _tile_id_for(x, z, world_size_m)
            instances['karst_spires'].append(_make_instance(
                f'karst_in_{tid}_{cx}_{cz}',
                'karst_spire',
                x, hy, z, yaw, height_m / 30.0, rad, slope_deg, tid, True,
                extra={'height_m': round(height_m, 2)},
            ))

    # Outer 1km x 1km karst spires (cell_size = 60m across [-480, 480])
    outer_spire_cell = 60.0
    n_os = int(math.floor((world_half - 20.0) / outer_spire_cell))
    for cz in range(-n_os, n_os):
        for cx in range(-n_os, n_os):
            rng = _cell_rng(seed, 'karst_outer', cx, cz)
            x = (cx + rng.uniform(0.18, 0.82)) * outer_spire_cell
            z = (cz + rng.uniform(0.18, 0.82)) * outer_spire_cell
            if abs(x) <= HERO_HALF_M + 2.0 and abs(z) <= HERO_HALF_M + 2.0:
                continue
            if abs(x) > world_half - 12.0 or abs(z) > world_half - 12.0:
                continue
            prob = _clamp(0.42 * cliff_density, 0.14, 0.92)
            if rng.random() > prob:
                continue
            height_m = rng.uniform(18.0, 55.0)
            rad = rng.uniform(4.0, 9.0)
            yaw = rng.uniform(0.0, 2.0 * math.pi)
            if _dist_to_vehicle_corridor(x, z, vehicle_spline, ax, az, ar, seed) < 2.8 + rad:
                continue
            hy, slope_deg, _, _ = _sample_surface(x, z, hero_hm, coarse_hm, world_half)
            if slope_deg < 26.5:
                continue
            tid = _tile_id_for(x, z, world_size_m)
            instances['karst_spires'].append(_make_instance(
                f'karst_out_{tid}_{cx}_{cz}',
                'karst_spire',
                x, hy, z, yaw, height_m / 30.0, rad, slope_deg, tid, True,
                extra={'height_m': round(height_m, 2)},
            ))

    # --- 3. Procedural Jungle Canopy Trees ---
    # Hero canyon valley benches (cell_size = 8.5m in [-59, 59])
    inner_tree_cell = 8.5
    n_it = int(math.floor((HERO_HALF_M - 1.0) / inner_tree_cell))
    for cz in range(-n_it, n_it):
        for cx in range(-n_it, n_it):
            rng = _cell_rng(seed, 'tree_inner', cx, cz)
            x = (cx + rng.uniform(0.16, 0.84)) * inner_tree_cell
            z = (cz + rng.uniform(0.16, 0.84)) * inner_tree_cell
            if abs(x) > HERO_HALF_M - 1.0 or abs(z) > HERO_HALF_M - 1.0:
                continue
            prob = _clamp(0.48 * tree_density, 0.08, 0.92)
            if rng.random() > prob:
                continue
            rad = rng.uniform(1.15, 2.35)
            scale = rng.uniform(0.80, 1.55)
            yaw = rng.uniform(0.0, 2.0 * math.pi)
            if math.hypot(x, z) < 12.0 + rad:
                continue
            if math.hypot(x - ax, z - az) < asm_excl + rad + 0.4:
                continue
            if _dist_to_vehicle_corridor(x, z, vehicle_spline, ax, az, ar, seed) < 2.5 + rad:
                continue
            cx_creek = creek_center_x(z, ax, az, ar, seed)
            if abs(x - cx_creek) < 2.6 + rad:
                continue
            hy, slope_deg, _, _ = _sample_surface(x, z, hero_hm, coarse_hm, world_half)
            if slope_deg > 36.5:
                continue
            tid = _tile_id_for(x, z, world_size_m)
            instances['trees'].append(_make_instance(
                f'tree_in_{tid}_{cx}_{cz}',
                'tree',
                x, hy, z, yaw, scale, rad, slope_deg, tid, True,
            ))

    # Outer 1km x 1km jungle terraces (cell_size = 44m across [-484, 484])
    outer_tree_cell = 44.0
    n_ot = int(math.floor((world_half - 16.0) / outer_tree_cell))
    for cz in range(-n_ot, n_ot):
        for cx in range(-n_ot, n_ot):
            rng = _cell_rng(seed, 'tree_outer', cx, cz)
            x = (cx + rng.uniform(0.16, 0.84)) * outer_tree_cell
            z = (cz + rng.uniform(0.16, 0.84)) * outer_tree_cell
            if abs(x) <= HERO_HALF_M + 2.0 and abs(z) <= HERO_HALF_M + 2.0:
                continue
            if abs(x) > world_half - 10.0 or abs(z) > world_half - 10.0:
                continue
            prob = _clamp(0.46 * tree_density, 0.10, 0.92)
            if rng.random() > prob:
                continue
            rad = rng.uniform(1.3, 2.6)
            scale = rng.uniform(0.85, 1.75)
            yaw = rng.uniform(0.0, 2.0 * math.pi)
            if _dist_to_vehicle_corridor(x, z, vehicle_spline, ax, az, ar, seed) < 2.5 + rad:
                continue
            hy, slope_deg, _, _ = _sample_surface(x, z, hero_hm, coarse_hm, world_half)
            if slope_deg > 36.5:
                continue
            tid = _tile_id_for(x, z, world_size_m)
            instances['trees'].append(_make_instance(
                f'tree_out_{tid}_{cx}_{cz}',
                'tree',
                x, hy, z, yaw, scale, rad, slope_deg, tid, True,
            ))

    # --- 4. Procedural Creek & Rockslide Talus Boulders (steered by rockslide_bias) ---
    inner_boulder_cell = 9.0
    n_ib = int(math.floor((HERO_HALF_M - 3.0) / inner_boulder_cell))
    for cz in range(-n_ib, n_ib):
        for cx in range(-n_ib, n_ib):
            rng = _cell_rng(seed, 'boulder_inner', cx, cz)
            x0 = (cx + rng.uniform(0.18, 0.82)) * inner_boulder_cell
            z0 = (cz + rng.uniform(0.18, 0.82)) * inner_boulder_cell
            if abs(x0) > HERO_HALF_M - 3.5 or abs(z0) > HERO_HALF_M - 3.5:
                continue
            rad = rng.uniform(0.55, 1.65)
            scale = rng.uniform(0.65, 1.85)
            yaw = rng.uniform(0.0, 2.0 * math.pi)
            cx_creek = creek_center_x(z0, ax, az, ar, seed)
            near_creek = abs(x0 - cx_creek) <= 13.5
            _, s0, gx, gz = _sample_surface(x0, z0, hero_hm, coarse_hm, world_half)
            talus_zone = 10.0 <= s0 <= 46.0
            if not (near_creek or talus_zone):
                continue
            prob = 0.38 if near_creek else 0.24
            if rng.random() > prob:
                continue
            # Steer downslope + cross-canyon talus drift by rockslide_bias (strictly bounded <= 2.2m)
            gmag = math.hypot(gx, gz)
            if gmag > 0.04:
                dx_slide = (-gx / gmag) * (1.1 * abs(rockslide_bias)) + 0.9 * rockslide_bias
                dz_slide = (-gz / gmag) * (1.1 * abs(rockslide_bias))
            else:
                dx_slide = 0.75 * rockslide_bias
                dz_slide = 0.0
            d_mag = math.hypot(dx_slide, dz_slide)
            if d_mag > 2.2:
                dx_slide *= 2.2 / d_mag
                dz_slide *= 2.2 / d_mag
            x = _clamp(x0 + dx_slide, -HERO_HALF_M + 1.0, HERO_HALF_M - 1.0)
            z = _clamp(z0 + dz_slide, -HERO_HALF_M + 1.0, HERO_HALF_M - 1.0)
            if math.hypot(x, z) < 12.0 + rad:
                continue
            if math.hypot(x - ax, z - az) < asm_excl + rad + 0.4:
                continue
            if _dist_to_vehicle_corridor(x, z, vehicle_spline, ax, az, ar, seed) < 2.5 + rad:
                continue
            hy, slope_deg, _, _ = _sample_surface(x, z, hero_hm, coarse_hm, world_half)
            tid = _tile_id_for(x, z, world_size_m)
            instances['boulders'].append(_make_instance(
                f'boulder_in_{tid}_{cx}_{cz}',
                'boulder',
                x, hy, z, yaw, scale, rad, slope_deg, tid, True,
            ))

    outer_boulder_cell = 70.0
    n_ob = int(math.floor((world_half - 20.0) / outer_boulder_cell))
    for cz in range(-n_ob, n_ob):
        for cx in range(-n_ob, n_ob):
            rng = _cell_rng(seed, 'boulder_outer', cx, cz)
            x0 = (cx + rng.uniform(0.18, 0.82)) * outer_boulder_cell
            z0 = (cz + rng.uniform(0.18, 0.82)) * outer_boulder_cell
            if abs(x0) <= HERO_HALF_M + 4.0 and abs(z0) <= HERO_HALF_M + 4.0:
                continue
            if abs(x0) > world_half - 14.0 or abs(z0) > world_half - 14.0:
                continue
            if rng.random() > 0.34:
                continue
            rad = rng.uniform(0.8, 2.0)
            scale = rng.uniform(0.8, 2.1)
            yaw = rng.uniform(0.0, 2.0 * math.pi)
            _, _, gx, gz = _sample_surface(x0, z0, hero_hm, coarse_hm, world_half)
            gmag = math.hypot(gx, gz)
            dx_slide = ((-gx / gmag) * 1.4 + 0.8 * rockslide_bias) if gmag > 0.04 else (0.7 * rockslide_bias)
            dz_slide = ((-gz / gmag) * 1.4) if gmag > 0.04 else 0.0
            x = _clamp(x0 + dx_slide, -world_half + 8.0, world_half - 8.0)
            z = _clamp(z0 + dz_slide, -world_half + 8.0, world_half - 8.0)
            if abs(x) <= HERO_HALF_M + 1.0 and abs(z) <= HERO_HALF_M + 1.0:
                continue
            if _dist_to_vehicle_corridor(x, z, vehicle_spline, ax, az, ar, seed) < 2.5 + rad:
                continue
            hy, slope_deg, _, _ = _sample_surface(x, z, hero_hm, coarse_hm, world_half)
            tid = _tile_id_for(x, z, world_size_m)
            instances['boulders'].append(_make_instance(
                f'boulder_out_{tid}_{cx}_{cz}',
                'boulder',
                x, hy, z, yaw, scale, rad, slope_deg, tid, True,
            ))

    # --- 5. Procedural Riverbank & Terrace Ferns ---
    inner_fern_cell = 6.0
    n_if = int(math.floor((HERO_HALF_M - 1.5) / inner_fern_cell))
    for cz in range(-n_if, n_if):
        for cx in range(-n_if, n_if):
            rng = _cell_rng(seed, 'fern_inner', cx, cz)
            x = (cx + rng.uniform(0.16, 0.84)) * inner_fern_cell
            z = (cz + rng.uniform(0.16, 0.84)) * inner_fern_cell
            if abs(x) > HERO_HALF_M - 1.5 or abs(z) > HERO_HALF_M - 1.5:
                continue
            cx_creek = creek_center_x(z, ax, az, ar, seed)
            dc = abs(x - cx_creek)
            if not (1.6 <= dc <= 13.0):
                continue
            if rng.random() > 0.56:
                continue
            rad = rng.uniform(0.38, 0.92)
            scale = rng.uniform(0.65, 1.40)
            yaw = rng.uniform(0.0, 2.0 * math.pi)
            if math.hypot(x - ax, z - az) < asm_excl + rad + 0.25:
                continue
            if _dist_to_vehicle_corridor(x, z, vehicle_spline, ax, az, ar, seed) < 1.65:
                continue
            hy, slope_deg, _, _ = _sample_surface(x, z, hero_hm, coarse_hm, world_half)
            if slope_deg > 36.0:
                continue
            tid = _tile_id_for(x, z, world_size_m)
            instances['ferns'].append(_make_instance(
                f'fern_in_{tid}_{cx}_{cz}',
                'fern',
                x, hy, z, yaw, scale, rad, slope_deg, tid, True,
            ))

    outer_fern_cell = 64.0
    n_of = int(math.floor((world_half - 16.0) / outer_fern_cell))
    for cz in range(-n_of, n_of):
        for cx in range(-n_of, n_of):
            rng = _cell_rng(seed, 'fern_outer', cx, cz)
            x = (cx + rng.uniform(0.16, 0.84)) * outer_fern_cell
            z = (cz + rng.uniform(0.16, 0.84)) * outer_fern_cell
            if abs(x) <= HERO_HALF_M + 2.0 and abs(z) <= HERO_HALF_M + 2.0:
                continue
            if abs(x) > world_half - 12.0 or abs(z) > world_half - 12.0:
                continue
            if rng.random() > 0.42:
                continue
            rad = rng.uniform(0.42, 1.05)
            scale = rng.uniform(0.70, 1.45)
            yaw = rng.uniform(0.0, 2.0 * math.pi)
            if _dist_to_vehicle_corridor(x, z, vehicle_spline, ax, az, ar, seed) < 1.65:
                continue
            hy, slope_deg, _, _ = _sample_surface(x, z, hero_hm, coarse_hm, world_half)
            if slope_deg > 34.0:
                continue
            tid = _tile_id_for(x, z, world_size_m)
            instances['ferns'].append(_make_instance(
                f'fern_out_{tid}_{cx}_{cz}',
                'fern',
                x, hy, z, yaw, scale, rad, slope_deg, tid, True,
            ))

    # --- 6. Procedural Fallen Trunks (when enable_fallen_trees is True) ---
    if enable_fallen_trees:
        ft_cell = 110.0
        n_ft = int(math.floor((world_half - 30.0) / ft_cell))
        for cz in range(-n_ft, n_ft):
            for cx in range(-n_ft, n_ft):
                rng = _cell_rng(seed, 'fallen_trunk', cx, cz)
                x = (cx + rng.uniform(0.20, 0.80)) * ft_cell
                z = (cz + rng.uniform(0.20, 0.80)) * ft_cell
                if abs(x) > world_half - 20.0 or abs(z) > world_half - 20.0:
                    continue
                if rng.random() > 0.35:
                    continue
                rad = rng.uniform(0.9, 1.6)
                scale = rng.uniform(0.85, 1.45)
                yaw = rng.uniform(0.0, 2.0 * math.pi)
                if math.hypot(x, z) < 15.0 + rad:
                    continue
                if math.hypot(x - ax, z - az) < asm_excl + rad + 0.5:
                    continue
                if _dist_to_vehicle_corridor(x, z, vehicle_spline, ax, az, ar, seed) < 2.8 + rad:
                    continue
                hy, slope_deg, _, _ = _sample_surface(x, z, hero_hm, coarse_hm, world_half)
                if slope_deg > 30.0:
                    continue
                tid = _tile_id_for(x, z, world_size_m)
                instances['fallen_trees'].append(_make_instance(
                    f'fallen_{tid}_{cx}_{cz}',
                    'fallen_tree',
                    x, hy, z, yaw, scale, rad, slope_deg, tid, True,
                ))

    # --- 7. Drifting Misty Canyon Volumetric Fog Cards ---
    fog_inner_cell = 28.0
    n_fi = int(math.floor((HERO_HALF_M - 4.0) / fog_inner_cell))
    for cz in range(-n_fi, n_fi):
        for cx in range(-n_fi, n_fi):
            rng = _cell_rng(seed, 'fog_inner', cx, cz)
            x = (cx + rng.uniform(0.20, 0.80)) * fog_inner_cell
            z = (cz + rng.uniform(0.20, 0.80)) * fog_inner_cell
            if rng.random() > 0.65:
                continue
            hy, slope_deg, _, _ = _sample_surface(x, z, hero_hm, coarse_hm, world_half)
            hover_m = rng.uniform(2.5, 7.5)
            tid = _tile_id_for(x, z, world_size_m)
            instances['fog_cards'].append(_make_instance(
                f'fog_in_{tid}_{cx}_{cz}',
                'fog_card',
                x, hy + hover_m, z,
                rng.uniform(0.0, 2.0 * math.pi),
                rng.uniform(6.0, 14.0),
                rng.uniform(4.5, 9.5),
                slope_deg, tid, True,
                extra={'hover_m': round(hover_m, 3)},
            ))

    fog_outer_cell = 150.0
    n_fo = int(math.floor((world_half - 30.0) / fog_outer_cell))
    for cz in range(-n_fo, n_fo):
        for cx in range(-n_fo, n_fo):
            rng = _cell_rng(seed, 'fog_outer', cx, cz)
            x = (cx + rng.uniform(0.20, 0.80)) * fog_outer_cell
            z = (cz + rng.uniform(0.20, 0.80)) * fog_outer_cell
            if abs(x) <= HERO_HALF_M + 5.0 and abs(z) <= HERO_HALF_M + 5.0:
                continue
            if rng.random() > 0.68:
                continue
            hy, slope_deg, _, _ = _sample_surface(x, z, hero_hm, coarse_hm, world_half)
            hover_m = rng.uniform(5.0, 15.0)
            tid = _tile_id_for(x, z, world_size_m)
            instances['fog_cards'].append(_make_instance(
                f'fog_out_{tid}_{cx}_{cz}',
                'fog_card',
                x, hy + hover_m, z,
                rng.uniform(0.0, 2.0 * math.pi),
                rng.uniform(14.0, 32.0),
                rng.uniform(10.0, 22.0),
                slope_deg, tid, True,
                extra={'hover_m': round(hover_m, 3)},
            ))

    # --- 8. Ambient Fauna (Sunlit Creek Insects + Soaring Jungle Birds) ---
    insect_cell = 18.0
    n_ins = int(math.floor((HERO_HALF_M - 4.0) / insect_cell))
    for cz in range(-n_ins, n_ins):
        for cx in range(-n_ins, n_ins):
            rng = _cell_rng(seed, 'fauna_insect', cx, cz)
            x = (cx + rng.uniform(0.20, 0.80)) * insect_cell
            z = (cz + rng.uniform(0.20, 0.80)) * insect_cell
            cx_creek = creek_center_x(z, ax, az, ar, seed)
            if abs(x - cx_creek) > 12.0:
                continue
            if rng.random() > 0.72:
                continue
            hy, slope_deg, _, _ = _sample_surface(x, z, hero_hm, coarse_hm, world_half)
            hover_m = rng.uniform(1.0, 3.2)
            tid = _tile_id_for(x, z, world_size_m)
            instances['ambient_fauna'].append(_make_instance(
                f'fauna_ins_{tid}_{cx}_{cz}',
                'ambient_fauna',
                x, hy + hover_m, z,
                rng.uniform(0.0, 2.0 * math.pi),
                rng.uniform(0.15, 0.35),
                0.25, slope_deg, tid, True,
                extra={'subtype': 'sunlit_insect', 'hover_m': round(hover_m, 3)},
            ))

    bird_cell = 135.0
    n_brd = int(math.floor((world_half - 25.0) / bird_cell))
    for cz in range(-n_brd, n_brd):
        for cx in range(-n_brd, n_brd):
            rng = _cell_rng(seed, 'fauna_bird', cx, cz)
            x = (cx + rng.uniform(0.20, 0.80)) * bird_cell
            z = (cz + rng.uniform(0.20, 0.80)) * bird_cell
            if rng.random() > 0.65:
                continue
            hy, slope_deg, _, _ = _sample_surface(x, z, hero_hm, coarse_hm, world_half)
            hover_m = rng.uniform(16.0, 36.0)
            tid = _tile_id_for(x, z, world_size_m)
            instances['ambient_fauna'].append(_make_instance(
                f'fauna_bird_{tid}_{cx}_{cz}',
                'ambient_fauna',
                x, hy + hover_m, z,
                rng.uniform(0.0, 2.0 * math.pi),
                rng.uniform(0.75, 1.35),
                0.85, slope_deg, tid, True,
                extra={'subtype': 'soaring_bird', 'hover_m': round(hover_m, 3)},
            ))

    # Canonical deterministic ordering within every class
    for cls_name in CLASS_ORDER:
        instances[cls_name].sort(key=lambda item: item['id'])

    # Compute world statistics
    all_insts = [item for cls_name in CLASS_ORDER for item in instances[cls_name]]
    total_n = len(all_insts)
    proc_n = sum(1 for item in all_insts if item['is_procedural'])
    hero_n = total_n - proc_n

    quads = {'pp': 0, 'np': 0, 'nn': 0, 'pn': 0}
    for item in all_insts:
        qx = 'p' if item['x'] >= 0.0 else 'n'
        qz = 'p' if item['z'] >= 0.0 else 'n'
        quads[qx + qz] += 1
    quad_shares = {k: round(v / max(1, total_n), 4) for k, v in quads.items()}

    max_ground_err = 0.0
    for cls_name in GROUND_CLASSES:
        for item in instances[cls_name]:
            hy, _, _, _ = _sample_surface(item['x'], item['z'], hero_hm, coarse_hm, world_half)
            err = abs(item['y'] - hy)
            if err > max_ground_err:
                max_ground_err = err

    tree_max_slope = max((item['slope_deg'] for item in instances['trees']), default=0.0)
    cliff_min_slope = min((item['slope_deg'] for item in instances['karst_spires']), default=0.0)

    world = {
        'schema': 'vesl.pcg_world.v1',
        'params': params,
        'hero_core_m': hero_core_m,
        'world_size_m': world_size_m,
        'tile_grid': {
            'tiles_x': 8,
            'tiles_z': 8,
            'tile_size_m': round(world_size_m / 8.0, 4),
        },
        'assembly': {
            'x': round(ax, 4),
            'y': round(ay, 4),
            'z': round(az, 4),
            'radius_m': round(ar, 4),
            'exclusion_radius_m': round(asm_excl, 4),
            'min_vehicle_clearance_m': round(min_veh_clearance, 4),
            'min_creek_clearance_m': round(min_creek_clearance, 4),
        },
        'creek_spline': creek_spline,
        'vehicle_spline': vehicle_spline,
        'heightmap_meta': {
            'hero_bounds_m': [-HERO_HALF_M, HERO_HALF_M],
            'hero_res': HERO_RES,
            'coarse_bounds_m': [-world_half, world_half],
            'coarse_res': COARSE_RES,
            'layout': 'row_major_z_then_x',
        },
        'hero_heightmap': hero_hm,
        'coarse_heightmap': coarse_hm,
        'instances': instances,
        'stats': {
            'total_instances': total_n,
            'procedural_count': proc_n,
            'hero_count': hero_n,
            'counts_by_class': {cls_name: len(instances[cls_name]) for cls_name in CLASS_ORDER},
            'quadrant_shares': quad_shares,
            'max_quadrant_share': max(quad_shares.values()) if quad_shares else 0.0,
            'min_vehicle_clearance_to_assembly_m': round(min_veh_clearance, 4),
            'max_grounding_error_m': round(max_ground_err, 6),
            'tree_max_slope_deg': round(tree_max_slope, 3),
            'cliff_min_slope_deg': round(cliff_min_slope, 3),
        },
    }
    return world


def _flatten_by_id(world):
    out = {}
    for cls_name in CLASS_ORDER:
        for item in world['instances'][cls_name]:
            out[(cls_name, item['id'])] = item
    return out


def _far_tile_sha(world, ref_ax, ref_az, far_radius_m):
    far_items = []
    for cls_name in CLASS_ORDER:
        for item in world['instances'][cls_name]:
            if math.hypot(item['x'] - ref_ax, item['z'] - ref_az) > far_radius_m:
                far_items.append((cls_name, item))
    far_items.sort(key=lambda pair: (pair[0], pair[1]['id']))
    payload = json.dumps(far_items, sort_keys=True, separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(payload).hexdigest(), len(far_items)


def _evaluate_assembly_shift(base_world, params, delta_x_m=4.0):
    shifted_params = dict(params)
    shifted_params['assembly_x'] = round(params['assembly_x'] + delta_x_m, 6)
    shifted_world = _solve_world(shifted_params)

    ax = params['assembly_x']
    az = params['assembly_z']
    z_lo = az - 18.0
    z_hi = az + 18.0

    base_creek_xs = [pt['x'] for pt in base_world['creek_spline'] if z_lo <= pt['z'] <= z_hi]
    shift_creek_xs = [pt['x'] for pt in shifted_world['creek_spline'] if z_lo <= pt['z'] <= z_hi]
    creek_mean_base = sum(base_creek_xs) / max(1, len(base_creek_xs))
    creek_mean_shift = sum(shift_creek_xs) / max(1, len(shift_creek_xs))

    base_veh_xs = [pt['x'] for pt in base_world['vehicle_spline'] if z_lo <= pt['z'] <= z_hi]
    shift_veh_xs = [pt['x'] for pt in shifted_world['vehicle_spline'] if z_lo <= pt['z'] <= z_hi]
    veh_mean_base = sum(base_veh_xs) / max(1, len(base_veh_xs))
    veh_mean_shift = sum(shift_veh_xs) / max(1, len(shift_veh_xs))

    base_map = _flatten_by_id(base_world)
    shift_map = _flatten_by_id(shifted_world)

    added_ids = []
    removed_ids = []
    moved_ids = []

    all_keys = sorted(set(base_map) | set(shift_map))
    for k in all_keys:
        b = base_map.get(k)
        s = shift_map.get(k)
        ref = b if b is not None else s
        if math.hypot(ref['x'] - ax, ref['z'] - az) <= FAR_TILE_RADIUS_M:
            if b is None:
                added_ids.append(k[1])
            elif s is None:
                removed_ids.append(k[1])
            else:
                move_d = math.hypot(b['x'] - s['x'], b['z'] - s['z']) + abs(b['y'] - s['y'])
                if move_d > 0.01:
                    moved_ids.append(k[1])

    far_sha_base, far_count_base = _far_tile_sha(base_world, ax, az, FAR_TILE_RADIUS_M)
    far_sha_shift, far_count_shift = _far_tile_sha(shifted_world, ax, az, FAR_TILE_RADIUS_M)

    return {
        'schema': 'vesl.pcg_shift_eval.v1',
        'delta_x_m': delta_x_m,
        'base_assembly': {
            'x': round(ax, 4),
            'z': round(az, 4),
            'radius_m': round(params['assembly_radius_m'], 4),
        },
        'shifted_assembly': {
            'x': round(shifted_params['assembly_x'], 4),
            'z': round(az, 4),
            'radius_m': round(params['assembly_radius_m'], 4),
        },
        'creek_zone_z_range_m': [round(z_lo, 4), round(z_hi, 4)],
        'creek_centroid_x_base_m': round(creek_mean_base, 4),
        'creek_centroid_x_shifted_m': round(creek_mean_shift, 4),
        'creek_centroid_shift_m': round(creek_mean_shift - creek_mean_base, 4),
        'vehicle_centroid_shift_m': round(veh_mean_shift - veh_mean_base, 4),
        'min_vehicle_clearance_base_m': base_world['assembly']['min_vehicle_clearance_m'],
        'min_vehicle_clearance_shifted_m': shifted_world['assembly']['min_vehicle_clearance_m'],
        'local_radius_m': FAR_TILE_RADIUS_M,
        'local_delta_instances': len(added_ids) + len(removed_ids) + len(moved_ids),
        'local_added_count': len(added_ids),
        'local_removed_count': len(removed_ids),
        'local_moved_count': len(moved_ids),
        'far_instance_count_base': far_count_base,
        'far_instance_count_shifted': far_count_shift,
        'far_tile_sha_base': far_sha_base,
        'far_tile_sha_shifted': far_sha_shift,
        'far_tile_sha_equal': far_sha_base == far_sha_shift and far_count_base == far_count_shift,
    }


def _format_usda(world):
    usd_classes = ('trees', 'karst_spires', 'boulders', 'ferns', 'fallen_trees', 'fog_cards', 'ambient_fauna')
    lines = [
        '#usda 1.0',
        '(',
        '    defaultPrim = "ElectricDreamsPCG"',
        '    metersPerUnit = 1',
        '    upAxis = "Y"',
        '    doc = "Deterministic spatial-communicating PCG canyon manifest (sim.pcg.spatial_exclusion)"',
        ')',
        '',
        'def Xform "ElectricDreamsPCG"',
        '{',
    ]
    for cls_name in usd_classes:
        items = world['instances'].get(cls_name, [])
        if items:
            min_x = min(i['x'] - i['radius'] for i in items)
            min_y = min(i['y'] for i in items)
            min_z = min(i['z'] - i['radius'] for i in items)
            max_x = max(i['x'] + i['radius'] for i in items)
            max_y = max(i['y'] + i.get('height_m', i['scale'] * 2.5) for i in items)
            max_z = max(i['z'] + i['radius'] for i in items)
        else:
            min_x = min_y = min_z = max_x = max_y = max_z = 0.0

        pos_str = ', '.join(f'({i["x"]:.4f}, {i["y"]:.4f}, {i["z"]:.4f})' for i in items)
        scl_str = ', '.join(f'({i["scale"]:.4f}, {i["scale"]:.4f}, {i["scale"]:.4f})' for i in items)
        idx_str = ', '.join('0' for _ in items)

        lines.extend([
            f'    def PointInstancer "{cls_name}" (',
            '        customData = {',
            f'            int instanceCount = {len(items)}',
            '        }',
            '    )',
            '    {',
            f'        float3[] extent = [({min_x:.3f}, {min_y:.3f}, {min_z:.3f}), ({max_x:.3f}, {max_y:.3f}, {max_z:.3f})]',
            f'        int[] protoIndices = [{idx_str}]',
            f'        point3f[] positions = [{pos_str}]',
            f'        float3[] scales = [{scl_str}]',
            f'        rel prototypes = [</ElectricDreamsPCG/{cls_name}/Prototypes/Prototype0>]',
            '',
            '        def Scope "Prototypes"',
            '        {',
            '            def Xform "Prototype0"',
            '            {',
            '            }',
            '        }',
            '    }',
            '',
        ])
    lines.append('}')
    return '\n'.join(lines) + '\n'


def generate_pcg_world(in_dir, out_dir):
    in_path = Path(in_dir)
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    params_file = in_path / 'params.json'
    raw_params = json.loads(params_file.read_text(encoding='utf-8')) if params_file.exists() else {}
    params = normalize_params(raw_params)

    world = _solve_world(params)
    shift_eval = _evaluate_assembly_shift(world, params, delta_x_m=4.0)
    usda_text = _format_usda(world)

    (out_path / 'pcg_world.json').write_text(
        json.dumps(world, sort_keys=True, indent=2) + '\n',
        encoding='utf-8',
    )
    (out_path / 'assembly_shift_eval.json').write_text(
        json.dumps(shift_eval, sort_keys=True, indent=2) + '\n',
        encoding='utf-8',
    )
    (out_path / 'pcg_world.usda').write_text(usda_text, encoding='utf-8')
    return world, shift_eval


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if len(args) < 2:
        sys.stderr.write('usage: spatial_pcg.py <in_dir> <out_dir>\n')
        return 2
    generate_pcg_world(args[0], args[1])
    return 0


if __name__ == '__main__':
    sys.exit(main())

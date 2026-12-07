#!/usr/bin/env python3
"""VESL L3 Vertical-Slice Etude: blender.etude.electric_dreams_full_demo

Composes all 5 UE 5.2 Electric Dreams pillars from admitted L1/L2 skills:
  - blender.material.substrate_opal (v2 3-slab Black Obsidian Opal + C1 dust & diagonal mud streaks)
  - blender.lightfx.canopy_volumetric_caustics (canopy gobo, Mie volumetric mist, RGB creek caustics)
  - sim.pcg.spatial_exclusion (100m Hero Core -> 1km x 1km karst canyon, causal creek re-carving)
  - godot.vehicle.jolt_offroad (60 Hz Jolt 4-wheel suspension, tire squish, 32 tumbling boulders, 36 ferns)
  - audio.dsp.electric_jungle_ambisonics (48 kHz 16-bit stereo 4-motor + creek + Ambisonic jungle WAV)

Supports two modes via params.json["mode"]:
  - "keyframes" (default, fast jailed G2/G4 deterministic mode): renders 6 canonical act frames + audio + USD/JSON.
  - "cinema" (full animated 4-act demo film): renders continuous frames/frame_XXXX.png + synchronized 48 kHz stereo WAV.
"""
import importlib.util
import json
import math
import os
import random
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Euler, Matrix, Quaternion, Vector


def _load_mod(path, mod_name):
    spec = importlib.util.spec_from_file_location(mod_name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


def _load_siblings():
    here = Path(__file__).resolve().parent
    recipes = Path(__file__).resolve().parents[3]
    r1t = _load_mod(here / 'rivian_r1t.py', 'ed_rivian_r1t')
    opal = _load_mod(recipes / 'blender' / 'blender.material.substrate_opal' / 'impl' / 'substrate_opal.py', 'ed_opal')
    lfx = _load_mod(recipes / 'blender' / 'blender.lightfx.canopy_volumetric_caustics' / 'impl' / 'canopy_lightfx.py', 'ed_lfx')
    pcg = _load_mod(recipes / 'sim' / 'sim.pcg.spatial_exclusion' / 'impl' / 'spatial_pcg.py', 'ed_pcg')
    aud = _load_mod(recipes / 'audio' / 'audio.dsp.electric_jungle_ambisonics' / 'impl' / 'motor_ambisonics.py', 'ed_aud')
    return r1t, opal, lfx, pcg, aud


# --- Coordinate Conversion: Godot/PCG (X right, Y up, Z fwd) -> Blender (X right, Y fwd, Z up) -----------

def _g2b_pos(gx, gy, gz):
    """Proper SO(3) rotation mapping Godot (X, Y-up, Z-fwd) -> Blender (-X, Z->Y-fwd, Y->Z-up)."""
    return Vector((-float(gx), float(gz), float(gy)))


def _g2b_quat(qx, qy, qz, qw):
    return Quaternion((float(qw), -float(qx), float(qz), float(qy))).normalized()


# --- Material & Environment Builders ---------------------------------------------------------------------

def _set_smooth(mesh):
    for p in mesh.polygons:
        p.use_smooth = True


def _make_mat(name, rgba, metallic=0.0, roughness=0.75, coat=0.0, bump_scale=0.0, bump_str=0.0,
              emission=None, emission_str=0.0, alpha=1.0):
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    nodes, links = nt.nodes, nt.links
    nodes.clear()
    out = nodes.new('ShaderNodeOutputMaterial')
    bsdf = nodes.new('ShaderNodeBsdfPrincipled')
    bsdf.inputs['Base Color'].default_value = (*rgba, 1.0)
    bsdf.inputs['Metallic'].default_value = metallic
    bsdf.inputs['Roughness'].default_value = roughness
    bsdf.inputs['Coat Weight'].default_value = coat
    if 'Alpha' in bsdf.inputs:
        bsdf.inputs['Alpha'].default_value = alpha
    if emission is not None and 'Emission Color' in bsdf.inputs:
        bsdf.inputs['Emission Color'].default_value = (*emission, 1.0)
        bsdf.inputs['Emission Strength'].default_value = emission_str
    if bump_scale > 0.0 and bump_str > 0.0:
        tc = nodes.new('ShaderNodeTexCoord')
        ns = nodes.new('ShaderNodeTexNoise')
        ns.inputs['Scale'].default_value = bump_scale
        ns.inputs['Detail'].default_value = 6.0
        bp = nodes.new('ShaderNodeBump')
        bp.inputs['Strength'].default_value = bump_str
        bp.inputs['Distance'].default_value = 0.03
        links.new(tc.outputs['Object'], ns.inputs['Vector'])
        links.new(ns.outputs['Fac'], bp.inputs['Height'])
        links.new(bp.outputs['Normal'], bsdf.inputs['Normal'])
    links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])
    return mat


def _build_karst_limestone_material(seed=42):
    """Layered tropical mossy karst limestone matching UE 5.2 Electric Dreams act4_scale_reveal.jpg
    (organic fractured rock strata via multi-scale 3D Voronoi + FBM Noise — ZERO corduroy wave stripes!)."""
    mat = bpy.data.materials.new('KarstLimestoneMoss')
    mat.use_nodes = True
    nt = mat.node_tree
    nodes, links = nt.nodes, nt.links
    nodes.clear()
    out = nodes.new('ShaderNodeOutputMaterial')
    out.location = (1300, 0)
    geom = nodes.new('ShaderNodeNewGeometry')
    geom.location = (-800, 100)

    # Anisotropically compressed Z coordinates for natural fractured sedimentary rock strata
    strata_scale = nodes.new('ShaderNodeVectorMath')
    strata_scale.location = (-560, 280)
    strata_scale.operation = 'MULTIPLY'
    links.new(geom.outputs['Position'], strata_scale.inputs[0])
    strata_scale.inputs[1].default_value = (0.14, 0.14, 0.52)

    vor_blocks = nodes.new('ShaderNodeTexVoronoi')
    vor_blocks.location = (-340, 320)
    vor_blocks.feature = 'F1'
    vor_blocks.inputs['Scale'].default_value = 1.65
    links.new(strata_scale.outputs['Vector'], vor_blocks.inputs['Vector'])

    rock_fbm = nodes.new('ShaderNodeTexNoise')
    rock_fbm.location = (-340, 100)
    rock_fbm.inputs['Scale'].default_value = 0.65
    rock_fbm.inputs['Detail'].default_value = 10.0
    rock_fbm.inputs['Roughness'].default_value = 0.72
    links.new(geom.outputs['Position'], rock_fbm.inputs['Vector'])

    rock_fac = nodes.new('ShaderNodeMath')
    rock_fac.location = (-120, 220)
    rock_fac.operation = 'MULTIPLY_ADD'
    links.new(rock_fbm.outputs['Fac'], rock_fac.inputs[0])
    rock_fac.inputs[1].default_value = 0.72
    links.new(vor_blocks.outputs['Distance'], rock_fac.inputs[2])

    rock_mix = nodes.new('ShaderNodeMix')
    rock_mix.location = (100, 260)
    rock_mix.data_type = 'RGBA'
    links.new(rock_fac.outputs['Value'], rock_mix.inputs['Factor'])
    rock_mix.inputs['A'].default_value = (0.055, 0.052, 0.044, 1.0)  # Deep shadowed limestone clefts
    rock_mix.inputs['B'].default_value = (0.245, 0.215, 0.165, 1.0)  # Warm sunlit karst limestone rock

    # Dense lush emerald jungle moss & vegetation clinging to ledges, tops & humid cliff pockets
    sep_n = nodes.new('ShaderNodeSeparateXYZ')
    sep_n.location = (-560, -80)
    links.new(geom.outputs['Normal'], sep_n.inputs['Vector'])
    moss_n = nodes.new('ShaderNodeTexNoise')
    moss_n.location = (-560, -280)
    moss_n.inputs['Scale'].default_value = 0.22
    moss_n.inputs['Detail'].default_value = 8.0
    moss_n.inputs['Roughness'].default_value = 0.68
    links.new(geom.outputs['Position'], moss_n.inputs['Vector'])

    m_add = nodes.new('ShaderNodeMath')
    m_add.location = (-280, -100)
    m_add.operation = 'ADD'
    links.new(sep_n.outputs['Z'], m_add.inputs[0])
    m_mul = nodes.new('ShaderNodeMath')
    m_mul.location = (-280, -280)
    m_mul.operation = 'MULTIPLY'
    links.new(moss_n.outputs['Fac'], m_mul.inputs[0])
    m_mul.inputs[1].default_value = 0.85
    m_sub = nodes.new('ShaderNodeMath')
    m_sub.location = (-80, -140)
    m_sub.operation = 'SUBTRACT'
    links.new(m_add.outputs['Value'], m_sub.inputs[0])
    links.new(m_mul.outputs['Value'], m_sub.inputs[1])

    moss_mr = nodes.new('ShaderNodeMapRange')
    moss_mr.location = (120, -140)
    moss_mr.interpolation_type = 'SMOOTHSTEP'
    moss_mr.inputs['From Min'].default_value = 0.06
    moss_mr.inputs['From Max'].default_value = 0.44
    links.new(m_sub.outputs['Value'], moss_mr.inputs['Value'])

    moss_col = nodes.new('ShaderNodeMix')
    moss_col.location = (120, -340)
    moss_col.data_type = 'RGBA'
    links.new(moss_n.outputs['Fac'], moss_col.inputs['Factor'])
    moss_col.inputs['A'].default_value = (0.042, 0.118, 0.028, 1.0)
    moss_col.inputs['B'].default_value = (0.115, 0.215, 0.048, 1.0)

    final_col = nodes.new('ShaderNodeMix')
    final_col.location = (440, 140)
    final_col.data_type = 'RGBA'
    links.new(moss_mr.outputs['Result'], final_col.inputs['Factor'])
    links.new(rock_mix.outputs['Result'], final_col.inputs['A'])
    links.new(moss_col.outputs['Result'], final_col.inputs['B'])

    bump = nodes.new('ShaderNodeBump')
    bump.location = (440, -180)
    bump.inputs['Strength'].default_value = 0.72
    bump.inputs['Distance'].default_value = 0.35
    links.new(rock_fac.outputs['Value'], bump.inputs['Height'])

    bsdf = nodes.new('ShaderNodeBsdfPrincipled')
    bsdf.location = (820, 0)
    links.new(final_col.outputs['Result'], bsdf.inputs['Base Color'])
    bsdf.inputs['Roughness'].default_value = 0.92
    if 'Specular IOR Level' in bsdf.inputs:
        bsdf.inputs['Specular IOR Level'].default_value = 0.18
    links.new(bump.outputs['Normal'], bsdf.inputs['Normal'])
    links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])
    return mat


def _build_matte_canopy_foliage_material(name='TropicalCanopyFoliage'):
    """Organic matte-translucent tropical jungle canopy leaves (ZERO plastic balloon specular!)."""
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    nodes, links = nt.nodes, nt.links
    nodes.clear()
    out = nodes.new('ShaderNodeOutputMaterial')
    out.location = (920, 0)
    geom = nodes.new('ShaderNodeNewGeometry')
    geom.location = (-520, 0)
    n1 = nodes.new('ShaderNodeTexNoise')
    n1.location = (-260, 120)
    n1.inputs['Scale'].default_value = 1.65
    n1.inputs['Detail'].default_value = 8.0
    n1.inputs['Roughness'].default_value = 0.75
    links.new(geom.outputs['Position'], n1.inputs['Vector'])

    col = nodes.new('ShaderNodeMix')
    col.location = (0, 140)
    col.data_type = 'RGBA'
    links.new(n1.outputs['Fac'], col.inputs['Factor'])
    col.inputs['A'].default_value = (0.032, 0.095, 0.022, 1.0)  # Deep tropical shaded foliage
    col.inputs['B'].default_value = (0.145, 0.265, 0.052, 1.0)  # Warm sunlit canopy tips

    bump = nodes.new('ShaderNodeBump')
    bump.location = (0, -160)
    bump.inputs['Strength'].default_value = 0.55
    bump.inputs['Distance'].default_value = 0.08
    links.new(n1.outputs['Fac'], bump.inputs['Height'])

    bsdf = nodes.new('ShaderNodeBsdfPrincipled')
    bsdf.location = (320, 140)
    links.new(col.outputs['Result'], bsdf.inputs['Base Color'])
    bsdf.inputs['Roughness'].default_value = 0.76
    bsdf.inputs['Coat Weight'].default_value = 0.0
    if 'Specular IOR Level' in bsdf.inputs:
        bsdf.inputs['Specular IOR Level'].default_value = 0.16
    links.new(bump.outputs['Normal'], bsdf.inputs['Normal'])

    trans = nodes.new('ShaderNodeBsdfTranslucent')
    trans.location = (320, -180)
    trans.inputs['Color'].default_value = (0.24, 0.44, 0.075, 1.0)

    mix_sh = nodes.new('ShaderNodeMixShader')
    mix_sh.location = (640, 0)
    mix_sh.inputs['Fac'].default_value = 0.24
    links.new(bsdf.outputs['BSDF'], mix_sh.inputs[1])
    links.new(trans.outputs['BSDF'], mix_sh.inputs[2])
    links.new(mix_sh.outputs['Shader'], out.inputs['Surface'])
    return mat


def _build_creek_water_material():
    """Glossy shallow jungle creek water with animated ripples & subtle wake foam highlights."""
    mat = bpy.data.materials.new('ElectricDreamsWater')
    mat.use_nodes = True
    nt = mat.node_tree
    nodes, links = nt.nodes, nt.links
    nodes.clear()
    out = nodes.new('ShaderNodeOutputMaterial')
    out.location = (1000, 0)
    geom = nodes.new('ShaderNodeNewGeometry')
    geom.location = (-600, 0)

    # Fine flowing creek micro-ripples
    n_flow = nodes.new('ShaderNodeTexNoise')
    n_flow.location = (-280, -120)
    n_flow.noise_dimensions = '4D'
    n_flow.inputs['Scale'].default_value = 2.6
    n_flow.inputs['Detail'].default_value = 6.0
    n_flow.inputs['W'].default_value = 0.0
    n_flow.name = 'FlowPhaseNoise'
    links.new(geom.outputs['Position'], n_flow.inputs['Vector'])

    # Soft organically warped water caustics (no rigid geometric hexagons!)
    warp_n = nodes.new('ShaderNodeTexNoise')
    warp_n.location = (-560, 180)
    warp_n.inputs['Scale'].default_value = 1.4
    warp_n.inputs['Detail'].default_value = 4.0
    links.new(geom.outputs['Position'], warp_n.inputs['Vector'])
    warp_mix = nodes.new('ShaderNodeMix')
    warp_mix.location = (-400, 180)
    warp_mix.data_type = 'VECTOR'
    warp_mix.inputs['Factor'].default_value = 0.28
    links.new(geom.outputs['Position'], warp_mix.inputs['A'])
    links.new(warp_n.outputs['Color'], warp_mix.inputs['B'])

    vor = nodes.new('ShaderNodeTexVoronoi')
    vor.location = (-220, 140)
    vor.voronoi_dimensions = '4D'
    vor.feature = 'DISTANCE_TO_EDGE'
    vor.inputs['Scale'].default_value = 1.45
    vor.inputs['W'].default_value = 0.0
    vor.name = 'CausticPhaseVoronoi'
    links.new(warp_mix.outputs['Result'], vor.inputs['Vector'])

    cm = nodes.new('ShaderNodeMapRange')
    cm.location = (-20, 140)
    cm.interpolation_type = 'SMOOTHSTEP'
    cm.inputs['From Min'].default_value = 0.0
    cm.inputs['From Max'].default_value = 0.22
    cm.inputs['To Min'].default_value = 0.65
    cm.inputs['To Max'].default_value = 0.0
    links.new(vor.outputs['Distance'], cm.inputs['Value'])

    col_mix = nodes.new('ShaderNodeMix')
    col_mix.location = (220, 140)
    col_mix.data_type = 'RGBA'
    links.new(cm.outputs['Result'], col_mix.inputs['Factor'])
    col_mix.inputs['A'].default_value = (0.010, 0.026, 0.022, 1.0)  # Deep shaded jungle creek emerald
    col_mix.inputs['B'].default_value = (0.095, 0.165, 0.125, 1.0)  # Soft refractive sunlit caustic glow

    bump = nodes.new('ShaderNodeBump')
    bump.location = (220, -140)
    bump.inputs['Strength'].default_value = 0.07
    bump.inputs['Distance'].default_value = 0.015
    links.new(n_flow.outputs['Fac'], bump.inputs['Height'])

    bsdf = nodes.new('ShaderNodeBsdfPrincipled')
    bsdf.location = (560, 0)
    links.new(col_mix.outputs['Result'], bsdf.inputs['Base Color'])
    bsdf.inputs['Roughness'].default_value = 0.03
    bsdf.inputs['IOR'].default_value = 1.333
    bsdf.inputs['Coat Weight'].default_value = 0.95
    bsdf.inputs['Coat Roughness'].default_value = 0.015
    if 'Transmission Weight' in bsdf.inputs:
        bsdf.inputs['Transmission Weight'].default_value = 0.45
    links.new(bump.outputs['Normal'], bsdf.inputs['Normal'])
    links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])
    return mat


def _build_terrain_mesh(name, pcg_mod, pcg_params, rock_mat, x_half=145.0, y_min=-45.0, y_max=205.0,
                        nx=92, ny=116, water_y=-0.35):
    """Sculpts the canyon creek terrain mesh directly from sim.pcg.spatial_exclusion.terrain_height."""
    ax = float(pcg_params['assembly_x'])
    az = float(pcg_params['assembly_z'])
    ar = float(pcg_params['assembly_radius_m'])
    seed = int(pcg_params['seed'])

    bm = bmesh.new()
    grid = []
    for iy in range(ny + 1):
        gz = y_min + (y_max - y_min) * (iy / ny)
        row = []
        for ix in range(nx + 1):
            bx = -x_half + (2.0 * x_half) * (ix / nx)
            gx = -bx
            h = pcg_mod.terrain_height(gx, gz, ax, az, ar, seed)
            # Blend smoothly with Jolt creek floor around y in [-6, 28], |x| < 6 so Rivian wheels sit cleanly!
            creek_blend = math.exp(-((bx / 5.5) ** 4)) * math.exp(-(((gz - 11.0) / 14.0) ** 4))
            jolt_h = -0.72 * math.exp(-(((gz - 13.0) / 7.2) ** 2)) + 0.04 * math.sin(bx * 1.4) * math.cos(gz * 1.2)
            z_final = h * (1.0 - 0.65 * creek_blend) + jolt_h * (0.65 * creek_blend)
            row.append(bm.verts.new((bx, gz, z_final)))
        grid.append(row)

    for iy in range(ny):
        for ix in range(nx):
            v00 = grid[iy][ix]
            v10 = grid[iy][ix + 1]
            v11 = grid[iy + 1][ix + 1]
            v01 = grid[iy + 1][ix]
            bm.faces.new((v00, v10, v11, v01))

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    _set_smooth(mesh)
    obj = bpy.data.objects.new(name, mesh)
    obj.data.materials.append(rock_mat)
    return obj


def _update_terrain_for_assembly(terrain_obj, pcg_mod, pcg_params, ax_new):
    """Updates terrain vertex heights in-place when BP_PCG_LargeAssembly shifts laterally (Act 3!)."""
    az = float(pcg_params['assembly_z'])
    ar = float(pcg_params['assembly_radius_m'])
    seed = int(pcg_params['seed'])
    mesh = terrain_obj.data
    for v in mesh.vertices:
        bx, gz = v.co.x, v.co.y
        gx = -bx
        h = pcg_mod.terrain_height(gx, gz, ax_new, az, ar, seed)
        creek_blend = math.exp(-((bx / 5.5) ** 4)) * math.exp(-(((gz - 11.0) / 14.0) ** 4))
        jolt_h = -0.72 * math.exp(-(((gz - 13.0) / 7.2) ** 2)) + 0.04 * math.sin(bx * 1.4) * math.cos(gz * 1.2)
        v.co.z = h * (1.0 - 0.65 * creek_blend) + jolt_h * (0.65 * creek_blend)
    mesh.update()


def _make_karst_spire_mesh(name, height_m=34.0, radius_m=5.8, seed=42):
    """Sculpted craggy terraced limestone karst pillar matching act4_scale_reveal.jpg
    (sharp angular fractured limestone cliff columns & stepped ledges — zero smooth clay vases!)."""
    rng = random.Random(seed)
    bm = bmesh.new()
    n_rings = 16
    n_segs = 18
    rings = []
    # Quantized terrace steps so cliffs read as fractured sedimentary limestone blocks
    step_offsets = [rng.uniform(-0.14, 0.14) for _ in range(n_rings + 1)]
    for ir in range(n_rings + 1):
        t = ir / n_rings
        z = t * height_m
        # Broad base tapering gently into blocky stepped cliff shelves (never hourglass pinch!)
        terrace = 1.08 - 0.36 * (t ** 1.15) + step_offsets[ir // 2 * 2] * (0.5 + 0.5 * (1.0 - t))
        ring = []
        for iseg in range(n_segs):
            ang = math.tau * iseg / n_segs
            # Angular rock buttress flutes + blocky fractures
            flute = 1.0 + 0.24 * math.cos(ang * 4.0 + seed * 0.7) + 0.16 * math.sin(ang * 7.0 - seed)
            fracture = 0.09 * math.sin(t * 17.0 + ang * 3.0 + seed) + rng.uniform(-0.04, 0.04)
            r = max(1.4, radius_m * terrace * (flute + fracture))
            ring.append(bm.verts.new((r * math.cos(ang), r * math.sin(ang), z)))
        rings.append(ring)
    for ir in range(n_rings):
        for iseg in range(n_segs):
            jn = (iseg + 1) % n_segs
            bm.faces.new((rings[ir][iseg], rings[ir][jn], rings[ir + 1][jn], rings[ir + 1][iseg]))
    bm.faces.new(rings[-1])
    bm.faces.new(list(reversed(rings[0])))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    # Smooth shading + fine normal-map rock bump prevents flat-shaded triangular moss patches!
    _set_smooth(mesh)
    return mesh


def _make_jungle_tree_meshes(bark_mat, foliage_mat, seed=42):
    """Natural tropical jungle tree with high-detail feathery multi-frond foliage canopy (zero blocky quads!)."""
    rng = random.Random(seed)
    bm = bmesh.new()
    n_h = 7
    segs = 8
    rings = []
    lean_x, lean_y = rng.uniform(-0.45, 0.45), rng.uniform(-0.45, 0.45)
    for k in range(n_h + 1):
        t = k / n_h
        r = 0.28 * (1.0 - 0.62 * t)
        cx, cy, cz = lean_x * t * t, lean_y * t * t, t * 8.2
        ring = [bm.verts.new((cx + r * math.cos(math.tau * i / segs), cy + r * math.sin(math.tau * i / segs), cz))
                for i in range(segs)]
        rings.append(ring)
    for k in range(n_h):
        for i in range(segs):
            j = (i + 1) % segs
            bm.faces.new((rings[k][i], rings[k][j], rings[k + 1][j], rings[k + 1][i]))
    bm.faces.new(rings[-1])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    tmesh = bpy.data.meshes.new(f'TreeTrunk_{seed}')
    bm.to_mesh(tmesh)
    bm.free()
    _set_smooth(tmesh)
    tmesh.materials.append(bark_mat)

    # Dense organic jungle canopy: 140 fine pointed leaf sprigs arranged in naturalistic domed bough clusters!
    bm = bmesh.new()
    bough_centers = [
        (lean_x, lean_y, 8.8, 2.2),
        (lean_x + 1.9, lean_y + 0.8, 8.0, 1.8),
        (lean_x - 1.8, lean_y + 1.0, 8.1, 1.7),
        (lean_x + 0.5, lean_y - 1.8, 8.2, 1.8),
        (lean_x - 1.3, lean_y - 1.2, 7.8, 1.6),
    ]
    for bcx, bcy, bcz, brad in bough_centers:
        for lf in range(28):
            ang = lf * 2.39996 + rng.uniform(-0.3, 0.3)
            el = rng.uniform(-0.45, 0.95)
            r_d = brad * rng.uniform(0.35, 1.08)
            lx = bcx + math.cos(ang) * math.cos(el) * r_d
            ly = bcy + math.sin(ang) * math.cos(el) * r_d
            lz = bcz + math.sin(el) * r_d * 0.72
            dx, dy = math.cos(ang), math.sin(ang)
            nx, ny = -dy, dx
            flen = rng.uniform(0.42, 0.72)
            fwid = rng.uniform(0.18, 0.30)
            drop = rng.uniform(-0.22, 0.14)
            p0 = Vector((lx - dx * flen * 0.3, ly - dy * flen * 0.3, lz))
            p1 = Vector((lx + dx * flen * 0.25 + nx * fwid, ly + dy * flen * 0.25 + ny * fwid, lz + 0.07))
            p2 = Vector((lx + dx * flen, ly + dy * flen, lz + drop))
            p3 = Vector((lx + dx * flen * 0.25 - nx * fwid, ly + dy * flen * 0.25 - ny * fwid, lz + 0.04))
            bm.faces.new((bm.verts.new(p0), bm.verts.new(p1), bm.verts.new(p2), bm.verts.new(p3)))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    cmesh = bpy.data.meshes.new(f'TreeCrown_{seed}')
    bm.to_mesh(cmesh)
    bm.free()
    _set_smooth(cmesh)
    cmesh.materials.append(foliage_mat)
    return tmesh, cmesh


def _make_fern_cluster_mesh(name, leaf_mat, seed=42):
    """Single root-pivoted botanical pinnate jungle fern cluster (origin at root for physical tilting!)."""
    rng = random.Random(seed)
    bm = bmesh.new()
    for k in range(7):
        ang = k * (math.tau / 7.0) + rng.uniform(-0.22, 0.22)
        flen = rng.uniform(0.85, 1.35)
        lift = rng.uniform(0.45, 0.92)
        dx, dy = math.cos(ang), math.sin(ang)
        nx_v, ny_v = -dy, dx
        n_pairs = 8
        for pi in range(1, n_pairs + 1):
            u = pi / (n_pairs + 1)
            arch_z = lift * math.sin(u * math.pi * 0.80)
            stem_p = Vector((dx * flen * u, dy * flen * u, arch_z))
            plen = (0.19 * flen) * (math.sin(u * math.pi) ** 0.72)
            pw = 0.032 * flen * (0.4 + 0.6 * math.sin(u * math.pi))
            for side in (-1.0, 1.0):
                lat = Vector((nx_v * side * 0.88 + dx * 0.36, ny_v * side * 0.88 + dy * 0.36, -0.16)).normalized()
                fwd = Vector((dx, dy, 0.12)).normalized()
                q0 = stem_p
                q1 = stem_p + lat * (plen * 0.48) + fwd * pw
                q2 = stem_p + lat * plen + Vector((0, 0, -0.02))
                q3 = stem_p + lat * (plen * 0.48) - fwd * pw
                bm.faces.new((bm.verts.new(q0), bm.verts.new(q1), bm.verts.new(q2), bm.verts.new(q3)))
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    _set_smooth(mesh)
    mesh.materials.append(leaf_mat)
    return mesh


def _make_craggy_boulder_mesh(name, radius=0.25, sx=1.0, sy=0.85, sz=1.0, rock_mat=None, seed=42):
    rng = random.Random(seed)
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=3, radius=radius)
    for v in bm.verts:
        p = v.co
        d = (0.18 * math.sin(p.x * 11.0 + seed) * math.cos(p.y * 10.0 - seed)
             + 0.08 * math.sin(p.z * 19.0 + p.x * 15.0) + rng.uniform(-0.02, 0.02))
        v.co = Vector((p.x * sx * (1.0 + d), p.y * sy * (1.0 + d), p.z * sz * (1.0 + d * 0.75)))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    _set_smooth(mesh)
    if rock_mat:
        mesh.materials.append(rock_mat)
    return mesh


def _build_fallen_tree_portal(scene, bark_mat, leaf_mat, rock_mat, y_pos=24.5):
    """Mossy fallen-tree trunk & hanging jungle vines marking the Handcrafted Hero Core -> PCG portal."""
    root = bpy.data.objects.new('FallenTreePortal', None)
    root.location = (0.0, y_pos, 3.35)
    scene.collection.objects.link(root)

    bm = bmesh.new()
    n_len = 16
    segs = 14
    rings = []
    for i in range(n_len + 1):
        t = i / n_len
        x = -9.5 + 19.0 * t
        r = 0.72 * (1.0 - 0.25 * t)
        arch_z = 0.45 * math.sin(t * math.pi)
        sway_y = 0.55 * math.sin(t * math.pi * 1.4)
        ring = []
        for s in range(segs):
            a = math.tau * s / segs
            rib = 1.0 + 0.09 * math.sin(a * 5.0 + t * 8.0)
            ring.append(bm.verts.new((x, sway_y + r * rib * math.cos(a), arch_z + r * rib * math.sin(a))))
        rings.append(ring)
    for i in range(n_len):
        for s in range(segs):
            sn = (s + 1) % segs
            bm.faces.new((rings[i][s], rings[i][sn], rings[i + 1][sn], rings[i + 1][s]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    lmesh = bpy.data.meshes.new('FallenPortalLog')
    bm.to_mesh(lmesh)
    bm.free()
    _set_smooth(lmesh)
    log = bpy.data.objects.new('FallenPortalLog', lmesh)
    log.data.materials.append(bark_mat)
    log.parent = root
    scene.collection.objects.link(log)

    # Hanging lush jungle vine curtains draping down from the fallen log
    bm = bmesh.new()
    for k in range(18):
        vx = -7.2 + 14.4 * (k / 17.0)
        # Keep center drivable arch slightly higher so Rivian drives smoothly underneath
        clearance_trim = 0.65 if abs(vx) < 2.6 else 1.55
        vlen = clearance_trim + 0.35 * abs(math.sin(k * 2.1))
        for seg in range(5):
            z0 = -0.35 - vlen * (seg / 5.0)
            z1 = -0.35 - vlen * ((seg + 1) / 5.0)
            w = 0.09 * (1.0 - 0.4 * seg / 5.0)
            bm.faces.new((
                bm.verts.new((vx - w, 0.2 * math.sin(k), z0)),
                bm.verts.new((vx + w, 0.2 * math.sin(k), z0)),
                bm.verts.new((vx + w * 0.7, 0.2 * math.sin(k + 0.5), z1)),
                bm.verts.new((vx - w * 0.7, 0.2 * math.sin(k + 0.5), z1)),
            ))
    vmesh = bpy.data.meshes.new('PortalVines')
    bm.to_mesh(vmesh)
    bm.free()
    vines = bpy.data.objects.new('PortalVines', vmesh)
    vines.data.materials.append(leaf_mat)
    vines.parent = root
    scene.collection.objects.link(vines)
    return root


def _build_pcg_assembly_cluster(scene, rock_mat, karst_mat, leaf_mat, gizmo_mat):
    """Movable BP_PCG_LargeAssembly (mossy cliff boulder outcrop + artist selection gizmo ring)."""
    asm = bpy.data.objects.new('BP_PCG_LargeAssembly', None)
    scene.collection.objects.link(asm)

    specs = [
        (0.0, 0.0, 1.3, 2.3, 1.9, 1.9, 71),
        (-1.8, 0.9, 0.9, 1.5, 1.4, 1.3, 72),
        (1.7, -0.8, 0.8, 1.4, 1.5, 1.2, 73),
        (0.4, 1.9, 0.6, 1.1, 1.0, 0.9, 74),
        (-1.2, -1.6, 0.55, 1.0, 1.1, 0.8, 75),
    ]
    for idx, (lx, ly, lz, sx, sy, sz, sd) in enumerate(specs):
        rm = _make_craggy_boulder_mesh(f'AsmRock_{idx}', 1.0, sx, sy, sz, karst_mat if idx == 0 else rock_mat, seed=sd)
        ro = bpy.data.objects.new(f'AsmRock_{idx}', rm)
        ro.location = (lx, ly, lz)
        ro.parent = asm
        scene.collection.objects.link(ro)

    # Artist spatial-exclusion halo ring (visible during Act 3 PCG live editing!)
    bpy.ops.mesh.primitive_torus_add(major_radius=6.2, minor_radius=0.09, major_segments=48, minor_segments=10)
    ring = bpy.context.active_object
    ring.name = 'PCGAssemblyGizmoRing'
    ring.location = (0.0, 0.0, 0.65)
    ring.data.materials.append(gizmo_mat)
    ring.parent = asm
    return asm, ring


# --- Fallback Deterministic Trajectory (if telemetry.json not provided in in_dir) ------------------------

def _synthetic_fallback_telemetry(duration_s=5.0, fps=60, seed=42):
    """Deterministic fallback trajectory matching godot.vehicle.jolt_offroad schema."""
    rng = random.Random(seed)
    n_boulders = 24
    boulder_init = []
    for i in range(n_boulders):
        gx = rng.uniform(-2.6, 2.6)
        gz = rng.uniform(5.5, 19.5)
        gy = -0.58 + rng.uniform(-0.08, 0.12)
        rad = rng.uniform(0.17, 0.28)
        boulder_init.append([round(gx, 4), round(gy, 4), round(gz, 4), round(rad, 4), 1.0, 0.85, 1.05])
    fern_init = []
    for i in range(28):
        side = -1.0 if i % 2 == 0 else 1.0
        gx = side * rng.uniform(1.65, 3.8)
        gz = rng.uniform(4.5, 21.0)
        gy = -0.55 if abs(gx) < 2.2 else -0.15
        fern_init.append([round(gx, 4), round(gy, 4), round(gz, 4)])

    frames = []
    n_frames = int(round(duration_s * fps))
    b_state = [[b[0], b[1], b[2], 0.0, 0.0, 0.0, 1.0] for b in boulder_init]
    for fi in range(n_frames):
        t = fi / float(fps)
        z = min(28.0, 0.8 * t * t if t < 1.5 else 1.8 + (t - 1.5) * 5.2)
        x = 0.6 * math.sin(z * 0.18)
        in_creek = 6.0 <= z <= 20.0
        y = (-0.65 if in_creek else 0.0) + 0.92 + 0.05 * math.sin(z * 1.9)
        speed = 1.6 * t if t < 1.5 else 5.2
        sub = 0.65 if in_creek else 0.0
        # Displace boulders near wheels
        for bi, b in enumerate(b_state):
            dist = math.hypot(b[0] - x, b[2] - z)
            if dist < 1.5:
                push = (1.5 - dist) * 0.18
                sx = 1.0 if b[0] >= x else -1.0
                b[0] += sx * push
                b[2] += push * 0.6
                ang = (bi + fi) * 0.15
                b[3], b[4], b[5], b[6] = math.sin(ang) * 0.5, 0.0, math.cos(ang) * 0.2, math.cos(ang)
        ferns = []
        for fx, fy, fz in fern_init:
            d = math.hypot(fx - x, fz - z)
            bend = max(0.0, (2.6 - d) / 2.6) * 55.0
            dx = (fx - x) / max(0.1, d)
            dz = (fz - z) / max(0.1, d)
            ferns.append([fx, fz, round(dx, 3), round(dz, 3), round(bend, 2)])
        wheels = []
        for wname, wx, wz in (('FL', -0.92, 1.55), ('FR', 0.92, 1.55), ('RL', -0.92, -1.55), ('RR', 0.92, -1.55)):
            wheels.append(dict(
                name=wname, pos=[wx, 0.42, wz], compression=0.35 + 0.08 * math.sin(z * 2.2 + wx),
                tire_squish=0.022, normal_force=8200.0, rpm=max(40.0, speed * 140.0),
                spin_rad=z / 0.44, steer_rad=0.06 * math.cos(z * 0.18) if wz > 0 else 0.0,
                slip=0.18, submersion=sub,
            ))
        frames.append(dict(
            t=round(t, 4), chassis_pos=[round(x, 4), round(y, 4), round(z, 4)],
            chassis_rot_quat=[0.0, 0.0, 0.0, 1.0], chassis_vel=[0.0, 0.0, round(speed, 4)],
            speed_ms=round(speed, 4), wheels=wheels,
            boulders=[list(b) for b in b_state], fern_bends=ferns,
            creek_wake_rms=0.035 if in_creek else 0.002, creek_peak_h=0.18 if in_creek else 0.01,
            max_fern_bend_deg=max((f[4] for f in ferns), default=0.0),
            rock_impacts=[dict(t=round(t, 4), intensity=0.55)] if (in_creek and fi % 25 == 0) else [],
        ))
    return dict(fps=fps, physics_engine='Jolt Physics', boulder_init=boulder_init, fern_init=fern_init, frames=frames)


# --- Cycles Configuration & World Lighting ---------------------------------------------------------------

def _configure_render(scene, res_x, res_y, samples, seed, cpu_det=False):
    scene.render.engine = 'CYCLES'
    scene.cycles.samples = int(samples)
    scene.cycles.seed = int(seed)
    scene.cycles.use_animated_seed = False
    scene.render.resolution_x = int(res_x)
    scene.render.resolution_y = int(res_y)
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = 'PNG'
    scene.render.image_settings.color_mode = 'RGB'
    scene.render.use_stamp = False
    scene.view_settings.view_transform = 'AgX'
    try:
        scene.view_settings.look = 'AgX - Medium High Contrast'
    except TypeError:
        pass
    scene.view_settings.exposure = 0.05

    if cpu_det:
        scene.cycles.device = 'CPU'
        scene.cycles.use_denoising = False
        scene.cycles.use_adaptive_sampling = False
        scene.render.dither_intensity = 0.0
        scene.render.threads_mode = 'FIXED'
        scene.render.threads = 1
        scene.render.use_persistent_data = False
    else:
        prefs = bpy.context.preferences.addons['cycles'].preferences
        prefs.compute_device_type = 'METAL'
        prefs.get_devices()
        for d in prefs.devices:
            d.use = (d.type == 'METAL')
        if hasattr(prefs, 'kernel_optimization_level'):
            prefs.kernel_optimization_level = 'OFF'
        scene.cycles.device = 'GPU'
        scene.cycles.use_denoising = True
        scene.cycles.denoiser = 'OPENIMAGEDENOISE'
        scene.cycles.use_adaptive_sampling = True
        scene.cycles.adaptive_threshold = 0.035
        scene.render.use_persistent_data = True
        scene.cycles.max_bounces = 6
        scene.cycles.diffuse_bounces = 3
        scene.cycles.glossy_bounces = 3
        scene.cycles.transmission_bounces = 4
        scene.cycles.volume_bounces = 1


def _aim(cam, loc, tgt, lens=38.0):
    cam.location = Vector(loc)
    cam.data.lens = float(lens)
    cam.rotation_euler = (Vector(tgt) - Vector(loc)).to_track_quat('-Z', 'Y').to_euler()


def _apply_truck_frame(truck, boulder_objs, fern_objs, tel, frame_idx):
    """Poses Rivian R1T, 4 articulated wheels (spin/steer/squish), 32 Jolt boulders & 36 ferns from telemetry."""
    frames = tel['frames']
    fi = max(0, min(len(frames) - 1, int(frame_idx)))
    f = frames[fi]
    cpos = _g2b_pos(*f['chassis_pos'])
    # Ground chassis base cleanly so wheels touch rocky creek floor
    truck['root'].location = Vector((cpos.x, cpos.y, cpos.z - 0.88))
    truck['root'].rotation_mode = 'QUATERNION'
    truck['root'].rotation_quaternion = _g2b_quat(*f['chassis_rot_quat'])

    for w in f.get('wheels', []):
        wn = w['name']
        if wn not in truck['wheels']:
            continue
        w_obj = truck['wheels'][wn]
        sp_obj = truck['spins'][wn]
        # Suspension travel Z & steering yaw
        comp = float(w.get('compression', 0.35))
        w_obj.location.z = 0.44 + (comp - 0.35) * 0.38
        w_obj.rotation_euler = (0.0, 0.0, -float(w.get('steer_rad', 0.0)))
        sp_obj.rotation_euler = (-float(w.get('spin_rad', 0.0)), 0.0, 0.0)
        sq = min(0.06, max(0.0, float(w.get('tire_squish', 0.0))))
        sp_obj.scale = (1.0 + sq * 0.7, 1.0 + sq * 0.4, 1.0 - sq * 1.4)

    for bi, b_arr in enumerate(f.get('boulders', [])):
        if bi >= len(boulder_objs):
            break
        bo = boulder_objs[bi]
        bo.location = _g2b_pos(b_arr[0], b_arr[1], b_arr[2])
        bo.rotation_mode = 'QUATERNION'
        bo.rotation_quaternion = _g2b_quat(b_arr[3], b_arr[4], b_arr[5], b_arr[6])

    for fi_k, fb in enumerate(f.get('fern_bends', [])):
        if fi_k >= len(fern_objs):
            break
        fo = fern_objs[fi_k]
        bend_rad = math.radians(min(68.0, float(fb[4])))
        dx_b, dy_b = -float(fb[2]), float(fb[3])
        # Tilt root-pivoted fern cluster in the direction of (dx_b, dy_b)
        fo.rotation_euler = (-dy_b * bend_rad, dx_b * bend_rad, fo.get('base_yaw', 0.0))


def _set_material_state(opal_mat, opal_blend, dust_amt, mud_amt):
    """Drives live Substrate Paint <-> Black Opal v2 <-> Dust+Mud transition by node label/type."""
    nt = opal_mat.node_tree
    for n in nt.nodes:
        if n.label == 'PaintToOpalMix' or n.name == 'PaintToOpalMix':
            n.inputs['Fac'].default_value = max(0.0, min(1.0, float(opal_blend)))
        elif n.type == 'MAP_RANGE':
            fmin = n.inputs['From Min'].default_value
            fmax = n.inputs['From Max'].default_value
            if abs(fmin - 0.42) < 0.02 and abs(fmax - 0.84) < 0.02:
                n.inputs['To Min'].default_value = 0.15 * max(0.0, min(1.0, float(dust_amt)))
                n.inputs['To Max'].default_value = 0.80 * max(0.0, min(1.0, float(dust_amt)))
            elif abs(fmin - 0.24) < 0.02 and abs(fmax - 0.66) < 0.02:
                n.inputs['To Max'].default_value = max(0.0, min(1.0, float(mud_amt)))


# --- Main L3 Orchestrator --------------------------------------------------------------------------------

def run_full_demo(in_dir, out_dir):
    in_dir, out_dir = Path(in_dir), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    pfile = in_dir / 'params.json'
    params = json.loads(pfile.read_text()) if pfile.exists() else {}

    r1t_mod, opal_mod, lfx_mod, pcg_mod, aud_mod = _load_siblings()

    mode = str(params.get('mode', 'keyframes'))
    seed = int(params.get('seed', 42))
    res_x = int(params.get('resolution_x', 224 if mode == 'keyframes' else 1280))
    res_y = int(params.get('resolution_y', 126 if mode == 'keyframes' else 720))
    samples = int(params.get('samples', 10 if mode == 'keyframes' else 16))
    cpu_det = os.environ.get('VESL_BLENDER_CPU_DETERMINISTIC') == '1' or bool(params.get('force_cpu', False))

    # 1. Run admitted L1 Spatial PCG solver to produce unified World IR (pcg_world.json + pcg_world.usda)
    pcg_params = dict(
        seed=seed,
        world_size_m=float(params.get('world_size_m', 1000.0)),
        hero_core_m=float(params.get('hero_core_m', 100.0)),
        assembly_x=float(params.get('assembly_x', 4.5)),
        assembly_z=float(params.get('assembly_z', 34.0)),
        assembly_radius_m=float(params.get('assembly_radius_m', 7.5)),
        rockslide_bias=float(params.get('rockslide_bias', 0.35)),
        tree_density=float(params.get('tree_density', 1.0)),
        cliff_density=float(params.get('cliff_density', 1.0)),
        enable_fallen_trees=True,
    )
    pcg_in = out_dir / '_pcg_in'
    pcg_in.mkdir(exist_ok=True)
    (pcg_in / 'params.json').write_text(json.dumps(pcg_params, sort_keys=True, indent=2) + '\n')
    pcg_mod.generate_pcg_world(pcg_in, out_dir)
    pcg_world = json.loads((out_dir / 'pcg_world.json').read_text())
    # Clean scratch subfolder inside out_dir
    for p in pcg_in.iterdir():
        p.unlink()
    pcg_in.rmdir()

    # 2. Load real Godot Jolt 60 Hz telemetry (if provided in in_dir) or deterministic fallback
    tel_file = in_dir / 'telemetry.json'
    if tel_file.exists():
        tel = json.loads(tel_file.read_text())
    else:
        tel = _synthetic_fallback_telemetry(duration_s=5.0, fps=60, seed=seed)

    # 3. Synthesize synchronized 48 kHz 16-bit Stereo MetaSounds-parity audio directly from telemetry!
    aud_dur = float(params.get('audio_duration_s', 3.0 if mode == 'keyframes' else 24.0))
    aud_in = out_dir / '_aud_in'
    aud_in.mkdir(exist_ok=True)
    aud_params = dict(
        seed=seed,
        duration_s=aud_dur,
        sample_rate=48000,
        creek_window=[1.2, min(aud_dur - 0.4, 5.8)],
        slip_level=0.38,
        ambisonic_jungle_gain=0.40,
    )
    (aud_in / 'params.json').write_text(json.dumps(aud_params, sort_keys=True, indent=2) + '\n')
    if tel_file.exists() and mode == 'keyframes':
        (aud_in / 'telemetry.json').write_text(tel_file.read_text())
    elif mode == 'cinema':
        # Build full 24s synchronized cinema RPM/submersion profile (Act1 creek drive -> Act2 opal idle -> Act3/4 canyon wind)
        aud_params['rpm_curve'] = [
            [0.0, 1200], [1.2, 3400], [3.2, 5400], [5.4, 3800], [6.2, 1150],
            [12.8, 1150], [14.0, 2600], [18.5, 1900], [20.5, 1200], [24.0, 1050],
        ]
        aud_params['creek_window'] = [1.4, 5.6]
        aud_params['rock_impacts'] = [
            dict(t=round(1.6 + k * 0.42, 2), intensity=0.55 + 0.35 * ((k * 3) % 4) / 3.0)
            for k in range(10)
        ]
        (aud_in / 'params.json').write_text(json.dumps(aud_params, sort_keys=True, indent=2) + '\n')
    aud_mod.synthesize_electric_jungle_ambisonics(aud_in, out_dir)
    for p in aud_in.iterdir():
        p.unlink()
    aud_in.rmdir()

    # 4. Build Unified 4-Act Blender 5.3 Scene
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene

    # Physical jungle sky + warm directional sun + bounded volumetric Mie canyon haze
    world = bpy.data.worlds.new('ElectricDreamsWorld')
    scene.world = world
    world.use_nodes = True
    wn, wl = world.node_tree.nodes, world.node_tree.links
    wn.clear()
    wout = wn.new('ShaderNodeOutputWorld')
    bg = wn.new('ShaderNodeBackground')
    sky = wn.new('ShaderNodeTexSky')
    try:
        sky.sky_type = 'MULTIPLE_SCATTERING'
    except TypeError:
        sky.sky_type = 'NISHITA'
    sky.sun_disc = False
    sky.sun_elevation = math.radians(33.0)
    sky.sun_rotation = math.radians(126.0)
    bg.inputs['Strength'].default_value = 0.28
    wl.new(sky.outputs['Color'], bg.inputs['Color'])
    wl.new(bg.outputs['Background'], wout.inputs['Surface'])

    sun_d = bpy.data.lights.new('JungleSun', 'SUN')
    sun_d.energy = 6.2
    sun_d.angle = math.radians(1.6)
    sun_d.color = (1.0, 0.92, 0.78)
    sun_o = bpy.data.objects.new('JungleSun', sun_d)
    sun_o.rotation_euler = (math.radians(52.0), 0.0, math.radians(128.0))
    scene.collection.objects.link(sun_o)

    # Overhead translucent canopy leaf gobo + matte tropical foliage shader (zero balloon specular!)
    leaf_mat = lfx_mod.build_translucent_leaf_material('ED_CanopyLeaf')
    canopy_mat = _build_matte_canopy_foliage_material('ED_TropicalCanopy')
    rock_mat = lfx_mod.build_wet_mossy_rock_material('ED_WetMossyRock', wet_z=-0.16, seed=seed)
    karst_mat = _build_karst_limestone_material(seed=seed)
    bark_mat = _make_mat('ED_JungleBark', (0.045, 0.032, 0.022), roughness=0.90, bump_scale=9.0, bump_str=0.40)
    water_mat = _build_creek_water_material()
    gizmo_mat = _make_mat('ED_PCGGizmo', (0.05, 0.88, 0.96), roughness=0.2, emission=(0.08, 0.92, 1.0), emission_str=6.5)

    # Bounded Mie anisotropic mist volume across creek valley (g=0.76 -> dramatic sunbeams without washing foreground!)
    vol_mat = bpy.data.materials.new('ED_CanyonMist')
    vol_mat.use_nodes = True
    vn, vl = vol_mat.node_tree.nodes, vol_mat.node_tree.links
    vn.clear()
    vout = vn.new('ShaderNodeOutputMaterial')
    vsc = vn.new('ShaderNodeVolumeScatter')
    vsc.inputs['Color'].default_value = (0.84, 0.93, 0.86, 1.0)
    vsc.inputs['Anisotropy'].default_value = 0.76
    vsc.inputs['Density'].default_value = 0.0042
    vl.new(vsc.outputs['Volume'], vout.inputs['Volume'])
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.0, 32.0, 14.0))
    mist_box = bpy.context.active_object
    mist_box.name = 'CanyonVolumetricMist'
    mist_box.scale = (140.0, 150.0, 28.0)
    mist_box.data.materials.append(vol_mat)

    # RGB-dispersed Voronoi creek caustics spotlight focused on hero creek water (y = 8..18m)
    caustic_o = lfx_mod._build_caustic_projector(scene, strength=950.0, seed=seed)
    caustic_o.location = (2.8, 12.0, 5.2)
    caustic_o.data.spot_size = math.radians(65.0)
    caustic_o.rotation_euler = (Vector((0.0, 13.0, -0.5)) - caustic_o.location).to_track_quat('-Z', 'Y').to_euler()

    # Hero Terrain & Reflective Creek Water Surface
    terrain_obj = _build_terrain_mesh('CanyonTerrain', pcg_mod, pcg_params, rock_mat)
    scene.collection.objects.link(terrain_obj)

    bpy.ops.mesh.primitive_grid_add(x_subdivisions=40, y_subdivisions=64, size=1.0, location=(0.0, 28.0, -0.34))
    water_obj = bpy.context.active_object
    water_obj.name = 'CreekWaterSurface'
    water_obj.scale = (36.0, 96.0, 1.0)
    water_obj.data.materials.append(water_mat)

    # Fallen-Tree Portal (Handcrafted Hero Core -> PCG boundary)
    _build_fallen_tree_portal(scene, bark_mat, leaf_mat, rock_mat, y_pos=24.5)

    # Sculpted Rivian R1T with Animatable Substrate Black Opal v2 (opal_blend=0.5 creates PaintToOpalMix node!)
    opal_mat = opal_mod.build_substrate_opal_material('R1T_SubstrateOpalV2', dict(
        seed=seed,
        opal_mode='opal_dust',
        opal_blend=0.5,
        flake_scale=30.0,
        parallax_depth=0.026,
        coat_depth=0.24,
        coat_roughness=0.032,
        dust_amount=0.55,
        mud_streak_amount=0.92,
        beltline_z=0.78,
    ))
    truck = r1t_mod.build_rivian_r1t(opal_mat, 'Rivian_R1T')

    # Soft grazing canopy-gap rim light for Act 2 Opal (small warm disk angled high -> crisp subtle clearcoat glint,
    # NEVER a giant flat white rectangular bar across the door!)
    spec_d = bpy.data.lights.new('OpalCanopyStreak', 'AREA')
    spec_d.shape = 'DISK'
    spec_d.size = 1.65
    spec_d.energy = 240.0
    spec_d.color = (1.0, 0.94, 0.82)
    spec_o = bpy.data.objects.new('OpalCanopyStreak', spec_d)
    spec_o.location = (5.2, 11.5, 4.4)
    spec_o.rotation_euler = (Vector((0.9, 13.5, 0.7)) - spec_o.location).to_track_quat('-Z', 'Y').to_euler()
    scene.collection.objects.link(spec_o)

    # 32 Dynamic Tumbling Jolt Boulders (driven frame-by-frame by telemetry!)
    boulder_objs = []
    for bi, binit in enumerate(tel.get('boulder_init', [])):
        bm_mesh = _make_craggy_boulder_mesh(f'JoltBoulderMesh_{bi}', radius=float(binit[3]),
                                            sx=float(binit[4]), sy=float(binit[6]), sz=float(binit[5]),
                                            rock_mat=rock_mat, seed=seed + bi * 7)
        bo = bpy.data.objects.new(f'JoltBoulder_{bi}', bm_mesh)
        bo.location = _g2b_pos(binit[0], binit[1], binit[2])
        scene.collection.objects.link(bo)
        boulder_objs.append(bo)

    # 36 Deformable Riverbank Fern Clusters (driven frame-by-frame by telemetry fern_bends!)
    fern_mesh = _make_fern_cluster_mesh('HeroFernMesh', leaf_mat, seed=seed)
    fern_objs = []
    rng_f = random.Random(seed + 55)
    for fi_k, finit in enumerate(tel.get('fern_init', [])):
        fo = bpy.data.objects.new(f'JoltFern_{fi_k}', fern_mesh)
        fo.location = _g2b_pos(finit[0], finit[1], finit[2])
        sc = rng_f.uniform(0.75, 1.25)
        fo.scale = (sc, sc, sc)
        fo['base_yaw'] = rng_f.uniform(0.0, math.tau)
        fo.rotation_euler = (0.0, 0.0, fo['base_yaw'])
        scene.collection.objects.link(fo)
        fern_objs.append(fo)

    # Procedural PCG Collection (toggleable ON/OFF in Act 4 to reveal 100m Hero Core!)
    pcg_coll = bpy.data.collections.new('ProceduralPCGWorld')
    scene.collection.children.link(pcg_coll)

    # Movable BP_PCG_LargeAssembly
    asm_obj, asm_ring = _build_pcg_assembly_cluster(scene, rock_mat, karst_mat, leaf_mat, gizmo_mat)
    asm_y = float(pcg_params['assembly_z'])
    asm_x_b = -float(pcg_params['assembly_x'])
    asm_obj.location = (asm_x_b, asm_y, pcg_mod.terrain_height(pcg_params['assembly_x'], asm_y, pcg_params['assembly_x'], asm_y, pcg_params['assembly_radius_m'], seed) - 0.4)

    # Towering Layered Mossy Limestone Karst Spires (3 reusable sculpted variants instanced across the canyon!)
    spire_meshes = [
        _make_karst_spire_mesh('KarstSpireVar0', 34.0, 6.2, seed + 1),
        _make_karst_spire_mesh('KarstSpireVar1', 42.0, 7.6, seed + 2),
        _make_karst_spire_mesh('KarstSpireVar2', 28.0, 5.4, seed + 3),
    ]
    for sm in spire_meshes:
        sm.materials.append(karst_mat)

    spire_objs = []
    # Dramatic framing spires visible in Act 3 & Act 4 vista (matching act4_scale_reveal.jpg!)
    # Strictly keep hero creek sightline AND Act 3/4 camera zones clear!
    rng_sp = random.Random(seed + 88)
    for idx, sp in enumerate(pcg_world['instances']['karst_spires']):
        bx = max(-145.0, min(145.0, -float(sp['x']) * 0.34))
        by = max(18.0, min(200.0, float(sp['z']) * 0.32 + 64.0))
        # Keep creek corridor & Act 3/4 camera launch corridor strictly open!
        if abs(bx) < 16.0 and by < 56.0:
            bx = math.copysign(20.0 + rng_sp.uniform(4.0, 26.0), bx if bx != 0 else (1.0 if idx % 2 == 0 else -1.0))
        if math.hypot(bx - (-26.0), by - (-12.0)) < 42.0:
            by += 44.0
        so = bpy.data.objects.new(f'KarstSpire_{idx}', spire_meshes[idx % 3])
        sc_xy = float(sp.get('scale', 1.0)) * rng_sp.uniform(0.80, 1.30)
        sc_z = (float(sp.get('height_m', 34.0)) / 34.0) * rng_sp.uniform(0.95, 1.45)
        so.location = (bx, by, -2.5)
        so.scale = (sc_xy, sc_xy, sc_z)
        so.rotation_euler = (0.0, 0.0, float(sp.get('yaw', 0.0)))
        pcg_coll.objects.link(so)
        spire_objs.append(so)

    # Instanced Tropical Canopy Jungle Trees (reusing 2 botanical frond-cluster variants!)
    tmesh0, cmesh0 = _make_jungle_tree_meshes(bark_mat, canopy_mat, seed + 11)
    tmesh1, cmesh1 = _make_jungle_tree_meshes(bark_mat, canopy_mat, seed + 19)
    tree_objs = []
    rng_t = random.Random(seed + 99)
    for idx, tr in enumerate(pcg_world['instances']['trees'][:185]):
        bx = max(-115.0, min(115.0, -float(tr['x']) * 0.32))
        by = max(-22.0, min(172.0, float(tr['z']) * 0.32 + 32.0))
        # Clear drivable creek corridor AND clear Act 3 elevated camera sightline (x in [-4, 22], y in [8, 32])!
        if abs(bx) < 7.2 and -8.0 < by < 54.0:
            bx = math.copysign(8.5 + rng_t.uniform(1.0, 5.5), bx if bx != 0 else 1.0)
        if -2.0 < bx < 22.0 and 8.0 < by < 32.0:
            bx = -10.5 - rng_t.uniform(1.0, 8.0)
        gz_h = pcg_mod.terrain_height(-bx, by, pcg_params['assembly_x'], asm_y, pcg_params['assembly_radius_m'], seed)
        tm, cm = (tmesh0, cmesh0) if idx % 2 == 0 else (tmesh1, cmesh1)
        sc = float(tr.get('scale', 1.0)) * rng_t.uniform(0.75, 1.35)
        yaw = float(tr.get('yaw', 0.0))
        to = bpy.data.objects.new(f'PCGTreeTrunk_{idx}', tm)
        co = bpy.data.objects.new(f'PCGTreeCrown_{idx}', cm)
        for o in (to, co):
            o.location = (bx, by, gz_h - 0.4)
            o.scale = (sc, sc, sc)
            o.rotation_euler = (0.0, 0.0, yaw)
            pcg_coll.objects.link(o)
        tree_objs.append((to, co))

    # Overhead Canopy Gobo Fronds strictly over hero creek y=0..16m (dappled Act 1 light, ZERO blocking in Act 3!)
    for k in range(6):
        ang = k * 0.72
        co = bpy.data.objects.new(f'CanopyGobo_{k}', cmesh0)
        co.location = ((-6.2 if k % 2 == 0 else 6.4) + math.sin(ang) * 1.4, 1.5 + k * 2.5, 1.4 + (k % 3) * 0.7)
        co.scale = (1.15, 1.15, 0.85)
        scene.collection.objects.link(co)

    # Lush foreground mossy creekbank boulders & canyon rim closing horizon behind Act 1 truck!
    rim_rock_mesh = _make_craggy_boulder_mesh('CreekBankRock', 0.65, 1.3, 1.1, 0.7, rock_mat, seed=seed + 303)
    for rk_i in range(22):
        side = -1.0 if rk_i % 2 == 0 else 1.0
        rx = side * (3.2 + (rk_i % 5) * 1.15)
        ry = -4.0 + rk_i * 1.35
        rz = pcg_mod.terrain_height(-rx, ry, pcg_params['assembly_x'], asm_y, pcg_params['assembly_radius_m'], seed)
        ro = bpy.data.objects.new(f'HeroBankRock_{rk_i}', rim_rock_mesh)
        sc = 0.65 + (rk_i % 4) * 0.35
        ro.location = (rx, ry, rz - 0.15)
        ro.scale = (sc, sc, sc * 0.8)
        ro.rotation_euler = (0.0, 0.0, rk_i * 1.1)
        scene.collection.objects.link(ro)
    # Distant jungle treeline behind Act 1 (-y) so no blank grey ocean horizon ever peeks behind the truck!
    for bg_i in range(10):
        bx = -22.0 + bg_i * 4.8
        by = -18.0 - (bg_i % 3) * 4.5
        bo = bpy.data.objects.new(f'Act1BgSpire_{bg_i}', spire_meshes[bg_i % 3])
        bo.location = (bx, by, -4.0)
        bo.scale = (1.15, 1.15, 0.75)
        scene.collection.objects.link(bo)

    # Soaring Procedural Jungle Birds
    bird_mat = _make_mat('ED_Bird', (0.02, 0.02, 0.025), roughness=0.6)
    bird_objs = []
    for bi in range(10):
        bpy.ops.mesh.primitive_cube_add(size=1.0)
        bo = bpy.context.active_object
        bo.name = f'JungleBird_{bi}'
        bo.scale = (1.1, 0.25, 0.05)
        bo.data.materials.append(bird_mat)
        pcg_coll.objects.link(bo)
        scene.collection.objects.unlink(bo)
        bird_objs.append(bo)

    # Camera
    cam_d = bpy.data.cameras.new('DirectorCam')
    cam_d.clip_end = 500.0
    cam = bpy.data.objects.new('DirectorCam', cam_d)
    scene.collection.objects.link(cam)
    scene.camera = cam

    _configure_render(scene, res_x, res_y, samples, seed, cpu_det=cpu_det)

    # --- Helper to move PCG Assembly dynamically ---
    def set_pcg_assembly_x(ax_godot, show_gizmo=True):
        asm_ring.hide_render = not show_gizmo
        _update_terrain_for_assembly(terrain_obj, pcg_mod, pcg_params, ax_godot)
        az_g = float(pcg_params['assembly_z'])
        ar_g = float(pcg_params['assembly_radius_m'])
        ay_h = pcg_mod.terrain_height(ax_godot, az_g, ax_godot, az_g, ar_g, seed)
        asm_obj.location = (-ax_godot, az_g, ay_h - 0.35)
        # Keep local trees clear of shifted assembly & shifted creek
        for idx, (to, co) in enumerate(tree_objs[:40]):
            d = math.hypot(to.location.x - (-ax_godot), to.location.y - az_g)
            hide = d < 6.8
            to.hide_render = hide
            co.hide_render = hide

    # =============================================================================================
    # MODE 1: KEYFRAMES (6 Canonical Act Renders for Fast Jailed G0-G4 Verification & Contact Sheet)
    # =============================================================================================
    if mode == 'keyframes':
        n_tel = len(tel['frames'])
        mid_fi = min(n_tel - 1, int(n_tel * 0.56))
        _apply_truck_frame(truck, boulder_objs, fern_objs, tel, mid_fi)
        tpos = truck['root'].location.copy()

        # 1. Act 1: Rivian R1T (Forest Teal) driving through sunlit rocky creek + tumbling boulders + ferns
        set_pcg_assembly_x(4.5, show_gizmo=False)
        _set_material_state(opal_mat, opal_blend=0.0, dust_amt=0.18, mud_amt=0.35)
        spec_o.hide_render = True
        _aim(cam, (tpos.x + 4.3, tpos.y + 4.4, tpos.z + 1.95), (tpos.x, tpos.y + 0.4, tpos.z + 0.92), lens=34.0)
        scene.render.filepath = str(out_dir / 'act1_creek_drive.png')
        bpy.ops.render.render(write_still=True)

        # 2. Act 2a: Substrate Black Opal v2 (Clean) Hero Door/Fender Macro (matching act2_opal_truck.jpg!)
        spec_o.hide_render = False
        spec_o.location = (tpos.x + 5.2, tpos.y - 1.4, tpos.z + 4.2)
        spec_o.rotation_euler = (Vector((tpos.x + 0.96, tpos.y + 0.5, tpos.z + 0.82)) - spec_o.location).to_track_quat('-Z', 'Y').to_euler()
        _set_material_state(opal_mat, opal_blend=1.0, dust_amt=0.0, mud_amt=0.0)
        _aim(cam, (tpos.x + 3.25, tpos.y + 1.05, tpos.z + 0.98), (tpos.x + 0.94, tpos.y + 0.80, tpos.z + 0.78), lens=48.0)
        scene.render.filepath = str(out_dir / 'act2_opal_clean.png')
        bpy.ops.render.render(write_still=True)

        # 3. Act 2b: Substrate Black Opal v2 + C1 Powdery Dust & Diagonal Lower-Door Mud Streaks!
        _set_material_state(opal_mat, opal_blend=1.0, dust_amt=0.62, mud_amt=0.95)
        scene.render.filepath = str(out_dir / 'act2_opal_dust.png')
        bpy.ops.render.render(write_still=True)

        # 4. Act 3a: Spatial-Communicating PCG — Assembly Left (assembly_x = -4.5m, unobstructed canyon overview!)
        spec_o.hide_render = True
        set_pcg_assembly_x(-4.5, show_gizmo=True)
        _aim(cam, (11.5, 15.0, 14.5), (0.0, 34.5, 0.8), lens=30.0)
        scene.render.filepath = str(out_dir / 'act3_pcg_left.png')
        bpy.ops.render.render(write_still=True)

        # 5. Act 3b: Spatial-Communicating PCG — Assembly Shifted Right (assembly_x = +5.5m)
        set_pcg_assembly_x(5.5, show_gizmo=True)
        scene.render.filepath = str(out_dir / 'act3_pcg_right.png')
        bpy.ops.render.render(write_still=True)

        # 6. Act 4: Vast Layered Limestone Karst Spires Scale Reveal (unobstructed aerial vista!)
        set_pcg_assembly_x(4.5, show_gizmo=False)
        for bi, bo in enumerate(bird_objs):
            ang = bi * 0.62
            bo.location = (math.cos(ang) * 26.0, 56.0 + math.sin(ang) * 24.0, 26.0 + (bi % 4) * 4.5)
        _aim(cam, (-24.0, -10.0, 36.0), (2.0, 74.0, 14.0), lens=26.0)
        scene.render.filepath = str(out_dir / 'act4_scale_reveal.png')
        bpy.ops.render.render(write_still=True)

    # =============================================================================================
    # MODE 2: CINEMA (Continuous Multi-Act Animated HD Tech Demo Reel!)
    # =============================================================================================
    else:
        fps = int(params.get('cinema_fps', 16))
        total_sec = float(params.get('cinema_duration_s', 24.0))
        n_total = int(round(fps * total_sec))
        start_f = int(params.get('frame_start', 0))
        end_f = int(params.get('frame_end', n_total))
        frames_dir = out_dir / 'frames'
        frames_dir.mkdir(exist_ok=True)
        n_tel = len(tel['frames'])

        flow_node = water_mat.node_tree.nodes.get('FlowPhaseNoise')
        caust_node = water_mat.node_tree.nodes.get('CausticPhaseVoronoi')

        for f_idx in range(start_f, min(end_f, n_total)):
            t = f_idx / float(fps)
            if flow_node:
                flow_node.inputs['W'].default_value = t * 0.45
            if caust_node:
                caust_node.inputs['W'].default_value = t * 0.65
            # Animate soaring canyon birds continuously
            for bi, bo in enumerate(bird_objs):
                ang = t * (0.28 + (bi % 3) * 0.06) + bi * 0.62
                bo.location = (math.cos(ang) * (24.0 + bi * 2.2), 48.0 + math.sin(ang) * (22.0 + bi * 2.0), 22.0 + (bi % 4) * 4.5)
                bo.rotation_euler = (0.0, 0.0, ang + math.pi * 0.5)

            # --- ACT 1 (0.0 - 6.0s): Off-Road Jungle Creek Drive + Jolt Tumbling Boulders & Ferns ---
            if t < 6.0:
                u = t / 6.0
                tel_fi = int(u * (n_tel - 1) * 0.72)
                _apply_truck_frame(truck, boulder_objs, fern_objs, tel, tel_fi)
                tpos = truck['root'].location
                set_pcg_assembly_x(4.5, show_gizmo=False)
                _set_material_state(opal_mat, opal_blend=0.0, dust_amt=0.14 + 0.12 * u, mud_amt=0.25 + 0.25 * u)
                spec_o.hide_render = True
                # Sweeping low hero crane tracking truck through tumbling rocks & creek splashes
                cam_x = tpos.x + 4.8 - 0.9 * u
                cam_y = tpos.y + 4.6 - 1.2 * u
                cam_z = tpos.z + 1.65 + 0.55 * math.sin(u * math.pi)
                _aim(cam, (cam_x, cam_y, cam_z), (tpos.x, tpos.y + 0.5, tpos.z + 0.85), lens=34.0)

                # --- ACT 2 (6.0 - 13.0s): Live Substrate Paint -> Black Opal v2 -> Dust/Mud Showcase ---
            elif t < 13.0:
                u = (t - 6.0) / 7.0
                tel_fi = int((n_tel - 1) * 0.72)
                _apply_truck_frame(truck, boulder_objs, fern_objs, tel, tel_fi)
                tpos = truck['root'].location
                set_pcg_assembly_x(4.5, show_gizmo=False)
                spec_o.hide_render = False
                spec_o.location = (tpos.x + 5.2, tpos.y - 1.4 + math.sin(u * math.pi) * 1.8, tpos.z + 4.2)
                spec_o.rotation_euler = (Vector((tpos.x + 0.96, tpos.y + 0.5, tpos.z + 0.82)) - spec_o.location).to_track_quat('-Z', 'Y').to_euler()

                # Smoothly stage: 6..7.0 Teal Paint -> 7.0..8.8 Live Black Opal Swap -> 10.0..12.2 Dust+Mud over Clearcoat
                opal_b = max(0.0, min(1.0, (t - 7.0) / 1.8))
                opal_b = opal_b * opal_b * (3.0 - 2.0 * opal_b)
                dust_u = max(0.0, min(1.0, (t - 10.0) / 2.2))
                dust_u = dust_u * dust_u * (3.0 - 2.0 * dust_u)
                _set_material_state(opal_mat, opal_blend=opal_b, dust_amt=0.62 * dust_u, mud_amt=0.95 * dust_u)

                # Slow parallax orbit around hero door + front wheel arch so 3-slab Opal shards shimmer & shift hue!
                orb = math.radians(-12.0 + 28.0 * u)
                dist = 2.65 - 0.30 * math.sin(u * math.pi)
                cam_x = tpos.x + 0.94 + math.cos(orb) * dist
                cam_y = tpos.y + 0.85 + math.sin(orb) * dist
                cam_z = tpos.z + 1.02 - 0.10 * math.sin(u * math.pi)
                _aim(cam, (cam_x, cam_y, cam_z), (tpos.x + 0.94, tpos.y + 0.80, tpos.z + 0.78), lens=46.0 + 6.0 * math.sin(u * math.pi))

            # --- ACT 3 (13.0 - 19.0s): Fallen-Tree Portal -> Live Spatial-Communicating PCG ---
            elif t < 19.0:
                u = (t - 13.0) / 6.0
                tel_fi = min(n_tel - 1, int((0.72 + 0.28 * min(1.0, u * 1.4)) * (n_tel - 1)))
                _apply_truck_frame(truck, boulder_objs, fern_objs, tel, tel_fi)
                _set_material_state(opal_mat, opal_blend=1.0, dust_amt=0.60, mud_amt=0.92)
                spec_o.hide_render = True

                # Smoothly slide BP_PCG_LargeAssembly left -> right across the canyon creek!
                su = max(0.0, min(1.0, (u - 0.10) / 0.56))
                su = su * su * (3.0 - 2.0 * su)
                ax_now = -4.5 + 10.0 * su
                set_pcg_assembly_x(ax_now, show_gizmo=True)

                # After slide, live tree density variation sweep (17.0 - 19.0s)
                if u > 0.68:
                    du = (u - 0.68) / 0.32
                    keep_frac = 0.30 + 0.70 * (0.5 + 0.5 * math.cos(du * math.tau))
                    cutoff = int(len(tree_objs) * keep_frac)
                    for idx, (to, co) in enumerate(tree_objs):
                        if idx >= 40:
                            to.hide_render = (idx > cutoff)
                            co.hide_render = (idx > cutoff)
                else:
                    for idx, (to, co) in enumerate(tree_objs):
                        if idx >= 40:
                            to.hide_render = False
                            co.hide_render = False

                cam_x = 11.5 + 2.0 * math.sin(u * math.pi)
                cam_y = 14.0 + 2.5 * u
                cam_z = 13.5 + 2.5 * u
                _aim(cam, (cam_x, cam_y, cam_z), (0.0, 34.5, 0.8), lens=30.0)

            # --- ACT 4 (19.0 - 24.0s): Vast Karst Canyon Scale Reveal + Hero Core Toggle ---
            else:
                u = (t - 19.0) / 5.0
                set_pcg_assembly_x(4.5, show_gizmo=False)
                spec_o.hide_render = True
                # Toggle procedural PCG layer OFF briefly (21.2 - 22.3s) to expose 100m Handcrafted Hero Core!
                hide_pcg = (21.2 <= t <= 22.3)
                pcg_coll.hide_render = hide_pcg
                for to, co in tree_objs:
                    to.hide_render = hide_pcg
                    co.hide_render = hide_pcg
                for so in spire_objs:
                    so.hide_render = hide_pcg

                cam_x = -12.0 - 16.0 * u
                cam_y = 6.0 - 20.0 * u
                cam_z = 18.0 + 24.0 * u
                _aim(cam, (cam_x, cam_y, cam_z), (2.0, 74.0, 14.0), lens=26.0)

            scene.render.filepath = str(frames_dir / f'frame_{f_idx:04d}.png')
            bpy.ops.render.render(write_still=True)

    # 5. Export real-time Godot + Three.js parity shaders & composition manifest
    (out_dir / 'substrate_opal.gdshader').write_text(opal_mod.GODOT_OPAL_SHADER)
    (out_dir / 'substrate_opal_threejs.glsl').write_text(opal_mod.THREEJS_OPAL_GLSL)
    manifest = dict(
        skill='blender.etude.electric_dreams_full_demo',
        version='1.0.0',
        mode=mode,
        seed=seed,
        resolution=[res_x, res_y],
        samples=samples,
        composed_from=[
            'blender.lookdev.electric_dreams_opal_showcase',
            'sim.pcg.spatial_exclusion',
            'godot.vehicle.jolt_offroad',
            'audio.dsp.electric_jungle_ambisonics',
        ],
        telemetry_frames=len(tel['frames']),
        pcg_instances=pcg_world['stats']['total_instances'],
        acts=['act1_creek_drive.png', 'act2_opal_clean.png', 'act2_opal_dust.png',
              'act3_pcg_left.png', 'act3_pcg_right.png', 'act4_scale_reveal.png'],
        audio='electric_dreams_audio.wav',
    )
    (out_dir / 'demo_manifest.json').write_text(json.dumps(manifest, sort_keys=True, indent=2) + '\n')


if __name__ == '__main__':
    if '--' in sys.argv:
        args = sys.argv[sys.argv.index('--') + 1:]
        run_full_demo(args[0], args[1])

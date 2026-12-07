#!/usr/bin/env python3
"""VESL L2 Composed Skill: blender.lookdev.electric_dreams_opal_showcase

Composes L1 skills:
  - blender.material.substrate_opal
  - blender.lightfx.canopy_volumetric_caustics

Sculpts a museum-grade continuous Catmull-Clark Sub-D automotive Speedform (compound-curved
hood/fender haunches, aero roofline, sculpted shoulder crease — zero primitive box slop!)
plus a faceted raw Black Opal crystal specimen resting on wet mossy jungle creek boulders
with shimmering shallow water, RGB creek caustics, backlit jungle ferns, and diagonal
volumetric canopy god-rays slicing through humid mist.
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
from mathutils import Euler, Vector


def _load_sibling(skill_id, rel_py):
    lib_root = Path(__file__).resolve().parents[2]
    path = lib_root / skill_id / rel_py
    spec = importlib.util.spec_from_file_location(skill_id.replace('.', '_'), path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _make_simple_mat(name, rgba, metallic=0.0, roughness=0.5, coat=0.0, bump_scale=0.0, bump_str=0.0):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    nodes, links = nt.nodes, nt.links
    bsdf = nodes.get('Principled BSDF')
    bsdf.inputs['Base Color'].default_value = (*rgba, 1.0)
    bsdf.inputs['Metallic'].default_value = metallic
    bsdf.inputs['Roughness'].default_value = roughness
    bsdf.inputs['Coat Weight'].default_value = coat
    if bump_scale > 0.0 and bump_str > 0.0:
        tc = nodes.new('ShaderNodeTexCoord')
        ns = nodes.new('ShaderNodeTexNoise')
        ns.inputs['Scale'].default_value = bump_scale
        ns.inputs['Detail'].default_value = 6.0
        bp = nodes.new('ShaderNodeBump')
        bp.inputs['Strength'].default_value = bump_str
        bp.inputs['Distance'].default_value = 0.008
        links.new(tc.outputs['Object'], ns.inputs['Vector'])
        links.new(ns.outputs['Fac'], bp.inputs['Height'])
        links.new(bp.outputs['Normal'], bsdf.inputs['Normal'])
    return mat


def _set_smooth(mesh):
    for poly in mesh.polygons:
        poly.use_smooth = True


def _build_automotive_speedform(scene):
    """Class-A C-infinity smooth watertight Catmull-Clark Sub-D automotive Speedform
    (zero piecewise slope seams -> liquid-smooth clearcoat automotive reflections!)."""
    bm = bmesh.new()
    nu, nv = 72, 48

    rings = []
    for iu in range(nu):
        t = iu / (nu - 1)
        s = (t - 0.5) * 2.0  # -1..+1
        x = s * 1.50

        # Smooth teardrop/automotive envelope (C-infinity everywhere on interior)
        env = math.sqrt(max(0.02, 1.0 - (s * 0.975) ** 2))
        haunch_f = 0.14 * math.exp(-((s + 0.48) / 0.28) ** 2)
        haunch_r = 0.17 * math.exp(-((s - 0.52) / 0.30) ** 2)
        half_w = (0.64 + haunch_f + haunch_r) * (env ** 0.68)

        # Flowing fastback roofline profile
        hood_h = 0.38 + 0.16 * math.exp(-((s + 0.48) / 0.35) ** 2)
        cabin_h = 0.48 * math.exp(-((s - 0.06) / 0.52) ** 2)
        tail_h = 0.15 * math.exp(-((s - 0.68) / 0.32) ** 2)
        top_z = (hood_h + cabin_h + tail_h) * (env ** 0.55)
        mid_z = 0.24 + 0.04 * (s ** 2)

        ring = []
        for iv in range(nv):
            ang = (iv / nv) * math.tau
            ca, sa = math.cos(ang), math.sin(ang)
            # C-infinity harmonic cross-section (NO piecewise sign/if-branch kinks!)
            # Smoothly flattens the belly and sculpts muscular automotive fenders & tumblehome crown
            up_blend = 0.5 * (1.0 + math.tanh(sa * 2.8))
            tumble = 1.0 - 0.24 * (up_blend ** 2) * (max(0.0, sa) ** 2) * math.exp(-((s - 0.06) / 0.60) ** 2)
            # Soft second-harmonic fender fullness
            y = (ca + 0.08 * math.sin(2.0 * ang) * up_blend) * half_w * tumble
            z = mid_z + up_blend * top_z * (0.5 + 0.5 * sa) - (1.0 - up_blend) * 0.10 * env * (0.5 - 0.5 * sa)
            ring.append(bm.verts.new((x, y, z)))
        rings.append(ring)

    for iu in range(nu - 1):
        r0, r1 = rings[iu], rings[iu + 1]
        for iv in range(nv):
            iv2 = (iv + 1) % nv
            bm.faces.new((r0[iv], r1[iv], r1[iv2], r0[iv2]))

    v_nose = bm.verts.new((-1.52, 0.0, 0.25))
    v_tail = bm.verts.new((1.52, 0.0, 0.30))
    for iv in range(nv):
        iv2 = (iv + 1) % nv
        bm.faces.new((v_nose, rings[0][iv2], rings[0][iv]))
        bm.faces.new((v_tail, rings[-1][iv], rings[-1][iv2]))

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new('AutomotiveSpeedformMesh')
    bm.to_mesh(mesh)
    bm.free()
    _set_smooth(mesh)

    obj = bpy.data.objects.new('AutomotiveSpeedform', mesh)
    scene.collection.objects.link(obj)
    obj.location = (0.0, 0.0, 0.12)
    obj.rotation_euler = (0.0, 0.0, math.radians(-16.0))
    sub = obj.modifiers.new('Subsurf', type='SUBSURF')
    sub.levels = 2
    sub.render_levels = 2
    return obj


def _build_opal_crystal_specimen(scene, opal_mat):
    """Faceted natural black-opal gemstone specimen perched on a foreground wet boulder."""
    bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=2, radius=0.22, location=(1.22, -0.78, 0.34))
    gem = bpy.context.active_object
    gem.name = 'RawOpalCrystal'
    rng = random.Random(101)
    for v in gem.data.vertices:
        v.co.x *= 1.18 + rng.uniform(-0.12, 0.12)
        v.co.y *= 0.88 + rng.uniform(-0.10, 0.10)
        v.co.z *= 1.25 + rng.uniform(-0.12, 0.12)
    gem.rotation_euler = (math.radians(16), math.radians(-22), math.radians(34))
    bev = gem.modifiers.new('Bevel', type='BEVEL')
    bev.width = 0.008
    bev.segments = 2
    gem.data.materials.append(opal_mat)
    return gem


def _build_jungle_creek_environment(scene, rock_mat, leaf_mat, seed=42):
    """Sculpted mossy creek bed, glossy reflective shallow water, displaced boulders, dark canyon cliffs,
    visible volumetric light-beam background trees, and backlit jungle ferns."""
    rng = random.Random(seed)

    # Undulating creek bed ground
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=40, y_subdivisions=40, size=20.0, location=(0.0, 2.0, -0.02))
    ground = bpy.context.active_object
    ground.name = 'JungleCreekBed'
    for v in ground.data.vertices:
        creek_dip = -0.14 * math.exp(-((v.co.y + 0.65) / 1.55) ** 2)
        h = creek_dip + 0.07 * math.sin(v.co.x * 1.3) * math.cos(v.co.y * 1.1)
        v.co.z += h
    bpy.ops.object.shade_smooth()
    ground.data.materials.append(rock_mat)

    # Shallow glossy reflective creek water sheet catching opal & dappled canopy reflections
    water_mat = bpy.data.materials.new('ShallowCreekWater')
    water_mat.use_nodes = True
    wnt = water_mat.node_tree
    wn, wl = wnt.nodes, wnt.links
    wbsdf = wn.get('Principled BSDF')
    wbsdf.inputs['Base Color'].default_value = (0.012, 0.028, 0.024, 1.0)
    wbsdf.inputs['Roughness'].default_value = 0.025
    wbsdf.inputs['IOR'].default_value = 1.333
    wbsdf.inputs['Coat Weight'].default_value = 0.90
    tc = wn.new('ShaderNodeTexCoord')
    ns = wn.new('ShaderNodeTexNoise')
    ns.inputs['Scale'].default_value = 9.0
    ns.inputs['Detail'].default_value = 5.0
    bp = wn.new('ShaderNodeBump')
    bp.inputs['Strength'].default_value = 0.045
    bp.inputs['Distance'].default_value = 0.012
    wl.new(tc.outputs['Object'], ns.inputs['Vector'])
    wl.new(ns.outputs['Fac'], bp.inputs['Height'])
    wl.new(bp.outputs['Normal'], wbsdf.inputs['Normal'])

    bpy.ops.mesh.primitive_plane_add(size=14.0, location=(0.0, -0.4, 0.03))
    water = bpy.context.active_object
    water.name = 'CreekWaterSurface'
    water.data.materials.append(water_mat)

    # Sculpted jagged mossy volcanic boulders (higher-frequency craggy relief — never smooth clay domes!)
    boulder_specs = [
        (0.0, 0.0, 0.00, 1.48, 0.88, 0.22),
        (1.22, -0.82, 0.06, 0.44, 0.36, 0.22),
        (-1.72, -0.78, 0.14, 0.62, 0.52, 0.32),
        (2.05, -0.25, 0.22, 0.72, 0.58, 0.38),
        (-2.35, 0.55, 0.34, 0.85, 0.72, 0.48),
        (0.45, -1.55, 0.04, 0.34, 0.28, 0.13),
        (-0.78, -1.48, 0.03, 0.38, 0.26, 0.12),
        (-2.85, 3.6, 1.05, 1.55, 1.20, 1.35),
        (3.05, 3.9, 1.15, 1.65, 1.25, 1.45),
    ]
    for i, (bx, by, bz, sx, sy, sz) in enumerate(boulder_specs):
        bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=4, radius=1.0, location=(bx, by, bz))
        rk = bpy.context.active_object
        rk.name = f'DioramaBoulder_{i}'
        for v in rk.data.vertices:
            p = v.co
            # Multi-octave craggy rock cleavage planes
            d1 = 0.18 * math.sin(p.x * 3.6 + i) * math.cos(p.y * 3.2 - i)
            d2 = 0.07 * math.sin(p.x * 9.1 + p.z * 7.3) * math.cos(p.y * 8.4)
            d3 = 0.03 * math.sin(p.x * 17.0 - p.y * 15.0 + p.z * 13.0)
            d = d1 + d2 + d3 + rng.uniform(-0.015, 0.015)
            v.co.x *= sx * (1.0 + d)
            v.co.y *= sy * (1.0 + d)
            v.co.z *= sz * (1.0 + d * 0.65)
        _set_smooth(rk.data)
        rk.data.materials.append(rock_mat)

    # Deep shadowed volcanic jungle canyon backdrop + vertical jungle tree silhouettes for volumetric sunbeams!
    cliff_mat = _make_simple_mat('ShadowedJungleCliff', (0.014, 0.022, 0.015), roughness=0.94, bump_scale=2.4, bump_str=0.50)
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=24, y_subdivisions=16, size=22.0, location=(0.0, 6.8, 3.2))
    cliff = bpy.context.active_object
    cliff.name = 'JungleCanyonBackdrop'
    cliff.rotation_euler = (math.radians(90.0), 0.0, 0.0)
    for v in cliff.data.vertices:
        v.co.z += 0.65 * math.sin(v.co.x * 0.9) * math.cos(v.co.y * 0.8)
    bpy.ops.object.shade_smooth()
    cliff.data.materials.append(cliff_mat)

    # Background jungle tree trunks catching misty rim light & carving vertical god-rays!
    bark_mat = _make_simple_mat('JungleBark', (0.032, 0.026, 0.019), roughness=0.88, bump_scale=12.0, bump_str=0.35)
    for idx, (tx, ty, tr, lean) in enumerate([(-2.8, 3.8, 0.24, 0.06), (-1.1, 4.6, 0.19, -0.04), (1.3, 4.4, 0.22, 0.05), (3.1, 3.9, 0.28, -0.07)]):
        bpy.ops.mesh.primitive_cylinder_add(vertices=16, radius=tr, depth=7.5, location=(tx, ty, 3.4))
        tr_obj = bpy.context.active_object
        tr_obj.name = f'JungleTrunk_{idx}'
        tr_obj.rotation_euler = (0.0, lean, 0.0)
        bpy.ops.object.shade_smooth()
        tr_obj.data.materials.append(bark_mat)

    # True botanical pinnate jungle ferns (curved arching rachis with 12 paired curved leaflets per frond!)
    bm = bmesh.new()
    fern_roots = [(-2.05, -1.10, 0.14), (2.20, -0.92, 0.20), (-2.35, 1.45, 0.42), (2.45, 1.65, 0.52), (-0.85, 2.55, 0.28)]
    for rx, ry, rz in fern_roots:
        for k in range(8):
            ang = k * (math.tau / 8.0) + rng.uniform(-0.22, 0.22)
            flen = rng.uniform(0.75, 1.35)
            lift = rng.uniform(0.35, 0.85)
            dx, dy = math.cos(ang), math.sin(ang)
            nx_v, ny_v = -dy, dx
            # 11 paired curved pinnae leaflets along arching frond curve
            n_pairs = 11
            for pi in range(1, n_pairs + 1):
                u = pi / (n_pairs + 1)
                arch_z = lift * math.sin(u * math.pi * 0.82)
                stem_p = Vector((rx + dx * flen * u, ry + dy * flen * u, rz + arch_z))
                pinna_len = (0.18 * flen) * math.sin(u * math.pi) ** 0.72
                pinna_w = 0.026 * flen * (0.4 + 0.6 * math.sin(u * math.pi))
                for side in (-1.0, 1.0):
                    # Sweep leaflet gently forward & downward at tip
                    lat = Vector((nx_v * side * 0.88 + dx * 0.38, ny_v * side * 0.88 + dy * 0.38, -0.18)).normalized()
                    fwd = Vector((dx, dy, 0.12)).normalized()
                    q0 = stem_p
                    q1 = stem_p + lat * (pinna_len * 0.48) + fwd * pinna_w
                    q2 = stem_p + lat * pinna_len + Vector((0, 0, -0.02))
                    q3 = stem_p + lat * (pinna_len * 0.48) - fwd * pinna_w
                    v0, v1, v2, v3 = bm.verts.new(q0), bm.verts.new(q1), bm.verts.new(q2), bm.verts.new(q3)
                    bm.faces.new((v0, v1, v2, v3))
    fmesh = bpy.data.meshes.new('JungleFernsMesh')
    bm.to_mesh(fmesh)
    bm.free()
    _set_smooth(fmesh)
    ferns = bpy.data.objects.new('JungleFerns', fmesh)
    scene.collection.objects.link(ferns)
    ferns.data.materials.append(leaf_mat)


def _setup_cameras(scene):
    # Cinematic 3/4 wide showcase camera showing speedform + opal specimen + wet creek + ferns + volumetric god-rays!
    cd = bpy.data.cameras.new('ShowcaseCam')
    cd.lens = 38.0
    cam = bpy.data.objects.new('ShowcaseCam', cd)
    scene.collection.objects.link(cam)
    cam.location = (-0.55, -3.55, 1.08)
    cam.rotation_euler = (Vector((0.08, 0.15, 0.62)) - cam.location).to_track_quat('-Z', 'Y').to_euler()

    # Tight 80mm macro camera locked onto the sculpted fender shoulder & lower mud-streak beltline!
    md = bpy.data.cameras.new('MacroCam')
    md.lens = 82.0
    mcam = bpy.data.objects.new('MacroCam', md)
    scene.collection.objects.link(mcam)
    mcam.location = (-0.25, -2.05, 0.82)
    mcam.rotation_euler = (Vector((-0.05, -0.35, 0.56)) - mcam.location).to_track_quat('-Z', 'Y').to_euler()
    return cam, mcam


def run_showcase(in_dir, out_dir):
    in_dir, out_dir = Path(in_dir), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    pfile = in_dir / 'params.json'
    params = json.loads(pfile.read_text()) if pfile.exists() else {}

    opal_mod = _load_sibling('blender.material.substrate_opal', 'impl/substrate_opal.py')
    lfx_mod = _load_sibling('blender.lightfx.canopy_volumetric_caustics', 'impl/canopy_lightfx.py')

    res_x = int(params.get('resolution_x', 240))
    res_y = int(params.get('resolution_y', 135))
    samples = int(params.get('samples', 16))
    seed = int(params.get('seed', 42))
    sun_az = float(params.get('sun_azimuth_deg', 132.0))

    def build_world(sun_azimuth):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        scene = bpy.context.scene
        lfx_p = dict(
            seed=seed,
            sun_elevation_deg=float(params.get('sun_elevation_deg', 34.0)),
            sun_azimuth_deg=sun_azimuth,
            sun_strength=float(params.get('sun_strength', 9.0)),
            fog_density=float(params.get('fog_density', 0.030)),
            fog_anisotropy=float(params.get('fog_anisotropy', 0.80)),
            caustic_strength=float(params.get('caustic_strength', 520.0)),
            canopy_density=float(params.get('canopy_density', 1.25)),
        )
        created = lfx_mod.setup_canopy_lightfx(scene, lfx_p, null_control=False)
        # Aim caustic projector specifically onto foreground creek boulders & shallow water (never painting rainbow bars on car top!)
        if created.get('caustic') is not None:
            ca = created['caustic']
            ca.data.spot_size = math.radians(46.0)
            ca.location = (0.85, -2.35, 1.65)
            ca.rotation_euler = (Vector((0.35, -1.25, 0.05)) - ca.location).to_track_quat('-Z', 'Y').to_euler()

        rock_mat = lfx_mod.build_wet_mossy_rock_material(wet_z=0.16, seed=seed)
        leaf_mat = lfx_mod.build_translucent_leaf_material()

        hero = _build_automotive_speedform(scene)
        _build_jungle_creek_environment(scene, rock_mat, leaf_mat, seed=seed)

        # Overhead soft canopy clearing fill (round disc -> natural organic sky reflection, never blocky rectangle!)
        rim_d = bpy.data.lights.new('CanopyClearingBounce', type='AREA')
        rim_d.shape = 'DISK'
        rim_d.size = 2.6
        rim_d.energy = 82.0
        rim_d.color = (0.94, 0.99, 0.90)
        rim_o = bpy.data.objects.new('CanopyClearingBounce', rim_d)
        scene.collection.objects.link(rim_o)
        rim_o.location = (1.55, -2.35, 2.75)
        rim_o.rotation_euler = (Vector((0.0, 0.0, 0.60)) - rim_o.location).to_track_quat('-Z', 'Y').to_euler()

        cam, mcam = _setup_cameras(scene)
        lfx_mod._configure_cycles(scene, res_x, res_y, samples, seed)
        scene.view_settings.exposure = float(params.get('exposure', 0.30))
        return scene, hero, cam, mcam

    base_opal_p = dict(
        seed=seed,
        flake_scale=float(params.get('flake_scale', 52.0)),
        parallax_depth=float(params.get('parallax_depth', 0.020)),
        coat_depth=float(params.get('coat_depth', 0.24)),
        coat_roughness=0.024,
        dust_amount=float(params.get('dust_amount', 0.48)),
        mud_streak_amount=float(params.get('mud_streak_amount', 0.86)),
        beltline_z=0.40,
    )

    scene, hero, cam, mcam = build_world(sun_az)
    mat_gem = opal_mod.build_substrate_opal_material('RawOpalGem', dict(base_opal_p, opal_mode='opal', flake_scale=64.0, dust_amount=0.0, mud_streak_amount=0.0))
    _build_opal_crystal_specimen(scene, mat_gem)
    scene.camera = cam

    # Shot 1: Rivian Forest-Teal Metallic Paint
    mat_paint = opal_mod.build_substrate_opal_material('RivianPaint', dict(base_opal_p, opal_mode='paint'))
    hero.data.materials.clear()
    hero.data.materials.append(mat_paint)
    scene.render.filepath = str(out_dir / '01_car_paint.png')
    bpy.ops.render.render(write_still=True)

    # Shot 2: Live Substrate Swap -> Clean Multi-Slab Black Opal
    mat_opal = opal_mod.build_substrate_opal_material('BlackOpalClean', dict(base_opal_p, opal_mode='opal', dust_amount=0.0, mud_streak_amount=0.0))
    hero.data.materials[0] = mat_opal
    scene.render.filepath = str(out_dir / '02_opal_clean.png')
    bpy.ops.render.render(write_still=True)

    # Shot 3: Live Substrate Top Layer -> Black Opal + Powdery Dust + Sharp Lower Mud Streaks
    mat_dust = opal_mod.build_substrate_opal_material('BlackOpalDust', dict(base_opal_p, opal_mode='opal_dust'))
    hero.data.materials[0] = mat_dust
    scene.render.filepath = str(out_dir / '03_opal_dust.png')
    bpy.ops.render.render(write_still=True)

    # Shot 5: Native 82mm Macro Close-Up showing dense Black Opal shards + C1 dust/mud transition
    scene.camera = mcam
    scene.render.filepath = str(out_dir / '05_hero_macro_crop.png')
    bpy.ops.render.render(write_still=True)

    # Shot 4: +90 deg Sun-Azimuth Relight on Opal+Dust proving real 3D physical light transport
    scene_r, hero_r, cam_r, _ = build_world(sun_az + 90.0)
    mat_gem_r = opal_mod.build_substrate_opal_material('RawOpalGemR', dict(base_opal_p, opal_mode='opal', flake_scale=64.0, dust_amount=0.0, mud_streak_amount=0.0))
    _build_opal_crystal_specimen(scene_r, mat_gem_r)
    scene_r.camera = cam_r
    mat_dust_r = opal_mod.build_substrate_opal_material('BlackOpalDustRelight', dict(base_opal_p, opal_mode='opal_dust'))
    hero_r.data.materials.clear()
    hero_r.data.materials.append(mat_dust_r)
    scene_r.render.filepath = str(out_dir / '04_relight_90deg.png')
    bpy.ops.render.render(write_still=True)

    # Export real-time Godot 4.7 + Three.js parity shaders & showcase manifest
    (out_dir / 'substrate_opal.gdshader').write_text(opal_mod.GODOT_OPAL_SHADER)
    (out_dir / 'substrate_opal_threejs.glsl').write_text(opal_mod.THREEJS_OPAL_GLSL)
    manifest = dict(
        skill='blender.lookdev.electric_dreams_opal_showcase',
        version='1.0.0',
        composed_from=['blender.material.substrate_opal', 'blender.lightfx.canopy_volumetric_caustics'],
        seed=seed,
        resolution=[res_x, res_y],
        samples=samples,
        shots=[
            '01_car_paint.png',
            '02_opal_clean.png',
            '03_opal_dust.png',
            '04_relight_90deg.png',
            '05_hero_macro_crop.png',
        ],
        exports=['substrate_opal.gdshader', 'substrate_opal_threejs.glsl'],
    )
    (out_dir / 'manifest.json').write_text(json.dumps(manifest, sort_keys=True, indent=2) + '\n')


if __name__ == '__main__':
    if '--' in sys.argv:
        args = sys.argv[sys.argv.index('--') + 1:]
        run_showcase(args[0], args[1])

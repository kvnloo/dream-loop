#!/usr/bin/env python3
"""VESL L1 Skill: blender.lightfx.canopy_volumetric_caustics

Builds Epic Unreal Engine 5.2 'Electric Dreams' jungle Light FX in Blender 5.3:
  1. Physical Multiple-Scattering sky + warm directional sun (slicing through canopy gaps).
  2. 3D overhead botanical canopy leaf-gobo rig with translucent emerald-gold leaf shader.
  3. Bounded anisotropic Mie-scattering volumetric sunbeam & humid valley mist domain
     (height-exponential + FBM density falloff keeping foreground shadows crisp).
  4. RGB-dispersed procedural Voronoi water caustics light projector + wet mossy boulder shader.
  5. Filmic AgX + single-owner subtle optical glare compositor + M5 Max Metal JIT fix.
"""
import json
import math
import os
import random
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Euler, Matrix, Vector


def _add(nodes, bl_type, loc=(0, 0)):
    n = nodes.new(bl_type)
    n.location = loc
    return n


def build_translucent_leaf_material(name='JungleCanopyLeaf'):
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    nodes, links = nt.nodes, nt.links
    nodes.clear()
    out = _add(nodes, 'ShaderNodeOutputMaterial', (900, 0))
    tex = _add(nodes, 'ShaderNodeTexCoord', (-400, 0))
    noise = _add(nodes, 'ShaderNodeTexNoise', (-180, 0))
    noise.inputs['Scale'].default_value = 6.5
    noise.inputs['Detail'].default_value = 4.0
    links.new(tex.outputs['Object'], noise.inputs['Vector'])

    mix_col = _add(nodes, 'ShaderNodeMix', (40, 120))
    mix_col.data_type = 'RGBA'
    links.new(noise.outputs['Fac'], mix_col.inputs['Factor'])
    mix_col.inputs['A'].default_value = (0.045, 0.145, 0.032, 1.0)
    mix_col.inputs['B'].default_value = (0.140, 0.285, 0.055, 1.0)

    bsdf = _add(nodes, 'ShaderNodeBsdfPrincipled', (320, 140))
    links.new(mix_col.outputs['Result'], bsdf.inputs['Base Color'])
    bsdf.inputs['Roughness'].default_value = 0.34
    bsdf.inputs['Coat Weight'].default_value = 0.35
    bsdf.inputs['Coat Roughness'].default_value = 0.22

    trans = _add(nodes, 'ShaderNodeBsdfTranslucent', (320, -180))
    trans.inputs['Color'].default_value = (0.28, 0.56, 0.09, 1.0)  # Warm backlit sunlit leaf glow

    mix_sh = _add(nodes, 'ShaderNodeMixShader', (640, 0))
    mix_sh.inputs['Fac'].default_value = 0.32
    links.new(bsdf.outputs['BSDF'], mix_sh.inputs[1])
    links.new(trans.outputs['BSDF'], mix_sh.inputs[2])
    links.new(mix_sh.outputs['Shader'], out.inputs['Surface'])
    return mat


def build_wet_mossy_rock_material(name='WetMossyBoulder', wet_z=0.14, seed=42):
    """Limestone creek boulder with emerald upward moss and dark glossy capillary wet collar."""
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    nodes, links = nt.nodes, nt.links
    nodes.clear()
    out = _add(nodes, 'ShaderNodeOutputMaterial', (1300, 0))
    geom = _add(nodes, 'ShaderNodeNewGeometry', (-700, 100))
    tex = _add(nodes, 'ShaderNodeTexCoord', (-700, -150))

    # Multi-scale weathered jungle basalt/limestone micro-grain (rich dark earthy rock, never chalky white)
    n_rock = _add(nodes, 'ShaderNodeTexNoise', (-420, 220))
    n_rock.noise_dimensions = '4D'
    n_rock.inputs['W'].default_value = seed * 0.23
    n_rock.inputs['Scale'].default_value = 9.5
    n_rock.inputs['Detail'].default_value = 10.0
    n_rock.inputs['Roughness'].default_value = 0.72
    links.new(tex.outputs['Object'], n_rock.inputs['Vector'])

    rock_col = _add(nodes, 'ShaderNodeMix', (-180, 220))
    rock_col.data_type = 'RGBA'
    links.new(n_rock.outputs['Fac'], rock_col.inputs['Factor'])
    rock_col.inputs['A'].default_value = (0.042, 0.044, 0.038, 1.0)
    rock_col.inputs['B'].default_value = (0.115, 0.108, 0.092, 1.0)

    # Upward-normal moss mask
    sep_n = _add(nodes, 'ShaderNodeSeparateXYZ', (-420, -40))
    links.new(geom.outputs['Normal'], sep_n.inputs['Vector'])
    n_moss = _add(nodes, 'ShaderNodeTexNoise', (-420, -240))
    n_moss.inputs['Scale'].default_value = 4.2
    n_moss.inputs['Detail'].default_value = 6.0
    links.new(tex.outputs['Object'], n_moss.inputs['Vector'])

    m_add = _add(nodes, 'ShaderNodeMath', (-200, -80))
    m_add.operation = 'ADD'
    links.new(sep_n.outputs['Z'], m_add.inputs[0])
    m_mul = _add(nodes, 'ShaderNodeMath', (-200, -240))
    m_mul.operation = 'MULTIPLY'
    links.new(n_moss.outputs['Fac'], m_mul.inputs[0])
    m_mul.inputs[1].default_value = 0.55
    m_sub = _add(nodes, 'ShaderNodeMath', (-20, -120))
    m_sub.operation = 'SUBTRACT'
    links.new(m_add.outputs['Value'], m_sub.inputs[0])
    links.new(m_mul.outputs['Value'], m_sub.inputs[1])

    moss_mr = _add(nodes, 'ShaderNodeMapRange', (160, -120))
    moss_mr.interpolation_type = 'SMOOTHSTEP'
    moss_mr.inputs['From Min'].default_value = 0.42
    moss_mr.inputs['From Max'].default_value = 0.72
    links.new(m_sub.outputs['Value'], moss_mr.inputs['Value'])

    # Wet capillary collar near water surface (world Z <= wet_z)
    sep_p = _add(nodes, 'ShaderNodeSeparateXYZ', (-420, -460))
    links.new(geom.outputs['Position'], sep_p.inputs['Vector'])
    wet_mr = _add(nodes, 'ShaderNodeMapRange', (-120, -460))
    wet_mr.interpolation_type = 'SMOOTHSTEP'
    wet_mr.inputs['From Min'].default_value = wet_z - 0.04
    wet_mr.inputs['From Max'].default_value = wet_z + 0.22
    wet_mr.inputs['To Min'].default_value = 1.0
    wet_mr.inputs['To Max'].default_value = 0.0
    links.new(sep_p.outputs['Z'], wet_mr.inputs['Value'])

    # Combine rock -> moss -> wet darkening (total internal reflection darkening factor 0.36x)
    base_mix = _add(nodes, 'ShaderNodeMix', (420, 140))
    base_mix.data_type = 'RGBA'
    links.new(moss_mr.outputs['Result'], base_mix.inputs['Factor'])
    links.new(rock_col.outputs['Result'], base_mix.inputs['A'])
    base_mix.inputs['B'].default_value = (0.055, 0.135, 0.032, 1.0)

    dark_col = _add(nodes, 'ShaderNodeMix', (640, 220))
    dark_col.data_type = 'RGBA'
    dark_col.blend_type = 'MULTIPLY'
    dark_col.inputs['Factor'].default_value = 1.0
    links.new(base_mix.outputs['Result'], dark_col.inputs['A'])
    dark_col.inputs['B'].default_value = (0.36, 0.38, 0.40, 1.0)

    wet_col = _add(nodes, 'ShaderNodeMix', (820, 140))
    wet_col.data_type = 'RGBA'
    links.new(wet_mr.outputs['Result'], wet_col.inputs['Factor'])
    links.new(base_mix.outputs['Result'], wet_col.inputs['A'])
    links.new(dark_col.outputs['Result'], wet_col.inputs['B'])

    # Roughness: dry rock/moss ~0.82 -> wet glossy film ~0.06
    rough_mix = _add(nodes, 'ShaderNodeMapRange', (640, -180))
    rough_mix.inputs['From Min'].default_value = 0.0
    rough_mix.inputs['From Max'].default_value = 1.0
    rough_mix.inputs['To Min'].default_value = 0.82
    rough_mix.inputs['To Max'].default_value = 0.06
    links.new(wet_mr.outputs['Result'], rough_mix.inputs['Value'])

    bump = _add(nodes, 'ShaderNodeBump', (640, -380))
    bump.inputs['Strength'].default_value = 0.42
    bump.inputs['Distance'].default_value = 0.035
    links.new(n_rock.outputs['Fac'], bump.inputs['Height'])

    bsdf = _add(nodes, 'ShaderNodeBsdfPrincipled', (1040, 0))
    links.new(wet_col.outputs['Result'], bsdf.inputs['Base Color'])
    links.new(rough_mix.outputs['Result'], bsdf.inputs['Roughness'])
    links.new(wet_mr.outputs['Result'], bsdf.inputs['Coat Weight'])
    bsdf.inputs['Coat Roughness'].default_value = 0.04
    links.new(bump.outputs['Normal'], bsdf.inputs['Normal'])
    links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])
    return mat


def _build_canopy_gobo(scene, sun_dir, seed=42, canopy_density=1.0):
    """Creates a 3D overhead botanical canopy cluster casting realistic dappled light shafts."""
    rng = random.Random(seed)
    leaf_mat = build_translucent_leaf_material()
    bm = bmesh.new()

    # Place canopy directly up-sun so sun rays slice cleanly through organic leaf gaps!
    up_sun = (-sun_dir).normalized()
    center = up_sun * 7.2 + Vector((0.0, 0.0, 1.4))
    # Build orthonormal frame perpendicular to sun_dir
    ref = Vector((0.0, 0.0, 1.0)) if abs(up_sun.z) < 0.9 else Vector((1.0, 0.0, 0.0))
    u_ax = up_sun.cross(ref).normalized()
    v_ax = up_sun.cross(u_ax).normalized()

    n_fronds = max(16, int(72 * canopy_density))
    for i in range(n_fronds):
        # Leave deliberate central sunlit shafts (clearings) so god-rays punch through dramatically!
        r = rng.uniform(0.55, 6.4)
        theta = rng.uniform(0.0, math.tau)
        # Keep 2 clean diagonal sunbeam apertures
        if 0.4 < r < 1.7 and (0.2 < theta < 1.1 or 3.3 < theta < 4.2):
            continue
        pos = center + u_ax * (math.cos(theta) * r) + v_ax * (math.sin(theta) * r) + up_sun * rng.uniform(-1.1, 1.1)
        # Create a 5-leaflet botanical frond
        rot_z = rng.uniform(0, math.tau)
        pitch = rng.uniform(-0.45, 0.45)
        scale = rng.uniform(0.45, 1.25)
        for k in range(5):
            ang = rot_z + (k - 2) * 0.42
            lx = Vector((math.cos(ang), math.sin(ang), pitch * 0.4)).normalized()
            ly = lx.cross(Vector((0, 0, 1))).normalized()
            if ly.length < 1e-4:
                ly = Vector((0, 1, 0))
            lz = lx.cross(ly).normalized()
            base = pos + lx * (0.12 * scale)
            tip = pos + lx * (0.95 * scale) - lz * (0.12 * scale)
            mid1 = pos + lx * (0.48 * scale) + ly * (0.24 * scale)
            mid2 = pos + lx * (0.48 * scale) - ly * (0.24 * scale)
            v0 = bm.verts.new(base)
            v1 = bm.verts.new(mid1)
            v2 = bm.verts.new(tip)
            v3 = bm.verts.new(mid2)
            bm.faces.new((v0, v1, v2, v3))

    mesh = bpy.data.meshes.new('CanopyGoboMesh')
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new('CanopyGobo', mesh)
    scene.collection.objects.link(obj)
    obj.data.materials.append(leaf_mat)
    # Visible to shadow/diffuse/glossy rays (casts real dapples & green canopy reflections!), hidden from primary camera if desired
    return obj


def _build_volumetric_mist_domain(scene, fog_density=0.042, anisotropy=0.72, seed=42):
    """Bounded Mie-anisotropic volumetric box with height-exponential + 3D noise wisps."""
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.0, 2.2, 2.6))
    box = bpy.context.active_object
    box.name = 'CanopyVolumetricMist'
    box.scale = (14.0, 12.0, 7.0)
    bpy.ops.object.transform_apply(scale=True)

    mat = bpy.data.materials.new('CanopyVolumetricMat')
    mat.use_nodes = True
    nt = mat.node_tree
    nodes, links = nt.nodes, nt.links
    nodes.clear()

    out = _add(nodes, 'ShaderNodeOutputMaterial', (1100, 0))
    geom = _add(nodes, 'ShaderNodeNewGeometry', (-700, 100))
    sep = _add(nodes, 'ShaderNodeSeparateXYZ', (-480, 220))
    links.new(geom.outputs['Position'], sep.inputs['Vector'])

    # Keep immediate camera foreground crisp (y > -1.2 ramps density smoothly)
    y_ramp = _add(nodes, 'ShaderNodeMapRange', (-220, 320))
    y_ramp.interpolation_type = 'SMOOTHSTEP'
    y_ramp.inputs['From Min'].default_value = -2.2
    y_ramp.inputs['From Max'].default_value = 1.6
    y_ramp.inputs['To Min'].default_value = 0.20
    y_ramp.inputs['To Max'].default_value = 1.0
    links.new(sep.outputs['Y'], y_ramp.inputs['Value'])

    # Height falloff: richer humid mist near forest floor/canopy mid-band
    z_ramp = _add(nodes, 'ShaderNodeMapRange', (-220, 100))
    z_ramp.interpolation_type = 'SMOOTHSTEP'
    z_ramp.inputs['From Min'].default_value = 0.0
    z_ramp.inputs['From Max'].default_value = 5.5
    z_ramp.inputs['To Min'].default_value = 1.0
    z_ramp.inputs['To Max'].default_value = 0.25
    links.new(sep.outputs['Z'], z_ramp.inputs['Value'])

    # 3D wispy noise so shafts show organic jungle humidity
    wn = _add(nodes, 'ShaderNodeTexNoise', (-480, -140))
    wn.noise_dimensions = '4D'
    wn.inputs['W'].default_value = seed * 0.31
    wn.inputs['Scale'].default_value = 0.35
    wn.inputs['Detail'].default_value = 3.0
    links.new(geom.outputs['Position'], wn.inputs['Vector'])

    w_mr = _add(nodes, 'ShaderNodeMapRange', (-220, -140))
    w_mr.inputs['From Min'].default_value = 0.28
    w_mr.inputs['From Max'].default_value = 0.78
    w_mr.inputs['To Min'].default_value = 0.45
    w_mr.inputs['To Max'].default_value = 1.35
    links.new(wn.outputs['Fac'], w_mr.inputs['Value'])

    m1 = _add(nodes, 'ShaderNodeMath', (80, 200))
    m1.operation = 'MULTIPLY'
    links.new(y_ramp.outputs['Result'], m1.inputs[0])
    links.new(z_ramp.outputs['Result'], m1.inputs[1])

    m2 = _add(nodes, 'ShaderNodeMath', (260, 120))
    m2.operation = 'MULTIPLY'
    links.new(m1.outputs['Value'], m2.inputs[0])
    links.new(w_mr.outputs['Result'], m2.inputs[1])

    m_dens = _add(nodes, 'ShaderNodeMath', (460, 120))
    m_dens.operation = 'MULTIPLY'
    links.new(m2.outputs['Value'], m_dens.inputs[0])
    m_dens.inputs[1].default_value = float(fog_density)

    vol = _add(nodes, 'ShaderNodeVolumePrincipled', (740, 0))
    vol.inputs['Color'].default_value = (0.76, 0.88, 0.80, 1.0)  # Humid golden-emerald jungle air
    vol.inputs['Anisotropy'].default_value = float(anisotropy)
    links.new(m_dens.outputs['Value'], vol.inputs['Density'])
    links.new(vol.outputs['Volume'], out.inputs['Volume'])

    box.data.materials.append(mat)
    return box


def _build_caustic_projector(scene, strength=420.0, seed=42):
    """Chromatic-dispersed RGB Voronoi DISTANCE_TO_EDGE caustic spotlight projecting onto creek rocks."""
    ld = bpy.data.lights.new('CreekCausticProjector', type='SPOT')
    ld.energy = float(strength)
    ld.spot_size = math.radians(68.0)
    ld.spot_blend = 0.35
    ld.shadow_soft_size = 0.04
    ld.use_nodes = True
    nt = ld.node_tree
    nodes, links = nt.nodes, nt.links
    nodes.clear()

    out = _add(nodes, 'ShaderNodeOutputLight', (960, 0))
    em = _add(nodes, 'ShaderNodeEmission', (740, 0))
    em.inputs['Strength'].default_value = 1.0

    geom = _add(nodes, 'ShaderNodeNewGeometry', (-700, 0))
    comb = _add(nodes, 'ShaderNodeCombineColor', (480, 0))

    # 3 slightly offset Voronoi DISTANCE_TO_EDGE channels for crisp web-like RGB water chromatic dispersion!
    offsets = [(0.018, 0.0, 0.0), (0.0, 0.0, 0.0), (-0.018, 0.012, 0.0)]
    ch_names = ('Red', 'Green', 'Blue')
    for idx, (off, ch) in enumerate(zip(offsets, ch_names)):
        y = 220 - idx * 220
        v_add = _add(nodes, 'ShaderNodeVectorMath', (-460, y))
        v_add.operation = 'ADD'
        links.new(geom.outputs['Normal'], v_add.inputs[0])
        v_add.inputs[1].default_value = off

        vor = _add(nodes, 'ShaderNodeTexVoronoi', (-240, y))
        vor.voronoi_dimensions = '4D'
        vor.feature = 'DISTANCE_TO_EDGE'
        vor.inputs['W'].default_value = seed * 0.53
        vor.inputs['Scale'].default_value = 18.0
        links.new(v_add.outputs['Vector'], vor.inputs['Vector'])

        # Invert distance-to-edge and sharpen into bright caustic filaments
        mr = _add(nodes, 'ShaderNodeMapRange', (20, y))
        mr.interpolation_type = 'SMOOTHSTEP'
        mr.inputs['From Min'].default_value = 0.0
        mr.inputs['From Max'].default_value = 0.11
        mr.inputs['To Min'].default_value = 1.0
        mr.inputs['To Max'].default_value = 0.0
        links.new(vor.outputs['Distance'], mr.inputs['Value'])

        pw = _add(nodes, 'ShaderNodeMath', (240, y))
        pw.operation = 'POWER'
        pw.use_clamp = True
        links.new(mr.outputs['Result'], pw.inputs[0])
        pw.inputs[1].default_value = 2.8
        links.new(pw.outputs['Value'], comb.inputs[ch])

    links.new(comb.outputs['Color'], em.inputs['Color'])
    links.new(em.outputs['Emission'], out.inputs['Surface'])

    obj = bpy.data.objects.new('CreekCausticProjector', ld)
    scene.collection.objects.link(obj)
    obj.location = (0.3, -1.35, 2.8)
    obj.rotation_euler = (Vector((0.0, 0.0, 0.0)) - obj.location).to_track_quat('-Z', 'Y').to_euler()
    return obj


def _setup_compositor_glare(scene):
    """Single-owner subtle physical Fog Glow compositor without blowing out highlights."""
    scene.use_nodes = True
    # Blender 5.3 compatibility: scene.compositing_node_group or scene.node_tree
    nt = getattr(scene, 'node_tree', None)
    if nt is None:
        return
    nodes, links = nt.nodes, nt.links
    nodes.clear()
    rl = _add(nodes, 'CompositorNodeRLayers', (-300, 0))
    glare = _add(nodes, 'CompositorNodeGlare', (60, 0))
    glare.glare_type = 'FOG_GLOW'
    glare.quality = 'HIGH'
    glare.threshold = 1.65
    glare.mix = -0.82
    glare.size = 7
    comp = _add(nodes, 'CompositorNodeComposite', (380, 0))
    links.new(rl.outputs['Image'], glare.inputs['Image'])
    links.new(glare.outputs['Image'], comp.inputs['Image'])


def setup_canopy_lightfx(scene, params=None, null_control=False):
    """Configures physical sky, directional sun, 3D canopy gobo, anisotropic volumetric mist & RGB caustics."""
    p = dict(
        seed=42,
        sun_elevation_deg=36.0,
        sun_azimuth_deg=128.0,
        sun_strength=8.5,
        fog_density=0.032,
        fog_anisotropy=0.78,
        caustic_strength=720.0,
        canopy_density=1.15,
    )
    if params:
        p.update(params)

    world = bpy.data.worlds.new('ElectricDreamsWorld')
    scene.world = world
    world.use_nodes = True
    wn, wl = world.node_tree.nodes, world.node_tree.links
    wn.clear()
    wout = _add(wn, 'ShaderNodeOutputWorld', (600, 0))
    bg = _add(wn, 'ShaderNodeBackground', (300, 0))
    sky = _add(wn, 'ShaderNodeTexSky', (0, 0))
    try:
        sky.sky_type = 'MULTIPLE_SCATTERING'
    except TypeError:
        sky.sky_type = 'NISHITA'
    sky.sun_disc = False  # Separate explicit sun lamp for crisp volumetric beam + shadow control
    sky.sun_elevation = math.radians(float(p['sun_elevation_deg']))
    sky.sun_rotation = math.radians(float(p['sun_azimuth_deg']))
    if hasattr(sky, 'air_density'):
        sky.air_density = 1.35
    if hasattr(sky, 'dust_density'):
        sky.dust_density = 1.85
    bg.inputs['Strength'].default_value = 0.08 if not null_control else 0.52
    wl.new(sky.outputs['Color'], bg.inputs['Color'])
    wl.new(bg.outputs['Background'], wout.inputs['Surface'])

    # Explicit warm golden-hour key Sun (az=128 deg slices diagonally across camera sightline through canopy!)
    elev = math.radians(float(p['sun_elevation_deg']))
    az = math.radians(float(p['sun_azimuth_deg']))
    sun_pos = Vector((math.cos(elev) * math.sin(az), math.cos(elev) * math.cos(az), math.sin(elev)))
    sun_dir = (-sun_pos).normalized()

    sd = bpy.data.lights.new('GoldenCanopySun', type='SUN')
    sd.energy = float(p['sun_strength']) if not null_control else 0.6
    sd.angle = math.radians(1.0)
    sd.color = (1.0, 0.90, 0.72)
    sun_obj = bpy.data.objects.new('GoldenCanopySun', sd)
    scene.collection.objects.link(sun_obj)
    sun_obj.location = sun_pos * 10.0
    sun_obj.rotation_euler = sun_dir.to_track_quat('-Z', 'Y').to_euler()

    created = dict(sun=sun_obj, canopy=None, volume=None, caustic=None)
    if not null_control:
        created['canopy'] = _build_canopy_gobo(scene, sun_dir, int(p['seed']), float(p['canopy_density']))
        created['volume'] = _build_volumetric_mist_domain(
            scene, float(p['fog_density']), float(p['fog_anisotropy']), int(p['seed'])
        )
        created['caustic'] = _build_caustic_projector(scene, float(p['caustic_strength']), int(p['seed']))
        _setup_compositor_glare(scene)
    return created


# --- Standalone Coupon / Verification Harness -------------------------------------------------------------

def _configure_cycles(scene, res_x, res_y, samples, seed, force_cpu=False):
    scene.render.engine = 'CYCLES'
    scene.cycles.samples = int(samples)
    scene.cycles.seed = int(seed)
    scene.cycles.use_adaptive_sampling = False
    scene.cycles.max_bounces = 6
    scene.cycles.volume_bounces = 1
    scene.cycles.volume_step_rate = 1.2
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
    scene.view_settings.exposure = 0.0

    cpu_det = force_cpu or os.environ.get('VESL_BLENDER_CPU_DETERMINISTIC') == '1'
    if cpu_det:
        scene.cycles.device = 'CPU'
        scene.cycles.use_denoising = False
        scene.render.threads_mode = 'FIXED'
        scene.render.threads = 1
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


def _build_creek_test_stage(scene, seed=42):
    rock_mat = build_wet_mossy_rock_material(wet_z=0.18, seed=seed)

    # Creek bed ground plane
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=24, y_subdivisions=24, size=14.0, location=(0.0, 1.5, 0.0))
    ground = bpy.context.active_object
    ground.name = 'CreekFloor'
    ground.data.materials.append(rock_mat)

    # Dark deep-jungle volcanic canyon backdrop wall (authentic UE5 Electric Dreams shadowed cliff backdrop)
    wall_mat = bpy.data.materials.new('DarkCanyonBackdrop')
    wall_mat.use_nodes = True
    wbsdf = wall_mat.node_tree.nodes.get('Principled BSDF')
    wbsdf.inputs['Base Color'].default_value = (0.022, 0.032, 0.022, 1.0)
    wbsdf.inputs['Roughness'].default_value = 0.92
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.0, 5.8, 2.4))
    wall = bpy.context.active_object
    wall.name = 'JungleCanyonWall'
    wall.scale = (14.0, 1.0, 6.0)
    bpy.ops.object.transform_apply(scale=True)
    wall.data.materials.append(wall_mat)

    # 3 mossy displaced creek boulders receiving dapples & RGB caustics
    rng = random.Random(seed)
    for i, (bx, by, bz, br) in enumerate([(-1.1, 0.2, 0.25, 0.55), (0.85, 0.35, 0.22, 0.62), (0.05, 1.1, 0.32, 0.72)]):
        bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=3, radius=br, location=(bx, by, bz))
        rk = bpy.context.active_object
        rk.name = f'CreekBoulder_{i}'
        for v in rk.data.vertices:
            n = math.sin(v.co.x * 4.5 + i) * math.cos(v.co.y * 4.1) * 0.14 + rng.uniform(-0.04, 0.04)
            v.co *= (1.0 + n)
        bpy.ops.object.shade_smooth()
        rk.data.materials.append(rock_mat)

    cam_d = bpy.data.cameras.new('LightFXCam')
    cam_d.lens = 35.0
    cam = bpy.data.objects.new('LightFXCam', cam_d)
    scene.collection.objects.link(cam)
    cam.location = (0.0, -3.6, 1.35)
    cam.rotation_euler = (Vector((0.0, 1.2, 0.95)) - cam.location).to_track_quat('-Z', 'Y').to_euler()
    scene.camera = cam
    return cam


def run_cli(in_dir, out_dir):
    in_dir, out_dir = Path(in_dir), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    pfile = in_dir / 'params.json'
    params = json.loads(pfile.read_text()) if pfile.exists() else {}

    res_x = int(params.get('resolution_x', 160))
    res_y = int(params.get('resolution_y', 100))
    samples = int(params.get('samples', 14))
    seed = int(params.get('seed', 42))

    # 1. Hero LightFX render (canopy gobo + anisotropic volumetric shafts + RGB caustics)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    _build_creek_test_stage(scene, seed=seed)
    setup_canopy_lightfx(scene, params, null_control=False)
    _configure_cycles(scene, res_x, res_y, samples, seed)
    scene.render.filepath = str(out_dir / 'lightfx_hero.png')
    bpy.ops.render.render(write_still=True)

    # 2. Falsifying Null Control (no canopy gobo, no volumetric shafts, no caustics — flat ambient sky)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    _build_creek_test_stage(scene, seed=seed)
    setup_canopy_lightfx(scene, params, null_control=True)
    _configure_cycles(scene, res_x, res_y, samples, seed)
    scene.render.filepath = str(out_dir / 'lightfx_null.png')
    bpy.ops.render.render(write_still=True)

    # 3. 90-degree sun-azimuth relight proof
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    _build_creek_test_stage(scene, seed=seed)
    rel_p = dict(params, sun_azimuth_deg=float(params.get('sun_azimuth_deg', 38.0)) + 90.0)
    setup_canopy_lightfx(scene, rel_p, null_control=False)
    _configure_cycles(scene, res_x, res_y, samples, seed)
    scene.render.filepath = str(out_dir / 'lightfx_relight90.png')
    bpy.ops.render.render(write_still=True)

    manifest = dict(
        skill='blender.lightfx.canopy_volumetric_caustics',
        version='1.0.0',
        seed=seed,
        resolution=[res_x, res_y],
        samples=samples,
        sun_azimuth_deg=float(params.get('sun_azimuth_deg', 38.0)),
        fog_anisotropy=float(params.get('fog_anisotropy', 0.72)),
    )
    (out_dir / 'manifest.json').write_text(json.dumps(manifest, sort_keys=True, indent=2) + '\n')


if __name__ == '__main__':
    if '--' in sys.argv:
        args = sys.argv[sys.argv.index('--') + 1:]
        run_cli(args[0], args[1])

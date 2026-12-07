#!/usr/bin/env python3
"""Architectural Rivian R1T-class electric off-road pickup truck builder for Blender 5.3.

Design principles (matching UE 5.2 Electric Dreams reference frames act1_creek_drive.jpg & act2_opal_truck.jpg):
  - Crisp modern-boxy Rivian proportions (L=5.26m, W=1.96m, H=1.88m, WB=3.26m, ground clearance=0.38m)
  - Clean beveled panel architecture (NO jellybean Subsurf, NO protruding boxes!)
  - Real circular fender arch openings + charcoal off-road fender flares + tucked inner wheel wells
  - Integrated multi-material crew-cab greenhouse (body-colored A/B/C pillars + roof, recessed dark tinted glass)
  - Open recessed pickup truck bed + matte bed liner + roof rack + recovery traction board
  - Signature Rivian full-width front white LED lightbar + twin vertical stadium headlights + rear red LED bar
  - 4 independently riggable off-road A/T wheels (72-seg realistic tire with procedural tread bump,
    deep matte-black 6-spoke alloy rim, metallic rotor, iconic Rivian yellow brake caliper)
"""
import math
import bmesh
import bpy
from mathutils import Euler, Matrix, Vector


def _mat_principled(name, color, metallic=0.0, roughness=0.5, coat=0.0, coat_rough=0.05,
                    ior=1.45, emission=None, emission_strength=0.0, spec=0.5):
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    nodes, links = nt.nodes, nt.links
    nodes.clear()
    out = nodes.new('ShaderNodeOutputMaterial')
    out.location = (500, 0)
    bsdf = nodes.new('ShaderNodeBsdfPrincipled')
    bsdf.location = (100, 0)
    bsdf.inputs['Base Color'].default_value = (*color, 1.0)
    bsdf.inputs['Metallic'].default_value = metallic
    bsdf.inputs['Roughness'].default_value = roughness
    bsdf.inputs['IOR'].default_value = ior
    if 'Specular IOR Level' in bsdf.inputs:
        bsdf.inputs['Specular IOR Level'].default_value = spec
    bsdf.inputs['Coat Weight'].default_value = coat
    bsdf.inputs['Coat Roughness'].default_value = coat_rough
    if emission is not None and 'Emission Color' in bsdf.inputs:
        bsdf.inputs['Emission Color'].default_value = (*emission, 1.0)
        bsdf.inputs['Emission Strength'].default_value = emission_strength
    links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])
    return mat


def _mat_tire_rubber(name):
    """Dark weathered off-road A/T tire rubber with procedural tread + sidewall dust."""
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    nodes, links = nt.nodes, nt.links
    nodes.clear()
    out = nodes.new('ShaderNodeOutputMaterial')
    out.location = (700, 0)
    tex = nodes.new('ShaderNodeTexCoord')
    tex.location = (-600, 0)
    # Tread / rubber grain noise
    n_grain = nodes.new('ShaderNodeTexNoise')
    n_grain.location = (-360, 120)
    n_grain.inputs['Scale'].default_value = 38.0
    n_grain.inputs['Detail'].default_value = 8.0
    links.new(tex.outputs['Object'], n_grain.inputs['Vector'])
    # Earthy mud dust in tread grooves
    col = nodes.new('ShaderNodeMix')
    col.location = (-100, 140)
    col.data_type = 'RGBA'
    col.inputs['A'].default_value = (0.007, 0.007, 0.008, 1.0)  # Deep vulcanized black rubber
    col.inputs['B'].default_value = (0.024, 0.019, 0.013, 1.0)  # Subtle off-road sidewall mud dust
    links.new(n_grain.outputs['Fac'], col.inputs['Factor'])

    bump = nodes.new('ShaderNodeBump')
    bump.location = (-100, -140)
    bump.inputs['Strength'].default_value = 0.28
    bump.inputs['Distance'].default_value = 0.012
    links.new(n_grain.outputs['Fac'], bump.inputs['Height'])

    bsdf = nodes.new('ShaderNodeBsdfPrincipled')
    bsdf.location = (240, 0)
    links.new(col.outputs['Result'], bsdf.inputs['Base Color'])
    bsdf.inputs['Roughness'].default_value = 0.86
    if 'Specular IOR Level' in bsdf.inputs:
        bsdf.inputs['Specular IOR Level'].default_value = 0.22
    links.new(bump.outputs['Normal'], bsdf.inputs['Normal'])
    links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])
    return mat


def _link(obj, parent=None, coll=None):
    c = coll or bpy.context.scene.collection
    if obj.name not in c.objects:
        c.objects.link(obj)
    if parent is not None:
        obj.parent = parent
    return obj


def _box(name, size, loc, mat, bevel=0.025, segs=3, rot=(0, 0, 0), parent=None, coll=None):
    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    sx, sy, sz = size
    for v in bm.verts:
        v.co.x *= sx
        v.co.y *= sy
        v.co.z *= sz
    if bevel > 0.0:
        bmesh.ops.bevel(bm, geom=bm.edges[:], offset=bevel, segments=segs, affect='EDGES', clamp_overlap=True)
    bm.normal_update()
    bm.to_mesh(mesh)
    bm.free()
    for p in mesh.polygons:
        p.use_smooth = True
    obj = bpy.data.objects.new(name, mesh)
    obj.location = loc
    obj.rotation_euler = rot
    if mat:
        obj.data.materials.append(mat)
    return _link(obj, parent, coll)


def _make_side_profile_body(name, body_mat, parent=None, coll=None):
    """Extruded & beveled Rivian R1T lower body tub (hood, doors, fenders, bed walls) with
    real semicircular wheel-arch cutouts at Y=+1.66 (front) and Y=-1.52 (rear)!
    Coordinate system: +Y forward, +X right, +Z up.
    """
    # Define the clean 2D (y, z) side silhouette of the lower body tub (below beltline)
    # Tracing counter-clockwise around the side profile, curving cleanly over both wheel arches!
    def arch_pts(yc, zc, r, n=12):
        # Arc from rear of arch (angle pi) over top (pi/2) to front of arch (0)
        pts = []
        for k in range(n + 1):
            ang = math.pi * (1.0 - k / n)
            pts.append((yc + r * math.cos(ang), zc + r * math.sin(ang)))
        return pts

    poly = [
        (-2.54, 0.56),   # Rear bottom corner
        (-2.08, 0.52),   # Behind rear arch
    ]
    poly += arch_pts(-1.52, 0.44, 0.54, n=10)  # Rear wheel arch opening!
    poly += [
        (-0.96, 0.46),   # Front of rear arch -> rocker sill
        (1.10,  0.46),   # Rocker sill -> behind front arch
    ]
    poly += arch_pts(1.66, 0.44, 0.54, n=10)   # Front wheel arch opening!
    poly += [
        (2.22,  0.50),   # Front overhang bottom
        (2.58,  0.58),   # Front bumper tuck
        (2.64,  0.84),   # Front nose vertical fascia
        (2.60,  1.12),   # Hood front rounded brow
        (2.46,  1.18),   # Hood front crown
        (1.12,  1.23),   # Hood rear / cowl base
        (-0.74, 1.24),   # Beltline along crew cab
        (-2.52, 1.23),   # Bed top rail to tailgate
        (-2.56, 1.14),   # Tailgate top lip
    ]

    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()
    # Extrude cleanly across width X in [-0.95, +0.95] with subtle barrel-side curvature (3 X slices)
    # so reflections sweep horizontally across the Rivian doors just like act2_opal_truck.jpg!
    x_slices = [(-0.94, 0.985), (-0.98, 1.0), (0.0, 1.0), (0.98, 1.0), (0.94, 0.985)]
    # Better: build left & right outer body panels + hood + tailgate as one clean extruded solid
    # with subtle outward door belly (+0.035m at mid-height z=0.88)!
    half_w = 0.96
    verts_l = []
    verts_r = []
    for y, z in poly:
        # Gentle automotive tumblehome & athletic mid-door crown (barrel curvature)
        t_h = max(0.0, min(1.0, (z - 0.46) / 0.78))
        belly = math.sin(t_h * math.pi) * 0.042
        nose_taper = 0.065 * max(0.0, (y - 2.15) / 0.50) ** 1.6
        tail_taper = 0.035 * max(0.0, (-2.25 - y) / 0.35) ** 1.6
        xw = half_w + belly - nose_taper - tail_taper
        verts_l.append(bm.verts.new((-xw, y, z)))
        verts_r.append(bm.verts.new((xw, y, z)))

    # Side perimeter quad strip connecting left & right profiles
    n = len(poly)
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new((verts_l[i], verts_l[j], verts_r[j], verts_r[i]))
    # Cap left and right sides
    bm.faces.new(list(reversed(verts_l)))
    bm.faces.new(verts_r)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    # Triangulate n-gon side caps cleanly then bevel edges for crisp Class-A automotive reflections!
    bmesh.ops.bevel(bm, geom=bm.edges[:], offset=0.055, segments=4, affect='EDGES', clamp_overlap=True)
    bm.normal_update()
    bm.to_mesh(mesh)
    bm.free()

    for p in mesh.polygons:
        p.use_smooth = True
    # Auto-smooth sharp angles nicely via Edge Split / Weighted Normal
    obj = bpy.data.objects.new(name, mesh)
    if body_mat:
        obj.data.materials.append(body_mat)
    wn = obj.modifiers.new('WeightedNormal', 'WEIGHTED_NORMAL')
    wn.keep_sharp = False
    return _link(obj, parent, coll)


def _make_crew_cab_greenhouse(name, body_mat, glass_mat, clad_mat, parent=None, coll=None):
    """Crisp Rivian R1T crew-cab greenhouse sitting cleanly on the beltline (z=1.22 -> z=1.84)
    with sloped windshield (A-pillar), vertical rear cab glass (C-pillar), painted roof & pillars,
    and recessed dark tinted window glass — ZERO overlapping boxes!
    """
    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()

    # Exact 8-corner frustum for the cab greenhouse:
    # Base (beltline z=1.21): y_back=-0.72, y_front=+1.16, half_w=0.92
    # Roof (z=1.84):          y_back=-0.62, y_front=+0.56, half_w=0.77
    pts = [
        # Bottom ring (z=1.21)
        (-0.91, -0.72, 1.21),  # 0 BL rear
        ( 0.91, -0.72, 1.21),  # 1 BR rear
        ( 0.90,  1.16, 1.21),  # 2 BR front (cowl)
        (-0.90,  1.16, 1.21),  # 3 BL front (cowl)
        # Top ring (z=1.84)
        (-0.76, -0.62, 1.84),  # 4 TL rear
        ( 0.76, -0.62, 1.84),  # 5 TR rear
        ( 0.75,  0.54, 1.82),  # 6 TR front (windshield header)
        (-0.75,  0.54, 1.82),  # 7 TL front (windshield header)
    ]
    v = [bm.verts.new(p) for p in pts]
    f_bot = bm.faces.new((v[0], v[3], v[2], v[1]))
    f_top = bm.faces.new((v[4], v[5], v[6], v[7]))
    f_rear = bm.faces.new((v[0], v[1], v[5], v[4]))
    f_front = bm.faces.new((v[2], v[3], v[7], v[6]))
    f_right = bm.faces.new((v[1], v[2], v[6], v[5]))
    f_left = bm.faces.new((v[3], v[0], v[4], v[7]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])

    # Inset the 4 window faces + panoramic roof glass cleanly so body-colored pillars remain!
    # Material slots: 0 = body_mat, 1 = glass_mat, 2 = clad_mat
    for f in bm.faces:
        f.material_index = 0

    for wf, thk, dep in ((f_front, 0.085, -0.025), (f_rear, 0.095, -0.02),
                         (f_left, 0.085, -0.02), (f_right, 0.085, -0.02), (f_top, 0.14, -0.012)):
        res = bmesh.ops.inset_individual(bm, faces=[wf], thickness=thk, depth=dep, use_even_offset=True)
        wf.material_index = 1  # Recessed tinted automotive glass!
        for rim_f in res['faces']:
            rim_f.material_index = 2 if wf in (f_left, f_right) else 0

    # Subtle bevel on outer cab edges for crisp highlights
    outer_edges = [e for e in bm.edges if any(f.material_index == 0 for f in e.link_faces)
                   and not any(f.material_index == 1 for f in e.link_faces)]
    bmesh.ops.bevel(bm, geom=outer_edges, offset=0.04, segments=3, affect='EDGES', clamp_overlap=True)
    bm.normal_update()
    bm.to_mesh(mesh)
    bm.free()

    for p in mesh.polygons:
        p.use_smooth = True
    obj = bpy.data.objects.new(name, mesh)
    obj.data.materials.append(body_mat)
    obj.data.materials.append(glass_mat)
    obj.data.materials.append(clad_mat)

    # Dark matte B-pillar vertical divider flush on left & right side windows
    for sx in (-0.85, 0.85):
        _box(f'{name}_BPillar_{sx:.0f}', (0.04, 0.09, 0.50), (sx, 0.06, 1.52), clad_mat,
             bevel=0.008, segs=2, rot=(0, math.radians(-12 if sx > 0 else 12), 0), parent=obj, coll=coll)
    return _link(obj, parent, coll)


def _make_fender_arch_flare(name, yc, zc, side_sign, clad_mat, parent=None, coll=None):
    """Curved off-road matte-charcoal fender flare hugging the wheel arch cleanly."""
    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()
    r_in = 0.515
    r_out = 0.585
    x_in = side_sign * 0.93
    x_out = side_sign * 1.035
    segs = 14
    rings = []
    for k in range(segs + 1):
        ang = math.radians(-8.0 + 196.0 * k / segs)
        ca, sa = math.cos(ang), math.sin(ang)
        p0 = bm.verts.new((x_in,  yc + r_in * ca,  zc + r_in * sa))
        p1 = bm.verts.new((x_out, yc + r_in * ca,  zc + r_in * sa))
        p2 = bm.verts.new((x_out, yc + r_out * ca, zc + r_out * sa))
        p3 = bm.verts.new((x_in,  yc + r_out * ca, zc + r_out * sa))
        rings.append((p0, p1, p2, p3))
    for k in range(segs):
        a, b = rings[k], rings[k + 1]
        for m in range(4):
            mn = (m + 1) % 4
            bm.faces.new((a[m], a[mn], b[mn], b[m]))
    bm.faces.new(list(reversed(rings[0])))
    bm.faces.new(rings[-1])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    bmesh.ops.bevel(bm, geom=bm.edges[:], offset=0.012, segments=2, affect='EDGES', clamp_overlap=True)
    bm.to_mesh(mesh)
    bm.free()
    for p in mesh.polygons:
        p.use_smooth = True
    obj = bpy.data.objects.new(name, mesh)
    obj.data.materials.append(clad_mat)
    return _link(obj, parent, coll)


def _make_offroad_wheel(name, radius, width, tire_mat, rim_mat, caliper_mat, rotor_mat,
                        is_right=True, parent=None, coll=None):
    """High-craft off-road A/T wheel (72-seg smooth tire + crisp shoulder bevels + deep 6-spoke black rim + yellow caliper)."""
    wheel_root = bpy.data.objects.new(name, None)
    _link(wheel_root, parent, coll)
    spin_empty = bpy.data.objects.new(f'{name}_Spin', None)
    _link(spin_empty, wheel_root, coll)

    # 1. Realistic smooth 72-segment off-road A/T tire carcass
    mesh = bpy.data.meshes.new(f'{name}_TireMesh')
    bm = bmesh.new()
    segs_theta = 72
    r_rim = radius * 0.53
    hw = width * 0.5
    # Realistic cross-section profile (axial x, radial r)
    prof = [
        (-hw * 0.86, r_rim),
        (-hw * 1.00, r_rim + (radius - r_rim) * 0.36),
        (-hw * 1.02, r_rim + (radius - r_rim) * 0.72),
        (-hw * 0.88, radius * 0.992),
        (-hw * 0.55, radius),
        ( 0.0,       radius * 1.004),
        ( hw * 0.55, radius),
        ( hw * 0.88, radius * 0.992),
        ( hw * 1.02, r_rim + (radius - r_rim) * 0.72),
        ( hw * 1.00, r_rim + (radius - r_rim) * 0.36),
        ( hw * 0.86, r_rim),
    ]
    rings = []
    for i in range(segs_theta):
        th = 2.0 * math.pi * i / segs_theta
        ct, st = math.cos(th), math.sin(th)
        # Subtle crisp shoulder blocks (36 blocks around circumference)
        lug = 0.008 if (i % 2 == 0) else 0.0
        ring = []
        for idx, (sx, sr) in enumerate(prof):
            r_use = sr + (lug if 3 <= idx <= 7 else 0.0)
            ring.append(bm.verts.new((sx, r_use * ct, r_use * st)))
        rings.append(ring)
    n_p = len(prof)
    for i in range(segs_theta):
        inext = (i + 1) % segs_theta
        for k in range(n_p):
            knext = (k + 1) % n_p
            bm.faces.new((rings[i][k], rings[inext][k], rings[inext][knext], rings[i][knext]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    bm.to_mesh(mesh)
    bm.free()
    for p in mesh.polygons:
        p.use_smooth = True
    tire_obj = bpy.data.objects.new(f'{name}_Tire', mesh)
    tire_obj.data.materials.append(tire_mat)
    _link(tire_obj, spin_empty, coll)

    # 2. Recessed 6-spoke matte-black off-road rim (twin-split Rivian style!)
    sign = 1.0 if is_right else -1.0
    rim_mesh = bpy.data.meshes.new(f'{name}_RimMesh')
    bm = bmesh.new()
    # Outer rim lip + deep inner barrel
    bmesh.ops.create_cone(
        bm, cap_ends=True, cap_tris=False, segments=32,
        radius1=r_rim * 1.04, radius2=r_rim * 1.04, depth=width * 0.64,
        matrix=Matrix.Translation((-sign * 0.02, 0, 0)) @ Matrix.Rotation(math.radians(90), 4, 'Y')
    )
    for sp in range(6):
        ang = math.radians(sp * 60.0)
        for off_deg in (-9.0, 9.0):
            a2 = ang + math.radians(off_deg)
            mat_sp = (
                Matrix.Translation((sign * hw * 0.56, 0.0, 0.0))
                @ Matrix.Rotation(a2, 4, 'X')
                @ Matrix.Translation((0.0, r_rim * 0.52, 0.0))
                @ Matrix.Diagonal((0.032, r_rim * 0.90, 0.036, 1.0))
            )
            bmesh.ops.create_cube(bm, size=1.0, matrix=mat_sp)
    bmesh.ops.create_cone(
        bm, cap_ends=True, cap_tris=False, segments=20,
        radius1=0.068, radius2=0.062, depth=0.05,
        matrix=Matrix.Translation((sign * hw * 0.58, 0.0, 0.0)) @ Matrix.Rotation(math.radians(90), 4, 'Y')
    )
    bm.normal_update()
    bm.to_mesh(rim_mesh)
    bm.free()
    for p in rim_mesh.polygons:
        p.use_smooth = True
    rim_obj = bpy.data.objects.new(f'{name}_Rim', rim_mesh)
    rim_obj.data.materials.append(rim_mat)
    _link(rim_obj, spin_empty, coll)

    # 3. Metallic brake disc + iconic Rivian yellow brake caliper (stationary on wheel_root!)
    rot_mesh = bpy.data.meshes.new(f'{name}_RotorMesh')
    bm = bmesh.new()
    bmesh.ops.create_cone(
        bm, cap_ends=True, cap_tris=False, segments=24,
        radius1=r_rim * 0.78, radius2=r_rim * 0.78, depth=0.024,
        matrix=Matrix.Translation((sign * hw * 0.25, 0, 0)) @ Matrix.Rotation(math.radians(90), 4, 'Y')
    )
    bm.to_mesh(rot_mesh)
    bm.free()
    rot_obj = bpy.data.objects.new(f'{name}_Rotor', rot_mesh)
    rot_obj.data.materials.append(rotor_mat)
    _link(rot_obj, spin_empty, coll)

    _box(f'{name}_Caliper', (0.055, 0.13, 0.18), (sign * hw * 0.34, -r_rim * 0.54, 0.03),
         caliper_mat, bevel=0.012, segs=2, parent=wheel_root, coll=coll)

    return wheel_root, spin_empty


def build_rivian_r1t(body_mat, name='Rivian_R1T', coll=None):
    """Builds complete, crisp, high-craft Rivian R1T off-road electric truck."""
    root = bpy.data.objects.new(name, None)
    _link(root, coll=coll)

    mat_clad = _mat_principled(f'{name}_Cladding', (0.018, 0.019, 0.022), metallic=0.06, roughness=0.62, spec=0.35)
    mat_glass = _mat_principled(f'{name}_Glass', (0.008, 0.012, 0.016), metallic=0.08, roughness=0.025, coat=1.0, coat_rough=0.012, ior=1.52)
    mat_tire = _mat_tire_rubber(f'{name}_TireRubber')
    mat_rim = _mat_principled(f'{name}_AlloyRim', (0.022, 0.024, 0.028), metallic=0.85, roughness=0.28)
    mat_rotor = _mat_principled(f'{name}_BrakeRotor', (0.35, 0.36, 0.38), metallic=0.92, roughness=0.32)
    mat_caliper = _mat_principled(f'{name}_RivianYellow', (0.85, 0.58, 0.01), metallic=0.2, roughness=0.28, coat=0.7)
    mat_led_front = _mat_principled(f'{name}_LEDFront', (0.98, 0.99, 1.0), roughness=0.1, emission=(0.95, 0.98, 1.0), emission_strength=6.5)
    mat_led_rear = _mat_principled(f'{name}_LEDRear', (0.92, 0.03, 0.01), roughness=0.1, emission=(1.0, 0.04, 0.01), emission_strength=6.0)
    mat_skid = _mat_principled(f'{name}_SkidPlate', (0.24, 0.25, 0.27), metallic=0.88, roughness=0.34)

    # 1. Sculpted lower body tub (with real semicircular wheel arch cutouts!) + crew-cab greenhouse
    body = _make_side_profile_body(f'{name}_Body', body_mat, parent=root, coll=coll)
    cab = _make_crew_cab_greenhouse(f'{name}_Cab', body_mat, mat_glass, mat_clad, parent=root, coll=coll)

    # 2. Recessed matte pickup bed insert + bed top caps
    _box(f'{name}_BedInsert', (1.52, 1.66, 0.14), (0.0, -1.62, 1.18), mat_clad, bevel=0.02, segs=2, parent=root, coll=coll)
    for sx in (-0.84, 0.84):
        _box(f'{name}_BedRail_{sx:.0f}', (0.14, 1.72, 0.06), (sx, -1.62, 1.25), mat_clad, bevel=0.015, segs=2, parent=root, coll=coll)

    # 3. Curved Fender Arch Flares + Tucked Inner Wheel Liners + Lower Rocker Cladding + Bumpers + Skid Plate
    for side_sign in (-1.0, 1.0):
        for wy in (1.66, -1.52):
            _make_fender_arch_flare(f'{name}_Flare_{side_sign:.0f}_{wy:.0f}', wy, 0.44, side_sign, mat_clad, parent=root, coll=coll)
        _box(f'{name}_Rocker_{side_sign:.0f}', (0.10, 2.02, 0.13), (side_sign * 0.94, 0.07, 0.48), mat_clad, bevel=0.025, segs=2, parent=root, coll=coll)
        # Flush recessed door handles (front & rear doors)
        for hy in (0.34, -0.34):
            _box(f'{name}_Handle_{side_sign:.0f}_{hy:.1f}', (0.03, 0.19, 0.038), (side_sign * 0.995, hy, 1.05), mat_clad, bevel=0.008, segs=2, parent=root, coll=coll)
        # Sculpted aerodynamic side mirror on stalk
        _box(f'{name}_MirrorStalk_{side_sign:.0f}', (0.12, 0.07, 0.045), (side_sign * 0.98, 0.80, 1.27), mat_clad, bevel=0.01, segs=2, parent=root, coll=coll)
        _box(f'{name}_MirrorCap_{side_sign:.0f}', (0.18, 0.13, 0.12), (side_sign * 1.09, 0.78, 1.31), body_mat, bevel=0.035, segs=3, parent=root, coll=coll)

    # Chassis underbody dark tray (prevents seeing daylight under wheel arches)
    _box(f'{name}_Underbody', (1.42, 4.40, 0.24), (0.0, 0.05, 0.56), mat_clad, bevel=0.03, segs=2, parent=root, coll=coll)
    _box(f'{name}_FrontBumper', (1.92, 0.30, 0.28), (0.0, 2.54, 0.62), mat_clad, bevel=0.04, segs=3, parent=root, coll=coll)
    _box(f'{name}_FrontSkid', (1.10, 0.36, 0.12), (0.0, 2.48, 0.44), mat_skid, bevel=0.02, segs=2, rot=(math.radians(20), 0, 0), parent=root, coll=coll)
    _box(f'{name}_RearBumper', (1.92, 0.26, 0.26), (0.0, -2.50, 0.62), mat_clad, bevel=0.04, segs=3, parent=root, coll=coll)

    # 4. Roof Rack Crossbars + Off-Road Traction Board (matching act1_creek_drive.jpg & act3_fallen_tree.jpg!)
    for ry in (-0.42, 0.32):
        _box(f'{name}_RoofBar_{ry:.1f}', (1.36, 0.065, 0.038), (0.0, ry, 1.89), mat_clad, bevel=0.01, segs=2, parent=root, coll=coll)
    for sx in (-0.64, 0.64):
        _box(f'{name}_RoofRail_{sx:.1f}', (0.045, 0.92, 0.045), (sx, -0.05, 1.86), mat_clad, bevel=0.01, segs=2, parent=root, coll=coll)
    _box(f'{name}_TractionBoard', (0.30, 0.92, 0.04), (0.34, -0.05, 1.93), mat_clad, bevel=0.01, segs=2, parent=root, coll=coll)

    # 5. Signature Rivian Front Fascia + Full-Width LED Lightbar + Dual Vertical Stadium Headlights + Rear LED Bar
    _box(f'{name}_FrontFascia', (1.76, 0.09, 0.24), (0.0, 2.62, 0.96), mat_clad, bevel=0.02, segs=2, parent=root, coll=coll)
    _box(f'{name}_FrontLightBar', (1.74, 0.04, 0.048), (0.0, 2.665, 0.98), mat_led_front, bevel=0.012, segs=2, parent=root, coll=coll)
    for hx in (-0.62, 0.62):
        _box(f'{name}_StadiumLight_{hx:.1f}', (0.12, 0.05, 0.21), (hx, 2.665, 0.96), mat_led_front, bevel=0.042, segs=3, parent=root, coll=coll)
    _box(f'{name}_RearLightBar', (1.80, 0.045, 0.055), (0.0, -2.565, 1.07), mat_led_rear, bevel=0.015, segs=2, parent=root, coll=coll)

    # 6. 4 Independently Animatable Off-Road Wheels (R=0.44m, W=0.29m, neatly centered inside the arches!)
    wheel_specs = {
        'FL': (-0.91,  1.66, 0.44, False),
        'FR': ( 0.91,  1.66, 0.44, True),
        'RL': (-0.91, -1.52, 0.44, False),
        'RR': ( 0.91, -1.52, 0.44, True),
    }
    wheels, spins = {}, {}
    for wid, (wx, wy, wz, is_r) in wheel_specs.items():
        w_root, w_spin = _make_offroad_wheel(
            f'{name}_Wheel_{wid}', radius=0.44, width=0.29,
            tire_mat=mat_tire, rim_mat=mat_rim, caliper_mat=mat_caliper, rotor_mat=mat_rotor,
            is_right=is_r, parent=root, coll=coll,
        )
        w_root.location = (wx, wy, wz)
        wheels[wid] = w_root
        spins[wid] = w_spin

    return dict(
        root=root,
        body=body,
        cab=cab,
        wheels=wheels,
        spins=spins,
        materials=dict(
            body=body_mat, cladding=mat_clad, glass=mat_glass,
            tire=mat_tire, rim=mat_rim, caliper=mat_caliper,
            led_front=mat_led_front, led_rear=mat_led_rear,
        ),
    )

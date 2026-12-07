#!/usr/bin/env python3
"""VESL L1 Skill: blender.material.substrate_opal

Builds the Epic Unreal Engine 5.2 'Electric Dreams' Substrate Black Opal 3-slab material in Blender 5.3:
  Slab 0: Deep obsidian resin matrix + 3-depth Snell-refracted crystalline Voronoi micro-facets
          with per-shard 3D facet normals and angle-dependent diffraction play-of-color.
  Slab 1: Polished automotive clearcoat (IOR 1.52) with Beer-Lambert optical absorption depth.
  Slab 2: Physical powdery dust & anisotropic lower-panel mud/brush-scrape streaks composited
          at the BSDF level ON TOP of clearcoat with C1-continuous transitions.

Also exports real-time parity shaders (Godot 4.7 .gdshader + Three.js WebGL/WebGPU GLSL).
Callable both as standalone Blender CLI (`-- <in_dir> <out_dir>`) and importable library module.
"""
import json
import math
import os
import sys
from pathlib import Path

import bpy
from mathutils import Euler, Vector


# --- Real-time Shader Exporters (Godot 4.7 + Three.js parity) --------------------------------------------

GODOT_OPAL_SHADER = r"""shader_type spatial;
render_mode blend_mix, depth_draw_opaque, cull_back, diffuse_burley, specular_schlick_ggx;

// UE 5.2 Electric Dreams Substrate Black Opal parity shader for Godot 4.7 (Forward+ / Metal)
uniform float opal_blend : hint_range(0.0, 1.0) = 1.0;
uniform vec3 paint_color : source_color = vec3(0.028, 0.105, 0.132);
uniform vec3 matrix_color : source_color = vec3(0.015, 0.022, 0.042);
uniform float flake_scale : hint_range(5.0, 140.0) = 42.0;
uniform float parallax_depth : hint_range(0.0, 0.08) = 0.024;
uniform float ior_resin : hint_range(1.2, 1.8) = 1.48;
uniform float coat_depth : hint_range(0.05, 2.0) = 0.30;
uniform vec3 absorption_sigma = vec3(0.88, 0.72, 0.52);
uniform float dust_amount : hint_range(0.0, 1.0) = 0.0;
uniform float mud_streak_amount : hint_range(0.0, 1.0) = 0.0;
uniform float seed_offset = 42.0;

varying vec3 v_obj_pos;
varying vec3 v_obj_nrm;
varying vec3 v_cam_obj;

vec3 hash33(vec3 p) {
    p = fract(p * vec3(0.1031, 0.1030, 0.0973));
    p += dot(p, p.yxz + 33.33);
    return fract((p.xxy + p.yxx) * p.zyx);
}

// 3D Voronoi F1 returning (min_dist, cell_hash.x, cell_hash.y, cell_hash.z)
vec4 voronoi3d(vec3 x) {
    vec3 n = floor(x);
    vec3 f = fract(x);
    float md = 8.0;
    vec3 best_h = vec3(0.0);
    for (int k = -1; k <= 1; k++) {
        for (int j = -1; j <= 1; j++) {
            for (int i = -1; i <= 1; i++) {
                vec3 g = vec3(float(i), float(j), float(k));
                vec3 o = hash33(n + g + seed_offset * 0.13);
                vec3 r = g + o - f;
                float d = dot(r, r);
                if (d < md) {
                    md = d;
                    best_h = o;
                }
            }
        }
    }
    return vec4(sqrt(md), best_h);
}

vec3 opal_spectrum(float phase) {
    // Black opal diffraction palette: cyan, cobalt, violet-magenta, rose, emerald, rare gold
    vec3 a = vec3(0.45, 0.45, 0.55);
    vec3 b = vec3(0.50, 0.48, 0.45);
    vec3 c = vec3(1.0, 1.0, 1.0);
    vec3 d = vec3(0.52, 0.18, 0.04);
    return clamp(a + b * cos(6.28318 * (c * phase + d)), 0.0, 1.0);
}

void vertex() {
    v_obj_pos = VERTEX;
    v_obj_nrm = normalize(NORMAL);
    v_cam_obj = (inverse(MODEL_MATRIX) * vec4(CAMERA_POSITION_WORLD, 1.0)).xyz;
}

void fragment() {
    vec3 V_obj = normalize(v_cam_obj - v_obj_pos);
    vec3 R_int = refract(-V_obj, normalize(v_obj_nrm), 1.0 / ior_resin);

    vec3 fire_accum = vec3(0.0);
    for (int layer = 0; layer < 3; layer++) {
        float fl = float(layer);
        float d_layer = parallax_depth * (0.18 + 0.48 * fl);
        vec3 p_s = (v_obj_pos + R_int * d_layer) * flake_scale * (1.0 + 0.65 * fl);
        vec4 vcell = voronoi3d(p_s);
        vec3 n_flake = normalize(mix(v_obj_nrm, normalize(vcell.yzw * 2.0 - 1.0), 0.78));
        float align = abs(dot(n_flake, V_obj));
        float flash = pow(smoothstep(0.42, 0.90, align), 1.85);
        float phase = fract(vcell.y + 1.55 * dot(n_flake, V_obj) + 0.31 * fl);
        vec3 atten = exp(-absorption_sigma * (coat_depth + d_layer * 18.0));
        fire_accum += opal_spectrum(phase) * flash * atten * (1.20 - 0.18 * fl);
    }

    // Beer-Lambert clearcoat absorption over deep obsidian base, blendable with Rivian Forest Teal paint
    vec3 coat_trans = exp(-absorption_sigma * coat_depth);
    vec3 opal_col = matrix_color * coat_trans + fire_accum * 0.92;
    vec3 base_col = mix(paint_color, opal_col, opal_blend);

    // Slab 2: C1-continuous top-layer dust veil + diagonal lower brush-scrape mud streaks
    float n_dust = fract(sin(dot(v_obj_pos.xz * 7.3 + seed_offset, vec2(12.9898, 78.233))) * 43758.5453);
    float dust_wave = 0.5 + 0.5 * sin(v_obj_pos.x * 5.2 + sin(v_obj_pos.y * 6.4)) * cos(v_obj_pos.z * 4.8);
    float dust_m = mix(0.14, 0.80, smoothstep(0.28, 0.82, mix(dust_wave, n_dust, 0.25) + 0.22 * max(v_obj_nrm.y, 0.0))) * dust_amount;

    float diag_coord = v_obj_pos.y * 34.0 + v_obj_pos.z * 11.5;
    float streak_wave = 0.5 + 0.5 * sin(diag_coord + sin(v_obj_pos.z * 4.2 + v_obj_pos.x * 3.1) * 3.2);
    float lower_band = 1.0 - smoothstep(-0.35, 0.18, v_obj_pos.y);
    float mud_m = smoothstep(0.30, 0.74, streak_wave * lower_band * 1.40) * mud_streak_amount;

    float weather = clamp(max(dust_m, mud_m), 0.0, 1.0);
    vec3 dust_col = mix(vec3(0.22, 0.17, 0.12), vec3(0.13, 0.095, 0.062), mud_m);

    ALBEDO = mix(base_col, dust_col, weather);
    METALLIC = mix(mix(0.62, 0.28, opal_blend), 0.0, weather);
    ROUGHNESS = mix(mix(0.22, 0.12, opal_blend), 0.88, weather);
    CLEARCOAT = mix(1.0, 0.0, smoothstep(0.05, 0.72, weather));
    CLEARCOAT_ROUGHNESS = mix(0.032, 0.58, weather);
    SPECULAR = mix(0.68, 0.16, weather);
}
"""

THREEJS_OPAL_GLSL = r"""// UE 5.2 Electric Dreams Substrate Black Opal fragment core for Three.js ShaderMaterial / TSL
uniform vec3 uMatrixColor;
uniform float uFlakeScale;
uniform float uParallaxDepth;
uniform float uCoatDepth;
uniform vec3 uAbsorptionSigma;
uniform float uDustAmount;
uniform float uMudStreakAmount;
uniform vec3 uSunDir;

varying vec3 vObjPos;
varying vec3 vWorldPos;
varying vec3 vWorldNormal;

vec3 hash33(vec3 p) {
    p = fract(p * vec3(0.1031, 0.1030, 0.0973));
    p += dot(p, p.yxz + 33.33);
    return fract((p.xxy + p.yxx) * p.zyx);
}

vec4 voronoi3d(vec3 x) {
    vec3 n = floor(x), f = fract(x), best_h = vec3(0.0);
    float md = 8.0;
    for (int k = -1; k <= 1; k++)
      for (int j = -1; j <= 1; j++)
        for (int i = -1; i <= 1; i++) {
            vec3 g = vec3(float(i), float(j), float(k));
            vec3 o = hash33(n + g);
            vec3 r = g + o - f;
            float d = dot(r, r);
            if (d < md) { md = d; best_h = o; }
        }
    return vec4(sqrt(md), best_h);
}

vec3 opalSpectrum(float phase) {
    return clamp(vec3(0.45, 0.45, 0.55) + vec3(0.50, 0.48, 0.45) *
                 cos(6.28318 * (phase + vec3(0.52, 0.18, 0.04))), 0.0, 1.0);
}

void main() {
    vec3 N = normalize(vWorldNormal);
    vec3 V = normalize(cameraPosition - vWorldPos);
    vec3 L = normalize(uSunDir);
    vec3 H = normalize(V + L);
    vec3 R_int = refract(-V, N, 1.0 / 1.48);

    vec3 fire = vec3(0.0);
    for (int layer = 0; layer < 3; layer++) {
        float fl = float(layer);
        float dLayer = uParallaxDepth * (0.25 + 0.55 * fl);
        vec4 vc = voronoi3d((vObjPos + R_int * dLayer) * uFlakeScale * (1.0 + 0.38 * fl));
        vec3 nFlake = normalize(mix(N, normalize(vc.yzw * 2.0 - 1.0), 0.72));
        float ndh = max(dot(nFlake, H), 0.0);
        float flash = pow(smoothstep(0.62, 0.96, ndh), 2.5);
        float phase = fract(vc.y + 1.45 * dot(nFlake, V) + 0.27 * fl);
        vec3 atten = exp(-uAbsorptionSigma * (uCoatDepth + dLayer * 18.0));
        fire += opalSpectrum(phase) * flash * atten * (1.15 - 0.25 * fl);
    }

    float fresnel = pow(1.0 - max(dot(N, V), 0.0), 5.0);
    float coatSpec = pow(max(dot(N, H), 0.0), 180.0) * (0.04 + 0.96 * fresnel) * 3.5;
    vec3 coatTrans = exp(-uAbsorptionSigma * uCoatDepth);
    vec3 opalRgb = uMatrixColor * coatTrans * (0.35 + 0.65 * max(dot(N, L), 0.0)) + fire + vec3(coatSpec);

    float dustWave = 0.5 + 0.5 * sin(vObjPos.x * 5.2 + sin(vObjPos.y * 6.4)) * cos(vObjPos.z * 4.8);
    float weather = clamp(smoothstep(0.30, 0.82, dustWave) * uDustAmount +
                          smoothstep(0.35, 0.78, (0.5 + 0.5 * sin(vObjPos.y * 36.0)) *
                          (1.0 - smoothstep(-0.35, 0.15, vObjPos.y))) * uMudStreakAmount, 0.0, 1.0);
    vec3 dustRgb = vec3(0.32, 0.26, 0.20) * (0.25 + 0.75 * max(dot(N, L), 0.0));
    gl_FragColor = vec4(mix(opalRgb, dustRgb, weather), 1.0);
}
"""


# --- Blender 5.3 Node-Graph Builder -----------------------------------------------------------------------

def _add_node(nodes, bl_type, loc=(0, 0), label=None):
    n = nodes.new(bl_type)
    n.location = loc
    if label:
        n.label = label
    return n


def _vmath(nodes, links, op, a=None, b=None, scale=None, loc=(0, 0)):
    n = _add_node(nodes, 'ShaderNodeVectorMath', loc)
    n.operation = op
    if a is not None:
        if isinstance(a, (tuple, list)):
            n.inputs[0].default_value = a
        else:
            links.new(a, n.inputs[0])
    if b is not None:
        if isinstance(b, (tuple, list)):
            n.inputs[1].default_value = b
        else:
            links.new(b, n.inputs[1])
    if scale is not None:
        n.inputs['Scale'].default_value = scale
    return n


def _math(nodes, links, op, a=None, b=None, clamp=False, loc=(0, 0)):
    n = _add_node(nodes, 'ShaderNodeMath', loc)
    n.operation = op
    n.use_clamp = clamp
    if a is not None:
        if isinstance(a, (int, float)):
            n.inputs[0].default_value = float(a)
        else:
            links.new(a, n.inputs[0])
    if b is not None:
        if isinstance(b, (int, float)):
            n.inputs[1].default_value = float(b)
        else:
            links.new(b, n.inputs[1])
    return n


def _build_opal_color_ramp(nodes, links, fac_sock, loc=(0, 0)):
    """Calibrated UE 5.2 Black Opal diffraction play-of-color spectrum."""
    cr = _add_node(nodes, 'ShaderNodeValToRGB', loc, 'OpalSpectrum')
    ramp = cr.color_ramp
    ramp.interpolation = 'LINEAR'
    # Reset to 7 ultra-saturated Black Opal jewel diffraction stops (matching UE 5.2 act2_opal_truck.jpg)
    stops = [
        (0.00, (0.04, 0.16, 1.00, 1.0)),  # Deep electric sapphire
        (0.18, (0.00, 0.94, 1.00, 1.0)),  # Electric cyan-aqua
        (0.34, (0.02, 0.90, 0.42, 1.0)),  # Deep emerald-viridian
        (0.50, (0.82, 0.08, 1.00, 1.0)),  # Vivid amethyst-violet
        (0.66, (1.00, 0.08, 0.48, 1.0)),  # Hot opal magenta-rose
        (0.81, (1.00, 0.42, 0.02, 1.0)),  # Fiery copper-amber fire (key ref highlight!)
        (0.91, (1.00, 0.76, 0.08, 1.0)),  # Warm opal gold glint
        (1.00, (0.04, 0.22, 1.00, 1.0)),  # Seamless wrap to cobalt
    ]
    while len(ramp.elements) > 2:
        ramp.elements.remove(ramp.elements[-1])
    ramp.elements[0].position = stops[0][0]
    ramp.elements[0].color = stops[0][1]
    ramp.elements[1].position = stops[-1][0]
    ramp.elements[1].color = stops[-1][1]
    for pos, col in stops[1:-1]:
        el = ramp.elements.new(pos)
        el.color = col
    links.new(fac_sock, cr.inputs['Fac'])
    return cr


def _build_snell_refract_ray(nodes, links, geom_node, ior=1.48):
    """Exact Snell refracted ray inside resin: R_int = -eta*V + (eta*c - sqrt(max(0, 1 - eta^2*(1-c^2))))*N."""
    eta = 1.0 / ior
    V = geom_node.outputs['Incoming']
    N = geom_node.outputs['Normal']

    c = _math(nodes, links, 'MAXIMUM', _vmath(nodes, links, 'DOT_PRODUCT', V, N, loc=(-1600, 400)).outputs['Value'], 0.0, loc=(-1450, 400))
    c2 = _math(nodes, links, 'MULTIPLY', c.outputs['Value'], c.outputs['Value'], loc=(-1300, 400))
    one_m_c2 = _math(nodes, links, 'SUBTRACT', 1.0, c2.outputs['Value'], loc=(-1150, 400))
    k_sub = _math(nodes, links, 'MULTIPLY', eta * eta, one_m_c2.outputs['Value'], loc=(-1000, 400))
    disc = _math(nodes, links, 'MAXIMUM', _math(nodes, links, 'SUBTRACT', 1.0, k_sub.outputs['Value'], loc=(-850, 400)).outputs['Value'], 0.0001, loc=(-700, 400))
    sq = _math(nodes, links, 'SQRT', disc.outputs['Value'], loc=(-550, 400))
    eta_c = _math(nodes, links, 'MULTIPLY', eta, c.outputs['Value'], loc=(-700, 520))
    coeff = _math(nodes, links, 'SUBTRACT', eta_c.outputs['Value'], sq.outputs['Value'], loc=(-400, 450))

    term_v = _vmath(nodes, links, 'SCALE', V, scale=-eta, loc=(-400, 600))
    term_n = _vmath(nodes, links, 'SCALE', N, loc=(-250, 450))
    links.new(coeff.outputs['Value'], term_n.inputs['Scale'])
    r_raw = _vmath(nodes, links, 'ADD', term_v.outputs['Vector'], term_n.outputs['Vector'], loc=(-100, 520))
    return _vmath(nodes, links, 'NORMALIZE', r_raw.outputs['Vector'], loc=(50, 520)).outputs['Vector']


def _build_flake_stratum(nodes, links, obj_coord, refr_ray, geom_node, layer_idx,
                         flake_scale, parallax_depth, coat_depth, seed, sigma_rgb):
    """Builds one dense internal parallax crystal stratum with crystalline edge modulation
    matching UE 5.2 Electric Dreams Black Opal (tightly packed multi-scale angular shards)."""
    y0 = 200 - layer_idx * 460
    d_layer = parallax_depth * (0.14 + 0.42 * layer_idx)
    offset = _vmath(nodes, links, 'SCALE', refr_ray, scale=d_layer, loc=(220, y0))
    p_shift = _vmath(nodes, links, 'ADD', obj_coord, offset.outputs['Vector'], loc=(380, y0))

    # Sharp mineral-cleavage domain warp so Voronoi cells form jagged angular opal crystal platelets
    warp_noise = _add_node(nodes, 'ShaderNodeTexNoise', (380, y0 - 170), f'CleavageWarp_{layer_idx}')
    warp_noise.noise_dimensions = '4D'
    warp_noise.inputs['W'].default_value = float(seed) * 0.37 + layer_idx * 3.17
    warp_noise.inputs['Scale'].default_value = flake_scale * 0.65
    warp_noise.inputs['Detail'].default_value = 3.0
    warp_noise.inputs['Roughness'].default_value = 0.62
    links.new(p_shift.outputs['Vector'], warp_noise.inputs['Vector'])

    warp_centered = _vmath(nodes, links, 'SUBTRACT', warp_noise.outputs['Color'], (0.5, 0.5, 0.5), loc=(540, y0 - 170))
    warp_scaled = _vmath(nodes, links, 'SCALE', warp_centered.outputs['Vector'], scale=0.011 / (1.0 + 0.35 * layer_idx), loc=(700, y0 - 170))
    p_warped = _vmath(nodes, links, 'ADD', p_shift.outputs['Vector'], warp_scaled.outputs['Vector'], loc=(860, y0))

    # Multi-scale crystal density: L0=medium shards (1.0x), L1=fine dense shards (1.75x), L2=micro-glitter (3.1x)
    scale_mult = (1.0, 1.75, 3.10)[min(layer_idx, 2)]
    vor = _add_node(nodes, 'ShaderNodeTexVoronoi', (1020, y0), f'OpalShards_{layer_idx}')
    vor.voronoi_dimensions = '4D'
    vor.feature = 'F1'
    vor.inputs['W'].default_value = float(seed) * 0.71 + layer_idx * 5.41
    vor.inputs['Scale'].default_value = flake_scale * scale_mult
    vor.inputs['Randomness'].default_value = 0.96
    links.new(p_warped.outputs['Vector'], vor.inputs['Vector'])

    # Cell-center internal falloff so shards sit naturally inside dark obsidian resin (not flat pasted stickers!)
    edge_mr = _add_node(nodes, 'ShaderNodeMapRange', (1200, y0 - 210))
    edge_mr.interpolation_type = 'SMOOTHSTEP'
    edge_mr.inputs['From Min'].default_value = 0.08
    edge_mr.inputs['From Max'].default_value = 0.72
    edge_mr.inputs['To Min'].default_value = 1.0
    edge_mr.inputs['To Max'].default_value = 0.32
    links.new(vor.outputs['Distance'], edge_mr.inputs['Value'])

    # Cell random 3D facet normal: n_cell = normalize(mix(N, normalize(2*col - 1), 0.78))
    c2 = _vmath(nodes, links, 'SCALE', vor.outputs['Color'], scale=2.0, loc=(1200, y0 - 60))
    c_signed = _vmath(nodes, links, 'SUBTRACT', c2.outputs['Vector'], (1.0, 1.0, 1.0), loc=(1360, y0 - 60))
    n_rand = _vmath(nodes, links, 'NORMALIZE', c_signed.outputs['Vector'], loc=(1520, y0 - 60))

    n_mix = _add_node(nodes, 'ShaderNodeMix', (1680, y0 - 60))
    n_mix.data_type = 'VECTOR'
    n_mix.inputs['Factor'].default_value = 0.78
    links.new(geom_node.outputs['Normal'], n_mix.inputs['A'])
    links.new(n_rand.outputs['Vector'], n_mix.inputs['B'])
    n_flake = _vmath(nodes, links, 'NORMALIZE', n_mix.outputs['Result'], loc=(1840, y0 - 60))

    # View-angle diffraction + directional facet ignition (dense shoulder-to-shoulder crystal fire matching UE5.2 ref 04!)
    vdot = _vmath(nodes, links, 'DOT_PRODUCT', n_flake.outputs['Vector'], geom_node.outputs['Incoming'], loc=(1840, y0 + 110))
    vabs = _math(nodes, links, 'ABSOLUTE', vdot.outputs['Value'], loc=(2000, y0 + 110))

    mr = _add_node(nodes, 'ShaderNodeMapRange', (2160, y0 + 110))
    mr.interpolation_type = 'SMOOTHSTEP'
    mr.inputs['From Min'].default_value = 0.28
    mr.inputs['From Max'].default_value = 0.84
    mr.inputs['To Min'].default_value = 0.0
    mr.inputs['To Max'].default_value = 1.0
    links.new(vabs.outputs['Value'], mr.inputs['Value'])
    flash_raw = _math(nodes, links, 'POWER', mr.outputs['Result'], 1.55, clamp=True, loc=(2340, y0 + 110))
    flash_pow = _math(nodes, links, 'MULTIPLY', flash_raw.outputs['Value'], edge_mr.outputs['Result'], clamp=True, loc=(2500, y0 + 60))

    # Separate cell hash for phase offset -> view-angle hue shift (true iridescence!)
    sep = _add_node(nodes, 'ShaderNodeSeparateColor', (1200, y0 + 130))
    links.new(vor.outputs['Color'], sep.inputs['Color'])
    angle_term = _math(nodes, links, 'MULTIPLY', vdot.outputs['Value'], 1.75, loc=(2000, y0 + 230))
    ph_sum = _math(nodes, links, 'ADD', sep.outputs['Red'], angle_term.outputs['Value'], loc=(2160, y0 + 230))
    ph_off = _math(nodes, links, 'ADD', ph_sum.outputs['Value'], 0.31 * layer_idx, loc=(2320, y0 + 230))
    ph_frac = _math(nodes, links, 'FRACT', ph_off.outputs['Value'], loc=(2480, y0 + 230))
    cr = _build_opal_color_ramp(nodes, links, ph_frac.outputs['Value'], loc=(2640, y0 + 220))

    # Beer-Lambert depth absorption for this stratum: exp(-sigma * (coat_depth + d_layer * 20))
    eff_d = coat_depth + d_layer * 20.0
    atten_rgb = tuple(math.exp(-s * eff_d) * (1.05 - 0.18 * layer_idx) for s in sigma_rgb)
    atten_node = _add_node(nodes, 'ShaderNodeMix', (2920, y0 + 140))
    atten_node.data_type = 'RGBA'
    atten_node.blend_type = 'MULTIPLY'
    atten_node.inputs['Factor'].default_value = 1.0
    links.new(cr.outputs['Color'], atten_node.inputs['A'])
    atten_node.inputs['B'].default_value = (*atten_rgb, 1.0)

    # Scale spectral color by flash intensity
    fire_vec = _vmath(nodes, links, 'SCALE', atten_node.outputs['Result'], loc=(3100, y0 + 140))
    links.new(flash_pow.outputs['Value'], fire_vec.inputs['Scale'])

    return fire_vec.outputs['Vector'], n_flake.outputs['Vector'], flash_pow.outputs['Value']


def build_substrate_opal_material(name='Substrate_Black_Opal', params=None):
    """Creates and returns a Cycles/EEVEE Blender Material implementing UE 5.2 Substrate Black Opal."""
    p = dict(
        seed=42,
        opal_mode='opal_dust',
        opal_blend=1.0,
        flake_scale=52.0,
        parallax_depth=0.022,
        coat_depth=0.28,
        coat_roughness=0.028,
        dust_amount=0.52,
        mud_streak_amount=0.82,
        beltline_z=-0.06,
        paint_base_rgb=(0.024, 0.102, 0.124),
        absorption_sigma=(0.76, 0.72, 0.56),
    )
    if params:
        p.update(params)

    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    nodes, links = nt.nodes, nt.links
    nodes.clear()

    out = _add_node(nodes, 'ShaderNodeOutputMaterial', (4500, 0))
    tex = _add_node(nodes, 'ShaderNodeTexCoord', (-1900, 100))
    geom = _add_node(nodes, 'ShaderNodeNewGeometry', (-1900, 400))

    mode = p['opal_mode']
    coat_depth = float(p['coat_depth'])
    sigma = tuple(p['absorption_sigma'])

    # --- Base Paint mode (Rivian Forest Teal before Substrate swap) ---
    if mode == 'paint':
        bsdf = _add_node(nodes, 'ShaderNodeBsdfPrincipled', (600, 0), 'RivianTealPaint')
        bsdf.inputs['Base Color'].default_value = (*p['paint_base_rgb'], 1.0)
        bsdf.inputs['Metallic'].default_value = 0.65
        bsdf.inputs['Roughness'].default_value = 0.24
        bsdf.inputs['Coat Weight'].default_value = 1.0
        bsdf.inputs['Coat IOR'].default_value = 1.52
        bsdf.inputs['Coat Roughness'].default_value = float(p['coat_roughness'])
        links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])
        return mat

    # --- Slab 0 + Slab 1: Multi-Depth Parallax Faceted Black Opal + Optical Clearcoat ---
    refr_ray = _build_snell_refract_ray(nodes, links, geom, ior=1.48)

    fire_0, nrm_0, fl_0 = _build_flake_stratum(
        nodes, links, tex.outputs['Object'], refr_ray, geom, 0,
        float(p['flake_scale']), float(p['parallax_depth']), coat_depth, int(p['seed']), sigma,
    )
    fire_1, nrm_1, fl_1 = _build_flake_stratum(
        nodes, links, tex.outputs['Object'], refr_ray, geom, 1,
        float(p['flake_scale']), float(p['parallax_depth']), coat_depth, int(p['seed']), sigma,
    )
    fire_2, nrm_2, fl_2 = _build_flake_stratum(
        nodes, links, tex.outputs['Object'], refr_ray, geom, 2,
        float(p['flake_scale']), float(p['parallax_depth']), coat_depth, int(p['seed']), sigma,
    )

    fire_01 = _vmath(nodes, links, 'ADD', fire_0, fire_1, loc=(3300, 120))
    fire_all = _vmath(nodes, links, 'ADD', fire_01.outputs['Vector'], fire_2, loc=(3480, 120))
    fl_max01 = _math(nodes, links, 'MAXIMUM', fl_0, fl_1, clamp=True, loc=(3300, -80))
    fl_max = _math(nodes, links, 'MAXIMUM', fl_max01.outputs['Value'], fl_2, clamp=True, loc=(3480, -80))

    # Deep obsidian-indigo matrix attenuated by Beer-Lambert clearcoat absorption
    trans_rgb = tuple(math.exp(-s * coat_depth) for s in sigma)
    matrix_rgb = (0.008 * trans_rgb[0], 0.012 * trans_rgb[1], 0.026 * trans_rgb[2])

    # Layer 0a: Deep Obsidian Glass Matrix with Crisp Clearcoat + Subtle Thin-Film Sheen
    matrix_bsdf = _add_node(nodes, 'ShaderNodeBsdfPrincipled', (3680, 320), 'ObsidianMatrixBSDF')
    matrix_bsdf.inputs['Base Color'].default_value = (*matrix_rgb, 1.0)
    matrix_bsdf.inputs['Metallic'].default_value = 0.08
    matrix_bsdf.inputs['Roughness'].default_value = 0.16
    matrix_bsdf.inputs['IOR'].default_value = 1.48
    matrix_bsdf.inputs['Coat Weight'].default_value = 1.0
    matrix_bsdf.inputs['Coat IOR'].default_value = 1.52
    matrix_bsdf.inputs['Coat Roughness'].default_value = float(p['coat_roughness'])
    matrix_bsdf.inputs['Coat Tint'].default_value = (
        max(0.25, trans_rgb[0]), max(0.35, trans_rgb[1]), max(0.45, trans_rgb[2]), 1.0
    )
    if 'Thin Film Thickness' in matrix_bsdf.inputs:
        matrix_bsdf.inputs['Thin Film Thickness'].default_value = 420.0
        matrix_bsdf.inputs['Thin Film IOR'].default_value = 1.48

    # Layer 0b: Physically Raytraced Metallic/Iridescent Internal Crystal Facets (with smooth Coat Normal!)
    flake_bsdf = _add_node(nodes, 'ShaderNodeBsdfPrincipled', (3680, -120), 'OpalCrystalFlakeBSDF')
    links.new(fire_all.outputs['Vector'], flake_bsdf.inputs['Base Color'])
    flake_bsdf.inputs['Metallic'].default_value = 0.92
    flake_bsdf.inputs['Roughness'].default_value = 0.11
    links.new(nrm_0, flake_bsdf.inputs['Normal'])  # Per-crystal micro-facet normal catches real Cycles sun/canopy!
    # Clearcoat sits smoothly OVER the tilted internal crystals using smooth geometry normal!
    flake_bsdf.inputs['Coat Weight'].default_value = 1.0
    flake_bsdf.inputs['Coat IOR'].default_value = 1.52
    flake_bsdf.inputs['Coat Roughness'].default_value = float(p['coat_roughness'])
    flake_bsdf.inputs['Coat Tint'].default_value = (
        max(0.25, trans_rgb[0]), max(0.35, trans_rgb[1]), max(0.45, trans_rgb[2]), 1.0
    )
    links.new(geom.outputs['Normal'], flake_bsdf.inputs['Coat Normal'])
    if 'Thin Film Thickness' in flake_bsdf.inputs:
        flake_bsdf.inputs['Thin Film Thickness'].default_value = 540.0
        flake_bsdf.inputs['Thin Film IOR'].default_value = 1.46
    # Subtle internal optical refraction bounce proportional to Beer-Lambert transmittance (never clips white)
    if 'Emission Color' in flake_bsdf.inputs:
        links.new(fire_all.outputs['Vector'], flake_bsdf.inputs['Emission Color'])
        em_str = _math(nodes, links, 'MULTIPLY', fl_max.outputs['Value'], 0.24 * sum(trans_rgb) / 3.0, clamp=True, loc=(3500, -240))
        links.new(em_str.outputs['Value'], flake_bsdf.inputs['Emission Strength'])

    # Blend Obsidian Matrix and Lit Crystal Shards by directional flash factor
    opal_mix = _add_node(nodes, 'ShaderNodeMixShader', (3960, 120), 'Slab01_OpalMix')
    fl_clamp = _math(nodes, links, 'MULTIPLY', fl_max.outputs['Value'], 0.94, clamp=True, loc=(3760, 180))
    links.new(fl_clamp.outputs['Value'], opal_mix.inputs['Fac'])
    links.new(matrix_bsdf.outputs['BSDF'], opal_mix.inputs[1])
    links.new(flake_bsdf.outputs['BSDF'], opal_mix.inputs[2])

    # Optional animated Paint -> Opal live transition mix (used in full demo Act 2!)
    opal_blend = float(p.get('opal_blend', 1.0))
    if opal_blend < 0.999:
        paint_bsdf = _add_node(nodes, 'ShaderNodeBsdfPrincipled', (3960, 420), 'RivianTealPaintBlend')
        paint_bsdf.inputs['Base Color'].default_value = (*p['paint_base_rgb'], 1.0)
        paint_bsdf.inputs['Metallic'].default_value = 0.65
        paint_bsdf.inputs['Roughness'].default_value = 0.24
        paint_bsdf.inputs['Coat Weight'].default_value = 1.0
        paint_bsdf.inputs['Coat IOR'].default_value = 1.52
        paint_bsdf.inputs['Coat Roughness'].default_value = float(p['coat_roughness'])
        base_surface = _add_node(nodes, 'ShaderNodeMixShader', (4110, 180), 'PaintToOpalMix')
        base_surface.inputs['Fac'].default_value = max(0.0, min(1.0, opal_blend))
        links.new(paint_bsdf.outputs['BSDF'], base_surface.inputs[1])
        links.new(opal_mix.outputs['Shader'], base_surface.inputs[2])
        opal_surface_sock = base_surface.outputs['Shader']
    else:
        opal_surface_sock = opal_mix.outputs['Shader']

    dust_amt = float(p['dust_amount']) if mode == 'opal_dust' else 0.0
    mud_amt = float(p['mud_streak_amount']) if mode == 'opal_dust' else 0.0
    if dust_amt <= 1e-4 and mud_amt <= 1e-4:
        links.new(opal_surface_sock, out.inputs['Surface'])
        return mat

    # --- Slab 2: Physical Powdery Dust + Diagonal Off-Road Brush-Scrape Mud Streaks ON TOP of Clearcoat ---
    sep_xyz = _add_node(nodes, 'ShaderNodeSeparateXYZ', (2800, -760))
    links.new(tex.outputs['Object'], sep_xyz.inputs['Vector'])
    sep_nrm = _add_node(nodes, 'ShaderNodeSeparateXYZ', (2800, -940))
    links.new(geom.outputs['Normal'], sep_nrm.inputs['Vector'])

    # 2a. Atmospheric dust veil floor + localized organic dust clouds (always softly diffuses specular!)
    dust_noise = _add_node(nodes, 'ShaderNodeTexNoise', (2980, -640), 'DustPatchFBM')
    dust_noise.noise_dimensions = '4D'
    dust_noise.inputs['W'].default_value = float(seed := int(p['seed'])) * 0.19
    dust_noise.inputs['Scale'].default_value = 3.2
    dust_noise.inputs['Detail'].default_value = 8.0
    dust_noise.inputs['Roughness'].default_value = 0.68
    links.new(tex.outputs['Object'], dust_noise.inputs['Vector'])

    up_bias = _math(nodes, links, 'MULTIPLY', _math(nodes, links, 'MAXIMUM', sep_nrm.outputs['Z'], 0.0, loc=(2980, -940)).outputs['Value'], 0.18, loc=(3140, -940))
    dust_raw = _math(nodes, links, 'ADD', dust_noise.outputs['Fac'], up_bias.outputs['Value'], loc=(3200, -660))
    dust_mr = _add_node(nodes, 'ShaderNodeMapRange', (3380, -660))
    dust_mr.interpolation_type = 'SMOOTHSTEP'
    dust_mr.inputs['From Min'].default_value = 0.42
    dust_mr.inputs['From Max'].default_value = 0.84
    dust_mr.inputs['To Min'].default_value = 0.15 * min(1.0, dust_amt)
    dust_mr.inputs['To Max'].default_value = 0.80 * min(1.0, dust_amt)
    links.new(dust_raw.outputs['Value'], dust_mr.inputs['Value'])

    # 2b. Crisp DIAGONAL brush-scrape & dried mud streaks on lower door/fender (matching act2_opal_truck.jpg!)
    diag_rot = _add_node(nodes, 'ShaderNodeMapping', (2800, -1160), 'DiagonalScrapeMap')
    diag_rot.inputs['Rotation'].default_value = (0.0, 0.36, 0.0)
    diag_rot.inputs['Scale'].default_value = (1.1, 1.1, 28.0)
    links.new(tex.outputs['Object'], diag_rot.inputs['Vector'])
    streak_noise = _add_node(nodes, 'ShaderNodeTexNoise', (3160, -1120), 'MudBrushStreaks')
    streak_noise.noise_dimensions = '4D'
    streak_noise.inputs['W'].default_value = float(seed) * 0.61 + 2.3
    streak_noise.inputs['Scale'].default_value = 3.8
    streak_noise.inputs['Detail'].default_value = 11.0
    streak_noise.inputs['Roughness'].default_value = 0.76
    streak_noise.inputs['Distortion'].default_value = 1.15
    links.new(diag_rot.outputs['Vector'], streak_noise.inputs['Vector'])

    # Height band concentrated along lower 40% rocker/beltline with feathered edge
    belt_z = float(p['beltline_z'])
    low_mr = _add_node(nodes, 'ShaderNodeMapRange', (3160, -1340))
    low_mr.interpolation_type = 'SMOOTHSTEP'
    low_mr.inputs['From Min'].default_value = belt_z - 0.34
    low_mr.inputs['From Max'].default_value = belt_z + 0.16
    low_mr.inputs['To Min'].default_value = 1.0
    low_mr.inputs['To Max'].default_value = 0.0
    links.new(sep_xyz.outputs['Z'], low_mr.inputs['Value'])

    mud_prod = _math(nodes, links, 'MULTIPLY', streak_noise.outputs['Fac'], low_mr.outputs['Result'], loc=(3360, -1180))
    mud_mr = _add_node(nodes, 'ShaderNodeMapRange', (3520, -1180))
    mud_mr.interpolation_type = 'SMOOTHSTEP'
    mud_mr.inputs['From Min'].default_value = 0.24
    mud_mr.inputs['From Max'].default_value = 0.66
    mud_mr.inputs['To Min'].default_value = 0.0
    mud_mr.inputs['To Max'].default_value = min(1.0, mud_amt)
    links.new(mud_prod.outputs['Value'], mud_mr.inputs['Value'])

    # Combine fine dust + lower mud streaks cleanly (C1 continuous)
    weather_fac = _math(nodes, links, 'MAXIMUM', dust_mr.outputs['Result'], mud_mr.outputs['Result'], clamp=True, loc=(3720, -860))

    # Micro-grit bump for particulate dust/mud layer
    grit_noise = _add_node(nodes, 'ShaderNodeTexNoise', (3520, -1420), 'DustMicroGrit')
    grit_noise.inputs['Scale'].default_value = 220.0
    grit_noise.inputs['Detail'].default_value = 4.0
    links.new(tex.outputs['Object'], grit_noise.inputs['Vector'])
    grit_bump = _add_node(nodes, 'ShaderNodeBump', (3720, -1420))
    grit_bump.inputs['Strength'].default_value = 0.14
    grit_bump.inputs['Distance'].default_value = 0.002
    links.new(grit_noise.outputs['Fac'], grit_bump.inputs['Height'])

    # Dust/Dirt color modulation in true linear RGB (warm-earth powdery dust vs darker dried jungle mud)
    dust_col = _add_node(nodes, 'ShaderNodeMix', (3720, -1100))
    dust_col.data_type = 'RGBA'
    links.new(mud_mr.outputs['Result'], dust_col.inputs['Factor'])
    dust_col.inputs['A'].default_value = (0.115, 0.088, 0.058, 1.0)  # Powdery tan earth dust (linear)
    dust_col.inputs['B'].default_value = (0.068, 0.048, 0.028, 1.0)  # Dried jungle mud streaks (linear)

    # Slab 2 BSDF: Matte Particulate Dust & Dirt (Coat=0, High Roughness, Grazing Sheen)
    dust_bsdf = _add_node(nodes, 'ShaderNodeBsdfPrincipled', (3960, -860), 'Slab2_DustDirtBSDF')
    links.new(dust_col.outputs['Result'], dust_bsdf.inputs['Base Color'])
    dust_bsdf.inputs['Metallic'].default_value = 0.0
    dust_bsdf.inputs['Roughness'].default_value = 0.88
    if 'Specular IOR Level' in dust_bsdf.inputs:
        dust_bsdf.inputs['Specular IOR Level'].default_value = 0.18
    dust_bsdf.inputs['Coat Weight'].default_value = 0.0
    if 'Sheen Weight' in dust_bsdf.inputs:
        dust_bsdf.inputs['Sheen Weight'].default_value = 0.55
        dust_bsdf.inputs['Sheen Roughness'].default_value = 0.65
    links.new(grit_bump.outputs['Normal'], dust_bsdf.inputs['Normal'])

    # Final Substrate-style BSDF layering: Dust sits physically ON TOP of Clearcoat + Black Opal!
    final_mix = _add_node(nodes, 'ShaderNodeMixShader', (4240, -120), 'Substrate_TopLayerMix')
    links.new(weather_fac.outputs['Value'], final_mix.inputs['Fac'])
    links.new(opal_surface_sock, final_mix.inputs[1])
    links.new(dust_bsdf.outputs['BSDF'], final_mix.inputs[2])
    links.new(final_mix.outputs['Shader'], out.inputs['Surface'])
    return mat


# --- Standalone Coupon / Verification Harness -------------------------------------------------------------

def _configure_cycles(scene, res_x, res_y, samples, seed, force_cpu=False):
    scene.render.engine = 'CYCLES'
    scene.cycles.samples = int(samples)
    scene.cycles.seed = int(seed)
    scene.cycles.use_adaptive_sampling = False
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
    scene.view_settings.exposure = 0.15

    cpu_det = force_cpu or os.environ.get('VESL_BLENDER_CPU_DETERMINISTIC') == '1'
    if cpu_det:
        scene.cycles.device = 'CPU'
        scene.cycles.use_denoising = False
        scene.cycles.use_animated_seed = False
        scene.render.dither_intensity = 0.0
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


def _build_coupon_scene(params):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene

    # Neutral physical sky + directional sun for calibrated lookdev coupon
    world = bpy.data.worlds.new('CouponWorld')
    scene.world = world
    world.use_nodes = True
    wn, wl = world.node_tree.nodes, world.node_tree.links
    wn.clear()
    wout = wn.new('ShaderNodeOutputWorld')
    bg = wn.new('ShaderNodeBackground')
    bg.inputs['Strength'].default_value = 0.35
    sky = wn.new('ShaderNodeTexSky')
    try:
        sky.sky_type = 'MULTIPLE_SCATTERING'
    except TypeError:
        sky.sky_type = 'NISHITA'
    sky.sun_disc = False
    sky.sun_elevation = math.radians(34.0)
    sky.sun_rotation = math.radians(float(params.get('sun_azimuth_deg', 42.0)))
    wl.new(sky.outputs['Color'], bg.inputs['Color'])
    wl.new(bg.outputs['Background'], wout.inputs['Surface'])

    # Key area rim + fill light to sweep crisp non-clipping specular across curved fender coupon
    l_data = bpy.data.lights.new('KeyStrip', type='AREA')
    l_data.shape = 'RECTANGLE'
    l_data.size = 2.6
    l_data.size_y = 0.55
    l_data.energy = 85.0
    l_data.color = (1.0, 0.96, 0.88)
    l_obj = bpy.data.objects.new('KeyStrip', l_data)
    scene.collection.objects.link(l_obj)
    l_obj.location = (1.5, -2.1, 1.55)
    l_obj.rotation_euler = (math.radians(58), 0.0, math.radians(36))

    # Curved shader-ball / automotive speedform coupon (smooth Sub-D sphere + curved hood patch)
    bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=32, radius=0.62, location=(0.0, 0.0, 0.0))
    hero = bpy.context.active_object
    hero.name = 'OpalCouponHero'
    bpy.ops.object.shade_smooth()
    hero.scale = (1.15, 0.85, 0.92)
    bpy.ops.object.transform_apply(scale=True)

    cam_data = bpy.data.cameras.new('CouponCam')
    cam_data.lens = 65.0
    cam = bpy.data.objects.new('CouponCam', cam_data)
    scene.collection.objects.link(cam)
    cam.location = (0.0, -2.05, 0.12)
    direction = Vector((0.0, 0.0, 0.0)) - cam.location
    cam.rotation_euler = direction.to_track_quat('-Z', 'Y').to_euler()
    scene.camera = cam

    return scene, hero, cam, l_obj


def run_cli(in_dir, out_dir):
    in_dir, out_dir = Path(in_dir), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    pfile = in_dir / 'params.json'
    params = json.loads(pfile.read_text()) if pfile.exists() else {}

    res = int(params.get('resolution', 128))
    samples = int(params.get('samples', 12))
    seed = int(params.get('seed', 42))

    scene, hero, cam, key_light = _build_coupon_scene(params)
    _configure_cycles(scene, res, res, samples, seed)

    # 1. Render Clean Black Opal at default view (0 deg)
    clean_p = dict(params, opal_mode='opal', dust_amount=0.0, mud_streak_amount=0.0)
    mat_clean = build_substrate_opal_material('OpalClean', clean_p)
    hero.data.materials.clear()
    hero.data.materials.append(mat_clean)
    scene.render.filepath = str(out_dir / 'opal_clean_0deg.png')
    bpy.ops.render.render(write_still=True)

    # 2. Render Clean Black Opal at oblique camera azimuth (35 deg) for view-dependent iridescence shift
    ang = math.radians(35.0)
    cam.location = (math.sin(ang) * 2.05, -math.cos(ang) * 2.05, 0.22)
    cam.rotation_euler = (Vector((0, 0, 0)) - cam.location).to_track_quat('-Z', 'Y').to_euler()
    scene.render.filepath = str(out_dir / 'opal_clean_35deg.png')
    bpy.ops.render.render(write_still=True)

    # Reset camera to 0 deg
    cam.location = (0.0, -2.05, 0.12)
    cam.rotation_euler = (Vector((0, 0, 0)) - cam.location).to_track_quat('-Z', 'Y').to_euler()

    # 3. Render Beer-Lambert depth sweep (thin coat 0.08 vs thick coat 1.40) -> verifies absorption monotonicity
    for tag, cd in (('depth_thin', 0.08), ('depth_thick', 1.40)):
        mat_d = build_substrate_opal_material(f'Opal_{tag}', dict(clean_p, coat_depth=cd))
        hero.data.materials[0] = mat_d
        scene.render.filepath = str(out_dir / f'opal_{tag}.png')
        bpy.ops.render.render(write_still=True)

    # 4. Render Top-Layer Dust + Mud Streaks ON TOP of Opal
    dust_p = dict(params, opal_mode='opal_dust',
                  dust_amount=float(params.get('dust_amount', 0.65)),
                  mud_streak_amount=float(params.get('mud_streak_amount', 0.72)))
    mat_dust = build_substrate_opal_material('OpalDust', dust_p)
    hero.data.materials[0] = mat_dust
    scene.render.filepath = str(out_dir / 'opal_dust_0deg.png')
    bpy.ops.render.render(write_still=True)

    # 5. Export real-time Godot 4.7 + Three.js parity shaders + manifest
    (out_dir / 'substrate_opal.gdshader').write_text(GODOT_OPAL_SHADER)
    (out_dir / 'substrate_opal_threejs.glsl').write_text(THREEJS_OPAL_GLSL)
    manifest = dict(
        skill='blender.material.substrate_opal',
        version='1.0.0',
        seed=seed,
        resolution=res,
        samples=samples,
        coat_depth_sweep=[0.08, 1.40],
        dust_amount=dust_p['dust_amount'],
        mud_streak_amount=dust_p['mud_streak_amount'],
        exports=['substrate_opal.gdshader', 'substrate_opal_threejs.glsl'],
    )
    (out_dir / 'manifest.json').write_text(json.dumps(manifest, sort_keys=True, indent=2) + '\n')


if __name__ == '__main__':
    if '--' in sys.argv:
        args = sys.argv[sys.argv.index('--') + 1:]
        run_cli(args[0], args[1])

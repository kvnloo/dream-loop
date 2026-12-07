shader_type spatial;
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

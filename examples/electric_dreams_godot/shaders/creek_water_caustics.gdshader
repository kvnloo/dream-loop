shader_type spatial;
render_mode blend_mix, depth_draw_opaque, cull_disabled, diffuse_burley, specular_schlick_ggx;

// Interactive Creek Water with Dynamic Vehicle Wake Ripples + RGB-Dispersed Voronoi Caustics
uniform vec3 deep_color : source_color = vec3(0.025, 0.068, 0.062);
uniform vec3 shallow_color : source_color = vec3(0.08, 0.18, 0.15);
uniform vec3 wake_center = vec3(0.0, 0.0, 12.0);
uniform float wake_strength = 0.0;
uniform float flow_speed = 0.75;

varying vec3 v_world_pos;

float hash21(vec2 p) {
	p = fract(p * vec2(123.34, 456.21));
	p += dot(p, p + 45.32);
	return fract(p.x * p.y);
}

float voronoi_caustic(vec2 uv) {
	vec2 g = floor(uv);
	vec2 f = fract(uv);
	float md = 8.0;
	for (int y = -1; y <= 1; y++) {
		for (int x = -1; x <= 1; x++) {
			vec2 o = vec2(float(x), float(y));
			float h = hash21(g + o);
			vec2 r = o + 0.5 + 0.42 * sin(TIME * 1.4 + 6.2831 * vec2(h, fract(h * 17.3))) - f;
			md = min(md, dot(r, r));
		}
	}
	return pow(clamp(1.0 - sqrt(md), 0.0, 1.0), 3.0);
}

void vertex() {
	vec3 wp = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
	float flow_wave = 0.022 * sin(wp.z * 2.1 - TIME * 2.8) * cos(wp.x * 1.8 + TIME * 1.6);
	float d_wake = length(wp.xz - wake_center.xz);
	float ripple = sin(d_wake * 4.8 - TIME * 9.5) * exp(-d_wake * 0.28) * 0.11 * wake_strength;
	VERTEX.y += flow_wave + ripple;
	v_world_pos = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
}

void fragment() {
	vec2 uv = v_world_pos.xz * 0.72 + vec2(0.0, -TIME * flow_speed * 0.35);
	// Chromatic RGB dispersion caustics
	float cr = voronoi_caustic(uv + vec2(0.025, 0.0));
	float cg = voronoi_caustic(uv);
	float cb = voronoi_caustic(uv - vec2(0.025, 0.015));
	vec3 caustics = vec3(cr * 1.05, cg * 0.96, cb * 0.78) * 0.42;

	float d_wake = length(v_world_pos.xz - wake_center.xz);
	float wake_ring = pow(max(0.0, sin(d_wake * 4.8 - TIME * 9.5)), 2.0) * exp(-d_wake * 0.24) * wake_strength;
	float foam = clamp(wake_ring * 0.95 + smoothstep(0.62, 0.95, cg) * 0.15, 0.0, 1.0);

	float fresnel = pow(1.0 - max(dot(normalize(NORMAL), normalize(VIEW)), 0.0), 4.0);
	vec3 water_col = mix(deep_color, shallow_color, 0.45 + 0.35 * fresnel) + caustics;
	ALBEDO = mix(water_col, vec3(0.86, 0.92, 0.90), foam * 0.75);
	ROUGHNESS = mix(0.05, 0.48, foam);
	SPECULAR = 0.85;
	ALPHA = mix(0.76, 0.96, clamp(fresnel + foam, 0.0, 1.0));
}

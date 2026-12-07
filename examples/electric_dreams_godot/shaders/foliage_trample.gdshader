shader_type spatial;
render_mode blend_mix, depth_draw_opaque, cull_disabled, diffuse_burley, specular_schlick_ggx;

// Root-pivoted deformable jungle fern shader with real-time vehicle trample & wind sway
uniform vec3 leaf_dark : source_color = vec3(0.045, 0.145, 0.032);
uniform vec3 leaf_sun : source_color = vec3(0.16, 0.34, 0.065);
uniform vec3 trample_pos = vec3(0.0, -50.0, 0.0);
uniform vec3 trample_vel = vec3(0.0, 0.0, 0.0);
uniform float trample_radius = 2.6;

varying float v_height_frac;

void vertex() {
	vec3 root_world = (MODEL_MATRIX * vec4(0.0, 0.0, 0.0, 1.0)).xyz;
	float h = clamp(VERTEX.y / 1.15, 0.0, 1.0);
	v_height_frac = h;
	float stiff = h * h;

	// Ambient jungle canopy breeze
	float wind = sin(TIME * 2.1 + root_world.x * 0.7 + root_world.z * 0.5) * 0.08 * stiff;

	// Directional root-pivoted trample bend away from Rivian R1T chassis/wheels
	vec2 delta = root_world.xz - trample_pos.xz;
	float dist = length(delta);
	float push = smoothstep(trample_radius, 0.35, dist) * stiff;
	vec2 dir = dist > 0.001 ? normalize(delta + trample_vel.xz * 0.25) : vec2(1.0, 0.0);

	// Preserve stem length by bowing downward as frond deflects outward
	VERTEX.x += dir.x * push * 0.85 + wind;
	VERTEX.z += dir.y * push * 0.85;
	VERTEX.y -= push * 0.36;
}

void fragment() {
	ALBEDO = mix(leaf_dark, leaf_sun, clamp(v_height_frac * 0.85 + 0.15, 0.0, 1.0));
	ROUGHNESS = 0.36;
	BACKLIGHT = vec3(0.24, 0.48, 0.09);
}

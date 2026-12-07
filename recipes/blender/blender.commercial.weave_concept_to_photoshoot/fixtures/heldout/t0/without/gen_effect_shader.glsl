#version 300 es
precision highp float;

// Figma Weave Gen Effect -> ComfyUI GLSL ES 3.00 Preset: halation_film
//@uniform float halation_strength min=0.0 max=1.0 default=0.3600 step=0.01
//@uniform float chroma_shift min=0.0 max=0.02 default=0.0045 step=0.0005
//@uniform float scanline_mix min=0.0 max=1.0 default=0.0000 step=0.01
//@uniform float vignette_power min=0.0 max=1.5 default=0.4200 step=0.02
//@uniform float warm_grade min=-0.5 max=0.5 default=0.1600 step=0.02

uniform sampler2D u_image;
uniform vec2 u_resolution;
uniform float halation_strength;
uniform float chroma_shift;
uniform float scanline_mix;
uniform float vignette_power;
uniform float warm_grade;

in vec2 v_uv;
out vec4 fragColor;

void main() {
    vec2 center = v_uv - vec2(0.5);
    float r2 = dot(center, center);
    vec2 shift = center * chroma_shift * (0.6 + r2 * 2.5);

    float cr = texture(u_image, clamp(v_uv + shift, 0.0, 1.0)).r;
    float cg = texture(u_image, v_uv).g;
    float cb = texture(u_image, clamp(v_uv - shift, 0.0, 1.0)).b;
    vec3 col = vec3(cr, cg, cb);

    // Highlight halation scatter kernel
    vec2 px = 2.0 / max(u_resolution, vec2(1.0));
    vec3 bloom = (
        texture(u_image, clamp(v_uv + vec2(px.x, 0.0), 0.0, 1.0)).rgb +
        texture(u_image, clamp(v_uv - vec2(px.x, 0.0), 0.0, 1.0)).rgb +
        texture(u_image, clamp(v_uv + vec2(0.0, px.y), 0.0, 1.0)).rgb +
        texture(u_image, clamp(v_uv - vec2(0.0, px.y), 0.0, 1.0)).rgb
    ) * 0.25;
    float hi = max(0.0, dot(bloom, vec3(0.2126, 0.7152, 0.0722)) - 0.62);
    col += bloom * vec3(1.12, 0.86, 0.72) * hi * halation_strength * 1.4;

    // Color temperature trim
    col.r *= (1.0 + warm_grade * 0.35);
    col.b *= (1.0 - warm_grade * 0.30);

    // Optional CRT scanline modulation
    float scan = 0.85 + 0.15 * sin(v_uv.y * u_resolution.y * 3.14159265);
    col *= mix(1.0, scan, scanline_mix);

    // Optical corner vignette
    float vig = clamp(1.0 - r2 * vignette_power * 1.65, 0.22, 1.0);
    col *= vig;

    fragColor = vec4(clamp(col, 0.0, 1.0), 1.0);
}

// UE 5.2 Electric Dreams Substrate Black Opal fragment core for Three.js ShaderMaterial / TSL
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

# Craft Reference: WebGPU & Three.js TSL Shader Craft

Executable VESL module: [`threejs.shader.webgpu_tsl_craft`](../../recipes/threejs/threejs.shader.webgpu_tsl_craft/SKILL.md)  
CLI linter & limit planner: [`scripts/webgpu_tsl_craft.py`](../../scripts/webgpu_tsl_craft.py)

> **Attribution:** Synthesized from `dgreenheck/webgpu-claude-skill` (`af2319bd`) — `skills/webgpu-threejs-tsl/{SKILL,REFERENCE}.md`, `docs/{core-concepts,materials,compute-shaders,post-processing,wgsl-integration,device-loss,limits-and-features}.md`, and `.cursor/rules/`.

## 1. Non-Negotiable WebGPU / TSL Lifecycle Invariants

1. **WebGPU entry point:** Always import `import * as THREE from 'three/webgpu'` and TSL nodes from `'three/tsl'`. Mixing `'three'` with `WebGPURenderer` or `*NodeMaterial` breaks node compilation.
2. **Async init before compute:** Call `await renderer.init()` once at startup, then execute compute dispatches synchronously with `renderer.compute(node)`. Never use `computeAsync()` (deprecated since r181).
3. **`RenderPipeline` over `PostProcessing` (r183+):** Use `new THREE.RenderPipeline(renderer)` and invoke `renderPipeline.render()` in the frame loop — never call `renderer.render(scene, camera)` alongside an active `RenderPipeline`.
4. **Device loss recovery without deadlock:** Attach `renderer.backend.device.lost.then((info) => ...)` to dispose and re-init on `info.reason === 'unknown'`. **Never `await device.lost`** — it hangs indefinitely during normal execution.

## 2. Critical TSL Node-Graph Pitfalls

- **Silent scalar reassignment bug inside `If()` / `Loop()`:** TSL intercepts node property setters (`vec.y = v`) and method calls (`.assign(v)`), **not** JavaScript variable reassignment (`let x = ...; If(cond, () => { x = x.add(1); })`). That pattern silently discards the conditional branch! Always use:
  - `select(condition, trueVal, falseVal)` for inline conditionals,
  - `const x = float(0).toVar(); If(cond, () => { x.assign(x.add(1)); });` for mutable scalars, or
  - direct `buffer.element(index).assign(...)` writes.
- **`Fn()` parameter destructuring:** Multi-argument TSL functions must destructure an array (`Fn(([a, b]) => ...)`) or options object (`Fn(({ a, b }) => ...)`). Bare `Fn((a, b) => ...)` misbinds inputs.
- **Method chaining over JS operators:** Always chain `.add()/.sub()/.mul()/.div()` on TSL nodes rather than JS `+ - * /`.
- **Version breakages (r178–r183):**
  - `PI2` -> `TWO_PI`
  - `transformedNormalView` / `transformedNormalWorld` -> `normalView` / `normalWorld`
  - `dof(colorNode, viewZNode, focusDistance, focalLength, bokehScale)` (r181+ positional; old options object is broken)
  - `gaussianBlur` `resolution` -> scalar `resolutionScale` (r180+)

## 3. PBR Node-Material & Selective Bloom Invariants

- **Physical properties require `MeshPhysicalNodeMaterial`:** Assigning `clearcoatNode`, `transmissionNode`, `thicknessNode`, `iorNode`, `iridescenceNode`, `sheenNode`, `anisotropyNode`, or `dispersionNode` to `MeshStandardNodeMaterial` is invalid.
- **Transparency flag parity:** Any material using `opacityNode` or `opacity < 1.0` must set `material.transparent = true`.
- **Physical plausibility:**
  - `roughness` and `metalness` strictly in `[0.0, 1.0]`; avoid ambiguous scalar mid-metalness (`0.15..0.85`) unless driven by a texture mask.
  - Transmissive glass/liquids (`transmission > 0`) must be dielectrics (`metalness <= 0.05`) with positive `thickness` and `ior` in `[1.0, 2.5]`.
  - Keep linear dielectric base albedo `<= 0.92` to stay clean under [`scripts/blowout_gate.py`](../../scripts/blowout_gate.py).
- **Selective bloom via MRT:** Route `scenePass.setMRT(mrt({ output, emissive }))` and bloom only `scenePass.getTextureNode('emissive')` so white non-emissive surfaces do not blow out.

## 4. WebGPU Device Limits & WGSL Buffer Alignment

WebGPU gives **guaranteed minimum defaults**, not adapter maximums, unless `requiredLimits` is explicitly passed to `new THREE.WebGPURenderer({ requiredLimits })`:

| Limit | Default Minimum | Note |
| --- | --- | --- |
| `maxBufferSize` | 256 MiB | Total single GPU buffer ceiling |
| `maxStorageBufferBindingSize` | 128 MiB | Most common compute bottleneck |
| `maxStorageBuffersPerShaderStage` | 8 | Combined read-only (`attributeArray`) + read-write (`instancedArray`) |
| `maxComputeInvocationsPerWorkgroup` | 128 | Product of workgroup `[x, y, z]` dims |

In WGSL storage layout (`std430`), `vec3<f32>` aligns to **16 bytes** (not 12). Run `scripts/webgpu_tsl_craft.py tsl_bundle.json --out-dir out/` to verify shader idioms, PBR bounds, exact aligned buffer sizes, and emit a clean `normalized_tsl_header.js`.

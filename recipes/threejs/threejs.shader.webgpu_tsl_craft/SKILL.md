---
name: threejs-shader-webgpu-tsl-craft
id: threejs.shader.webgpu_tsl_craft
version: 1.0.0
level: 1
domain: threejs
runtime: python3.12
requires: []
---

# WebGPU / Three.js TSL Shader Craft Validator & Spec Compiler (L1)

Distilled from `dgreenheck/webgpu-claude-skill` (`skills/webgpu-threejs-tsl/`) into a deterministic static TSL/WebGPU idiom checker, PBR material/uniform validator, and WebGPU storage-limit planner for `@director`.

## Enforced Craft Invariants

1. **WebGPU Entry & Lifecycle Discipline**: Requires `three/webgpu` + `three/tsl` imports, `await renderer.init()` before `renderer.compute()`, `THREE.RenderPipeline` (r183+, replacing deprecated `PostProcessing`) with `renderPipeline.render()`, and non-blocking `device.lost.then(...)` (bans `await device.lost`).
2. **TSL Node-Graph Safety**: Catches the silent JS scalar reassignment bug inside `If()` / `Loop()` (must use `.toVar()` + `.assign()`, `select()`, or direct buffer `.assign()`), deprecated r178+ symbols (`PI2`, `transformedNormalView/World`), deprecated `computeAsync()`, broken pre-r181 `dof()` object syntax, and malformed `Fn()` parameter destructuring.
3. **PBR Material & Physical Property Invariants**: Enforces `MeshPhysicalNodeMaterial` for `clearcoat`/`transmission`/`iridescence`/`sheen`/`ior`/`anisotropy`/`dispersion`, `transparent = true` whenever `opacityNode` or `opacity < 1` is active, dielectric-only transmission (`metalness <= 0.05`), bounded roughness/metalness/IOR, and typed uniform ranges.
4. **WebGPU Device Limit Budgeting**: Computes WGSL-aligned storage buffer byte sizes (`vec3` = 16-byte stride) and fails when buffers or workgroups exceed WebGPU guaranteed minimums (128 MiB storage binding, 256 MiB max buffer, 8 storage buffers/stage, 128 workgroup invocations) without explicit `requiredLimits`.

## Call Example

```bash
python3 impl/webgpu_tsl_craft.py <in_dir> <out_dir>
```

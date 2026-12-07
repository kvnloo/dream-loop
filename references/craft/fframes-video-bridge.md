# Craft Reference: Programmatic Video & `fframes` Bridge (Blender -> Rust Assembly)

Domain pack: [`references/domains/video-fframes.md`](../domains/video-fframes.md)  
Upstream pre-production bridge: [`screenwriting-shot-grammar.md`](screenwriting-shot-grammar.md) · [`motion-curve-doctrine.md`](motion-curve-doctrine.md)

> **Attribution:** Distilled from `mrsarac/awesome-fframes` (`03eb79bf`, ecosystem index of Rust crates, Python bindings `fframes-py`, audio scoring `slabkit-rs`, motion components `fframes-components`, and camera/beat-tracking showcases `ff-tracking`/`ff-unmute`) and its linked official skill `dmtrKovalenko/fframes@8309eb9c` (`skills/fframes-video/{SKILL.md,references/{api,audio,3d,captions,design}.md}`).

## 1. Why Bridge Blender / Three.js Renders into `fframes`

Blender Cycles and Three.js WebGPU excel at photoreal hero plates, PBR look-dev, and complex 3D camera geometry, whereas Rust [`fframes`](https://github.com/dmtrKovalenko/fframes) (Skia GPU + SVG + sample-accurate audio mixing + `ffmpeg`) excels at **frame-exact typography, vector HUDs, captions, beat-synced compositing, and 10x faster deterministic multi-threaded MP4 assembly**. Splitting responsibilities avoids slow Blender compositing of crisp vector type and avoids brittle bash/ffmpeg concat scripts:

| Layer | Best Tool | Handoff Artifact |
| --- | --- | --- |
| Story & shot timing | [`screenwriting_shot_grammar.py`](../../scripts/screenwriting_shot_grammar.py) | `shot_plan.json`, `director_recipe_bridge.json`, `shots_table.md` |
| Motion curves & seam timings | [`motion_curve_doctrine.py`](../../scripts/motion_curve_doctrine.py) | `blender_fcurves.json`, `seam_ledger_compiled.json` |
| Photoreal 3D plates / contact sheets | Blender Cycles (offloaded to a remote GPU render node or cloud worker for multi-frame batches) | Lossless PNG/EXR sequences or full-range BT.709 intermediate clips per CamelCase scene |
| Real-time WebGL/WebGPU shader plates | Three.js WebGPU + [`webgpu_tsl_craft.py`](../../scripts/webgpu_tsl_craft.py) | Deterministic `renderAt(t)` frame plates (or `fframes::three_d` wgpu insets for lightweight product shots) |
| Final compositing, typography, captions, audio & encode | Rust `fframes` (`--release`, Skia Metal/Vulkan) | Verified MP4 + `inspect --pops` + `strip` + `audio analyze` receipts |

## 2. Deterministic Asset & Scene Handoff Rules

1. **CamelCase Scene Parity:** Keep identical CamelCase scene IDs (`ClayHook`, `LookdevProof`, `SplitPayoff`) across `shot_plan.json`, Blender output directories, and Rust `impl Scene` structs (or `fn name(&self) -> &'static str`) so CLI addressing (`LookdevProof@1.5s`, `SplitPayoff@end`) stays 1:1.
2. **Runtime Media Loading over Macro Bloat:** Load rendered Blender/Three.js plates and stereo audio at runtime via `MediaDirectory::read_folder("plates")?` + `CombinedMediaProvider` rather than embedding multi-megabyte assets with `include_media_dir!` (note: `include_media_dir!` downmixes audio to mono unless `, stereo` is passed).
3. **Frame-Exact Clip Slicing Inside Rust:** Reference plates via `fframes::Clip::new("scene_plate.mp4", start..end)` or synced frames (`frame.video_frame_at(ctx, file, sec, None)`). Do **not** chain external `ffmpeg` concat demuxers between scenes (which drop frames across H.264 boundaries); let `fframes` assemble every scene, transition, and audio track from a single deterministic clock.
4. **Fractional-Rate Source Sync:** `Video::FPS` is an integer (`30` or `60`). When matching `30000/1001` reference footage, map cuts in integer source frames and compute source-time uniforms via `source_frame * fps_den / fps_num` rather than drifting wall-clock floats.
5. **No Zero-Sized Animated SVG Primitives:** Never animate `<rect width>` or `<circle r>` from `0.0` (invalid SVG, flagged by `inspect`); start from `0.5` hairline or wrap static decoration in `<g opacity={...}>` so `svgr!` keeps its compile-time static subtree cache.
6. **Inline Static Timelines & Zero Per-Frame Allocations:** Use `frame.animate(fframes::timeline!(...))` directly on `svgr!` attributes for fixed curves (lifted into cached statics), and pre-build `Captions`, `Shader`, `ThreeD::Scene` (shared via `Arc`), and `OnceLock` text measurements in constructors — never parse JSON, read files, or allocate meshes inside `render_frame` (which runs out-of-order across threads).
7. **Built-in `fframes::three_d` Tone-Mapping Note:** When using `fframes::three_d` (wgpu) for lightweight 3D insets alongside Blender plates, remember `ToneMapping::Neutral` crushes dark sRGB colors below `#505050` toward black/blue; use `ToneMapping::Aces` with `.exposure(1.3..1.6)` for dark products or `ToneMapping::Linear` for exact hex brand plates, and use `Background::Transparent` + `Material::shadow_catcher` to sit cleanly on SVG grounds.

## 3. Pre-Encode Verification Loop (Zero Slop Gate)

Run the fast diagnostic cycle on the release binary before exporting a full film:

1. `cargo run --release -- timeline` — verify exact scene durations, frame counts, and audio track placement against `shot_plan.json`.
2. `cargo run --release -- inspect --fail-on warning --pops` — catch missing glyphs, edge-clipped text, zero-size SVG primitives, and single-frame pop artifacts across every frame.
3. `cargo run --release -- strip <Scene> -n 12` & `onion "<Scene>@0..<Scene>@1s" -n 6` — visually audit easing trajectories, stagger overlap, and seam frames (`Scene@end` + next scene frame 0).
4. `cargo run --release -- audio analyze --waveform audio_qa.png` — enforce `-14 LUFS` integrated (web/social), `<= -1.0 dBTP` true peak, `0` clipped samples, `4–10 LU` loudness range, and `duck_under_voice()` (`-12 dB` default) synced to visual cue constants.
5. Check `stderr` after every command for `WARN` / `ERROR` lines (shader compile failures, video decode skips, encoder fallback), because `inspect` validates the SVG tree without executing SkSL/Shadertoy shaders.

## 4. Curated Ecosystem References (`awesome-fframes`)

- **Core engine & CLI:** `dmtrKovalenko/fframes` (`cargo-fframes`, Skia Metal/Vulkan backend, `fframes::three_d`, `fframes::captions`, `fframes::Shader`)
- **Python bridge:** `Scr44gr/fframes-py` (typed Python bindings for scripted scene prototyping)
- **Procedural Rust audio:** `nooga/slabkit-rs` (deterministic Rust scoring synced to timeline constants)
- **Reusable motion & camera studies:** `Bilaal0x/fframes-components`, `wtfsayo/claude-reel` (MIT springs/blur/type), `mrsarac/ff-tracking` & `mrsarac/ff-unmute` (virtual camera + beat tracking)

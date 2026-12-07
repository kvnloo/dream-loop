# Domain Pack: Video & Motion (`fframes` / `fframestudio` & Browser Films)

When to load: generating, fixing, or iterating product demos, launch reels, pitch films, or WebGL/browser films built with [`fframestudio`](https://github.com/kvnloo/fframestudio) (`fframes`), Canvas/Three.js renders, or mixed media.

## Contents

- [1. Pre-flight & Reference Locking](#1-pre-flight--reference-locking)
- [2. Deterministic Capture & `fframes` Pipeline Rules](#2-deterministic-capture--fframes-pipeline-rules)
- [3. Pacing, Legibility & Audio Standards](#3-pacing-legibility--audio-standards)
- [4. People & Character Animation](#4-people--character-animation)
- [5. Mandatory Pre-Send Video Gate](#5-mandatory-pre-send-video-gate)

---

## 1. Pre-flight & Reference Locking

- **Lock the bar film and shot table first:** Open the named reference at full native resolution (`yt-dlp` best quality or raw source) before writing code or scenes. Write `SHOTS.md` (beat timings, camera/framing, copy) and `LOCKS.md` (approved scenes/elements that must survive untouched).
- **Match a single still before rendering motion:** Compare a clean keyframe against the reference on a `REFERENCE | PARENT | CANDIDATE` contact sheet (via `scripts/compare_sheet.py`). Never run a multi-minute video encode until the static frame style passes inspection.
- **Re-score the reference in every blind round:** Judge candidate improvement relative to the reference in the same round, because absolute rubric scores drift across critic sessions.
- **Keep approved scenes frozen on surgical fixes:** When owner feedback says `"mostly good, fix X"`, apply surgical edits only and diff-prove untouched beats stay `>= 0.98` similar (`framemd5` or per-frame pixel diff).

## 2. Deterministic Capture & `fframes` Pipeline Rules

Never rely on flaky real-time screen recordings for final film plates. Use deterministic frame stepping and exact color/timebase handling:

- **WebGL / Canvas plates (`renderAt(t)`):** Expose `window.renderAt(t)` driven purely by song/timeline time `t` with seeded RNG and `preserveDrawingBuffer: true`. Call `ctx.reset()` at the start of every 2D frame and offscreen layer so seeked frames match sequential renders (`framemd5` verified).
- **Virtual-clock DOM/CSS capture:** Use Playwright `context.clock.install()`, advance `clock.runFor(1000 / fps)` per frame, pause/seek `document.getAnimations()` to exact `currentTime`, and capture deterministically. Export per-frame `getBoundingClientRect()` / app state JSON beside frames so overlays consume real data rather than guessed coordinates.
- **`fframes` / `fframestudio` build & encode safety:**
  - Run `inspect --fail-on warning` before full renders — catches missing glyphs (e.g. `✓` or `→` absent in display fonts) and zero-width animated rects (`width <= 0` at `k=0`).
  - Load dynamic video clips at runtime with `MediaDirectory::read_folder` + `CombinedMediaProvider` rather than static macro includes.
  - Name scenes as single CamelCase tokens (`HeroIntro`, `FeatureReveal`) for automated timeline importers; spaces in scene headings break shot parsing.
  - Pipe parts sequentially into one long-running `ffmpeg` rawvideo/FIFO encoder rather than using the concat demuxer (which drops frames across H.264 join boundaries).
  - Normalize 1 ms-timebase `ffv1` intermediates with `-vf settb=1/60,setpts=N -fps_mode passthrough` and assert exact expected frame count.
  - Encode dark UI/browser video plates in full-range BT.709 (`-pix_fmt yuvj420p -vf scale=out_color_matrix=bt709:out_range=pc -color_range pc` or `libx264rgb`) so dark backgrounds do not shift green/crushed under TV-range decoding; sample background pixels on decoded frames before encoding the full film.

## 3. Pacing, Legibility & Audio Standards

- **Hook & pacing:** Land a clear visual hook within `1.5 s`, spend `<= 2.5 s` per idea, cut cleanly on musical downbeats/bars, hold hero moments long enough to read, and trim dead pauses.
- **Phone legibility gate:** Review every beat at portrait/phone preview width (`~480 px`). Log drawn glyph sizes × counts during rendering and keep tiny body text (`< 28 px` in 1080p vertical/scaled composition) under `0.5%` (counting shared chrome/footnotes separately).
- **Word-timed captions:** Derive timings from Whisper word timestamps, split at punctuation and break words, merge up to ~9 words without crossing sentence boundaries, and fold 1–2 word fragments cleanly. Trim Whisper transcripts at the final spoken word before scoring WER over a music-only tail.
- **Audio & music:** Audition a fresh licence-clean track per film (CC0, CC-BY, or compatible commercial stock such as Pixabay; never reuse one house track across unrelated projects) and shortlist `3` alternates with licence/credit/BPM logged in `AUDIO.md`. Mix speech + music to broadcast streaming targets (`-14 LUFS`, `<= -1.5 dBTP`). Keep SFX subtle and physically grounded.

## 4. People & Character Animation

- **Never cut a multi-shot film or game trailer around a primitive or flat-cutout hero:** Before compositing multi-beat edits or 4K masters, gate the hero character asset in isolation at `>= 40%` frame height (`front / 3/4 / side`) with `scripts/prefilter_gate.py TARGET CANDIDATE --character-crop x0,y0,x1,y1 --require-closeup`. Follow the real 3D character production ladder in [games.md](games.md#1-hero-character-craft--real-asset-floor) and [three-d-and-twins.md](three-d-and-twins.md#1-real-asset-pbr--human-realism-floor) (multi-view `Hunyuan3D-2mv` / `TRELLIS.2` / `fal-3d` -> Blender sculpt/rig/cloth/PBR) instead of shipping cones, spheres, or stiff black silhouettes.
- **Isolate people methods on one fixed shot first:** Swap candidate generators/renders inside the same composition binary before scaling to a full multi-shot cut.
- **Check stock licensing:** Verify explicit commercial licence flags (e.g. `"Free"` vs restricted licences) and rate limits when sourcing real footage; avoid ambiguous implied endorsement.
- **Catch frozen characters cleanly:** Disable animated film grain/noise during `ffmpeg freezedetect` passes so synthetic sensor grain never hides frozen frames; verify idle sway/breathing on subject crops.
- **Escalate character animation mechanism early:** If code-driven SVG/Canvas puppet rigs plateau around ~6/10 in blind comparison against expressive reference acting (asymmetric eyes/lids/mouth), switch mechanism to a dedicated rig runtime (such as Rive) or stylized 3D instead of grinding endless spring tweaks.

## 5. Mandatory Pre-Send Video Gate

Automated checks, contact sheets, and judge scores **never** substitute for inspecting the rendered film end-to-end:

1. **Watch the full final encode with audio** and write timestamped per-scene notes (`WATCH`).
2. **Hunt playback defects:** flash/blank/dark-shift frames, frozen runs, audio clipping, font fallback boxes, caption overlaps, foot sliding, or out-of-range numbers.
3. **Confirm optical cleanliness** on representative stills with `scripts/blowout_gate.py`.
4. **Deliver a real playable stream/attachment:** If sharing a local URL for phone/browser testing, use an HTTP `206` Byte-Range-capable server (`curl -r 0-999` returns `206 Partial Content`) — never plain `python3 -m http.server`, which breaks MP4 playback in mobile Safari.

# Domain Pack: Games, Playable Arenas, Hero Characters & Game Trailers

When to load: building or refining Godot, WebGL/HTML5, Blender-to-game, or native games, playable levels/arenas, hero characters, game key art, or game trailers/orchestration breakdowns.

## Contents

- [1. Hero Character Craft & Real-Asset Floor](#1-hero-character-craft--real-asset-floor)
- [2. Unified Game-Design & Cinema Trailer Rubric](#2-unified-game-design--cinema-trailer-rubric)
- [3. Game Structure Before Taste (Key Art & Maps)](#3-game-structure-before-taste-key-art--maps)
- [4. Deterministic Capture & Glitch-Free Warps](#4-deterministic-capture--glitch-free-warps)
- [5. Playable Mechanics, Solvers & Touch Controls](#5-playable-mechanics-solvers--touch-controls)
- [6. Judging Clips, Multi-Beat Runs & Post-Process Effects](#6-judging-clips-multi-beat-runs--post-process-effects)
- [7. Reference Games & Engine Resources](#7-reference-games--engine-resources)

---

## 1. Hero Character Craft & Real-Asset Floor

Character design carries disproportionate weight in how players and viewers judge whether a game or trailer feels AAA or amateur. Never polish lighting, post-processing, or video overlays around a placeholder hero.

- **Hard ban on primitive and flat-cutout heroes:** Never ship raw primitive stacks (`ConeGeometry`, `SphereGeometry`, `CapsuleGeometry`, extruded boxes) or stiff flat-black/2D cutout mannequins as hero characters in games OR game trailers (prevents repeat `EMBER` cone+sphere traveler and `@nichenovus` cutout-mannequin failures).
- **Mandatory Character Production Ladder (complete BEFORE staging or video cuts):**
  1. **Concept & turnaround lock (Round 0):** Lock aligned orthographic/three-quarter concept plates (`front / 3/4 / side / back`, `TARGET.json` with SHA-256) proving readable silhouette, costume layers, proportions, and palette.
  2. **Route by asset class to real 3D tools:**
     - **Organic, robed, stylized, or creature heroes:** Generate a 3D shape prior via multi-view (`4+` aligned plates) `Hunyuan3D-2mv`, `TRELLIS.2`, or `fal-3d` (`reality-engineering-director/scripts/extract_3d_asset.py`), then **authoritatively converge in Blender** — layered garments/cloaks/scarves, hard-surface props, clean deformation topology (`80–120k` offline master; `15–45k` real-time LOD0), MikkTSpace PBR maps (sRGB base color, linear `ORM` + normal), and a real skeletal rig with secondary cloth/hair bone chains (follow `browser-3d-asset-pipelines/references/aaa-browser-character-production.md`). Treat raw image-to-3D output as a starting hypothesis, never a final rigged asset.
     - **Crisp hard-surface, armored, or mechanical heroes & vehicles:** Author multi-part beveled CAD in Blender Python (`blender_hardsurface_lib.py`) with deterministic PBR maps and world-meter UVs; never run single-image I23D on crisp mechanical parts (melts edges into wax).
  3. **Round-0 Character Isolation Gate (blocking gate before world/trailer integration):**
     - Render neutral-backdrop clay + textured front, three-quarter, side, and back turntables where the hero fills **`>= 40%` of frame height**.
     - Run `scripts/prefilter_gate.py TARGET CANDIDATE --character-crop x0,y0,x1,y1 --require-closeup` (exit `0` required; mechanically blocks `CHARACTER_PRIMITIVE_OR_CUTOUT_FAIL` and `CHARACTER_TOO_SMALL_FOR_INSPECTION` at zero VLM tokens even when the surrounding environment is richly textured).
     - Verify stress poses (idle breathing, walk/run stride match `<= 10%` foot slide, jump/glide, cloth/scarf clearance, grounded foot contact shadows) in sequential frames before integrating into the playable world or shooting trailer footage.

## 2. Unified Game-Design & Cinema Trailer Rubric

Game craft and video/trailer direction belong to **one unified `@director` quality standard** — a trailer cannot rescue weak in-game character/world craft, and great in-game craft is wasted on flat static-camera screen captures. Score every game or game-trailer milestone against all five axes (`/10`, no axis below `1.5` for ship):

| Axis | Weight | Pass Criteria |
|---|---:|---|
| **Character Craft, Silhouette & Motion** | `0–2` | Real sculpted/rigged mesh (zero primitive/cutout stand-ins), iconic silhouette at gameplay & close-up cameras, layered materials/cloth secondary motion, grounded feet & stride-matched locomotion (`<= 10%` slip) |
| **World, Lighting & Material Fidelity** | `0–2` | Cohesive PBR or painterly shaders, atmospheric depth/fog/volumetrics, calibrated single bloom owner, `blowout_gate.py <= 0.05%`, zero void/skybox clipping |
| **Game Feel, Mechanics & Audio Lock** | `0–2` | Tactile core verb (anticipation -> travel -> contact -> recoil -> settle, hit-stop, wind/camera inertia), original score & SFX cut on musical bars (`-14 LUFS`, `<= -1.5 dBTP`), diegetic in-world UI (never generic SaaS dark-glass overlays) |
| **Camera Choreography & Cinema Pacing** | `0–2` | True console-trailer grammar (`<= 1.5 s` hook, push-ins, close-ups, crescendo into title, `<= 2.5 s` per beat, zero repetitive static wides; follow [video-fframes.md](video-fframes.md) for deterministic renders & encoding) |
| **Zero-Defect Playthrough & Watch Gate** | `0–2` | `>= 10 fps` automated glitch scan (`0` wall-teleports, blank/black frames, z-fighting), `0` console errors on desktop (`1440x900`) & phone (`390x844`), independent cross-model blind critic + full watched audio/video pass |

## 3. Game Structure Before Taste (Key Art & Maps)

- **Judge structural readability first:** Verify countable game primitives (hex corners/edges, route lengths, legible unit silhouettes, clear tile boundaries) and reject structural errors before scoring visual polish. Make game mechanics visibly belong inside the world rather than pasted on top as abstract bars.
- **Quality-bar anchoring across sibling families:** When one game mode or card family lags another style the owner likes, supply the liked image explicitly labelled `'different game, quality bar only'` as a craft benchmark while preserving distinct subject rules.
- **Avoid generative shimmer in live loops:** Score generative/repaint layers on consecutive multi-frame motion clips before treating them as live-capable (per-frame image repaints can pass still gates while producing ~4x flow-compensated temporal flicker).

## 4. Deterministic Capture & Glitch-Free Warps

- **Fixed shot list + blind key isolation:** Define deterministic camera/state hooks (`start / mid / solved / card / ending`) via in-page state warps/teleports (`window.__game.warp(...)`), never full `?warp=` page reloads that introduce blank load frames. Randomize A/B presentation order per row and write the ground-truth key to a separate file read only after judging.
- **Scan takes at `>= 10 fps` for frame defects:** Automatically scan captured takes for solid orange/blank load frames, 1-frame black skies (keep camera-following sky domes much larger than one teleport jump), and extreme frame-to-frame luminance jumps; reset cloth, verlet, and trail chains cleanly across teleports.
- **Cap simulation `dt` for headless/shader stutter:** Drive intro/reveal animations with capped frame time (`t += min(dt, 1/30)`) starting *after* initial shader warmup frames, never wall-clock `Date.now()`, so slow software rasterizers never finish a 1 s unfold before frame 1 finishes compiling.

## 5. Playable Mechanics, Solvers & Touch Controls

- **Combat & encounter clarity:** Implement explicit state machines (`intro`, `idle`, `attack`, `stagger`, `phase`) with ground attack telegraphs ramping opacity smoothly (`additive <= 0.3` so player silhouettes stay visible), roll i-frames, 60–80 ms hit-stop, `s * s` camera shake, and a deterministic test/bot hook (`__arena.advance(sec)` / `?auto=1`).
- **Prove puzzle difficulty algorithmically:** Do not treat one scripted win path as proof a level is both solvable and challenging. Run an exhaustive solver over resting states × board positions, gate on minimum move count and *"no single configuration trivializes the board"*, and verify the previous layout fails as a negative control.
- **Responsive touch layout:** Switch to virtual stick + accessible action buttons under `pointer: coarse`, relocating boss/status bars away from bottom thumb zones (`>= 44 px` touch targets) and checking both `1440x900` and `390x844` captures with `0` console errors.

## 6. Judging Clips, Multi-Beat Runs & Post-Process Effects

- **Guard against swapped-order flip & LLM score noise:** When side-by-side A/B judges flip picks on swapped order, add independent candidate-vs-target scoring averaged across `>= 2` fresh sessions per arm plus a byte-identical parent-vs-parent null pair to establish the noise floor (`+-0.7` to `0.9` swing on untouched beats is normal in single reads). Capture stochastic/live clips deterministically before scoring.
- **Match edit scope to keep rules:** Local asset kits move worked close-up crops by `+0.4..+0.6` while moving a 6-beat global average by under `+0.2` — pick whole-frame or multi-beat upgrades when promotion averages across shots.
- **Gate post-process "magic" passes quantitatively:** Score light shafts, fog rays, and GPU particle/streak passes on identical fixed shots against the parent *plus* mean luminance diff; drop washes that simply lift black levels `+5..10 L` or streak fields that read as sensor scratches after at most two variants.

## 7. Reference Games & Engine Resources

Curated game craft benchmarks and build workflows to study before choosing an engine, art pipeline, or UI/HUD language:

- **Drawings → Playable Stylized Action-RPG in 6 Weeks (Opus 5.5 + Godot)** — [Post (`@Jakeronthia_`)](https://x.com/Jakeronthia_/status/2129834022889230550) · [Original Video (`@kaizennpro`)](https://x.com/kaizennpro/status/2129690546931212289) *(added 2026-12-07)*
  - **Engine & scope:** Native **Godot** stylized top-down/isometric action-RPG built from hand drawings in 6 weeks with Claude Opus 5.5 (no prior coding or game-dev background), demonstrating rapid end-to-end world, combat, weather, co-op, and UI craft without defaulting to raw browser Canvas/Three.js.
  - **Visual & shader craft to study:** Lush painterly waving grass/foliage shaders, lavender/flower biome patches, dirt-path terrain blending, mossy carved-stone ruins and giant stone-hand landmarks, high-contrast red-cloak hero silhouette readability, and dynamic weather/lighting transitions (sunny meadow → dark misty night with glowing monster eyes).
  - **Combat, multiplayer & diegetic UI:** Crisp melee slash arcs + floating damage numbers, up-to-4-player co-op monster hunting (`Hunt together`), and a hand-illustrated parchment **Forge / Armor** crafting menu (stat delta preview `0 → 12 +12`, rarity badge, perk, ingredient counts, bottom hotkey strip) styled to match the game world rather than generic dark-glass overlays.

# Domain Pack: Games, Playable Arenas & Game Key Art

When to load: building or refining Godot, WebGL/HTML5, or native games, playable levels/arenas, or game key-art iteration loops.

## Contents

- [1. Game Structure Before Taste (Key Art & Maps)](#1-game-structure-before-taste-key-art--maps)
- [2. Deterministic Capture & Glitch-Free Warps](#2-deterministic-capture--glitch-free-warps)
- [3. Playable Mechanics, Solvers & Touch Controls](#3-playable-mechanics-solvers--touch-controls)
- [4. Judging Clips, Multi-Beat Runs & Post-Process Effects](#4-judging-clips-multi-beat-runs--post-process-effects)
- [5. Reference Games & Engine Resources](#5-reference-games--engine-resources)

---

## 1. Game Structure Before Taste (Key Art & Maps)

- **Judge structural readability first:** Verify countable game primitives (hex corners/edges, route lengths, legible unit silhouettes, clear tile boundaries) and reject structural errors before scoring visual polish. Make game mechanics visibly belong inside the world rather than pasted on top as abstract bars.
- **Quality-bar anchoring across sibling families:** When one game mode or card family lags another style the owner likes, supply the liked image explicitly labelled `'different game, quality bar only'` as a craft benchmark while preserving distinct subject rules.
- **Avoid generative shimmer in live loops:** Score generative/repaint layers on consecutive multi-frame motion clips before treating them as live-capable (per-frame image repaints can pass still gates while producing ~4x flow-compensated temporal flicker).

## 2. Deterministic Capture & Glitch-Free Warps

- **Fixed shot list + blind key isolation:** Define deterministic camera/state hooks (`start / mid / solved / card / ending`) via in-page state warps/teleports (`window.__game.warp(...)`), never full `?warp=` page reloads that introduce blank load frames. Randomize A/B presentation order per row and write the ground-truth key to a separate file read only after judging.
- **Scan takes at `>= 10 fps` for frame defects:** Automatically scan captured takes for solid orange/blank load frames, 1-frame black skies (keep camera-following sky domes much larger than one teleport jump), and extreme frame-to-frame luminance jumps; reset cloth, verlet, and trail chains cleanly across teleports.
- **Cap simulation `dt` for headless/shader stutter:** Drive intro/reveal animations with capped frame time (`t += min(dt, 1/30)`) starting *after* initial shader warmup frames, never wall-clock `Date.now()`, so slow software rasterizers never finish a 1 s unfold before frame 1 finishes compiling.

## 3. Playable Mechanics, Solvers & Touch Controls

- **Combat & encounter clarity:** Implement explicit state machines (`intro`, `idle`, `attack`, `stagger`, `phase`) with ground attack telegraphs ramping opacity smoothly (`additive <= 0.3` so player silhouettes stay visible), roll i-frames, 60–80 ms hit-stop, `s * s` camera shake, and a deterministic test/bot hook (`__arena.advance(sec)` / `?auto=1`).
- **Prove puzzle difficulty algorithmically:** Do not treat one scripted win path as proof a level is both solvable and challenging. Run an exhaustive solver over resting states × board positions, gate on minimum move count and *"no single configuration trivializes the board"*, and verify the previous layout fails as a negative control.
- **Responsive touch layout:** Switch to virtual stick + accessible action buttons under `pointer: coarse`, relocating boss/status bars away from bottom thumb zones (`>= 44 px` touch targets) and checking both `1440x900` and `390x844` captures with `0` console errors.

## 4. Judging Clips, Multi-Beat Runs & Post-Process Effects

- **Guard against swapped-order flip & LLM score noise:** When side-by-side A/B judges flip picks on swapped order, add independent candidate-vs-target scoring averaged across `>= 2` fresh sessions per arm plus a byte-identical parent-vs-parent null pair to establish the noise floor (`+-0.7` to `0.9` swing on untouched beats is normal in single reads). Capture stochastic/live clips deterministically before scoring.
- **Match edit scope to keep rules:** Local asset kits move worked close-up crops by `+0.4..+0.6` while moving a 6-beat global average by under `+0.2` — pick whole-frame or multi-beat upgrades when promotion averages across shots.
- **Gate post-process "magic" passes quantitatively:** Score light shafts, fog rays, and GPU particle/streak passes on identical fixed shots against the parent *plus* mean luminance diff; drop washes that simply lift black levels `+5..10 L` or streak fields that read as sensor scratches after at most two variants.

## 5. Reference Games & Engine Resources

Curated game craft benchmarks and build workflows to study before choosing an engine, art pipeline, or UI/HUD language:

- **Drawings → Playable Stylized Action-RPG in 6 Weeks (Opus 5.5 + Godot)** — [Post (`@Jakeronthia_`)](https://x.com/Jakeronthia_/status/2129834022889230550) · [Original Video (`@kaizennpro`)](https://x.com/kaizennpro/status/2129690546931212289) *(added 2026-12-07)*
  - **Engine & scope:** Native **Godot** stylized top-down/isometric action-RPG built from hand drawings in 6 weeks with Claude Opus 5.5 (no prior coding or game-dev background), demonstrating rapid end-to-end world, combat, weather, co-op, and UI craft without defaulting to raw browser Canvas/Three.js.
  - **Visual & shader craft to study:** Lush painterly waving grass/foliage shaders, lavender/flower biome patches, dirt-path terrain blending, mossy carved-stone ruins and giant stone-hand landmarks, high-contrast red-cloak hero silhouette readability, and dynamic weather/lighting transitions (sunny meadow → dark misty night with glowing monster eyes).
  - **Combat, multiplayer & diegetic UI:** Crisp melee slash arcs + floating damage numbers, up-to-4-player co-op monster hunting (`Hunt together`), and a hand-illustrated parchment **Forge / Armor** crafting menu (stat delta preview `0 → 12 +12`, rarity badge, perk, ingredient counts, bottom hotkey strip) styled to match the game world rather than generic dark-glass overlays.

# Craft Reference: Motion Curve Doctrine & Cut-the-Curve Seams

Executable VESL module: [`blender.motion.curve_doctrine`](../../recipes/blender/blender.motion.curve_doctrine/SKILL.md)  
CLI validator & F-Curve compiler: [`scripts/motion_curve_doctrine.py`](../../scripts/motion_curve_doctrine.py)

> **Attribution:** Synthesized from `heygen-com/hyperframes` (`8ffac1ef`) — `.agents/skills/motion-doctrine/`, `.agents/skills/cut-the-curve/`, `.agents/skills/seam-craft/`, `.agents/skills/captions-overlay/`, `.agents/skills/oversized-cursor/`, and `skills/hyperframes/references/{motion,captions}.md`.

## 1. The Seam Vector Law

A multi-scene film must read as **one continuous camera trajectory**, never a stack of slides that accelerate, brake to zero, cut, and start from zero again.

1. **Axis preservation:** X exits hand off to X entries; Y to Y; Z (scale) to Z. Never trade axes mid-cut.
2. **Direction & Z scale-sign continuity:** On Z, direction is the **sign of `d(scale)/dt`**, not just "zoom":
   - **Push (forward zoom-through):** outgoing grows `1.0 -> 1.2` (`power3.in`, `0.2s`), hard cut at peak blur, incoming continues growing `0.75 -> 1.0` (`expo.out`, `0.5s`).
   - **Pull (inverse zoom-through — payoff/arrival):** outgoing shrinks `1.0 -> 0.8` (`power3.in`, `0.21s`), hard cut, incoming arrives oversized and retracts `1.25 -> 1.0` (`expo.out`, `0.5s`).
   - **Banned mirror:** an inverse-zoom pull exit answered by a grow-from-small (`0.8 -> 1.0`) entrance — including internal child entrances within `cut + 0.5s`.
3. **Mirrored eases & mid-motion phase:** Pair `power4.in` (exit) with `power4.out` (entry) on ~12% partial travel (`~230px` at 1920w) so entry velocity matches exit velocity (`ratio ~ 0.8..1.2`, measured over `[cut - 0.1s, cut - 1f]` vs `[cut + 1f, cut + 0.1s]`). Never use `.inOut` or `linear` on a cut boundary.
4. **Zero overlap & opaque stage ground (white-flash guard):** Hard-kill the outgoing layer at `cut` and ignite the incoming layer at `cut` (never crossfade). Always paint an opaque stage ground (`stage_ground_opaque: true` / `#root { background: var(--canvas, #000) }`) so summed opacity `< 1` at the cut frame never flashes white.
5. **One film current:** Pick one dominant direction (default `x: -1`, leftward). Consecutive opposite cuts without a visible cause (`click`, `impact`, or `chapter_boundary`) read as ping-pong errors.

## 2. Anti-Slop Easing & Sustained Motion Routes

- **Ban flat linear motion** except on explicit constant-rate roles (`nudge_burst`, `opacity_zoom_exit`, `rotation_constant`, `progress_bar`).
- **Ban `bounce.out` / `elastic.out`** on UI and commercial typography; `back.out(1.4–1.7)` or damped springs (`zeta = 0.70–0.85`) are permitted for crisp physical arrival.
- **Ban uniform defaults:** Applying `power2.out @ 0.5s` across all entrances flags as generated slop.
- **Ban idle wobble:** Never fill holds with sine breathe/float/pulse loops. Every scene longer than `1.5s` must declare one named sustained-motion route: `staged_reveals`, `camera_with_intent`, `sequenced_ui_life`, `animated_sequences`, or `cursor_led_action`.
- **Stillness before climax:** Schedule a `0.3–0.75s` dramatic comma between the causal action and its payoff.
- **Drift-free beat grid:** Compute beat frame `i` directly as `round(i * fps * 60 / bpm)`; never accumulate rounded per-beat increments.

## 3. Nudge Curves & Waterfall Cascades

- **Nudge Curve (3-phase in-scene group slide):** Chain three tweens on one property because single `.inOut` eases smack to a stop:
  1. `ramp_in`: ~10% distance, ~20% time (`power3.in`)
  2. `burst`: ~65% distance, ~18% time (`linear` — reveals new content mid-burst)
  3. `tail`: ~25% distance, ~62% time (`power4.out` or `power5.out`, **always `>= 3x` ramp-in duration**)
- **Waterfall Entry vs. Waterfall Cut:**
  - In-scene arrival (`waterfall_entry`): binary `0 -> 1` opacity snap (never fade), staggered overlap (`1–2f`), travel weighted by element mass.
  - Text-to-text seam (`waterfall_cut`): word-by-word `power4.in` exit (`+22ms` stagger) into `0.35` mid-path opacity ignition with shrinking entry gaps (`x0.84` decay).

## 4. Captions Overlay & Safe-Area Geometry

- **Drop / Rail / Embed hierarchy:** Drop fillers (`um/uh`), ride verbatim speech on the clean lower-third **rail** (`<= 9` words, `>= 28px`), and promote scarce **embed** peaks (`<= 1` per beat, spaced `>= 0.5s`, never co-visible) composited behind the subject matte (`30–55%` occlusion ideal; reject `> 65%` eaten).
- **True-center overlay law:** Keep scene compositions centered at `y = 0.5 * H` (landscape `540`, portrait `960`). Never push layout up to `0.42 * H` to carve a dead caption band.
- **Safe envelopes:** Horizontal margins `>= 8%` (`[0.08*W, 0.92*W]`); portrait 9:16 bottom caption edge clears platform UI chrome (`y_bottom <= 1248` at 1080×1920); rail captions never overlap speaker `face_boxes` or critical bottom-center URLs/legal copy.

## 5. Blender F-Curve Compilation

Running `scripts/motion_curve_doctrine.py motion_spec.json --out-dir out/` validates every rule above and emits `blender_fcurves.json` with exact `BEZIER` keyframe coordinates and handle pairs (`handle_left`, `handle_right`) ready to apply to Blender `Action` F-Curves alongside `seam_ledger_compiled.json` and `energy_curve.json`.

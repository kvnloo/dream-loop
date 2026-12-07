---
name: blender-motion-curve-doctrine
id: blender.motion.curve_doctrine
version: 1.0.0
level: 1
domain: blender
runtime: python3.12
requires: []
---

# Motion Curve Doctrine & Cut-the-Curve Seam Compiler (L1)

Distilled and formalized from `heygen-com/hyperframes` (`.agents/skills/motion-doctrine`, `cut-the-curve`, `seam-craft`, `captions-overlay`, `oversized-cursor`) into a deterministic mathematical validator and Blender F-Curve Bézier keyframe generator for `@director`.

## Enforced Craft Invariants

1. **Vector Law & Mirrored-Curve Seam Continuity**: Across every cut, exit and entry must preserve axis, signed direction (including Z scale-velocity sign `d(scale)/dt`), mid-motion velocity (`|v| >= 15 px/s` XY, `>= 0.04/s` Z), velocity ratio parity, zero dissolve overlap, and opaque stage ground (white-flash guard).
2. **Anti-Linear & Anti-Slop Easing Gate**: Bans `linear`/`none` on motion transitions (except explicit constant-rate roles like `nudge_burst` or `opacity_zoom_exit`), bans `bounce.out`/`elastic.out` and `.inOut` on cut boundaries, flags uniform `power2.out @ 0.5s` slop, and bans idle wobble/breathe loops in favor of named sustained-motion routes.
3. **Nudge Curve (10/65/25) & Waterfall Cascade Math**: Validates 3-phase group slides (`power3.in` -> `linear` burst -> `power4.out` tail with `tail >= 3x ramp-in`), decaying cascade stagger gaps (`x0.84`), stillness-before-climax commas (`0.3-0.75s`), and drift-free beat grids (`round(i * fps * 60 / bpm)`).
4. **Captions Overlay & Safe-Area Geometry**: Enforces the `drop`/`rail`/`embed` hierarchy (scarce non-adjacent embeds), true vertical centering (`y = H / 2` overlay law — no shifted `0.42*H` keep-out bug), landscape/portrait title-safe envelopes (`y_bottom <= 1248` at 1080x1920), and face-box clearance.
5. **Blender F-Curve Compilation**: Compiles validated timelines into deterministic `blender_fcurves.json` cubic Bézier keyframe handles ready for `bpy` animation tracks and `fframes` timeline synchronization.

## Call Example

```bash
python3 impl/motion_curve_doctrine.py <in_dir> <out_dir>
```

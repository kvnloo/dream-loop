---
name: blender-preprod-screenwriting-shot-grammar
id: blender.preprod.screenwriting_shot_grammar
version: 1.0.0
level: 1
domain: blender
runtime: python3.12
requires: []
---

# Screenwriting & Shot-Grammar Pre-Production Compiler (L1)

Distilled from `jtydhr88/screenwriting-skills` (`sw-story-structure`, `sw-scene-craft`, `sw-premise-theme`, `sw-format-adaptation`, `sw-workflow`) into a deterministic pre-production beat-sheet, commercial-spot (15s/30s/60s), 3-act narrative, and storyboard linter + `@director` render-recipe bridge compiler.

## Enforced Craft Invariants

1. **Single Premise & Controlling Idea**: Enforces one unified premise, `value + cause` controlling idea, contrasting opening/final images (Snyder), and explicit subplot linkage (`contradict | echo | foreshadow | complicate`).
2. **Format-Specific Arc Proportions**:
   - **Commercial 15s / 30s / 60s**: Hook lands `<= 1.5s`, crisp Act 1/2/3 balance, final payoff/CTA hold `>= 1.5-2.0s`, no dead static shots `> 4.5s` without sustained action.
   - **3-Act Short / Feature**: Harmonized Field + Snyder BS2 + McKee rules — Catalyst `<= 18%`, Act 1 break `<= 27%` by protagonist choice, Midpoint (`44-56%`) opposite polarity to All Is Lost (`64-76%`), Act 3 shortest (`<= 23%`), last two act climaxes opposite charge, zero coincidence resolving post-midpoint turns.
3. **Scene Value-Turn Law**: Every non-interlude scene must flip its `value_at_stake` (`+` <-> `-`) via `action` or `revelation` (bans pure exposition scenes).
4. **Shot Grammar & Filmable Action**: Validates monotonic shot timing, valid framing/camera-move enums, visual action prose free of unfilmable mental-state phrases (`thinks about`, `remembers that`, `we see`), scene-transition third elements, and CamelCase scene IDs compatible with `fframes` timeline importers.
5. **Render-Recipe Bridge**: Compiles validated plans into `shot_plan.json`, `director_recipe_bridge.json` (feeding `blender.motion.curve_doctrine` and Blender/fframes recipes), and `shots_table.md`.

## Call Example

```bash
python3 impl/screenwriting_shot_grammar.py <in_dir> <out_dir>
```

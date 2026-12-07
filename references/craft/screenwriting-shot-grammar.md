# Craft Reference: Screenwriting & Shot-Grammar Pre-Production

Executable VESL module: [`blender.preprod.screenwriting_shot_grammar`](../../recipes/blender/blender.preprod.screenwriting_shot_grammar/SKILL.md)  
CLI linter & recipe bridge: [`scripts/screenwriting_shot_grammar.py`](../../scripts/screenwriting_shot_grammar.py)  
Canonical shot-plan schema: [`references/shot-plan.schema.json`](../shot-plan.schema.json)

> **Attribution:** Synthesized from `jtydhr88/screenwriting-skills` (`3b165e6a`) — `plugins/screenwriting/skills/{sw-story-structure,sw-scene-craft,sw-premise-theme,sw-format-adaptation,sw-workflow}/` (distilling Syd Field, Blake Snyder BS2, Robert McKee, Neill Hicks, Richard Walter, Wendy Henson, Lajos Egri, and Lu Jun's 起承转合 craft) plus `jtydhr88/ComfyArt` (`9151dbb5`) storyboard-to-canvas workflow conventions.

## 1. Pre-Production Lock Before Any Render

Never start lighting or animating a multi-shot film without locking the structural spine first:

1. **One unifying premise (Egri):** Exactly one premise per film (`protagonist/subject + conflict + outcome`). Subplots must explicitly `contradict`, `echo`, `foreshadow`, or `complicate` the main controlling idea.
2. **Controlling idea = Value + Cause (McKee):** Name the positive/negative value won at the climax and the concrete cause that earns it.
3. **Know the ending first (Field / Snyder):** Lock contrasting `opening_image` and `final_image` before writing Scene 1. If they do not contrast, Act 2 lacks transformation.
4. **Value-turn law per scene:** Every non-interlude scene must declare `value_at_stake` and flip its polarity (`+ -> -` or `- -> +`) via `action` or `revelation`. A scene whose charge does not change is pure exposition — cut it or weave its information into an active beat.

## 2. Format Timing Envelopes (Commercial Spots & 3-Act)

| Format | Total Window | Structural Constraints |
| --- | --- | --- |
| `commercial_15s` | `13.5–16.5s` | Visual hook `<= 1.5s`, 3-part arc (Hook / Demo / Payoff), final CTA hold `>= 1.5s`, no static shot `> 4.5s` without `sustained_action` |
| `commercial_30s` | `27.0–33.0s` | Visual hook `<= 1.5s`, 3-part arc, final CTA hold `>= 2.0s`, average shot `1.5–3.5s` |
| `commercial_60s` | `54.0–66.0s` | Visual hook `<= 1.5s`, Midpoint `42–58%`, Act 3 shortest (`<= 25%`), final hold `>= 2.0s` |
| `three_act_short` / `three_act_feature` | `60–1800s` / `80–130m` | Catalyst `<= 20%`, Act 1 `<= 28%` with active protagonist choice, Midpoint (`42–58%`) **opposite polarity** to All Is Lost (`64–78%`), Act 3 shortest (`<= 23%` — McKee overrides BS2's 23% slack), last two act climaxes opposite polarity, **zero coincidence after midpoint** |

## 3. Shot Grammar & Filmable Action Discipline

- **Show, never narrate internal states (Walter / Henson / McKee):** Action descriptions must stay strictly visual and active-present. Reject unfilmable mental verbs (`thinks about`, `remembers that`, `feels sad inside`) and camera-direction leaks (`we see`, `camera pans`) inside prose action lines — put camera choices in structured `framing` (`EWS | WS | MLS | MS | MCU | CU | ECU | INSERT | OTS | POV | TOP_DOWN | MACRO`) and `camera_move` fields instead.
- **Enter late, leave early:** Trim setup preamble; carry momentum across every boundary.
- **Third-element scene transitions:** Every scene boundary declares a concrete linking element (`shared_object`, `shared_action`, `light_quality`, `sound_bridge`, `motif_contrast`, `motion_vector`, or `match_cut`) plus vector direction (`axis`, `dir`, `technique`) so it compiles cleanly into a [`motion-curve-doctrine.md`](motion-curve-doctrine.md) seam ledger.
- **CamelCase scene tokens:** Name every scene as a single CamelCase token (`ClayHook`, `LookdevProof`, `SplitPayoff`) with zero spaces so `fframes` CLI time addressing (`LookdevProof@1.5s`) and automated shot importers parse cleanly.

## 4. Feeding `@director` Render Recipes

```bash
python3 scripts/screenwriting_shot_grammar.py story_plan.json --validate-schema --out-dir .dream-loop/preprod
```

Emits:
- `shot_plan.json` (validated against [`references/shot-plan.schema.json`](../shot-plan.schema.json) with exact frame ranges at `fps`)
- `director_recipe_bridge.json` (per-shot render tasks + seam skeleton feeding `blender.motion.curve_doctrine`, `blender.commercial.weave_concept_to_photoshoot`, `threejs.shader.webgpu_tsl_craft`, and `fframes`)
- `shots_table.md` (`SHOTS.md`-formatted shot sheet)

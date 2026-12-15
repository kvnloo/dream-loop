---
name: dream-loop
description: Use when iterating visuals toward an approved target.
version: 2.0.0
author: Anshu (achimala), Kevin (kvnloo), Hermes Agent
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [visual, iteration, reference-matching, evaluation, video, fframes, websites, 3d, games, images]
    related_skills: []
---

# Dream-loop v2

Evidence-driven visual iteration hub: lock a visual target, establish a no-change baseline, load the matching domain pack, ship one attributable hypothesis per round, inspect native pixels or encoded frames, and keep only evidenced gains.

Works across **video generation (`fframes` / WebGL films)**, **websites & UI**, **still images & mockups**, **3D / Blender / digital twins**, and **games**. A good screenshot never waives playback, interaction, performance, or spec correctness.

## When to Use

- Build, match, or rescue any visual deliverable toward an approved target or reference across stills, video, web UI, 3D, or games.
- Recover a stalled loop, audit sibling variants, or calibrate critics against owner picks.
- `"Photorealistic X from my photos"` requires a real 3D mesh (GLB/Blender), never 2D cutouts — choose the generator first in [3D what works](references/3d-what-works.md#pick-the-generator-before-you-model).
- For read-only review/critique, run only capture, gate, and critic stages; do not edit product source or trigger renders.

## Domain Packs (Load ONE Matching Your Deliverable)

Load the single Domain Pack matching your medium **before** writing code, renders, or captures (progressive disclosure — read one level deep):

| Medium | Reference | Core Contract |
| --- | --- | --- |
| **Video & Motion (`fframes`)** | [video-fframes.md](references/domains/video-fframes.md) | Reference `SHOTS.md`/`LOCKS.md`, deterministic `renderAt(t)` / virtual clock, `fframes` inspect/BT.709/FIFO, `-14 LUFS`, full end-to-end watch gate |
| **Generative Video (Veo 3.1 / R2V)** | [generative-video.md](references/domains/generative-video.md) | Mandatory `EXAMPLES_LOG.md` + calibrated `RUBRIC.md`, `cinema_slop_gate.py`, first+last/R2V via `veo_runner.py --ticket`, USD cap, Fable advisor checkpoints |
| **Websites & Interactive UI** | [websites-ui.md](references/domains/websites-ui.md) | 3-target concept lock, `.dream-loop/themes/` branching, Plate-First hero vs. app UI, ease-out/glass craft, blowout & nav QA, 2-part cohesion judge |
| **Still Images & Mockups** | [still-images.md](references/domains/still-images.md) | Round 0 `>=3/255` look pass, spec-driven factual prompts, high-res blank-glass mockups, `x4`->`x2` gigapixel tiling + mid-band merges, LOOK vs. CLEAR |
| **3D, Blender & Digital Twins** | [three-d-and-twins.md](references/domains/three-d-and-twins.md) | PBR & rigged-human floor, lookdev causal order, code-only Three.js sets, camera-edited `TARGET.json`, in-world telemetry, real GPU fps receipts |
| **Games, Heroes & Trailers** | [games.md](references/domains/games.md) | Hard ban on primitive/cutout heroes (Round-0 `>=40%` turntable + `prefilter_gate.py --character-crop`), unified game+trailer `/10` rubric, in-page warps + `10 fps` glitch scan, capped-`dt` reveals, solvers |

## Prerequisites & Quick Reference

- Obtain the target, current artifact, authorized scope, owner preferences ([OWNER-PREFERENCES](templates/OWNER-PREFERENCES.md)), and deterministic capture path. Discover existing assets before regenerating.
- Python 3.10+ (Pillow, NumPy) for image helpers; Node 18+ for optional Fal/ledger scripts. Resolve `<skill>` to the directory containing this `SKILL.md` (for example `~/.gemini/config/skills/dream-loop`, `~/.claude/skills/dream-loop`, `~/.codex/skills/dream-loop`, or `$HERMES_HOME/skills/creative/dream-loop`) and keep working artifacts inside the **product's** gitignored `.dream-loop/`, never inside the installed skill directory.

```text
python <skill>/scripts/overlay.py target.png capture.png rounds/r01/overlay
python <skill>/scripts/crop_gate.py target.png capture.png rounds/r01/crop
python <skill>/scripts/structure_gate.py target.png capture.png rounds/r01/structure --mask ui-mask.png
python <skill>/scripts/blowout_gate.py capture.png --out-dir rounds/r01/blowout
python <skill>/scripts/prefilter_gate.py target.png capture.png --parent parent.png --rounds-jsonl .dream-loop/rounds.jsonl --gap-class FORM --out rounds/r01/prefilter.json
python <skill>/scripts/cinema_slop_gate.py --target target.png --candidate capture.png --out rounds/r01/cinema_slop.json
python <skill>/scripts/verify_run.py init --run-dir .dream-loop --domain generative-video --budget-cap-usd 100
python <skill>/scripts/verify_run.py pre-generate --run-dir .dream-loop --provider veo --est-usd 4.8
python <skill>/scripts/veo_runner.py --run-dir .dream-loop --ticket .dream-loop/GENERATE_TICKET.json --name s01 --mode first-last --image start.png --last-frame end.png --duration 6 --prompt "..." --out clips/s01.mp4
python <skill>/scripts/verify_run.py done --run-dir .dream-loop --deliverable final.mp4
python <skill>/scripts/tile_splitter.py target.png capture.png tiles-r01 --semantic regions.json --cols 4 --rows 6 --padding 32
python <skill>/scripts/aggregate_verdicts.py tiles-r01/manifest.json verdicts critic-r01.json
python <skill>/scripts/compare_sheet.py compare-r01.png target.png parent.png candidate.png --labels TARGET PARENT CANDIDATE
python <skill>/scripts/ab_judge.py target.png parent.png candidate.png BRIEF.md judges-r01 --preferences OWNER-PREFERENCES.resolved.md --provider anthropic --model <available-model>
```

Read [helper contracts](references/scripts.md) before invoking new scripts. Self-test the skill checkout with `python scripts/run_tests.py`.

## Core Procedure

1. **Lock target, scope, and baseline.** Save original target hashes, camera/viewport/seed/color pipeline, ART STYLE, and per-element COPY vs. INTENT rows in [BRIEF](templates/BRIEF.md). Never write UI/HTML/Three.js blindly (`Target: none` fails): run a [Round 0 look pass](references/look-pass.md) or [multi-theme branching](references/multi-theme.md) with `>= 3` genuinely distinct concept targets first. For 3D assets inside a live scene, edit a real capture from the product's own camera and lock `TARGET.json` with SHA-256. See [target](references/target.md).
2. **Approve language and reproduce control.** Before full production require native target crops, structural reading, two distinct form hypotheses, a negative example, an isolated coupon, and owner approval ([exemplar gate](references/exemplar-and-preflight.md)). Capture a no-change control (`< 1/255` drift) under identical settings and resolve CURRENT explicitly ([provenance](references/provenance-and-ops.md)).
3. **Scan breadth-first and escalate stalls.** Diff the full frame region-by-region, ranking defects by `visible area * severity / cost`, fixing large structural misses before local polish. When a blocker survives two trials, run [Dream-RSI](references/dream-step.md) to switch mechanism class instead of running a third near-variant.
4. **Gate structure, optics, and zero-token pre-filter before paid judging.** Lock camera (unless running an authorized camera trial), verify equal aspect, run `overlay.py`, `crop_gate.py` / `structure_gate.py`, `blowout_gate.py` (`RGB >= 250` share `<= 0.05%`), and **`prefilter_gate.py`** (0-token mechanical check blocking `< 3/255` parent sameness, flat untextured primitive stand-ins against textured targets, and 2-strike stalls — see [token budget & deterministic critics](references/token-budget-and-critics.md)), and audit full-bleed boundaries ([replay-hardening gates](references/replay-hardening-gates.md)). A failed hard gate blocks paid VLM judging and restricts the next round to structural/mechanism recovery, never detail tweaks. See [loop and gates](references/loop-and-gates.md).
5. **Preflight and test one causal hypothesis.** Inspect effective shaders/receivers/computed styles ([preflight](templates/receiver-preflight.md)). Name one gap class (`FORM`, `MATERIAL RESPONSE`, `LIGHT`, `ALBEDO`, `MOTION`, or `LAYOUT`) and test in isolation when cause is uncertain ([research first](references/research-first.md), [component lanes](references/component-lanes.md)).
6. **Self-review, swapped blind judge, adjudicate.** Log [self-review](templates/self-review.md) before paid judging. Run **2-order swapped blind A/B judging** against parent plus a **byte-identical parent-vs-parent null pair** (`tie/tie`) in fresh read-only sessions. Calibrate rankers on owner anchors; separate technical preservation, brief fidelity, and owner approval ([critics](references/critics.md)).
7. **Dual-review final fidelity and checkpoint batches.** Inspect delivered resolution (`>= 1` source texel per final pixel for deep zoom), close-up hero crops (`>= 40%` height), LOOK vs. CLEAR renders, or full audio/video playback ([domain pack](references/domain-packs.md)). Enforce the [defect ledger](templates/defect-ledger.md) two-strike guard and present `TARGET | PARENT | CANDIDATE` checkpoints in the owner's viewer ([owner loop](references/owner-loop.md)).
8. **Integrate deterministically and record lineage.** Apply accepted lanes in fixed order (lighting/exposure -> materials -> geometry -> effects -> owned postprocess), verify protected regions, append every accept and reject to [rounds ledger](templates/rounds.schema.json), and mark CURRENT explicitly ([variants](references/variants.md)).
9. **Verify runtime and finish with receipts.** Pass domain runtime checks (Playwright desktop/phone, real hardware GPU fps, `fframes` encode + full-watch, or solver proof) and retain command/hash receipts ([accepted screen to code](references/accepted-screen-to-code.md), [evals](references/evals.md)).

## Reference Index

- **Domain packs:** [Index](references/domain-packs.md) · [Video / fframes](references/domains/video-fframes.md) · [Generative video](references/domains/generative-video.md) · [Websites & UI](references/domains/websites-ui.md) · [Still images & mockups](references/domains/still-images.md) · [3D, Blender & twins](references/domains/three-d-and-twins.md) · [Games](references/domains/games.md)
- **Core loop & QA gates:** [Target & style](references/target.md) · [Look pass](references/look-pass.md) · [Multi-theme branching](references/multi-theme.md) · [Exemplar & preflight](references/exemplar-and-preflight.md) · [Loop & gates](references/loop-and-gates.md) · [Replay-hardening gates](references/replay-hardening-gates.md) · [Helper contracts](references/scripts.md) · [Final-density fidelity](references/fidelity-and-style.md)
- **Critics, lineage & evaluation:** [Critics](references/critics.md) · [Token budget & deterministic critics](references/token-budget-and-critics.md) · [Owner loop](references/owner-loop.md) · [Defect ledger](templates/defect-ledger.md) · [Discovery tree](references/discovery-tree.md) · [Meta-learning](references/meta-learning.md) · [Variants](references/variants.md) · [Provenance & ops](references/provenance-and-ops.md) · [Evals](references/evals.md) · [Accepted screen to code](references/accepted-screen-to-code.md)
- **Advanced & compatibility:** [Research first](references/research-first.md) · [Research synthesis](references/research-synthesis.md) · [Component lanes](references/component-lanes.md) · [Tiled mesh maps](references/tiled-mesh.md) · [Fal](references/fal.md) · [Onboarding](references/onboarding.md) · [Quackles case study](case-studies/quackles-2026-10.md) · [Compatibility (Classic/Pro/Plus)](references/compatibility.md)

## Pitfalls

- Derive counts, dimensions, arrows, and labels from verified specs in prompts and fact-check outputs before scoring taste.
- Never extrapolate visual wins from gate math drops, upscaled blur, or headless `SwiftShader` fps; never overwrite history or secretly bypass owner-disallowed paint-over rules.
- Balance `DISTS` geometry bias with swapped blind judges and clip motion checks (per-frame image repaints flicker ~4x on video clips).
- In multi-session LLM scoring (`+-0.7` to `0.9` noise), average `>= 2` fresh sessions per side, run a parent-vs-parent null pair, and check swapped-order stability.
- Browse all **67** field lessons by domain before starting a run: [pitfalls](references/pitfalls.md).

## Verification

Audit worker plans against [worker-plan-checklist.md](templates/worker-plan-checklist.md) and register gates in [gates.json](scripts/gates.json). For generative video/stills, require `EXAMPLES_LOG.md`, calibrated `RUBRIC.md`, `cinema_slop_gate.py`, `verify_run.py pre-generate` tickets under `BUDGET.json`, and plain-English Fable advisor consults via `advisor-lane` (`path=FREE`). **Done means `verify_run.py done` exits `0` with immutable input hashes, optical/slop gates, fresh swapped blind judging + `tie/tie` null control, audio provenance ([audio-targets.json](references/audio-targets.json)), and domain runtime receipts; any non-zero exit is `BLOCKED`, never done.**

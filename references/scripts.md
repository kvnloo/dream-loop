# Helper contracts and verification

Dependencies: Python 3.10+, Pillow/NumPy; JSON Schema lint also uses PyYAML/jsonschema.
Node 18+ for original Fal and compatible discovery-ledger tests. Helpers are offline
unless explicitly documented. Resolve skill paths independently from product cwd.
Run `python scripts/run_tests.py` and `python scripts/lint_skill.py` at the skill root.

The [compare_sheet.py](../scripts/compare_sheet.py) and `ab_judge.py` helpers require no live network calls when preparing sheets or packets.

## Installer
`install.sh [--target hermes|claude|codex|agents|antigravity|gemini|cursor|dir] [--dir PATH] [--mode symlink|copy] [--force] [--dry-run]`

- Links (default) or copies the complete skill checkout into `$HERMES_HOME/skills/creative/dream-loop`, `~/.claude/skills/dream-loop`, `~/.agents/skills/dream-loop`, `~/.cursor/skills/dream-loop`, or a custom `--dir`.
- Refuses to overwrite an existing destination unless `--force` is passed.

## Deterministic pre-filter gate (Tier-0, zero tokens)
`prefilter_gate.py TARGET CANDIDATE [--parent PARENT] [--crop x0,y0,x1,y1] [--character-crop x0,y0,x1,y1] [--require-closeup] [--rounds-jsonl rounds.jsonl] [--gap-class CLASS] [--out receipt.json]`

- Runs before any paid VLM critic call to block token waste on mechanical failures.
- Checks six deterministic invariants:
  1. Anti-sameness / tint-sweep against `--parent` (`mean |dRGB| < 3.0/255` → `SAMENESS_OR_TINT_SWEEP`).
  2. Anti-primitive-slop surface craft floor vs `TARGET` across both full ROI and center hero ROI (`18%..85%`) via mid-band texture RMS (`sigma 1..6 px`) and Sobel edge-density ratios (`< 0.35` → `PRIMITIVE_SLOP_BELOW_TARGET_CRAFT`, mechanically enforcing `S3`).
  3. Dedicated hero character crop check (`--character-crop`, optional `--require-closeup`): verifies hero height share `>= 40%` (`CHARACTER_TOO_SMALL_FOR_INSPECTION`) and internal shading/texture/edge richness (`CHARACTER_PRIMITIVE_OR_CUTOUT_FAIL`) so stiff flat-black cutouts and smooth primitive cones/spheres fail even inside richly textured scenes.
  4. Clipped-white blowout via `blowout_gate.py` (`> 0.05%` clipped pixels → `OPTICAL_BLOWOUT`).
  5. Coarse `128x128` structure gradient correlation (`coarse_structure_corr`) and mean RGB distance for tracking structural alignment.
  6. Two-strike mechanism stall check from `--rounds-jsonl` (`>= 2` consecutive non-wins in `--gap-class` → `TWO_STRIKE_STALL_ESCALATE_MECHANISM` with next rung on `GRADE -> MATERIAL_PBR -> FORM_SUBD -> REAL_ASSET_CAD_OR_HUNYUAN -> BLENDER_CYCLES_OR_PLATE`).
- Exit `0` admits the candidate (`allow_paid_critic: true`), exit `2` rejects without calling a paid VLM critic, exit `1` on invalid inputs.

## Cinema slop gate (Tier-0 anti-AI-slop & motion/mask gate)
`cinema_slop_gate.py --target TARGET --candidate CAND [--parent PARENT --mask MASK] [--cand-frames DIR --subject-bbox x0,y0,x1,y1] [--out receipt.json]`

- Reference-calibrated complement to `prefilter_gate.py`. Checks four invariants at zero tokens:
  1. `AI_HDR_OVERSATURATION`: high-saturation pixel share (`HSV S >= 0.72, V >= 0.35`) and single-channel neon clipping calibrated directly against `TARGET`.
  2. `FLAT_TACKSHARP_POSTCARD`: upper-third background sharpness ratio vs `TARGET` (catches missing aerial haze/DoF).
  3. `VARIANT_TOO_WEAK_IN_MASK` / `VARIANT_MASK_LEAKAGE`: verifies mask-scoped post-process passes move `>= 3.0/255` inside `--mask` without leaking heavily outside it.
  4. `RIGID_SLIDE_OR_FROZEN_MOTION`: verifies real frame-to-frame change energy and subject articulation across `--cand-frames`.
- Exit `0` PASS, exit `2` REJECT, exit `1` invalid input.

## Fail-closed lifecycle & budget verifier (`verify_run.py`)
`verify_run.py init|pre-generate|done --run-dir .dream-loop [...]`

- `init --domain <domain> --budget-cap-usd <N>`: creates `RUN.json` (with nonce + gate script hashes) and `BUDGET.json`.
- `pre-generate --provider veo|fal|openrouter --est-usd <X>`: blocks spend unless `TARGET.json`, `EXAMPLES_LOG.md`, `RUBRIC.md`, a passing still/keyframe gate round in `rounds.jsonl`, and `spent_usd + est_usd <= budget_cap_usd` all hold; issues `GENERATE_TICKET.json`.
- `done [--deliverable FILE]`: enforces `TARGET.json` hash integrity, saved 2-order swapped blind critic + `tie/tie` null-pair verdicts, `WATCH.md` timestamps, `AUDIO.md` real provenance (rejecting stand-in synth / denied voices per `references/audio-targets.json`), and `audio_receipt.json` loudness/true-peak checks. Exit `3` if `WAIVER.json` exists; `0` only on clean verified pass.

## Ticket-gated Veo 3.1 runner (`veo_runner.py`)
`veo_runner.py --run-dir .dream-loop --ticket .dream-loop/GENERATE_TICKET.json --name SHOT --model veo-3.1-{lite,fast}-generate-001|veo-3.1-generate-001 --mode t2v|i2v|first-last|r2v ... --out clip.mp4 [--dry-run]`

- Enforces valid nonce-matched `GENERATE_TICKET.json` (exit `4`) and `BUDGET.json` cap (exit `6`) before any Vertex AI call, supports `lastFrame` interpolation, up to 3 `referenceImages` (`asset`, 8 s), and `negativePrompt`, and appends every call to `BUDGET.json` + `VEO_RECEIPTS.jsonl`.

## Gate registry (`scripts/gates.json`)
Single canonical index of executable gates, test files, domains, and exit codes verified automatically by `lint_skill.py`.

## Blowout gate
`blowout_gate.py CAPTURE [--threshold 250] [--max-share 0.0005] [--mask ignore.png] [--out-dir OUT_DIR]`

- Evaluates RGB pixels outside any white-ignore `--mask` (`>= 128` ignored) and counts clipped whites where `R >= threshold`, `G >= threshold`, and `B >= threshold` (default `250`).
- Emits JSON on stdout (`ok`, `clipped_white_share`, `clipped_pixels`, `evaluated_pixels`, `threshold`, `max_share`, `mean_luma`, `p99_luma`, plus `preview` when `--out-dir` is given).
- Exit `0` when `clipped_white_share <= max_share` (default `0.0005`, i.e. `0.05%`), exit `2` on blowout failure so the caller re-lights or caps albedo before handoff, and exit `1` on missing/invalid inputs or mask dimension mismatches.
- When `--out-dir` is supplied, writes `blowout_map.png` highlighting clipped-white regions over a dimmed grayscale base.

## Tile splitter
`tile_splitter.py TARGET CAPTURE NEW_DIR --semantic regions.json --cols 4 --rows 6 --padding 32`

- Semantic JSON: `regions:[{id,name,box:[x0,y0,x1,y1]}]`, integer exclusive bounds.
- Default rejects aspect/resolution mismatch. `--align` permits same-aspect uniform
  diagnostic resizing and marks it non-native; never invents source detail.
- `--mask` is white-ignore, same target dimensions. Grid core coverage is exact
  even for odd dimensions; >90% ignored core is skipped. Crops remain unaltered;
  mask fractions record scope and the judge brief must exclude ignored pixels.
- Outputs target/capture native crops, yellow-box context and manifest with hashes,
  boxes, dimensions, coverage and skip reasons. A context sheet is not a structure
  overlay. A native file still needs delivered-resolution audit in the vision tool.
- Refuses an existing output directory. Source resolution/boxes and budget belong
  to the brief; three images is a protocol choice, never a universal platform cap.

## Verdict aggregator
`aggregate_verdicts.py MANIFEST VERDICT_DIR NEW_REPORT.json`

One `<tile-id>.json` per active region using `judge-tile.md`. Validates exact keys,
identity/box/revision, finite ranges, sums, enums and blocked nulls. Exit 2 produces
an honest partial report for missing/invalid verdicts; no fabricated votes. It lists
means with denominators, blocked IDs, worst scored IDs, all raw votes and deduped
physical defects. One contribution per tile/defect; overlapping grid/semantic crops
are not independent confidence. Synonym/causal conflicts need human adjudication.

**Not automatic promotion:** JSON validity does not prove unique real sessions,
requested model or image loads. `review_verified` stays false until an external
native-session/evidence audit. Build a worst-region sheet separately if needed.

## Comparison sheets
`compare_sheet.py NEW.png target.png parent.png candidate.png --labels TARGET PARENT CANDIDATE`

Requires equal source dimensions. `--box x0 y0 x1 y1` crops all identically without
resizing. `--max-width N` explicitly makes a downsampled presentation sheet, marked
non-native. Saves source/output hashes in adjacent `.json`; refuses reused outputs.
Do not use an unreadably large montage as the only fine-detail evidence.

## Fresh swapped A/B
`ab_judge.py TARGET PARENT CANDIDATE BRIEF NEW_DIR --preferences OWNER-PREFERENCES.resolved.md --provider PROVIDER --model MODEL`

Default prepares only. Add `--execute` for two serial fresh Hermes one-shots
with file/vision tools, safe mode, bounded turns/time, separate anonymous PNGs,
prompts, raw stream logs, stderr and process receipts. Supply a scope-resolved
verbatim preference excerpt; the runner includes and hashes it. Preflight actual
CLI/model availability before paid work. `--hermes`/`--hermes-arg` permit a tested
launcher; no shell interpolation. An execution failure stops the second request.

The mapping is outside trial cwd, but prompts/tools are NOT an OS security sandbox.
Keep production secrets away and audit that judges read only assigned evidence.
Process success is not proof of visual review; inspect native sessions/model ID,
actual image loads/dimensions and raw verdicts before adjudication. Default first
order is parent/candidate; swapped second controls side bias, while a calibration
study should randomize first side independently. No automatic keeper or promotion.

## Integration and dispatch
`templates/integrate.py` is a tested adapter skeleton, not a renderer. Supply real
load/guard/apply/fingerprint/save/render methods and file names for your domain.
It orders stages, checks repeat-apply stability, protected state, save/reopen equality,
fixture immutability and capture existence; emits working-preview only. Failure may
leave a diagnostic directory; never reuse it as accepted evidence. Adapter ownership
is not an OS sandbox; only run reviewed project code.

`defect_guard.py` checks stable defect trial budgets; see [ledger](../templates/defect-ledger.md).
`scripts/loop-state.mjs` retains the fork's v1 append-only API; see [evals](evals.md)
for v2 sidecars and single-writer limits. No offline replay optimizer ships here.

## Retained helper boundaries

[Compatibility](compatibility.md) indexes legacy schemas, image-backend discovery, Classic/Pro/Plus, Fal and local capture. Main's Fal and preview implementations/tests are retained, including path/download checks and `/__compare`; these are not replaced by earlier v2 copies. [Tiled mesh maps](tiled-mesh.md) use `tile_grid.py` (split/stitch, with documented divisible-grid and scaled-overlap limits), distinct from the native diagnostic tile splitter above.

Original crop/structure/overlay/Fal/PBR/preview interfaces remain. The v2 structure
local-window scan includes right/bottom edge windows that the older stride omitted;
new synthetic regression covers that fix. Historical 85-case calibration belongs
to its original implementation; rerun/extend the real suite for a new target family.
Tests are executable helper contracts, not calibration of aesthetic taste, a real
model-quality benchmark, an actual renderer transfer, or an owner acceptance.

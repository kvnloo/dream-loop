# Changelog

## Unreleased

### Added

- `references/domains/`: progressive-disclosure Domain Packs for [Video & Motion (`fframes`)](references/domains/video-fframes.md), [Websites & UI](references/domains/websites-ui.md), [Still Images & Mockups](references/domains/still-images.md), [3D, Blender & Digital Twins](references/domains/three-d-and-twins.md), and [Games](references/domains/games.md).
- `references/look-pass.md`: Round 0 substantive 3-look exploration gate (`>= 40%` subject height, `>= 3/255` mean abs RGB channel delta, failing duplicate control).
- `scripts/install.sh` and `scripts/install.test.py`: safe symlink/copy installer targeting Hermes Agent, Claude Code, Codex/Agents, Cursor, or custom directories.
- `references/replay-hardening-gates.md`: real-asset/PBR & human-realism floor, clipped-white blowout & full-frame QA checks, plate-first vs. in-world 3D twin architecture, per-round camera-edited `TARGET` + swapped blind panel with null control, and real-device GPU performance gating.
- `references/multi-theme.md`: concept-first Round 0 gate (`>= 3` distinct visual concept targets) and isolated `.dream-loop/themes/` layout for `pick_one` vs. `iterate_parallel`.
- `scripts/blowout_gate.py` and `scripts/blowout_gate.test.py`: offline clipped-white optical blowout checker (`R,G,B >= threshold`) with white-ignore mask support and `blowout_map.png` preview output.

### Changed

- Cleaned up repository root by moving `RECONCILE.md` to `docs/RECONCILE.md` (with updated links) and removing obsolete `PR.md`.
- Refactored `SKILL.md`, `README.md`, and `references/domain-packs.md` into an `agentskills.io`-aligned Hub + Domain Packs layout with clear quick-install and update instructions.
- `SKILL.md` and `references/scripts.md`: indexed the new references, `install.sh`, and `blowout_gate.py` contract, plus 5 field pitfalls covering DISTS bias vs. blind judges, per-frame repaint flicker, game structure gating, swapped-order fallback scoring, and LLM score noise floors with null pairs.
- `references/tiled-mesh.md` and `references/pitfalls.md`: added gigapixel material & SR chain lessons and 11 post-Nov-17 field pitfalls (total 67).

## 2.0.0

### Changed

- Made dream-loop a project-agnostic visual iteration method for stills, Blender, Three.js, games and UI, rather than a default model/subscription-specific worker loop.
- Added scoped owner preferences, COPY/INTENT, exemplar/preflight gates, explicit current selection and per-batch owner checkpoints.
- Separated technical preservation, brief compliance and owner acceptance. Replaced score-only promotion with calibrated, fresh swapped A/B evidence and owner adjudication.
- Added final-density/max-zoom audits, style-layer contracts, component lanes, variant integration, domain packs and evaluation guidance.
- Added a stable defect ledger and guard against repeated failed focused attempts.
- Made structure-gate imports portable and included previously omitted right/bottom local windows.

### Added

- Portable semantic/grid tile splitter, verdict aggregation, native comparison sheets, A/B judge preparation/optional Hermes runner, integration adapter and schemas/templates.
- Offline test runner with receipts and failure propagation; skill frontmatter, Markdown link, JSON Schema and Python syntax lint.
- File-by-file reconciliation, standalone README with Hermes/Claude Code/Codex installation, contribution guidance and a prepared publication plan.

### Preserved from fork main

- Event-sourced Dream-RSI discovery ledger and legacy round API, byte-identical to PR #6's implementation/tests; v2 evidence remains in linked sidecars, with a single-writer requirement.
- Fal resumable submissions, uncertainty protection, bounded input validation, jailed paths, allowlisted downloads, GLB/PBR selection, terminal failure handling and serial concurrency setting.
- Local preview/capture server with atomic latest capture, compare page and dotfile denial; image-backend discovery (no generation or paid probes).
- Classic gated rubric/asset-first workflow, quota brakes, Pro/Plus recipes, asset/target/FPS/verdict schemas, onboarding and tiled mesh-map split/stitch helper.
- MIT notice, original project attribution, upstream illustration and both development histories via a merge commit.

### Retired as defaults (not deleted from history)

- Subscription/model-tier mandates, score thresholds as completion, default external-service consent, mandatory photorealism and blanket bans on approved Blender/procedural methods.
- Judge-history anchoring as promotion evidence, delayed owner checkpoints and unbounded small tweaks. Historical text is retained with explicit v2 overrides for reproducibility.

See [docs/RECONCILE.md](docs/RECONCILE.md) for exact file fates, tests and compatibility limits. Tests qualify machinery, not visual quality or owner acceptance. No release tag or GitHub release is created by this change.

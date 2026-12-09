# dream-loop

**An evidence-driven visual iteration method and modular Domain Pack hub for coding agents.**

Dream-loop v2 turns *"make it look right"* into a repeatable, falsifiable engineering loop: lock the visual target, reproduce a clean baseline control, apply one attributable change per round, audit real output (pixels, motion, GPU, or playback), and keep only evidenced wins.

Maintained by Kevin ([kvnloo](https://github.com/kvnloo)). Entry point: [SKILL.md](SKILL.md).

## Supported workflows

[SKILL.md](SKILL.md) acts as the concise core router and points one level deep into specialized Domain Packs so agents load only the craft rules they need:

| Workflow | Domain Pack | What it enforces |
| --- | --- | --- |
| **Video & Motion (`fframes`)** | [video-fframes.md](references/domains/video-fframes.md) | Reference `SHOTS.md`/`LOCKS.md`, deterministic `renderAt(t)` / virtual clock capture, `fframestudio` `inspect`/BT.709/FIFO checks, `-14 LUFS`, full end-to-end watch gate |
| **Websites & UI** | [websites-ui.md](references/domains/websites-ui.md) | 3-target Round 0 gate, `.dream-loop/themes/` parallel branching, Plate-First hero architecture, easing/glass motion rules, optical blowout & nav contrast QA |
| **Still Images & Mockups** | [still-images.md](references/domains/still-images.md) | Round 0 `>=3/255` look pass, spec-verified prompts, high-res blank-glass product mockups, gentle `x4`->`x2` gigapixel tiling, LOOK vs. CLEAR review |
| **3D, Blender & Digital Twins** | [three-d-and-twins.md](references/domains/three-d-and-twins.md) | Rigged human & PBR floor, causal lookdev order, procedural Three.js sets, camera-edited `TARGET.json`, in-world telemetry, real hardware GPU receipts |
| **Games & Key Art** | [games.md](references/domains/games.md) | Game structure before taste, in-page warps + `10 fps` glitch scans, capped-`dt` reveals, exhaustive difficulty solvers, clip flicker & swapped-order noise panels |

## Quick install

Install the **entire repository** (`references/`, `templates/`, `scripts/`, and `SKILL.md` work together). Always store active working renders and rounds in your product's gitignored `.dream-loop/` folder, never inside this skill directory.

### Universal Agent Skills CLI

```sh
npx skills add kvnloo/dream-loop
```

### One-command script (symlinked for instant updates)

Clone once anywhere (for example `~/workspace/repos/dream-loop`), then link into Hermes Agent, Claude Code, Codex, Antigravity/Gemini, or Cursor with [scripts/install.sh](scripts/install.sh):

```sh
git clone https://github.com/kvnloo/dream-loop.git ~/workspace/repos/dream-loop
cd ~/workspace/repos/dream-loop

./scripts/install.sh --target hermes       # Links $HERMES_HOME/skills/creative/dream-loop
./scripts/install.sh --target claude       # Links ~/.claude/skills/dream-loop
./scripts/install.sh --target codex        # Links ~/.codex/skills/dream-loop
./scripts/install.sh --target agents       # Links ~/.agents/skills/dream-loop
./scripts/install.sh --target antigravity  # Links ~/.gemini/config/skills/dream-loop (alias: gemini)
./scripts/install.sh --target cursor       # Links ~/.cursor/skills/dream-loop
```

Run `./scripts/install.sh --help` for `--mode copy`, `--dir <path>`, `--dry-run`, and `--force`.

**Hermes Agent note (avoid ambiguous duplicates):** if you load another skills repository via `skills.external_dirs`, do not place a second `dream-loop` inside another `external_dirs` path (two copies in the same tier trigger an ambiguity refusal). Link this checkout into the profile's local directory (`$HERMES_HOME/skills/creative/dream-loop`) via `--target hermes`, which takes precedence cleanly over `external_dirs`. Verify with `skill_view(name="dream-loop")`.

### Keeping it updated

Because `install.sh` symlinks by default, fast-forwarding the clone updates every linked agent harness immediately:

```sh
git -C ~/workspace/repos/dream-loop pull --ff-only origin main
```

For unattended local checkouts, you can run a periodic `git pull --ff-only` timer (`launchd` / `systemd` / `cron`) against a clean `main` clone.

## How the loop works

1. **Lock intent & concept targets:** Record hashes, viewport/camera/seed state, COPY vs. INTENT rules in [BRIEF](templates/BRIEF.md), and `>= 3` substantive look/theme targets before coding.
2. **Baseline control & exemplar check:** Reproduce a no-change control (`< 1/255` diff) and establish form/material language before scaling out.
3. **Gate structure & optics first:** Run `overlay.py`, `crop_gate.py` / `structure_gate.py`, and `blowout_gate.py` before judging polish; escalate to a new mechanism class after two stalled trials.
4. **Swapped blind judging + null pair:** Compare candidate vs. parent in fresh read-only sessions in both A/B orders alongside a byte-identical parent-vs-parent null pair (`tie/tie`).
5. **Dual-review & explicit `CURRENT`:** Verify full-resolution detail, video/audio playback, or real-device GPU/browser checks, record every accept and reject in the discovery ledger, and mark `CURRENT` explicitly.

## Repository layout

| Path | Purpose |
| --- | --- |
| [SKILL.md](SKILL.md) | Core loop router, quick reference, and index |
| [references/domains/](references/domains/) | Domain Packs for video/`fframes`, websites/UI, still images, 3D/twins, and games |
| [references/](references/) | Target locking, gates, critics, multi-theme, fidelity, discovery tree, and field pitfalls |
| [templates/](templates/) | Briefs, preferences, judge prompts, defect ledger, and JSON schemas |
| [scripts/](scripts/) | Offline crop/structure/blowout gates, compare sheets, A/B judge runner, installer, and tests |
| [docs/RECONCILE.md](docs/RECONCILE.md) | File-by-file v2 reconciliation and compatibility notes |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Evidence standards and fork PR rules |

## Verification & tests

Python 3.10+ (Pillow, NumPy, PyYAML, jsonschema) and Node 18+ are required:

```sh
uv run --with-requirements scripts/requirements-test.txt python scripts/run_tests.py
```

Or using a standard virtual environment:

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -r scripts/requirements-test.txt
python scripts/run_tests.py
node --test scripts/*.test.mjs
python scripts/lint_skill.py
```

All tests use offline synthetic fixtures and local HTTP only; they make no paid API calls and establish helper correctness rather than visual taste.

## Credits & license

Built on [Anshu Chimala's original dream-loop](https://github.com/achimala/dream-loop) and maintained independently by [Kevin Rajan (`kvnloo`)](https://github.com/kvnloo) with Hermes Agent. The discovery ledger design draws inspiration from Tong Zheng et al., [**Dream-RSI: Recursive Self-Improvement through Evolving Worlds**](https://arxiv.org/abs/2609.14858).

[MIT licensed](LICENSE) — the original `Copyright (c) 2026 Anshu Chimala` notice and permission text are preserved unchanged.

![Original Vesper scene](assets/vesper-preview.gif)

[Original demo](https://dream-loop-demo.anshu.dev) (inherited upstream illustration, not a v2 evaluation). See [CONTRIBUTING.md](CONTRIBUTING.md) for contribution and evidence standards.

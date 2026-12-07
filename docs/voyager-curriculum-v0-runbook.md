# voyager-eureka-curriculum-v0: Card 4 runbook

Everything here is stdlib Python (3.12) and makes zero model calls. Spend rule: $0 metered API; a pay-per-token
call raises `SpendAbort` (`ABORT_SPEND`). Verdicts come only from `scripts/replay_verdict.py`.

| Stage | Command | Exit codes |
|---|---|---|
| Verdict rules (sha-freeze this file before outcomes) | `scripts/replay_verdict.py sign ...` (`--help`) | see `--help` |
| Stage 1 prefix-only replay | `scripts/replay_prefix.py run --rows R.jsonl --policy continue\|defect-stop --seed N --out TAPE.jsonl` (also `audit`) | see `--help` |
| Curriculum | `scripts/curriculum.py graph-build\|next\|ladder\|report --data DIR` | 0 ok, 2 invalid/guard-invalid/ladder refused |
| Verifier synthesis | `scripts/verifier_synth.py --calibrate CHECK EVIDENCE LABELS SPLITS` | 0 ok |
| Skill preflight tripwire | `scripts/skill_preflight.py --domain D --receipts R --lib-root L [--waive WHY]` | 0 ok, 2 invalid, 4 NO_SKILL_RECEIPT |
| Stage 2 harness | `scripts/replay_timemachine.py check-snapshot\|leak-scan\|pack\|verdict` | 0 ok, 3 contract violation |

Library side (`home/tools/skill-library/admit.py`): `check | admit | audit | index`; exit 0 ok, 1 gate failed, 2 invalid,
3 sandbox unavailable (fails closed, never runs unjailed).

## Still owed before any Stage 2 arm runs (FREEZE-AT-CARD-4)
1. Kevin: >= 10 fresh briefs across >= 5 independent families (not Quackles lineage). Director sealed holdouts are 0/5 per kind.
2. Director GEPA harness run 3485 sha, plus sha of `replay_verdict.py` recorded in the manifest.
3. Real-runtime lanes: `blender-bpy` and `node22` modules fail closed at G1/G2 here (only `python3.12` admits locally).
   Admitting a Blender or three.js skill needs a host with those runtimes.
4. Model-backed `Proposer` for verifier synthesis (default raises `NotConfigured`).

## Real-data adapter and freeze pins (`scripts/replay_ingest.py`)
- `replay_ingest.py ledger --src home/ledgers/dream-loop-failures.jsonl --out-dir D` writes `rows.jsonl` (ask fields only), `labels.jsonl` (evaluator-only `failure_type`, `skills_loaded_*`), `splits.json` (dev `< 2026-11-01`, untouched `>=`). `family = project`; `quackles*` collapse to one family. Measured: 312 rows, 89 dev / 223 untouched. Then `replay_prefix.py audit --rows D/rows.jsonl`. Ledger rows have `outcome: unknown` (it records failures, not round outcomes).
- `replay_ingest.py quackles --src <quackles-artifacts checkout> --out-dir D`: 500 build commands + 1008 review-5-scenes plates, one family. Outcome only from recorded plate status (shipped/kept=accepted, rejected=rejected, else unknown), never with `outcome_ts`. The 4 night-mushroom rounds have no recorded date and are excluded and counted.
- `replay_ingest.py manifest --dir <non-git dir>`: sha256 pin (`root_sha256`) over sorted files; excludes `cache/`, `__pycache__/`, `*.log`, `.DS_Store` (counted); refuses symlinks; ignores mtimes.

## Not measured by this PR
No Stage 1/2 outcome, win rate or lift exists yet. The tests prove the contracts (isolation, gates, verdict math), not the hypotheses.

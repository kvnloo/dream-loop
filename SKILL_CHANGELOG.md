# dream-loop skill freeze changelog

Every file in this repo is hash-frozen in `SKILL_FREEZE.json`. A PR passes the `skill-freeze` check only with all four:
1. `freeze_version` + 1, with every hash matching the new files (`python3 -I scripts/skill_freeze.py bump ...`).
2. A new entry below, filled in, with `Trigger`, `Amplifier`, `Proof` and `Approval`. Older entries are never edited.
3. An invariant + mutation suite run with a mutant kill score of at least 0.90, recorded in the manifest's `proof`.
4. Kevin's SSH signature on the new manifest (`ssh-keygen -Y sign -n director-skill-freeze SKILL_FREEZE.json`),
   checked against `.github/skill-freeze-signers` on main.

The release steps match kvnloo/home `policy/DIRECTOR_SKILL_CHANGELOG.md`; run them from this repo root with
`scripts/skill_freeze.py`.

## freeze_version 1 (2026-12-09)
- Trigger: Kevin asked for the Director and dream-loop skills to be frozen behind a strict approval process (12-09 13:02 CST).
- Amplifier: every bot pushes as kvnloo, and the main ruleset only blocks deletion and force-push, so any agent could change the skill unreviewed.
- Proof: baseline freeze of main at f9e5822 (genvideo pack, cinema_slop_gate, verify_run); the invariant + mutation suite lands with t_7c03317a and is required from freeze_version 2 on.
- Approval: t_db681e0f (owner approves the first freeze by merging this PR; no key enrolled yet)

#!/usr/bin/env python3
# Vendored from kvnloo/home tools/director_skill_freeze.py (t_db681e0f). Keep the two copies byte-identical below this line.
"""director_skill_freeze.py: hash-freeze the Director + Dream-Loop skills behind an owner-signed release (t_db681e0f).

Kevin 12-09 13:02: "we can't just accidentally break the director skill it has to be like Frozen and updates have
to go through a very strict approval process"

Every frozen file's sha256 is pinned in a manifest (home: policy/DIRECTOR_SKILL_FREEZE.json, dream-loop:
SKILL_FREEZE.json). Kevin approves a release by SIGNING the manifest bytes with his SSH key
(`ssh-keygen -Y sign -n director-skill-freeze`). The signature sits next to the manifest as `<manifest>.sig`.
GitHub cannot tell Kevin from his bots (they all push and merge as kvnloo), so a CODEOWNERS review proves nothing
here. A key the bots do not hold does.

  check      [--root R] [--require-sig] [--pin-signers FILE] [--json]
             recompute every frozen file on disk. Exit 2 on any modified, deleted or added file, a tampered
             manifest, a bad signature, or a missing required line. An unsigned manifest is a warning until a key
             is enrolled in the signers file.
  live       check every deployed copy on this host (LIVE_ROOTS, or DIRECTOR_FREEZE_LIVE_ROOTS=root:root) and pin
             the signer set in ~/.local/state/director-skill-freeze/. This is the policy/frozen.yaml live_check.
  check-pr   --base REV --head REV [--repo R]
             reads both trees from git objects and never runs head code. A PR that touches a frozen or governance
             path passes only when ALL FOUR hold: (1) freeze_version is bumped by exactly 1 and every hash matches
             the head tree; (2) policy changelog has a new, filled `## freeze_version N` entry (Trigger, Amplifier,
             Proof, Approval) and no older entry was edited; (3) the manifest's proof records a mutant kill score
             >= 0.90 (the `suite` step re-runs it); (4) the head manifest is signed by a key in the BASE signers
             file (first-key enrollment is trust-on-first-use and is printed loudly).
  suite      [--base REV --head REV] run the manifest's invariant + mutation commands; fail below 0.90 kill. With
             --base/--head it skips (exit 0) when the PR touches nothing frozen.
  bump       --approval-ref REF --reason TEXT [--proof-report JSON] [--sign-key KEY]
             the ONLY sanctioned way to change the manifest: re-hash, freeze_version + 1, needs the changelog
             entry first, drops the stale signature and prints the exact command Kevin runs to sign.
  init       write a first manifest (bootstrap); refuses if one exists.
  sign       --key KEY: Kevin's step (`ssh-keygen -Y sign`; his passphrase / touch, never a bot's).
  hash       print the computed file hashes (debug).

Stdlib only; run with `python3 -I`. Exit 0 = green, 2 = freeze violated / gate failed, 64 = usage.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SCHEMA = "director-skill-freeze/1"
NAMESPACE = "director-skill-freeze"
PRINCIPAL = "kvnloo"
KILL_FLOOR = 0.90  # hard floor: a manifest may ask for more, never less
MANIFEST_CANDIDATES = ("policy/DIRECTOR_SKILL_FREEZE.json", "SKILL_FREEZE.json")
SKIP_DIRS = {".git", "__pycache__"}
SKIP_NAMES = {".DS_Store"}
SKIP_SUFFIXES = (".pyc", ".pyo")
CHANGELOG_FIELDS = ("Trigger", "Amplifier", "Proof", "Approval")
PLACEHOLDER = re.compile(r"\b(TODO|TBD|FIXME|XXX)\b|<[^>]*>")
HOME = Path.home()
LIVE_ROOTS = (HOME / "workspace/repos/home", HOME / "workspace/repos/dream-loop")
STATE = Path(os.environ.get("DIRECTOR_FREEZE_STATE") or HOME / ".local/state/director-skill-freeze")


class Fail(Exception):
    pass


# ------------------------------------------------------------------------------------------------ hashing
def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def link_hash(target: str) -> str:
    return sha(b"symlink:" + target.encode())


def tree_sha(files: dict) -> str:
    return sha("".join(f"{p}\0{h}\n" for p, h in sorted(files.items())).encode())


def skipped(rel: str) -> bool:
    parts = rel.split("/")
    return bool(SKIP_DIRS & set(parts[:-1])) or parts[-1] in SKIP_NAMES or parts[-1].endswith(SKIP_SUFFIXES)


def control_files(m: dict, mpath: str) -> set:
    return {mpath, mpath + ".sig"}


def covered(rel: str, m: dict, mpath: str) -> bool:
    """Is this repo-relative path hashed by manifest m (frozen or governance, minus the manifest + its sig)?
    Committed files are never skipped (a committed .pyc can shadow an import); only untracked cache on disk is."""
    if rel in control_files(m, mpath):
        return False
    for p in list(m.get("frozen_paths") or []) + list(m.get("governance_paths") or []):
        if p in ("", "/", "./"):
            return True
        if p.endswith("/") and rel.startswith(p) or rel == p:
            return True
    return False


def touches(rel: str, m: dict, mpath: str) -> bool:
    return covered(rel, m, mpath) or rel in control_files(m, mpath)


def _git(repo: Path, *args: str, input: bytes | None = None, check: bool = True) -> bytes:
    p = subprocess.run(["git", "-C", str(repo), *args], input=input, capture_output=True)
    if check and p.returncode:
        raise Fail(f"git {' '.join(args[:3])}: {p.stderr.decode(errors='replace').strip()[:300]}")
    return p.stdout


def is_git(root: Path) -> bool:
    return (root / ".git").exists()


def disk_files(root: Path, m: dict, mpath: str) -> dict:
    """{rel: sha256} of every covered file on disk (tracked + untracked-not-ignored when root is a git checkout)."""
    rels: set = set()
    if is_git(root):
        tracked = {r for r in _git(root, "ls-files", "-z", "-c", "--full-name").decode().split("\0") if r}
        untracked = {r for r in _git(root, "ls-files", "-z", "-o", "--exclude-standard", "--full-name")
                     .decode().split("\0") if r and not skipped(r)}
        rels = tracked | untracked
    else:
        for d, dirs, names in os.walk(root):
            dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
            for n in names:
                rel = os.path.relpath(os.path.join(d, n), root).replace(os.sep, "/")
                if not skipped(rel):
                    rels.add(rel)
    out_files = {}
    for rel in sorted(rels):
        if not covered(rel, m, mpath):
            continue
        p = root / rel
        if p.is_symlink():
            out_files[rel] = link_hash(os.readlink(p))
        elif p.is_file():
            out_files[rel] = sha(p.read_bytes())
        # tracked but gone from disk: absent here, reported as deleted by compare()
    return out_files


class GitTree:
    """Read one revision's tree straight from git objects (never the working tree, never executes anything)."""

    def __init__(self, repo: Path, rev: str):
        self.repo, self.rev = repo, rev
        self.commit = _git(repo, "rev-parse", "--verify", rev + "^{commit}").decode().strip()
        self.entries = {}
        for rec in _git(repo, "ls-tree", "-r", "-z", "--full-tree", self.commit).decode().split("\0"):
            if rec:
                meta, path = rec.split("\t", 1)
                mode, typ, obj = meta.split()
                self.entries[path] = (mode, typ, obj)

    def blob(self, path: str) -> bytes | None:
        e = self.entries.get(path)
        if not e or e[1] != "blob":
            return None
        return _git(self.repo, "cat-file", "blob", e[2])

    def files(self, m: dict, mpath: str) -> dict:
        want = [(p, e) for p, e in self.entries.items() if covered(p, m, mpath)]
        out = {}
        if not want:
            return out
        objs = "".join(f"{e[2]}\n" for _, e in want).encode()
        raw = _git(self.repo, "cat-file", "--batch", input=objs)
        i = 0
        for path, (mode, typ, obj) in want:
            nl = raw.index(b"\n", i)
            size = int(raw[i:nl].split()[2])
            body = raw[nl + 1: nl + 1 + size]
            i = nl + 1 + size + 1
            if typ == "commit":
                out[path] = sha(b"gitlink:" + obj.encode())
            elif mode == "120000":
                out[path] = link_hash(body.decode())
            else:
                out[path] = sha(body)
        return out


def compare(expected: dict, actual: dict) -> dict:
    return {
        "modified": sorted(p for p in expected if p in actual and actual[p] != expected[p]),
        "deleted": sorted(p for p in expected if p not in actual),
        "added": sorted(p for p in actual if p not in expected),
    }


# ------------------------------------------------------------------------------------------------ manifest
def find_manifest(root: Path, names=None) -> str | None:
    for c in MANIFEST_CANDIDATES:
        if (names is not None and c in names) or (names is None and (root / c).is_file()):
            return c
    return None


def parse_manifest(raw: bytes, where: str) -> dict:
    try:
        m = json.loads(raw)
    except ValueError as e:
        raise Fail(f"{where}: manifest is not JSON ({e})")
    errs = []
    if m.get("schema") != SCHEMA:
        errs.append(f"schema != {SCHEMA}")
    if not isinstance(m.get("freeze_version"), int) or m["freeze_version"] < 1:
        errs.append("freeze_version must be an int >= 1")
    if m.get("approved_by") != PRINCIPAL:
        errs.append(f"approved_by must be {PRINCIPAL!r}")
    if not str(m.get("approval_ref") or "").strip():
        errs.append("approval_ref is empty")
    if not m.get("frozen_paths"):
        errs.append("frozen_paths is empty")
    if not isinstance(m.get("files"), dict) or not m["files"]:
        errs.append("files is empty")
    elif m.get("tree_sha256") != tree_sha(m["files"]):
        errs.append("tree_sha256 does not match files (manifest edited by hand?)")
    if errs:
        raise Fail(f"{where}: " + "; ".join(errs))
    return m


def dump_manifest(m: dict) -> bytes:
    return (json.dumps(m, indent=1, sort_keys=True) + "\n").encode()


# ------------------------------------------------------------------------------------------------ signatures
def enrolled(signers_text: str | None) -> list[str]:
    return [l for l in (signers_text or "").splitlines() if l.strip() and not l.lstrip().startswith("#")]


def fingerprints(signers_text: str | None) -> list[str]:
    out = []
    for line in enrolled(signers_text):
        m = re.search(r"(ssh-[a-z0-9-]+|ecdsa-[a-z0-9-]+|sk-[a-z0-9@.-]+)\s+([A-Za-z0-9+/=]+)", line)
        if m:
            import base64
            try:
                out.append("SHA256:" + base64.b64encode(hashlib.sha256(base64.b64decode(m[2])).digest()).decode().rstrip("="))
            except ValueError:
                out.append("unparsable-key")
    return sorted(out)


def verify_sig(manifest_bytes: bytes, sig_bytes: bytes | None, signers_text: str | None) -> tuple[bool, str]:
    if not enrolled(signers_text):
        return False, "no owner key enrolled in the signers file"
    if not sig_bytes:
        return False, "manifest is not signed (no .sig)"
    if not shutil.which("ssh-keygen"):
        return False, "ssh-keygen not found (cannot verify, failing closed)"
    with tempfile.TemporaryDirectory() as d:
        sf, sg = Path(d, "signers"), Path(d, "m.sig")
        sf.write_text(signers_text)
        sg.write_bytes(sig_bytes)
        p = subprocess.run(["ssh-keygen", "-Y", "verify", "-f", str(sf), "-I", PRINCIPAL, "-n", NAMESPACE, "-s", str(sg)],
                           input=manifest_bytes, capture_output=True)
    msg = (p.stdout + p.stderr).decode(errors="replace").strip().splitlines()
    return p.returncode == 0, (msg[0] if msg else f"ssh-keygen rc={p.returncode}")


# ------------------------------------------------------------------------------------------------ required lines
def required_line_errors(m: dict, read) -> list[str]:
    """manifest.required_lines = {path: [substring, ...]}: shared files (CODEOWNERS, required checks) stay free to
    edit, but these lines must survive. read(path) -> text or None."""
    errs = []
    for path, subs in sorted((m.get("required_lines") or {}).items()):
        text = read(path)
        if text is None:
            errs.append(f"{path}: missing")
            continue
        lines = {l.strip() for l in text.splitlines()}
        for s in subs:
            if s.strip() not in lines:
                errs.append(f"{path}: lost required line {s.strip()!r} (exact line match)")
    return errs


# ------------------------------------------------------------------------------------------------ changelog
def changelog_entry(text: str, version: int) -> str | None:
    m = re.search(rf"^## freeze_version {version}\b.*?(?=^## freeze_version |\Z)", text, re.M | re.S)
    return m[0] if m else None


def changelog_errors(text: str | None, version: int, approval_ref: str) -> list[str]:
    if text is None:
        return ["changelog file missing"]
    entry = changelog_entry(text, version)
    if not entry:
        return [f"no '## freeze_version {version}' entry"]
    errs = []
    for f in CHANGELOG_FIELDS:
        m = re.search(rf"^\s*[-*]?\s*\**{f}\**\s*:\s*(.+)$", entry, re.M)
        val = (m[1].strip() if m else "")
        need = 3 if f == "Approval" else 12
        if len(val) < need:
            errs.append(f"entry {version}: '{f}:' missing or under {need} chars")
        elif PLACEHOLDER.search(val):
            errs.append(f"entry {version}: '{f}:' still a placeholder")
    if approval_ref and approval_ref not in entry:
        errs.append(f"entry {version}: does not cite approval_ref {approval_ref!r}")
    return errs


# ------------------------------------------------------------------------------------------------ check (disk)
def check_root(root: Path, require_sig=False, pin: Path | None = None) -> dict:
    root = root.resolve()
    rep = {"root": str(root), "ok": False, "problems": [], "warnings": []}
    mpath = find_manifest(root)
    if not mpath:
        rep["problems"].append("no freeze manifest (policy/DIRECTOR_SKILL_FREEZE.json or SKILL_FREEZE.json)")
        return rep
    raw = (root / mpath).read_bytes()
    try:
        m = parse_manifest(raw, mpath)
    except Fail as e:
        rep["problems"].append(str(e))
        return rep
    rep.update(manifest=mpath, freeze_version=m["freeze_version"])
    if is_git(root):
        dirty = [r for r in _git(root, "status", "--porcelain", "-z", "--untracked-files=all").decode().split("\0")
                 if len(r) > 3 and touches(r[3:], m, mpath) and not skipped(r[3:])]
        rep["problems"] += [f"uncommitted: {r[3:]}" for r in dirty[:40]]
    diff = compare(m["files"], disk_files(root, m, mpath))
    for k, v in diff.items():
        rep["problems"] += [f"{k}: {p}" for p in v]
    rep["problems"] += required_line_errors(m, lambda p: (root / p).read_text() if (root / p).is_file() else None)
    signers_path = root / (m.get("signers") or "")
    signers = signers_path.read_text() if m.get("signers") and signers_path.is_file() else None
    sigp = root / (mpath + ".sig")
    ok, why = verify_sig(raw, sigp.read_bytes() if sigp.is_file() else None, signers)
    rep["signature"] = "valid" if ok else why
    rep["signers"] = fingerprints(signers)
    if not ok:
        if enrolled(signers) or require_sig:
            rep["problems"].append(f"signature: {why}")
        else:
            rep["warnings"].append(f"UNSIGNED: {why}; enroll Kevin's key (see the signers file)")
    if pin is not None:
        pin.parent.mkdir(parents=True, exist_ok=True)
        cur = {"signers": rep["signers"]}
        if pin.is_file():
            old = json.loads(pin.read_text())
            if old.get("signers") and old["signers"] != rep["signers"]:
                rep["problems"].append(f"signer set changed: {old['signers']} -> {rep['signers']} "
                                       f"(if Kevin did this, delete {pin} to re-pin)")
        if not pin.is_file() or not rep["problems"]:
            pin.write_text(json.dumps(cur))
    rep["ok"] = not rep["problems"]
    return rep


def _print_check(rep: dict):
    print(f"{'GREEN' if rep['ok'] else 'RED  '} {rep['root']} v{rep.get('freeze_version', '?')} "
          f"sig={rep.get('signature', '?')}")
    for p in rep["problems"][:60]:
        print(f"  FAIL {p}")
    if len(rep["problems"]) > 60:
        print(f"  ... {len(rep['problems']) - 60} more")
    for w in rep["warnings"]:
        print(f"  WARN {w}")


# ------------------------------------------------------------------------------------------------ check-pr
def check_pr(repo: Path, base: str, head: str) -> tuple[bool, list[str]]:
    out: list[str] = []
    repo = repo.resolve()
    mb_commit = _git(repo, "merge-base", base, head).decode().strip()
    B, H = GitTree(repo, mb_commit), GitTree(repo, head)
    base_m = [c for c in MANIFEST_CANDIDATES if c in B.entries]
    head_m = [c for c in MANIFEST_CANDIDATES if c in H.entries]
    if base_m:
        mpath = base_m[0]  # the base decides where the manifest lives; a PR cannot move it to look like a bootstrap
        extra = sorted(set(head_m) - {mpath})
        if extra:
            out.append(f"FAIL head adds a second manifest {extra}; base manifest is {mpath}")
            return False, out
    else:
        mpath = head_m[0] if head_m else None
    if not mpath:
        out.append("PASS no freeze manifest at base or head: nothing is frozen")
        return True, out
    braw, hraw = B.blob(mpath), H.blob(mpath)
    if hraw is None:
        out.append(f"FAIL head deletes {mpath}: unfreezing needs a signed release, not a deletion")
        return False, out
    try:
        mh = parse_manifest(hraw, f"head:{mpath}")
    except Fail as e:
        out.append(f"FAIL {e}")
        return False, out
    mb = parse_manifest(braw, f"base:{mpath}") if braw is not None else None

    changed = [p for p in _git(repo, "diff", "--name-only", "-z", "--no-renames", B.commit, H.commit)
               .decode().split("\0") if p]
    touched = sorted(p for p in changed if touches(p, mh, mpath) or (mb and touches(p, mb, mpath)))

    def head_text(p):
        b = H.blob(p)
        return b.decode(errors="replace") if b is not None else None

    ok = True
    # Always: the head tree must equal the head manifest, and the required lines must survive.
    diff = compare(mh["files"], H.files(mh, mpath))
    bad = [f"{k}: {p}" for k, v in diff.items() for p in v]
    if mb:  # paths base froze but head no longer covers are an unfreeze: still hashed against base's set
        dropped = sorted(p for p in B.files(mb, mpath) if not covered(p, mh, mpath))
        if dropped and not touched:
            bad += [f"unfrozen without release: {p}" for p in dropped]
        elif dropped:
            out.append(f"NOTE head stops freezing {len(dropped)} path(s) (needs the signed release below): {dropped[:5]}")
    if bad:
        ok = False
        out.append(f"FAIL head tree != head manifest ({len(bad)}): " + "; ".join(bad[:12]))
    rl = required_line_errors(mh, head_text) + (required_line_errors(mb, head_text) if mb else [])
    if rl:
        ok = False
        out += [f"FAIL required line: {e}" for e in sorted(set(rl))]

    if mb is None:
        out.append(f"PASS bootstrap: base has no {mpath}; head manifest v{mh['freeze_version']} is the first freeze "
                   "(the owner approves it by merging this PR)")
        return ok, out
    if not touched:
        if hraw != braw:
            ok = False
            out.append("FAIL manifest bytes changed but no frozen path did")
        out.append(f"PASS touches no frozen path ({len(changed)} changed files)" if ok else "")
        return ok, [l for l in out if l]

    out.append(f"INFO PR touches {len(touched)} frozen/governance path(s): {touched[:8]}{' ...' if len(touched) > 8 else ''}")
    # (1) version bump + hashes
    c1 = mh["freeze_version"] == mb["freeze_version"] + 1 and not bad
    out.append(f"{'PASS' if c1 else 'FAIL'} (1) freeze_version {mb['freeze_version']} -> {mh['freeze_version']} "
               f"(must be +1) and every hash matches the head tree")
    # (2) changelog
    cl_path = mh.get("changelog") or mb.get("changelog")
    errs = ["manifest names no changelog"] if not cl_path else []
    if cl_path:
        bt, ht = B.blob(cl_path), head_text(cl_path)
        if bt is not None and (ht is None or bt.decode(errors="replace").strip() not in ht):
            errs.append(f"{cl_path}: an older entry was edited or removed (the changelog is append-only)")
        if bt is not None and changelog_entry(bt.decode(errors="replace"), mh["freeze_version"]):
            errs.append(f"entry {mh['freeze_version']} already existed at base")
        errs += changelog_errors(ht, mh["freeze_version"], str(mh.get("approval_ref") or ""))
    c2 = not errs
    out.append(f"{'PASS' if c2 else 'FAIL'} (2) changelog entry {mh['freeze_version']}" + (": " + "; ".join(errs) if errs else ""))
    # (3) mutation proof
    pr = mh.get("proof") or {}
    floor = max(KILL_FLOOR, float((mh.get("suite") or {}).get("min_kill") or 0))
    try:
        ks, killed, total = float(pr.get("kill_score")), int(pr.get("killed")), int(pr.get("total"))
        c3 = total > 0 and ks >= floor and abs(killed / total - ks) < 0.005
        why3 = f"kill {killed}/{total} = {ks:.3f} (floor {floor:.2f})"
    except (TypeError, ValueError):
        c3, why3 = False, "manifest.proof has no kill_score/killed/total (run `bump --proof-report`)"
    out.append(f"{'PASS' if c3 else 'FAIL'} (3) invariant + mutation proof: {why3}; the director-skill-suite check re-runs it")
    # (4) owner signature, verified against the BASE signers (a PR cannot vouch for itself)
    s_path = mb.get("signers") or mh.get("signers")
    bsig = B.blob(s_path) if s_path else None
    base_signers = bsig.decode(errors="replace") if bsig is not None else None
    sig = H.blob(mpath + ".sig")
    if enrolled(base_signers):
        c4, why4 = verify_sig(hraw, sig, base_signers)
        why4 = f"base signers {fingerprints(base_signers)}: {why4}"
    else:
        head_signers = head_text(mh.get("signers") or "") if mh.get("signers") else None
        c4, why4 = verify_sig(hraw, sig, head_signers)
        why4 = (f"KEY ENROLLMENT (trust on first use): base has no key; head enrolls {fingerprints(head_signers)}. "
                f"Kevin: confirm this fingerprint is YOUR key before merging. {why4}")
        allowed = {mh.get("signers"), cl_path, mpath, mpath + ".sig"}
        other = [p for p in touched if p not in allowed]
        if other:
            c4 = False
            why4 += f"; an enrollment PR may change only the signers file + changelog + manifest, not {other[:5]}"
    c4 = c4 and mh.get("approved_by") == PRINCIPAL and bool(str(mh.get("approval_ref") or "").strip())
    out.append(f"{'PASS' if c4 else 'FAIL'} (4) owner signature ({NAMESPACE}, principal {PRINCIPAL}): {why4}; "
               f"approval_ref={mh.get('approval_ref')!r}")
    return ok and c1 and c2 and c3 and c4, out


# ------------------------------------------------------------------------------------------------ suite
def run_suite(root: Path, report_dir: Path | None = None, bootstrap: bool = False) -> tuple[bool, list[str], dict | None]:
    """bootstrap=True (the base branch has no manifest yet): a suite script that has not landed is a warning, so the
    first freeze can merge before the suite does. Every later release needs every script (fail closed)."""
    root = root.resolve()
    mpath = find_manifest(root)
    if not mpath:
        return False, ["FAIL no manifest"], None
    m = json.loads((root / mpath).read_text())
    s = m.get("suite") or {}
    floor = max(KILL_FLOOR, float(s.get("min_kill") or 0))
    out, ok = [], True
    rd = Path(report_dir or tempfile.mkdtemp(prefix="dsf-suite-"))
    rd.mkdir(parents=True, exist_ok=True)
    report = rd / "MUTATION_REPORT.json"
    cmds = [("invariants", c) for c in s.get("invariants") or []]
    if s.get("mutation"):
        cmds.append(("mutation", s["mutation"]))
    if not cmds:
        return False, ["FAIL manifest.suite lists no invariant or mutation command (fail closed)"], None
    for kind, argv in cmds:
        argv = [a.replace("{report}", str(report)).replace("{python}", sys.executable) for a in argv]
        script = next((a for a in argv[1:] if a.endswith(".py")), None)
        if script and not (root / script).is_file():
            if bootstrap:
                out.append(f"WARN {kind}: {script} has not landed yet (allowed only for the first freeze)")
                if kind == "mutation":
                    report = None
                continue
            ok = False
            out.append(f"FAIL {kind}: {script} is not in the repo yet (fail closed until the suite lands)")
            continue
        p = subprocess.run(argv, cwd=root, capture_output=True, text=True)
        tail = ((p.stdout or "") + (p.stderr or "")).strip().splitlines()[-3:]
        out.append(f"{'PASS' if p.returncode == 0 else 'FAIL'} {kind}: {' '.join(argv)} rc={p.returncode} {' | '.join(tail)}")
        ok &= p.returncode == 0
    rep = None
    if s.get("mutation") and report is not None:
        try:
            rep = json.loads(report.read_text())
            ks = float(rep["kill_score"])
            good = ks >= floor and int(rep.get("total") or 0) > 0
            out.append(f"{'PASS' if good else 'FAIL'} mutant kill {rep.get('killed')}/{rep.get('total')} = {ks:.3f} (floor {floor:.2f})")
            ok &= good
        except (OSError, ValueError, KeyError, TypeError) as e:
            ok = False
            out.append(f"FAIL mutation report {report} unreadable ({type(e).__name__}: {e})")
    return ok, out, rep


# ------------------------------------------------------------------------------------------------ bump / init / sign
def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sign(root: Path, mpath: str, key: str) -> int:
    p = subprocess.run(["ssh-keygen", "-Y", "sign", "-f", key, "-n", NAMESPACE, str(root / mpath)])
    return p.returncode


def sign_hint(root: Path, mpath: str) -> str:
    return (f"Kevin signs (his key, not a bot's):\n  ssh-keygen -Y sign -f ~/.ssh/director_freeze_ed25519 -n {NAMESPACE} "
            f"{root / mpath}\n  (writes {mpath}.sig; commit it with the manifest)")


def bump(root: Path, approval_ref: str, reason: str, proof_report: str | None, key: str | None) -> int:
    root = root.resolve()
    mpath = find_manifest(root)
    if not mpath:
        print("bump: no manifest; use init for the first freeze", file=sys.stderr)
        return 64
    m = parse_manifest((root / mpath).read_bytes(), mpath)
    new_v = m["freeze_version"] + 1
    cl = m.get("changelog")
    errs = changelog_errors((root / cl).read_text() if cl and (root / cl).is_file() else None, new_v, approval_ref)
    if errs:
        print(f"bump: write the changelog entry first ({cl}):\n  " + "\n  ".join(errs) + "\n\nTemplate:\n"
              f"## freeze_version {new_v} ({_now()[:10]})\n- Trigger: why this change is needed now\n"
              f"- Amplifier: what made the old version fail repeatedly\n"
              f"- Proof: invariant suite result + mutant kill score (>= {KILL_FLOOR:.2f})\n"
              f"- Approval: {approval_ref}\n", file=sys.stderr)
        return 2
    m.update(freeze_version=new_v, approval_ref=approval_ref, reason=reason, frozen_at=_now())
    if proof_report:
        r = json.loads(Path(proof_report).read_text())
        m["proof"] = {"kill_score": float(r["kill_score"]), "killed": int(r["killed"]), "total": int(r["total"])}
    else:
        m.pop("proof", None)
        print("bump: no --proof-report; condition (3) will fail until you bump with one", file=sys.stderr)
    m["files"] = disk_files(root, m, mpath)
    m["tree_sha256"] = tree_sha(m["files"])
    (root / mpath).write_bytes(dump_manifest(m))
    sig = root / (mpath + ".sig")
    if sig.exists():
        sig.unlink()
    print(f"bumped {mpath} to freeze_version {new_v} ({len(m['files'])} files)")
    if key:
        return _sign(root, mpath, key)
    print(sign_hint(root, mpath))
    return 0


def init(root: Path, mpath: str, frozen: list, governance: list, changelog: str, signers: str, approval_ref: str,
         reason: str, suite: dict, required_lines: dict) -> int:
    root = root.resolve()
    if (root / mpath).exists():
        print(f"init: {mpath} exists; use bump", file=sys.stderr)
        return 64
    m = {"schema": SCHEMA, "freeze_version": 1, "approved_by": PRINCIPAL, "approval_ref": approval_ref,
         "reason": reason, "frozen_at": _now(), "frozen_paths": frozen, "governance_paths": governance,
         "changelog": changelog, "signers": signers, "suite": suite, "required_lines": required_lines}
    m["files"] = disk_files(root, m, mpath)
    m["tree_sha256"] = tree_sha(m["files"])
    (root / mpath).parent.mkdir(parents=True, exist_ok=True)
    (root / mpath).write_bytes(dump_manifest(m))
    print(f"wrote {mpath} v1 ({len(m['files'])} files)")
    return 0


# ------------------------------------------------------------------------------------------------ cli
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="director_skill_freeze.py", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--root", default=".")
    c.add_argument("--require-sig", action="store_true")
    c.add_argument("--pin-signers")
    c.add_argument("--json", action="store_true")
    lv = sub.add_parser("live")
    lv.add_argument("--json", action="store_true")
    p = sub.add_parser("check-pr")
    p.add_argument("--base", required=True)
    p.add_argument("--head", default="HEAD")
    p.add_argument("--repo", default=".")
    s = sub.add_parser("suite")
    s.add_argument("--root", default=".")
    s.add_argument("--report-dir")
    s.add_argument("--base")
    s.add_argument("--head", default="HEAD")
    b = sub.add_parser("bump")
    b.add_argument("--root", default=".")
    b.add_argument("--approval-ref", required=True)
    b.add_argument("--reason", required=True)
    b.add_argument("--proof-report")
    b.add_argument("--sign-key")
    i = sub.add_parser("init")
    i.add_argument("--root", default=".")
    i.add_argument("--manifest", required=True)
    i.add_argument("--frozen-path", action="append", required=True)
    i.add_argument("--governance-path", action="append", default=[])
    i.add_argument("--changelog", required=True)
    i.add_argument("--signers", required=True)
    i.add_argument("--approval-ref", required=True)
    i.add_argument("--reason", required=True)
    i.add_argument("--suite-json", default="{}")
    i.add_argument("--required-lines-json", default="{}")
    g = sub.add_parser("sign")
    g.add_argument("--root", default=".")
    g.add_argument("--key", required=True)
    h = sub.add_parser("hash")
    h.add_argument("--root", default=".")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "check":
            rep = check_root(Path(a.root), a.require_sig, Path(a.pin_signers) if a.pin_signers else None)
            print(json.dumps(rep, indent=1)) if a.json else _print_check(rep)
            return 0 if rep["ok"] else 2
        if a.cmd == "live":
            env = os.environ.get("DIRECTOR_FREEZE_LIVE_ROOTS")
            roots = [Path(r) for r in env.split(":")] if env else list(LIVE_ROOTS)
            reps = [check_root(r, pin=STATE / (r.name + ".signers.json")) for r in roots]
            if a.json:
                print(json.dumps(reps, indent=1))
            else:
                for r in reps:
                    _print_check(r)
            return 0 if all(r["ok"] for r in reps) else 2
        if a.cmd == "check-pr":
            good, lines = check_pr(Path(a.repo), a.base, a.head)
            print("\n".join(lines))
            print("director-skill-freeze: " + ("PASS" if good else "FAIL (fail closed)"))
            return 0 if good else 2
        if a.cmd == "suite":
            root = Path(a.root)
            boot = False
            if a.base:
                mb = _git(root, "merge-base", a.base, a.head).decode().strip()
                boot = not any(GitTree(root, mb).blob(c) is not None for c in MANIFEST_CANDIDATES)
                ch = [x for x in _git(root, "diff", "--name-only", "-z", "--no-renames", mb, a.head).decode().split("\0") if x]
                mp = find_manifest(root)
                m = json.loads((root / mp).read_text()) if mp else None
                if not m or not any(touches(x, m, mp) for x in ch):
                    print("SKIP suite: PR touches no frozen path")
                    return 0
            good, lines, _ = run_suite(root, Path(a.report_dir) if a.report_dir else None, bootstrap=boot)
            print("\n".join(lines))
            return 0 if good else 2
        if a.cmd == "bump":
            return bump(Path(a.root), a.approval_ref, a.reason, a.proof_report, a.sign_key)
        if a.cmd == "init":
            return init(Path(a.root), a.manifest, a.frozen_path, a.governance_path, a.changelog, a.signers,
                        a.approval_ref, a.reason, json.loads(a.suite_json), json.loads(a.required_lines_json))
        if a.cmd == "sign":
            root = Path(a.root).resolve()
            return _sign(root, find_manifest(root), a.key)
        if a.cmd == "hash":
            root = Path(a.root).resolve()
            mp = find_manifest(root)
            m = json.loads((root / mp).read_text())
            print(json.dumps(disk_files(root, m, mp), indent=1, sort_keys=True))
            return 0
    except Fail as e:
        print(f"director-skill-freeze: FAIL {e}", file=sys.stderr)
        return 2
    return 64


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Mutation testing for the dream-loop gate stack (Stryker-style, stdlib only).

Copies the skill into throwaway temp workspaces, applies one mutation at a time to a gate
script, skill doc, or gate config, and runs that target's tests against the mutant.
A mutant is KILLED when any test command fails or times out, and SURVIVES when every
command still passes. The live repo is never written.

  python3 scripts/mutation_test.py                    # all targets, fail if score < 0.90
  python3 scripts/mutation_test.py --targets verify_run.py --jobs 4
  python3 scripts/mutation_test.py --list             # print mutants only, run nothing

Operators:
  CMP_BOUNDARY   <-> <=, > <-> >=         CMP_NEGATE   < -> >=, <= -> >, > -> <=, >= -> <
  EQ_FLIP        == <-> !=, in <-> not in, is <-> is not
  BOOL_OP        and <-> or               BOOL_CONST   True <-> False
  NOT_DROP       `not x` -> `x`
  EXIT_SOFTEN    non-zero exit/return code (1..6) -> 0
  THRESH_X2 / THRESH_DIV2   numeric threshold literal * 2.0 / 2.0
  GUARD_DELETE   `if <guard>:` that appends a failure / returns / raises -> `if False:`
  APPEND_DROP    `failed.append(...)` (and missing/reasons/failures) -> `pass`
  DOC_LINE_DROP  delete every skill-doc line naming a gate token
  JSON_NUM_X2 / JSON_NUM_DIV2 / JSON_ENTRY_DROP   gate config loosening

Score = killed / (total - invalid - equivalent). Equivalent mutants (changes that cannot
alter behaviour) are listed with a written reason in scripts/mutation_equivalents.json; the
report lists every survivor so a reviewer can decide between "write a test" and "equivalent".
Exit 0 when score >= --min-score, 1 otherwise, 2 on setup errors (baseline red, bad args).
"""
from __future__ import annotations

import argparse
import ast
import concurrent.futures as cf
import copy
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent
EQUIV_PATH = SCRIPT_DIR / "mutation_equivalents.json"
# Copy everything the docs link to (lint_skill.py checks links); only VCS and caches are skipped.
COPY_IGNORE = shutil.ignore_patterns(".git", "node_modules", "__pycache__", ".worktrees")

INV = "scripts/invariants.test.py"
LINT = "scripts/lint_skill.py"
# Each target maps to the test commands that guard it (relative to the skill root; fastest first).
PY_TARGETS: dict[str, list[str]] = {
    "scripts/cinema_slop_gate.py": ["scripts/cinema_slop_gate.test.py", "scripts/cinema_slop_boundaries.test.py", INV],
    "scripts/verify_run.py": ["scripts/verify_run.test.py", "scripts/run_gate_boundaries.test.py", INV],
    "scripts/veo_runner.py": ["scripts/veo_runner.test.py", "scripts/run_gate_boundaries.test.py", INV],
    "scripts/prefilter_gate.py": ["scripts/prefilter_gate.test.py", "scripts/prefilter_boundaries.test.py", INV],
    "scripts/blowout_gate.py": ["scripts/blowout_gate.test.py", "scripts/run_gate_boundaries.test.py", INV],
    "scripts/skill_preflight.py": ["scripts/skill_preflight.test.py", "scripts/run_gate_boundaries.test.py", INV],
}
DOC_TARGETS: dict[str, list[str]] = {
    "SKILL.md": [LINT, INV],
    "references/domains/generative-video.md": [LINT, INV],
}
JSON_TARGETS: dict[str, list[str]] = {
    "scripts/gates.json": [LINT, INV],
    "references/audio-targets.json": ["scripts/run_gate_boundaries.test.py", INV],
}
# Only keys some code reads are mutated: a key no program consumes cannot be killed by any behavioural
# test. The unread keys (audio allow-lists, required roles) are agent-facing data frozen by FROZEN.json.
JSON_SCOPE: dict[str, set[str]] = {
    "references/audio-targets.json": {"integrated_lufs", "lufs_tolerance", "true_peak_max_dbtp", "voice_deny"},
}
# Pure transport / rendering code with no gate decision in it.
SKIP_FUNCS: dict[str, set[str]] = {
    "scripts/veo_runner.py": {"_gcloud_token", "_http_json"},
    "scripts/blowout_gate.py": {"_render_preview"},
}
DOC_TOKENS = ["verify_run.py", "cinema_slop_gate.py", "veo_runner.py", "prefilter_gate.py", "blowout_gate.py",
              "EXAMPLES_LOG.md", "RUBRIC.md", "BUDGET.json", "--ticket", "never done"]
FAIL_LISTS = {"failed", "missing", "reasons", "failures"}
# Tests that must never be used to kill mutants: they hash files, so they kill everything.
FORBIDDEN_TESTS = {"scripts/frozen_manifest.test.py"}

CMP_BOUNDARY = {ast.Lt: ast.LtE, ast.LtE: ast.Lt, ast.Gt: ast.GtE, ast.GtE: ast.Gt}
CMP_NEGATE = {ast.Lt: ast.GtE, ast.LtE: ast.Gt, ast.Gt: ast.LtE, ast.GtE: ast.Lt}
EQ_FLIP = {ast.Eq: ast.NotEq, ast.NotEq: ast.Eq, ast.In: ast.NotIn, ast.NotIn: ast.In, ast.Is: ast.IsNot,
           ast.IsNot: ast.Is}
OP_SYM = {ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">=", ast.Eq: "==", ast.NotEq: "!=", ast.In: "in",
          ast.NotIn: "not in", ast.Is: "is", ast.IsNot: "is not"}


@dataclass
class Mutant:
    target: str
    op: str
    line: int
    col: int
    detail: str
    node_index: int = -1          # index into _walk() order for AST mutants
    payload: dict = field(default_factory=dict)
    original: str = ""
    mutated: str = ""

    @property
    def key(self) -> str:
        return f"{self.target}:{self.line}:{self.col}:{self.op}:{self.detail}"


# ----------------------------------------------------------------------------------------------
# Python AST mutants
# ----------------------------------------------------------------------------------------------
def _walk(tree: ast.AST) -> list[ast.AST]:
    """Deterministic pre-order walk that also records parents."""
    out: list[ast.AST] = []
    stack: list[ast.AST] = [tree]
    while stack:
        n = stack.pop()
        out.append(n)
        kids = list(ast.iter_child_nodes(n))
        for k in kids:
            k._parent = n  # type: ignore[attr-defined]
        stack.extend(reversed(kids))
    return out


def _ancestors(n: ast.AST):
    while hasattr(n, "_parent"):
        n = n._parent  # type: ignore[attr-defined]
        yield n


def _enclosing_func(n: ast.AST) -> str | None:
    for a in _ancestors(n):
        if isinstance(a, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return a.name
    return None


def _in_main_guard(n: ast.AST) -> bool:
    for a in _ancestors(n):
        if isinstance(a, ast.If) and "__name__" in ast.unparse(a.test):
            return True
    return False


def _call_name(c: ast.AST) -> str:
    if isinstance(c, ast.Call):
        f = c.func
        if isinstance(f, ast.Name):
            return f.id
        if isinstance(f, ast.Attribute):
            return f.attr
    return ""


def _is_fail_append(stmt: ast.AST) -> bool:
    return (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call)
            and isinstance(stmt.value.func, ast.Attribute) and stmt.value.func.attr == "append"
            and isinstance(stmt.value.func.value, ast.Name) and stmt.value.func.value.id in FAIL_LISTS)


def _is_threshold_const(n: ast.Constant) -> bool:
    v = n.value
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v == 0:
        return False
    # Numerical-safety literals, not policy: division epsilons (1e-6, 1e-4) and integer clamp floors
    # such as max(1, ...) / min(w - 1, ...). Stryker skips numeric literals entirely for the same reason.
    if abs(v) < 1e-3 or (isinstance(v, int) and v == 1):
        return False
    chain = list(_ancestors(n))
    for a in chain:
        if isinstance(a, (ast.Subscript, ast.Slice)):
            return False
        if isinstance(a, ast.keyword) and a.arg in {"axis", "ndigits", "indent", "timeout", "radius"}:
            return False
        if isinstance(a, ast.Call) and _call_name(a) in {"round", "range", "token_hex", "exit", "uint8"}:
            return False
        if isinstance(a, (ast.Return,)):
            return False   # exit codes are EXIT_SOFTEN's job
        if isinstance(a, ast.Compare):
            return True
        if isinstance(a, ast.arguments):
            return True    # function default
        if isinstance(a, ast.Call) and _call_name(a) in {"max", "min"}:
            return True
        if isinstance(a, ast.Call) and _call_name(a) == "add_argument":
            return True    # CLI default thresholds
        if isinstance(a, (ast.Assign, ast.AnnAssign)):
            tgts = a.targets if isinstance(a, ast.Assign) else [a.target]
            names = [t.id for t in tgts if isinstance(t, ast.Name)]
            return any(x.isupper() for x in names) or isinstance(a._parent, ast.Module)  # type: ignore[attr-defined]
        if isinstance(a, (ast.FunctionDef, ast.stmt)) and not isinstance(a, (ast.Expr,)):
            if isinstance(a, (ast.If, ast.While)):
                continue
            return False
    return False


def _is_exit_const(n: ast.Constant) -> bool:
    v = n.value
    if isinstance(v, bool) or not isinstance(v, int) or not (1 <= v <= 6):
        return False
    p = getattr(n, "_parent", None)
    if isinstance(p, ast.Return):
        return True
    if isinstance(p, ast.IfExp) and isinstance(getattr(p, "_parent", None), ast.Return) and n is not p.test:
        return True
    if isinstance(p, ast.Assign) and any(isinstance(t, ast.Name) and "exit" in t.id for t in p.targets):
        return True
    if isinstance(p, ast.Call) and _call_name(p) == "exit" and p.args and p.args[0] is n:
        return True
    return False


# Keyword flags that only change filesystem plumbing or output formatting, never a gate decision.
COSMETIC_KWARGS = {"parents", "exist_ok", "indent"}


def _is_cosmetic_flag(n: ast.Constant) -> bool:
    kw = getattr(n, "_parent", None)
    if not isinstance(kw, ast.keyword):
        return False
    if kw.arg in COSMETIC_KWARGS:
        return True
    # sort_keys on printed output is formatting; sort_keys inside a hash input is not (skill_preflight).
    if kw.arg == "sort_keys":
        return any(isinstance(a, ast.Call) and _call_name(a) == "print" for a in _ancestors(kw))
    return False


def py_mutants(target: str, src: str) -> list[Mutant]:
    tree = ast.parse(src)
    nodes = _walk(tree)
    lines = src.splitlines()
    skip = SKIP_FUNCS.get(target, set())
    out: list[Mutant] = []

    def add(op: str, n: ast.AST, idx: int, detail: str, **payload) -> None:
        line = getattr(n, "lineno", 0)
        out.append(Mutant(target, op, line, getattr(n, "col_offset", 0), detail, idx, payload,
                          original=lines[line - 1].strip() if line else ""))

    for idx, n in enumerate(nodes):
        if _enclosing_func(n) in skip or _in_main_guard(n):
            continue
        if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str):
            continue   # docstrings
        if isinstance(n, ast.Compare):
            for i, op in enumerate(n.ops):
                t = type(op)
                if t in CMP_BOUNDARY:
                    add("CMP_BOUNDARY", n, idx, f"{i}:{OP_SYM[t]}->{OP_SYM[CMP_BOUNDARY[t]]}", i=i, new=CMP_BOUNDARY[t].__name__)
                    add("CMP_NEGATE", n, idx, f"{i}:{OP_SYM[t]}->{OP_SYM[CMP_NEGATE[t]]}", i=i, new=CMP_NEGATE[t].__name__)
                elif t in EQ_FLIP:
                    add("EQ_FLIP", n, idx, f"{i}:{OP_SYM[t]}->{OP_SYM[EQ_FLIP[t]]}", i=i, new=EQ_FLIP[t].__name__)
        elif isinstance(n, ast.BoolOp):
            add("BOOL_OP", n, idx, "and->or" if isinstance(n.op, ast.And) else "or->and")
        elif isinstance(n, ast.Constant) and isinstance(n.value, bool):
            if _is_cosmetic_flag(n):
                continue
            add("BOOL_CONST", n, idx, f"{n.value}->{not n.value}")
        elif isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Not):
            add("NOT_DROP", n, idx, "not x->x")
        elif isinstance(n, ast.Constant) and _is_exit_const(n):
            add("EXIT_SOFTEN", n, idx, f"{n.value}->0")
        elif isinstance(n, ast.Constant) and _is_threshold_const(n):
            add("THRESH_X2", n, idx, f"{n.value}*2")
            add("THRESH_DIV2", n, idx, f"{n.value}/2")
        elif isinstance(n, ast.If):
            body_hits = any(_is_fail_append(s) or isinstance(s, (ast.Return, ast.Raise)) for s in n.body)
            if body_hits:
                add("GUARD_DELETE", n, idx, "if->if False")
        elif _is_fail_append(n):
            par = getattr(n, "_parent", None)
            if isinstance(par, ast.If) and len(par.body) == 1 and n in par.body:
                continue   # GUARD_DELETE on the parent already removes this
            add("APPEND_DROP", n, idx, "append->pass")
    return out


class _Apply(ast.NodeTransformer):
    def __init__(self, m: Mutant, index_of: dict[int, int]):
        self.m, self.index_of = m, index_of

    def visit(self, node):  # type: ignore[override]
        if self.index_of.get(id(node)) == self.m.node_index:
            return self.mutate(node)
        return self.generic_visit(node)

    def mutate(self, n):
        m = self.m
        if m.op in {"CMP_BOUNDARY", "CMP_NEGATE", "EQ_FLIP"}:
            n.ops[m.payload["i"]] = getattr(ast, m.payload["new"])()
        elif m.op == "BOOL_OP":
            n.op = ast.Or() if isinstance(n.op, ast.And) else ast.And()
        elif m.op == "BOOL_CONST":
            n.value = not n.value
        elif m.op == "NOT_DROP":
            return n.operand
        elif m.op == "EXIT_SOFTEN":
            n.value = 0
        elif m.op == "THRESH_X2":
            n.value = n.value * 2.0
        elif m.op == "THRESH_DIV2":
            n.value = n.value / 2.0
        elif m.op == "GUARD_DELETE":
            n.test = ast.Constant(False)
        elif m.op == "APPEND_DROP":
            return ast.Pass()
        return n


def apply_py(src: str, m: Mutant) -> tuple[str, str]:
    tree = ast.parse(src)
    nodes = _walk(tree)
    index_of = {id(n): i for i, n in enumerate(nodes)}
    stmt = next((a for a in [nodes[m.node_index], *_ancestors(nodes[m.node_index])] if isinstance(a, ast.stmt)), None)
    stmt_idx = index_of.get(id(stmt)) if stmt is not None else None
    new = _Apply(m, index_of).visit(tree)
    ast.fix_missing_locations(new)
    code = ast.unparse(new)
    snippet = ""
    if stmt_idx is not None:
        new_nodes = _walk(new)
        if stmt_idx < len(new_nodes):
            snippet = ast.unparse(new_nodes[stmt_idx]).splitlines()[0][:200]
    return code, snippet


# ----------------------------------------------------------------------------------------------
# Doc / JSON mutants
# ----------------------------------------------------------------------------------------------
def doc_mutants(target: str, text: str) -> list[Mutant]:
    out = []
    for tok in DOC_TOKENS:
        hits = [i + 1 for i, l in enumerate(text.splitlines()) if tok in l]
        if hits:
            out.append(Mutant(target, "DOC_LINE_DROP", hits[0], 0, tok, payload={"token": tok},
                              original=f"{len(hits)} line(s) naming {tok}"))
    return out


def apply_doc(text: str, m: Mutant) -> tuple[str, str]:
    tok = m.payload["token"]
    kept = [l for l in text.splitlines(keepends=True) if tok not in l]
    return "".join(kept), f"removed {len(text.splitlines()) - len(kept)} line(s) naming {tok}"


def _json_paths(obj, prefix=()):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield prefix + (k,), v
            yield from _json_paths(v, prefix + (k,))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield prefix + (i,), v
            yield from _json_paths(v, prefix + (i,))


def json_mutants(target: str, text: str) -> list[Mutant]:
    data = json.loads(text)
    scope = JSON_SCOPE.get(target)
    out = []
    for path, v in _json_paths(data):
        if scope is not None and path[0] not in scope:
            continue
        ps = "/".join(map(str, path))
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v != 0:
            out.append(Mutant(target, "JSON_NUM_X2", 0, 0, ps, payload={"path": list(path), "f": 2.0}, original=f"{ps}={v}"))
            out.append(Mutant(target, "JSON_NUM_DIV2", 0, 0, ps, payload={"path": list(path), "f": 0.5}, original=f"{ps}={v}"))
        elif isinstance(v, (dict, str)) and isinstance(path[-1], int):
            out.append(Mutant(target, "JSON_ENTRY_DROP", 0, 0, ps, payload={"path": list(path)}, original=f"{ps}={json.dumps(v)[:80]}"))
    return out


def apply_json(text: str, m: Mutant) -> tuple[str, str]:
    data = json.loads(text)
    *head, last = m.payload["path"]
    cur = data
    for k in head:
        cur = cur[k]
    if m.op == "JSON_ENTRY_DROP":
        dropped = cur.pop(last)
        snippet = f"dropped {json.dumps(dropped)[:80]}"
    else:
        cur[last] = float(cur[last]) * float(m.payload["f"])
        snippet = f"{m.detail}={cur[last]}"
    return json.dumps(data, indent=2) + "\n", snippet


def all_mutants(root: Path, only: set[str] | None) -> list[Mutant]:
    ms: list[Mutant] = []
    for t in PY_TARGETS:
        if not only or t in only or Path(t).name in only:
            ms += py_mutants(t, (root / t).read_text(encoding="utf-8"))
    for t in DOC_TARGETS:
        if not only or t in only or Path(t).name in only:
            ms += doc_mutants(t, (root / t).read_text(encoding="utf-8"))
    for t in JSON_TARGETS:
        if not only or t in only or Path(t).name in only:
            ms += json_mutants(t, (root / t).read_text(encoding="utf-8"))
    return ms


def tests_for(target: str) -> list[str]:
    return PY_TARGETS.get(target) or DOC_TARGETS.get(target) or JSON_TARGETS[target]


def materialise(m: Mutant, original: str) -> tuple[str, str]:
    if m.target in PY_TARGETS:
        return apply_py(original, m)
    if m.target in DOC_TARGETS:
        return apply_doc(original, m)
    return apply_json(original, m)


# ----------------------------------------------------------------------------------------------
# Execution
# ----------------------------------------------------------------------------------------------
def _run_tests(ws: Path, tests: list[str], timeout: float) -> tuple[str, str]:
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    for t in tests:
        try:
            r = subprocess.run([sys.executable, str(ws / t)], cwd=ws, capture_output=True, text=True,
                               timeout=timeout, env=env)
        except subprocess.TimeoutExpired:
            return "killed", f"{t}: timeout>{timeout:.0f}s"
        if r.returncode != 0:
            tail = (r.stdout + r.stderr).strip().splitlines()
            hint = next((l for l in reversed(tail) if l.startswith(("FAIL:", "ERROR:", "AssertionError", "FAILED"))),
                        tail[-1] if tail else "")
            return "killed", f"{t}: rc={r.returncode} {hint[:160]}"
    return "survived", ""


_WS: Path | None = None


def _worker_init(src_root: str) -> None:
    global _WS
    _WS = Path(tempfile.mkdtemp(prefix="dl-mut-ws-"))
    shutil.copytree(src_root, _WS / "skill", ignore=COPY_IGNORE)
    _WS = _WS / "skill"


def _worker_run(job: tuple[dict, float]) -> dict:
    md, timeout = job
    m = Mutant(**md)
    assert _WS is not None
    path = _WS / m.target
    original = path.read_text(encoding="utf-8")
    t0 = time.monotonic()
    try:
        code, snippet = materialise(m, original)
        if m.target in PY_TARGETS:
            compile(code, m.target, "exec")
    except Exception as exc:  # noqa: BLE001 — any construction failure is an invalid mutant
        return {**md, "status": "invalid", "why": f"{type(exc).__name__}: {exc}", "seconds": 0.0}
    try:
        path.write_text(code, encoding="utf-8")
        status, why = _run_tests(_WS, tests_for(m.target), timeout)
    finally:
        path.write_text(original, encoding="utf-8")
    return {**md, "mutated": snippet, "status": status, "why": why, "seconds": round(time.monotonic() - t0, 2)}


def baseline(root: Path, targets: list[str]) -> dict[str, float]:
    ws = Path(tempfile.mkdtemp(prefix="dl-mut-base-")) / "skill"
    shutil.copytree(root, ws, ignore=COPY_IGNORE)
    times: dict[str, float] = {}
    try:
        for t in sorted({x for tg in targets for x in tests_for(tg)}):
            if t in FORBIDDEN_TESTS:
                raise SystemExit(f"refusing hash-based test as a mutant killer: {t}")
            t0 = time.monotonic()
            r = subprocess.run([sys.executable, str(ws / t)], cwd=ws, capture_output=True, text=True, timeout=600)
            times[t] = time.monotonic() - t0
            if r.returncode != 0:
                sys.stderr.write((r.stdout + r.stderr)[-3000:])
                raise SystemExit(f"baseline red: {t} rc={r.returncode}; fix tests before mutating")
    finally:
        shutil.rmtree(ws.parent, ignore_errors=True)
    return times


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def summarise(results: list[dict], equivalents: dict[str, str], min_score: float, meta: dict) -> dict:
    by_target: dict[str, dict] = {}
    for r in results:
        m = Mutant(**{k: r[k] for k in Mutant.__dataclass_fields__})
        r["key"] = m.key
        if r["status"] == "survived" and m.key in equivalents:
            r["status"] = "equivalent"
            r["why"] = equivalents[m.key]
        s = by_target.setdefault(r["target"], {"total": 0, "killed": 0, "survived": 0, "invalid": 0, "equivalent": 0})
        s["total"] += 1
        s[r["status"]] += 1
    for s in by_target.values():
        denom = s["total"] - s["invalid"] - s["equivalent"]
        s["score"] = round(s["killed"] / denom, 4) if denom else 1.0
    tot = {k: sum(s[k] for s in by_target.values()) for k in ("total", "killed", "survived", "invalid", "equivalent")}
    denom = tot["total"] - tot["invalid"] - tot["equivalent"]
    tot["score"] = round(tot["killed"] / denom, 4) if denom else 1.0
    by_op: dict[str, dict] = {}
    for r in results:
        o = by_op.setdefault(r["op"], {"total": 0, "killed": 0, "survived": 0})
        o["total"] += 1
        if r["status"] in ("killed", "survived"):
            o[r["status"]] += 1
    used = {r["key"] for r in results}
    return {
        "schema": "dream-loop.mutation-report/1",
        **meta,
        "min_score": min_score,
        "ok": tot["score"] >= min_score,
        "totals": tot,
        "by_target": dict(sorted(by_target.items())),
        "by_operator": dict(sorted(by_op.items())),
        "survivors": [r for r in results if r["status"] == "survived"],
        "equivalents": [r for r in results if r["status"] == "equivalent"],
        "stale_equivalent_keys": sorted(k for k in equivalents if k not in used),
        "mutants": results,
    }


def render_md(rep: dict) -> str:
    t = rep["totals"]
    out = [
        "# Mutation report: dream-loop gate stack", "",
        f"- Generated: {rep['generated_at']}  ",
        f"- Source commit: `{rep.get('git_head') or 'n/a'}`  ",
        f"- Mutants: {t['total']} total, {t['killed']} killed, {t['survived']} survived, "
        f"{t['equivalent']} equivalent, {t['invalid']} invalid  ",
        f"- **Kill score: {t['score'] * 100:.1f}%** (gate: {rep['min_score'] * 100:.0f}%), "
        f"**{'PASS' if rep['ok'] else 'FAIL'}**  ",
        f"- Wall time: {rep['wall_seconds']:.0f}s on {rep['jobs']} workers", "",
        "Score = killed / (total - invalid - equivalent). A mutant is killed when a guarding test fails or times out.", "",
        "## By target", "", "| target | total | killed | survived | equivalent | invalid | score |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for k, s in rep["by_target"].items():
        out.append(f"| `{k}` | {s['total']} | {s['killed']} | {s['survived']} | {s['equivalent']} | {s['invalid']} | {s['score'] * 100:.1f}% |")
    out += ["", "## By operator", "", "| operator | total | killed | survived |", "|---|---:|---:|---:|"]
    for k, s in rep["by_operator"].items():
        out.append(f"| {k} | {s['total']} | {s['killed']} | {s['survived']} |")
    out += ["", f"## Surviving mutants ({len(rep['survivors'])})", ""]
    if not rep["survivors"]:
        out.append("None.")
    for r in rep["survivors"]:
        out.append(f"- `{r['key']}`  \n  was: `{r['original'][:160]}`  \n  now: `{r.get('mutated', '')[:160]}`")
    out += ["", f"## Equivalent mutants ({len(rep['equivalents'])})", "",
            "Each is excluded from the score with the reason recorded in `scripts/mutation_equivalents.json`.", ""]
    for r in rep["equivalents"]:
        out.append(f"- `{r['key']}`: {r['why']}")
    if rep["stale_equivalent_keys"]:
        out += ["", "## Stale equivalent keys (no longer generated; prune them)", ""]
        out += [f"- `{k}`" for k in rep["stale_equivalent_keys"]]
    out += ["", "## Target hashes at run time", ""]
    out += [f"- `{k}` `{v}`" for k, v in rep["target_sha256"].items()]
    return "\n".join(out) + "\n"


FROZEN_PATH = SCRIPT_DIR / "FROZEN.json"


def frozen_files() -> list[str]:
    """Every file whose edit changes what the gates enforce or how strictly they are tested."""
    tests = {t for ts in [*PY_TARGETS.values(), *DOC_TARGETS.values(), *JSON_TARGETS.values()] for t in ts}
    return sorted({*PY_TARGETS, *DOC_TARGETS, *JSON_TARGETS, *tests, "scripts/mutation_test.py",
                   "scripts/mutation_equivalents.json"})


def write_frozen(rep: dict) -> None:
    files = {f: _sha(SKILL_ROOT / f) for f in frozen_files()}
    FROZEN_PATH.write_text(json.dumps({
        "schema": "dream-loop.frozen/1",
        "policy": "Gate scripts, gate docs, gate config and their tests are frozen. Changing any listed file "
                  "fails scripts/frozen_manifest.test.py until `python3 scripts/mutation_test.py --freeze` "
                  "re-runs the full mutation suite and it still kills >= min_score of mutants. Commit the new "
                  "FROZEN.json and MUTATION_REPORT.md in the same PR so the reviewer sees the score.",
        "min_score": rep["min_score"],
        "mutation_score": rep["totals"]["score"],
        "mutants": {k: rep["totals"][k] for k in ("total", "killed", "survived", "equivalent", "invalid")},
        "frozen_at": rep["generated_at"],
        "files": files,
    }, indent=2) + "\n", encoding="utf-8")
    print(f"froze {len(files)} files at score {rep['totals']['score']}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--root", type=Path, default=SKILL_ROOT, help="skill root to copy (never modified)")
    p.add_argument("--targets", default="", help="comma list of target paths or file names (default: all)")
    p.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) // 2))
    p.add_argument("--min-score", type=float, default=0.90)
    p.add_argument("--timeout-factor", type=float, default=4.0)
    p.add_argument("--out-dir", type=Path, default=None, help="write MUTATION_REPORT.json/.md here")
    p.add_argument("--equivalents", type=Path, default=EQUIV_PATH)
    p.add_argument("--list", action="store_true", help="list mutants and exit")
    p.add_argument("--limit", type=int, default=0, help="run only the first N mutants (smoke runs)")
    p.add_argument("--freeze", action="store_true",
                   help="on a full passing run, rewrite scripts/FROZEN.json (the only way to approve a gate edit)")
    a = p.parse_args(argv)

    root = a.root.resolve()
    only = {x.strip() for x in a.targets.split(",") if x.strip()} or None
    mutants = all_mutants(root, only)
    if not mutants:
        p.exit(2, "no mutants generated (check --targets)\n")
    if a.limit:
        mutants = mutants[: a.limit]
    if a.list:
        for m in mutants:
            print(f"{m.key}\t{m.original[:100]}")
        print(json.dumps({"mutants": len(mutants)}))
        return 0

    equivalents = json.loads(a.equivalents.read_text()) if a.equivalents.is_file() else {}
    equivalents = {k: v for k, v in equivalents.items() if not k.startswith("_")}
    targets = sorted({m.target for m in mutants})
    t0 = time.monotonic()
    base = baseline(root, targets)
    timeouts = {tg: max(20.0, a.timeout_factor * sum(base[t] for t in tests_for(tg))) for tg in targets}
    print(f"baseline green: {', '.join(f'{k}={v:.1f}s' for k, v in sorted(base.items()))}", file=sys.stderr)
    print(f"running {len(mutants)} mutants on {a.jobs} workers", file=sys.stderr)

    jobs = [(asdict(m), timeouts[m.target]) for m in mutants]
    results: list[dict] = []
    with cf.ProcessPoolExecutor(max_workers=a.jobs, initializer=_worker_init, initargs=(str(root),)) as ex:
        for i, r in enumerate(ex.map(_worker_run, jobs, chunksize=1), 1):
            results.append(r)
            if r["status"] == "survived":
                print(f"[{i}/{len(jobs)}] SURVIVED {r['target']}:{r['line']} {r['op']} {r['detail']}", file=sys.stderr)
            elif i % 50 == 0:
                print(f"[{i}/{len(jobs)}] ...", file=sys.stderr)

    try:
        head = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    except OSError:
        head = ""
    meta = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "git_head": head or None,
        "jobs": a.jobs,
        "wall_seconds": round(time.monotonic() - t0, 1),
        "baseline_seconds": {k: round(v, 2) for k, v in base.items()},
        "target_sha256": {t: _sha(root / t) for t in targets},
        "tests_by_target": {t: tests_for(t) for t in targets},
        "python": sys.version.split()[0],
    }
    rep = summarise(results, equivalents, a.min_score, meta)
    if a.out_dir:
        a.out_dir.mkdir(parents=True, exist_ok=True)
        (a.out_dir / "MUTATION_REPORT.json").write_text(json.dumps(rep, indent=2) + "\n", encoding="utf-8")
        (a.out_dir / "MUTATION_REPORT.md").write_text(render_md(rep), encoding="utf-8")
    if a.freeze:
        if only or a.limit or a.root.resolve() != SKILL_ROOT:
            p.exit(2, "--freeze needs a full run of this checkout (no --targets/--limit/--root)\n")
        if not rep["ok"]:
            print(f"not freezing: score {rep['totals']['score']} < {a.min_score}", file=sys.stderr)
        else:
            write_frozen(rep)
    print(json.dumps({"ok": rep["ok"], **rep["totals"],
                      "by_target": {k: v["score"] for k, v in rep["by_target"].items()}}))
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

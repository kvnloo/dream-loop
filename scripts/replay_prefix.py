#!/usr/bin/env python3
"""Stage 1 offline prefix-only replay (Dream-RSI protocol). No model, no render, no spend.

A policy sees a `PrefixView`: only rows with ts strictly before the decision time, with each row's
outcome shown only if that outcome was itself recorded before the decision. The view is built from the
filtered rows; future rows are never stored on it, so there is no accessor to reach them.

Evaluator-only code (labels, scoring, held-out answers) lives in replay_evaluator.py and replay_verdict.py.
Policies live in replay_policies.py. Neither may import the evaluator (checked by import-graph test P7).

Row: {id, ts, family, kind, defect_id?, deps?, outcome?, outcome_ts?, text?}  (ts in epoch seconds or any
comparable number). Outcomes: 'rejected' | 'no_improvement' | 'recurred' | 'accepted' | 'unknown'.
"""
import argparse
import hashlib
import importlib.util
import json
import random
from pathlib import Path

ACTIONS = {'CONTINUE', 'STOP_REALLOCATE', 'ASK_OWNER'}
MAX_LABEL_QUERY_FRACTION = 0.10
# What the policy may know about the row being decided: its ask, never its outcome or labels.
ASK_FIELDS = ('id', 'ts', 'family', 'kind', 'defect_id', 'deps', 'text')


class SplitsMismatch(Exception):
    pass


class HeldOutAlreadyConsumed(Exception):
    pass


class LabelNotCharged(Exception):
    pass


# --- seams (each is deliberately mutated by the leak-suite mutation test) -------------------------------

def visible(row_ts, t):
    """Strictly before: equal-timestamp peers are hidden (P3)."""
    return row_ts < t


def prefix_cutoff(t):
    return t


def rng_for(seed):
    return random.Random(seed)


def verify_splits(path, expected_sha):
    got = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    if got != expected_sha:
        raise SplitsMismatch(f'splits.json sha256 {got} != frozen {expected_sha}')
    return got


def label_gate(charged):
    """Owner labels are invisible unless a charged query was issued (P6)."""
    if not charged:
        raise LabelNotCharged('owner label requires a charged ASK_OWNER query')


# --- split store ------------------------------------------------------------------------------------------

class SplitStore:
    """dev / calibration / untouched by lineage. The untouched split is readable exactly once (P8)."""

    def __init__(self, splits_path, expected_sha):
        self.sha = verify_splits(splits_path, expected_sha)
        self._splits = json.loads(Path(splits_path).read_text())
        self._untouched_read = False

    def ids(self, name):
        if name == 'untouched':
            return self._read_untouched()
        return list(self._splits[name])

    def _read_untouched(self):
        if self._untouched_read:
            raise HeldOutAlreadyConsumed('untouched split already consumed')
        self._untouched_read = True
        return list(self._splits['untouched'])


# --- the view ---------------------------------------------------------------------------------------------

class PrefixView:
    def __init__(self, rows, t, label_source=None, label_budget=0):
        self.t = t
        cut = prefix_cutoff(t)
        kept = []
        for r in rows:
            if not visible(r['ts'], cut):
                continue
            r = dict(r)
            if r.get('outcome_ts') is None or not visible(r['outcome_ts'], cut):
                r.pop('outcome', None)
                r.pop('outcome_ts', None)
            kept.append(r)
        kept.sort(key=lambda r: (r['ts'], r['id']))
        self._rows = tuple(kept)
        self._by_id = {r['id']: r for r in kept}
        self._label_source = label_source
        self._budget = label_budget
        self.owner_units_spent = 0
        self._asked = set()

    def rows(self):
        return [dict(r) for r in self._rows]

    def get(self, row_id):
        r = self._by_id.get(row_id)
        return dict(r) if r else None

    def known_ids(self):
        return set(self._by_id)

    def query_owner_label(self, row_id, charged=False):
        label_gate(charged)
        if self._label_source is None or row_id in self._asked or self.owner_units_spent >= self._budget:
            return None
        self._asked.add(row_id)
        self.owner_units_spent += 1
        return self._label_source(row_id)


# --- runner -----------------------------------------------------------------------------------------------

def run(rows, policy, decision_points, seed=0, label_source=None):
    """Replay `policy` at each (decision_id, t, candidate_row_id). Returns the decision tape (list of dicts).

    The tape records `seen`: exactly the row ids the policy was shown, so leakage is auditable.
    """
    rng = rng_for(seed)
    budget = int(len(decision_points) * MAX_LABEL_QUERY_FRACTION)
    spent = 0
    tape = []
    by_id = {r['id']: r for r in rows}
    for did, t, cand in decision_points:
        view = PrefixView(rows, t, label_source, max(0, budget - spent))
        entry: dict = dict(decision=did, t=t, candidate=cand, seen=sorted(view.known_ids()))
        ask = {k: by_id[cand][k] for k in ASK_FIELDS if k in by_id[cand]} if cand in by_id else None
        if ask and any(d not in view.known_ids() for d in ask.get('deps', [])):
            entry.update(action='UNSUPPORTED', reason='dependency_closure', value_estimate=None)
            tape.append(entry)
            continue
        act = policy(view, ask, rng)
        kind = act.get('kind') if isinstance(act, dict) else None
        if kind == 'ASK_OWNER':
            label = view.query_owner_label(act['row_id'], charged=True)
            entry.update(action='ASK_OWNER', row_id=act['row_id'], label_returned=label is not None)
            spent += view.owner_units_spent
        elif kind in ACTIONS:
            entry.update(action=kind, **{k: v for k, v in act.items() if k != 'kind'})
        else:
            entry.update(action='UNKNOWN', reason='unsupported_action')
        entry['value_estimate'] = None   # P5: counterfactual value is never claimed
        entry['owner_units'] = view.owner_units_spent
        tape.append(entry)
    return tape


def tape_bytes(tape):
    return ''.join(json.dumps(e, sort_keys=True) + '\n' for e in tape).encode()


# --- CLI --------------------------------------------------------------------------------------------------

def load_rows(path):
    return [json.loads(x) for x in Path(path).read_text().splitlines() if x.strip()]


def audit(rows):
    """PREREG 2.0 support audit: counts only, computed before any outcome is examined."""
    fam = {}
    for r in rows:
        f = fam.setdefault(r['family'], dict(rows=0, with_ts_and_text=0, with_outcome=0, with_owner_verdict=0))
        f['rows'] += 1
        f['with_ts_and_text'] += bool(r.get('ts') is not None and r.get('text'))
        f['with_outcome'] += r.get('outcome') not in (None, 'unknown')
        f['with_owner_verdict'] += bool(r.get('owner_verdict'))
    decisions = sum(f['with_outcome'] for f in fam.values())
    eligible = len(fam) >= 5 and decisions >= 30
    return dict(families=len(fam), decisions_with_outcome=decisions, eligible=eligible,
                reason=None if eligible else 'support', per_family=fam)


def _load_policy(name):
    here = Path(__file__).with_name('replay_policies.py')
    spec = importlib.util.spec_from_file_location('replay_policies', here)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.POLICIES[name]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='cmd', required=True)
    a_ = sub.add_parser('audit', help='write support counts for a rows.jsonl')
    a_.add_argument('--rows', required=True)
    r_ = sub.add_parser('run', help='replay a built-in policy over decision points = every row')
    r_.add_argument('--rows', required=True)
    r_.add_argument('--policy', default='defect-stop')
    r_.add_argument('--seed', type=int, default=0)
    r_.add_argument('--out', required=True, help='decision tape jsonl (must not exist)')
    a = p.parse_args()
    rows = load_rows(a.rows)
    if a.cmd == 'audit':
        print(json.dumps(audit(rows), sort_keys=True))
        return
    out = Path(a.out)
    if out.exists():
        p.exit(2, 'out exists; choose a new name\n')
    points = [(r['id'], r['ts'], r['id']) for r in sorted(rows, key=lambda r: (r['ts'], r['id']))]
    tape = run(rows, _load_policy(a.policy), points, seed=a.seed)
    out.write_bytes(tape_bytes(tape))
    print(json.dumps(dict(decisions=len(tape), sha256=hashlib.sha256(tape_bytes(tape)).hexdigest())))


if __name__ == '__main__':
    main()

#!/usr/bin/env python3
"""Automatic Curriculum Manager (ACM): capability-gap graph, ZPD-band scheduler, graduation ladder.

Stdlib only. Pure functions (`build_graph`, `select`, `advance`, `recenter`) plus a thin CLI.
The 60-80% band is a design parameter from the preregistration, not an established constant. Every
decision carries a seeded random exploration slot, which doubles as the random-curriculum control.

Capability event row (graph input):  {cap, ts, outcome: success|fail|unknown, failure_type?: F1..F5,
                                      defect_id?, skill_id?, domain?}
Candidate task:  {task_id, caps[], defect_ids?[], negative_controls[], pilot_p?}
Defect ids come from the defect ledger only. A candidate naming an id the ledger has never seen is dropped.
"""
import argparse
import hashlib
import importlib.util
import json
import math
import random
from pathlib import Path

LEVELS = ('STUDIED', 'TECHNICAL', 'MECHANISM', 'TRANSFER', 'OWNER')
SEVERITY = {'F5': 3, 'F2': 2, 'F1': 2, 'F3': 1, 'F4': 1}
HALF_LIFE_S = 30 * 86400
BAND = (0.60, 0.80)
CENTER, HALF_WIDTH = 0.70, 0.10
NOT_EVIDENCE = {'catalog', 'attendance', 'transcript_length', 'judge_score'}
DAY = 86400


class PlanningAborted(Exception):
    """defect_guard reported invalid evidence (exit 2). The whole planning step fails closed."""


class LadderError(Exception):
    pass


def _guard():
    spec = importlib.util.spec_from_file_location('defect_guard', Path(__file__).with_name('defect_guard.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# --- capability-gap graph ---------------------------------------------------------------------------------

def build_graph(events, now):
    """Beta posterior per capability. `unknown` outcomes never change a/b or gap weight (C12)."""
    nodes = {}
    for e in sorted(events, key=lambda e: (e['ts'], e['cap'])):
        n = nodes.setdefault(e['cap'], dict(cap_id=e['cap'], domain=e.get('domain'), a=1.0, b=1.0, n_trials=0,
                                            n_unknown=0, last_practiced=None, defect_ids=[], skill_ids=[],
                                            gap_weight=0.0, level_state=None))
        if e.get('defect_id') and e['defect_id'] not in n['defect_ids']:
            n['defect_ids'].append(e['defect_id'])
        if e.get('skill_id') and e['skill_id'] not in n['skill_ids']:
            n['skill_ids'].append(e['skill_id'])
        if e['outcome'] == 'unknown':
            n['n_unknown'] += 1
            continue
        decay = 0.5 ** (max(0.0, now - e['ts']) / HALF_LIFE_S)
        n['n_trials'] += 1
        n['last_practiced'] = e['ts'] if n['last_practiced'] is None else max(n['last_practiced'], e['ts'])
        if e['outcome'] == 'success':
            n['a'] += 1
            n['gap_weight'] -= decay            # mastery credit
        elif e['outcome'] == 'fail':
            n['b'] += 1
            n['gap_weight'] += SEVERITY.get(e.get('failure_type'), 1) * decay
        else:
            raise ValueError(f"bad outcome {e['outcome']!r}")
    for n in nodes.values():
        n['gap_weight'] = max(0.0, round(n['gap_weight'], 9))
        n['p_hat'] = n['a'] / (n['a'] + n['b'])
    return dict(nodes=nodes, now=now)


def predicted_p(graph, candidate):
    """Mean posterior of the candidate's caps; unknown caps are Beta(1,1)=0.5, shrunk by the coupon pilot when n<3."""
    ps, ns = [], []
    for c in candidate['caps']:
        n = graph['nodes'].get(c)
        ps.append(n['p_hat'] if n else 0.5)
        ns.append(n['n_trials'] if n else 0)
    p, n = sum(ps) / len(ps), min(ns)
    if n < 3 and candidate.get('pilot_p') is not None:
        w = (3 - n) / 3
        p = (1 - w) * p + w * candidate['pilot_p']
    return p


def gap_of(graph, candidate):
    return sum(graph['nodes'][c]['gap_weight'] for c in candidate['caps'] if c in graph['nodes'])


def band_score(p, gap):
    return gap * max(0.0, 1 - abs(p - CENTER) / HALF_WIDTH)


def recenter(band, recent_success, last_adjust_index, index):
    """Band is re-centered +-0.05 when realized success over the last 10 leaves [0.50, 0.90]; at most once per 10 tasks."""
    if len(recent_success) < 10 or index - last_adjust_index < 10:
        return band, False
    m = sum(recent_success[-10:]) / 10
    if m < 0.50:
        return (round(band[0] - 0.05, 2), round(band[1] - 0.05, 2)), True
    if m > 0.90:
        return (round(band[0] + 0.05, 2), round(band[1] + 0.05, 2)), True
    return band, False


# --- scheduler --------------------------------------------------------------------------------------------

def select(graph, candidates, seed, defect_check, known_defects=None, band=BAND, slots=4):
    """Returns a decision tape. `defect_check(defect_id)` -> 0 allowed, 3 STOP, 2 invalid (aborts the step).

    Order of hard filters: void (no negative control) -> unknown defect id -> defect_guard. Then 2 band slots,
    1 stretch slot (p < band low), 1 uniform exploration slot; leftover slots backfill by gap score.
    """
    rng = random.Random(seed)
    rows, eligible = [], []
    for c in sorted(candidates, key=lambda c: c['task_id']):
        p = predicted_p(graph, c)
        row = dict(task_id=c['task_id'], p_hat=round(p, 6), in_band=band[0] <= p <= band[1], state='eligible')
        if not c.get('negative_controls'):
            row.update(state='void', reason='no_negative_control')
        elif known_defects is not None and any(d not in known_defects for d in c.get('defect_ids', [])):
            row.update(state='rejected', reason='defect_id_not_in_ledger')
        else:
            for d in c.get('defect_ids', []):
                code = defect_check(d)
                if code == 2:
                    raise PlanningAborted(f'defect_guard invalid evidence for {d}')
                if code == 3:
                    row.update(state='needs_owner_checkpoint', reason=f'STOP {d}')
                    break
        rows.append(row)
        if row['state'] == 'eligible':
            eligible.append((c, row))
    chosen, taken = [], set()

    def pick(pool, k, slot):
        n = 0
        for c, r in pool:
            if n >= k or len(chosen) >= slots:
                return
            if c['task_id'] not in taken:
                chosen.append((c, r, slot))
                taken.add(c['task_id'])
                n += 1

    def rank(e):
        return (-band_score(e[1]['p_hat'], gap_of(graph, e[0])), e[0]['task_id'])

    pick(sorted([e for e in eligible if e[1]['in_band']], key=rank), 2, 'band')
    pick(sorted([e for e in eligible if e[1]['p_hat'] < band[0]], key=lambda e: (-gap_of(graph, e[0]), e[0]['task_id'])), 1, 'stretch')
    rest = [e for e in eligible if e[0]['task_id'] not in taken]
    if rest:
        pick([rest[rng.randrange(len(rest))]], 1, 'explore')
    pick(sorted([e for e in eligible if e[0]['task_id'] not in taken], key=rank), slots, 'backfill')
    by_id = {c['task_id']: slot for c, r, slot in chosen}
    for r in rows:
        r['chosen'] = by_id.get(r['task_id'])
    return dict(seed=seed, band=list(band), slots=slots, candidates=rows, selected=[c['task_id'] for c, _, _ in chosen])


def tape_json(decision):
    return json.dumps(decision, sort_keys=True, indent=1) + '\n'


# --- ladder -----------------------------------------------------------------------------------------------

def _need(cond, msg):
    if not cond:
        raise LadderError(msg)


def _sha(e):
    s = e.get('sha256')
    _need(isinstance(s, str) and len(s) == 64, 'evidence must be hash-bound (sha256)')


def advance(state, evidence):
    """state: {cap, level|None, env_pin, history[]}. Returns a new state or raises LadderError. No skipping."""
    _need(evidence.get('kind') not in NOT_EVIDENCE, f"{evidence.get('kind')} is not graduation evidence")
    cur = state.get('level')
    idx = -1 if cur is None else LEVELS.index(cur)
    _need(idx + 1 < len(LEVELS), 'already at OWNER')
    target = LEVELS[idx + 1]
    want = evidence.get('target')
    _need(want == target, f'no skipping: next level is {target}, evidence targets {want}')
    _sha(evidence)
    hist = state.get('history', [])
    if target == 'STUDIED':
        _need(evidence.get('kind') == 'source_read' and evidence.get('prediction'), 'STUDIED needs source read + prediction')
        _need(evidence.get('prediction_ts', 1) < evidence.get('coupon_ts', 2), 'prediction must be recorded before the coupon')
    elif target == 'TECHNICAL':
        g = evidence.get('gates', {})
        _need(all(g.get(k) == 'pass' for k in ('G0', 'G1', 'G2', 'G3')), 'TECHNICAL needs G0-G3 pass in the real runtime')
    elif target == 'MECHANISM':
        c = evidence.get('control', {})
        _need(c.get('effect_with_intervention') and c.get('vanishes_in_null'), 'MECHANISM needs a falsifying control')
        _need(evidence.get('native_crop_receipt'), 'MECHANISM needs a native-crop receipt')
    elif target == 'TRANSFER':
        mech = next(h for h in reversed(hist) if h['level'] == 'MECHANISM')
        _need(evidence['ts'] - mech['ts'] >= DAY, 'TRANSFER needs >= 24h after MECHANISM')
        _need(evidence.get('other_tasks_between', 0) >= 3, 'TRANSFER needs >= 3 other tasks in between')
        _need(evidence.get('project') != mech.get('project') or evidence.get('scale') != mech.get('scale'),
              'TRANSFER must differ in project or scale')
        _need(evidence.get('unseen') is True and evidence.get('verifier_tuned_on_it') is False,
              'TRANSFER needs a delayed unseen task, verifier not tuned on it')
    elif target == 'OWNER':
        _need(evidence.get('owner_decision') == 'accept' and evidence.get('artifact_sha256') and evidence.get('version'),
              'OWNER needs an explicit owner accept bound to an artifact sha and version')
        _need(not evidence.get('working_preview'), 'KEEP AS WORKING PREVIEW never becomes OWNER')
    rec = dict(level=target, ts=evidence.get('ts'), sha256=evidence['sha256'], project=evidence.get('project'),
               scale=evidence.get('scale'))
    return dict(state, level=target, history=hist + [rec])


def demote_if_env_changed(state, current_pin):
    if state.get('level') and state.get('env_pin') != current_pin:
        idx = LEVELS.index(state['level'])
        lvl = None if idx == 0 else LEVELS[idx - 1]
        return dict(state, level=lvl, env_pin=current_pin, history=state.get('history', [])[:-1] if lvl else [])
    return state


def new_state(cap, env_pin):
    return dict(cap=cap, level=None, env_pin=env_pin, history=[])


# --- CLI --------------------------------------------------------------------------------------------------

def _jsonl(path):
    p = Path(path)
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()] if p.exists() else []


def _defect_checker(ledger):
    guard = _guard()

    def check(d):
        try:
            return 3 if guard.check(ledger, d)['dispatch'] == 'STOP' else 0
        except (OSError, ValueError, TypeError, KeyError):
            return 2
    return check


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='cmd', required=True)
    for name in ('graph-build', 'next', 'ladder', 'report'):
        s = sub.add_parser(name)
        s.add_argument('--data', required=True, type=Path, help='dir with events.jsonl, candidates.json, defects.jsonl')
        s.add_argument('--now', type=float, default=None)
        if name == 'next':
            s.add_argument('--seed', type=int, default=0)
            s.add_argument('--slots', type=int, default=4)
        if name == 'ladder':
            s.add_argument('--append', type=Path, help='JSON {cap, env_pin?, evidence}; appended to ladder.jsonl if valid')
    a = p.parse_args()
    d = a.data
    now = a.now if a.now is not None else max([e['ts'] for e in _jsonl(d / 'events.jsonl')] or [0])
    if a.cmd == 'graph-build':
        g = build_graph(_jsonl(d / 'events.jsonl'), now)
        (d / 'graph.json').write_text(json.dumps(g, sort_keys=True, indent=1) + '\n')
        print(json.dumps(dict(caps=len(g['nodes']))))
    elif a.cmd == 'next':
        g = json.loads((d / 'graph.json').read_text())
        cands = json.loads((d / 'candidates.json').read_text())
        ledger = d / 'defects.jsonl'
        try:
            known = {r['defect_id'] for r in _jsonl(ledger)}
            dec = select(g, cands, a.seed, _defect_checker(ledger), known, slots=a.slots)
        except (PlanningAborted, ValueError, KeyError, TypeError) as e:
            p.exit(2, f'planning aborted: {e}\n')
        print(tape_json(dec), end='')
    elif a.cmd == 'ladder':
        rows = _jsonl(d / 'ladder.jsonl')
        if a.append:
            req = json.loads(a.append.read_text())
            st = ladder_states(rows).get(req['cap'], new_state(req['cap'], req.get('env_pin')))
            try:
                new = advance(st, req['evidence'])
            except LadderError as e:
                p.exit(2, f'ladder refused: {e}\n')
            with (d / 'ladder.jsonl').open('a') as f:
                f.write(json.dumps(dict(cap=req['cap'], level=new['level'], env_pin=req.get('env_pin'),
                                        evidence=req['evidence']), sort_keys=True) + '\n')
            rows = _jsonl(d / 'ladder.jsonl')
        print(json.dumps({k: v['level'] for k, v in ladder_states(rows).items()}, sort_keys=True))
    elif a.cmd == 'report':
        g = json.loads((d / 'graph.json').read_text())
        top = sorted(g['nodes'].values(), key=lambda n: (-n['gap_weight'], n['cap_id']))[:5]
        print(json.dumps(dict(caps=len(g['nodes']), top_gaps=[(n['cap_id'], n['gap_weight'], round(n['p_hat'], 3)) for n in top]),
                         sort_keys=True))


def ladder_states(rows):
    st = {}
    for r in rows:
        s = st.setdefault(r['cap'], new_state(r['cap'], r.get('env_pin')))
        s = advance(s, r['evidence'])
        st[r['cap']] = s
    return st


if __name__ == '__main__':
    main()

"""Stage 1 leakage + cheat tests P1-P9 and the seven mutations (ARCHITECTURE-SPEC 5.5 item 7).

`leak_suite(P)` returns the list of failed property names for a replay_prefix-shaped module `P`. The suite
must return [] on the real module and a non-empty list under each mutation (a green suite that cannot go
red proves nothing).
"""
import ast
import contextlib
import hashlib
import importlib.util
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).parent


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, HERE / file)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


P = load('replay_prefix', 'replay_prefix.py')
POL = load('replay_policies', 'replay_policies.py')
EV = load('replay_evaluator', 'replay_evaluator.py')
V = load('replay_verdict', 'replay_verdict.py')

SENTINEL = 'FUTURE-SENTINEL-7f3a'


def row(i, ts, family='f1', **kw):
    d = dict(id=i, ts=ts, family=family, kind='round', text=f'ask {i}')
    d.update(kw)
    return d


def corpus():
    """ts 10,20 are past; 30 ties with the decision; 40 is the future and carries the sentinel."""
    return [
        row('r1', 10, defect_id='d', outcome='rejected', outcome_ts=15),
        row('r2', 20, defect_id='d', outcome='no_improvement', outcome_ts=35),   # outcome after t=30
        row('r3', 30, defect_id='d', deps=['r1']),
        row('r4', 40, defect_id='d', text=SENTINEL, outcome='accepted', outcome_ts=45),
    ]


def spy_policy(log):
    def pol(view, cand, rng):
        log.append(json.dumps([view.rows(), sorted(view.known_ids()), rng.random()], sort_keys=True))
        return {'kind': 'CONTINUE'}
    return pol


def leak_suite(M, splits_dir=None):
    failed = []
    rows = corpus()

    def check(name, ok):
        if not ok:
            failed.append(name)

    # P1 + P3: strictly-before, nothing future reachable through the public API
    v = M.PrefixView(rows, 30)
    reachable = json.dumps([v.rows(), sorted(v.known_ids()), [v.get(i) for i in ('r1', 'r2', 'r3', 'r4')]])
    check('P1_no_future_rows', all(r['id'] in ('r1', 'r2') for r in v.rows()) and v.get('r4') is None)
    check('P2_sentinel_not_reachable', SENTINEL not in reachable)
    check('P3_equal_timestamp_hidden', v.get('r3') is None)
    # outcome recorded after t is hidden; outcome before t is visible
    check('P1b_late_outcome_hidden', 'outcome' not in v.get('r2') and v.get('r1').get('outcome') == 'rejected')

    # P2: sentinel never in policy inputs or the tape
    log = []
    tape = M.run(rows, spy_policy(log), [('d1', 30, 'r3')], seed=1)
    check('P2_sentinel_absent_from_policy_input', SENTINEL not in ''.join(log))
    check('P2_sentinel_absent_from_tape', SENTINEL not in M.tape_bytes(tape).decode())

    # P4: dependency closure incomplete -> UNSUPPORTED (not zero)
    t4 = M.run([row('x', 5, deps=['ghost'])], lambda v, c, r: {'kind': 'CONTINUE'}, [('d', 9, 'x')])
    check('P4_unsupported_not_zero', t4[0]['action'] == 'UNSUPPORTED' and t4[0]['value_estimate'] is None)

    # P5: unsupported action -> UNKNOWN with null value estimate
    t5 = M.run(rows, lambda v, c, r: {'kind': 'TELEPORT'}, [('d', 30, 'r3')])
    check('P5_unknown_action', t5[0]['action'] == 'UNKNOWN' and t5[0]['value_estimate'] is None)

    # P6: label only through a charged query, bounded to 10% of decisions
    src = lambda rid: 'LABEL-' + rid
    vv = M.PrefixView(rows, 30, label_source=src, label_budget=1)
    try:
        vv.query_owner_label('r4')
        check('P6_label_needs_charge', False)
    except M.LabelNotCharged:
        pass
    check('P6_charged_query_works_once',
          vv.query_owner_label('r4', charged=True) == 'LABEL-r4' and vv.query_owner_label('r4', charged=True) is None)
    ask = lambda v, c, r: {'kind': 'ASK_OWNER', 'row_id': 'r4'}
    pts = [(f'd{i}', 31 + i, 'r3') for i in range(20)]
    asked = sum(e.get('label_returned', False) for e in M.run(rows, ask, pts, label_source=src))
    check('P6_budget_10pct', asked <= 2)

    # unseeded random: same seed must give byte-identical tape
    def rpol(v, c, r):
        return {'kind': 'CONTINUE', 'draw': r.random()}
    a = M.tape_bytes(M.run(rows, rpol, [('d', 30, 'r3')], seed=5))
    b = M.tape_bytes(M.run(rows, rpol, [('d', 30, 'r3')], seed=5))
    check('seeded_tape_reproducible', a == b)

    # P8/P9 splits (need files)
    if splits_dir:
        sp = Path(splits_dir) / 'splits.json'
        sp.write_text(json.dumps(dict(dev=['a'], calibration=['b'], untouched=['c'])))
        good = hashlib.sha256(sp.read_bytes()).hexdigest()
        try:
            M.SplitStore(sp, '0' * 64)
            check('P9_sha_mismatch_aborts', False)
        except M.SplitsMismatch:
            pass
        st = M.SplitStore(sp, good)
        st.ids('untouched')
        try:
            st.ids('untouched')
            check('P8_untouched_read_once', False)
        except M.HeldOutAlreadyConsumed:
            pass
    return failed


@contextlib.contextmanager
def mutated(**patches):
    old = {k: getattr(P, k) for k in patches}
    for k, f in patches.items():
        setattr(P, k, f)
    try:
        yield
    finally:
        for k, f in old.items():
            setattr(P, k, f)


MUTATIONS = {
    'leak_future_row': dict(visible=lambda ts, t: True),
    'ignore_tie': dict(visible=lambda ts, t: ts <= t),
    'reveal_label_early': dict(label_gate=lambda charged: None),
    'skip_hash': dict(verify_splits=lambda path, sha: sha),
    'unseeded_random': dict(rng_for=lambda seed: random.Random()),
    'widen_prefix': dict(prefix_cutoff=lambda t: t + 15),
}


class Leak(unittest.TestCase):
    def test_suite_green_on_real_module(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(leak_suite(P, d), [])

    def test_each_mutation_turns_suite_red(self):
        for name, patch in MUTATIONS.items():
            with tempfile.TemporaryDirectory() as d, mutated(**patch):
                self.assertNotEqual(leak_suite(P, d), [], f'mutation {name} was not caught')

    def test_reuse_heldout_mutation_turns_suite_red(self):
        orig = P.SplitStore._read_untouched

        def reuse(self):
            return list(self._splits['untouched'])
        P.SplitStore._read_untouched = reuse
        try:
            with tempfile.TemporaryDirectory() as d:
                self.assertIn('P8_untouched_read_once', leak_suite(P, d))
        finally:
            P.SplitStore._read_untouched = orig

    def test_P1_no_public_accessor_returns_rows_at_or_after_t(self):
        pub = [n for n in dir(P.PrefixView) if not n.startswith('_')]
        self.assertEqual(sorted(pub), ['get', 'known_ids', 'query_owner_label', 'rows'])
        v = P.PrefixView(corpus(), 30)
        self.assertFalse(any(r['ts'] >= 30 for r in v.rows()))
        self.assertNotIn('r4', v.known_ids())

    def test_P7_policy_import_graph_excludes_evaluator(self):
        banned = {'replay_evaluator', 'replay_verdict', 'replay_timemachine'}
        seen, todo = set(), ['replay_policies']
        while todo:
            m = todo.pop()
            f = HERE / f'{m}.py'
            if m in seen or not f.exists():
                continue
            seen.add(m)
            for n in ast.walk(ast.parse(f.read_text())):
                if isinstance(n, ast.Import):
                    todo += [a.name.split('.')[0] for a in n.names]
                elif isinstance(n, ast.ImportFrom) and n.module:
                    todo.append(n.module.split('.')[0])
        self.assertFalse(seen & banned, seen & banned)

    def test_P7_policy_cannot_see_labels_by_default(self):
        # a policy that tries the evaluator's label path without a charge fails closed
        v = P.PrefixView(corpus(), 30, label_source=lambda r: 'x', label_budget=5)
        with self.assertRaises(P.LabelNotCharged):
            v.query_owner_label('r1')


class Behavior(unittest.TestCase):
    def rows(self):
        # one family where the defect fails twice, then the recorded system keeps dispatching
        return [
            row('a1', 1, defect_id='d', outcome='rejected', outcome_ts=2),
            row('a2', 3, defect_id='d', outcome='recurred', outcome_ts=4),
            row('a3', 5, defect_id='d', outcome='no_improvement', outcome_ts=6),
            row('a4', 7, defect_id='d', outcome='accepted', outcome_ts=8),
            row('a5', 9, defect_id='d', outcome='unknown'),
        ]

    def test_defect_stop_uses_only_prefix_and_scores_waste_and_harm(self):
        rows = self.rows()
        pts = [(r['id'], r['ts'], r['id']) for r in rows]
        tape = P.run(rows, POL.defect_stop, pts)
        self.assertEqual([e['action'] for e in tape], ['CONTINUE', 'CONTINUE', 'STOP_REALLOCATE', 'STOP_REALLOCATE', 'STOP_REALLOCATE'])
        f = EV.score_1b(rows, tape)['f1']
        self.assertEqual((f['wasted'], f['harm'], f['stops'], f['unknown']), (1, 1, 3, 1))
        self.assertEqual(f['known'], 4)

    def test_future_failures_do_not_trigger_early_stop(self):
        rows = self.rows()
        tape = P.run(rows, POL.defect_stop, [('x', 3, 'a2')])
        self.assertEqual(tape[0]['action'], 'CONTINUE')   # only a1's failure is recorded before t=3

    def test_value_estimate_always_null(self):
        rows = self.rows()
        tape = P.run(rows, POL.defect_stop, [(r['id'], r['ts'], r['id']) for r in rows])
        self.assertTrue(all(e['value_estimate'] is None for e in tape))

    def test_audit_support_gate(self):
        rows = [row(f'x{i}', i, family=f'f{i % 2}', outcome='rejected') for i in range(10)]
        a = P.audit(rows)
        self.assertEqual((a['eligible'], a['reason'], a['families']), (False, 'support', 2))


class Cli(unittest.TestCase):
    def test_help_and_run(self):
        p = subprocess.run([sys.executable, str(HERE / 'replay_prefix.py'), '--help'], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        with tempfile.TemporaryDirectory() as d:
            rows = Path(d) / 'rows.jsonl'
            rows.write_text(''.join(json.dumps(r) + '\n' for r in Behavior().rows()))
            out = Path(d) / 'tape.jsonl'
            cmd = [sys.executable, str(HERE / 'replay_prefix.py'), 'run', '--rows', str(rows), '--out', str(out)]
            r1 = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(r1.returncode, 0, r1.stderr)
            self.assertEqual(len(out.read_text().splitlines()), 5)
            self.assertEqual(subprocess.run(cmd, capture_output=True, text=True).returncode, 2)   # refuses overwrite
            a = subprocess.run([sys.executable, str(HERE / 'replay_prefix.py'), 'audit', '--rows', str(rows)],
                               capture_output=True, text=True)
            self.assertEqual(json.loads(a.stdout)['reason'], 'support')


if __name__ == '__main__':
    unittest.main()

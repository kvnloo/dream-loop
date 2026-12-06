"""EVS tests V1-V8 (ARCHITECTURE-SPEC 5.5 item 6). A stub Proposer makes zero model calls."""
import importlib.util
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).parent
spec = importlib.util.spec_from_file_location('verifier_synth', HERE / 'verifier_synth.py')
S = importlib.util.module_from_spec(spec)
sys.modules['verifier_synth'] = S
spec.loader.exec_module(S)

GOOD = "def check(e):\n    return e['x'] > 5\n"
BROKEN = "def check(e):\n    return e['x'] > undefined_name\n"   # runs but raises at call time -> not a compile error
SYNTAX = "def check(e) return 1\n"


class Stub(S.Proposer):
    def __init__(self, first, repair=None):
        self.first, self.repair, self.calls = first, repair, []

    def propose(self, cluster, k, feedback=None):
        self.calls.append(feedback)
        return [self.repair] if feedback else list(self.first)


def world(n=40, clusters=8):
    ev, labels = {}, []
    for i in range(n):
        pid = f'p{i}'
        ev[pid] = {'x': 10 if i % 2 == 0 else 1}
        labels.append(dict(pair_id=pid, cluster=f'c{i % clusters}', decisive=True,
                           owner_says='pass' if i % 2 == 0 else 'fail', labeler='owner'))
    splits = dict(dev=[], calibration=[f'p{i}' for i in range(n)], untouched=['u1'])
    return ev, labels, splits


class Evs(unittest.TestCase):
    def test_default_proposer_makes_no_model_calls(self):
        with self.assertRaises(S.NotConfigured):
            S.propose('c')

    def test_V1_execution_error_gets_traceback_reprompt(self):
        st = Stub([SYNTAX], repair=GOOD)
        out = S.propose('c', st, k=1)
        self.assertIsNotNone(st.calls[1])
        self.assertIn('SyntaxError', st.calls[1])
        self.assertIsNone(out[0]['exec_error'])
        self.assertEqual(out[0]['source'], GOOD)
        self.assertEqual(out[0]['status'], 'proposed')

    def test_V1_unrepaired_candidate_keeps_error(self):
        out = S.propose('c', Stub([SYNTAX], repair=SYNTAX), k=1)
        self.assertIn('SyntaxError', out[0]['exec_error'])

    def test_V2_no_owner_label_no_fitness(self):
        ev, labels, splits = world()
        chk = S.propose('c', Stub([GOOD]), k=1)[0]
        self.assertIsNone(S.fitness(chk, ev, [], splits))
        self.assertIsNone(S.fitness(chk, ev, [dict(l, labeler='gpt') for l in labels], splits))
        self.assertEqual(S.fitness(chk, ev, labels, splits), 1.0)

    def test_V3_edit_after_freeze_invalidates_calibration(self):
        ev, labels, splits = world()
        chk = S.propose('c', Stub([GOOD]), k=1)[0]
        cal = S.calibrate(chk, ev, labels, splits)
        self.assertTrue(S.assert_frozen(chk, cal))
        edited = dict(chk, source=GOOD.replace('5', '4'))
        self.assertFalse(S.assert_frozen(edited, cal))

    def test_V4_thin_calibration_is_advisory(self):
        ev, labels, splits = world(n=20)
        chk = S.propose('c', Stub([GOOD]), k=1)[0]
        self.assertEqual(S.calibrate(chk, ev, labels, splits)['tier'], 'DIAG-advisory')
        ev, labels, splits = world(n=40, clusters=3)
        self.assertEqual(S.calibrate(chk, ev, labels, splits)['tier'], 'DIAG-advisory')
        ev, labels, splits = world(n=40, clusters=8)
        c = S.calibrate(chk, ev, labels, splits)
        self.assertEqual((c['tier'], c['n_decisive'], c['tpr'], c['fpr']), ('PROG-eligible', 40, 1.0, 0.0))

    def test_V6_sabotage_suite(self):
        chk = S.propose('c', Stub([GOOD]), k=1)[0]
        bad = [{'x': 1}, {'x': 0}, {'x': 2}]
        approved = [{'x': 9}] * 10
        self.assertTrue(S.sabotage_gate(chk, bad, approved)['ok'])
        self.assertFalse(S.sabotage_gate(chk, bad + [{'x': 99}], approved)['ok'])        # one false accept
        self.assertFalse(S.sabotage_gate(chk, bad, [{'x': 9}] * 8 + [{'x': 1}] * 2)['ok'])  # 80% < 90%
        everything = dict(chk, source="def check(e):\n    return True\n")
        self.assertFalse(S.sabotage_gate(everything, bad, approved)['ok'])

    def test_V7_judge_label_is_not_fitness(self):
        labels = [dict(pair_id='p0', cluster='c', decisive=True, owner_says='pass', labeler='judge-model')]
        self.assertEqual(S.valid_labels(labels), {})

    def test_V8_same_model_repeat_votes_count_once(self):
        owner = dict(pair_id='p0', cluster='c', decisive=True, owner_says='pass', labeler='owner')
        self.assertEqual(S.valid_labels([owner, dict(owner), dict(owner)]), {'p0': 'pass'})
        flip = dict(owner, owner_says='fail')
        self.assertEqual(S.valid_labels([owner, flip]), {})     # self-contradiction is not decisive

    def test_untouched_split_consumed_once_per_version(self):
        g = S.SplitGuard(dict(untouched=['a']))
        g.get('untouched', 'v1')
        with self.assertRaises(S.UntouchedConsumed):
            g.get('untouched', 'v1')
        g.get('untouched', 'v2')

    def test_archive_keeps_pareto_set(self):
        a = S.archive_update([], dict(vid='a', fpr=0.1, tpr=0.9), 5)
        a = S.archive_update(a, dict(vid='b', fpr=0.2, tpr=0.8), 6)         # dominated by a
        a = S.archive_update(a, dict(vid='c', fpr=0.05, tpr=0.7), 9)        # better fpr, worse tpr+cost: kept
        a = S.archive_update(a, dict(vid='d', fpr=None, tpr=None), None)    # unknown is worst, never 0
        self.assertEqual([e['vid'] for e in a], ['a', 'c'])

    def test_quarantine_rules(self):
        chk = dict(vid='v', status='calibrated')
        self.assertEqual(S.quarantine(chk, 0.11, False)['status'], 'quarantined')
        self.assertEqual(S.quarantine(chk, 0.10, False)['status'], 'calibrated')
        self.assertEqual(S.quarantine(chk, 0.0, True)['status'], 'quarantined')


if __name__ == '__main__':
    unittest.main()

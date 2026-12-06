"""ACM tests C1-C12 (ARCHITECTURE-SPEC 5.5 item 5), using the real defect_guard.py for stop semantics."""
import collections
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).parent
spec = importlib.util.spec_from_file_location('curriculum', HERE / 'curriculum.py')
C = importlib.util.module_from_spec(spec)
sys.modules['curriculum'] = C
spec.loader.exec_module(C)

NOW = 100 * 86400.0
SHA = 'a' * 64


def ev(cap, outcome, days_ago=1, ft='F5', **kw):
    d = dict(cap=cap, ts=NOW - days_ago * 86400, outcome=outcome, failure_type=ft)
    d.update(kw)
    return d


def cand(tid, caps, **kw):
    d = dict(task_id=tid, caps=caps, negative_controls=['known_bad'])
    d.update(kw)
    return d


def allow(d):
    return 0


def graph_with(p_by_cap):
    """Build a graph whose caps have exact posterior means via success/fail counts out of 10 trials."""
    events = []
    for cap, (s, f) in p_by_cap.items():
        events += [ev(cap, 'success', 5) for _ in range(s)] + [ev(cap, 'fail', 5) for _ in range(f)]
    return C.build_graph(events, NOW)


class Scheduler(unittest.TestCase):
    def setUp(self):
        # Beta(1+s,1+f): (6,2)->7/10=.7 ; (7,1)->.8 ; (4,4)->.5 ; (1,1)->.5; (1,7)->2/10 ; (8,0)->.9
        self.g = graph_with({'mid': (6, 2), 'hi': (7, 1), 'lo': (1, 7), 'easy': (8, 0), 'half': (4, 4)})
        self.cands = [cand('t_mid', ['mid']), cand('t_hi', ['hi']), cand('t_lo', ['lo']),
                      cand('t_easy', ['easy']), cand('t_half', ['half'])]

    def test_C1_band_slots_only_in_band(self):
        d = C.select(self.g, self.cands, 1, allow)
        by = {r['task_id']: r for r in d['candidates']}
        band = [t for t in d['selected'] if by[t]['chosen'] == 'band']
        self.assertTrue(band)
        self.assertTrue(all(0.6 <= by[t]['p_hat'] <= 0.8 for t in band))
        self.assertLessEqual(len(band), 2)
        stretch = [t for t in d['selected'] if by[t]['chosen'] == 'stretch']
        self.assertTrue(all(by[t]['p_hat'] < 0.6 for t in stretch))

    def test_C2_exploration_uniform_and_seeded(self):
        picks = collections.Counter()
        for seed in range(400):
            d = C.select(self.g, self.cands, seed, allow, slots=4)   # band 2 + stretch 1 -> 1 explore slot
            by = {r['task_id']: r for r in d['candidates']}
            picks.update(t for t in d['selected'] if by[t]['chosen'] == 'explore')
        self.assertGreaterEqual(len(picks), 2)      # not a constant
        self.assertEqual(C.tape_json(C.select(self.g, self.cands, 7, allow)), C.tape_json(C.select(self.g, self.cands, 7, allow)))

    def test_C3_stable_defect_stop_reallocates_slot(self):
        stop = lambda d: 3 if d == 'stone' else 0
        cs = self.cands + [cand('t_stone', ['mid'], defect_ids=['stone'])]
        d = C.select(self.g, cs, 1, stop, known_defects={'stone'})
        row = next(r for r in d['candidates'] if r['task_id'] == 't_stone')
        self.assertEqual((row['state'], row['chosen']), ('needs_owner_checkpoint', None))
        self.assertNotIn('t_stone', d['selected'])
        self.assertEqual(len(d['selected']), 4)                       # slot reallocated, step not ended

    def test_C4_guard_exit_2_aborts_whole_step(self):
        bad = lambda d: 2
        with self.assertRaises(C.PlanningAborted):
            C.select(self.g, self.cands + [cand('x', ['mid'], defect_ids=['stone'])], 1, bad, known_defects={'stone'})

    def test_C9_renamed_defect_id_not_in_ledger_is_dropped(self):
        d = C.select(self.g, [cand('t', ['mid'], defect_ids=['stone-renamed'])], 1, allow, known_defects={'stone'})
        self.assertEqual(d['candidates'][0]['reason'], 'defect_id_not_in_ledger')
        self.assertEqual(d['selected'], [])

    def test_C9_real_guard_same_defect_renamed_family_still_stops(self):
        with tempfile.TemporaryDirectory() as t:
            led = Path(t) / 'defects.jsonl'
            rows = [dict(event='trial', trial_id=f't{i}', defect_id='stone', family=f'renamed-{i}',
                         outcome='unresolved', evidence=['c.png']) for i in (1, 2)]
            led.write_text(''.join(json.dumps(r) + '\n' for r in rows))
            chk = C._defect_checker(led)
            self.assertEqual(chk('stone'), 3)
            self.assertEqual(chk('other'), 0)
            led.write_text('{broken')
            self.assertEqual(chk('stone'), 2)

    def test_C10_missing_negative_control_voids_item(self):
        d = C.select(self.g, [dict(task_id='t', caps=['mid'], negative_controls=[])], 1, allow)
        self.assertEqual((d['candidates'][0]['state'], d['candidates'][0]['reason']), ('void', 'no_negative_control'))
        self.assertEqual(d['selected'], [])

    def test_C11_tape_byte_identical_for_seed(self):
        a = C.tape_json(C.select(self.g, self.cands, 42, allow))
        b = C.tape_json(C.select(self.g, list(reversed(self.cands)), 42, allow))
        self.assertEqual(a, b)

    def test_C12_unknown_is_not_failure(self):
        g1 = C.build_graph([ev('c', 'success'), ev('c', 'unknown'), ev('c', 'unknown')], NOW)
        g2 = C.build_graph([ev('c', 'success')], NOW)
        n1, n2 = g1['nodes']['c'], g2['nodes']['c']
        self.assertEqual((n1['p_hat'], n1['gap_weight'], n1['n_trials']), (n2['p_hat'], n2['gap_weight'], n2['n_trials']))
        self.assertEqual(n1['n_unknown'], 2)

    def test_unknown_cap_is_beta11_and_pilot_shrinks(self):
        c = cand('t', ['never_seen'])
        self.assertEqual(C.predicted_p(self.g, c), 0.5)
        self.assertAlmostEqual(C.predicted_p(self.g, dict(c, pilot_p=0.8)), 0.8)   # n=0: fully pilot

    def test_gap_weight_decays_and_credits(self):
        g = C.build_graph([ev('c', 'fail', 30, 'F5'), ev('c', 'fail', 0, 'F2')], NOW)
        self.assertAlmostEqual(g['nodes']['c']['gap_weight'], 3 * 0.5 + 2.0)
        g = C.build_graph([ev('c', 'fail', 0, 'F5'), ev('c', 'success', 0)], NOW)
        self.assertAlmostEqual(g['nodes']['c']['gap_weight'], 2.0)

    def test_band_recenter_limits(self):
        band = (0.6, 0.8)
        self.assertEqual(C.recenter(band, [0] * 10, -99, 10), ((0.55, 0.75), True))
        self.assertEqual(C.recenter(band, [1] * 10, -99, 10), ((0.65, 0.85), True))
        self.assertEqual(C.recenter(band, [1, 0] * 5, -99, 10), (band, False))
        self.assertEqual(C.recenter(band, [0] * 10, 5, 10), (band, False))      # once per 10 tasks
        self.assertEqual(C.recenter(band, [0] * 9, -99, 10), (band, False))     # too few outcomes


class Ladder(unittest.TestCase):
    def ev_for(self, target, **kw):
        base = dict(target=target, sha256=SHA, ts=0)
        extra = dict(
            STUDIED=dict(kind='source_read', prediction='3 lines', prediction_ts=1, coupon_ts=2),
            TECHNICAL=dict(kind='gate_receipt', gates=dict(G0='pass', G1='pass', G2='pass', G3='pass')),
            MECHANISM=dict(kind='coupon', control=dict(effect_with_intervention=True, vanishes_in_null=True),
                           native_crop_receipt='r.json', project='p1', scale='1x', ts=1000),
            TRANSFER=dict(kind='delayed_task', ts=1000 + 2 * 86400, other_tasks_between=3, project='p2', scale='1x',
                          unseen=True, verifier_tuned_on_it=False),
            OWNER=dict(kind='owner', owner_decision='accept', artifact_sha256=SHA, version='1.0.0'),
        )[target]
        out = dict(base)
        out.update(extra)
        out.update(kw)
        return out

    def climb(self, upto):
        s = C.new_state('cap', {'blender': '4.2.0'})
        for lvl in C.LEVELS[:C.LEVELS.index(upto) + 1]:
            s = C.advance(s, self.ev_for(lvl))
        return s

    def test_full_climb(self):
        self.assertEqual(self.climb('OWNER')['level'], 'OWNER')

    def test_C5_cannot_skip(self):
        s = C.new_state('cap', {})
        with self.assertRaises(C.LadderError):
            C.advance(s, self.ev_for('MECHANISM'))
        with self.assertRaises(C.LadderError):
            C.advance(self.climb('STUDIED'), self.ev_for('MECHANISM'))

    def test_C6_studied_not_from_catalog_or_attendance(self):
        for kind in ('catalog', 'attendance', 'transcript_length'):
            with self.assertRaises(C.LadderError):
                C.advance(C.new_state('cap', {}), self.ev_for('STUDIED', kind=kind))
        with self.assertRaises(C.LadderError):   # prediction must precede the coupon
            C.advance(C.new_state('cap', {}), self.ev_for('STUDIED', prediction_ts=5, coupon_ts=2))

    def test_judge_score_is_never_entry_evidence(self):
        with self.assertRaises(C.LadderError):
            C.advance(self.climb('STUDIED'), self.ev_for('TECHNICAL', kind='judge_score'))

    def test_evidence_must_be_hash_bound(self):
        with self.assertRaises(C.LadderError):
            C.advance(C.new_state('cap', {}), dict(self.ev_for('STUDIED'), sha256='short'))

    def test_technical_and_mechanism_need_real_evidence(self):
        s = self.climb('STUDIED')
        with self.assertRaises(C.LadderError):
            C.advance(s, self.ev_for('TECHNICAL', gates=dict(G0='pass', G1='pass', G2='fail', G3='pass')))
        s = self.climb('TECHNICAL')
        with self.assertRaises(C.LadderError):
            C.advance(s, self.ev_for('MECHANISM', control=dict(effect_with_intervention=True, vanishes_in_null=False)))

    def test_C7_demotion_on_env_pin_change(self):
        s = self.climb('MECHANISM')
        self.assertEqual(C.demote_if_env_changed(s, {'blender': '4.2.0'})['level'], 'MECHANISM')
        d = C.demote_if_env_changed(s, {'blender': '4.3.0'})
        self.assertEqual((d['level'], d['env_pin']), ('TECHNICAL', {'blender': '4.3.0'}))

    def test_C8_transfer_needs_24h_3_tasks_and_difference(self):
        s = self.climb('MECHANISM')
        for bad in (dict(ts=1000 + 3600), dict(other_tasks_between=2), dict(project='p1', scale='1x'),
                    dict(unseen=False), dict(verifier_tuned_on_it=True)):
            with self.assertRaises(C.LadderError, msg=str(bad)):
                C.advance(s, self.ev_for('TRANSFER', **bad))
        self.assertEqual(C.advance(s, self.ev_for('TRANSFER', project='p1', scale='2x'))['level'], 'TRANSFER')

    def test_owner_needs_explicit_accept_not_working_preview(self):
        s = self.climb('TRANSFER')
        for bad in (dict(working_preview=True), dict(owner_decision='keep_working_preview'), dict(artifact_sha256=None)):
            with self.assertRaises(C.LadderError, msg=str(bad)):
                C.advance(s, self.ev_for('OWNER', **bad))


class Cli(unittest.TestCase):
    def test_end_to_end_cli(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            (d / 'events.jsonl').write_text(''.join(json.dumps(e) + '\n' for e in
                                                    [ev('mid', 'success', 2)] * 6 + [ev('mid', 'fail', 2)] * 2))
            (d / 'candidates.json').write_text(json.dumps([cand('t1', ['mid']), cand('t2', ['new'])]))
            run = lambda *a: subprocess.run([sys.executable, str(HERE / 'curriculum.py'), *a, '--data', str(d)], capture_output=True, text=True)
            self.assertEqual(run('graph-build', '--now', str(NOW)).returncode, 0)
            r = run('next', '--seed', '3')
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(json.loads(r.stdout)['seed'], 3)
            self.assertEqual(run('report').returncode, 0)
            # ladder refuses a skip with exit 2
            req = d / 'req.json'
            req.write_text(json.dumps(dict(cap='mid', env_pin={}, evidence=Ladder().ev_for('MECHANISM'))))
            self.assertEqual(run('ladder', '--append', str(req)).returncode, 2)
            req.write_text(json.dumps(dict(cap='mid', env_pin={}, evidence=Ladder().ev_for('STUDIED'))))
            r = run('ladder', '--append', str(req))
            self.assertEqual(json.loads(r.stdout), {'mid': 'STUDIED'})
            # corrupt defect ledger aborts planning (exit 2)
            (d / 'candidates.json').write_text(json.dumps([cand('t', ['mid'], defect_ids=['stone'])]))
            (d / 'defects.jsonl').write_text('{broken')
            self.assertEqual(run('next').returncode, 2)


if __name__ == '__main__':
    unittest.main()

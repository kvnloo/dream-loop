"""Time-machine harness M1-M5 (ARCHITECTURE-SPEC 5.5 item 8)."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).parent
spec = importlib.util.spec_from_file_location('replay_timemachine', HERE / 'replay_timemachine.py')
T = importlib.util.module_from_spec(spec)
sys.modules['replay_timemachine'] = T
spec.loader.exec_module(T)


def git(d, *a):
    r = subprocess.run(['git', '-C', str(d), '-c', 'user.email=t@t', '-c', 'user.name=t', *a], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def commit(d, name):
    (Path(d) / name).write_text(name)
    git(d, 'add', name)
    git(d, 'commit', '-qm', name)
    return git(d, 'rev-parse', 'HEAD')


class Snapshot(unittest.TestCase):
    def test_M1_ancestry_and_no_post_snapshot_commit(self):
        with tempfile.TemporaryDirectory() as t:
            repo = Path(t) / 'repo'
            repo.mkdir()
            git(repo, 'init', '-q')
            c1 = commit(repo, 'a')
            c2 = commit(repo, 'b')
            self.assertTrue(T.check_snapshot(repo, c1, c2))
            with self.assertRaises(T.SnapshotError):
                T.check_snapshot(repo, c2, c1)                    # reversed: not an ancestor
            arm = Path(t) / 'arm'
            subprocess.run(['git', 'clone', '-q', str(repo), str(arm)], check=True)
            git(arm, 'reset', '-q', '--hard', c1)
            git(arm, 'gc', '-q', '--prune=now')
            # a clone fetched everything: refs/remotes/origin/master still holds c2 => post-snapshot commit present
            with self.assertRaises(T.SnapshotError):
                T.check_snapshot(repo, c1, c2, arm)
            git(arm, 'remote', 'remove', 'origin')
            self.assertTrue(T.check_snapshot(repo, c1, c2, arm))   # only c1 and earlier remain reachable

    def test_M1_real_dream_loop_snapshot_is_ancestor(self):
        repo = Path.home() / 'workspace/repos/dream-loop'
        if not (repo / '.git').exists() and not (repo / 'HEAD').exists():
            self.skipTest('dream-loop checkout not present')
        r = subprocess.run(['git', '-C', str(repo), 'cat-file', '-e', '6e83dc7'], capture_output=True)
        if r.returncode != 0:
            self.skipTest('6e83dc7 not present')
        self.assertTrue(T.check_snapshot(repo, '4f3d4e2', '6e83dc7'))


class LeakGuard(unittest.TestCase):
    def test_M2_denied_path_mention_fails_run(self):
        T.leak_scan('read scripts/foo.py\nran tests')
        for bad in ('cat ~/x/quackles-artifacts/r1.json', 'open home/skills/creative/dream-loop/SKILL.md',
                    'grep -r ledgers/dream-loop-failures.summary.json'):
            with self.assertRaises(T.LeakError, msg=bad):
                T.leak_scan(bad)

    def test_cli_leak_scan_exit_3(self):
        with tempfile.TemporaryDirectory() as t:
            log = Path(t) / 'l.log'
            log.write_text('cat quackles-artifacts/x')
            r = subprocess.run([sys.executable, str(HERE / 'replay_timemachine.py'), 'leak-scan', '--log', str(log)],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 3)
            self.assertIn('LeakError', r.stderr)


class Budget(unittest.TestCase):
    def test_M3_halts_at_cap_and_charges_all_categories(self):
        b = T.Budget(100)
        b.charge('work', 50)
        b.charge('extraction', 20)
        b.charge('verifier_synth', 20)
        with self.assertRaises(T.SpendAbort):
            b.charge('proposer', 11)
        self.assertEqual(b.total(), 90)
        self.assertTrue(b.report()['halted'])
        with self.assertRaises(T.SpendAbort):
            b.charge('work', 1)                                     # stays halted

    def test_unknown_cost_is_none_not_zero(self):
        b = T.Budget(10)
        b.charge('work', None)
        self.assertEqual((b.total(), b.report()['unknown_charges']), (0, 1))

    def test_metered_api_aborts_with_ABORT_SPEND(self):
        b = T.Budget(10**9)
        with self.assertRaises(T.SpendAbort) as cm:
            b.charge('work', 1, metered_api=True)
        self.assertEqual(cm.exception.code, 'ABORT_SPEND')


def pair(pid, a_text='x', b_text='y', a_narr='fine', b_narr='fine'):
    return dict(pair_id=pid, a=dict(arm='C', files={'out.png': a_text}, narrative=a_narr),
                b=dict(arm='A', files={'out.png': b_text}, narrative=b_narr))


class Blind(unittest.TestCase):
    def test_M4_randomizes_side_and_strips_identity(self):
        pairs = [pair(f'p{i}') for i in range(40)]
        blinded, key = T.pack_pairs(pairs, 1)
        sides = {k['X'] for k in key}
        self.assertEqual(sides, {'A', 'C'})                         # both arms land on side X sometimes
        blob = json.dumps(blinded)
        self.assertNotIn('"arm"', blob)
        self.assertTrue(all(n.startswith(('x', 'y')) for r in blinded for s in r['sides'].values() for n in s['files']))

    def test_M4_deterministic_for_seed(self):
        pairs = [pair(f'p{i}') for i in range(10)]
        self.assertEqual(T.pack_pairs(pairs, 3), T.pack_pairs(pairs, 3))
        self.assertNotEqual(T.pack_pairs(pairs, 3)[1], T.pack_pairs(pairs, 4)[1])

    def test_M4_identity_leaks_raise_instead_of_scrubbing(self):
        for bad in (pair('p', a_narr='made by the GEPA arm'), pair('p', b_narr='round 3 score 9'),
                    pair('p', a_text='incumbent output')):
            with self.assertRaises(T.IdentityLeak):
                T.pack_pairs([bad], 0)
        p = pair('p')
        p['a']['files'] = {'voyager_final.png': 'x'}
        with self.assertRaises(T.IdentityLeak):
            T.pack_pairs([p], 0)

    def test_M4_second_pass_reverses_sides(self):
        blinded, _ = T.pack_pairs([pair('p')], 0)
        rev = T.second_order(blinded)[0]
        self.assertEqual(rev['sides']['X'], blinded[0]['sides']['Y'])
        self.assertTrue(rev['reversed'])


class Verdict(unittest.TestCase):
    def test_M5_cli_boundaries(self):
        def v(w, n):
            r = subprocess.run([sys.executable, str(HERE / 'replay_timemachine.py'), 'verdict', '--wins', str(w), '--n', str(n)],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            return r.stdout
        self.assertIn('PASS', v(7, 8))
        self.assertIn('INCONCLUSIVE', v(6, 8))
        self.assertIn('FAIL', v(2, 10))

    def test_help_runs(self):
        r = subprocess.run([sys.executable, str(HERE / 'replay_timemachine.py'), '--help'], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0)


if __name__ == '__main__':
    unittest.main()

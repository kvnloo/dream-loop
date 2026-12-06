"""Golden tests for PREREG numeric rules (ARCHITECTURE-SPEC M5)."""
import importlib.util
from pathlib import Path
import subprocess
import sys
import unittest

spec = importlib.util.spec_from_file_location('replay_verdict', Path(__file__).with_name('replay_verdict.py'))
V = importlib.util.module_from_spec(spec)
spec.loader.exec_module(V)


def fam(wasted, known, stops, harm=0):
    return dict(wasted=wasted, known=known, stops=stops, harm=harm)


class Table(unittest.TestCase):
    def test_prereg_table_exact(self):
        # PREREG 3.6: N -> (PASS needs W >=, FAIL if W <=)
        for n, need, fail_le in [(8, 7, 1), (9, 8, 2), (10, 9, 2)]:
            self.assertEqual(V.min_pass_wins(n), need)
            for w in range(n + 1):
                want = V.PASS if w >= need else V.FAIL if w <= fail_le else V.INCONCLUSIVE
                self.assertEqual(V.sign_test_verdict(w, n)['verdict'], want, (n, w))

    def test_boundaries_from_card(self):
        self.assertEqual(V.sign_test_verdict(7, 8)['verdict'], V.PASS)
        self.assertEqual(V.sign_test_verdict(6, 8)['verdict'], V.INCONCLUSIVE)
        self.assertEqual(V.sign_test_verdict(2, 10)['verdict'], V.FAIL)

    def test_p_values(self):
        self.assertAlmostEqual(V.sign_test_verdict(7, 8)['p'], 9 / 256)
        self.assertAlmostEqual(V.sign_test_verdict(9, 10)['p'], 11 / 1024)

    def test_small_n_is_support_inconclusive_even_when_perfect(self):
        for n in range(0, 8):
            r = V.sign_test_verdict(n, n)
            self.assertEqual((r['verdict'], r['reason']), (V.INCONCLUSIVE, 'support'))

    def test_large_n_uses_same_rule(self):
        need = V.min_pass_wins(20)
        self.assertEqual(need, 15)
        self.assertEqual(V.sign_test_verdict(15, 20)['verdict'], V.PASS)
        self.assertEqual(V.sign_test_verdict(14, 20)['verdict'], V.INCONCLUSIVE)

    def test_bad_input(self):
        with self.assertRaises(ValueError):
            V.sign_test_verdict(5, 4)


class Stage1(unittest.TestCase):
    def test_1a_pass_needs_everything(self):
        pol = [True] * 30 + [False] * 10
        inc = [False] * 10 + [True] * 20 + [False] * 10
        r = V.verdict_1a(pol, inc, 0.05)
        self.assertEqual(r['verdict'], V.PASS, r)
        self.assertEqual(V.verdict_1a(pol, inc, None)['verdict'], V.INCONCLUSIVE)   # unmeasured false-load cannot PASS
        self.assertEqual(V.verdict_1a(pol, inc, 0.15)['verdict'], V.INCONCLUSIVE)
        self.assertEqual(V.verdict_1a(pol, inc, 0.25)['verdict'], V.FAIL)
        self.assertEqual(V.verdict_1a(pol, inc, 0.05, pooled_only=True)['verdict'], V.INCONCLUSIVE)
        self.assertEqual(V.verdict_1a(pol, inc, 0.05, eligible=False)['reason'], 'support')

    def test_1a_no_lift_fails_only_with_n30(self):
        same = [True] * 15 + [False] * 15
        self.assertEqual(V.verdict_1a(same, same, 0.0)['verdict'], V.FAIL)
        self.assertEqual(V.verdict_1a(same[:20], same[:20], 0.0)['verdict'], V.INCONCLUSIVE)

    def test_1b_support_gate(self):
        four = {f'f{i}': fam(3, 10, 2) for i in range(4)}
        self.assertEqual(V.verdict_1b(four)['reason'], 'support')
        thin = {f'f{i}': fam(1, 5, 1) for i in range(5)}   # 25 known rounds
        self.assertEqual(V.verdict_1b(thin)['reason'], 'support')

    def test_1b_pass_fail_inconclusive(self):
        good = {f'f{i}': fam(2, 10, 3, 0) for i in range(6)}      # 12/60 = 0.20 waste
        self.assertEqual(V.verdict_1b(good, draws=2000)['verdict'], V.PASS)
        low = {f'f{i}': fam(0, 10, 3) for i in range(6)}
        self.assertEqual(V.verdict_1b(low, draws=500)['verdict'], V.FAIL)
        harm = {f'f{i}': fam(2, 10, 3, 2) for i in range(6)}      # false stop 12/18
        self.assertEqual(V.verdict_1b(harm, draws=500)['verdict'], V.FAIL)
        mid = {f'f{i}': fam(1, 10, 3) for i in range(6)}          # 0.10 waste
        self.assertEqual(V.verdict_1b(mid, draws=500)['verdict'], V.INCONCLUSIVE)

    def test_1b_bootstrap_deterministic(self):
        good = {f'f{i}': fam(i % 3, 10, 3) for i in range(7)}
        self.assertEqual(V.verdict_1b(good, 1000, seed=3), V.verdict_1b(good, 1000, seed=3))

    def test_aggregate(self):
        self.assertEqual(V.stage1_aggregate(V.PASS, V.INCONCLUSIVE, True), 'STAGE1_PROCEED')
        self.assertEqual(V.stage1_aggregate(V.PASS, V.FAIL, True), 'STAGE1_STOP')
        self.assertEqual(V.stage1_aggregate(V.PASS, V.PASS, False), 'STAGE1_STOP')
        self.assertEqual(V.stage1_aggregate(V.INCONCLUSIVE, V.PASS, True), 'STAGE1_INCONCLUSIVE')


class Stage2(unittest.TestCase):
    def sys(self, a, b, **kw):
        d = dict(budget_parity=True, c_over_cap=False, hardgate_tasks_ok=9, void_leak_c=0, leak_clean=True,
                 tasks_completed=10, families=5)
        d.update(kw)
        return V.stage2_system(V.sign_test_verdict(*a), V.sign_test_verdict(*b), **d)

    def test_pass(self):
        self.assertEqual(self.sys((9, 10), (8, 9))[0], V.PASS)

    def test_one_gate_short_is_not_pass(self):
        self.assertEqual(self.sys((9, 10), (6, 8))[0], V.INCONCLUSIVE)

    def test_fail_paths(self):
        self.assertEqual(self.sys((9, 10), (1, 8))[0], V.FAIL)
        self.assertEqual(self.sys((9, 10), (9, 10), void_leak_c=2)[0], V.FAIL)
        self.assertEqual(self.sys((9, 10), (9, 10), c_over_cap=True)[0], V.FAIL)

    def test_never_pass_by_relaxing_support(self):
        for kw in (dict(budget_parity=None), dict(families=4), dict(tasks_completed=7),
                   dict(blinding_ok=False), dict(leak_clean=False)):
            self.assertEqual(self.sys((10, 10), (10, 10), **kw)[0], V.INCONCLUSIVE, kw)
        self.assertEqual(self.sys((7, 7), (10, 10))[0], V.INCONCLUSIVE)

    def test_hardgate_regression_blocks_pass(self):
        self.assertEqual(self.sys((10, 10), (10, 10), hardgate_tasks_ok=7)[0], V.INCONCLUSIVE)


class Cli(unittest.TestCase):
    def test_sign_cli(self):
        p = subprocess.run([sys.executable, str(Path(__file__).with_name('replay_verdict.py')), 'sign', '7', '8'],
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('"PASS"', p.stdout)


if __name__ == '__main__':
    unittest.main()

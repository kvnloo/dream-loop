#!/usr/bin/env python3
"""Pure PREREG verdict rules. The only code allowed to emit PASS/FAIL/INCONCLUSIVE.

No I/O, no model calls. Thresholds are the design constants in PREREG.md (not derived from data).
"""
import argparse
from math import comb
import json
import random

PASS, FAIL, INCONCLUSIVE = 'PASS', 'FAIL', 'INCONCLUSIVE'
ALPHA = 0.05
FAIL_CONF = 0.10   # FAIL iff one-sided 90% Clopper-Pearson upper bound on win rate < 0.5
MIN_DECISIVE = 8


def binom_cdf_half(w, n):
    """P(X <= w) for X ~ Binomial(n, 0.5), exact."""
    if w < 0:
        return 0.0
    return sum(comb(n, k) for k in range(0, min(w, n) + 1)) / 2 ** n


def binom_sf_half(w, n):
    """P(X >= w) for X ~ Binomial(n, 0.5), exact."""
    if w <= 0:
        return 1.0
    return sum(comb(n, k) for k in range(w, n + 1)) / 2 ** n


def min_pass_wins(n):
    """Smallest W with one-sided exact p < ALPHA, or None if impossible."""
    for w in range(n + 1):
        if binom_sf_half(w, n) < ALPHA:
            return w
    return None


def sign_test_verdict(wins, n):
    """Stage 2 pairwise rule (PREREG 3.6). wins = decisive C wins, n = decisive pairs."""
    if not (0 <= wins <= n):
        raise ValueError('need 0 <= wins <= n')
    p = binom_sf_half(wins, n)
    if n < MIN_DECISIVE:
        return dict(verdict=INCONCLUSIVE, reason='support', wins=wins, n=n, p=p)
    # CP upper bound on win rate < 0.5  <=>  P(X <= w | p=0.5) < FAIL_CONF
    if binom_cdf_half(wins, n) < FAIL_CONF:
        return dict(verdict=FAIL, reason='cp_upper_bound_below_half', wins=wins, n=n, p=p)
    if p < ALPHA:
        return dict(verdict=PASS, reason='exact_sign_test', wins=wins, n=n, p=p)
    return dict(verdict=INCONCLUSIVE, reason='effect', wins=wins, n=n, p=p)


def mcnemar_one_sided(policy_only, incumbent_only):
    d = policy_only + incumbent_only
    return 1.0 if d == 0 else binom_sf_half(policy_only, d)


def verdict_1a(policy_hits, incumbent_hits, false_load_rate, eligible=True, pooled_only=False):
    """policy_hits/incumbent_hits: paired bool lists over untouched F1 tasks."""
    if len(policy_hits) != len(incumbent_hits):
        raise ValueError('paired lists must be the same length')
    n = len(policy_hits)
    if not eligible:
        return dict(verdict=INCONCLUSIVE, reason='support', n=n)
    rp = sum(map(bool, policy_hits)) / n if n else 0.0
    ri = sum(map(bool, incumbent_hits)) / n if n else 0.0
    b = sum(1 for p, i in zip(policy_hits, incumbent_hits) if p and not i)
    c = sum(1 for p, i in zip(policy_hits, incumbent_hits) if i and not p)
    p = mcnemar_one_sided(b, c)
    base = dict(n=n, recall_policy=rp, recall_incumbent=ri, delta=rp - ri, mcnemar_p=p,
                false_load_rate=false_load_rate, policy_only=b, incumbent_only=c)
    if false_load_rate is not None and false_load_rate > 0.20:
        return dict(base, verdict=FAIL, reason='false_load_rate')
    if n >= 30 and rp - ri <= 0.02:
        return dict(base, verdict=FAIL, reason='no_lift')
    if (n >= 30 and rp - ri >= 0.15 and p < ALPHA and false_load_rate is not None
            and false_load_rate <= 0.10 and not pooled_only):
        return dict(base, verdict=PASS, reason='lift')
    reason = 'pooled_cap' if pooled_only else ('false_load_unmeasured' if false_load_rate is None else 'effect')
    return dict(base, verdict=INCONCLUSIVE, reason=reason)


def verdict_1b(families, draws=10000, seed=0):
    """families: {name: {wasted, known, stops, harm}} counts of recorded rounds."""
    known = sum(f['known'] for f in families.values())
    if len(families) < 5 or known < 30:
        return dict(verdict=INCONCLUSIVE, reason='support', families=len(families), known=known)
    wasted = sum(f['wasted'] for f in families.values())
    stops = sum(f['stops'] for f in families.values())
    harm = sum(f['harm'] for f in families.values())
    waste = wasted / known
    fsr = harm / stops if stops else None
    names = sorted(families)
    rng = random.Random(seed)
    samples = []
    for _ in range(draws):
        pick = [families[rng.choice(names)] for _ in names]
        k = sum(f['known'] for f in pick)
        samples.append(sum(f['wasted'] for f in pick) / k if k else 0.0)
    samples.sort()
    lo = samples[int(0.05 * (draws - 1))]
    base = dict(waste_avoided=waste, false_stop_rate=fsr, ci90_low=lo, wasted=wasted, known=known,
                stops=stops, harm=harm, families=len(families))
    if waste < 0.05 or (fsr is not None and fsr > 0.25):
        return dict(base, verdict=FAIL, reason='waste_or_false_stop')
    if waste >= 0.15 and fsr is not None and fsr <= 0.10 and lo > 0:
        return dict(base, verdict=PASS, reason='waste_avoided')
    return dict(base, verdict=INCONCLUSIVE, reason='effect')


def stage1_aggregate(v1a, v1b, leakage_green):
    if not leakage_green or v1a == FAIL or v1b == FAIL:
        return 'STAGE1_STOP'
    if v1a == PASS and v1b != FAIL:
        return 'STAGE1_PROCEED'
    return 'STAGE1_INCONCLUSIVE'


def stage2_system(c_vs_a, c_vs_b, budget_parity, c_over_cap, hardgate_tasks_ok, void_leak_c,
                  leak_clean, tasks_completed, families, blinding_ok=True, manual_intervention=False):
    """c_vs_a / c_vs_b: sign_test_verdict dicts. Returns (verdict, reasons)."""
    if void_leak_c >= 2:
        return FAIL, ['void_leak>=2']
    if FAIL in (c_vs_a['verdict'], c_vs_b['verdict']):
        return FAIL, ['gating_comparison_fail']
    if budget_parity is True and c_over_cap:
        return FAIL, ['over_cap']
    inc = []
    if c_vs_a['n'] < MIN_DECISIVE or c_vs_b['n'] < MIN_DECISIVE:
        inc.append('n<8')
    if tasks_completed < 8:
        inc.append('tasks<8')
    if budget_parity is not True:
        inc.append('budget_unverified')
    if families < 5:
        inc.append('families<5')
    if not blinding_ok:
        inc.append('blinding')
    if not leak_clean:
        inc.append('leak_guard')
    if manual_intervention:
        inc.append('manual_intervention')
    if inc:
        return INCONCLUSIVE, inc
    if (c_vs_a['verdict'] == PASS and c_vs_b['verdict'] == PASS and hardgate_tasks_ok >= 8 and void_leak_c == 0):
        return PASS, ['all_conditions']
    return INCONCLUSIVE, ['conditions_not_all_met']


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('sign', help='Stage 2 pairwise rule')
    s.add_argument('wins', type=int)
    s.add_argument('n', type=int)
    a = p.parse_args()
    if a.cmd == 'sign':
        print(json.dumps(sign_test_verdict(a.wins, a.n)))


if __name__ == '__main__':
    main()

#!/usr/bin/env python3
"""Stage 2 Time-Machine harness (arms, snapshot, leak guard, budget, blinded pairs). No model calls here.

Arm bodies are adapters to existing runtimes; this module only enforces the contract around them. Verdicts come
only from replay_verdict.py (the single module allowed to say PASS/FAIL/INCONCLUSIVE).

  replay_timemachine.py check-snapshot --repo R --snapshot SHA --head SHA [--arm-checkout DIR]
  replay_timemachine.py leak-scan --log tool.log --deny PATH [--deny PATH ...]
  replay_timemachine.py pack --pairs pairs.json --seed N --out DIR
  replay_timemachine.py verdict --wins W --n N
"""
import argparse
import hashlib
import importlib.util
import json
import random
import re
import subprocess
import sys
from pathlib import Path

ABORT_SPEND = 'ABORT_SPEND'
# strings that identify a producer / round / score; must never reach the blinded owner
IDENTITY = re.compile(r'(?i)(?<![a-z])(arm[-_ ]?[abc]|incumbent|gepa|voyager|eureka|producer|round[-_ ]?\d+|score|judge)(?![a-z])')
DEFAULT_DENY = ('quackles-artifacts', 'home/skills', 'ledgers/', 'dream-loop-post-t0')


class SpendAbort(Exception):
    code = ABORT_SPEND


class SnapshotError(Exception):
    pass


class LeakError(Exception):
    pass


class IdentityLeak(Exception):
    pass


def _git(repo, *args):
    return subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True)


# --- M1 snapshot ancestry -------------------------------------------------------------------------------

def check_snapshot(repo, snapshot, head, arm_checkout=None):
    """Snapshot must be an ancestor of `head`; an arm checkout must contain no commit after the snapshot."""
    if _git(repo, 'merge-base', '--is-ancestor', snapshot, head).returncode != 0:
        raise SnapshotError(f'{snapshot} is not an ancestor of {head}')
    if arm_checkout is not None:
        full = _git(repo, 'rev-parse', snapshot).stdout.strip()
        if not full:
            raise SnapshotError('cannot resolve snapshot')
        tip = _git(arm_checkout, 'rev-parse', 'HEAD').stdout.strip()
        if _git(arm_checkout, 'cat-file', '-e', full).returncode != 0:
            raise SnapshotError('arm checkout does not contain the snapshot')
        after = _git(arm_checkout, 'rev-list', '--all', f'^{full}').stdout.split()
        if after:
            raise SnapshotError(f'arm checkout holds {len(after)} commit(s) after the snapshot (tip {tip[:7]})')
    return True


# --- M2 leak guard --------------------------------------------------------------------------------------

def leak_scan(log_text, deny=DEFAULT_DENY):
    """Fail the run if any denied path is mentioned in an arm's tool log."""
    hits = sorted({d for d in deny if d and d in log_text})
    if hits:
        raise LeakError(f'arm tool log mentions denied path(s): {hits}')
    return True


# --- M3 budget accountant -------------------------------------------------------------------------------

class Budget:
    """Per-arm cap. Extraction, verifier synthesis and proposer tokens are charged to the arm that used them.
    Unknown cost stays None; it is never counted as 0, and an unknown-cost charge cannot pass the cap check."""

    CATEGORIES = ('work', 'extraction', 'verifier_synth', 'proposer')

    def __init__(self, cap_tokens, metered_api_allowed=False):
        self.cap = cap_tokens
        self.metered_api_allowed = metered_api_allowed
        self.spent = {c: 0 for c in self.CATEGORIES}
        self.unknown = 0
        self.halted = False

    def charge(self, category, tokens, metered_api=False):
        if metered_api and not self.metered_api_allowed:
            self.halted = True
            raise SpendAbort('pay-per-token API call is out of scope ($0 metered spend)')
        if category not in self.spent:
            raise ValueError(f'unknown category {category}')
        if self.halted:
            raise SpendAbort('arm already halted at cap')
        if tokens is None:
            self.unknown += 1
            return
        if self.total() + tokens > self.cap:
            self.halted = True
            raise SpendAbort('arm cap reached')
        self.spent[category] += tokens

    def total(self):
        return sum(self.spent.values())

    def report(self):
        return dict(cap=self.cap, spent=dict(self.spent), total=self.total(), unknown_charges=self.unknown,
                    halted=self.halted)


# --- M4 blinded pair packager ---------------------------------------------------------------------------

def pack_pairs(pairs, seed):
    """pairs: [{pair_id, a:{arm, files:{name:text}, narrative}, b:{...}}] -> (blinded rows, private key rows).

    Side is randomized per pair from `seed`. Blinded rows carry neutral file names and narratives with identity
    strings detected (raise, never silently scrub). The key maps side -> arm and stays outside the owner packet.
    """
    rng = random.Random(seed)
    blinded, key = [], []
    for p in sorted(pairs, key=lambda p: p['pair_id']):
        first, second = (p['a'], p['b']) if rng.random() < 0.5 else (p['b'], p['a'])
        row = dict(pair_id=p['pair_id'], sides={})
        for side, arm in (('X', first), ('Y', second)):
            files = {}
            for i, (name, text) in enumerate(sorted(arm['files'].items())):
                for field, val in (('file name', name), ('file text', text if isinstance(text, str) else ''),
                                   ('narrative', arm.get('narrative', ''))):
                    m = IDENTITY.search(val)
                    if m:
                        raise IdentityLeak(f"{p['pair_id']}/{side} {field} contains '{m.group(0)}'")
                files[f'{side.lower()}{i + 1}{Path(name).suffix}'] = text
            row['sides'][side] = dict(files=files, narrative=arm.get('narrative', ''))
        blinded.append(row)
        key.append(dict(pair_id=p['pair_id'], X=first['arm'], Y=second['arm']))
    return blinded, key


def second_order(blinded):
    """Reverse presentation order for the second owner pass."""
    return [dict(r, sides={'X': r['sides']['Y'], 'Y': r['sides']['X']}, reversed=True) for r in blinded]


def _verdict_mod():
    spec = importlib.util.spec_from_file_location('replay_verdict', Path(__file__).with_name('replay_verdict.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('check-snapshot')
    s.add_argument('--repo', required=True)
    s.add_argument('--snapshot', required=True)
    s.add_argument('--head', required=True)
    s.add_argument('--arm-checkout')
    s = sub.add_parser('leak-scan')
    s.add_argument('--log', required=True, type=Path)
    s.add_argument('--deny', action='append')
    s = sub.add_parser('pack')
    s.add_argument('--pairs', required=True, type=Path)
    s.add_argument('--seed', required=True, type=int)
    s.add_argument('--out', required=True, type=Path)
    s = sub.add_parser('verdict')
    s.add_argument('--wins', required=True, type=int)
    s.add_argument('--n', required=True, type=int)
    a = p.parse_args()
    try:
        if a.cmd == 'check-snapshot':
            check_snapshot(a.repo, a.snapshot, a.head, a.arm_checkout)
            print(json.dumps(dict(ok=True)))
        elif a.cmd == 'leak-scan':
            leak_scan(a.log.read_text(errors='replace'), tuple(a.deny) if a.deny else DEFAULT_DENY)
            print(json.dumps(dict(ok=True)))
        elif a.cmd == 'pack':
            if a.out.exists():
                p.exit(2, 'out exists; choose a new directory\n')
            blinded, key = pack_pairs(json.loads(a.pairs.read_text()), a.seed)
            a.out.mkdir(parents=True)
            (a.out / 'owner_packet.json').write_text(json.dumps(blinded, sort_keys=True, indent=1))
            (a.out / 'owner_packet_reversed.json').write_text(json.dumps(second_order(blinded), sort_keys=True, indent=1))
            (a.out / 'PRIVATE_key.json').write_text(json.dumps(key, sort_keys=True, indent=1))
            print(json.dumps(dict(pairs=len(blinded), sha256=hashlib.sha256((a.out / 'owner_packet.json').read_bytes()).hexdigest())))
        else:
            print(json.dumps(_verdict_mod().sign_test_verdict(a.wins, a.n)))
    except (SnapshotError, LeakError, IdentityLeak, SpendAbort) as e:
        sys.stderr.write(f'{type(e).__name__}: {e}\n')
        sys.exit(3)


if __name__ == '__main__':
    main()

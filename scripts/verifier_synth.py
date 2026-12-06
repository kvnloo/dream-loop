#!/usr/bin/env python3
"""Eureka-style verifier synthesis (EVS). Stdlib only. Zero model calls unless a Proposer is injected.

Owner-labeled agreement is the only fitness. An LLM judge may propose checks and may nominate pairs for the
owner; it can never produce the label a check is scored against (V7). Same-model repeat votes count once (V8).

Check:  {vid, source, sha256?, status: proposed|calibrated|advisory|quarantined, version}
Label:  {pair_id, cluster, decisive: bool, owner_says: 'pass'|'fail', labeler: 'owner'|<model name>}
Splits: {dev:[pair_id], calibration:[pair_id], untouched:[pair_id]}
"""
import hashlib
import json

MIN_DECISIVE = 30
MIN_CLUSTERS = 6
QUARANTINE_DROP = 0.10
SABOTAGE_ACCEPT_MIN = 0.90
K_DEFAULT = 8


class NotConfigured(Exception):
    """Default Proposer: replay and tests make zero model calls."""


class ProposerNotAllowedLabel(Exception):
    pass


class UntouchedConsumed(Exception):
    pass


class Proposer:
    def propose(self, cluster, k, feedback=None):
        raise NotConfigured('no Proposer injected; verifier synthesis makes no model calls by default')


def sha(source, version):
    return hashlib.sha256(f'{version}\n{source}'.encode()).hexdigest()


def propose(cluster, proposer=None, k=K_DEFAULT, max_repair=1):
    """K candidate checks per failure cluster. A candidate that fails to execute gets its traceback fed back (V1)."""
    proposer = proposer or Proposer()
    out, feedback = [], None
    sources = proposer.propose(cluster, k, feedback)
    for i, src in enumerate(sources[:k]):
        attempts, err = 0, None
        while True:
            try:
                ns = {}
                exec(compile(src, f'<check {i}>', 'exec'), {'__builtins__': {}}, ns)
                if not callable(ns.get('check')):
                    raise ValueError('check(evidence)->bool not defined')
                break
            except Exception as e:  # noqa: BLE001 - traceback text is the feedback channel
                err = f'{type(e).__name__}: {e}'
                attempts += 1
                if attempts > max_repair:
                    break
                src = proposer.propose(cluster, 1, feedback=err)[0]
        v = dict(vid=f'{cluster}-{i}', source=src, version=1, status='proposed', exec_error=err if attempts > max_repair else None)
        v['sha256'] = sha(src, 1)
        out.append(v)
    return out


def _run(check, evidence):
    ns = {}
    exec(compile(check['source'], '<check>', 'exec'), {'__builtins__': {}}, ns)
    return bool(ns['check'](evidence))


def valid_labels(labels):
    """Owner-decisive labels only. Judge/model labels are never fitness (V7). Repeat votes by one labeler on one
    pair collapse to one (V8); a conflict between a labeler's own repeats makes the pair non-decisive."""
    per = {}
    for l in labels:
        if l.get('labeler') != 'owner' or not l.get('decisive'):
            continue
        per.setdefault(l['pair_id'], {}).setdefault(l['labeler'], set()).add(l['owner_says'])
    out = {}
    for pid, byl in per.items():
        votes = byl['owner']
        if len(votes) == 1:
            out[pid] = next(iter(votes))
    return out


def clusters_of(labels, ids):
    return {l['cluster'] for l in labels if l['pair_id'] in ids}


class SplitGuard:
    def __init__(self, splits):
        self._s = splits
        self._used = set()

    def get(self, name, verifier_version=None):
        if name == 'untouched':
            key = verifier_version
            if key in self._used:
                raise UntouchedConsumed(f'untouched split already consumed for {key}')
            self._used.add(key)
        return list(self._s[name])


def calibrate(check, evidence_by_pair, labels, splits, guard=None):
    """Fit nothing here; thresholds live in the check source and are frozen by sha (guard 1). Reports TPR/FPR/abstain
    on the calibration split only. Fewer than 30 decisive pairs over 6 clusters => advisory, never extrapolated (V4)."""
    guard = guard or SplitGuard(splits)
    ids = set(guard.get('calibration'))
    lab = {p: v for p, v in valid_labels(labels).items() if p in ids}
    tp = fp = tn = fn = abstain = 0
    for pid, truth in lab.items():
        try:
            res = _run(check, evidence_by_pair[pid])
        except Exception:  # noqa: BLE001
            abstain += 1
            continue
        if truth == 'pass':
            tp += res
            fn += (not res)
        else:
            fp += res
            tn += (not res)
    pos, neg = tp + fn, fp + tn
    cl = len(clusters_of(labels, set(lab)))
    advisory = len(lab) < MIN_DECISIVE or cl < MIN_CLUSTERS
    n = len(lab)
    return dict(vid=check['vid'], sha256=check['sha256'], n_decisive=n, n_clusters=cl, abstain=abstain,
                tpr=(tp / pos) if pos else None, fpr=(fp / neg) if neg else None,
                agreement=((tp + tn) / n) if n else None,
                tier='DIAG-advisory' if advisory else 'PROG-eligible', status='advisory' if advisory else 'calibrated')


def assert_frozen(check, calibration):
    """Any edit after calibration changes the sha, so the old calibration no longer applies (V3)."""
    if sha(check['source'], check['version']) != calibration['sha256']:
        return False
    return True


def fitness(check, evidence_by_pair, labels, splits):
    """No owner label => no fitness => the candidate stays `proposed` (V2)."""
    if not valid_labels(labels):
        return None
    return calibrate(check, evidence_by_pair, labels, splits)['agreement']


def sabotage_gate(check, known_bad, approved_deviations):
    """Blocking promotion needs 100% rejection of sabotage and >= 90% acceptance of approved deviations (V6)."""
    rej = [not _run(check, e) for e in known_bad]
    acc = [_run(check, e) for e in approved_deviations]
    ok = bool(rej) and all(rej) and bool(acc) and sum(acc) / len(acc) >= SABOTAGE_ACCEPT_MIN
    return dict(rejected=sum(rej), known_bad=len(rej), accepted=sum(acc), approved=len(acc), ok=ok)


def archive_update(archive, calib, cost):
    """Pareto set over (false-accept, false-reject, cost); None metrics are treated as worst, never 0."""
    def key(c):
        return (1.0 if c['fpr'] is None else c['fpr'], 1.0 if c['tpr'] is None else 1.0 - c['tpr'], cost_of(c))

    def cost_of(c):
        return c.get('cost', float('inf')) if c.get('cost') is not None else float('inf')
    entry = dict(calib, cost=cost)
    pool = [e for e in archive if e['vid'] != entry['vid']] + [entry]
    keep = []
    for e in pool:
        ke = key(e)
        if not any(all(a <= b for a, b in zip(key(o), ke)) and key(o) != ke for o in pool if o is not e):
            keep.append(e)
    return sorted(keep, key=lambda e: e['vid'])


def quarantine(check, drop, known_bad_false_accept):
    """Weekly sentinel recheck: agreement drop > 0.10 absolute, or any known-bad false accept (guard 5)."""
    if known_bad_false_accept or (drop is not None and drop > QUARANTINE_DROP):
        return dict(check, status='quarantined')
    return check


def main():
    import argparse
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--calibrate', nargs=4, metavar=('CHECK.json', 'EVIDENCE.json', 'LABELS.jsonl', 'SPLITS.json'))
    a = p.parse_args()
    if not a.calibrate:
        p.print_help()
        return
    from pathlib import Path
    c, e, l, s = a.calibrate
    labels = [json.loads(x) for x in Path(l).read_text().splitlines() if x.strip()]
    print(json.dumps(calibrate(json.loads(Path(c).read_text()), json.loads(Path(e).read_text()), labels,
                               json.loads(Path(s).read_text())), sort_keys=True))


if __name__ == '__main__':
    main()

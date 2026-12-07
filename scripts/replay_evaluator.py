"""Evaluator-only scoring for Stage 1. Never imported by policy code (import-graph test P7).

Scores a decision tape against the full recorded rows. `UNKNOWN` outcomes are excluded and counted.
"""
WASTED = {'rejected', 'no_improvement', 'recurred'}


def score_1b(rows, tape):
    """Per-family counts for replay_verdict.verdict_1b.

    wasted: a recorded round dispatched at/after the policy's first STOP for the same defect whose recorded
            outcome is a failure. harm: such a round recorded as accepted. unknown: excluded and counted.
    """
    by_id = {r['id']: r for r in rows}
    first_stop = {}
    stops = {}
    for e in sorted(tape, key=lambda e: (e['t'], e['decision'])):
        if e.get('action') == 'STOP_REALLOCATE':
            r = by_id[e['candidate']]
            d = r.get('defect_id')
            first_stop.setdefault(d, e['t'])
            stops.setdefault(r['family'], set()).add(e['decision'])
    fams = {}
    for r in rows:
        f = fams.setdefault(r['family'], dict(wasted=0, known=0, stops=0, harm=0, unknown=0))
        if r.get('outcome') in (None, 'unknown'):
            if r.get('defect_id') in first_stop and r['ts'] >= first_stop[r['defect_id']]:
                f['unknown'] += 1
            continue
        f['known'] += 1
        d = r.get('defect_id')
        if d in first_stop and r['ts'] >= first_stop[d]:
            if r['outcome'] in WASTED:
                f['wasted'] += 1
            elif r['outcome'] == 'accepted':
                f['harm'] += 1
    for fam, ids in stops.items():
        fams[fam]['stops'] = len(ids)
    return fams

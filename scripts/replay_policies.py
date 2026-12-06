"""Stage 1 policies. Policy code sees only a PrefixView plus the ask being decided. It must not import
evaluator code (P7)."""


def continue_policy(view, ask, rng):
    return {'kind': 'CONTINUE'}


def defect_stop(view, ask, rng):
    """STOP the dispatch of `ask` when its defect already has >= 2 failed/unresolved recorded trials,
    or any recorded unknown (defect_guard.py semantics), using only what the prefix recorded."""
    defect = (ask or {}).get('defect_id')
    if not defect:
        return {'kind': 'CONTINUE'}
    failed = unknown = 0
    for r in view.rows():
        if r.get('defect_id') != defect:
            continue
        o = r.get('outcome')
        if o in ('rejected', 'no_improvement', 'recurred'):
            failed += 1
        elif o == 'unknown':
            unknown += 1
    if failed >= 2 or unknown:
        return {'kind': 'STOP_REALLOCATE', 'defect_id': defect}
    return {'kind': 'CONTINUE'}


POLICIES = {'continue': continue_policy, 'defect-stop': defect_stop}

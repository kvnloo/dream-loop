#!/usr/bin/env python3
"""Hard preflight tripwire for forced skill loading. Exit 0 ok, 4 NO_SKILL_RECEIPT, 2 invalid input.

  skill_preflight.py --domain blender --receipts R.jsonl --lib-root DIR [--waive REASON]

A receipt is {task_id, domain, skills:[{id, version, content_sha256}], method}. Each receipt sha must equal the
on-disk module hash (wrong copy => exit 4). A waiver is recorded in the output, never silent.
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

GATED = {'blender', 'threejs', 'godot', 'video', 'generative-video', 'veo', 'fframes'}


def module_sha(mod_dir):
    """Canonical hash over impl + verify + fixtures + contract + SKILL.md (status & content_sha256 excluded)."""
    h = hashlib.sha256()
    for p in sorted(x for x in Path(mod_dir).rglob('*') if x.is_file() and not {'receipts', 'tests', '__pycache__'}
                    & set(x.relative_to(mod_dir).parts)):
        data = p.read_bytes()
        if p.name == 'skill.contract.json':
            c = json.loads(data)
            c.pop('content_sha256', None)
            c.pop('status', None)
            data = json.dumps(c, sort_keys=True).encode()
        h.update(str(p.relative_to(mod_dir)).encode() + b'\0' + data + b'\0')
    return h.hexdigest()


def check(domain, receipts, lib_root, waive=None):
    if domain not in GATED:
        return 0, dict(result='not_gated', domain=domain)
    if waive:
        return 0, dict(result='waived', domain=domain, waiver=waive)
    for r in receipts:
        if r.get('domain') != domain or not r.get('skills'):
            continue
        ok = True
        for s in r['skills']:
            hits = [p.parent for p in Path(lib_root).rglob('skill.contract.json')
                    if json.loads(p.read_text()).get('id') == s['id']]
            if not hits or module_sha(hits[0]) != s['content_sha256']:
                ok = False
        if ok:
            return 0, dict(result='ok', domain=domain, task_id=r.get('task_id'))
    return 4, dict(result='NO_SKILL_RECEIPT', domain=domain)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--domain', required=True)
    p.add_argument('--receipts', required=True, type=Path)
    p.add_argument('--lib-root', required=True, type=Path)
    p.add_argument('--waive')
    a = p.parse_args()
    try:
        rows = [json.loads(x) for x in a.receipts.read_text().splitlines() if x.strip()] if a.receipts.exists() else []
        code, out = check(a.domain, rows, a.lib_root, a.waive)
    except (OSError, ValueError, KeyError, TypeError) as e:
        p.exit(2, f'invalid input: {e}\n')
    print(json.dumps(out, sort_keys=True))
    sys.exit(code)


if __name__ == '__main__':
    main()

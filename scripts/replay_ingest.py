#!/usr/bin/env python3
"""Deterministic normalizers feeding replay_prefix.py (PREREG 2.0-2.1). Offline, stdlib, no model, no outcome scoring.

ledger    home/ledgers/dream-loop-failures.jsonl -> rows.jsonl (policy-visible asks) + labels.jsonl (evaluator-only
          failure_type / skills_loaded_*) + splits.json (dev | calibration | untouched by date < T_CUT).
          family = project; every project starting with 'quackles' is one family (one lineage, PREREG 1.2).
          The ledger records failures, not round outcomes, so rows carry outcome 'unknown'.
quackles  kvnloo/quackles-artifacts ordered traces -> rows.jsonl. BUILD-COMMANDS.jsonl rows and review-5-scenes
          history.json entries are dated; night-mushroom-rsi rounds have no recorded date and are excluded and
          counted, never guessed (PREREG 2.1). Outcomes come only from recorded history status; every outcome is
          written without outcome_ts, so PrefixView never shows it to a policy.
manifest  sha256 manifest of a directory (freeze pin for trees that are not git repos, e.g. Director GEPA run 3485).
          Excludes cache/, __pycache__/, *.log, .DS_Store and counts them; refuses symlinks. root_sha256 =
          sha256 of '<sha256>  <relpath>\\n' lines sorted by relpath.
"""
import argparse
import hashlib
import json
from pathlib import Path

T_CUT_DATE = '2026-11-01'  # PREREG 2.1: dev = date < T_CUT, untouched = date >= T_CUT
ROW_KEYS = ('id', 'ts', 'family', 'kind', 'deps', 'text', 'outcome')
LABEL_KEYS = ('failure_type', 'secondary_tags', 'skills_loaded_before', 'skills_loaded_after', 'date', 'project')
HISTORY_OUTCOME = {'shipped': 'accepted', 'kept': 'accepted', 'rejected': 'rejected'}
MANIFEST_EXCLUDE_DIRS = {'cache', '__pycache__'}
MANIFEST_EXCLUDE_SUFFIX = ('.log',)
MANIFEST_EXCLUDE_NAMES = {'.DS_Store'}


class IngestError(Exception):
    pass


def family_of(project):
    return 'quackles' if project.startswith('quackles') else project


def _jsonl(path):
    try:
        return [json.loads(x) for x in Path(path).read_text().splitlines() if x.strip()]
    except OSError as e:
        raise IngestError(f'cannot read {path}: {e}')


def ingest_ledger(ledger_rows):
    rows, labels, seen = [], [], set()
    for src in ledger_rows:
        try:
            i = src['id']
            row = dict(id=i, ts=src['ts'], family=family_of(src['project']), kind='failure_callout', deps=[],
                       text=src['initial_ask'], outcome='unknown')
            label = dict(id=i, **{k: src[k] for k in LABEL_KEYS})
        except KeyError as e:
            raise IngestError(f'ledger row {src.get("id")!r} missing {e}')
        if i in seen:
            raise IngestError(f'duplicate id {i}')
        seen.add(i)
        rows.append(row)
        labels.append(label)
    order = sorted(range(len(rows)), key=lambda k: (rows[k]['ts'], rows[k]['id']))
    rows = [rows[k] for k in order]
    labels = [labels[k] for k in order]
    splits = dict(dev=[l['id'] for l in labels if l['date'] < T_CUT_DATE], calibration=[],
                  untouched=[l['id'] for l in labels if l['date'] >= T_CUT_DATE])
    return rows, labels, splits


def ingest_quackles(root):
    root = Path(root)
    rows = []
    for c in _jsonl(root / 'recovered-from-traces/BUILD-COMMANDS.jsonl'):
        rows.append(dict(id=f"qa-bc-{c['seq']:06d}", ts=c['ts'], family='quackles', kind='build_command', deps=[],
                         text=c['command'], outcome='unknown'))
    try:
        entries = json.loads((root / 'process/review-5-scenes/history.json').read_text())['entries']
    except (OSError, KeyError, ValueError) as e:
        raise IngestError(f'review-5-scenes history.json unreadable: {e}')
    from datetime import datetime
    for e in entries:
        rows.append(dict(id=f"qa-h5-{e['id']}", ts=datetime.fromisoformat(e['date']).timestamp(), family='quackles',
                         kind='review_plate', deps=[], text=e.get('subject', ''),
                         outcome=HISTORY_OUTCOME.get(e.get('status'), 'unknown')))
    rounds = root / 'night-mushroom-rsi/rounds'
    undated = len([p for p in rounds.iterdir() if p.is_dir()]) if rounds.is_dir() else 0
    rows.sort(key=lambda r: (r['ts'], r['id']))
    ids = [r['id'] for r in rows]
    if len(set(ids)) != len(ids):
        raise IngestError('duplicate quackles ids')
    return rows, dict(rows=len(rows), excluded_undated_rounds=undated)


def dir_manifest(root):
    root = Path(root)
    files, excluded = [], 0
    for p in sorted(root.rglob('*')):
        rel = p.relative_to(root)
        if p.is_symlink():
            raise IngestError(f'symlink not allowed in manifest: {rel}')
        if p.is_dir():
            continue
        if (set(rel.parts[:-1]) & MANIFEST_EXCLUDE_DIRS or rel.name.endswith(MANIFEST_EXCLUDE_SUFFIX)
                or rel.name in MANIFEST_EXCLUDE_NAMES):
            excluded += 1
            continue
        data = p.read_bytes()
        files.append(dict(path=rel.as_posix(), sha256=hashlib.sha256(data).hexdigest(), bytes=len(data)))
    files.sort(key=lambda f: f['path'])
    lines = ''.join(f"{f['sha256']}  {f['path']}\n" for f in files)
    return dict(root_sha256=hashlib.sha256(lines.encode()).hexdigest(), file_count=len(files), excluded_count=excluded,
                excluded_rules=dict(dirs=sorted(MANIFEST_EXCLUDE_DIRS), suffixes=list(MANIFEST_EXCLUDE_SUFFIX),
                                    names=sorted(MANIFEST_EXCLUDE_NAMES)),
                files=files)


def _jsonl_bytes(items):
    return ''.join(json.dumps(x, sort_keys=True) + '\n' for x in items).encode()


def _write_new(out_dir, files):
    out_dir = Path(out_dir)
    if any((out_dir / name).exists() for name in files):
        raise IngestError(f'{out_dir} already has output; choose a new --out-dir')
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (out_dir / name).write_bytes(data)
    return {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='cmd', required=True)
    a = sub.add_parser('ledger')
    a.add_argument('--src', required=True)
    a.add_argument('--out-dir', required=True)
    b = sub.add_parser('quackles')
    b.add_argument('--src', required=True, help='quackles-artifacts checkout')
    b.add_argument('--out-dir', required=True)
    c = sub.add_parser('manifest')
    c.add_argument('--dir', required=True)
    a_ = p.parse_args()
    try:
        if a_.cmd == 'manifest':
            print(json.dumps(dir_manifest(a_.dir), sort_keys=True, indent=1))
        elif a_.cmd == 'ledger':
            rows, labels, splits = ingest_ledger(_jsonl(a_.src))
            sha = _write_new(a_.out_dir, {'rows.jsonl': _jsonl_bytes(rows), 'labels.jsonl': _jsonl_bytes(labels),
                                          'splits.json': (json.dumps(splits, sort_keys=True, indent=1) + '\n').encode()})
            print(json.dumps(dict(rows=len(rows), dev=len(splits['dev']), untouched=len(splits['untouched']),
                                  rows_sha256=sha['rows.jsonl'], labels_sha256=sha['labels.jsonl'],
                                  splits_sha256=sha['splits.json']), sort_keys=True))
        else:
            rows, report = ingest_quackles(a_.src)
            sha = _write_new(a_.out_dir, {'rows.jsonl': _jsonl_bytes(rows)})
            print(json.dumps(dict(report, rows_sha256=sha['rows.jsonl']), sort_keys=True))
    except IngestError as e:
        p.exit(2, f'{e}\n')


if __name__ == '__main__':
    main()

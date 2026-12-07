"""Tests for replay_ingest: ledger + quackles normalizers and the directory manifest (PREREG 2.0-2.1)."""
import contextlib
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).parent


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, HERE / file)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


I = load('replay_ingest', 'replay_ingest.py')
P = load('replay_prefix', 'replay_prefix.py')

T_CUT_TS = 1793491200.0  # 2026-11-01T00:00:00Z


def ledger_row(i, project, date, ts, ft='F1_SKILL_NOT_LOADED'):
    return dict(id=f'DLF-{i:04d}', ts=ts, date=date, project=project, failure_type=ft, secondary_tags=['F2'],
                initial_ask=f'ask {i}', callout_verbatim='SECRET-CALLOUT', skills_loaded_before=[],
                skills_loaded_after=['blender-bpy'], evidence_ref='x')


def write_jsonl(path, rows):
    Path(path).write_text(''.join(json.dumps(r) + '\n' for r in rows))


class LedgerTest(unittest.TestCase):
    def setUp(self):
        self.rows = [
            ledger_row(1, 'general-visual', '2026-10-31', T_CUT_TS - 1),
            ledger_row(2, 'quackles-blender', '2026-10-01', T_CUT_TS - 100),
            ledger_row(3, 'quackles-foo', '2026-11-02', T_CUT_TS + 100),
            ledger_row(4, 'kitchen-robotics', '2026-11-01', T_CUT_TS),
        ]

    def test_family_is_project_and_quackles_collapse(self):
        rows, _, _ = I.ingest_ledger(self.rows)
        self.assertEqual([r['family'] for r in rows], ['quackles', 'general-visual', 'kitchen-robotics', 'quackles'])  # ts order

    def test_policy_visible_rows_carry_no_labels(self):
        rows, labels, _ = I.ingest_ledger(self.rows)
        for r in rows:
            self.assertEqual(set(r), {'id', 'ts', 'family', 'kind', 'deps', 'text', 'outcome'})
            self.assertEqual(r['outcome'], 'unknown')
            self.assertNotIn('SECRET-CALLOUT', json.dumps(r))
        self.assertEqual(labels[0]['failure_type'], 'F1_SKILL_NOT_LOADED')
        self.assertEqual(labels[0]['skills_loaded_after'], ['blender-bpy'])

    def test_split_cut_is_ts_strictly_before_T_cut(self):
        _, _, splits = I.ingest_ledger(self.rows)
        self.assertEqual(splits['dev'], ['DLF-0002', 'DLF-0001'])  # ts order
        self.assertEqual(splits['untouched'], ['DLF-0004', 'DLF-0003'])
        self.assertEqual(splits['calibration'], [])

    def test_deterministic_and_order_independent(self):
        a = I.ingest_ledger(self.rows)
        b = I.ingest_ledger(list(reversed(self.rows)))
        self.assertEqual(a, b)

    def test_missing_field_fails_loud(self):
        bad = dict(self.rows[0])
        del bad['project']
        with self.assertRaises(I.IngestError):
            I.ingest_ledger([bad])

    def test_duplicate_id_fails(self):
        with self.assertRaises(I.IngestError):
            I.ingest_ledger([self.rows[0], self.rows[0]])

    def test_audit_runs_on_output_without_keyerror(self):
        rows, _, _ = I.ingest_ledger(self.rows)
        a = P.audit(rows)
        self.assertEqual(a['families'], 3)
        self.assertEqual(a['decisions_with_outcome'], 0)
        self.assertFalse(a['eligible'])


class QuacklesTest(unittest.TestCase):
    def make(self, td):
        td = Path(td)
        (td / 'recovered-from-traces').mkdir()
        write_jsonl(td / 'recovered-from-traces/BUILD-COMMANDS.jsonl', [
            dict(seq=2, ts=200.5, command='blender b', exit_code=0),
            dict(seq=1, ts=100.5, command='blender a', exit_code=0)])
        (td / 'night-mushroom-rsi/rounds/r00').mkdir(parents=True)
        (td / 'night-mushroom-rsi/rounds/r01').mkdir(parents=True)
        (td / 'process/review-5-scenes').mkdir(parents=True)
        entries = [
            dict(id='white-v2', date='2026-10-02T00:00:00+00:00', subject='s2', status='rejected', theme='white'),
            dict(id='white-v1', date='2026-10-01T00:00:00+00:00', subject='s1', status='shipped', theme='white'),
            dict(id='white-v3', date='2026-10-03T00:00:00+00:00', subject='s3', status='unknown', theme='white'),
            dict(id='white-v4', date='2026-10-04T00:00:00+00:00', subject='s4', status='candidate', theme='white')]
        (td / 'process/review-5-scenes/history.json').write_text(json.dumps(dict(entries=entries)))
        return td

    def test_all_quackles_rows_one_family_sorted_by_ts(self):
        with tempfile.TemporaryDirectory() as td:
            rows, report = I.ingest_quackles(self.make(td))
        self.assertEqual({r['family'] for r in rows}, {'quackles'})
        self.assertEqual([r['ts'] for r in rows], sorted(r['ts'] for r in rows))
        self.assertEqual(len(rows), 6)

    def test_outcome_mapping_unknown_when_not_recorded(self):
        with tempfile.TemporaryDirectory() as td:
            rows, _ = I.ingest_quackles(self.make(td))
        out = {r['id']: r['outcome'] for r in rows}
        self.assertEqual(out['qa-h5-white-v1'], 'accepted')
        self.assertEqual(out['qa-h5-white-v2'], 'rejected')
        self.assertEqual(out['qa-h5-white-v3'], 'unknown')
        self.assertEqual(out['qa-h5-white-v4'], 'unknown')
        self.assertEqual(out['qa-bc-000001'], 'unknown')

    def test_outcomes_never_have_outcome_ts_so_prefix_hides_them(self):
        with tempfile.TemporaryDirectory() as td:
            rows, _ = I.ingest_quackles(self.make(td))
        self.assertTrue(all('outcome_ts' not in r for r in rows))
        view = P.PrefixView(rows, 1e12)
        self.assertTrue(all('outcome' not in r for r in view.rows()))

    def test_undated_rounds_excluded_and_counted_not_guessed(self):
        with tempfile.TemporaryDirectory() as td:
            rows, report = I.ingest_quackles(self.make(td))
        self.assertEqual(report['excluded_undated_rounds'], 2)
        self.assertFalse(any(r['id'].startswith('qa-nm-') for r in rows))

    def test_missing_source_fails_loud(self):
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(I.IngestError):
                I.ingest_quackles(td)


class ManifestTest(unittest.TestCase):
    def tree(self, td):
        td = Path(td)
        (td / 'cache').mkdir()
        (td / 'cache/x.json').write_text('cached')
        (td / 'sub').mkdir()
        (td / 'sub/b.txt').write_text('bee')
        (td / 'a.txt').write_text('aye')
        (td / 'run.log').write_text('noise')
        (td / '.DS_Store').write_text('mac')
        return td

    def test_hashes_sorted_files_and_excludes_documented_noise(self):
        with tempfile.TemporaryDirectory() as td:
            m = I.dir_manifest(self.tree(td))
        self.assertEqual([f['path'] for f in m['files']], ['a.txt', 'sub/b.txt'])
        self.assertEqual(m['files'][0]['sha256'], hashlib.sha256(b'aye').hexdigest())
        self.assertEqual(m['excluded_count'], 3)
        lines = ''.join(f"{f['sha256']}  {f['path']}\n" for f in m['files'])
        self.assertEqual(m['root_sha256'], hashlib.sha256(lines.encode()).hexdigest())

    def test_deterministic_across_mtime_and_location(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            ma = I.dir_manifest(self.tree(a))
            (Path(a) / 'a.txt').touch()
            self.tree(b)
            self.assertEqual(ma['root_sha256'], I.dir_manifest(Path(a))['root_sha256'])
            self.assertEqual(ma['root_sha256'], I.dir_manifest(Path(b))['root_sha256'])

    def test_content_change_changes_root(self):
        with tempfile.TemporaryDirectory() as td:
            t = self.tree(td)
            before = I.dir_manifest(t)['root_sha256']
            (t / 'a.txt').write_text('AYE')
            self.assertNotEqual(before, I.dir_manifest(t)['root_sha256'])

    def test_excluded_files_do_not_change_root(self):
        with tempfile.TemporaryDirectory() as td:
            t = self.tree(td)
            before = I.dir_manifest(t)['root_sha256']
            (t / 'run.log').write_text('different')
            (t / 'cache/y.json').write_text('new')
            self.assertEqual(before, I.dir_manifest(t)['root_sha256'])

    def test_symlink_fails_loud(self):
        with tempfile.TemporaryDirectory() as td:
            t = self.tree(td)
            (t / 'ln').symlink_to(t / 'a.txt')
            with self.assertRaises(I.IngestError):
                I.dir_manifest(t)


class CliTest(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, str(HERE / 'replay_ingest.py'), *args], capture_output=True, text=True)

    def test_ledger_cli_writes_files_then_audit_exits_zero_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / 'l.jsonl'
            write_jsonl(src, [ledger_row(1, 'a', '2026-10-01', 1.0), ledger_row(2, 'b', '2026-11-05', T_CUT_TS + 5)])
            out = Path(td) / 'out'
            r = self.run_cli('ledger', '--src', str(src), '--out-dir', str(out))
            self.assertEqual(r.returncode, 0, r.stderr)
            summary = json.loads(r.stdout)
            self.assertEqual(summary['rows'], 2)
            self.assertEqual(summary['splits_sha256'], hashlib.sha256((out / 'splits.json').read_bytes()).hexdigest())
            a = subprocess.run([sys.executable, str(HERE / 'replay_prefix.py'), 'audit', '--rows', str(out / 'rows.jsonl')],
                               capture_output=True, text=True)
            self.assertEqual(a.returncode, 0, a.stderr)
            self.assertEqual(json.loads(a.stdout)['families'], 2)
            self.assertNotEqual(self.run_cli('ledger', '--src', str(src), '--out-dir', str(out)).returncode, 0)

    def test_manifest_cli(self):
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / 'f').write_text('x')
            r = self.run_cli('manifest', '--dir', td)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(json.loads(r.stdout)['files'][0]['path'], 'f')


if __name__ == '__main__':
    unittest.main()

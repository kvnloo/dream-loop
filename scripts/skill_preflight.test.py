"""skill_preflight R2-R4: exit 4 with no receipt, exit 4 on sha mismatch, waiver recorded, exit 2 on bad input."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).parent
SCRIPT = HERE / 'skill_preflight.py'


def run(*a):
    return subprocess.run([sys.executable, str(SCRIPT), *a], capture_output=True, text=True)


def make_lib(root, sid='blender.gate.crop'):
    m = Path(root) / 'lib' / sid
    (m / 'impl').mkdir(parents=True)
    (m / 'skill.contract.json').write_text(json.dumps(dict(id=sid, version='1.0.0')))
    (m / 'impl' / 'run.py').write_text('print(1)\n')
    return m


class Preflight(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.root = Path(self.t.name)
        self.mod = make_lib(self.root)
        sys.path.insert(0, str(HERE))
        import skill_preflight
        self.sha = skill_preflight.module_sha(self.mod)
        self.rec = self.root / 'r.jsonl'

    def tearDown(self):
        self.t.cleanup()

    def receipt(self, sha):
        return dict(task_id='t', domain='blender', method='forced',
                    skills=[dict(id='blender.gate.crop', version='1.0.0', content_sha256=sha)])

    def go(self, *extra):
        return run('--domain', 'blender', '--receipts', str(self.rec), '--lib-root', str(self.root / 'lib'), *extra)

    def test_R2_no_receipt_exits_4(self):
        r = self.go()
        self.assertEqual(r.returncode, 4)
        self.assertEqual(json.loads(r.stdout)['result'], 'NO_SKILL_RECEIPT')

    def test_valid_receipt_exits_0(self):
        self.rec.write_text(json.dumps(self.receipt(self.sha)) + '\n')
        self.assertEqual(self.go().returncode, 0)

    def test_R3_sha_mismatch_exits_4_and_edit_is_detected(self):
        self.rec.write_text(json.dumps(self.receipt('0' * 64)) + '\n')
        self.assertEqual(self.go().returncode, 4)
        self.rec.write_text(json.dumps(self.receipt(self.sha)) + '\n')
        (self.mod / 'impl' / 'run.py').write_text('print(2)\n')      # wrong copy / drifted module
        self.assertEqual(self.go().returncode, 4)

    def test_R4_waiver_recorded_not_silent(self):
        r = self.go('--waive', 'owner approved no-skill run')
        self.assertEqual(r.returncode, 0)
        self.assertEqual(json.loads(r.stdout), dict(result='waived', domain='blender', waiver='owner approved no-skill run'))

    def test_ungated_domain_passes(self):
        r = run('--domain', 'sme', '--receipts', str(self.rec), '--lib-root', str(self.root))
        self.assertEqual(r.returncode, 0)

    def test_invalid_input_exits_2(self):
        self.rec.write_text('{broken')
        self.assertEqual(self.go().returncode, 2)


if __name__ == '__main__':
    unittest.main()

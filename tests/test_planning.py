"""Small synthetic checks. No device reads or third-party packages."""
import csv
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run_tool(name, *args):
    return subprocess.run([sys.executable, str(ROOT / 'tools' / name), *args],
                          capture_output=True, text=True)


def records(proc):
    return list(csv.DictReader(io.StringIO(proc.stdout)))


class PlanTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)

    def test_cache_counts_and_reset(self):
        f = self.path / 'tokens'
        # Same rows twice in a group, then different rows on the same pages.
        a = ' '.join(str(32*i) for i in range(16))
        b = ' '.join(str(32*i+1) for i in range(16))
        f.write_text(f'x P {a}\nx P {a}\nx P {b}\nx D {a}\ny P {a}\n')
        r = run_tool('cache_ablation.py', f, '--chunk', '2', '--seeds', '41')
        self.assertEqual(r.returncode, 0, r.stderr)
        rows = records(r)
        self.assertEqual(len(rows), 24)
        self.assertEqual([x['phase'] for x in rows[:4]],
                         ['first', 'next', 'decode', 'first'])
        self.assertEqual(rows[0]['miss16_tokens'], '2')
        self.assertEqual(rows[0]['unique_miss_rows'], '16')
        for i, blocks in enumerate([64, 48, 32, 32, 48, 32]):
            total = sum(int(x['unique_blocks']) for x in rows if x['arm'] == f'C{i}')
            self.assertEqual(total, blocks)

    def test_no_mixing_requests(self):
        f = self.path / 'tokens'
        f.write_text(''.join(k + ' P' + ' 0'*16 + '\n' for k in 'aba'))
        r = run_tool('cache_ablation.py', f)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('interleaved', r.stderr)

    def join(self, plan, ready):
        files = []
        for name, lines in [('windows', plan), ('ready', ready)]:
            path = self.path / (name + '.csv')
            path.write_text((ROOT / 'data' / path.name).read_text() +
                            ''.join(x + '\n' for x in lines))
            files.append(path)
        return run_tool('join_windows.py', *files)

    def test_join(self):
        keys = [f't,r,decode,{i},0,g{i},cold,S3,h{i},' for i in range(3)]
        result = self.join([k + '180,200,220' for k in keys], [
            keys[1] + 'ok,event,1,2,3,180,0,0,0,128,test',
            keys[2] + 'ok,event,,,,230,16,16,,128,test',
            keys[0] + 'ok,serial,30,165,15,,1,1,,128,test'])
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = records(result)
        self.assertEqual([x['decision'] for x in rows],
                         ['uncertain', 'on_time', 'late'])
        self.assertEqual([float(rows[0][s]) for s in (
            'exposed_low_us', 'exposed_us', 'exposed_high_us')], [0, 10, 30])
        self.assertEqual(float(rows[1]['ready_relative_us']), 180)
        self.assertEqual(float(rows[2]['exposed_low_us']), 10)

    def test_missing_or_failed(self):
        keys = [f't,r,decode,{i},0,g{i},cold,S3,h{i},' for i in range(2)]
        r = self.join([k + '1,2,3' for k in keys],
                      [keys[1] + 'timeout,,,,,,,,,,test'])
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertEqual([x['status'] for x in records(r)], ['missing', 'timeout'])
        self.assertTrue(all(x['exposed_us'] == '' for x in records(r)))

    def test_reject_invalid(self):
        k = 't,r,first,0,0,g,cold,S3,digest,'
        plan = k + '1,2,3'
        obs = k + 'ok,event,,,,4,16,16,,0,test'
        for p, r in [([plan]*2, [obs]), ([plan], [obs]*2),
                     ([plan], [obs.replace('digest', 'wrong')]),
                     ([plan], [obs.replace('first', 'next')]),
                     ([k + '3,2,1'], [obs]), ([plan], [obs.replace('4,', 'nan,')])]:
            result = self.join(p, r)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(result.stdout)


if __name__ == '__main__':
    unittest.main()

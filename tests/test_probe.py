"""Synthetic controls for the TP2 injection checker, never hardware evidence."""
import csv
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def write_file(path, schema, rows):
    names = (ROOT/'data'/f'{schema}.csv').read_text().strip().split(',')
    with path.open('w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=names)
        writer.writeheader()
        writer.writerows(rows)


def call(script, *args):
    return subprocess.run([sys.executable, '-B', ROOT/'tools'/f'{script}.py', *args],
                          text=True, capture_output=True)


class ProbeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.plan = self.root/'plan.csv'
        self.probe = self.root/'probe.csv'
        self.out = self.root/'out'
        self.rows = []
        base = dict(trace_id='t', request_id='q', group_id='d', group_digest='a'*64)
        write_file(self.plan, 'group_counts', [dict(base, phase='decode', step=1, chunk=0)])
        for rep in (1, 2, 3):
            for i, trial in enumerate(('b1', 'early', 'near', 'late', 'b3')):
                for rank in (0, 1):
                    t = 10**17 + 5000 * (i + rank)
                    w = 1000 + 100 * rank
                    offset = (-1200, -400, 0, 500, -500)[i]
                    post = t + w + max(0, offset) + 3
                    self.rows.append(dict(base, rank=rank, graph_id='g', consumer_id='c',
                        path='full_decode', repeat=rep, trial=trial, run_id=f'{rep}-{trial}',
                        clock_id='mapped', slot=0, generation=1, seen_generation=1,
                        t0_ns=t, eligible_ns=t+800, data_ns=t-300, signal_ns=t+w+offset,
                        pre_ns=t+w, post_ns=post, consume_ns=post+1, end_ns=post+100,
                        w_error_ns=10, r_error_ns=10, status='ok'))

    def check_result(self, success=False, tp=2):
        write_file(self.probe, 'probe', self.rows)
        result = call('check_probe', self.plan, self.probe, self.out,
                      '--tp', str(tp), '--wait-ns', '10', '--drift-ns', '30', '--near-ns', '15')
        self.assertEqual(result.returncode, 0 if success else 2, result.stderr)
        self.assertEqual((self.out/'anchors_1.csv').exists(), success)

    def test_round_trip(self):
        self.check_result(True)
        result = call('measure_window', self.plan, self.out/'anchors_3.csv', self.root/'win',
                      '--scenario', 'test', '--arm', 'S3')
        self.assertEqual(result.returncode, 0, result.stderr)
        with (self.root/'win'/'rank_detail.csv').open() as f:
            self.assertEqual([float(x['window_us']) for x in csv.DictReader(f)], [1, 1.1])

    def test_missing(self):
        self.rows.pop()
        self.check_result()

    def test_predecessor_delay(self):
        self.rows[6]['pre_ns'] += 50
        self.check_result()

    def test_stale(self):
        self.rows[2]['seen_generation'] = 2
        self.check_result()

    def test_no_capture(self):
        self.rows[0]['path'] = 'compiled_only'
        self.check_result()

    def test_no_clear_early(self):
        self.rows[2]['r_error_ns'] = 500
        self.check_result()

    def test_bad_late(self):
        self.rows[6]['signal_ns'] -= 200
        self.check_result()

    def test_blocked_reference(self):
        self.rows[1]['signal_ns'] = self.rows[1]['pre_ns'] + 1
        self.check_result()

    def test_different_graph(self):
        self.rows[-1]['graph_id'] = 'other'
        self.check_result()

    def test_repeat_drift(self):
        for row in self.rows:
            if row['repeat'] == 3:
                for field in ('pre_ns', 'post_ns', 'consume_ns', 'end_ns', 'signal_ns'):
                    row[field] += 100
        self.check_result()

    def test_wrong_digest(self):
        self.rows[2]['group_digest'] = 'b'*64
        self.check_result()

    def test_failed(self):
        self.rows[2]['status'] = 'cancelled'
        self.check_result()

    def test_single_die(self):
        self.rows = [x for x in self.rows if x['rank'] == 0]
        self.check_result(True, 1)
        result = call('measure_window', self.plan, self.out/'anchors_1.csv', self.root/'win',
                      '--scenario', 'test', '--arm', 'S3', '--ranks', '0')
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_tp1_rejects_extra_rank(self):
        self.check_result(False, 1)

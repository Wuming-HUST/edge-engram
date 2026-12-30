import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from deadline10 import audit
from round09 import csv_out


def sample(i):
    return dict(step=i,status='ok',ids_ok=1,pages=1,read_bytes=4096,direct=1,code_ok=1,bf16_ok=1,
                trigger_ns=100,publish_ns=110,receive_ns=160,enqueue_ns=170,begin_ns=200,done_ns=300,
                signal_ns=450,deadline_ns=400,error_ns=10)


class Timing(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.path = Path(t.name)/'trace.csv'

    def run_data(self, rows, mode='consumer'):
        csv_out(self.path,'r09_shadow' if mode=='legacy' else 'r10_decode',rows)
        return audit(self.path,len(rows),mode)

    def test_host_early_device_late(self):
        d = self.run_data([sample(i) for i in range(4)])
        self.assertEqual(d['steady']['longest_definite_late'],3)
        self.assertEqual(d['steady']['slowest'][0]['us']['transport'],.05)
        self.assertEqual(d['steady']['slowest'][0]['us']['trigger_endpoint'],.35)
        self.path.unlink()
        h = self.run_data([dict(sample(i),signal_ns='') for i in range(4)],'shadow')
        self.assertEqual(h['all']['counts']['on_time'],4)
        self.assertEqual(h['endpoint'],'host_done')

    def test_legacy_split(self):
        rows = [dict(step=i,status='ok',ids_ok=1,pages=16,read_bytes=65536,direct=1,
                     bytes_ok=1,enqueue_ns=0,begin_ns=100,done_ns=1000) for i in range(255)]
        for i,t in enumerate((4000,5000,3000,2000)):
            rows[i]['done_ns']=t
        d = self.run_data(rows,'legacy')
        self.assertEqual(d['all']['distributions_us']['enqueue_done']['p99'],3)
        self.assertEqual(d['steady']['distributions_us']['enqueue_done']['p99'],2)
        self.assertEqual(d['all']['p99_rank_from_slowest'],3)
        self.assertIsNone(d['all']['late_or_failure_fraction'])

    def test_failures_and_bounds(self):
        rows = [sample(i) for i in range(5)]
        rows[1]['status']='drop'
        rows[2]['deadline_ns']=440
        rows[3]['deadline_ns']=460
        rows[4].update(deadline_ns='',error_ns='')
        d = self.run_data(rows)
        self.assertEqual(d['all']['counts'],dict(late=1,failed=1,uncertain=1,on_time=1,unknown=1))
        self.assertEqual(d['all']['late_or_failure_fraction'],[.4,.8])
        self.assertEqual(d['failures'][0]['step'],1)

    def test_device_checks(self):
        rows = [sample(0),dict(sample(1),bf16_ok=0)]
        self.assertEqual(self.run_data(rows)['failures'][0]['failure'],'BF16')
        self.path.unlink()
        with self.assertRaises(ValueError):
            self.run_data(rows,'shadow')

    def test_chronology_and_coverage(self):
        for kw in [dict(step=0),dict(receive_ns=190),dict(read_bytes=128),dict(error_ns='')]:
            with self.assertRaises(ValueError):
                self.run_data([sample(0),dict(sample(1),**kw)])
            self.path.unlink()

    def test_strict_exit_status(self):
        self.run_data([dict(sample(i),pages=0,read_bytes=0,deadline_ns='',error_ns='') for i in range(2)])
        out=self.path.with_suffix('.json')
        p=subprocess.run([sys.executable,'-B',ROOT/'tools/deadline10.py',self.path,out,'--steps','2',
                          '--mode','consumer','--platform','demo','--require-bounds','--require-reads'])
        self.assertEqual(p.returncode,2)
        self.assertEqual(len(json.loads(out.read_text())['incomplete']),2)

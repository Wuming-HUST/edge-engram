import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
import round09 as r
from demo09 import demo


class TestRound(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.path = Path(folder.name)/'demo'
        demo(cls.path)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dest = Path(tmp.name)
        self.slots = list(r.records(self.path/'slots.csv','r09_slots'))
        self.trace = list(r.records(self.path/'shadow.csv','r09_shadow'))

    def write(self, schema, rows):
        path = self.dest/schema
        r.csv_out(path,schema,rows)
        return path

    def test_example(self):
        data = json.loads((self.path/'demo.json').read_text())
        self.assertEqual(data['incomplete'],[])
        self.assertEqual(data['paired']['results'][1]['segments'],[260,320,370,700])
        self.assertAlmostEqual(data['paired']['within_512_us'],244.88235294)
        self.assertEqual(data['trace']['counts']['pages'],1643)
        self.assertEqual(data['trace']['times']['steady_lead']['n'],254)
        text = (ROOT/'round09.html').read_text().split('const demo=')[1].splitlines()[0]
        self.assertEqual(json.loads(text),data)

    def test_reclaim_before_done(self):
        self.slots[0]['reclaim_seq']='3'
        v = r.slots(self.write('r09_slots',self.slots),6)
        self.assertEqual(v['bad'],['0'])

    def test_reuse_generation(self):
        self.slots[2]['generation']='1'
        self.slots[4]['stale_writes']='1'
        v = r.slots(self.write('r09_slots',self.slots),6)
        self.assertIn('2',v['bad'])
        self.assertIn('4',v['bad'])

    def test_missing_ticket(self):
        with self.assertRaisesRegex(ValueError,'ticket count'):
            r.slots(self.path/'slots.csv',7)

    def test_bytes(self):
        self.trace[2]['read_bytes']='512'
        with self.assertRaisesRegex(ValueError,'invalid IO'):
            r.shadow(self.write('r09_shadow',self.trace),255,'shadow')

    def test_dropped(self):
        self.trace[2]['status']='drop'
        self.trace[3]['direct']='0'
        self.trace[4]['bytes_ok']='0'
        self.trace[5].update(deadline_ns='',error_ns='')
        v=r.shadow(self.write('r09_shadow',self.trace),255,'shadow')
        self.assertEqual([x['step'] for x in v['failed']],[2,3,4])
        self.assertEqual(v['counts']['unknown'],1)

    def test_tap(self):
        for row in self.trace:
            for k in r.header('r09_shadow')[6:]:
                row[k]=''
        v=r.shadow(self.write('r09_shadow',self.trace),255,'tap')
        self.assertEqual(v['times']['steady_lead']['p50'],130)
        self.assertEqual(v['bands'],{})

    def test_step_skip(self):
        self.trace[4]['step']='3'
        with self.assertRaisesRegex(ValueError,'step gap'):
            r.shadow(self.write('r09_shadow',self.trace),255,'shadow')

    def test_cross(self):
        config=json.loads((self.path/'pair/plan.json').read_text())['config']
        config['probe']=False
        (self.dest/'plan.json').write_text(json.dumps(dict(config=config,rows=r.schedule(**config))))
        rows = list(r.records(self.path/'pair/runs.csv','r09_runs'))
        for row in rows:
            row['probe']='0'
        r.csv_out(self.dest/'runs.csv','r09_runs',rows)
        self.assertEqual(len(r.paired(self.dest)['results']),2)
        rows[0]['prefix256_sha256']='0'*64
        rows[2]['status']='timeout'
        rows[4]['position']='7'
        rows[6]['probe']='1'
        (self.dest/'runs.csv').unlink()
        r.csv_out(self.dest/'runs.csv','r09_runs',rows)
        v = r.paired(self.dest)
        self.assertFalse(v['results'])
        self.assertIn('timeout',[x['reason'] for x in v['failed']])

    def test_plan_integrity(self):
        p = json.loads((self.path/'pair/plan.json').read_text())
        p['rows'].reverse()
        (self.dest/'plan.json').write_text(json.dumps(p))
        with self.assertRaisesRegex(ValueError,'seeded'):
            r.paired(self.dest)

    def test_unclosed_steps(self):
        for file in ('plan.json','runs.csv'):
            (self.dest/file).write_bytes((self.path/'pair'/file).read_bytes())
        rows=list(r.records(self.path/'pair/steps.csv','r09_steps'))
        rows[0]['itl_ns']='1000'
        r.csv_out(self.dest/'steps.csv','r09_steps',rows[:-1])
        v=r.paired(self.dest)
        self.assertFalse(v['results'])
        self.assertEqual(len(v['failed']),2)

    def test_map_no_execution(self):
        import map09
        f = self.dest/'bridge.py'
        f.write_text('raise RuntimeError()\nclass Bridge:\n    def release(self):\n        dev.synchronize()\n')
        self.assertIn([4,'Bridge.release','synchronize'],map09.scan(f)['hits'])

import csv
import hashlib
import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'tools'))
import demo08
import diagnose as d
import tier_sweep as ts


def write(path, schema, rows):
    with path.open('w', newline='') as f:
        writer = csv.DictWriter(f, d.header(schema))
        writer.writeheader()
        writer.writerows(rows)
    return path


class Diagnostics(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)/'examples'
        demo08.demo(cls.root)
        cls.plan = cls.root/'ablation/plan.csv'
        cls.results = cls.root/'ablation/filled.csv'

    def test_telescoping(self):
        exp = d.experiment(self.plan, self.results, [])
        self.assertEqual(exp['complete'], 4)
        self.assertEqual(sum(p['delta'] for p in exp['points']), exp['total_delta'])
        self.assertEqual(exp['total_delta'], 1750)
        self.assertLess(exp['points'][4]['delta'], 0)

    def test_mirror(self):
        rows = list(d.records(self.plan, 'diag_plan'))
        rows[8]['position'], rows[9]['position'] = rows[9]['position'], rows[8]['position']
        plan = write(self.root/'damaged.csv', 'diag_plan', rows)
        with self.assertRaisesRegex(ValueError, 'mirror'):
            d.experiment(plan, self.results, [])

    def test_failure_excludes_comparison(self):
        for change in [dict(status='timeout'), dict(device='other'), dict(ids_ok='0'),
                       dict(path_ok='0'), dict(itl_count='12'), dict(probe='1')]:
            rows = list(d.records(self.results, 'diag_results'))
            rows[0].update(change)
            path = write(self.root/'bad.csv', 'diag_results', rows)
            exp = d.experiment(self.plan, path, [])
            self.assertEqual((exp['complete'],len(exp['failures']),exp['points']), (3,1,[]))
        rows.append(rows[0])
        with self.assertRaisesRegex(ValueError,'duplicate'):
            d.experiment(self.plan, write(path,'diag_results',rows), [])

    def test_cli_nonzero_missing(self):
        base = self.root/'baseline'
        d.init(SimpleNamespace(out=base,blocks=2,mode='baseline',tokens=256,device='test',case='test',seed=1))
        flags = SimpleNamespace(plan=base/'plan.csv', results=base/'results.csv', flow=None,
                                out=base/'out.json', platform='demo', tail_us=500, sweep=None)
        self.assertEqual(d.report(flags),2)
        self.assertEqual(len(json.loads(flags.out.read_text())['experiment']['failures']),4)

    def test_injection(self):
        for mode in ['worker','gate']:
            folder = self.root/mode
            args = folder/'plan.csv',folder/'filled.csv'
            flow = d.flow_rows(folder/'events.csv')
            p = d.experiment(*args, flow)['points'][-1]
            self.assertEqual(p['signal'],1000)
            self.assertEqual(p['error'],16)
            self.assertEqual((p['entry'],p['wait']), (1000,0) if mode=='worker' else (0,760))
            self.assertFalse(d.experiment(*args,flow[:-1])['points'])
            flow[0]['us'].pop('signal')
            self.assertFalse(d.experiment(*args,flow)['points'])

    def test_spikes(self):
        t = d.tails(d.flow_rows(self.root/'tail.csv'),20000)[0]
        self.assertEqual([x['step'] for x in t['spikes']], [7,8,15])
        self.assertEqual(t['longest'],2)
        self.assertEqual((t['spikes'][0]['reader'], t['spikes'][0]['main']),('prepare','to_entry'))


class Layouts(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.args = SimpleNamespace(seed=17,pct=[0,50,100],policy='bundle',risk=None,out=self.root/'out')
        self.source('train','x')
        self.source('test','y')

    def source(self, name, req, decode=True):
        path = self.root/name
        bounds = self.root/(name+'.csv')
        text = req+' P'+' 0'*16+'\n'
        rows = [dict(trace_id=name,request_id=req,phase='first',step=0,chunk=0,group_id='p',tokens=1)]
        if decode:
            text += req+' D'+' 32'*8+' 64'*8+'\n'
            rows.append(dict(rows[0],phase='decode',step=1,group_id='d'))
        path.write_text(text)
        setattr(self.args,name,path)
        setattr(self.args,name+'_bounds',write(bounds,'boundaries',rows))

    def risk(self):
        self.args.policy = 'deadline'
        digest = hashlib.sha256(ts.TOKEN.pack(*([32]*8+[64]*8))).hexdigest()
        row = dict(trace_id='train',request_id='x',group_id='d',group_digest=digest,exposed_low_us=2)
        self.args.risk = write(self.root/'risk.csv','train_risk',[row])

    def test_policy_permutation(self):
        for policy in ('decode','bundle','deadline'):
            self.args.policy = policy
            if policy=='deadline':
                self.risk()
            self.args.out = self.root/policy
            out = ts.sweep(self.args,pages=4)
            ranks = struct.unpack('<4I',(self.args.out/'page_rank.u32le').read_bytes())
            self.assertEqual(sorted(ranks),list(range(4)))
            self.assertEqual(out['points'][1]['phases']['decode']['zero_io'],1)
            self.assertEqual(out['points'][2]['phases']['decode']['blocks'],2)

    def test_missing_decode(self):
        for name in ('train','test'):
            self.source(name,name,False)
            with self.assertRaisesRegex(ValueError,'Decode'):
                ts.sweep(self.args,pages=4)
            self.source(name,name)

    def test_leak_and_digest(self):
        self.source('test','x')
        with self.assertRaisesRegex(ValueError,'overlap'):
            ts.sweep(self.args,pages=4)
        self.risk()
        self.args.risk.write_text(self.args.risk.read_text().replace('train,x,d,','train,x,d,0'))
        with self.assertRaisesRegex(ValueError,'digest'):
            ts.sweep(self.args,pages=4)

    def test_compare(self):
        a,b = self.root/'a.json',self.root/'b.json'
        out = ts.sweep(self.args,pages=4)
        out['table_bytes'] = d.ROWS*128
        a.write_text(json.dumps(out))
        b.write_text(json.dumps(dict(out,policy='hot')))
        self.assertEqual(len(d.compare([a,b])),2)
        with self.assertRaisesRegex(ValueError,'duplicate'):
            d.compare([a,a])
        b.write_text(json.dumps(dict(out,policy='hot',eval_sha256='other')))
        with self.assertRaisesRegex(ValueError,'different traces'):
            d.compare([a,b])

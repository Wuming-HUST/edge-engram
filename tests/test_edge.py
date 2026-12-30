import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'tools'))
import edge_report as er
import tier_sweep as ts


class EdgeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.plans = [dict(scenario='cold',session=f's{i}',pair='1',candidate='c',
                           order='AB' if i%2 else 'BA',ssd_bytes=8192,cache_bytes=0) for i in range(4)]
        self.obs = [dict({k:v for k,v in row.items() if not k.endswith('bytes')},
                         base_status='ok', test_status='ok', correct='ok',resources='ok',
                         base_peak_bytes=100000,test_peak_bytes=95000,
                         **{f'{s}_{m}':100 for m in er.METRICS for s in ('base','test')})
                    for row in self.plans]

    def file(self, schema, rows):
        path = self.d/(schema+'.csv')
        with path.open('w', newline='') as f:
            w = csv.DictWriter(f,(ROOT/'data'/path.name).read_text().strip().split(','))
            w.writeheader()
            w.writerows(rows)
        return path

    def assess(self):
        return er.assess(self.file('edge_plan',self.plans),
                         self.file('edge_results',self.obs),4,0,1000,17)[0]

    def test_parity(self):
        c = self.assess()
        self.assertEqual((c['state'], c['min_net']), ('within', 5000))
        self.assertEqual(c['scenarios'][0]['metrics']['tps']['ci'], (0,0))

    def test_aggregate_direction(self):
        for row in self.obs:
            row['test_tps'] = 85
        self.assertEqual(self.assess()['state'], 'above')

    def test_missing_or_invalid(self):
        self.obs.pop()
        self.obs[0]['correct'] = 'bad'
        c = self.assess()
        self.assertEqual(c['state'],'incomplete')
        self.assertEqual(c['scenarios'][0]['failures'],dict(invalid=1,missing=1))

    def test_unbalanced(self):
        self.obs[0]['order']=self.plans[0]['order']='AB'
        self.assertEqual(self.assess()['state'],'incomplete')

    def test_wrong_manifest(self):
        self.plans[0]['candidate']='different'
        with self.assertRaises(ValueError):
            self.assess()

    def test_timing(self):
        t = 10**18
        row=dict(run='r',request='q',arm='test',phase='decode',step=1,clock_id='m1',
                 t0_ns=t,pre_ns=t+5000,post_ns=t+5010,data_ns=t+4900)
        def read(ticks=None):
            return er.flow_rows(self.file('edge_flow',[row]),ticks)[0]
        self.assertEqual(read(50)['wait'],.2)
        self.assertIsNone(read()['status'])
        row.update(signal_ns=t+4920,wref_ns=1000,bound_ns=50)
        self.assertEqual(read()['status'],'late')
        self.assertEqual(read()['wait'],.01)
        with self.assertRaises(ValueError):
            read(50)
        row['enqueue_ns']=t+8000
        with self.assertRaises(ValueError):
            read()

    def test_static(self):
        def data(name):
            idx=self.d/name
            idx.write_text(name+' P '+' '.join(['32']*16)+'\n')
            b=self.d/(name+'.csv')
            b.write_text((ROOT/'data/boundaries.csv').read_text()+f't,{name},first,0,0,g,1\n')
            return idx,b
        fit,fb=data('train')
        test,tb=data('held')
        a=SimpleNamespace(train=fit,train_bounds=fb,test=test,test_bounds=tb,
                          pct=[0,75,100],policy='hot',seed=17,out=self.d/'o')
        r=ts.sweep(a,4)
        self.assertEqual([p['phases']['first']['blocks'] for p in r['points']], [0,0,1])
        self.assertEqual(sorted(ts.order([2,2,0,0],17,'control')),[0,1,2,3])
        a.test,a.test_bounds=fit,fb
        with self.assertRaisesRegex(ValueError,'overlap'):
            ts.sweep(a,4)

    def test_different_winners(self):
        items = [dict(arm='a',state='within',min_net=5000,ssd_bytes=8192,cache_bytes=0),
                 dict(arm='b',state='within',min_net=3000,ssd_bytes=16384,cache_bytes=12000),
                 dict(arm='c',state='above',min_net=20000,ssd_bytes=20480,cache_bytes=0)]
        outcome = er.selection(items)
        self.assertEqual(outcome['max_offload']['arm'], 'b')
        self.assertEqual(outcome['max_min_net']['arm'], 'a')
        self.assertIsNone(er.selection(items[2:])['max_offload'])

    def test_schedule(self):
        import edge_plan
        sweep = self.d/'sweep.json'
        sweep.write_text(json.dumps(dict(schema='edge-tier-1',table_bytes=er.TABLE,policy='hot',
                                         points=[dict(ssd_bytes=0),dict(ssd_bytes=er.TABLE)])))
        entries = self.file('edge_sessions',[dict(scenario='hot',session=x) for x in ('a','b','c')])
        args = SimpleNamespace(sweep=sweep, sessions=entries, repeats=3, cache_mb=128,
                               seed=10, pct=[0,100], out=self.d/'screen.csv')
        edge_plan.generate(args)
        matrix = er.keyed(args.out, 'edge_plan')
        self.assertEqual(len(matrix), 18)
        for arm in ('DDR','hot100-C128'):
            cnt = sum(x['order']=='BA' for x in matrix.values() if x['candidate']==arm)
            self.assertIn(cnt, (4,5))
        args.out = self.d/'mib.csv'
        args.cache_mib, args.cache_mb, args.strategy = [0,16,32], 0, 'row'
        edge_plan.generate(args)
        matrix = er.keyed(args.out,'edge_plan')
        self.assertEqual(len(matrix),36)
        self.assertEqual({int(x['cache_bytes']) for x in matrix.values()},{0,16<<20,32<<20})

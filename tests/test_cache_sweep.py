import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from cache_sweep import Cache
from edge_report import TABLE, selection


class CacheTests(unittest.TestCase):
    def test_snapshot_and_page(self):
        row = tuple(range(16))
        for policy, expected in [('row',1),('page',0),('decode',1)]:
            c = Cache(policy,'code',4096,[])
            self.assertEqual(c.observe('first',[row,row]),1)
            self.assertEqual(c.stats['first']['misses'][16],2)
            self.assertEqual(c.observe('decode',[tuple(range(16,32))]),expected)
            self.assertEqual(c.observe('decode',[row]),int(policy=='decode'))
            self.assertEqual(c.observe('decode',[row]),0)

    def test_layout_hot_and_eviction(self):
        for layout,pages in [('code',1),('packed',2)]:
            c = Cache('row',layout,0,[])
            self.assertEqual(c.observe('first',[tuple(range(16,32))]),pages)
        c = Cache('hybrid','code',256,[3,4])
        c.observe('first',[(2,4,2,3)*4])
        self.assertEqual(list(c.lru),[2])
        self.assertEqual(c.observe('decode',[(2,3)*8]),0)
        self.assertEqual(c.hot,{3})

    def test_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            for name in ('train','eval'):
                (p/name).write_text(''.join(f'{name} {phase}'+(' 8'*16)+'\n' for phase in 'PD'))
                (p/(name+'.csv')).write_text((ROOT/'data/boundaries.csv').read_text()+
                    f't,{name},first,0,0,g,1\nt,{name},decode,1,1,d,1\n')
            cmd = [sys.executable,'-B',ROOT/'tools/cache_sweep.py',p/'eval',p/'eval.csv',
                   p/'out','--mib','1','--policies','hybrid','--train',p/'train',p/'train.csv']
            subprocess.run(cmd,check=True)
            rows = json.loads((p/'out/cache.json').read_text())['rows']
            self.assertEqual([r['p99_pages'] for r in rows],[1,1,0,0])
            with (p/'out/groups.csv').open() as f:
                self.assertEqual(len(list(csv.DictReader(f))),4)
            cmd[5] = p/'bad'
            cmd[-2:] = [p/'eval',p/'eval.csv']
            result = subprocess.run(cmd,capture_output=True)
            self.assertNotEqual(result.returncode,0)
            self.assertIn(b'training request',result.stderr)
            self.assertFalse((p/'bad/cache.json').exists())

    def test_smallest(self):
        def arm(size,cache,net,state='within'):
            return dict(arm=str(cache),state=state,min_net=net,ssd_bytes=size,cache_bytes=cache)
        rows = [arm(TABLE-4096,0,40),arm(TABLE,0,0),arm(TABLE,1,5,'incomplete')]
        self.assertIsNone(selection(rows)['min_full_cache'])
        rows.extend([arm(TABLE,16,10),arm(TABLE,32,20)])
        self.assertEqual(selection(rows)['min_full_cache']['cache_bytes'],16)

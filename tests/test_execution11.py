import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'tools'))
import cpu11
import window11


class Run11(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.d = Path(d.name)
        self.sys = self.d/'sys'
        self.sys.mkdir()
        (self.sys/'online').write_text('0-3,8-11')
        for c in range(4):
            for i in [c,c+8]:
                t = self.sys/f'cpu{i}'/'topology'
                t.mkdir(parents=True)
                (t/'thread_siblings_list').write_text(f'{c},{c+8}')
        self.layout = cpu11.plan({0,1,8,9},2,2,self.sys)

    def test_topology(self):
        self.assertEqual(self.layout['mask'],'0,8,1,9')
        self.assertEqual(cpu11.plan({1,8,9},2,1,self.sys)['mask'],'1,8')
        for pool in ({0,1,8},{0,1,8,12}):
            with self.assertRaises(ValueError):
                cpu11.plan(pool,2,2,self.sys)
        with self.assertRaises(ValueError):
            cpu11.plan({0},9,1,self.sys)

    def test_snapshot(self):
        cg = self.d/'cg'
        cg.mkdir()
        (cg/'cgroup.procs').touch()
        (cg/'cpu.max').write_text('max 100000')
        eff = cg/'cpuset.cpus.effective'
        eff.write_text('0-1,8-9')
        (cg/'cpu.stat').write_text('usage_usec 5000')
        a = cpu11.snapshot(cg,self.layout,self.sys)
        b = dict(a,ns=a['ns']+10000000,stat={'usage_usec':20000})
        r = cpu11.report(a,b)
        self.assertEqual(r['logical_cpu_equiv'],1.5)
        self.assertIsNone(r['observed_slices'])
        running = [dict(tid=12,cpu=8,start_ns=a['ns'],end_ns=b['ns'])]
        self.assertTrue(cpu11.report(a,b,running)['observed_slices']['accounting_alert'])
        with self.assertRaises(ValueError):
            cpu11.report(a,dict(b,inode=0))
        eff.write_text('0-3,8-9')
        with self.assertRaises(ValueError):
            cpu11.snapshot(cg,self.layout,self.sys)

    def test_smt_and_migration(self):
        def calc(*rows):
            keys = ['tid','cpu','start_ns','end_ns']
            return cpu11.occupancy([dict(zip(keys,row)) for row in rows],self.layout,10,110)
        r = calc((1,0,0,70),(2,8,10,60),(1,1,70,130),(3,9,50,70))
        self.assertEqual(r['peak_physical'],2)
        self.assertEqual(r['peak_logical'],3)
        self.assertEqual(r['avg_physical'],1.2)
        self.assertEqual(r['logical_ns'],170)
        self.assertEqual(r['saturated_fraction'],.2)
        self.assertEqual(r['any_smt_overlap_fraction'],.5)
        r = calc((1,0,10,20),(1,1,20,30))
        self.assertEqual((r['touched_physical'],r['peak_physical'],r['avg_physical']),(2,1,.2))
        for row in [(2,0,12,15),(1,8,11,40),(3,3,20,90)]:
            with self.assertRaises(ValueError):
                calc((1,0,10,50),row)

    def analyze(self, changes):
        p = self.d/'w.csv'
        with p.open('w',newline='') as f:
            writer = csv.DictWriter(f,(ROOT/'data/r11_window.csv').read_text().strip().split(','))
            writer.writeheader()
            for i,patch in enumerate(changes):
                ref = 10000+i*1000
                base = 100+i*1000
                row = dict(step=i,token_index=i,forward_index=i+1,status='ok',verified=1,
                           ref_id='r',run_id='t',ref_t0=ref,ref_entry=ref+10,ref_pre=ref+50,
                           ref_post=ref+52,ref_end=ref+100,t0=base,entry=base+20,pre=base+60,
                           post=base+75,end=base+130,release_lo=base+40,release_hi=base+45,error=5)
                writer.writerow(dict(row,**patch))
        return window11.analyze(p,len(changes))

    def test_paired_bounds(self):
        x = self.analyze([{},dict(release_lo=1160,release_hi=1165),dict(error=10),
                          dict(error=''),dict(status='timeout')])
        self.assertEqual([r['state'] for r in x['rows']],['on_time','late','uncertain','unknown','failed'])
        self.assertEqual(x['steady']['late_or_failed_bounds'],[.5,1])
        self.assertEqual(x['rows'][0]['delta_entry'],10)
        self.assertEqual(x['rows'][0]['delta_wait'],13)
        self.assertEqual(x['rows'][0]['delta_end'],30)
        self.assertEqual(x['rows'][0]['slack_min'],0)

    def test_bad_pairs(self):
        for patch in (dict(step=3),dict(forward_index=1),dict(run_id='r'),dict(release_lo=1300),
                      dict(error=-1),dict(pre=1000)):
            with self.assertRaises(ValueError):
                self.analyze([{},patch])

    def test_decode_and_kib(self):
        trace, bounds = self.d/'trace', self.d/'bounds'
        trace.write_text(('s D'+' 9'*16+'\n')*2)
        h = (ROOT/'data/boundaries.csv').read_text()
        bounds.write_text(h+'t,s,decode,0,0,a,1\nt,s,decode,1,0,b,1\n')
        cmd = [sys.executable,'-B',ROOT/'tools/cache_sweep.py',trace,bounds,self.d/'sweep',
               '--kib','64','--policies','decode','--decode-only']
        subprocess.run(cmd,check=True)
        data = json.loads((self.d/'sweep/cache.json').read_text())
        self.assertTrue(data['decode_only'])
        self.assertEqual([(r['phase'],r['budget'],r['pages']) for r in data['rows']],
                         [('transition',0,1),('decode',0,1),('transition',65536,1),('decode',65536,0)])
        for i,phase in enumerate(('first,0','decode,1')):
            bounds.write_text(h+'t,s,'+phase+',0,a,1\nt,s,decode,2,0,b,1\n')
            cmd[5] = self.d/str(i)
            self.assertNotEqual(subprocess.run(cmd,capture_output=True).returncode,0)

    def test_kib_schedule(self):
        sweep, sessions, out = self.d/'sweep', self.d/'sessions', self.d/'plan'
        sweep.write_text(json.dumps(dict(schema='edge-tier-1',table_bytes=160003584*128,
                                         points=[dict(ssd_bytes=160003584*128)],policy='hot')))
        sessions.write_text('scenario,session\nx,a\nx,b\n')
        subprocess.run([sys.executable,'-B',ROOT/'tools/edge_plan.py',sweep,sessions,out,
                        '--cache-kib','64','--pct','100'],check=True)
        with out.open() as f:
            r = next(csv.DictReader(f))
        self.assertEqual(r['cache_bytes'],'65536')
        self.assertIn('64KiB',r['candidate'])

    def test_switch_export(self):
        from sched11 import convert
        lines = ['[008] 0.000000004: sched:sched_switch: a:0 [120] S ==> b:22 [120]',
                 '[008] 0.000000012: sched:sched_switch: prev_comm=b prev_pid=22 prev_prio=120 prev_state=S ==> next_comm=x next_pid=0 next_prio=120',
                 '[008] 0.000000031: sched:sched_switch: a:0 [120] R+ ==> c:21 [120]']
        self.assertEqual(convert(lines,{8},{22},5,30),[dict(cpu=8,tid=22,start_ns=5,end_ns=12)])
        for bad in (lines[1:],lines[:2],lines[::2],lines+['LOST 1']):
            with self.assertRaises(ValueError):
                convert(bad,{8},{22},5,30)

"""CLI acceptance checks, including rank-specific deadlines and legacy workbench."""
import csv
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(name, *args):
    return subprocess.run([sys.executable, '-B', ROOT/'tools'/f'{name}.py', *args],
                          text=True, capture_output=True)


def read(path):
    return list(csv.DictReader(io.StringIO(path.read_text())))


class StageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.d = Path(temp.name)
        self.trace = self.d / 'trace'
        self.trace.write_text(('r P ' + ' '.join(str(i*32) for i in range(16)) + '\n')*2)
        self.b = self.table('boundaries', ['t,r,first,0,0,g,2'])
        self.plan = self.d/'plan.csv'
        p = self.group()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.plan.write_text(p.stdout)
        self.digest = read(self.plan)[0]['group_digest']

    def table(self, name, lines):
        path = self.d/(name + '.csv')
        path.write_text((ROOT/'data'/path.name).read_text() +
                        ''.join(x + '\n' for x in lines))
        return path

    def group(self, *args):
        return run('ple_groups', self.trace, self.b, '--cache-mb', '1', *args)

    def test_snapshot_vs_token(self):
        g = read(self.plan)[0]
        self.assertEqual([g[k] for k in ['unique_blocks','miss_rows','first_rows','full_tokens']],
                         ['16','32','16','0'])
        r = self.group('--split', '1')
        rows = list(csv.DictReader(io.StringIO(r.stdout)))
        self.assertEqual([x['full_tokens'] for x in rows], ['0','1'])
        self.assertEqual(json.loads(r.stderr)['unique_blocks'], 16)
        self.assertEqual(self.group('--actual', self.plan).returncode, 0)
        self.assertIn('first mismatch', self.group('--split','1','--actual',self.plan).stderr)

    def test_unplanned_and_reordered(self):
        s = self.trace.read_text()
        self.trace.write_text(s.replace('0 32 ', '32 0 ', 1))
        self.assertIn('group_digest', self.group('--actual',self.plan).stderr)
        self.trace.write_text(s*2)
        self.assertNotEqual(self.group().returncode,0)

    def inputs(self):
        # W: 100,200. R: 90,205. True worst rank excess is 5, not 105 us.
        keys = [f't,r,g,{self.digest},{r},' for r in ('0','1')]
        t = 10**18
        anchors = self.table('anchors', [
            keys[i] + f'a,pre_wait,{t},{t+1000},{t+w},{t},1000'
            for i,w in enumerate((100000,200000))])
        events = self.table('events', [
            keys[i] + f'b,ok,replay,0,1000,2000,3000,{v},5000,0,0,0,0'
            for i,v in enumerate((90000,205000))])
        return anchors, events

    def measure(self, a, e, name='out'):
        return run('measure_window',self.plan,a,self.d/name,
                   '--scenario','cold','--arm','S3','--events',e)

    def test_round_trip(self):
        a,e = self.inputs()
        p = self.measure(a,e)
        self.assertEqual(p.returncode,0,p.stderr)
        out = self.d/'out'
        r = read(out/'exposure.csv')[0]
        self.assertEqual([r['decision'],r['exposed_us'],r['exposed_high_us']],
                         ['uncertain','5.0','11.0'])
        self.assertEqual(read(out/'summary.csv')[0]['e_p99_us'],'')
        j = run('join_windows',out/'windows.csv',out/'ready.csv')
        self.assertEqual(j.returncode,0,j.stderr)
        self.assertEqual(len(list(csv.DictReader(io.StringIO(j.stdout)))),2)

    def test_missing_rank_or_wrong_digest(self):
        a,e = self.inputs()
        e.write_text('\n'.join(e.read_text().splitlines()[:2])+'\n')
        self.assertEqual(self.measure(a,e).returncode,2)
        self.assertEqual(read(self.d/'out/summary.csv')[0]['failed'],'1')
        a.write_text(a.read_text().replace(self.digest,'wrong'))
        self.assertIn('unexpected group',self.measure(a,e,'next').stderr)

    def test_blocked_reference(self):
        a,e = self.inputs()
        a.write_text(a.read_text().replace('1000000000000000000,1000\n',
                                           '1000000000001000000,1000\n'))
        self.assertIn('blocked reference',self.measure(a,e).stderr)

    def test_paired(self):
        lines = ['short,tpot,latency,A1,A4,s1,1,AB,ok,ok,100,102',
                 'short,tpot,latency,A1,A4,s2,1,BA,ok,ok,100,102']
        args = ['--margin-pct','5','--min-sessions','2']
        p = run('paired_effect',self.table('pairs',lines),*args)
        self.assertEqual(json.loads(p.stdout)['screening'],'within_margin')
        p = run('paired_effect',self.table('pairs',lines),*args[:-1],'10')
        self.assertEqual(json.loads(p.stdout)['screening'],'descriptive_only')
        lines[1] = lines[1].replace(',ok,ok,',',ok,timeout,')
        self.assertEqual(run('paired_effect',self.table('pairs',lines),*args).returncode,2)


if __name__ == '__main__':
    unittest.main()

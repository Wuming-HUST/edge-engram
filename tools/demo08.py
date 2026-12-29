"""Generate synthetic inputs, run the public CLI, and leave importable demo reports."""
import csv
import sys
import subprocess
from pathlib import Path

from ple_groups import header, records

TOOL = Path(__file__).with_name('diagnose.py')


def cli(*args):
    subprocess.run([sys.executable, '-B', TOOL, *args], check=True)


def demo(root):
    root.mkdir(parents=True, exist_ok=False)
    for mode in ('ablation','worker','gate'):
        path = root/mode
        cli('init',path,'--mode',mode,'--device','fake','--case','demo','--tokens','12')
        data = list(records(path/'results.csv','diag_results'))
        with (path/'events.csv').open('x',newline='') as fp:
            w = csv.DictWriter(fp,header('edge_flow'),lineterminator='\n')
            w.writeheader()
            for r in data:
                inject = mode!='ablation'
                delay = int(r['delay_us'])*1000
                if inject:
                    itl = 10000000 + (delay if mode=='worker' else max(0,delay-240000))
                    for step in range(1,11):
                        start = 10**16+step*100000000
                        late = delay if mode=='worker' else 0
                        signal = 400000+delay
                        pre = 640000+late
                        post = max(pre,signal)+5000
                        w.writerow(dict(run=r['run'],request='prompt',arm=mode,phase='decode',step=step,
                                        clock_id='demo',t0_ns=start,entry_ns=start+300000+late,
                                        pre_ns=start+pre,post_ns=start+post,end_ns=start+post+5000000,
                                        data_ns=start+370000+late,signal_ns=start+signal))
                else:
                    itl = 10000000+[0,120000,880000,950000,900000,920000,1650000,1750000][int(r['arm'][1])]
                r.update(status='ok',ids_ok=1,path_ok=1,probe=int(inject),output_tokens=12,
                         itl_count=11,itl_sum_ns=11*itl,signal_error_ns=8000 if inject else '')
        with (path/'filled.csv').open('x',newline='') as f:
            w = csv.DictWriter(f,header('diag_results'),lineterminator='\n')
            w.writeheader()
            w.writerows(data)
        cli('report',root/(mode+'.json'),'--platform','demo','--plan',path/'plan.csv',
            '--results',path/'filled.csv',*(['--flow',path/'events.csv'] if inject else []))
    with (root/'tail.csv').open('x',newline='') as f:
        w = csv.DictWriter(f,header('edge_flow'),lineterminator='\n')
        w.writeheader()
        for step in range(1,20):
            v = 24000000 if step in (7,8,15) else 0
            w.writerow(dict(run='demo',request='tail',arm='D7',phase='decode',step=step,clock_id='demo',
                            t0_ns=0,entry_ns=v+200000,pre_ns=v+500000,post_ns=v+510000,
                            host_ns=100000,enqueue_ns=v+120000,begin_ns=v+140000,staged_ns=v+180000))
    cli('report',root/'tail.json','--flow',root/'tail.csv','--platform','demo')


if __name__ == '__main__':
    demo(Path(sys.argv[1]))

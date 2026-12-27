import tempfile,sys
from pathlib import Path
sys.path.insert(0,'tools')
from prepare import prepare
from core_limit import configure
class Mock:
    def current_device(self):return 0
    def set_device_limit(self,d,cube_num,vector_num):self.pair=[cube_num,vector_num]
    def get_device_limit(self,d):return getattr(self,'pair',[24,48])
for mode in ('full','limited'):
    r=configure(mode,backend=Mock())
    assert r['expected']==r['readback'] and not r['kernel_verified']
with tempfile.TemporaryDirectory() as d:
    f=Path(d)/'tasks.csv'
    f.write_text('s,d,Name\n0,3,A\n2,3,B\n7,1,C\n')
    row=dict(start_ns='1000',end_ns='4500',run='r',rank='0',kernel_scope='device')
    data=prepare([row],[('r','0',f)],'s','d')
    assert data[0]['covered_us']==3.5
print('interval union OK')
from traffic import integrate
r=dict(run='a',rank='0',stage='gdn',trial='1',start_ns=0,end_ns=1000000,read_Bps=2000000,
       write_Bps=500000,idle_read_Bps=100000,idle_write_Bps=0,repeats=10)
assert list(integrate([r]))[0][-2:]==(190,50)
try:list(integrate([r,r]))
except ValueError:pass
else:raise AssertionError('double count')
print('HBM integral OK')

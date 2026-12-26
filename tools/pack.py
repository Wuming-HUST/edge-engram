"""Extract code rows in numeric shard order. No scale conversion."""
import json,struct,sys
from pathlib import Path
root=Path(sys.argv[1])
parts={}
for f in sorted(root.glob('quant_model_weights-*.safetensors')):
    with f.open('rb') as src:
        n=struct.unpack('<Q',src.read(8))[0]
        assert 0<n<10**8
        h=json.loads(src.read(n))
        for k,t in h.items():
            if '.layers.1.ple.ple_embedding.ngram_embedding.shard_' in k and k.endswith('.weight'):
                idx=int(k.split('shard_')[-1].split('.')[0])
                assert idx not in parts and t['dtype']=='I8' and t['shape']==[1250028,128]
                start,end=t['data_offsets']
                assert end-start==1250028*128
                parts[idx]=(f,8+n+start,end-start)
assert sorted(parts)==list(range(128))
with open(sys.argv[2],'xb') as out:
    for i in range(128):
        f,pos,left=parts[i]
        with f.open('rb') as src:
            src.seek(pos)
            while left:
                block=src.read(min(8<<20,left))
                if not block:raise EOFError(f)
                out.write(block)
                left-=len(block)
    assert out.tell()==20480458752

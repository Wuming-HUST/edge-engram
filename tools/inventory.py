"""Summarize ModelScope file list and bounded safetensors headers from a local directory."""
from pathlib import Path
import json, hashlib, sys, collections, math
folder=Path(sys.argv[1])
items=json.loads((folder/'files').read_text())['Data']['Files']
counts=collections.Counter()
files=[]
seen=set()
for i in items:
    name=i['Name']
    if not name.endswith('.safetensors'): continue
    path=folder/(name+'.json')
    h=json.loads(path.read_text())
    end=0
    for key,t in sorted(h.items(),key=lambda kv:kv[1]['data_offsets']):
        assert key not in seen
        seen.add(key)
        start,stop=t['data_offsets']
        assert start==end
        end=stop
        n=stop-start
        counts['payload']+=n
        if '.ngram_embedding.' in key:
            assert '.layers.1.' in key
            field=key.split('.')[-1]
            dtype,width,sz={'weight':('I8',128,1),'scale':('F32',4,4)}[field]
            assert t['dtype']==dtype and t['shape']==[1250028,width] and n==1250028*width*sz
            counts[field]+=n
            counts[field+'_parts']+=1
        if key.startswith('model.language_model.layers.0.'):
            counts['l0_'+('experts' if '.experts.' in key else key.split('.')[4])]+=n
    files.append(dict(name=name,revision=i['Revision'],listed_sha256=i['Sha256'],size=i['Size'],header_bytes=i['Size']-end,tensors=len(h)))
assert len(files)==14 and counts['weight_parts']==counts['scale_parts']==128
counts['non_table']=counts['payload']-counts['weight']-counts['scale']
counts['l0_selected_once']=sum(v for k,v in counts.items() if k.startswith('l0_'))-counts['l0_experts']*248//256
print(json.dumps(dict(repo='Eco-Tech/Qwen4-35B-A3B-w4a8c8',source='https://modelscope.cn/api/v1/models/Eco-Tech/Qwen4-35B-A3B-w4a8c8/repo/files?Recursive=true&Revision=master',tensors=len(seen),bytes_and_counts=counts,files=files),indent=2))

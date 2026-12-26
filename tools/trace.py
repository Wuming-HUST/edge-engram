"""Encode public prompts, or use JSONL with prompt_ids and generated_ids from the serving engine."""
import argparse, gzip, json, struct, hashlib
from pathlib import Path

p=argparse.ArgumentParser()
p.add_argument('source',choices=['gsm','he','ids'])
p.add_argument('file',type=Path)
p.add_argument('out',type=Path)
p.add_argument('--assets',type=Path,default=Path('.'))
a=p.parse_args()
def asset(name,sha):
    path=a.assets/name
    assert hashlib.sha256(path.read_bytes()).hexdigest()==sha
    return path
z=struct.unpack('<35q',asset('params','30e297278d41eea21176007a145341867bce6a3aa41087e2eaeef905a58d406b').read_bytes())
if a.source!='ids':
    from tokenizers import Tokenizer
    tok=Tokenizer.from_file(str(asset('tokenizer.json','acfb8b5f1aefe5b6705cb33f4bd82e0525efcd6c26658f26a15397696983262e')))
def rows(seq):
    eos=248044
    prev=prev2=eos
    for t in seq:
        u=t*z[0]^prev*z[1]
        v=u^prev2*z[2]
        yield [z[3+i]+(u if i<8 else v)%z[19+i] for i in range(16)]
        prev,prev2=(eos,eos) if t==eos else (t,prev)
with (gzip.open if a.file.suffix=='.gz' else open)(a.file,'rt') as f,a.out.open('w') as out:
    for n,line in enumerate(f):
        x=json.loads(line)
        if a.source=='ids':
            ids=x['prompt_ids']
            gen=x.get('generated_ids',[])[:-1] # last sampled token is not forwarded
        else:
            ids=tok.encode(x['prompt' if a.source=='he' else 'question'],add_special_tokens=False).ids
            gen=[]
        for j,r in enumerate(rows(ids+gen)):
            print(n,'P' if j<len(ids) else 'D',*r,file=out)

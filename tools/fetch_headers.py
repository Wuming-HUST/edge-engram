import json,subprocess,concurrent.futures,pathlib
def fetch(i):
 n=i['Name']
 if not n.endswith('safetensors'):return
 def get(s):
  return subprocess.check_output(['curl','-fsSL','--retry','1','--max-time','45','--max-filesize',str(s),'-r','0-'+str(s-1),'https://modelscope.cn/models/Eco-Tech/Qwen4-35B-A3B-w4a8c8/resolve/master/'+n])
 b=get(1024)
 size=int.from_bytes(b[:8],'little')+8
 assert 8<size<10000000
 b=get(size)
 h=json.loads(b[8:size]);h.pop('__metadata__',None)
 assert max(x['data_offsets'][1] for x in h.values())+size==i['Size']
 pathlib.Path(n+'.json').write_text(json.dumps(h)); print(n,size,flush=True)
with concurrent.futures.ThreadPoolExecutor(5) as p:list(p.map(fetch,json.load(open('files'))['Data']['Files']))

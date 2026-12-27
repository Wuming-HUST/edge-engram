const fs=require('fs'),path=require('path'),M=require('../workbench/model.js')
const read=p=>fs.readFileSync(p,'utf8')
if(process.argv[2]==='--join'){
 console.log(JSON.stringify(M.joinStats(M.parseCSV(read(process.argv[3]))),null,2))
}else if(process.argv[2]==='--build'){
 const demo=[]
 for(const mode of ['full','limited']){
 let t=0,b=0
 // Illustrative timings only. No target hardware values.
 const rows=[
 ['input','',5,0,0],['embed','input',7,1,0],['gdn','embed',25,6,420],
 ['state','gdn',12,2,20],['hc','state',8,1,10],['moe','hc',33,8,520],
 ['hash','input',6,0,0],['cache','hash',7,0,0],['io','cache',83,0,0],
 ['ready','io',11,0,0],['ple','moe|ready',14,2,50],['rest','ple',810,120,9000],['head','rest',31,3,125]]
 for(const [stage,pre,d,mb,ops] of rows){
 const side=['hash','cache','io','ready'].includes(stage);
 if(stage==='ple')t=Math.max(t,b)
 const a=side?b:t
 const wall=d*(mode==='limited'&&ops?2:1)
 if(stage==='input')b=wall
 if(side)b+=wall;else t+=wall
 const rw=mb*1e6
 demo.push({run:'demo',request:'sample',phase:'decode',step:1,rank:0,chunk:0,stage,stream:side?'side':'main',start_ns:a*1000,end_ns:(a+wall)*1000,read_B:rw*.8,write_B:rw*.2,counter_domain:'synthetic',source:'synthetic',ddr_read_B:rw*.8,ddr_write_B:rw*.2,hbm_read_B:0,hbm_write_B:0,link_B:0,compute_us:ops?wall*.7:0,predecessors:pre,mode,kind:stage,ops:ops*1e6,unit:ops?(['state','hc'].includes(stage)?'VEC':'INT8'):'',fixed_us:ops?0:wall})
 }}
 const csv=[M.fields.join(','),...demo.map(r=>M.fields.map(k=>r[k]??'').join(','))].join('\n')+'\n'
 fs.writeFileSync('data/example.csv',csv)
 fs.writeFileSync('data/stages.csv',M.fields.join(',')+'\n')
 fs.writeFileSync('workbench.html',read('workbench/page.html').replace('/*MODEL*/',()=>read('workbench/model.js')+'\nconst sample='+JSON.stringify(csv)+';'))
}else{
 const [file,config]=process.argv.slice(2)
 if(!file)throw Error('node tools/calculate.js stages.csv [local.json]')
 const p=config?JSON.parse(read(config)):{}
 const gs=M.groups(file.endsWith('.json')?JSON.parse(read(file)):M.parseCSV(read(file)))
 const data=gs.map(g=>({key:g.key,...M.solve(g,p)}))
 console.log(JSON.stringify(data,null,2))
}

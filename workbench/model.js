'use strict';
// Stage metadata: label, data, execution, first diagnostic.
const stages={
 input:['调度与 ID 就绪','采样 ID、位置、历史两枚 ID、批映射','CPU / NPU · 同步','分别记设备就绪与 Host 可见。排查 D2H、整图同步与调度空洞。'],
 embed:['词嵌入','token ID → 2048 维向量','Gather · 内存','检查取行、布局变换和实际读放大。'],
 gdn:['首层 GDN 投影','hidden → Q/K/V、门控与衰减','Cube · GEMM','看矩阵形状、量化、实际 MAC 数及权重重用。'],
 state:['卷积与递归更新','因果卷积历史、DeltaNet 状态、投影输出','Vector / Cube','分开统计状态读写和投影；短序列留意 kernel 间隙。'],
 hc:['超连接与路由','多路残差、归一化、256 个专家分数','Vector · TopK','看小算子启动、分流和有效专家数。'],
 moe:['首层 MoE','每 token 8 个路由专家 + 1 个共享专家','Cube · 分组 GEMM','按实际激活专家与分组形状统计，核对反量化和 TP 通信。'],
 hash:['N-gram 寻址','当前与历史 ID、乘数、各头词表和偏移 → 16 行','CPU · 整数运算','看 cycles/行和 IPC。分离哈希与取模，核对 EOS 后再试批量向量化。'],
 cache:['缓存探测与合并','行号、索引、命中位图、块地址','CPU · 随机访问','看 L1D / LLC refill、dTLB、分支 MPKI。对比紧凑索引、预取与 SMT 同核争用。'],
 io:['提交与最后块返回','缺失块、提交队列、DMA 缓冲','SSD / CPU · 队列','区分提交前排队和设备时间。分桶看 0、8、16 个缺失块，核对 IRQ 亲和性。'],
 ready:['回填与行槽就绪','INT8 行、FP32 scale、次序、传输事件','CPU / DMA / NPU','检查 NUMA、写分配、重复拷贝与跨流同步。以消费者可读为完成。'],
 ple:['第 2 层 PLE 融合','取行、反量化、K/V 投影与首层 hidden','Cube / Vector','核对 ready 与 need 的表示。等待不要并入融合耗时。'],
 qsa:['稀疏注意力','Q/K/V 投影、压缩索引、选中 KV block 与输出门控','Cube / Vector / KV','按上下文统计索引与 K/V 实际流量，不用索引预算替代 KV 容量。'],
 comm:['通信与跨池传输','分片输出、同步事件与发送缓冲','HCCL / DMA','将 TP 特有传输与目标端仍存在的搬运分开。'],
 rest:['第 2–40 层主干','余下 29 层 GDN、10 层 QSA 和逐层 MoE','Cube / Vector / KV','逐层展开 QSA 索引、KV 访问、GDN 状态与专家，查长尾层。'],
 head:['输出头与采样','归一化、logits、下个 ID','Cube / Vector / CPU','查全词表读、采样和同步。MTP 单列候选、接受率与废读。']
};
const fields='run,request,phase,step,rank,chunk,stage,stream,start_ns,end_ns,read_B,write_B,counter_domain,source,ddr_read_B,ddr_write_B,hbm_read_B,hbm_write_B,link_B,compute_us,predecessors,mode,kind,ops,unit,fixed_us,kernel_scope,covered_us,top_kernels'.split(',');
function val(v){
 if(v==null||String(v).trim()==='')return null;
 const x=Number(v);if(!Number.isFinite(x)||x<0)throw Error('非法数值 '+v);return x
}
const add=(a,b)=>a===null||b===null?null:a+b;
function parseCSV(s){
 const data=[];let line=[],buf='',q=false;
 s=s.replace(/^\uFEFF/,'')+'\n';
 for(let i=0;i<s.length;i++){
 const c=s[i];if(c==='"'){if(q&&s[i+1]==='"'){buf+='"';i++}else q=!q}
 else if(!q&&(c===','||c==='\n')){line.push(buf.trim());buf='';if(c==='\n'){if(line.some(Boolean))data.push(line);line=[]}}
 else buf+=c}
 if(q||!data.length)throw Error('空文件或 CSV 引号错误');
 const h=data.shift();if(new Set(h).size!==h.length)throw Error('重复列名');
 return data.map(r=>{if(r.length!==h.length)throw Error('列数不匹配');return Object.fromEntries(h.map((k,i)=>[k,r[i]]))})
}
function groups(rows){
 if(!Array.isArray(rows)||!rows.length)throw Error('没有记录');
 const m=new Map();
 for(const r of rows){
 for(const k of ['run','rank','phase','step','request','chunk','stage','start_ns','end_ns'])if(r[k]==null||String(r[k]).trim()==='')throw Error('缺少 '+k);
 if(!/^[a-zA-Z0-9_.-]+$/.test(r.stage))throw Error('stage 使用英文 ID');
 if(!['full','limited'].includes(r.mode))throw Error('mode 应为 full 或 limited');
 const id=[r.request,r.phase,r.step,r.rank,r.chunk].join(' / ');
 const k=[r.run,r.mode,id].join(' · ');
 if(!m.has(k))m.set(k,{id,key:k,mode:r.mode,rows:[]});
 m.get(k).rows.push(r)}
 return [...m.values()]
}
function stamp(v){
 if(typeof v==='number'&&!Number.isSafeInteger(v)||!/^\d+$/.test(String(v)))throw Error('时间戳应为整数 ns 字符串');
 return BigInt(v)
}
function solve(g,p={}){
 const raw=new Map(),done=new Map(),active=new Set();
 let base=stamp(g.rows[0].start_ns);
 for(const r of g.rows){
 if(raw.has(r.stage))throw Error('阶段重复 '+r.stage);
 raw.set(r.stage,r);if(stamp(r.start_ns)<base)base=stamp(r.start_ns)}
 const speed=(bytes,bw)=>bytes===0?0:bytes===null||!bw?null:bytes/(1000*bw);
 function visit(k){
 if(done.has(k))return done.get(k);
 if(active.has(k)||!raw.has(k))throw Error('依赖环或不存在的阶段 '+k);
 active.add(k);const r=raw.get(k);
 const pred=String(r.predecessors||'').split('|').filter(Boolean).map(visit);
 const start=Number(stamp(r.start_ns)-base)/1000;
 const wall=Number(stamp(r.end_ns)-stamp(r.start_ns))/1000;if(wall<0)throw Error('负耗时');
 const read=val(r.read_B),write=val(r.write_B),total=add(read,write),ops=val(r.ops);
 const demand={};
 for(const [n,b] of [['DDR','ddr'],['HBM','hbm']]){
 const bytes=add(val(r[b+'_read_B']),val(r[b+'_write_B']));
 demand[n]=speed(bytes,val(p[b])*(val(p[b+'Eta'])??1))}
 demand.Link=speed(val(r.link_B),val(p.link));
 const rate=val(p[r.unit==='INT8'?'int8':r.unit==='VEC'?'vec':r.unit==='BF16'?'bf16':'none']);
 demand.Compute=ops!==null&&ops>0&&rate?ops/(rate*1e6):val(r.compute_us);
 const fixed=k==='io'&&val(p.io)!==null?val(p.io):val(r.fixed_us);
 const complete=fixed!==null&&!Object.values(demand).includes(null);
 const max=Math.max(...Object.values(demand));
 const dur=complete?fixed+(p.serial?Object.values(demand).reduce((a,b)=>a+b,0):max):null;
 const begin=pred.some(t=>t.end===null)?null:Math.max(0,...pred.map(t=>t.end));
 const end=add(begin,dur);
 let bound=!complete?'缺参数':fixed>max?'固定项':max===0?'—':Object.keys(demand).find(n=>demand[n]===max);
 const x={...r,read,write,ops,start,wall,bw:total===null||!wall?null:total/(wall*1000),tops:ops===null||!wall?null:ops/(wall*1e6),begin,dur,end,demand,bound,fixed};
 done.set(k,x);active.delete(k);return x
 }
 const rows=g.rows.map(r=>visit(r.stage));
 function gap(target){
 const a=done.get('need')||done.get('moe'),b=done.get('ready'),t=done.get('input');
 if(!a||!b||!t)return {};
 const end=x=>target?x.end:x.start+x.wall;
 const offset=target?t.begin:t.start;
 if([offset,end(a),end(b)].includes(null))return {};
 const W=end(a)-offset,R=end(b)-offset;
 return {W,R,late:Math.max(0,R-W),margin:W-R}
 }
 return {rows,wall:Math.max(...rows.map(r=>r.start+r.wall)),target:rows.some(r=>r.end===null)?null:Math.max(...rows.map(r=>r.end)),observed:gap(false),projected:gap(true)}
}
if(typeof module!=='undefined')module.exports={stages,fields,parseCSV,groups,solve}
function joinStats(input){
 if(!input.length)throw Error('无配对数据')
 const seen=new Set(),sets=new Map()
 const strict='decision' in input[0]
 for(const r of input){
 const parts=['trace_id','scenario','arm','phase','request_id','step','chunk','group_id'].map(k=>r[k])
 if(parts.some(x=>x==null||x==='')||!r.status)throw Error('配对键或状态缺失')
 const key=JSON.stringify(parts), group=parts.slice(0,4)
 if(strict)group.push('miss='+ (r.miss_rows||'未知'))
 const id=JSON.stringify(group),label=group.join(' / ')
 if(seen.has(key))throw Error('重复配对 '+key)
 seen.add(key)
 if(!sets.has(id))sets.set(id,{label,failed:0,wait:[],missing:0,definite:0,uncertain:0})
 const s=sets.get(id)
 if(strict&&!r.group_digest)throw Error('缺少组摘要')
 if(r.status!=='ok'){
   if(strict&&r.decision!=='failed')throw Error('失败状态与判定冲突')
   if(r.status==='missing')s.missing++;else s.failed++
   continue
 }
 const w=val(r.window_us);let ready=val(r.ready_relative_us)
 if(strict){
   const lo=val(r.window_low_us),hi=val(r.window_high_us)
   if([lo,w,hi,ready].includes(null)||lo>w||w>hi||!r.source||!['event','serial'].includes(r.mode))throw Error('E5 窗口或来源不完整')
   const decision=ready>hi?'late':ready<=lo?'on_time':'uncertain'
   if(r.decision!==decision)throw Error('E5 判定与时间不符')
   if(decision==='late')s.definite++
   if(decision==='uncertain')s.uncertain++
 }
 if(ready===null)ready=add(add(val(r.pre_enqueue_us),val(r.reader_us)),val(r.post_reader_us))
 if(w===null||ready===null){s.missing++;continue}
 s.wait.push(Math.max(0,ready-w))
 }
 return [...sets.values()].map(s=>{
 const a=s.wait.sort((x,y)=>x-y),n=a.length
 return {label:s.label,n,planned:n+s.failed+s.missing,
 definitePct:strict&&n?100*s.definite/n:null,possiblePct:strict&&n?100*(s.definite+s.uncertain)/n:null,
 failed:s.failed,missing:s.missing,late:n?a.filter(v=>v>0).length*100/n:null,p99:n?a[Math.ceil(n*.99)-1]:null}
 })
}
if(typeof module!=='undefined')module.exports.joinStats=joinStats

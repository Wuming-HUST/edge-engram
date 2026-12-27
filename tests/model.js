const assert=require('node:assert/strict'),fs=require('fs'),M=require('../workbench/model.js')
const rows=M.parseCSV(fs.readFileSync('data/example.csv','utf8'))
const [a,b]=M.groups(rows)
assert.equal(M.solve(a).observed.late,22)
assert.equal(M.solve(b).observed.late,0)
assert.equal(M.solve(a).target,null)
const p={ddr:123,int8:91}
const s=M.solve(a,p)
assert(s.projected.W>0)
assert(s.target<=M.solve(a,{...p,serial:true}).target)
assert(s.target<=M.solve(a,{...p,ddrEta:.6}).target)
assert.equal(s.rows[2].bw,240)
assert.equal(s.rows[2].tops,16.8)
assert.equal(M.solve({...a,rows:a.rows.slice().reverse()},p).target,s.target)
assert.throws(()=>M.solve({...a,rows:[...a.rows,a.rows[0]]}))
assert.throws(()=>M.solve({...a,rows:[{...a.rows[0],predecessors:'input'}]}))
assert.equal(M.parseCSV('a,b\n"hi, ok","a""b"')[0].b,'a"b')
console.log('stage model OK')
const pair={trace_id:'t',scenario:'u',arm:'a',phase:'p',request_id:'r',step:'1',chunk:'1',group_id:'1',status:'ok',window_us:11,pre_enqueue_us:2,reader_us:10,post_reader_us:1}
const stat=M.joinStats([pair,{...pair,group_id:'2',ready_relative_us:9},{...pair,group_id:'3',status:'failed'}])[0]
assert.deepEqual([stat.n,stat.failed,stat.p99,stat.late],[2,1,2,50])
assert.throws(()=>M.joinStats([pair,pair]))
console.log('paired waits OK')
const checked={...pair,group_digest:'x',window_low_us:10,window_high_us:14,mode:'event',source:'fixture',ready_relative_us:13,decision:'uncertain'}
const stats=M.joinStats([checked,{...checked,group_id:'2',decision:'failed',status:'missing'},
 {...checked,group_id:'3',ready_relative_us:15,decision:'late'}])[0]
assert.deepEqual([stats.planned,stats.n,stats.missing,stats.definitePct,stats.possiblePct],[3,2,1,50,100])
assert.throws(()=>M.joinStats([{...checked,decision:'late'}]))
console.log('E5 interval checks OK')

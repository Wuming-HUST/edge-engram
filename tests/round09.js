const vm=require('node:vm'),fs=require('node:fs'),assert=require('node:assert/strict')
const nodes={}
const ctx={document:{getElementById:id=>nodes[id]??={replaceChildren(...items){this.items=items}}},
           Option:function(s,v){this.text=s;this.value=v}}
vm.createContext(ctx)
const src=fs.readFileSync('round09.html','utf8').split('<script>')[1].split('</script>')[0]
vm.runInContext(src,ctx)
const r=JSON.parse(src.split('const demo=')[1].split('\n')[0])
assert.match(nodes.label.textContent,/合成示例/)
assert.match(nodes.view.innerHTML,/244.9/)
assert.match(nodes.view.innerHTML,/安全|设备槽/)
assert.equal(nodes.view.innerHTML.match(/<svg/g).length,3)
assert.doesNotMatch(nodes.view.innerHTML,/undefined|Infinity|NaN/)
const failed={...r,paired:{...r.paired,failed:[{run:'<x>',reason:'bad'}]},incomplete:['paired']}
ctx.load([['first',r],['bad',failed]])
nodes.pick.value='1'
nodes.pick.onchange()
assert.match(nodes.view.innerHTML,/停止比较/)
assert.match(nodes.view.innerHTML,/&lt;x&gt;/)
assert.doesNotMatch(nodes.view.innerHTML,/增量差/)
assert.throws(()=>ctx.load([['bad',{schema:'edge-8'}]]))
nodes.reset.onclick()
assert.match(nodes.view.innerHTML,/旁路/)
console.log('round09 panels OK')
const series={p50:2,p95:3,p99:4,maximum:5}
const g={expected:10,valid:10,counts:{unknown:10},bounded_steps:0,longest_definite_late:0,
         distributions_us:{enqueue_done:series},slowest:[{step:7,pages:4,us:{enqueue_done:5}}]}
const sample={schema:'edge-10',endpoint:'host_done',mode:'legacy',platform:'demo',incomplete:[],failures:[],
              all:g,transition:g,steady:g}
ctx.load([['10',sample]])
assert.match(nodes.view.innerHTML,/不能判定掩盖成功/)
assert.match(nodes.view.innerHTML,/最慢稳态票/)
assert.doesNotMatch(nodes.view.innerHTML,/NaN|undefined/)
ctx.load([['10',{...sample,mode:'consumer',endpoint:'device_signal'}]])
assert.match(nodes.view.innerHTML,/真实供数/)
console.log('deadline panels OK')

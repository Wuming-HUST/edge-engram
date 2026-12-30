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

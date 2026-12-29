// Run offline dashboard renderers in Node, including report selection and failures.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict')
const nodes={}
const ctx={document:{getElementById:id=>nodes[id]??={replaceChildren(...items){this.items=items}}},
           Option:function(s,v){this.text=s;this.value=v}}
vm.createContext(ctx)
vm.runInContext(fs.readFileSync('diagnosis.html','utf8').split('<script>')[1].split('</script>')[0],ctx)
assert.equal(nodes.choice.items.length,4)
for(const [i,title] of ['消融','Worker','放行','异常'].entries()){
 nodes.choice.value=String(i)
 nodes.choice.onchange()
 assert.match(nodes.flag.textContent,/合成示例/)
 assert.ok((nodes.cards.innerHTML+nodes.panels.innerHTML).includes(title))
 assert.doesNotMatch(nodes.panels.innerHTML,/undefined|NaN|Infinity/)
 if(i<3)assert.match(nodes.panels.innerHTML,/<svg/)
 if(i===3)assert.match(nodes.panels.innerHTML,/入队前/)
}
const report={schema:'edge-8',platform:'proxy',tails:[],sweeps:[]}
const bad={mode:'baseline',planned:2,complete:1,failures:[{block:2,run:'<x>',reason:'timeout'}]}
ctx.load([['bad',{...report,experiment:bad}]])
assert.match(nodes.panels.innerHTML,/暂停比较/)
assert.match(nodes.panels.innerHTML,/&lt;x&gt;/)
assert.doesNotMatch(nodes.panels.innerHTML,/<svg/)
const phases={decode:{groups:10,blocks:6,max_blocks:2,zero_io:4,full_tokens:4,tokens:10}}
const sweep={policy:'bundle',seed:1,table_bytes:4096,points:[{ssd_bytes:4096,phases}]}
ctx.load([['layout',{...report,sweeps:[sweep]}]])
assert.match(nodes.panels.innerHTML,/整组零读率/)
assert.match(nodes.panels.innerHTML,/40.0/)
assert.doesNotMatch(nodes.panels.innerHTML,/undefined|NaN|Infinity/)
assert.throws(()=>ctx.load([['bad',{}]]))
console.log('diagnosis views OK')
assert.match(nodes.panels.innerHTML,/data-series="0"/)
const group={style:{}}
let pressed='true'
const button={style:{},dataset:{series:'0'},getAttribute:()=>pressed,setAttribute:(_,v)=>{pressed=v},
              closest:()=>({querySelector:()=>group})}
for(const want of ['none','']){
 nodes.panels.onclick({target:{closest:()=>button}})
 assert.equal(group.style.display,want)
}

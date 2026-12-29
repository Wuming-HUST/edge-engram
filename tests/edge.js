// Headless smoke test of the self-contained workbench's event handlers and SVG.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict')
const nodes={}
function element(id){
 return nodes[id]??={id,value:'0',checked:true,classList:{toggle(){}},replaceChildren(...items){this.items=items;this.value='0'}}
}
const ctx={document:{getElementById:element,querySelectorAll:()=>[]},Option:function(s,v){this.text=s;this.value=v}}
vm.createContext(ctx)
const source=fs.readFileSync('edge.html','utf8').split('<script>')[1].split('</script>')[0]
vm.runInContext(source,ctx)
assert.match(nodes.cards.innerHTML,/SSD 50%/)
nodes.flowBtn.onclick()
nodes.worst.onclick()
assert.match(nodes.stepLabel.textContent,/step 47\D/)
assert.match(nodes.gantt.innerHTML,/图入口至 wait 前/)
assert.match(nodes.note.textContent,/确定超窗/)
nodes.scene.value='1'
nodes.scene.onchange()
assert.match(nodes.blocks.innerHTML,/稳态 Decode/)
for(const id of ['gantt','trend','effects','net'])assert.doesNotMatch(nodes[id].innerHTML,/NaN|undefined/)
if(process.argv[2]){
 ctx.input=JSON.parse(fs.readFileSync(process.argv[2]))
 vm.runInContext('load(input)',ctx)
 for(const id of ['gantt','trend','effects','net'])assert.doesNotMatch(nodes[id].innerHTML,/NaN|undefined/)
}
console.log('edge panel OK')

const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict')
const nodes={}
const get=id=>nodes[id]??={replaceChildren(...opts){this.value=opts[0].value}}
const ctx={document:{getElementById:get,querySelectorAll:()=>[]},Option:function(t,v){this.value=v}}
vm.createContext(ctx)
vm.runInContext(fs.readFileSync('cache.html','utf8').split('<script>')[1].split('</script>')[0],ctx)
assert.match(get('source').textContent,/合成/)
for(const phase of ['first','next','decode'])for(const layout of ['code','packed']){
 get('phase').value=phase
 get('layout').value=layout
 get('layout').onchange()
 for(const policy of ['row','page','decode','hybrid']){
  get('policy').value=policy
  get('policy').onchange()
  assert.match(get('table').innerHTML,/Token 全中/)
  assert.doesNotMatch(get('table').innerHTML,/NaN|undefined|Infinity/)
 }
}
assert.throws(()=>ctx.load({schema:'wrong'}))
const r=ctx.compare('file',{schema:'edge-09',platform:'proxy',incomplete:[],trace:{
 mode:'shadow',counts:{pages:16,unknown:2},times:{total:{p99:8}},expected:2,failed:[]}})
assert.equal(r.at(-1),2)
assert.equal(r[6],8)
console.log('cache workbench OK')
const pure=vm.runInContext('JSON.parse(JSON.stringify(sample))',ctx)
pure.source='address'
pure.decode_only=true
pure.rows=pure.rows.filter(r=>r.phase==='decode')
for(const r of pure.rows) r.phase='transition'
ctx.load(pure)
assert.match(get('source').textContent,/纯 Decode/)
assert.equal(get('phase').value,'transition')

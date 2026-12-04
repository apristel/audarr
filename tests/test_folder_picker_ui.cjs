const {test}=require('node:test');const assert=require('node:assert/strict');const fs=require('node:fs');const vm=require('node:vm');
function fixture(){
 const nodes={},reads=[];let modal;
 const element=()=>({value:'',disabled:false,textContent:'',innerHTML:'',events:{},addEventListener(name,fn){this.events[name]=fn;}});
 const ctx=vm.createContext({S:{platform:'windows'},esc:String,icon:()=>'',closeModal:m=>m.isConnected=false,
  modal:(title,html,opts)=>{modal={isConnected:true,opts,querySelector:()=>nodes.choose||(nodes.choose=element())};return modal;},
  $:s=>nodes[s]||(nodes[s]=element()),GET:url=>new Promise((resolve,reject)=>reads.push({url,resolve,reject}))});
 const source=fs.readFileSync(require('node:path').join(__dirname,'../web/core.js'),'utf8');
 vm.runInContext(source.slice(source.indexOf('function browseFolder('),source.indexOf('/* ---------------------------------------------------------------- caches')),ctx);
 return {ctx,nodes,reads,start:()=>ctx.browseFolder('Computer'),modal:()=>modal};
}
test('folder picker ignores stale replies and requires validation of edited paths',async()=>{
 const f=fixture();const choice=f.start();const input=f.nodes['#bpath'];input.value='C:/Music';input.events.input();f.nodes['#bgo'].onclick();
 f.reads[1].resolve({path:'C:/Music',parent:'C:/',directories:[]});await new Promise(r=>setImmediate(r));
 f.reads[0].resolve({path:'Computer',directories:[]});await new Promise(r=>setImmediate(r));assert.equal(input.value,'C:/Music');
 f.nodes.choose.onclick();assert.equal(await choice,'C:/Music');
});
test('invalid paths keep the picker open and show an actionable error',async()=>{
 const f=fixture();f.start();f.reads[0].resolve({path:'Computer',directories:[]});await new Promise(r=>setImmediate(r));
 f.nodes['#bpath'].value='C:/Missing';f.nodes['#bpath'].events.input();f.nodes['#bgo'].onclick();f.reads[1].reject(Error('Folder not found'));await new Promise(r=>setImmediate(r));
 assert.equal(f.modal().isConnected,true);assert.equal(f.nodes.choose.disabled,true);assert.match(f.nodes['#berror'].textContent,/not found/);
});

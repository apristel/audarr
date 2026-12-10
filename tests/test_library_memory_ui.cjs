const {test}=require('node:test');const assert=require('node:assert/strict');const fs=require('node:fs');const vm=require('node:vm');
const code=fs.readFileSync(require('node:path').join(__dirname,'../web/library-memory.js'),'utf8');
function fixture(){
  const nodes={},posts=[],messages=[];const element=()=>({isConnected:true,innerHTML:'',value:'',checked:false,disabled:false,files:[],dispatchEvent(){this.oninput?.();}});
  const el=element(),m={isConnected:true},data={notes:'Original notes',revision:'r1',files:[]};
  const ctx=vm.createContext({page(){},B:'',S:{},esc:x=>String(x??'').replace(/</g,'&lt;'),size:String,Event:class{},toast:x=>messages.push(x),
    $:(selector)=>selector==='#altab'?el:nodes[selector]||(nodes[selector]=element()),$$:()=>[],
    GET:async()=>data,PUT:async(url,body)=>{posts.push([url,body]);return {...data,notes:body.notes,revision:'r2'};},
    POST:async()=>{},DEL:async()=>{},confirmBox:async()=>true,
    FileReader:class{readAsDataURL(){this.result='data:image/png;base64,dGVzdA==';this.onload();}}
  });vm.runInContext(code,ctx);return {ctx,nodes,posts,m,el,data,messages,open:async()=>{await ctx.albumSleeve(m,{id:4});nodes['#sleeve-text'].value=data.notes;}};
}
test('notes require an explicit save and protect unsaved edits from tab changes and closing',async()=>{
  const f=fixture();await f.open();const text=f.nodes['#sleeve-text'];text.value='New credits';text.oninput();
  assert.equal(f.posts.length,0);assert.equal(f.nodes['#sleeve-save'].disabled,false);assert.equal(f.nodes['#sleeve-add'].disabled,true);
  assert.equal(f.m._sleeveGuard(),false);assert.equal(f.m._canClose(),false);
  await f.nodes['#sleeve-save'].onclick();assert.equal(f.posts[0][0],'/album/4/sleeve');assert.equal(f.posts[0][1].revision,'r1');
  assert.equal(f.m._canClose(),true);assert.equal(f.nodes['#sleeve-save'].disabled,true);
});
test('a concurrent-save failure preserves the draft and allows retry or discard',async()=>{
  const f=fixture();await f.open();const text=f.nodes['#sleeve-text'];text.value='My draft';text.oninput();
  f.ctx.PUT=async()=>{throw Error('Changed in another window');};await f.nodes['#sleeve-save'].onclick();
  assert.equal(text.value,'My draft');assert.equal(f.nodes['#sleeve-save'].disabled,false);assert.equal(f.m._canClose(),false);
  f.nodes['#sleeve-discard'].onclick();assert.equal(text.value,'Original notes');assert.equal(f.m._canClose(),true);
});
test('attachment uploads disable editing until they finish and include the saved revision',async()=>{
  const f=fixture();await f.open();let finish;f.ctx.POST=(url,body)=>{f.posts.push([url,body]);return new Promise(resolve=>finish=resolve);};
  f.nodes['#sleeve-file'].files=[{name:'Sleeve.png',size:4}];const pending=f.nodes['#sleeve-file'].onchange();await Promise.resolve();
  assert.equal(f.nodes['#sleeve-text'].disabled,true);assert.equal(f.m._canClose(),false);assert.equal(f.posts[0][1].revision,'r1');
  finish({...f.data,revision:'r2'});await pending;assert.equal(f.nodes['#sleeve-text'].disabled,false);assert.equal(f.m._canClose(),true);
});
test('history cards distinguish undo review from deleting current media and escape operation titles',()=>{
  const ctx=vm.createContext({page(){},esc:x=>String(x??'').replace(/</g,'&lt;'),size:String});vm.runInContext(code,ctx);
  const html=ctx.memoryCard({id:'a'.repeat(32),title:'<b>Changed cover',state:'complete',count:1,total:1,created:1,snapshot_bytes:20});
  assert.match(html,/Review undo/);assert.match(html,/Forget history/);assert.match(html,/&lt;b>/);assert.doesNotMatch(html,/Delete music/);
});

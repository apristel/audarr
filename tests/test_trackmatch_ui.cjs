const {test}=require('node:test');const assert=require('node:assert/strict');const vm=require('node:vm');const fs=require('node:fs');
function fixture(){
 const nodes={},posts=[];let dialog;
 const element=()=>({textContent:'',innerHTML:'',value:'',disabled:false,dataset:{},children:[],appendChild(child){this.children.push(child);}});
 const source={path:'/spool/song.flac',size:10,mtime_ns:'123',title:'Unknown',artist:'',album:'',track_id:null};
 const data={files:[source],tracks:[{id:9,title:'Song',medium:1,number:1,mbid:'recording'}],executables:[]};
 const ctx=vm.createContext({page(){},store:()=>null,ACT:{},esc:String,icon:()=>'',size:String,GET:async()=>data,toast(){},refreshPage(){},closeModal:m=>m.isConnected=false,
  modal:()=>dialog={isConnected:true},document:{createElement:element},
  $:s=>nodes[s]||(nodes[s]=element()),
  $$:s=>s==='[data-track-map]'?[nodes.select||(nodes.select={...element(),dataset:{trackMap:'0'}})]:s==='[data-identify]'?[nodes.identify||(nodes.identify={...element(),dataset:{identify:'0'}})]:[],
  POST:async(url,body)=>{posts.push([url,body]);return {found:true,title:'Song',artist:'Artist',suggested_track_id:9,message:'Check recording'};}
 });vm.runInContext(fs.readFileSync(require('node:path').join(__dirname,'../web/library.js'),'utf8'),ctx);
 return {ctx,nodes,posts,source,get dialog(){return dialog;},open:()=>ctx.trackMatchImport({path:'/spool',album:{id:3,title:'Album'},downloadId:5})};
}
test('fingerprint recognition never selects or imports until Use suggestion is clicked',async()=>{
 const f=fixture();await f.open();assert.equal(f.nodes['#tm-import'].disabled,true);
 await f.nodes.identify.onclick();assert.equal(f.posts.length,1);assert.equal(f.posts[0][0],'/extension-hooks/identify');assert.equal(f.posts[0][1].download_id,5);
 assert.equal(f.nodes['#tm-import'].disabled,true);const result=f.nodes['[data-identify-result="0"]'];
 const apply=result.children.find(x=>x.textContent==='Use suggestion');assert.ok(apply);apply.onclick();assert.equal(f.nodes['#tm-import'].disabled,false);
 await f.nodes['#tm-import'].onclick();assert.equal(f.posts[1][0],'/queue/5/tracks');assert.equal(f.posts[1][1].file_matches[0].track_id,9);assert.equal(f.posts[1][1].file_matches[0].mtime_ns,'123');
});
test('a dismissed track matching dialog ignores late identification results',async()=>{
 const f=fixture();await f.open();let finish;f.ctx.POST=()=>new Promise(resolve=>finish=resolve);const pending=f.nodes.identify.onclick();
 f.dialog.isConnected=false;finish({found:true,title:'Old song',suggested_track_id:9});await pending;
 assert.equal(f.nodes['#tm-import'].disabled,true);assert.equal(f.nodes['[data-identify-result="0"]'].textContent,'');assert.equal(f.nodes['[data-identify-result="0"]'].children.length,0);
});
test('recognition errors preserve manual matching and permit retry',async()=>{
 const f=fixture();await f.open();f.ctx.POST=async()=>{throw Error('Service unavailable');};await f.nodes.identify.onclick();
 assert.match(f.nodes['[data-identify-result="0"]'].textContent,/unavailable/);f.nodes.select.value='9';f.nodes.select.onchange();assert.equal(f.nodes['#tm-import'].disabled,false);
});

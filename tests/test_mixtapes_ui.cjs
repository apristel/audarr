const {test}=require('node:test');const assert=require('node:assert/strict');const fs=require('node:fs');const vm=require('node:vm');
function fixture(){
 const nodes={},calls=[],pages=[];const element=()=>({isConnected:true,value:'',checked:false,disabled:false,textContent:'',innerHTML:'',scrollIntoView(){}});
 const el=element();for(const [id,value] of Object.entries({'mix-minutes':'15','mix-artist':'','mix-decade':'','mix-query':''}))nodes['#'+id]={...element(),value};nodes['#mix-variety']={...element(),checked:true};
 const mix={name:'Test mix',filters:{minutes:15,artist_id:null,decade:null,query:'',variety:true},tracks:[{id:1,title:'First',artist_id:1,artist:'Artist A',album_id:1,album:'Album A',duration:120},{id:2,title:'Second',artist_id:2,artist:'Artist B',album_id:2,album:'Album B',duration:120}]};
 const options={catalogued_tracks:2,artists:[],decades:[],saved:[]};
 const ctx=vm.createContext({page:(_rx,fn)=>pages.push(fn),B:'',S:{},icon:()=>'',esc:String,dur:String,toast(){},
   $:s=>nodes[s]||(nodes[s]=element()),$$:s=>s==='button,input,select'?Object.values(nodes):[],
   GET:async()=>options,POST:async(url,body)=>{calls.push([url,body]);return structuredClone(mix);},
   playerStartMix:async(ids,name)=>calls.push(['play',Array.from(ids),name]),
 });vm.runInContext(fs.readFileSync(require('node:path').join(__dirname,'../web/mixtapes.js'),'utf8'),ctx);
 return {ctx,nodes,calls,mix,options,el,start:()=>pages[0](null,el),generate:()=>nodes['#mix-generate'].onclick()};
}
test('opening and generating a mixtape never starts playback, saves it, or queues downloads',async()=>{
 const f=fixture();await f.start();assert.equal(f.calls.length,0);await f.generate();assert.deepEqual(f.calls.map(c=>c[0]),['/discover/mixtapes/generate']);
 assert.match(f.nodes['#mixtape-draft'].innerHTML,/First/);assert.match(f.nodes['#mixtape-message'].textContent,/nothing plays/);
 await f.nodes['#mix-play'].onclick();assert.deepEqual(f.calls[1],['play',[1,2],'Test mix']);
});
test('failed regeneration keeps the reviewed mix and restores controls for retry',async()=>{
 const f=fixture();await f.start();await f.generate();const html=f.nodes['#mixtape-draft'].innerHTML;
 f.ctx.POST=async()=>{throw Error('No files fit');};await f.generate();assert.equal(f.nodes['#mixtape-draft'].innerHTML,html);assert.match(f.nodes['#mixtape-message'].textContent,/No files fit/);assert.equal(f.nodes['#mix-generate'].disabled,false);
});
test('leaving Discover discards late generation responses',async()=>{
 const f=fixture();await f.start();let finish;f.ctx.POST=()=>new Promise(resolve=>finish=resolve);const pending=f.generate();f.el.isConnected=false;finish(f.mix);await pending;
 assert.equal(f.nodes['#mixtape-draft'].innerHTML,'');assert.equal(f.calls.length,0);
});

test('pending requests temporarily prevent edits that a response could overwrite',async()=>{
 const f=fixture();await f.start();let finish;f.ctx.POST=()=>new Promise(resolve=>finish=resolve);const pending=f.generate();assert.equal(f.nodes['#mix-minutes'].disabled,true);
 finish(f.mix);await pending;assert.equal(f.nodes['#mix-minutes'].disabled,false);
});

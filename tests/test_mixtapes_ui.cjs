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

function pickerFixture(){
 const f=fixture();const modal={isConnected:true};let opts;
 f.ctx.URLSearchParams=URLSearchParams;f.ctx.setTimeout=setTimeout;f.ctx.clearTimeout=clearTimeout;
 f.ctx.modal=(_title,_body,options)=>{opts=options;modal._onClose=options.onClose;return modal;};
 f.ctx.closeModal=m=>{m.isConnected=false;m._onClose?.();};
 const pages=[];f.ctx.GET=async url=>{pages.push(url);return {tracks:f.mix.tracks,total:2};};
 return {...f,modal,pages,open:()=>f.ctx.mixtapeChooseSongs(f.options,structuredClone(f.mix.tracks),f.mix.filters)};
}
test('manual picker commits exact selected order only on explicit use',async()=>{
 const f=pickerFixture(),pending=f.open();await Promise.resolve();
 assert.equal(f.calls.length,0);assert.match(f.nodes['#pick-total'].textContent,/2\/120/);
 await f.nodes['#pick-use'].onclick();const result=await pending;
 assert.deepEqual(Array.from(f.calls[0][1].track_ids),[1,2]);assert.equal(f.calls[0][0],'/discover/mixtapes/selection');assert.equal(result.tracks.length,2);
});
test('canceling picker discards selection changes without saving or playback',async()=>{
 const f=pickerFixture(),pending=f.open();await Promise.resolve();f.nodes['#pick-clear'].onclick();f.ctx.closeModal(f.modal);
 assert.equal(await pending,null);assert.equal(f.calls.length,0);assert.equal(f.mix.tracks.length,2);
});
test('failed selection validation keeps picker open for correction',async()=>{
 const f=pickerFixture(),pending=f.open();await Promise.resolve();f.ctx.POST=async()=>{throw Error('Song is offline');};
 await f.nodes['#pick-use'].onclick();assert.equal(f.modal.isConnected,true);assert.match(f.nodes['#pick-status'].textContent,/offline/);assert.equal(f.nodes['#pick-use'].disabled,false);
 f.ctx.closeModal(f.modal);await pending;
});

const {test}=require('node:test');const assert=require('node:assert/strict');const fs=require('node:fs');const vm=require('node:vm');
function fixture(){
  const calls=[],listeners=new Set(),observers=[];let dialog;
  const element=()=>({innerHTML:'',textContent:'',disabled:false,classList:{add(){},remove(){}}});
  const audio={currentTime:0,addEventListener:(name,fn)=>listeners.add(fn),removeEventListener:(name,fn)=>listeners.delete(fn)};
  const ctx=vm.createContext({PLAYER:{tracks:[{id:7,title:'Song'}],index:0,album:{artist:'Artist'},generation:1,audio},esc:String,toast(){},document:{body:{}},
    modal:(title,html)=>dialog={title,html,isConnected:true,nodes:{'#lyrics-content':element()}},closeModal:m=>m.isConnected=false,
    $:(s,m)=>{if(m.nodes[s])return m.nodes[s];return m.nodes['#lyrics-content'].innerHTML.includes('id="'+s.slice(1)+'"')?(m.nodes[s]=element()):null;},
    $$:(s,m)=>{if(!m.buttons)m.buttons=[0,1].map(i=>({...element(),dataset:{lyric:String(i)}}));return m.buttons;},
    GET:async url=>{calls.push(['GET',url]);return {found:true,lines:[{time:1,text:'One'},{time:5,text:'Two'}],source:'Test',can_save:true,receipt:'bound-to-song'};},
    POST:async(url,body)=>{calls.push(['POST',url,body]);return {filename:'song.lrc'};},
    MutationObserver:class{constructor(fn){this.fn=fn;observers.push(this);}observe(){}disconnect(){this.disconnected=true;}}
  });vm.runInContext(fs.readFileSync(require('node:path').join(__dirname,'../web/player-lyrics.js'),'utf8'),ctx);
  return {ctx,calls,listeners,observers,get dialog(){return dialog;},get:s=>ctx.$(s,dialog)};
}
test('lyrics are requested only on opening; seeking is local and saving requires a separate click',async()=>{
  const f=fixture();assert.equal(f.calls.length,0);await f.ctx.playerLyrics();assert.equal(f.calls.length,1);assert.equal(f.listeners.size,1);
  f.dialog.buttons[1].onclick();assert.equal(f.ctx.PLAYER.audio.currentTime,5);assert.equal(f.calls.length,1);
  await f.get('#lyrics-save').onclick();assert.equal(f.calls[1][1],'/extension-hooks/lyrics/7/save');assert.equal(f.calls[1][2].receipt,'bound-to-song');
});
test('track changes and Stop discard stale lookup responses and detach playback listeners',async()=>{
  const f=fixture();let done;f.ctx.GET=()=>new Promise(resolve=>done=resolve);const pending=f.ctx.playerLyrics();const old=f.dialog;
  f.ctx.PLAYER.generation++;f.ctx.playerLyricsChanged();done({found:true,text:'old words',lines:[]});await pending;
  assert.equal(old.isConnected,false);assert.equal(old.nodes['#lyrics-content'].innerHTML,'');assert.equal(f.listeners.size,0);
});
test('closing a paused lyrics modal removes its timeupdate listener',async()=>{
  const f=fixture();await f.ctx.playerLyrics();assert.equal(f.listeners.size,1);f.dialog.isConnected=false;f.observers[0].fn();
  assert.equal(f.listeners.size,0);assert.equal(f.observers[0].disconnected,true);
});
test('lookup failures leave a readable error and saving failures can be retried',async()=>{
  const f=fixture();f.ctx.GET=async()=>{throw Error('Service unavailable');};await f.ctx.playerLyrics();assert.match(f.get('#lyrics-content').textContent,/unavailable/);
  f.ctx.GET=async()=>({found:true,text:'words',lines:[],can_save:true,receipt:'r'});await f.ctx.playerLyrics();
  f.ctx.POST=async()=>{throw Error('Read-only folder');};await f.get('#lyrics-save').onclick();assert.equal(f.get('#lyrics-save').disabled,false);
});

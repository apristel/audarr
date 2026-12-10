const {test}=require('node:test');const assert=require('node:assert/strict');const fs=require('node:fs');const vm=require('node:vm');
function fixture(){
  const calls=[],listeners=new Set(),observers=[],events=new Map();let dialog;
  const element=()=>{const classes=new Set();return {innerHTML:'',textContent:'',disabled:false,scrollTop:0,clientHeight:200,offsetHeight:30,getBoundingClientRect(){return {top:0};},scrollTo(options){this.scrollTop=options.top;},addEventListener(){},removeEventListener(){},classList:{add:x=>classes.add(x),remove:x=>classes.delete(x),contains:x=>classes.has(x)}};};
  const audio={currentTime:0,addEventListener:(name,fn)=>{listeners.add(fn);if(!events.has(name))events.set(name,new Set());events.get(name).add(fn);},removeEventListener:(name,fn)=>{listeners.delete(fn);events.get(name)?.delete(fn);}};
  const bar=element(),root={nodes:{'#player-lyric-line':bar}};
  const ctx=vm.createContext({PLAYER:{tracks:[{id:7,title:'Song'}],index:0,album:{artist:'Artist'},generation:1,audio},esc:String,toast(){},document:{body:{}},
    modal:(title,html)=>dialog={title,html,isConnected:true,nodes:{'#lyrics-content':element(),'.lyrics-lines':element()}},closeModal:m=>m.isConnected=false,
    $:(s,m)=>{if(m.nodes[s])return m.nodes[s];return m.nodes['#lyrics-content'].innerHTML.includes('id="'+s.slice(1)+'"')?(m.nodes[s]=element()):null;},
    $$:(s,m)=>{if(!m.buttons)m.buttons=[0,1].map(i=>({...element(),dataset:{lyric:String(i)}}));return m.buttons;},
    GET:async url=>{calls.push(['GET',url]);return {found:true,lines:[{time:1,text:'One'},{time:5,text:'Two'}],source:'Test',can_save:true,receipt:'bound-to-song'};},
    POST:async(url,body)=>{calls.push(['POST',url,body]);return {filename:'song.lrc'};},
    MutationObserver:class{constructor(fn){this.fn=fn;observers.push(this);}observe(){}disconnect(){this.disconnected=true;}}
  });vm.runInContext(fs.readFileSync(require('node:path').join(__dirname,'../web/player-lyrics.js'),'utf8'),ctx);
  return {ctx,calls,listeners,observers,events,bar,attachBar:()=>ctx.PLAYER.root=root,get dialog(){return dialog;},get:s=>ctx.$(s,dialog)};
}
test('lyrics are shared with the player; seeking is local and saving requires a separate click',async()=>{
  const f=fixture();assert.equal(f.calls.length,0);await f.ctx.playerLyrics();assert.equal(f.calls.length,1);assert.equal(f.listeners.size,2);
  f.dialog.buttons[1].onclick();assert.equal(f.ctx.PLAYER.audio.currentTime,5);assert.equal(f.calls.length,1);
  await f.get('#lyrics-save').onclick();assert.equal(f.calls[1][1],'/extension-hooks/lyrics/7/save');assert.equal(f.calls[1][2].receipt,'bound-to-song');
});

test('play-bar lyrics follow playback and seeking, and share one lookup with the full view',async()=>{
  const f=fixture();f.attachBar();await f.ctx.playerLyricsBar();assert.equal(f.bar.hidden,false);assert.match(f.bar.textContent,/start shortly/);
  f.ctx.PLAYER.audio.currentTime=2;for(const tick of f.events.get('timeupdate'))tick();assert.equal(f.bar.textContent,'One');
  f.ctx.PLAYER.audio.currentTime=6;for(const tick of f.events.get('seeked'))tick();assert.equal(f.bar.textContent,'Two');
  await f.bar.onclick();assert.equal(f.calls.length,1);
  f.ctx.PLAYER.tracks=[];f.ctx.PLAYER.generation++;f.ctx.playerLyricsChanged();assert.equal(f.bar.hidden,true);assert.equal(f.listeners.size,0);
});

test('late lyrics never appear in the next track play bar, and plain/missing lyrics keep it hidden',async()=>{
  const f=fixture();f.attachBar();let finish;f.ctx.GET=()=>new Promise(resolve=>finish=resolve);const pending=f.ctx.playerLyricsBar();
  f.ctx.PLAYER.generation++;f.ctx.PLAYER.tracks=[];f.ctx.playerLyricsChanged();finish({lines:[{time:0,text:'Old words'}]});await pending;
  assert.equal(f.bar.hidden,true);assert.equal(f.bar.textContent,'');
  f.ctx.PLAYER.tracks=[{id:8}];f.ctx.GET=async()=>({found:true,text:'Plain text',lines:[]});await f.ctx.playerLyricsBar();assert.equal(f.bar.hidden,true);
});

test('full lyrics center the active line when opened midway through a song and after seeking',async()=>{
  const f=fixture();f.ctx.PLAYER.audio.currentTime=6;await f.ctx.playerLyrics();const list=f.get('.lyrics-lines');
  const active=f.dialog.buttons[1];active.getBoundingClientRect=()=>({top:600});
  for(const tick of f.events.get('seeked'))tick();assert.ok(list.scrollTop>400);
  f.dialog.buttons[0].onclick();assert.equal(f.dialog.buttons.filter(b=>b.classList.contains('active')).length,1);assert.equal(f.dialog.buttons[0].classList.contains('active'),true);
});
test('track changes and Stop discard stale lookup responses and detach playback listeners',async()=>{
  const f=fixture();let done;f.ctx.GET=()=>new Promise(resolve=>done=resolve);const pending=f.ctx.playerLyrics();const old=f.dialog;
  f.ctx.PLAYER.generation++;f.ctx.PLAYER.tracks=[];f.ctx.playerLyricsChanged();done({found:true,text:'old words',lines:[]});await pending;
  assert.equal(old.isConnected,false);assert.equal(old.nodes['#lyrics-content'].innerHTML,'');assert.equal(f.listeners.size,0);
});
test('closing a paused lyrics modal removes its timeupdate listener',async()=>{
  const f=fixture();await f.ctx.playerLyrics();assert.equal(f.listeners.size,2);f.dialog.isConnected=false;f.observers[0].fn();
  assert.equal(f.listeners.size,0);assert.equal(f.observers[0].disconnected,true);
});
test('lookup failures leave a readable error and saving failures can be retried',async()=>{
  const f=fixture();f.ctx.GET=async()=>{throw Error('Service unavailable');};await f.ctx.playerLyrics();assert.match(f.get('#lyrics-content').textContent,/unavailable/);
  f.ctx.GET=async()=>({found:true,text:'words',lines:[],can_save:true,receipt:'r'});await f.ctx.playerLyrics();
  f.ctx.POST=async()=>{throw Error('Read-only folder');};await f.get('#lyrics-save').onclick();assert.equal(f.get('#lyrics-save').disabled,false);
});

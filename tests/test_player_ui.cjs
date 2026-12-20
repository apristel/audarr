const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync(require('node:path').join(__dirname,'../web/player.js'),'utf8');
function fixture(){
  const nodes={},classes=new Set(),requests=[];
  const node=()=>({style:{},textContent:'',hidden:true,disabled:false,setAttribute(){},removeAttribute(k){delete this[k];}});
  for(const id of ['player-cover','player-title','player-album','player-state','player-prev','player-next','player-lyrics','player-queue','player-close'])nodes['#'+id]=node();
  const audio={...node(),currentTime:0,volume:.4,plays:0,loads:0,pause(){this.paused=true;},play(){this.paused=false;this.plays++;return Promise.resolve();},load(){this.loads++;}};
  nodes['#player-audio']=audio;
  const album={id:4,title:'An album',artist:'An artist',tracks:[{id:11,title:'First song',duration:120},{id:12,title:'Second song',duration:121}]};
  const ctx=vm.createContext({ACT:{},B:'/audarr',navigator:{},document:{createElement:node,body:{appendChild(){},classList:{add:x=>classes.add(x),remove:x=>classes.delete(x)}}},
    $:s=>nodes[s],$$:()=>[],icon:()=>'',esc:String,dur:String,modal:()=>({}),closeModal(){},
    GET:async url=>{requests.push(url);return JSON.parse(JSON.stringify(album));}});
  vm.runInContext(source,ctx);
  return {ctx,nodes,audio,requests,classes,state:()=>vm.runInContext('PLAYER',ctx),start:tid=>ctx.playerStart(4,tid)};
}
test('loading the UI does not start playback; Play album uses one persistent audio element and an ordered queue',async()=>{
  const f=fixture();assert.equal(f.audio.plays,0);assert.deepEqual(f.requests,[]);
  await f.start();assert.equal(f.audio.src,'/audarr/api/v1/playback/track/11/stream');assert.equal(f.audio.plays,1);
  assert.equal(f.nodes['#player-title'].textContent,'First song');assert.ok(f.classes.has('has-player'));
  f.audio.onended();assert.equal(f.audio.src,'/audarr/api/v1/playback/track/12/stream');assert.equal(f.audio.volume,.4);
  f.audio.onended();assert.equal(f.audio.plays,2);assert.equal(f.nodes['#player-state'].textContent,'Finished');
});
test('Play song plays only the selected song and does not automatically play the rest of an album',async()=>{
  const f=fixture();await f.start(12);assert.equal(f.state().tracks.length,1);assert.match(f.audio.src,/track\/12\/stream$/);
  f.audio.onended();assert.equal(f.audio.plays,1);assert.ok(f.nodes['#player-next'].disabled);
});
test('previous restarts the song after three seconds and otherwise goes to the previous song',async()=>{
  const f=fixture();await f.start();f.audio.onended();f.audio.currentTime=10;f.nodes['#player-prev'].onclick();
  assert.equal(f.audio.currentTime,0);assert.equal(f.state().index,1);f.nodes['#player-prev'].onclick();assert.equal(f.state().index,0);
});
test('Stop closes the player, clears audio and invalidates a late album response',async()=>{
  const f=fixture();await f.start();let resolve;f.ctx.GET=()=>new Promise(r=>resolve=r);
  const next=f.start();f.ctx.playerStop();resolve({id:9,tracks:[{id:99}]});await next;
  assert.equal(f.state().tracks.length,0);assert.equal(f.audio.src,undefined);assert.ok(f.state().root.hidden);assert.ok(!f.classes.has('has-player'));
});
test('a stale play request cannot interrupt a newer album or song',async()=>{
  const f=fixture();let resolve;const original=f.ctx.GET;f.ctx.GET=()=>new Promise(r=>resolve=r);
  const old=f.start();f.ctx.GET=original;await f.start(12);resolve({id:1,tracks:[{id:99}]});await old;
  assert.match(f.audio.src,/track\/12\/stream$/);assert.equal(f.audio.plays,1);
});
test('media errors retain the queue and explain the problem without skipping songs or starting downloads',async()=>{
  const f=fixture();await f.start();f.audio.onerror();assert.match(f.nodes['#player-state'].textContent,/unavailable or unsupported/);
  assert.equal(f.state().index,0);assert.equal(f.audio.plays,1);assert.deepEqual(f.requests,['/playback/album/4']);
});
test('queue selections still work after a song ends while the queue is open',async()=>{
  const f=fixture();await f.start();const buttons=[{dataset:{playIndex:'0'}},{dataset:{playIndex:'1'}}];
  f.ctx.$$=()=>buttons;f.ctx.playerQueue();f.audio.onended();assert.equal(f.state().index,1);
  buttons[0].onclick();assert.equal(f.state().index,0);assert.match(f.audio.src,/track\/11\/stream$/);
});

test('mixtapes update artwork and artist labels for each album without starting any download',async()=>{
  const f=fixture(),calls=[];f.ctx.POST=async(url,body)=>{calls.push(url);return {id:null,title:'Road mix',artist:'Mixtape',tracks:[{id:11,title:'First',artist:'Artist A',album:'Album A',album_id:20},{id:12,title:'Second',artist:'Artist B',album:'Album B',album_id:21}]};};
  await f.ctx.playerStartMix([11,12],'Road mix');assert.equal(f.nodes['#player-album'].textContent,'Artist A · Album A');assert.match(f.nodes['#player-cover'].src,/album\/20\?art=2$/);
  f.audio.onended();assert.equal(f.nodes['#player-album'].textContent,'Artist B · Album B');assert.match(f.nodes['#player-cover'].src,/album\/21\?art=2$/);assert.deepEqual(calls,['/playback/mixtape']);
});

test('Stop invalidates a pending mixtape play request',async()=>{
  const f=fixture();let finish;f.ctx.POST=()=>new Promise(resolve=>finish=resolve);const pending=f.ctx.playerStartMix([11],'Mix');f.ctx.playerStop();finish({tracks:[{id:11}]});await pending;assert.equal(f.audio.plays,0);assert.equal(f.state().tracks.length,0);
});

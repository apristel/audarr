const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');

test('background 401 during a 2FA session change cannot navigate away from recovery codes',async()=>{
  const f=fixture();f.ctx.fetch=async()=>({status:401});
  f.run('S.authTransition=true');
  await assert.rejects(f.run('GET("/stats")'),/Not logged in/);
  assert.equal(f.ctx.location.href,undefined);
  f.run('S.authTransition=false');
  await assert.rejects(f.run('GET("/stats")'),/Not logged in/);
  assert.equal(f.ctx.location.href,'/login');
});

test('navigation keeps protected recovery-code dialogs without looping or freezing',async()=>{
  const f=fixture();
  f.run('modalStack.push({_canClose:()=>false,remove(){throw Error("Must preserve recovery codes");}})');
  await f.run('route()');
  assert.equal(f.run('modalStack.length'),1);
  assert.match(f.nodes['#main'].innerHTML,/Page not found/);
});

function fixture() {
  const nodes={},timers=new Map(),events={},requests=[];let next=0;
  function node(id='') {
    return {id,isConnected:true,innerHTML:'',value:'',style:{},dataset:{},classList:{remove(){},add(){}},
      addEventListener(){},contains(child){return child===this.focus;},matches(){return false;},
      querySelector(s){return nodes[s]||null;},querySelectorAll(){return [];},
      cloneNode(){return node(id);},replaceWith(other){this.isConnected=false;nodes['#'+id]=other;}};
  }
  for(const id of ['main','q','qdrop','side','healthbtn'])nodes['#'+id]=node(id);
  const ctx=vm.createContext({console:{info(){}},location:{hash:'#/activity/queue'},navigator:{},
    document:{hidden:false,body:node(),documentElement:node(),activeElement:null,
      querySelector:s=>nodes[s]||null,querySelectorAll:()=>[],addEventListener:(n,f)=>events[n]=f},
    window:{addEventListener:(n,f)=>events[n]=f,scrollTo(){},getSelection:()=>''},
    MutationObserver:class {observe(){}},requestAnimationFrame(){},
    setTimeout:(fn,ms)=>{timers.set(++next,{fn,ms});return next;},clearTimeout:id=>timers.delete(id),setInterval(){},
    fetch:async(url,opts)=>{const key=url.replace('/api/v1','');requests.push([key,opts.method]);
      if(ctx.offline?.includes(key))throw Error('offline');
      return {ok:true,status:200,text:async()=>JSON.stringify(ctx.responses[key]??{})};}
  });
  ctx.responses={'/stats':{queue:0,blocked:0},'/health':[]};
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../web/core.js'),'utf8'),ctx);
  const run=s=>vm.runInContext(s,ctx);
  run('loadShared=async()=>{}; toast=()=>{};');
  return {ctx,nodes,timers,events,requests,run,
    tick:async(ms)=>{const entry=[...timers].find(([,t])=>ms===undefined||t.ms===ms);assert.ok(entry,'timer exists');timers.delete(entry[0]);await entry[1].fn();await new Promise(resolve=>setImmediate(resolve));}};
}

test('Activity badge appears, changes and disappears without a reload, independently of health failures',async()=>{
  const f=fixture();await f.run('pollStatus()');assert.doesNotMatch(f.nodes['#side'].innerHTML,/>Activity<span/);
  f.ctx.responses['/stats']={queue:2,blocked:1};f.ctx.offline=['/health'];
  await f.run('pollStatus()');assert.match(f.nodes['#side'].innerHTML,/Activity<span class="badge">3<\/span>/);
  f.ctx.responses['/stats']={queue:0,blocked:0};await f.run('pollStatus()');assert.doesNotMatch(f.nodes['#side'].innerHTML,/>Activity<span/);
});

test('successful mutations coalesce an immediate status check',async()=>{
  const f=fixture();await f.run('Promise.all([POST("/grab"),PUT("/album/monitor",{}),DEL("/queue/1")])');
  assert.equal(f.timers.size,1);f.ctx.responses['/stats']={queue:1};await f.tick(150);
  assert.match(f.nodes['#side'].innerHTML,/Activity<span class="badge">1/);
});

test('concurrent status checks share one request per endpoint',async()=>{
  const f=fixture();await f.run('Promise.all([pollStatus(),pollStatus(),pollStatus()])');
  assert.equal(f.requests.filter(([p])=>p==='/stats').length,1);
});

test('real Queue renderer follows download/import progress and empty queue without manual refresh',async()=>{
  const f=fixture();
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../web/activity.js'),'utf8'),f.ctx);
  f.ctx.responses['/queue']=[];await f.run('route()');assert.match(f.nodes['#main'].innerHTML,/Queue is empty/);
  f.ctx.responses['/queue']=[{id:1,artist_id:1,album_id:1,title:'Release',status:'queued',progress:0}];
  for(const [status,progress] of [['queued',0],['downloading',57],['importing',100]]) {
    Object.assign(f.ctx.responses['/queue'][0],{status,progress});await f.run('refreshLivePage()');
    assert.match(f.nodes['#main'].innerHTML,new RegExp(progress+'%'));
    assert.match(f.nodes['#main'].innerHTML,new RegExp(status,'i'));
  }
  f.ctx.responses['/queue']=[];await f.run('refreshLivePage()');assert.match(f.nodes['#main'].innerHTML,/Queue is empty/);
});

test('artist changes invalidate cached global search results',async()=>{
  const f=fixture();f.run('S.artists=[{id:1,name:"Old"}]');await f.run('POST("/artist",{})');assert.equal(f.run('S.artists'),null);
});

test('switching playlists ignores the previous response and clearing a selection cancels a pending view',async()=>{
  const f=fixture();
  for(const id of ['yt-import','yt-connect','yt-playlist','yt-content'])f.nodes['#'+id]={innerHTML:''};
  f.ctx.responses['/music/youtube']={connected:false,collections:[]};
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../web/music.js'),'utf8'),f.ctx);
  f.run('youtubeTracks=(el,data)=>el.innerHTML=data.title');f.ctx.location.hash='#/youtube';await f.run('route()');
  const fetch=f.ctx.fetch;let finish;
  f.ctx.fetch=async(url,opts)=>url.endsWith('/collections/1') ? new Promise(resolve=>finish=()=>resolve({ok:true,text:async()=>JSON.stringify({title:'Old playlist'})})) : fetch(url,opts);
  f.ctx.responses['/music/collections/2']={title:'New playlist'};
  const change=f.nodes['#yt-playlist'].onchange;
  const old=change({target:{value:'1'}});await change({target:{value:'2'}});finish();await old;
  assert.equal(f.nodes['#yt-content'].innerHTML,'New playlist');
  const pending=change({target:{value:'1'}});await change({target:{value:''}});finish();await pending;
  assert.equal(f.nodes['#yt-content'].innerHTML,'');
});

test('ripping station updates preserve the exact unsaved options section',async()=>{
  const f=fixture();let retained=null;
  const section={unsaved:'http://my-edited-station:8690',replaceWith(old){retained=old;}};
  f.nodes['[data-act="rip-opts"]']={closest:()=>section};
  f.ctx.responses['/rip']={agents:[],recent:[]};f.run('S.config={rip:{}}');
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../web/rip.js'),'utf8'),f.ctx);
  f.ctx.location.hash='#/rip';await f.run('route()');
  f.ctx.responses['/rip'].recent=[{id:1,state:'done',chosen:'{}',updated:1}];
  await f.run('refreshLivePage()');assert.equal(retained,section);assert.equal(retained.unsaved,'http://my-edited-station:8690');
  assert.match(f.nodes['#main'].innerHTML,/Recent rips/);
});

test('queue live updates pause for a dialog or input, recover, and leave unchanged rows intact',async()=>{
  const f=fixture();f.ctx.responses['/queue']=[];
  f.run('page(/^\\/activity\\/queue$/,async(m,el)=>{const data=await GET("/queue");if(acceptPageData(el,data))el.innerHTML=JSON.stringify(data);})');
  await f.run('route()');const main=f.nodes['#main'];assert.equal(main.innerHTML,'[]');
  f.ctx.responses['/queue']=[{status:'downloading',progress:42}];
  f.run('modalStack.push({})');await f.run('refreshLivePage()');assert.equal(main.innerHTML,'[]');
  f.run('modalStack.pop()');main.focus={matches:()=>true};f.ctx.document.activeElement=main.focus;
  await f.run('refreshLivePage()');assert.equal(main.innerHTML,'[]');
  f.ctx.document.activeElement=null;await f.run('refreshLivePage()');assert.match(main.innerHTML,/42/);
  main.innerHTML='same nodes and selection';await f.run('refreshLivePage()');assert.equal(main.innerHTML,'same nodes and selection');
  f.ctx.offline=['/queue'];await f.run('refreshLivePage()');assert.equal(main.innerHTML,'same nodes and selection');
  f.ctx.offline=[];f.ctx.responses['/queue']=[];await f.run('refreshLivePage()');assert.equal(main.innerHTML,'[]');
});

test('navigation isolates late responses, including navigation to an unknown page',async()=>{
  const f=fixture();let finish;f.ctx.wait=new Promise(resolve=>finish=resolve);
  f.run('page(/^\\/activity\\/queue$/,async(m,el)=>{await wait;el.innerHTML="old page";})');
  const opening=f.run('route()');await new Promise(resolve=>setImmediate(resolve));
  const old=f.nodes['#main'];f.ctx.location.hash='#/unknown';await f.run('route()');finish();await opening;
  assert.equal(old.isConnected,false);assert.match(f.nodes['#main'].innerHTML,/Page not found/);
});

test('background requests serialize and a requested manual refresh runs afterward',async()=>{
  const f=fixture();let finish;f.ctx.wait=Promise.resolve();
  f.run('var renders=0;page(/^\\/activity\\/queue$/,async(m,el)=>{renders++;await wait;el.innerHTML=String(renders);})');
  await f.run('route()');f.ctx.wait=new Promise(resolve=>finish=resolve);
  const pending=f.run('refreshLivePage()');await f.run('refreshLivePage()');await f.run('refreshPage()');
  assert.equal(f.run('renders'),2);finish();await pending;await new Promise(resolve=>setImmediate(resolve));assert.equal(f.run('renders'),3);
});

test('command completion survives a network interruption and refreshes badge data',async()=>{
  const f=fixture();f.ctx.offline=['/command/3'];f.run('var done=0;watchCommand(3,"Search",()=>done++)');
  await f.tick(1200);assert.equal(f.run('done'),0);f.ctx.offline=[];
  f.ctx.responses['/command/3']={status:'completed'};await f.tick(4000);
  assert.equal(f.run('done'),1);await f.tick(150);assert.ok(f.requests.some(([p])=>p==='/stats'));
});

test('restoring focus or visibility schedules fresh data and settings are excluded from background renders',async()=>{
  const f=fixture();f.events.focus();assert.equal(f.timers.size,1);f.ctx.document.hidden=true;
  f.events.visibilitychange();assert.equal(f.timers.size,1);f.ctx.document.hidden=false;f.events.visibilitychange();
  f.run('var renders=0;currentRender=async()=>renders++');
  f.ctx.location.hash='#/settings/general';await f.run('refreshLivePage()');assert.equal(f.run('renders'),0);
  f.ctx.location.hash='#/system/tasks';await f.run('refreshLivePage()');assert.equal(f.run('renders'),1);
});

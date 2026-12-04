const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const core=fs.readFileSync(path.join(__dirname,'../web/core.js'),'utf8');
const source=fs.readFileSync(path.join(__dirname,'../web/buddies.js'),'utf8');
function fixture(){
  const nodes={},pages=[],timers=[],requests=[],toasts=[],modals=[];
  const element=()=>({innerHTML:'',textContent:'',value:'',style:{},dataset:{},isConnected:true,disabled:false,checked:false,focus(){},select(){}});
  nodes['#main']=element();nodes['#side']=element();
  const ctx=vm.createContext({console:{info(){}},B:'',ACT:{},PAGES:[],location:{hash:'#/buddies'},
    S:{config:{buddies:{enabled:false}},roots:[{id:1,path:'/music'}],profiles:[{id:1,name:'Any'}],mprofiles:[{id:1,name:'Albums'}]},
    window:{},document:{hidden:false,documentElement:{dataset:{}}},navigator:{clipboard:{writeText:async()=>{}}},modalStack:[],
    esc:s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])),
    icon:()=>'',initials:s=>s.slice(0,1),size:String,store:()=>null,
    $:(s,el)=>el?(el.nodes||(el.nodes={}))[s]||((el.nodes||(el.nodes={}))[s]=element()):nodes[s],
    $$:(s,el)=>{
      if(s==='[data-buddy-share]:checked')return el.checkedArtists||[];
      if(s==='[data-buddy-share]:checked:not(:disabled)')return [];
      return [];
    },
    page:(rx,fn)=>pages.push({rx,fn}),setTimeout:fn=>timers.push(fn),
    toast:(text,kind)=>toasts.push({text,kind}),
    formHtml:()=>'',readForm:()=>({root_folder_id:'1',quality_profile_id:'1',metadata_profile_id:'1'}),
    GET:async url=>{requests.push(['GET',url]);if(ctx.fail)throw Error('Offline');return url==='/artist'?[{id:1,name:'Artist'}]:{buddies:[],transfers:[]};},
    POST:async(url,body)=>{requests.push(['POST',url,body]);if(ctx.fail)throw Error('Offline');return {id:1};},
    PUT:async(url,body)=>{requests.push(['PUT',url,body]);if(ctx.fail)throw Error('Offline');return {id:1};},
    DEL:async()=>({ok:true}),
    modal:(title,html,opts)=>{
      const m=element();m.title=title;m.innerHTML=html;m.options=opts;m.nodes={};
      if(html.includes('id="buddy-name"'))m.nodes['#buddy-name']={...element(),value:'My friend'};
      modals.push(m);ctx.modalStack.push(m);return m;
    },
    closeModal:m=>{m.isConnected=false;ctx.modalStack=ctx.modalStack.filter(x=>x!==m);},
    advanceModal:(m,next)=>{ctx.closeModal(m);return next();}
  });
  vm.runInContext(core.slice(core.indexOf('const NAV ='),core.indexOf("try { console.info('%c♪ Audarr")),ctx);
  vm.runInContext(source,ctx);
  return {ctx,nodes,pages,timers,requests,toasts,modals,run:s=>vm.runInContext(s,ctx),
    render:()=>pages.find(p=>p.rx.test('/buddies')).fn([],nodes['#main'],false)};
}
test('Buddies navigation is hidden by default and follows the saved setting immediately',()=>{
  const f=fixture();f.run('renderNav()');assert.doesNotMatch(f.nodes['#side'].innerHTML,/>Buddies</);
  f.ctx.S.config.buddies.enabled=true;f.run('renderNav()');assert.match(f.nodes['#side'].innerHTML,/>Buddies</);
  f.ctx.S.config.buddies.enabled=false;f.run('renderNav()');assert.doesNotMatch(f.nodes['#side'].innerHTML,/>Buddies</);
});
test('opening a disabled Buddies URL makes no remote or local buddy request',async()=>{
  const f=fixture();await f.render();assert.match(f.nodes['#main'].innerHTML,/Audarr Buddies is off/);assert.equal(f.requests.length,0);
});
test('sharing defaults to nothing, and whole-library sharing sends an explicit per-buddy choice',async()=>{
  const f=fixture();await f.ctx.buddyPolicy(null,false);const m=f.modals[0];assert.match(m.innerHTML,/Nothing yet<\/option>/);
  assert.match(m.innerHTML,/<option value="none" selected>/);
  m.nodes['#buddy-scope'].value='all';await m.nodes['#buddy-policy-save'].onclick({currentTarget:{}});
  const request=f.requests.find(r=>r[0]==='POST');assert.equal(request[1],'/buddies/invite');
  assert.equal(request[2].share_all,true);assert.equal(request[2].artist_ids.length,0);
});
test('selected artists update only the chosen buddy, never monitoring or search commands',async()=>{
  const f=fixture();await f.ctx.buddyPolicy({id:7,name:'Friend',share_all:0,artist_ids:[1]},false);
  const m=f.modals[0];m.nodes['#buddy-scope'].value='artists';m.checkedArtists=[{dataset:{buddyShare:'1'}}];
  await m.nodes['#buddy-policy-save'].onclick({currentTarget:{}});
  const request=f.requests.find(r=>r[0]==='PUT');assert.equal(request[1],'/buddies/7');
  assert.equal(request[2].share_all,false);assert.deepEqual(Array.from(request[2].artist_ids),[1]);
  assert.ok(!f.requests.some(r=>/monitor|command|release/.test(r[1])));
});
test('an empty selected-artist choice cannot accidentally share everything',async()=>{
  const f=fixture();await f.ctx.buddyPolicy(null,false);const m=f.modals[0];m.nodes['#buddy-scope'].value='artists';
  await m.nodes['#buddy-policy-save'].onclick({currentTarget:{}});
  assert.ok(!f.requests.some(r=>r[0]==='POST'));assert.match(m.nodes['#buddy-policy-message'].innerHTML,/Choose at least one artist/);
});
test('failed sharing saves retain the dialog and choices for retry',async()=>{
  const f=fixture();await f.ctx.buddyPolicy(null,false);const m=f.modals[0];m.nodes['#buddy-scope'].value='all';f.ctx.fail=true;
  const button={};await m.nodes['#buddy-policy-save'].onclick({currentTarget:button});
  assert.equal(m.isConnected,true);assert.equal(button.disabled,false);assert.equal(m.nodes['#buddy-scope'].value,'all');
  assert.match(m.nodes['#buddy-policy-message'].innerHTML,/Offline/);
});
test('leaving the page during artist loading cannot open a stale sharing dialog',async()=>{
  const f=fixture();let finish;f.ctx.GET=()=>new Promise(resolve=>finish=resolve);
  const opening=f.ctx.buddyPolicy(null,false);f.nodes['#main'].isConnected=false;finish([]);await opening;
  assert.equal(f.modals.length,0);
});
test('connection status retries after a temporary error and stops polling after navigation',async()=>{
  const f=fixture();f.ctx.S.config.buddies.enabled=true;f.ctx.fail=true;await f.render();
  assert.match(f.nodes['#main'].nodes['#buddy-connections'].innerHTML,/Offline/);
  assert.equal(f.timers.length,1);f.ctx.fail=false;await f.timers.shift()();assert.equal(f.timers.length,1);
  f.ctx.location.hash='#/';await f.timers.shift()();assert.equal(f.timers.length,0);
});
test('rendering an empty connected page never starts a transfer or shares any music',async()=>{
  const f=fixture();f.ctx.S.config.buddies.enabled=true;await f.render();
  assert.ok(f.requests.every(r=>r[0]==='GET'));assert.match(f.nodes['#main'].innerHTML,/You control every connection/);
});

test('creating and joining require a private buddy name before submitting',async()=>{
  for(const joining of [false,true]){
    const f=fixture();await f.ctx.buddyPolicy(null,joining);const m=f.modals[0];
    m.nodes['#buddy-name'].value='  ';m.nodes['#buddy-scope'].value='none';
    await m.nodes['#buddy-policy-save'].onclick({currentTarget:{}});
    assert.ok(!f.requests.some(r=>r[0]==='POST'));
    assert.match(m.nodes['#buddy-policy-message'].innerHTML,/Enter a buddy name/);
    m.nodes['#buddy-name'].value='  Office laptop  ';
    if(joining)m.nodes['#buddy-invite-code']={value:'invitation'};
    await m.nodes['#buddy-policy-save'].onclick({currentTarget:{}});
    const request=f.requests.find(r=>r[0]==='POST');
    assert.equal(request[1],joining?'/buddies/join':'/buddies/invite');
    assert.equal(request[2].name,'Office laptop');
  }
});

test('rename changes only the selected connection name and updates immediately',async()=>{
  const f=fixture();let saved;
  f.ctx.PUT=async(url,body)=>{f.requests.push(['PUT',url,body]);return {id:7,name:body.name};};
  f.ctx.buddyRename({id:7,name:'Old name'},result=>saved=result);
  const m=f.modals[0];m.nodes['#buddy-name'].value='  Sam’s NAS  ';
  await m.nodes['#buddy-name-save'].onclick();
  assert.equal(f.requests[0][1],'/buddies/7/name');
  assert.deepEqual(Object.keys(f.requests[0][2]),['name']);
  assert.equal(saved.name,'Sam’s NAS');assert.equal(m.isConnected,false);
});

test('failed renames keep the name and dialog ready for retry',async()=>{
  const f=fixture();f.ctx.buddyRename({id:7,name:'Old name'});const m=f.modals[0];
  m.nodes['#buddy-name'].value='Living room';f.ctx.fail=true;
  await m.nodes['#buddy-name-save'].onclick();
  assert.equal(m.isConnected,true);assert.equal(m.nodes['#buddy-name'].value,'Living room');
  assert.equal(m.nodes['#buddy-name-save'].disabled,false);
  assert.match(m.nodes['#buddy-name-message'].textContent,/Offline/);
});

const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');

function fixture() {
  const requests=[], releases=[], finished=[];
  const ctx=vm.createContext({ACT:{},page(){},store:()=>({}),window:{},B:'',esc:String,icon:()=>'',
    size:()=>'',qpill:()=>'',toast(){},refreshPage:()=>finished.push('refresh'),modalStack:[],
    setTimeout,clearTimeout,document:{addEventListener(){}},
    GET:async url=>url.startsWith('/album/') ? {id:+url.split('/').pop(),title:'Album',artist_name:'Artist',tracks:[],extra_files:[],history:[]} :
      {releases:[{title:'Test release',approved:true,size:100,quality:'flac',score:100,rejections:[],download_url:'https://example.test/nzb'}],errors:[]},
    POST:async(url,body)=>{requests.push({url,body});if(ctx.fail)throw new Error('Client unavailable');return {ok:true};}
  });
  function element() {return {value:'',checked:false,disabled:false,innerHTML:'',textContent:''};}
  ctx.$=(selector,m)=>m.nodes[selector] || (m.nodes[selector]=element());
  ctx.$$=(selector,m)=>{
    if(selector==='[data-song]') return m.songInputs=Array.from(ctx.$('#songrows',m).innerHTML.matchAll(/data-song="(\d+)"[^>]*?(checked)?[^>]*>/g),match=>({dataset:{song:match[1]},checked:/checked/.test(match[0])}));
    if(selector==='[data-song-album]')return m.albumButtons=Array.from(m.html.matchAll(/data-song-album="(\d+)"/g),match=>({dataset:{songAlbum:match[1]},disabled:false}));
    return [];
  };
  ctx.modal=(title,html,options={})=>{
    const m={title,html,options,nodes:{},isConnected:true,_onClose:options.onClose,querySelectorAll:()=>[],
      remove(){this.isConnected=false;}};
    ctx.modalStack.push(m);return m;
  };
  const core=fs.readFileSync(path.join(__dirname,'../web/core.js'),'utf8');
  vm.runInContext(core.slice(core.indexOf('function closeModal('),core.indexOf("document.addEventListener('keydown'")),ctx);
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../web/library.js'),'utf8'),ctx);
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../web/music.js'),'utf8'),ctx);
  return {ctx,requests,finished,top:()=>ctx.modalStack.at(-1),count:()=>ctx.modalStack.length,
    done:()=>finished.push('done'),releases};
}
const songs=[{id:1,title:'One',album:'First',album_id:10},{id:2,title:'Two',album:'First',album_id:10},{id:3,title:'Three',album:'Second',album_id:20}];
const settle=()=>new Promise(resolve=>setImmediate(resolve));
async function selectAndReview(f,ids) {
  const m=f.top();
  for(const input of m.songInputs) if(ids.includes(+input.dataset.song)){input.checked=true;input.onchange();}
  const button=f.ctx.$('#songs-review',m);await button.onclick({currentTarget:button});await settle();
}
async function grab(f) {
  const m=f.top(),b={dataset:{i:'0'},closest:()=>m};
  await f.ctx.ACT['rel-grab'](b);await settle();return b;
}

test('forward steps do not finish a flow; explicit close runs completion once after removal',()=>{
  const f=fixture();let first;
  const m=f.ctx.modal('First','',{onClose:()=>{assert.equal(m.isConnected,false);first=true;}});
  const next=f.ctx.advanceModal(m,()=>f.ctx.modal('Next','',{onClose:f.done}));
  assert.equal(first,undefined);assert.equal(f.count(),1);
  f.ctx.closeModal(next);f.ctx.closeModal(next);
  assert.deepEqual(f.finished,['done']);assert.equal(f.count(),0);
});

test('single album skips review, replaces its picker and preserves song choices on Back',async()=>{
  const f=fixture();f.ctx.chooseSongs(songs,'Artist',{onDone:f.done});
  const previous=f.top();f.ctx.$('#songfilter',previous).value='One';
  await selectAndReview(f,[1]);
  assert.equal(f.count(),1);assert.equal(previous.isConnected,false);
  assert.deepEqual(Array.from(f.top()._trackIds),[1]);
  f.ctx.$('#album-flow-back',f.top()).onclick();
  assert.equal(f.count(),1);assert.match(f.top().title,/Choose songs/);
  assert.equal(f.ctx.$('#songfilter',f.top()).value,'One');
  assert.equal(f.top().songInputs.find(i=>i.dataset.song==='1').checked,true);
  assert.deepEqual(f.finished,[]);
});

test('successful song grab closes the completed flow and sends only selected track IDs',async()=>{
  const f=fixture();f.ctx.chooseSongs(songs,'Artist',{onDone:f.done});await selectAndReview(f,[1]);await grab(f);
  assert.equal(f.count(),0);assert.deepEqual(f.finished,['done']);
  assert.equal(f.requests.length,1);assert.equal(f.requests[0].url,'/release');
  assert.deepEqual(Array.from(f.requests[0].body.track_ids),[1]);
});

test('failed grab leaves release choices open and permits retry',async()=>{
  const f=fixture();f.ctx.chooseSongs(songs,'Artist',{onDone:f.done});await selectAndReview(f,[1]);f.ctx.fail=true;
  const m=f.top(),b={dataset:{i:'0'},closest:()=>m};
  await assert.rejects(f.ctx.ACT['rel-grab'](b),/Client unavailable/);
  assert.equal(b.disabled,false);assert.equal(f.count(),1);assert.equal(f.top(),m);assert.deepEqual(f.finished,[]);
});

test('multiple albums return to remaining choices and close after the final request',async()=>{
  const f=fixture();f.ctx.chooseSongs(songs,'Artist',{onDone:f.done});await selectAndReview(f,[1,3]);
  assert.equal(f.count(),1);assert.match(f.top().title,/Review selected/);
  await f.top().albumButtons[0].onclick();await settle();assert.equal(f.count(),1);
  await grab(f);assert.equal(f.count(),1);assert.match(f.top().html,/Sent to download client/);
  assert.equal(f.top().albumButtons.length,1);assert.equal(f.requests.length,1);
  await f.top().albumButtons[0].onclick();await settle();await grab(f);
  assert.equal(f.count(),0);assert.equal(f.requests.length,2);assert.deepEqual(f.finished,['done']);
});

test('closing during an album request cannot reopen a cancelled flow',async()=>{
  const f=fixture();let resolve;f.ctx.GET=()=>new Promise(r=>{resolve=r;});
  const previous=f.ctx.modal('Songs','',{onClose:f.done});
  const opening=f.ctx.albumModal(10,'search',[1],{replace:previous});f.ctx.closeModal(previous);
  resolve({id:10});await opening;
  assert.equal(f.count(),0);assert.deepEqual(f.finished,['done']);
});

test('a completed grab cannot reopen remaining dialogs after the user closes the flow',async()=>{
  const f=fixture();f.ctx.chooseSongs(songs,'Artist',{onDone:f.done});await selectAndReview(f,[1,3]);
  await f.top().albumButtons[0].onclick();await settle();
  let resolve;f.ctx.POST=()=>new Promise(r=>{resolve=r;});
  const m=f.top(),b={dataset:{i:'0'},closest:()=>m};
  const sending=f.ctx.ACT['rel-grab'](b);f.ctx.closeModal(m);resolve({ok:true});await sending;
  assert.equal(f.count(),0);assert.deepEqual(f.finished,['done']);
});

test('album interactive shortcut switches the existing dialog to whole-album releases',async()=>{
  const f=fixture();const m=await f.ctx.albumModal(10,'history');
  assert.match(m.options.footerLeft,/Choose songs to download/);
  assert.match(m.options.footerLeft,/Automatic search · whole album/);
  assert.match(m.options.footerLeft,/Interactive search · whole album/);
  f.ctx.$('#album-interactive',m).onclick();await settle();
  assert.equal(f.count(),1);assert.equal(f.top(),m);
  assert.match(f.ctx.$('#altab',m).innerHTML,/Whole album: choose a release to download all songs/);
  assert.equal(m._trackIds,null);
});

test('automatic album search closes only after acceptance and permits retry on failure',async()=>{
  const f=fixture(),m=f.ctx.modal('Album','');
  const b={dataset:{id:'10'},closest:()=>m};let resolve;
  f.ctx.command=()=>new Promise(r=>{resolve=r;});
  const pending=f.ctx.ACT['al-search'](b);
  assert.equal(b.disabled,true);assert.equal(f.count(),1);
  resolve({id:1});await pending;assert.equal(f.count(),0);
  const retry=f.ctx.modal('Album','');b.closest=()=>retry;
  f.ctx.command=async()=>{throw new Error('Unavailable');};
  await assert.rejects(f.ctx.ACT['al-search'](b),/Unavailable/);
  assert.equal(b.disabled,false);assert.equal(f.count(),1);
});

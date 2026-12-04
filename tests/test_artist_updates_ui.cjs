const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');

function fixture() {
  const timers=new Map(),pages=[];let next=0,reads=0,writes=0;
  const el={isConnected:true,set innerHTML(value){this.html=value;writes++;}};
  const ctx=vm.createContext({libraryOnly:()=>false,ACT:{},window:{},B:'',location:{hash:'#/artist/7'},document:{hidden:false},modalStack:[],
    page:(rx,fn)=>pages.push({rx,fn}),store:()=>({}),$:()=>null,
    esc:String,icon:()=>'',tbtn:()=>'',monBtn:()=>'',size:String,progress:()=>'',fdate:String,qpill:()=>'',albumImg:()=>'',spill:s=>s,
    setTimeout:fn=>{timers.set(++next,fn);return next;},clearTimeout:id=>timers.delete(id),
    GET:async()=>{reads++;if(ctx.failure)throw new Error('Offline');return JSON.parse(JSON.stringify(ctx.artist));}
  });
  ctx.artist={id:7,name:'Artist',statistics:{tracks:10,tracks_have:0,size:0},albums:[{id:1,title:'Album',album_type:'Album',secondary_types:[],status:'missing',monitored:1}],status:'ready'};
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../web/library.js'),'utf8'),ctx);
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../web/library-care.js'),'utf8'),ctx);
  const render=pages.find(p=>p.rx.test('/artist/7')).fn;
  ctx.currentRender=()=>render(['','7'],el,true);
  return {ctx,el,timers,start:()=>render(['','7'],el,false),
    tick:async()=>{const entry=timers.entries().next().value;assert.ok(entry,'poll remains scheduled');timers.delete(entry[0]);await entry[1]();},
    reads:()=>reads,writes:()=>writes};
}

test('artist page follows queued, downloading, importing and finished albums without manual refresh',async()=>{
  const f=fixture();await f.start();
  for(const status of ['queued','downloading','importing']) {
    f.ctx.artist.albums[0].download_status=status;await f.tick();assert.match(f.el.html,new RegExp('<td>'+status+'</td>'));
  }
  f.ctx.artist.albums[0].download_status=null;f.ctx.artist.albums[0].status='downloaded';
  f.ctx.artist.statistics.tracks_have=10;await f.tick();
  assert.match(f.el.html,/<td>downloaded<\/td>/);assert.equal(f.ctx.window._artist.statistics.tracks_have,10);
});

test('unchanged artist data does not replace the page',async()=>{
  const f=fixture();await f.start();await f.tick();await f.tick();
  assert.equal(f.reads(),3);assert.equal(f.writes(),1);
});

test('dialogs and hidden tabs pause updates and resume after they clear',async()=>{
  const f=fixture();await f.start();f.ctx.modalStack.push({});await f.tick();await f.tick();
  assert.equal(f.reads(),1);f.ctx.modalStack.pop();f.ctx.document.hidden=true;await f.tick();assert.equal(f.reads(),1);
  f.ctx.document.hidden=false;f.ctx.artist.albums[0].download_status='queued';await f.tick();
  assert.equal(f.reads(),2);assert.match(f.el.html,/<td>queued<\/td>/);
});

test('a temporary request failure retains the page and retries',async()=>{
  const f=fixture();await f.start();f.ctx.failure=true;await f.tick();assert.equal(f.writes(),1);
  f.ctx.failure=false;f.ctx.artist.albums[0].download_status='downloading';await f.tick();assert.equal(f.writes(),2);
});

test('leaving an artist stops polling and ignores an outstanding response',async()=>{
  const f=fixture();await f.start();let resolve;
  f.ctx.GET=()=>new Promise(r=>{resolve=r;});const pending=f.tick();
  f.ctx.location.hash='#/youtube';resolve(f.ctx.artist);await pending;
  assert.equal(f.writes(),1);assert.equal(f.timers.size,0);
});

test('a stale artist response cannot overwrite a newer refresh',async()=>{
  const f=fixture();await f.start();let resolve;
  const old=JSON.parse(JSON.stringify(f.ctx.artist));
  f.ctx.GET=()=>new Promise(r=>{resolve=r;});const pending=f.tick();
  f.ctx.GET=async()=>{const fresh=JSON.parse(JSON.stringify(old));fresh.albums[0].download_status='importing';return fresh;};
  await f.ctx.currentRender();resolve(old);await pending;
  assert.match(f.el.html,/<td>importing<\/td>/);assert.equal(f.writes(),2);
});

test('re-entering the same artist replaces the old poll rather than creating duplicates',async()=>{
  const f=fixture();await f.start();await f.start();assert.equal(f.timers.size,1);await f.tick();assert.equal(f.timers.size,1);
});

test('artist monitor toggle handles mixed, all-monitored and empty collections without starting searches',async()=>{
  const f=fixture(),writes=[];f.ctx.toast=()=>{};f.ctx.refreshPage=async()=>{};
  f.ctx.PUT=async(url,body)=>{writes.push({url,body:JSON.parse(JSON.stringify(body))});};
  f.ctx.command=()=>{throw Error('Monitoring must not enqueue a search');};
  f.ctx.window._artist={id:7,albums:[{monitored:1},{monitored:0}]};
  const button={disabled:false};await f.ctx.ACT['ar-monevery'](button);
  assert.equal(writes[0].body.albums,'all');assert.equal(button.disabled,false);
  f.ctx.window._artist.albums[1].monitored=1;await f.ctx.ACT['ar-monevery'](button);
  assert.equal(writes[1].body.albums,'none');
  f.ctx.window._artist.albums=[];await f.ctx.ACT['ar-monevery'](button);assert.equal(writes.length,2);
});

test('failed monitoring changes leave the artist unchanged and permit retry',async()=>{
  const f=fixture();f.ctx.window._artist={id:7,albums:[{monitored:1}]};
  f.ctx.PUT=async()=>{throw Error('Offline');};const button={disabled:false};
  await assert.rejects(f.ctx.ACT['ar-monevery'](button),/Offline/);
  assert.equal(button.disabled,false);assert.equal(f.ctx.window._artist.albums[0].monitored,1);
});

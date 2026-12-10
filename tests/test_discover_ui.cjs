const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');

function feed(overrides={}) {
  return Object.assign({similar:[],playlist:[],adventurous:[],hidden:[],custom_seeds:[],seeds:[],library_count:0,playlist_count:0,connected:false,refreshing:false,errors:0,updated:0},overrides);
}
function fixture(data) {
  const nodes={},timers=new Map(),requests=[],pages=[];let id=0,writes=0;
  const el={isConnected:true,set innerHTML(value){this.html=value;writes++;}};
  const ctx=vm.createContext({B:'',S:{},location:{hash:'#/discover'},document:{hidden:false},modalStack:[],
    esc:String,initials:()=>'',icon:()=>'',toast(){},page:(_rx,fn)=>pages.push(fn),
    $:selector=>nodes[selector]||(nodes[selector]={disabled:false}),$$:()=>[],
    setTimeout:fn=>{timers.set(++id,fn);return id;},clearTimeout:key=>timers.delete(key),
    GET:async()=>data,POST:async(url,body)=>{requests.push({url,body});return data;},
    addArtistModal:()=>{throw Error('Browsing must not add an artist');}
  });
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../web/discover.js'),'utf8'),ctx);
  return {ctx,el,nodes,timers,requests,start:()=>pages[0](null,el),writes:()=>writes};
}

test('disconnected users see a useful connect/import invitation, with no sign-in requirement',async()=>{
  const f=fixture(feed());await f.start();
  assert.match(f.el.html,/Connect or import/);assert.match(f.el.html,/Shape your mix/);
  assert.match(f.el.html,/Discover also works from your library/);assert.equal(f.requests.length,0);
});

test('saved playlists remain discoverable while Google is disconnected',async()=>{
  const f=fixture(feed({playlist_count:1,playlist:[{key:'a',name:'New Artist',reason:'In Favorites'}]}));await f.start();
  assert.match(f.el.html,/New Artist/);assert.match(f.el.html,/In Favorites/);assert.doesNotMatch(f.el.html,/Connect or import/);
});

test('connected users with no saved collections get an Open YouTube Music invitation',async()=>{
  const f=fixture(feed({connected:true}));await f.start();assert.match(f.el.html,/Open YouTube Music/);assert.doesNotMatch(f.el.html,/Connect or import/);
});

test('a late response does not replace the page after navigation',async()=>{
  const f=fixture(feed());let resolve;f.ctx.GET=()=>new Promise(r=>{resolve=r;});
  const pending=f.start();const initial=f.writes();f.ctx.location.hash='#/youtube';resolve(feed());await pending;assert.equal(f.writes(),initial);
});

test('Fresh mix remains usable when the server returns an unchanged cached feed',async()=>{
  const f=fixture(feed());await f.start();await f.nodes['#discover-refresh'].onclick();assert.equal(f.nodes['#discover-refresh'].disabled,false);
});

test('refreshing recommendations retry after a transient polling failure',async()=>{
  const f=fixture(feed({refreshing:true}));await f.start();assert.equal(f.timers.size,1);
  f.ctx.GET=async()=>{throw Error('Offline');};const [id,tick]=f.timers.entries().next().value;f.timers.delete(id);await tick();
  assert.equal(f.timers.size,1);assert.equal(f.writes(),2);
});

test('opening a feed never sends an artist, monitor or download command',async()=>{
  const f=fixture(feed({similar:[{key:'a',name:'Artist',mbid:'abc',reason:'Because you like Another'}]}));await f.start();
  assert.match(f.el.html,/Explore Artist/);assert.equal(f.requests.length,0);
});

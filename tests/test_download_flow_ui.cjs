const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');

function fixture() {
  const requests=[], releases=[], finished=[];
  const ctx=vm.createContext({libraryOnly:()=>false,ACT:{},page(){},store:()=>({}),window:{},B:'',esc:String,icon:()=>'',
    size:()=>'',qpill:()=>'',albumImg:()=>'<img alt="">',toast(){},refreshPage:()=>finished.push('refresh'),modalStack:[],
    setTimeout,clearTimeout,document:{addEventListener(){}},
    GET:async url=>url.startsWith('/album/') ? {id:+url.split('/').pop(),title:'Album',artist_name:'Artist',tracks:[],extra_files:[],history:[]} :
      {releases:[{title:'Test release',approved:true,size:100,quality:'flac',score:100,rejections:[],download_url:'https://example.test/nzb'}],errors:[]},
    POST:async(url,body)=>{requests.push({url,body});if(ctx.fail)throw new Error('Client unavailable');return {ok:true};}
  });
  function element() {return {value:'',checked:false,disabled:false,innerHTML:'',textContent:'',focus(){}};}
  ctx.$=(selector,m)=>m.nodes[selector] || (m.nodes[selector]=element());
  ctx.$$=(selector,m)=>{
    if(selector==='[data-song]') return m.songInputs=Array.from(ctx.$('#songrows',m).innerHTML.matchAll(/data-song="(\d+)"[^>]*?(checked)?[^>]*>/g),match=>({dataset:{song:match[1]},checked:/checked/.test(match[0])}));
    if(selector==='[data-song-album]')return m.albumButtons=Array.from(m.html.matchAll(/data-song-album="(\d+)"/g),match=>({dataset:{songAlbum:match[1]},disabled:false}));
    const yt={'[data-yt-pick]':['#yt-tracks','ytPick','data-yt-pick'],'[data-yt-artist]':['#yt-tracks','ytArtist','data-yt-artist'],
      '[data-yt-add]':['#yt-artist-results','ytAdd','data-yt-add'],'[data-yt-match]':['#yt-song-results','ytMatch','data-yt-match']};
    if(yt[selector]) {
      const [node,key,attr]=yt[selector];
      return m[key]=Array.from(ctx.$(node,m).innerHTML.matchAll(new RegExp(attr+'="(\\d+)"','g')),match=>({dataset:{[key]:match[1]},checked:false}));
    }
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
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../web/library-care.js'),'utf8'),ctx);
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

const playlist=()=>({id:3,title:'Favorites',updated:1,tracks:[
  {title:'One',artists:['Artist'],album:'',matches:[]},
  {title:'A music video without artist details',artists:[],album:'',matches:[]}
]});
function playlistView(f) {
  const el={nodes:{},isConnected:true};f.ctx.youtubeTracks(el,playlist());return el;
}

test('all playlist songs are selectable before matching, including missing artist details',()=>{
  const f=fixture(),el=playlistView(f);let finding;
  f.ctx.youtubeFindArtist=(...args)=>{finding=args;};
  assert.doesNotMatch(f.ctx.$('#yt-tracks',el).innerHTML,/disabled/);
  f.ctx.$('#yt-filter',el).value='music video';f.ctx.$('#yt-pick',el).onclick();
  assert.match(f.ctx.$('#yt-selected',el).textContent,/1 selected.*1 need matching/);
  f.ctx.$('#yt-review',el).onclick();assert.equal(finding[0].title,'A music video without artist details');
  assert.equal(f.requests.length,0);
});

test('adding an artist rematches selected playlist songs and continues without navigation',async()=>{
  const f=fixture(),el=playlistView(f);let finding,reviewed;
  f.ctx.youtubeFindArtist=(...args)=>{finding=args;};
  f.ctx.reviewSongs=rows=>{reviewed=rows;assert.equal(f.count(),0);};
  f.ctx.$('#yt-filter',el).value='One';f.ctx.$('#yt-pick',el).onclick();f.ctx.$('#yt-review',el).onclick();
  const row={id:1,title:'One',album:'First',album_id:10};
  f.ctx.GET=async url=>url.startsWith('/command/') ? {status:'completed'} : url.startsWith('/artist/') ? [row] :
    Object.assign(playlist(),{tracks:[Object.assign(playlist().tracks[0],{matches:[row]}),playlist().tracks[1]]});
  finding[1]({id:7,name:'Artist',refresh_command_id:12});await settle();await settle();
  assert.equal(reviewed[0].id,1);assert.equal(f.ctx.$('#yt-filter',el).value,'One');
  assert.match(f.ctx.$('#yt-selected',el).textContent,/1 selected.*Ready/);
  assert.equal(f.requests.length,0);
});

test('manual song matching handles YouTube titles that differ from tracklists',async()=>{
  const f=fixture(),el=playlistView(f);let finding,reviewed;
  f.ctx.youtubeFindArtist=(...args)=>{finding=args;};f.ctx.reviewSongs=rows=>{reviewed=rows;};
  f.ctx.$('#yt-filter',el).value='music video';f.ctx.$('#yt-pick',el).onclick();f.ctx.$('#yt-review',el).onclick();
  f.ctx.GET=async url=>url.startsWith('/artist/') ? [{id:2,title:'Actual song title',album:'Album',album_id:10}] : playlist();
  finding[1]({id:7,name:'Artist'});await settle();await settle();
  assert.equal(f.count(),1);assert.match(f.top().title,/Match song/);
  f.top().ytMatch[0].onclick();
  assert.equal(f.count(),0);assert.equal(reviewed[0].id,2);assert.equal(f.requests.length,0);
});

test('cancelling during playlist rematching cannot open the next dialog',async()=>{
  const f=fixture(),el=playlistView(f);let finding,resolve;
  f.ctx.youtubeFindArtist=(...args)=>{finding=args;};
  f.ctx.$('#yt-pick',el).onclick();f.ctx.$('#yt-review',el).onclick();
  f.ctx.GET=async url=>url.startsWith('/artist/') ? [] : new Promise(r=>{resolve=r;});
  finding[1]({id:7,name:'Artist'});await settle();
  f.ctx.closeModal(f.top());resolve(playlist());await settle();await settle();
  assert.equal(f.count(),0);assert.match(f.ctx.$('#yt-selected',el).textContent,/2 selected/);
});

test('artist search has thumbnails, permits corrected names and adds without monitoring',async()=>{
  const f=fixture();let adding;
  f.ctx.GET=async()=>[{name:'Artist',mbid:'abc',type:'Group',country:'US'}];
  f.ctx.addArtistModal=(artist,options)=>{adding={artist,options};};
  f.ctx.youtubeFindArtist({title:'Song',artists:[]},()=>{},()=>true);
  const m=f.top();f.ctx.$('#yt-artist-query',m).value='Corrected artist';
  await f.ctx.$('#yt-artist-search',m).onclick();
  assert.match(f.ctx.$('#yt-artist-results',m).innerHTML,/mediacover\/lookup\?name=Artist/);
  m.ytAdd[0].onclick();assert.equal(f.count(),0);
  assert.equal(adding.options.browseOnly,true);assert.equal(typeof adding.options.done,'function');
});

test('leaving release review retains unsent playlist choices and clears only queued albums',()=>{
  const f=fixture(),el=playlistView(f);let options;
  f.ctx.youtubeFindArtist=()=>{};
  // Supply existing library matches for both playlist rows.
  const data=playlist();data.tracks.forEach((t,i)=>{t.matches=[{id:i+1,title:t.title,album:'Album',album_id:10+i}];});
  f.ctx.youtubeTracks(el,data);
  f.ctx.reviewSongs=(_songs,opts)=>{options=opts;};
  f.ctx.$('#yt-pick',el).onclick();f.ctx.$('#yt-review',el).onclick();options.onDone();
  assert.match(f.ctx.$('#yt-selected',el).textContent,/2 selected/);
  options.queued.add(10);options.onDone();
  assert.match(f.ctx.$('#yt-selected',el).textContent,/1 selected/);
});


test('playlist artist groups collapse known aliases without double-counting a song',()=>{
  const f=fixture();
  const groups=f.ctx.youtubeArtistGroups([
    {artists:['Ye','Kanye West']},{artists:['Kanye West']}
  ],new Map([['kanye west',{id:7,name:'Ye'}]]));
  assert.equal(groups.length,1);assert.equal(groups[0].name,'Ye');assert.equal(groups[0].tracks,2);
});

test('batch artist review requires a click and adds duplicate artist matches only once',async()=>{
  const f=fixture(),added=[],matched=[];f.ctx.S={artists:[]};
  f.ctx.GET=async url=>[{name:'Example',matched_alias:decodeURIComponent(url.split('term=')[1]),mbid:'same-artist'}];
  f.ctx.youtubeAddArtist=async artist=>{added.push(artist.mbid);return {id:7,name:artist.name};};
  f.ctx.youtubeReviewArtists(['Example','Former Example'],(credit,artist)=>matched.push({credit,artist}),()=>true);
  await settle();await settle();
  assert.equal(added.length,0);
  const button=f.ctx.$('#yt-batch-add',f.top());assert.equal(button.disabled,false);
  await button.onclick();
  assert.deepEqual(added,['same-artist']);assert.equal(matched.length,2);
  assert.equal(f.requests.length,0);
});

test('closing batch review during lookup cannot add artists',async()=>{
  const f=fixture();let finish;const added=[];
  f.ctx.GET=()=>new Promise(resolve=>finish=resolve);
  f.ctx.youtubeAddArtist=artist=>added.push(artist);
  f.ctx.youtubeReviewArtists(['Example'],()=>{},()=>true);
  const m=f.top();f.ctx.closeModal(m);finish([{name:'Example',mbid:'artist'}]);await settle();
  await f.ctx.$('#yt-batch-add',m).onclick();assert.equal(added.length,0);
});

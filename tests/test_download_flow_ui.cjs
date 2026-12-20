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
    const batch={'[data-batch-pick]':['batchPick','data-batch-pick'],'[data-batch-url]':['batchUrl','data-batch-url'],'[data-batch-source]':['batchSource','data-batch-source']};
    if(batch[selector]){const [key,attr]=batch[selector];return m[key]=Array.from(ctx.$('#batch-rows',m).innerHTML.matchAll(new RegExp(attr+'="(\\d+)"','g')),match=>({dataset:{[key]:match[1]},checked:false,value:''}));}
    if(selector==='[data-track-map]') return m.trackMaps=Array.from(ctx.$('#tm-files',m).innerHTML.matchAll(/data-track-map="(\d+)"/g),match=>({dataset:{trackMap:match[1]},value:''}));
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
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../web/download-plugins.js'),'utf8'),ctx);
  return {ctx,requests,finished,top:()=>ctx.modalStack.at(-1),count:()=>ctx.modalStack.length,
    done:()=>finished.push('done'),releases};
}
const songs=[{id:1,title:'One',album:'First',album_id:10},{id:2,title:'Two',album:'First',album_id:10},{id:3,title:'Three',album:'Second',album_id:20}];
const batchItems=()=>songs.map((song,i)=>({song,url:'https://www.youtube.com/watch?v=abcdefghij'+i}));

test('playlist batch queues multiple selected songs only after the explicit download click',async()=>{
  const f=fixture();f.ctx.GET=async()=>[{id:'youtube',available:true}];
  f.ctx.POST=async(url,body)=>{f.requests.push({url,body});return {queued:body.items.map((x,i)=>({id:i+1,track_id:x.track_id})),skipped:[]};};
  await f.ctx.youtubePluginBatch(batchItems());const m=f.top();
  assert.equal(f.requests.length,0);assert.equal(f.ctx.$('#batch-download',m).disabled,false);
  await f.ctx.$('#batch-download',m).onclick();
  assert.equal(f.requests.length,1);assert.equal(f.requests[0].url,'/downloadplugins/youtube/batch');
  assert.deepEqual(Array.from(f.requests[0].body.items,x=>x.track_id),[1,2,3]);assert.equal(f.count(),0);
});

test('indexer-first batch checks each album once and keeps only unavailable songs selected',async()=>{
  const f=fixture(),queries=[];
  f.ctx.GET=async url=>{if(url==='/downloadplugins')return [{id:'youtube',available:true}];queries.push(url);return {releases:url.endsWith('10')?[{approved:true}]:[],errors:[]};};
  await f.ctx.youtubePluginBatch(batchItems());const m=f.top();
  await f.ctx.$('#batch-indexers',m).onclick();
  assert.deepEqual(queries,['/release?albumId=10','/release?albumId=20']);
  assert.equal(f.ctx.$('#batch-download',m).textContent,'Download 1 song via YouTube');
  assert.match(f.ctx.$('#batch-rows',m).innerHTML,/Indexer release available/);
  assert.match(f.ctx.$('#batch-rows',m).innerHTML,/No suitable indexer release found/);
  assert.equal(f.requests.length,0);
});

test('an incomplete indexer search does not automatically select YouTube as a fallback',async()=>{
  const f=fixture();f.ctx.GET=async url=>url==='/downloadplugins'?[{id:'youtube',available:true}]:{releases:[],errors:['Unavailable']};
  await f.ctx.youtubePluginBatch(batchItems());const m=f.top();
  await f.ctx.$('#batch-indexers',m).onclick();
  assert.equal(f.ctx.$('#batch-download',m).disabled,true);
  assert.match(f.ctx.$('#batch-rows',m).innerHTML,/Search incomplete/);assert.equal(f.requests.length,0);
});

test('artist-wide source lookup suggests sources without downloading and preserves destination IDs',async()=>{
  const f=fixture();f.ctx.GET=async()=>[{id:'youtube',available:true}];
  f.ctx.POST=async(url,body)=>{f.requests.push({url,body});return {candidates:[{url:'https://youtu.be/abcdefghij'+body.track_id,title:'Source',artist:'Artist',suggested:true}]};};
  await f.ctx.youtubePluginBatch(songs.map(song=>({song})));const m=f.top();
  assert.equal(f.ctx.$('#batch-download',m).disabled,true);
  await f.ctx.$('#batch-find',m).onclick();
  assert.equal(f.requests.length,3);assert.ok(f.requests.every(r=>r.url==='/downloadplugins/youtube/search'));
  assert.equal(f.ctx.$('#batch-download',m).disabled,false);
});

test('closing artist source lookup stops subsequent searches and never queues downloads',async()=>{
  const f=fixture();f.ctx.GET=async()=>[{id:'youtube',available:true}];let finish;
  f.ctx.POST=async(url,body)=>{f.requests.push({url,body});return new Promise(resolve=>finish=resolve);};
  await f.ctx.youtubePluginBatch(songs.map(song=>({song})));const m=f.top();
  const running=f.ctx.$('#batch-find',m).onclick();await settle();f.ctx.closeModal(m);finish({candidates:[]});await running;
  assert.equal(f.requests.length,1);assert.equal(f.count(),0);
});

test('artist song picker can send all missing songs into the batch fallback',async()=>{
  const f=fixture();let batch;
  f.ctx.youtubePluginBatch=items=>batch=items;
  f.ctx.chooseSongs(songs.map(s=>Object.assign({},s,{track_file_id:s.id===1?99:null})),'Entire Artist');
  const m=f.top();f.ctx.$('#songs-missing',m).onclick();f.ctx.$('#songs-plugin',m).onclick();
  assert.deepEqual(Array.from(batch,x=>x.song.id),[2,3]);
});

test('Soulseek uses signed file selections and the same batch selection flow',async()=>{
  const f=fixture();f.ctx.GET=async()=>({available:true});
  f.ctx.POST=async(url,body)=>{f.requests.push({url,body});return url==='/soulseek/search'?{candidates:[{token:'signed-'+body.track_id,title:'Song.flac',username:'Peer',quality:'FLAC',size:100,suggested:true}]}:{queued:body.items.map(x=>({track_id:x.track_id})),skipped:[]};};
  await f.ctx.soulseekBatch(songs.map(song=>({song})));const m=f.top();
  await f.ctx.$('#batch-find',m).onclick();assert.ok(f.requests.every(r=>r.url==='/soulseek/search'));
  await f.ctx.$('#batch-download',m).onclick();
  const request=f.requests.at(-1);assert.equal(request.url,'/soulseek/batch');
  assert.deepEqual(Array.from(request.body.items,x=>x.token),['signed-1','signed-2','signed-3']);assert.equal(f.count(),0);
});

test('empty indexer results offer a fallback with the playlist video URLs retained',async()=>{
  const f=fixture();let batch;
  f.ctx.GET=async url=>url.startsWith('/album/')?{id:10,title:'Album',artist_name:'Artist',tracks:[],extra_files:[],history:[]}:
    url==='/downloadplugins'?[{id:'youtube',available:true}]:{releases:[],errors:[]};
  f.ctx.youtubePluginBatch=items=>batch=items;
  await f.ctx.reviewSongs([Object.assign({},songs[0],{youtube_url:'https://youtu.be/abcdefghijk'})]);await settle();
  const m=f.top();assert.equal(f.ctx.$('#release-fallback',m).hidden,false);
  f.ctx.$('#release-youtube',m).onclick();
  assert.equal(batch[0].url,'https://youtu.be/abcdefghijk');assert.equal(batch[0].indexerMissing,true);
});
const matchPreview=()=>({album:{id:10,title:'First'},path:'/downloads/pack',executables:[],tracks:[
  {id:1,title:'One',medium:1,number:1,mbid:'recording-one'},
  {id:2,title:'Two',medium:1,number:2,mbid:'recording-two'}],files:[
  {path:'/downloads/pack/One.flac',title:'One',artist:'Artist',size:100,mtime_ns:'1796800000123456789',track_id:1},
  {path:'/downloads/pack/Two.flac',title:'Two',artist:'Artist',size:100,mtime_ns:'1796800000123456790',track_id:2}]});

test('track matching preserves choices when filtering and submits only selected files',async()=>{
  const f=fixture();f.ctx.GET=async()=>matchPreview();
  await f.ctx.trackMatchImport({downloadId:5});const m=f.top();
  f.ctx.$('#tm-clear',m).onclick();
  const select=m.trackMaps[1];select.value='2';select.onchange();
  f.ctx.$('#tm-filter',m).value='One';f.ctx.$('#tm-filter',m).oninput();
  assert.equal(f.ctx.$('#tm-count',m).textContent,'1 selected · 1 skipped');
  await f.ctx.$('#tm-import',m).onclick();
  assert.equal(f.requests[0].url,'/queue/5/tracks');
  const maps=f.requests[0].body.file_matches;
  assert.equal(maps.length,1);assert.equal(maps[0].track_id,2);
  assert.equal(maps[0].mtime_ns,'1796800000123456790');
  assert.equal(maps[0].track.title,'Two');assert.equal(f.count(),0);
});

test('duplicate destinations disable import and show a useful correction',async()=>{
  const f=fixture();f.ctx.GET=async()=>matchPreview();
  await f.ctx.trackMatchImport({downloadId:5});const m=f.top();
  const select=m.trackMaps[0];select.value='2';select.onchange();
  assert.equal(f.ctx.$('#tm-import',m).disabled,true);
  assert.match(f.ctx.$('#tm-message',m).textContent,/more than once/);
  assert.equal(f.requests.length,0);
});

test('plugin checks metadata before an explicit download click and queues only the chosen song',async()=>{
  const f=fixture();f.ctx.GET=async()=>[{id:'youtube',available:true}];
  f.ctx.POST=async(url,body)=>{f.requests.push({url,body});return {url:'https://www.youtube.com/watch?v=abcdefghijk',title:'Video',format:'Original audio'};};
  await f.ctx.youtubePluginDownload(songs[0],'https://youtu.be/abcdefghijk');
  const m=f.top();assert.equal(f.requests.length,0);assert.match(m.options.footer,/id="plugin-download" disabled/);
  await f.ctx.$('#plugin-inspect',m).onclick();
  assert.equal(f.requests.length,1);assert.equal(f.requests[0].url,'/downloadplugins/youtube/inspect');
  assert.equal(f.ctx.$('#plugin-download',m).disabled,false);
  await f.ctx.$('#plugin-download',m).onclick();
  assert.equal(f.requests[1].url,'/downloadplugins/youtube/download');
  assert.equal(f.requests[1].body.track_id,1);assert.equal(f.count(),0);
});

test('changing the plugin URL invalidates its checked source',async()=>{
  const f=fixture();f.ctx.GET=async()=>[{id:'youtube',available:true}];
  f.ctx.POST=async()=>({url:'https://www.youtube.com/watch?v=abcdefghijk',title:'Video'});
  await f.ctx.youtubePluginDownload(songs[0],'https://youtu.be/abcdefghijk');const m=f.top();
  await f.ctx.$('#plugin-inspect',m).onclick();
  f.ctx.$('#plugin-url',m).value='https://youtu.be/anotherid00';f.ctx.$('#plugin-url',m).oninput();
  assert.equal(f.ctx.$('#plugin-download',m).disabled,true);
});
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

test('album details show the MusicBrainz comment when supplied',async()=>{
  const f=fixture();
  f.ctx.GET=async()=>({id:10,title:'Weezer',artist_name:'Weezer',disambiguation:'Red Album',tracks:[],extra_files:[],history:[]});
  const m=await f.ctx.albumModal(10,'history');
  assert.match(m.title,/Weezer.*Red Album.*Weezer/);
});

test('artist album picker displays and filters disambiguation comments',async()=>{
  const f=fixture();f.ctx.year=x=>String(x||'').slice(0,4);
  f.ctx.GET=async()=>({albums:[
    {id:1,title:'Weezer',disambiguation:'Red Album',album_type:'Album',release_date:'2008',track_count:10},
    {id:2,title:'Weezer',disambiguation:'Green Album',album_type:'Album',release_date:'2001',track_count:10}
  ]});
  f.ctx.artistDownloadChoices({id:7,name:'Weezer'},'songs',()=>{});await settle();
  const m=f.top(), rows=f.ctx.$('#add-album-rows',m), filter=f.ctx.$('#add-album-filter',m);
  assert.match(rows.innerHTML,/Red Album/);assert.match(rows.innerHTML,/Green Album/);
  filter.value='green';filter.oninput();
  assert.match(rows.innerHTML,/Green Album/);assert.doesNotMatch(rows.innerHTML,/Red Album/);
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

test('direct Soulseek review finds sources and queues only ready tracks on confirmation',async()=>{
  const f=fixture(); f.ctx.GET=async()=>({available:true});
  f.ctx.POST=async(url,body)=>{
    f.requests.push({url,body});
    if(url.endsWith('/batch'))return {queued:[{track_id:1}]};
    return {candidates:body.track_id===1?[{title:'One',token:'one',suggested:true}]:[]};
  };
  await f.ctx.soulseekBatch(songs.map(song=>({song})),{autoFind:true});await settle();
  const m=f.top();assert.ok(f.requests.every(r=>r.url==='/soulseek/search'));
  assert.equal(f.ctx.$('#batch-download',m).disabled,false);
  await f.ctx.$('#batch-download',m).onclick();
  assert.deepEqual(Array.from(f.requests.at(-1).body.items,x=>x.track_id),[1]);
  assert.equal(f.count(),1);
});

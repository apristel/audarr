const {test}=require('node:test');const assert=require('node:assert/strict');const fs=require('node:fs');const vm=require('node:vm');
function fixture(){
 const timers=new Map(),events={},opened=[],requests=[];let id=0;
 const q={value:'',addEventListener:(n,fn)=>events[n]=fn,blur(){},focus(){}};
 const drop={style:{},innerHTML:'',addEventListener:(n,fn)=>events['drop-'+n]=fn};
 const ctx=vm.createContext({$:s=>s==='#q'?q:drop,$$:()=>[],B:'',S:{},location:{hash:'#/'},
  document:{activeElement:q,addEventListener(){}},icon:()=>'',esc:String,toast(){},
  setTimeout:fn=>{timers.set(++id,fn);return id;},clearTimeout:n=>timers.delete(n),
  GET:async url=>{requests.push(url);return ctx.get?ctx.get(url):ctx.results;},albumModal:async(...args)=>opened.push(args)});
 ctx.results={artists:[{id:1,name:'Example'}],albums:[{id:2,title:'Example album',artist_id:1,artist:'Example',on_disk:1}],songs:[{id:3,album_id:2,title:'Example song',artist_id:1,artist:'Example',album:'Example album',on_disk:1}]};
 const source=fs.readFileSync(require('node:path').join(__dirname,'../web/core.js'),'utf8');
 vm.runInContext(source.slice(source.indexOf('/* ---------------------------------------------------------------- top search'),source.indexOf('/* ---------------------------------------------------------------- phone layout')),ctx);
 const tick=()=>{const [key,fn]=timers.entries().next().value;timers.delete(key);return fn();};
 return {ctx,q,drop,events,requests,opened,tick,input:term=>{q.value=term;events.input();}};
}
test('global search clearly groups artists albums and songs using the local API only',async()=>{
 const f=fixture();f.input('example');await f.tick();assert.match(f.drop.innerHTML,/>Artists</);assert.match(f.drop.innerHTML,/>Albums</);assert.match(f.drop.innerHTML,/>Songs</);
 assert.equal(f.requests.length,1);assert.match(f.requests[0],/^\/library\/search/);
});
test('song selection opens its album and focuses the matching track',async()=>{
 const f=fixture();f.input('example');await f.tick();await f.events['drop-click']({target:{closest:()=>({dataset:{searchResult:'2'}})},preventDefault(){}});
 assert.equal(f.opened[0][0],2);assert.equal(f.opened[0][3].focusTrack,3);assert.equal(f.q.value,'');assert.equal(f.drop.style.display,'none');
});
test('late search replies cannot replace a newer query or reopen a cleared search',async()=>{
 const f=fixture();let old;f.ctx.get=url=>url.endsWith('old')?new Promise(r=>old=r):Promise.resolve(f.ctx.results);
 f.input('old');const pending=f.tick();f.input('new');await f.tick();const current=f.drop.innerHTML;
 old({artists:[{id:9,name:'Old result'}]});await pending;assert.equal(f.drop.innerHTML,current);
 f.input('old');const cleared=f.tick();f.input('');old({artists:[{id:9,name:'Old result'}]});await cleared;assert.equal(f.drop.style.display,'none');
});
test('arrow keys select album results without another network request',async()=>{
 const f=fixture();f.input('example');await f.tick();for(let i=0;i<2;i++)f.events.keydown({key:'ArrowDown',preventDefault(){}});
 f.events.keydown({key:'Enter',preventDefault(){}});assert.equal(f.opened[0][0],2);assert.equal(f.requests.length,1);
});

test('Library Only searches enabled buddies after local results, with source labels and copy actions',async()=>{
 const f=fixture();f.ctx.S.config={host:{library_only:true},buddies:{enabled:true}};
 f.ctx.get=async url=>url.includes('buddy-search')?{buddies:[{id:7,name:'Friend',artists:[],albums:[],songs:[{id:19,title:'Shared song',album_id:8,artist_id:2,artist:'Shared artist',album:'Shared album'}]}]}:f.ctx.results;
 f.input('shared');await f.tick();assert.equal(f.requests.length,2);assert.match(f.requests[0],/library\/search/);assert.match(f.requests[1],/buddy-search/);
 assert.match(f.drop.innerHTML,/Shared by Friend/);assert.match(f.drop.innerHTML,/data-search-copy/);assert.doesNotMatch(f.drop.innerHTML,/MusicBrainz|Search Usenet/);
});

test('no-results fallback is explicit Usenet search and is absent in Library Only',async()=>{
 const f=fixture();f.ctx.results={artists:[],albums:[],songs:[]};f.input('unknown');await f.tick();assert.match(f.drop.innerHTML,/Search Usenet/);assert.doesNotMatch(f.drop.innerHTML,/MusicBrainz/);
 f.ctx.S.config={host:{library_only:true}};f.input('other');await f.tick();assert.doesNotMatch(f.drop.innerHTML,/Usenet|MusicBrainz/);assert.match(f.drop.innerHTML,/No matches/);
});

test('late buddy results cannot replace the new query and disabled buddy features make no peer request',async()=>{
 const f=fixture();f.ctx.S.config={host:{library_only:true},buddies:{enabled:true}};let resolve;
 f.ctx.get=url=>url.includes('buddy-search')?new Promise(r=>resolve=r):Promise.resolve(f.ctx.results);
 f.input('old');const pending=f.tick();await new Promise(setImmediate);f.input('');resolve({buddies:[{id:1,name:'Old',artists:[{id:1,name:'Late artist'}]}]});await pending;assert.equal(f.drop.style.display,'none');
 f.ctx.S.config.library_mode={buddies:false};const count=f.requests.length;f.input('new');await f.tick();assert.equal(f.requests.length,count+1);
});

const {test}=require('node:test');const assert=require('node:assert/strict');const fs=require('node:fs');const vm=require('node:vm');
function fixture(){
 const nodes={},requests=[],opened=[];let alive=true;
 const el={};
 const node=()=>({innerHTML:'',textContent:'',value:'',dataset:{},disabled:false,after(){}});
 const ctx=vm.createContext({S:{},ACT:{},page(){},window:{},document:{createElement:node},toast(){},esc:String,icon:()=>'',initials:n=>n[0],B:'',
  $:(s)=>nodes[s]||(nodes[s]=node()),$$:()=>[],
  GET:async url=>{requests.push(url);if(ctx.get)return ctx.get(url);const id=+url.split('/')[2];return {total:1,records:[{id:7,name:'Shared artist '+id}]};}
 });
 vm.runInContext(fs.readFileSync(require('node:path').join(__dirname,'../web/buddy-avatar.js'),'utf8'),ctx);
 vm.runInContext(fs.readFileSync(require('node:path').join(__dirname,'../web/buddies.js'),'utf8'),ctx);
 ctx.buddyArtist=(bid,id)=>opened.push([bid,id]);
 const view={names:new Map([[1,'Sam'],[2,'Alex']])};
 const browser=ctx.buddyBrowser(el,view,()=>alive);
 const buddies=[{id:1,name:'Sam',status:'active',online:true},{id:2,name:'Alex',status:'active',online:true}];
 return {ctx,nodes,requests,view,browser,buddies,stop:()=>alive=false,settle:()=>new Promise(r=>setImmediate(r))};
}
test('combined browser loads each buddy independently and labels overlapping artist IDs with their source',async()=>{
 const f=fixture();f.browser.update(f.buddies);await f.settle();
 assert.equal(f.requests.length,2);const html=f.nodes['#buddy-catalog'].innerHTML;
 assert.match(html,/data-browse-buddy="1" data-browse-artist="7"/);assert.match(html,/data-browse-buddy="2" data-browse-artist="7"/);
 assert.match(html,/Sam/);assert.match(html,/Alex/);
});
test('one failed or offline buddy does not hide a successful buddy library',async()=>{
 const f=fixture();f.ctx.get=async url=>{if(url.includes('/2/'))throw Error('Offline');return {total:1,records:[{id:1,name:'Available music'}]};};
 f.browser.update(f.buddies);await f.settle();assert.match(f.nodes['#buddy-catalog'].innerHTML,/Available music/);assert.match(f.nodes['#buddy-browser-status'].innerHTML,/Offline/);
 f.buddies[1].online=false;f.browser.update(f.buddies);await f.settle();assert.match(f.nodes['#buddy-browser-status'].innerHTML,/Alex · Offline/);
});
test('per-buddy selection ignores late replies from the combined view',async()=>{
 const f=fixture();let resolve;f.ctx.get=url=>url.includes('/2/')?new Promise(r=>resolve=r):Promise.resolve({total:1,records:[{id:1,name:'Sam only'}]});
 f.browser.update(f.buddies);await f.settle();await f.browser.select(1);
 resolve({total:1,records:[{id:2,name:'Late Alex'}]});await f.settle();
 assert.match(f.nodes['#buddy-catalog'].innerHTML,/Sam only/);assert.doesNotMatch(f.nodes['#buddy-catalog'].innerHTML,/Late Alex/);
 assert.equal(f.nodes['#buddy-library-title'].textContent,'Library shared by Sam');
});
test('rename updates source labels immediately without fetching or reconnecting',async()=>{
 const f=fixture();f.browser.update(f.buddies);await f.settle();f.view.names.set(1,'Office');f.browser.rename();
 assert.match(f.nodes['#buddy-catalog'].innerHTML,/Office/);assert.equal(f.requests.length,2);
});
test('navigation cancels outstanding browser rendering and never starts a transfer',async()=>{
 const f=fixture();let done;f.ctx.get=()=>new Promise(r=>done=r);f.browser.update([f.buddies[0]]);f.stop();done({total:1,records:[{id:1,name:'Late'}]});await f.settle();
 assert.doesNotMatch(f.nodes['#buddy-catalog'].innerHTML,/Late/);assert.ok(f.requests.every(url=>url.includes('/catalog?')));
});

test('opening a copy dialog from a full artist page does not require an existing modal',()=>{
 const source=fs.readFileSync(require('node:path').join(__dirname,'../web/core.js'),'utf8');
 const start=source.indexOf('function advanceModal('),end=source.indexOf('\ndocument.addEventListener',start);
 const ctx=vm.createContext({closeModal(){throw Error('No previous modal should close');}});
 vm.runInContext(source.slice(start,end),ctx);
 assert.equal(ctx.advanceModal(undefined,()=>42),42);
});

test('artist selections retain their source across filters and clear revoked buddies',async()=>{
 const f=fixture();let selected;
 f.ctx.buddyCopySelection=rows=>selected=rows;
 f.browser.update(f.buddies);await f.settle();f.nodes['#buddy-select-visible'].onclick();
 await f.browser.select(1);f.nodes['#buddy-copy-selection'].onclick();
 assert.equal(selected.length,2);assert.deepEqual(Array.from(selected,row=>row.buddy_id),[1,2]);
 f.browser.update([f.buddies[0]]);await f.settle();f.nodes['#buddy-copy-selection'].onclick();assert.equal(selected.length,1);
 assert.ok(f.requests.every(url=>url.includes('/catalog?')));
});

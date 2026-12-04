const {test}=require('node:test');const assert=require('node:assert/strict');const fs=require('node:fs');const vm=require('node:vm');
function fixture(){
 const side={innerHTML:''},saved=new Map();
 const ctx=vm.createContext({S:{config:{host:{},ui:{},buddies:{enabled:false}}},location:{hash:'#/'},document:{documentElement:{dataset:{}}},
  $:()=>side,$$:()=>[],esc:s=>String(s).replaceAll('<','&lt;'),icon:()=>'',badges:{},store:(key,value)=>value===undefined?saved.get(key):saved.set(key,value)});
 const source=fs.readFileSync(require('node:path').join(__dirname,'../web/core.js'),'utf8');
 vm.runInContext(source.slice(source.indexOf('const NAV ='),source.indexOf('try { console.info')),ctx);
 return {ctx,side,run:s=>vm.runInContext(s,ctx)};
}
test('default groups separate buddy management from visual library browsing',()=>{
 const f=fixture();f.ctx.S.config.buddies.enabled=true;f.run('renderNav()');
 const groups=f.run('defaultSidebar()');
 assert.deepEqual(Array.from(groups.find(g=>g.name==='Library').items,i=>i.id),['library','rip','youtube']);
 assert.ok(groups.find(g=>g.name==='Explore').items.some(i=>i.id==='buddy-browser'));
 assert.ok(groups.find(g=>g.name==='Manage').items.some(i=>i.id==='buddies'));
 assert.match(f.side.innerHTML,/<summary>Explore/);assert.match(f.side.innerHTML,/Customize sidebar/);
});

test('both buddy menus stay hidden until enabled and older custom layouts gain the browser',()=>{
 const f=fixture();f.run('renderNav()');assert.doesNotMatch(f.side.innerHTML,/href="#\/(buddies|buddy-library)"/);
 const groups=f.run('defaultSidebar()');groups.forEach(g=>g.items=g.items.filter(i=>i.id!=='buddy-browser'));
 f.ctx.S.config.ui.sidebar_layout=JSON.stringify(groups);f.ctx.S.config.buddies.enabled=true;f.run('renderNav()');
 assert.match(f.side.innerHTML,/href="#\/buddy-library"/);
});
test('custom ordering, hiding, and group names survive rendering without changing feature settings',()=>{
 const f=fixture();const groups=f.run('defaultSidebar()');groups.reverse();groups[0].name='My controls';
 groups.find(g=>g.name==='Explore').items.find(i=>i.id==='calendar').visible=false;
 f.ctx.S.config.ui.sidebar_layout=JSON.stringify(groups);f.run('renderNav()');
 assert.ok(f.side.innerHTML.indexOf('My controls')<f.side.innerHTML.indexOf('<summary>Library'));
 assert.doesNotMatch(f.side.innerHTML,/>Calendar</);assert.match(f.side.innerHTML,/Customize sidebar/);
 assert.equal(f.ctx.S.config.buddies.enabled,false);
});
test('Library Only mode hides download settings and keeps local library checks and playback navigation',()=>{
 const f=fixture();f.ctx.S.config.host.library_only=true;f.run('renderNav()');
 assert.doesNotMatch(f.side.innerHTML,/href="#\/settings\/(indexers|clients|search)"/);
 assert.doesNotMatch(f.side.innerHTML,/href="#\/wanted\/(missing|cutoff)"/);
 assert.match(f.side.innerHTML,/Library checks/);assert.match(f.side.innerHTML,/href="#\/wanted\/mismatch"/);
 assert.equal(f.ctx.document.documentElement.dataset.libraryOnly,'true');
});
test('hidden settings still leave an escape to customization, and broken preferences recover defaults',()=>{
 const f=fixture();const groups=f.run('defaultSidebar()');groups.forEach(g=>g.items.forEach(i=>i.visible=false));
 f.ctx.S.config.ui.sidebar_layout=JSON.stringify(groups);f.run('renderNav()');assert.match(f.side.innerHTML,/Customize sidebar/);
 f.ctx.S.config.ui.sidebar_layout='{bad';f.run('renderNav()');assert.match(f.side.innerHTML,/<summary>Library/);
});

test('Library Only hides optional features by default and restores each explicitly enabled feature',()=>{
 const f=fixture();f.ctx.S.config.host.library_only=true;f.ctx.S.config.buddies.enabled=true;f.run('renderNav()');
 assert.doesNotMatch(f.side.innerHTML,/href="#\/(discover|calendar|youtube|rip)"/);assert.match(f.side.innerHTML,/href="#\/buddy-library"/);
 f.ctx.S.config.library_mode={calendar:true,discover:true,youtube:true,rip:true,buddies:false};f.run('renderNav()');
 for(const feature of ['calendar','discover','youtube','rip'])assert.ok(f.side.innerHTML.includes('href="#/'+feature+'"'));
 assert.doesNotMatch(f.side.innerHTML,/href="#\/(buddies|buddy-library)"/);assert.match(f.side.innerHTML,/settings\/library-mode/);
});

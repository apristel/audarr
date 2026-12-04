const {test}=require('node:test');const assert=require('node:assert/strict');const fs=require('node:fs');const vm=require('node:vm');
function fixture(overrides={}){
 const nodes={},pages=[],calls=[],messages=[];const el={isConnected:true,innerHTML:''};
 const node=()=>({disabled:false,textContent:'',innerHTML:'',value:'',dataset:{}});
 const state=Object.assign({state:'active',step:'origin',from_lidarr:false,library_only:false,security_set:false,roots:[],indexers:[],clients:[],artists:0,imports_running:0},overrides);
 const ctx=vm.createContext({S:{config:{host:{username:''}}},window:{},ACT:{},B:'',location:{hash:'#/setup'},
  page:(re,fn)=>pages.push(fn),loadShared:async()=>{},esc:String,icon:()=>'',formHtml:()=>'',readForm:()=>ctx.form||{},
  $:s=>nodes[s]||(nodes[s]=node()),$$:()=>[],toast:m=>messages.push(m),refreshPage:()=>messages.push('refresh'),confirmBox:async()=>true,
  GET:async url=>url==='/setup'?state:[],
  PUT:async(url,body)=>{calls.push([url,body]);if(ctx.fail)throw Error('Offline');return Object.assign({},state,body);},
  POST:async()=>({}),command:async()=>({}),modal(){},
 });
 vm.runInContext(fs.readFileSync(require('node:path').join(__dirname,'../web/setup.js'),'utf8'),ctx);
 return {ctx,state,nodes,calls,messages,el,render:()=>pages[0](null,el),click:async key=>{const button=nodes[key];return button.onclick({currentTarget:button});}};
}
test('wizard asks about Lidarr before offering mode or connection setup',async()=>{
 const f=fixture();await f.render();assert.match(f.el.innerHTML,/Moving from Lidarr/);await f.click('#setup-lidarr-yes');
 assert.equal(f.calls[0][1].from_lidarr,true);assert.equal(f.calls[0][1].step,'mode');
});
test('Library Only wizard skips indexers and clients but retains folders and import',()=>{
 const f=fixture();assert.deepEqual(Array.from(f.ctx.setupSteps({library_only:true,from_lidarr:false})),['origin','mode','security','folders','import','finish']);
});
test('failed security validation retains the step and never sends a partial password or progress',async()=>{
 const f=fixture({step:'security'});await f.render();f.ctx.form={username:'test',password:'long-password',confirm_password:'different'};
 await f.click('#setup-next');assert.equal(f.calls.length,0);assert.match(f.nodes['#setup-error'].textContent,/do not match/);assert.equal(f.nodes['#setup-next'].disabled,false);
});
test('new login is saved before advancing, without putting credentials in progress',async()=>{
 const f=fixture({step:'security'});await f.render();f.ctx.form={username:'test',password:'long-password',confirm_password:'long-password'};await f.click('#setup-next');
 assert.equal(f.calls[0][0],'/config/host');assert.equal(f.calls[0][1].auth_required,'enabled');
 assert.equal(f.calls[1][0],'/setup');assert.equal(f.calls[1][1].step,'folders');assert.equal(JSON.stringify(f.calls[1]).includes('long-password'),false);
});
test('untested enabled connections cannot be continued accidentally and explicit skip is recorded',async()=>{
 const f=fixture({step:'indexers',indexers:[{id:1,name:'Test',enabled:true,tested:false}]});await f.render();await f.click('#setup-next');
 assert.equal(f.calls.length,0);assert.match(f.nodes['#setup-error'].textContent,/test/);await f.click('#setup-skip');assert.equal(f.calls[0][1].skip,'indexers');
});
test('failed saves keep progress on screen and re-enable controls',async()=>{
 const f=fixture();await f.render();f.ctx.fail=true;await f.click('#setup-lidarr-no');assert.match(f.nodes['#setup-error'].textContent,/Offline/);assert.equal(f.nodes['#setup-lidarr-no'].disabled,false);
});
test('finished wizard truthfully shows incomplete configuration and can be reopened',async()=>{
 const f=fixture({step:'finish'});await f.render();assert.match(f.el.innerHTML,/Needs attention/);await f.click('#setup-next');assert.equal(f.calls[0][1].state,'completed');
 const g=fixture({state:'completed'});await g.render();assert.match(g.el.innerHTML,/Start setup wizard/);
});

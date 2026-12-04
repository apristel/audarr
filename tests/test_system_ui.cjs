const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
function fixture(){
 const pages=[],requests=[],messages=[],nodes={'#upmsg':{},'[data-act="up-install"]':{disabled:true},'[data-act="sys-restart"]':{disabled:true}};
 const el={isConnected:true,innerHTML:''};
 const ctx=vm.createContext({ACT:{},page:(re,fn)=>pages.push([re,fn]),boot(){},icon:()=>'',esc:String,ago:()=>'',size:()=>'',
  location:{hash:'#/system/updates',reload:()=>messages.push('reload')},
  $:s=>nodes[s],setTimeout:fn=>{if(ctx.runTimers)fn();},
  GET:async p=>{requests.push(['GET',p]);if(ctx.get)return ctx.get(p);return ctx.update;},
  POST:async p=>{requests.push(['POST',p]);if(ctx.post)return ctx.post(p);return {};},
  confirmBox:async()=>ctx.confirm,toast:(m,type)=>messages.push([m,type]),refreshPage:()=>messages.push('refresh')});
 ctx.confirm=true;ctx.runTimers=true;
 ctx.update={current:'0.9.9',latest:'0.9.11',available:true,can_install:true,kind:'windows-service',steps:[],install:{state:'idle',message:''}};
 vm.runInContext(fs.readFileSync(require('node:path').join(__dirname,'../web/system.js'),'utf8'),ctx);
 const button={disabled:false,innerHTML:'Restart Audarr',closest:()=>el};
 return {ctx,el,nodes,requests,messages,button,render:()=>pages.find(([re])=>re.test('/system/updates'))[1](null,el)};
}
test('failed update survives page reload visibly and offers retry and restart',async()=>{
 const f=fixture();f.ctx.update.install={state:'error',message:'Installer exited with code 7'};await f.render();
 assert.match(f.el.innerHTML,/Installer exited with code 7/);assert.match(f.el.innerHTML,/Restart Audarr/);
 assert.doesNotMatch(f.el.innerHTML,/up-install" disabled/);
});
test('reopening an active update disables duplicate install and resumes monitoring',async()=>{
 const f=fixture();f.ctx.runTimers=false;f.ctx.update.install={state:'installing',message:'Installing'};await f.render();
 assert.match(f.el.innerHTML,/up-install" disabled/);assert.match(f.el.innerHTML,/sys-restart" disabled/);
 assert.ok(f.el._updateMonitor);
});
test('installer failure unlocks controls instead of leaving already installing forever',async()=>{
 const f=fixture();f.ctx.update.install={state:'error',message:'Installer did not start'};
 await f.ctx.monitorUpdate(f.el,'0.9.9');assert.equal(f.nodes['[data-act="up-install"]'].disabled,false);
 assert.equal(f.nodes['[data-act="sys-restart"]'].disabled,false);assert.equal(f.nodes['#upmsg'].textContent,'Installer did not start');
});
test('update monitoring stops when navigating away',async()=>{
 const f=fixture();f.ctx.location.hash='#/';await f.ctx.monitorUpdate(f.el,'0.9.9');assert.equal(f.requests.length,0);
});
test('restart waits for a changed server start time through connection interruptions',async()=>{
 const f=fixture();let call=0;f.ctx.get=()=>{call++;if(call===2)throw Error('offline');return {startTime:call<4?10:11};};
 await f.ctx.ACT['sys-restart'](f.button);
 assert.equal(f.requests.filter(([method])=>method==='POST').length,1);assert.ok(f.messages.includes('reload'));
 assert.equal(f.button.disabled,false);
});
test('cancelled restart never posts and a rejected restart re-enables the button',async()=>{
 const f=fixture();f.ctx.confirm=false;await f.ctx.ACT['sys-restart'](f.button);assert.equal(f.requests.length,0);
 f.ctx.confirm=true;f.ctx.get=()=>({startTime:10});f.ctx.post=()=>{throw Error('An update is running');};
 await f.ctx.ACT['sys-restart'](f.button);assert.equal(f.button.disabled,false);assert.ok(f.messages.some(m=>m[0]==='An update is running'));
});

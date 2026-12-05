const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');

function fixture(){
  const nodes={},calls=[],messages=[];
  const node=()=>({value:'',textContent:'',innerHTML:'',disabled:false,checked:false,focus(){},click(){return this.onclick?.();}});
  let modal;
  const ctx=vm.createContext({S:{config:{}},ACT:{},esc:String,navigator:{},URL,Blob,setTimeout,
    $:selector=>nodes[selector]||(nodes[selector]=node()),
    modal:(title,body,opts)=>(modal={title,opts,isConnected:true,addEventListener(){}}),
    closeModal:m=>{if(m.opts.canClose&&!m.opts.canClose())return;m.isConnected=false;m.opts.onClose?.();},
    refreshPage:()=>messages.push('refresh'),toast:text=>messages.push(text),
    POST:async(url,body)=>{calls.push([url,body]);if(ctx.failPost)throw Error('Offline');if(ctx.hold)return ctx.hold;
      return url.endsWith('/start')?{setup_token:'pending-token',secret:'MANUALSETUPKEY',qr_image:'data:image/png;base64,test'}:{recovery_codes:['AAAA-BBBB-CCCC-DDDD-EEEE']};},
    GET:async()=>{if(ctx.failGet)throw Error('Refresh failed');return {host:{two_factor_enabled:true}};}
  });
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../web/two-factor.js'),'utf8'),ctx);
  return {ctx,nodes,calls,messages,get modal(){return modal;},start:action=>ctx.twoFactorDialog(action||'start'),next:()=>nodes['#two-factor-next'].onclick()};
}

test('setup does not enable until a second request with a code; QR and manual key are presented',async()=>{
  const f=fixture();f.start();f.nodes['#two-factor-password'].value='test-password';await f.next();
  assert.match(f.nodes['.body'].innerHTML,/Scan QR code/);
  assert.match(f.nodes['.body'].innerHTML,/MANUALSETUPKEY/);
  assert.match(f.nodes['.body'].innerHTML,/data:image\/png/);
  assert.equal(f.calls.length,1);assert.match(f.calls[0][0],/\/start$/);
  f.nodes['#two-factor-code'].value='123456';await f.next();
  assert.equal(f.calls[1][1].code,'123456');assert.equal(f.calls[1][1].setup_token,'pending-token');
  assert.equal(f.calls[1][1].password,undefined);
});

test('recovery codes stay visible if refreshing settings fails and closing requires acknowledgment',async()=>{
  const f=fixture();f.start();await f.next();f.nodes['#two-factor-code'].value='123456';f.ctx.failGet=true;await f.next();
  assert.match(f.nodes['.body'].innerHTML,/AAAA-BBBB-CCCC-DDDD-EEEE/);
  assert.match(f.nodes['.body'].innerHTML,/shown only now/);
  assert.equal(f.ctx.S.authTransition,true);
  assert.equal(f.modal.opts.canClose(),false);
  assert.match(f.nodes['#two-factor-error'].textContent,/Save your recovery codes/);
  f.nodes['#two-factor-saved'].onchange({target:{checked:true}});
  assert.equal(f.nodes['#two-factor-done'].disabled,false);
  assert.equal(f.modal.opts.canClose(),true);
  f.nodes['#two-factor-done'].onclick();assert.equal(f.modal.isConnected,false);
  assert.equal(f.ctx.S.authTransition,false);
  assert.ok(f.messages.includes('refresh'));
});

test('cancelling QR setup cancels only the pending setup token',async()=>{
  const f=fixture();f.start();await f.next();f.ctx.closeModal(f.modal);await Promise.resolve();
  assert.match(f.calls[1][0],/\/cancel$/);assert.equal(f.calls[1][1].setup_token,'pending-token');
  assert.equal(f.messages.length,0);
});

test('pending requests block closing and duplicate submissions; errors allow retry',async()=>{
  const f=fixture();f.start();let resolve;f.ctx.hold=new Promise(done=>resolve=done);
  const pending=f.next();assert.equal(f.modal.opts.canClose(),false);await f.next();assert.equal(f.calls.length,1);
  resolve({setup_token:'token',secret:'KEY',qr_image:'data:image/png;base64,test'});await pending;
  f.ctx.hold=null;f.ctx.failPost=true;f.nodes['#two-factor-code'].value='123456';await f.next();
  assert.equal(f.nodes['#two-factor-next'].disabled,false);assert.match(f.nodes['#two-factor-error'].textContent,/Offline/);
});

test('replacement and disabling send both factors; replacement shows codes immediately',async()=>{
  for(const action of ['recovery','disable']){
    const f=fixture();f.start(action);f.nodes['#two-factor-password'].value='password';f.ctx.$('#two-factor-code').value='recovery-code';
    await f.next();assert.equal(f.calls[0][1].password,'password');assert.equal(f.calls[0][1].code,'recovery-code');
    if(action==='recovery')assert.match(f.nodes['.body'].innerHTML,/NEW RECOVERY CODES/);
    else assert.equal(f.modal.isConnected,false);
  }
});

function loginFixture(){
  const nodes={};for(const id of ['f','err','go','p','eye','code','password-step','two-factor-step','golabel','r','start-over','use-recovery','code-label','two-factor-help'])nodes[id]={value:'',checked:true,required:true,hidden:false,textContent:'',classList:{remove(){},add(){}},focus(){},select(){}};
  nodes.f.username={value:'owner',required:true};nodes.f.login_csrf={value:'test-login-token'};nodes.p.value='private password';
  const calls=[],location={search:'',hash:'',href:''};let response={two_factor_required:true,challenge:'challenge-token'};
  const ctx=vm.createContext({document:{getElementById:id=>nodes[id]},window:{fetch:true},navigator:{},location,
    fetch:async(url,options)=>{assert.equal(url,'/api/v1/login');calls.push(JSON.parse(options.body));return {ok:true,json:async()=>{if(ctx.badJson)throw new SyntaxError('Unexpected token <');return response;}};}});
  const html=fs.readFileSync(path.join(__dirname,'../web/login.html'),'utf8').replaceAll('__URL_BASE__','');vm.runInContext(html.match(/<script>([\s\S]*?)<\/script>/)[1],ctx);
  return {ctx,nodes,calls,location,set response(value){response=value;},submit:async()=>{nodes.f.onsubmit({preventDefault(){}});await new Promise(setImmediate);}};
}

test('password challenge never navigates; code step clears password and sends no credentials again',async()=>{
  const f=loginFixture();await f.submit();assert.equal(f.location.href,'');assert.equal(f.nodes.p.value,'');
  assert.equal(f.nodes['password-step'].hidden,true);assert.equal(f.nodes['two-factor-step'].hidden,false);
  assert.equal(f.nodes.p.required,false);assert.equal(f.nodes.code.required,true);
  f.nodes.code.value='123456';f.response={ok:true};await f.submit();
  assert.equal(f.calls[1].challenge,'challenge-token');assert.equal(f.calls[1].code,'123456');assert.equal(f.calls[1].password,undefined);
  assert.equal(f.calls[0].login_csrf,'test-login-token');assert.equal(f.calls[1].login_csrf,'test-login-token');
  assert.equal(f.location.href,'/');
});

test('login supports recovery-code entry and starting over returns to password step',async()=>{
  const f=loginFixture();await f.submit();f.nodes['use-recovery'].onclick();
  assert.equal(f.nodes.code.inputMode,'text');assert.match(f.nodes['code-label'].textContent,/Recovery/);
  f.nodes['start-over'].onclick();assert.equal(f.nodes['password-step'].hidden,false);assert.equal(f.nodes['two-factor-step'].hidden,true);
  assert.equal(f.nodes.code.value,'');assert.equal(f.nodes.code.required,false);assert.equal(f.nodes.p.required,true);
});

test('HTML proxy responses show a useful error instead of a raw JSON parsing exception',async()=>{
  const f=loginFixture();f.ctx.badJson=true;await f.submit();
  assert.match(f.nodes.err.textContent,/unexpected reply from the server or proxy/);
  assert.doesNotMatch(f.nodes.err.textContent,/Unexpected token/);
  assert.equal(f.nodes.go.disabled,false);assert.equal(f.location.href,'');
});

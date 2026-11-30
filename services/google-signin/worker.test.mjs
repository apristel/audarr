import test from 'node:test';
import assert from 'node:assert/strict';
import {handle, seal, unseal, SCOPE} from './worker.mjs';
import {readFileSync} from 'node:fs';

const env = () => ({GOOGLE_CLIENT_ID:'audarr.apps.googleusercontent.com',GOOGLE_CLIENT_SECRET:'private-client-secret',
  AUDARR_AUTH_KEY:'12'.repeat(32),START_LIMITER:{limit:async()=>({success:true})},TOKEN_LIMITER:{limit:async()=>({success:true})}});
const post = (path,data) => new Request('https://audarr-auth.example'+path,{method:'POST',headers:{'Content-Type':'application/json','CF-Connecting-IP':'192.0.2.1'},body:JSON.stringify(data)});
const response = data => Response.json(data);
const token = {access_token:'private-access',refresh_token:'private-refresh',token_type:'Bearer',scope:SCOPE,expires_in:3600};

test('device code is encrypted, scoped read-only, and client secret is not returned', async () => {
  const settings=env(); let requested;
  const result=await handle(post('/v1/device/code',{}),settings,async(url,init)=>{
    assert.equal(url,'https://oauth2.googleapis.com/device/code'); requested=init.body;
    return response({device_code:'private-device',user_code:'ABCD-EFGH',verification_url:'https://www.google.com/device',expires_in:120,interval:5});
  });
  const data=await result.json();
  assert.equal(requested.get('scope'),SCOPE);
  assert.equal(data.user_code,'ABCD-EFGH');
  assert.equal(await unseal(settings,'device',data.device_code),'private-device');
  assert.ok(!JSON.stringify(data).includes('private-'));
  assert.equal(result.headers.get('cache-control'),'no-store');
});

test('successful authorization returns encrypted refresh credential and no Google app secret', async () => {
  const settings=env(); const code=await seal(settings,'device','private-device',120);
  const result=await handle(post('/v1/device/token',{device_code:code}),settings,async(url,init)=>{
    assert.equal(url,'https://oauth2.googleapis.com/token');
    assert.equal(init.body.get('client_secret'),'private-client-secret');
    assert.equal(init.body.get('device_code'),'private-device');
    return response(token);
  });
  const data=await result.json();
  assert.equal(data.access_token,token.access_token);
  assert.notEqual(data.refresh_token,token.refresh_token);
  assert.equal(await unseal(settings,'refresh',data.refresh_token),token.refresh_token);
  assert.ok(!JSON.stringify(data).includes('private-client-secret'));
});

test('encrypted grants reject tampering, expiration, a different purpose, key or Google client', async () => {
  const settings=env(); const grant=await seal(settings,'device','device',120);
  for(const [changed,purpose,value] of [[settings,'refresh',grant],
    [{...settings,GOOGLE_CLIENT_ID:'other'},'device',grant],
    [{...settings,AUDARR_AUTH_KEY:'34'.repeat(32)},'device',grant],
    [settings,'device',grant.slice(0,-3)+'AAA'],
    [settings,'device',await seal(settings,'device','device',-1)]]) {
    await assert.rejects(unseal(changed,purpose,value));
  }
});

test('token refresh uses the sealed credential, requests no additional scope and renews the grant', async () => {
  const settings=env(); const grant=await seal(settings,'refresh','private-refresh',120);
  const result=await handle(post('/v1/token/refresh',{refresh_token:grant}),settings,async(url,init)=>{
    assert.equal(init.body.get('refresh_token'),'private-refresh');
    assert.equal(init.body.get('grant_type'),'refresh_token');
    assert.equal(init.body.has('scope'),false);
    const {refresh_token,scope,...fresh}=token;
    return response(fresh);
  });
  const fresh=await result.json();
  assert.equal(fresh.scope,SCOPE);
  assert.equal(await unseal(settings,'refresh',fresh.refresh_token),'private-refresh');
});

test('broader Google grants are refused rather than relayed', async () => {
  const settings=env(); const grant=await seal(settings,'device','private-device',120);
  const result=await handle(post('/v1/device/token',{device_code:grant}),settings,
    async()=>response({...token,scope:'https://www.googleapis.com/auth/youtube'}));
  assert.equal(result.status,400);
  assert.deepEqual(await result.json(),{error:'invalid_grant'});
});

test('arbitrary refresh tokens and device codes never reach Google', async () => {
  for(const [path,field] of [['/v1/device/token','device_code'],['/v1/token/refresh','refresh_token']]) {
    const result=await handle(post(path,{[field]:'raw-private-token'}),env(),()=>assert.fail('must not contact Google'));
    assert.equal(result.status,400);
  }
});

test('browser-origin requests, unknown routes, rate limits and oversized bodies are rejected', async () => {
  const settings=env(); const fetcher=()=>assert.fail('must not contact Google');
  const browser=post('/v1/device/code',{}); browser.headers.set('Origin','https://evil.example');
  assert.equal((await handle(browser,settings,fetcher)).status,400);
  assert.equal((await handle(post('/arbitrary',{}),settings,fetcher)).status,404);
  assert.equal((await handle(post('/v1/device/code',{junk:'a'.repeat(17000)}),settings,fetcher)).status,400);
  settings.START_LIMITER.limit=async()=>({success:false});
  assert.equal((await handle(post('/v1/device/code',{}),settings,fetcher)).status,429);
});

test('provider errors are sanitized and service fails closed without rate-limit bindings', async () => {
  const settings=env();
  const result=await handle(post('/v1/device/code',{}),settings,()=>{throw new Error('private-client-secret');});
  assert.equal(result.status,503);
  assert.ok(!JSON.stringify(await result.json()).includes('private-'));
  delete settings.START_LIMITER;
  assert.equal((await handle(post('/v1/device/code',{}),settings,()=>assert.fail())).status,503);
});


test('Google redirects are rejected without forwarding credentials', async () => {
  const result = await handle(post('/v1/device/code',{}),env(),async(url,init)=>{
    assert.equal(init.redirect,'manual');
    return new Response(null,{status:302,headers:{Location:'https://other.example/'}});
  });
  assert.equal(result.status,503);
});

test('public homepage links to the hosted privacy policy', async () => {
  for (const path of ['/','/privacy.html']) {
    const result = await handle(new Request('https://audarr-auth.example'+path),env());
    assert.equal(result.status,200);
    assert.match(result.headers.get('content-type'),/text\/html/);
    assert.match(await result.text(),/Audarr/);
  }
});

test('the consent-linked privacy page keeps the same data-use disclosures as the website', async () => {
  const response=await handle(new Request('https://audarr-auth.example/privacy.html'),env());
  const hosted=await response.text();
  const website=readFileSync(new URL('../../docs/privacy.html',import.meta.url),'utf8');
  const sharing=html=>html.split('<h2>Use and sharing</h2>')[1].split('<h2>Contact and changes</h2>')[0].replace(/\s+/g,' ').trim();
  assert.equal(sharing(hosted),sharing(website));
  assert.match(hosted,/ListenBrainz/);
});

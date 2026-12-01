import {test} from 'node:test';
import assert from 'node:assert/strict';
import worker,{BuddyRoom,digest} from './worker.mjs';
const owner='o'.repeat(43),guest='g'.repeat(43),root='https://relay.example/v1/rooms/'+'a'.repeat(64)+'/';
function fixture(){
  const values=new Map(),sockets=[];let tail=Promise.resolve();
  const ctx={storage:{get:async k=>values.get(k),put:async(k,v)=>values.set(k,structuredClone(v)),setAlarm:async()=>{},deleteAll:async()=>values.clear()},
    blockConcurrencyWhile:fn=>{const result=tail.then(fn);tail=result.catch(()=>{});return result;},
    getWebSockets:side=>sockets.filter(s=>!s.closed&&(!side||s.side===side)),acceptWebSocket:(s,tags)=>{s.side=tags[0];sockets.push(s);}};
  const room=new BuddyRoom(ctx,{});
  const req=(action,token=owner,extra={})=>new Request(root+action,{method:action==='register'||action==='revoke'?'POST':'GET',headers:{Authorization:'Bearer '+token,...extra}});
  const register=()=>room.fetch(req('register',owner,{'X-Buddy-Guest':guest}));
  return {room,ctx,values,sockets,req,register};
}
test('registration stores capability hashes, not credentials or library content',async()=>{
  const f=fixture();assert.equal((await f.register()).status,201);
  const stored=JSON.stringify([...f.values]);assert.ok(!stored.includes(owner));assert.ok(!stored.includes(guest));
  assert.equal(f.values.get('room').owner,await digest(owner));
});
test('registration cannot replace an existing owner or guest capability',async()=>{
  const f=fixture();await f.register();
  assert.equal((await f.room.fetch(f.req('register','x'.repeat(43),{'X-Buddy-Guest':'z'.repeat(43)}))).status,403);
  assert.equal((await f.register()).status,200);assert.equal(f.values.get('room').guest,await digest(guest));
});
test('concurrent registrations preserve the first owner',async()=>{
  const f=fixture();const result=await Promise.all([f.register(),f.room.fetch(f.req('register','x'.repeat(43),{'X-Buddy-Guest':guest}))]);
  assert.deepEqual(result.map(r=>r.status),[201,403]);
});
test('expired, missing, wrong-side and missing credentials fail closed',async()=>{
  const f=fixture();assert.equal((await f.room.fetch(f.req('0'))).status,403);await f.register();
  assert.equal((await f.room.fetch(f.req('0',guest,{Upgrade:'websocket'}))).status,401);
  assert.equal((await f.room.fetch(f.req('1',owner,{Upgrade:'websocket'}))).status,401);
  assert.equal((await f.room.fetch(new Request(root+'0'))).status,401);
  const room=f.values.get('room');room.expires=0;f.values.set('room',room);
  assert.equal((await f.room.fetch(f.req('0',owner,{Upgrade:'websocket'}))).status,403);
});

test('authenticated reconnect replaces its stale socket without closing the other side',async()=>{
  const f=fixture();await f.register();
  const old={side:'1',attachment:{side:'1'},serializeAttachment(v){this.attachment=v;},deserializeAttachment(){return this.attachment;},close(){this.closed=true;}};
  const other={side:'0',send:()=>assert.fail('superseded connection forwarded data'),close:()=>assert.fail('other side closed')};
  f.sockets.push(old,other);
  // A wrong capability must never evict a legitimate endpoint.
  assert.equal((await f.room.fetch(f.req('1',owner,{Upgrade:'websocket'}))).status,401);
  assert.ok(!old.closed);
  const originalPair=globalThis.WebSocketPair,originalResponse=globalThis.Response;
  globalThis.WebSocketPair=class{constructor(){this[0]={};this[1]={serializeAttachment(v){this.attachment=v;}};}};
  globalThis.Response=class{constructor(body,options){Object.assign(this,options);}};
  try{
    assert.equal((await f.room.fetch(f.req('1',guest,{Upgrade:'websocket'}))).status,101);
    assert.ok(old.closed);assert.ok(old.attachment.superseded);
    assert.equal(f.ctx.getWebSockets('1').length,1);
    await f.room.webSocketMessage(old,new Uint8Array(64).buffer);
  }finally{globalThis.WebSocketPair=originalPair;globalThis.Response=originalResponse;}
});
test('opaque binary messages go only to the opposite side and are never stored',async()=>{
  const f=fixture();await f.register();const delivered=[];
  const sender={deserializeAttachment:()=>({side:'0'}),close(){}};
  f.sockets.push({side:'0',send:()=>assert.fail('reflected packet')},{side:'1',send:data=>delivered.push(data)});
  const encrypted=new Uint8Array(64).buffer;await f.room.webSocketMessage(sender,encrypted);
  assert.equal(delivered[0],encrypted);assert.equal(f.values.size,1);
});
test('text and oversized messages are refused',async()=>{
  const f=fixture();await f.register();let code=0;const sender={deserializeAttachment:()=>({side:'0'}),close:c=>code=c};
  await f.room.webSocketMessage(sender,'plaintext');assert.equal(code,1008);code=0;
  await f.room.webSocketMessage(sender,new ArrayBuffer(2*1024*1024+1));assert.equal(code,1008);
});
test('either buddy may revoke and revocation closes all connections',async()=>{
  const f=fixture();await f.register();let closed=0;
  f.sockets.push({side:'0',close(){closed++;this.closed=true;}},{side:'1',close(){closed++;this.closed=true;}});
  assert.equal((await f.room.fetch(f.req('revoke',guest))).status,200);assert.equal(closed,2);
  assert.equal((await f.register()).status,403);
  assert.equal((await f.room.fetch(f.req('1',guest,{Upgrade:'websocket'}))).status,403);
});
test('entry point refuses browser origins, query credentials and missing abuse controls',async()=>{
  const env={ROOMS:{idFromName:x=>x,get:()=>({fetch:()=>new Response('ok')})},CONNECT_LIMITER:{limit:async()=>({success:true})}};
  assert.equal((await worker.fetch(new Request(root+'0',{headers:{Origin:'https://malicious.example'}}),env)).status,403);
  assert.equal((await worker.fetch(new Request(root+'0?token=secret'),env)).status,403);
  assert.equal((await worker.fetch(new Request(root+'0'),{})).status,503);
  env.CONNECT_LIMITER.limit=async()=>({success:false});assert.equal((await worker.fetch(new Request(root+'0'),env)).status,429);
});
test('abandoned room metadata expires without retaining traffic',async()=>{
  const f=fixture();await f.register();await f.room.alarm();assert.equal(f.values.size,0);
});

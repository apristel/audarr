/* Opaque two-party relay. No music, names, catalogues, content keys or IPs are stored.
   SQLite holds only room capability hashes and expiry/revocation metadata. */
const MAX_PACKET=2*1024*1024;
const reply=(status,body)=>Response.json(body,{status,headers:{'Cache-Control':'no-store'}});
const token=value=>typeof value==='string'&&/^[A-Za-z0-9_-]{40,100}$/.test(value);
export async function digest(value){
  return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(value))),b=>b.toString(16).padStart(2,'0')).join('');
}
export function equal(a,b){
  if(typeof a!=='string'||typeof b!=='string'||a.length!==b.length)return false;
  let result=0;for(let i=0;i<a.length;i++)result|=a.charCodeAt(i)^b.charCodeAt(i);return result===0;
}
export default {
  async fetch(request,env){
    const url=new URL(request.url);
    if(url.pathname==='/health'&&request.method==='GET')return reply(200,{service:'audarr-buddies',protocol:1});
    if(url.protocol!=='https:'||url.search||request.headers.has('Origin'))return reply(403,{error:'Server connections only'});
    const match=url.pathname.match(/^\/v1\/rooms\/([a-f0-9]{64})\/(register|revoke|0|1)$/);
    if(!match)return reply(404,{error:'Not found'});
    if(!env.ROOMS||!env.CONNECT_LIMITER)return reply(503,{error:'Relay unavailable'});
    const limit=await env.CONNECT_LIMITER.limit({key:request.headers.get('CF-Connecting-IP')||'unknown'});
    if(!limit.success)return reply(429,{error:'Try again later'});
    return env.ROOMS.get(env.ROOMS.idFromName(match[1])).fetch(request);
  }
};
export class BuddyRoom {
  constructor(ctx,env){this.ctx=ctx;this.env=env;}
  async fetch(request){
    const action=new URL(request.url).pathname.split('/').pop();
    const bearer=(request.headers.get('Authorization')||'').replace(/^Bearer /,'');
    if(!token(bearer))return reply(401,{error:'Unauthorized'});
    // Serialize admission and revocation with storage: concurrent registrations cannot
    // replace a room's owner, and only one live connection may occupy each side.
    return this.ctx.blockConcurrencyWhile(async()=>{
      let room=await this.ctx.storage.get('room');
      if(action==='register'&&request.method==='POST'){
        const guest=request.headers.get('X-Buddy-Guest');
        if(!token(guest))return reply(400,{error:'Invalid guest capability'});
        if(room){
          if(!equal(room.owner,await digest(bearer))||room.revoked)return reply(403,{error:'Room unavailable'});
          return reply(200,{ok:true});
        }
        room={owner:await digest(bearer),guest:await digest(guest),created:Date.now(),expires:Date.now()+30*86400000};
        await this.ctx.storage.put('room',room);await this.ctx.storage.setAlarm(room.expires);
        return reply(201,{ok:true});
      }
      if(!room||room.revoked||room.expires<Date.now())return reply(403,{error:'Room unavailable'});
      const hash=await digest(bearer);
      if(action==='revoke'&&request.method==='POST'){
        if(!equal(hash,room.owner)&&!equal(hash,room.guest))return reply(401,{error:'Unauthorized'});
        room.revoked=true;await this.ctx.storage.put('room',room);
        for(const socket of this.ctx.getWebSockets())socket.close(4003,'Connection revoked');
        return reply(200,{ok:true});
      }
      if(!['0','1'].includes(action)||request.method!=='GET'||request.headers.get('Upgrade')?.toLowerCase()!=='websocket')return reply(400,{error:'WebSocket required'});
      if(!equal(hash,action==='0'?room.owner:room.guest))return reply(401,{error:'Unauthorized'});
      const pair=new WebSocketPair();const client=pair[0],server=pair[1];
      // A mobile/NAT break can leave the old socket half-open indefinitely. Only
      // the already authenticated holder of this side's capability may replace it.
      for(const old of this.ctx.getWebSockets(action)){
        old.serializeAttachment({side:action,superseded:true});
        try{old.close(4001,'Reconnected');}catch{}
      }
      server.serializeAttachment({side:action});this.ctx.acceptWebSocket(server,[action]);
      // Traffic and heartbeats renew live rooms. Abandoned rooms expire automatically.
      room.expires=Date.now()+30*86400000;await this.ctx.storage.put('room',room);await this.ctx.storage.setAlarm(room.expires);
      return new Response(null,{status:101,webSocket:client});
    });
  }
  async webSocketMessage(socket,message){
    if(socket.deserializeAttachment()?.superseded)return;
    if(typeof message==='string'||message.byteLength>MAX_PACKET||message.byteLength<30){socket.close(1008,'Invalid envelope');return;}
    const room=await this.ctx.storage.get('room');
    if(!room||room.revoked){socket.close(4003,'Connection revoked');return;}
    const side=socket.deserializeAttachment()?.side;
    if(!['0','1'].includes(side)){socket.close(1008,'Invalid side');return;}
    for(const peer of this.ctx.getWebSockets(side==='0'?'1':'0')){
      try{peer.send(message);}catch{peer.close(1011,'Reconnect');}
    }
  }
  async webSocketClose(socket,code){try{socket.close(code===1006?1000:code,'Disconnected');}catch{socket.close();}}
  async webSocketError(socket){try{socket.close(1011,'Reconnect');}catch{}}
  async alarm(){
    const room=await this.ctx.storage.get('room');
    if(this.ctx.getWebSockets().length&&!room?.revoked){
      room.expires=Date.now()+30*86400000;await this.ctx.storage.put('room',room);await this.ctx.storage.setAlarm(room.expires);
    }else{await this.ctx.storage.deleteAll();}
  }
}

import {DurableObject} from 'cloudflare:workers';
import worker,{BuddyRoom as RoomProtocol} from './worker.mjs';

export default worker;
export class BuddyRoom extends DurableObject {
  constructor(ctx,env){super(ctx,env);this.protocol=new RoomProtocol(ctx,env);}
  fetch(request){return this.protocol.fetch(request);}
  webSocketMessage(socket,message){return this.protocol.webSocketMessage(socket,message);}
  webSocketClose(socket,code){return this.protocol.webSocketClose(socket,code);}
  webSocketError(socket){return this.protocol.webSocketError(socket);}
  alarm(){return this.protocol.alarm();}
}

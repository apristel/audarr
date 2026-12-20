"""Torrent RPC clients. Use the client-reported content path, never its whole download directory."""
import base64
import json
import re
import time
import urllib.error
import urllib.request
import uuid
import xmlrpc.client
from http.cookiejar import CookieJar

from .util import HttpError


def _source(value):
    if isinstance(value, str) and value.startswith('magnet:?'):
        return value, None
    if isinstance(value, bytes) and value.startswith(b'd') and len(value) <= 10 * 1024 * 1024:
        return None, base64.b64encode(value).decode()
    raise HttpError('Expected torrent metadata or a magnet link')


def _path(folder, name):
    if not folder or not name or name in ('.', '..') or re.search(r'[/\\\x00]',name):
        raise HttpError('Client did not report a safe torrent content path')
    return folder.rstrip('/\\')+'/'+name


def _missing():
    return {'state':'missing','message':'Torrent not found'}


def _state(state, size, left, path=None, message=None):
    size,left=int(size or 0),int(left or 0)
    return dict(state=state,size=size,left=left,path=path,message=message or state,
                progress=round(100*(size-left)/size,1) if size else 0)


class RPC:
    def __init__(self,s):
        self.s=s
        base=(s.get('url_base') or '').strip('/')
        self.url='{}://{}:{}/{}'.format('https' if s.get('ssl') else 'http',
            s.get('host') or 'localhost',s.get('port') or self.port,base or self.endpoint)
        self.opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))
        self.headers={}
        if s.get('username') and self.basic:
            token=(s['username']+':'+s.get('password','')).encode()
            self.headers['Authorization']='Basic '+base64.b64encode(token).decode()

    basic=True
    def request(self,body,xml=False):
        for attempt in range(2):
            req=urllib.request.Request(self.url,data=body if xml else json.dumps(body).encode(),
                headers={**self.headers,'Content-Type':'text/xml' if xml else 'application/json'})
            try:
                with self.opener.open(req,timeout=25) as response:
                    raw=response.read()
                return raw if xml else json.loads(raw)
            except urllib.error.HTTPError as e:
                if e.code==400 and isinstance(self,Aria2):
                    try:return json.loads(e.read())
                    except ValueError:pass
                session=e.headers.get('X-Transmission-Session-Id')
                if e.code==409 and session and not attempt:
                    self.headers['X-Transmission-Session-Id']=session
                    continue
                raise HttpError('Client returned HTTP %d. Check the RPC path and credentials.'%e.code) from e
            except (OSError,ValueError) as e:
                raise HttpError('Cannot read download client response. Check the host, port and RPC path.') from e


class Transmission(RPC):
    port,endpoint=9091,'transmission/rpc'

    def call(self,method,**args):
        r=self.request({'method':method,'arguments':args})
        if r.get('result')!='success':raise HttpError('Transmission: '+str(r.get('result','invalid RPC response')))
        return r.get('arguments',{})

    def test(self):
        return dict(ok=True,version=self.call('session-get')['version'])

    def add(self,source,name,category):
        magnet,data=_source(source)
        r=self.call('torrent-add',**({'filename':magnet} if magnet else {'metainfo':data}))
        if not r.get('torrent-added'):raise HttpError('Transmission did not add a new torrent. Check for duplicates.')
        return r['torrent-added']['hashString'].lower()

    def status(self,ids):
        out={i:_missing() for i in ids}
        fields=['hashString','name','status','totalSize','leftUntilDone','percentDone','downloadDir','error','errorString','metadataPercentComplete']
        for row in self.call('torrent-get',ids=list(out),fields=fields)['torrents']:
            i=row['hashString'].lower()
            if i not in out:continue
            code=row['status']
            if row['error']==3:state='failed'
            elif code in (1,2):state='processing'
            elif row['percentDone']>=1 and row.get('metadataPercentComplete',1)>=1:
                if code:self.call('torrent-stop',ids=[i])
                state='completed'
            else:state={0:'paused',3:'queued'}.get(code,'downloading')
            out[i]=_state(state,row['totalSize'],row['leftUntilDone'],
                _path(row['downloadDir'],row['name']) if state=='completed' else None,row.get('errorString'))
        return out

    def remove(self,did,delete_files=True):
        self.call('torrent-remove',ids=[did],**{'delete-local-data':delete_files})


class Deluge(RPC):
    port,endpoint,basic=8112,'json',False
    connected=False

    def call(self,method,*args):
        r=self.request({'method':method,'params':list(args),'id':1})
        if r.get('error'):raise HttpError('Deluge: '+str(r['error'].get('message','RPC error')))
        return r.get('result')

    def login(self):
        if not self.connected:
            if not self.call('auth.login',self.s.get('password','')):raise HttpError('Deluge Web login failed')
            if not self.call('web.connected'):raise HttpError('Connect Deluge Web to a running daemon first')
            self.connected=True

    def test(self):
        self.login()
        return dict(ok=True,version=self.call('daemon.get_version'))

    def add(self,source,name,category):
        magnet,data=_source(source)
        self.login()
        result=(self.call('core.add_torrent_magnet',magnet,{}) if magnet else
                self.call('core.add_torrent_file','audarr.torrent',data,{}))
        if not isinstance(result,str) or not result:raise HttpError('Deluge did not add a new torrent')
        return result

    def status(self,ids):
        self.login()
        out={i:_missing() for i in ids}
        keys=['state','is_finished','total_wanted','total_done','name','save_path','message','progress']
        for i,r in self.call('core.get_torrents_status',{},keys).items():
            if i not in out:continue
            code=r['state']
            if code=='Error':state='failed'
            elif code in ('Checking','Moving','Allocating'):state='processing'
            elif r['is_finished'] or code=='Seeding':
                if code!='Paused':self.call('core.pause_torrent',[i])
                state='completed'
            else:state={'Paused':'paused','Queued':'queued'}.get(code,'downloading')
            size=r['total_wanted']
            out[i]=_state(state,size,max(0,size-r['total_done']),
                _path(r['save_path'],r['name']) if state=='completed' else None,r.get('message') if state=='failed' else None)
        return out

    def remove(self,did,delete_files=True):
        self.login()
        if self.call('core.remove_torrent',did,delete_files) is False:raise HttpError('Deluge could not remove torrent')


class RTorrent(RPC):
    port,endpoint=80,'RPC2'

    def call(self,method,*args):
        payload=xmlrpc.client.dumps(args,methodname=method).encode()
        try:return xmlrpc.client.loads(self.request(payload,xml=True))[0][0]
        except xmlrpc.client.Fault as e:raise HttpError('rTorrent: '+e.faultString) from e

    def test(self):
        return dict(ok=True,version=self.call('system.client_version'))

    def add(self,source,name,category):
        magnet,_=_source(source)
        marker='audarr-'+uuid.uuid4().hex
        self.call('load.start' if magnet else 'load.raw_start','',magnet or xmlrpc.client.Binary(source),
                  'd.custom1.set='+marker)
        for _ in range(12):
            for i,tag in self.call('d.multicall2','','main','d.hash=','d.custom1='):
                if tag==marker:return i
            time.sleep(.5)
        error=HttpError('rTorrent did not confirm a new job. Check for duplicates before retrying.')
        error.client=True
        raise error

    def status(self,ids):
        out={i:_missing() for i in ids}
        rows=self.call('d.multicall2','','main','d.hash=','d.complete=','d.is_active=',
                       'd.size_bytes=','d.left_bytes=','d.base_path=','d.is_meta=','d.hashing=')
        for i,done,active,size,left,path,meta,checking in rows:
            if i not in out:continue
            if checking or meta:state='processing'
            elif done:
                if active:self.call('d.stop',i)
                state='completed'
            else:state='downloading' if active else 'paused'
            out[i]=_state(state,size,left,path if state=='completed' else None)
        return out

    def remove(self,did,delete_files=True):
        # Erase the job only. Do not run shell commands to remove remote files.
        self.call('d.erase',did)


class Aria2(RPC):
    port,endpoint,basic=6800,'jsonrpc',False

    def call(self,method,*args):
        secret=self.s.get('password')
        params=(['token:'+secret] if secret else [])+list(args)
        r=self.request({'jsonrpc':'2.0','method':'aria2.'+method,'params':params,'id':'audarr'})
        if r.get('error'):raise HttpError('aria2: '+str(r['error'].get('message','RPC error')))
        return r['result']

    def test(self):
        version=self.call('getVersion')
        if 'BitTorrent' not in version.get('enabledFeatures',[]):raise HttpError('aria2 lacks BitTorrent support')
        return dict(ok=True,version=version['version'])

    def add(self,source,name,category):
        magnet,data=_source(source)
        options={'seed-time':'0','check-integrity':'true'}
        return self.call('addUri',[magnet],options) if magnet else self.call('addTorrent',data,[],options)

    def _rows(self,gid):
        rows=[]
        for _ in range(2):
            try:r=self.call('tellStatus',gid,['status','gid','totalLength','completedLength','dir','bittorrent','followedBy','errorMessage'])
            except HttpError as e:
                if 'not found' in str(e).lower():return []
                raise
            rows.append(r)
            if not r.get('followedBy'):break
            gid=r['followedBy'][0]
        return rows

    def status(self,ids):
        out={i:_missing() for i in ids}
        for i in out:
            rows=self._rows(i)
            if not rows:continue
            r=rows[-1]
            state={'complete':'completed','error':'failed','removed':'missing','waiting':'queued',
                   'paused':'paused'}.get(r['status'],'downloading')
            name=r.get('bittorrent',{}).get('info',{}).get('name')
            if state=='completed' and not name:state='processing'
            size=int(r['totalLength'])
            out[i]=_state(state,size,max(0,size-int(r['completedLength'])),
                _path(r['dir'],name) if state=='completed' else None,r.get('errorMessage'))
        return out

    def remove(self,did,delete_files=True):
        for row in reversed(self._rows(did)):
            if row['status'] in ('complete','error','removed'):self.call('removeDownloadResult',row['gid'])
            else:self.call('remove',row['gid'])

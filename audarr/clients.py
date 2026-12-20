"""Usenet download clients: NZBGet (JSON-RPC) and SABnzbd (API). Common interface:
  add(nzb_bytes, name, category) -> download_id
  status(ids) -> {id: {'state','progress','size','left','eta','message','path'}}   state: queued|downloading|paused|
                                                                                          completed|failed|missing
  remove(id, delete_files) ; test()"""
import base64
from http.cookiejar import CookieJar
import json
import re
import time
import urllib.error
import urllib.request
import urllib.parse
import uuid

from . import db
from .util import http, HttpError, log

L = log('client')


class NZBGet:
    def __init__(self, s):
        self.s = s
        scheme = 'https' if s.get('ssl') else 'http'
        self.url = '%s://%s:%s%s/jsonrpc' % (scheme, s.get('host', 'localhost'), s.get('port', 6789),
                                             (s.get('url_base') or '').rstrip('/'))
        auth = base64.b64encode(('%s:%s' % (s.get('username', ''), s.get('password', ''))).encode()).decode()
        self.headers = {'Authorization': 'Basic ' + auth}

    def _rpc(self, method, params):
        r = http(self.url, data={'method': method, 'params': params}, headers=self.headers, timeout=60)
        if isinstance(r, dict) and r.get('error'):
            raise HttpError('NZBGet: %s' % r['error'])
        return (r or {}).get('result') if isinstance(r, dict) else r

    def test(self):
        v = self._rpc('version', [])
        cats = [c for c in (self._rpc('config', []) or []) if str(c.get('Name', '')).endswith('.Name')
                and str(c.get('Name', '')).startswith('Category')]
        names = [c['Value'] for c in cats]
        want = self.s.get('category') or 'Music'
        return {'ok': True, 'version': v, 'categories': names,
                'warning': None if want in names else 'category "%s" not found in NZBGet (it will still work, '
                                                      'but files land in the default folder)' % want}

    def add(self, nzb, name, category):
        content = base64.b64encode(nzb).decode()
        prio = int(self.s.get('priority') or 0)
        nid = self._rpc('append', [name[:200] + '.nzb', content, category, prio, False, bool(self.s.get('add_paused')),
                                   '', 0, 'FORCE', []])
        if not nid or int(nid) <= 0:
            raise HttpError('NZBGet refused the NZB')
        return str(nid)

    def status(self, ids):
        ids = {str(i) for i in ids}
        out = {}
        for g in self._rpc('listgroups', [0]) or []:
            i = str(g.get('NZBID'))
            if i not in ids:
                continue
            st = g.get('Status', '')
            total = (g.get('FileSizeMB') or 0) * 1e6
            left = (g.get('RemainingSizeMB') or 0) * 1e6
            state = 'paused' if 'PAUSED' in st else ('queued' if st == 'QUEUED' else 'downloading')
            health, critical = g.get('Health') or 1000, g.get('CriticalHealth') or 0
            if critical and health < critical:
                # NZBGet's health check parks posts that are missing too much data; they will never finish
                out[i] = {'state': 'failed', 'size': total, 'left': left, 'progress': 0,
                          'message': 'incomplete on usenet (health %.1f%%, needs %.1f%%)' % (health / 10.0, critical / 10.0)}
                continue
            if st in ('PP_QUEUED', 'LOADING_PARS', 'VERIFYING_SOURCES', 'REPAIRING', 'VERIFYING_REPAIRED', 'RENAMING',
                      'UNPACKING', 'MOVING', 'EXECUTING_SCRIPT', 'PP_FINISHED'):
                state = 'processing'
            out[i] = {'state': state, 'size': total, 'left': left,
                      'progress': round(100.0 * (1 - left / total), 1) if total else 0, 'message': st.lower()}
        for h in self._rpc('history', [False]) or []:
            i = str(h.get('NZBID'))
            if i not in ids or i in out:
                continue
            st = h.get('Status', '')
            if st.startswith('SUCCESS') or st.startswith('WARNING/SCRIPT'):
                state = 'completed'
            elif st.startswith('DELETED/COPY') or st.startswith('DELETED/MANUAL'):
                state = 'missing'
            else:
                state = 'failed'
            out[i] = {'state': state, 'size': (h.get('FileSizeMB') or 0) * 1e6, 'left': 0, 'progress': 100,
                      'message': st.lower(), 'path': h.get('FinalDir') or h.get('DestDir')}
        for i in ids - set(out):
            out[i] = {'state': 'missing', 'message': 'not found in NZBGet'}
        return out

    def remove(self, did, delete_files=True):
        did = int(did)
        for g in self._rpc('listgroups', [0]) or []:
            if g.get('NZBID') == did:
                self._rpc('editqueue', ['GroupFinalDelete' if delete_files else 'GroupDelete', '', [did]])
                return
        self._rpc('editqueue', ['HistoryFinalDelete' if delete_files else 'HistoryDelete', '', [did]])


class SABnzbd:
    def __init__(self, s):
        self.s = s
        scheme = 'https' if s.get('ssl') else 'http'
        self.base = '%s://%s:%s%s/api' % (scheme, s.get('host', 'localhost'), s.get('port', 8080),
                                          (s.get('url_base') or '').rstrip('/'))

    def _api(self, params, data=None, headers=None):
        p = dict(params, apikey=self.s.get('api_key', ''), output='json')
        r = http('%s?%s' % (self.base, urllib.parse.urlencode(p)), data=data, headers=headers, timeout=60)
        if isinstance(r, dict) and r.get('status') is False:
            # Finished jobs have already left the queue (SABnzbd 5.1).
            if (params.get('mode') == 'queue' and params.get('name') == 'delete'
                    and r.get('nzo_ids') == [] and not r.get('error')):
                return r
            raise HttpError('SABnzbd: %s' % (r.get('error') or 'request refused'))
        return r

    def test(self):
        v = self._api({'mode': 'version'})
        cats = (self._api({'mode': 'get_cats'}) or {}).get('categories', [])
        want = self.s.get('category') or 'music'
        return {'ok': True, 'version': (v or {}).get('version'), 'categories': cats,
                'warning': None if want in cats else 'category "%s" not found in SABnzbd' % want}

    def add(self, nzb, name, category):
        boundary = uuid.uuid4().hex
        body = (('--%s\r\nContent-Disposition: form-data; name="name"; filename="%s.nzb"\r\n'
                 'Content-Type: application/x-nzb\r\n\r\n' % (boundary, name[:150].replace('"', ''))).encode()
                + nzb + ('\r\n--%s--\r\n' % boundary).encode())
        r = self._api({'mode': 'addfile', 'cat': category, 'priority': self.s.get('priority', -100),
                       'nzbname': name[:150]}, data=body,
                      headers={'Content-Type': 'multipart/form-data; boundary=%s' % boundary})
        ids = (r or {}).get('nzo_ids') or []
        if not ids:
            raise HttpError('SABnzbd refused the NZB')
        return ids[0]

    def status(self, ids):
        ids = {str(i) for i in ids}
        out = {}
        q = (self._api({'mode': 'queue', 'limit': 500}) or {}).get('queue', {})
        for s in q.get('slots', []):
            if s.get('nzo_id') in ids:
                mb, left = float(s.get('mb') or 0), float(s.get('mbleft') or 0)
                st = (s.get('status') or '').lower()
                out[s['nzo_id']] = {'state': 'paused' if st == 'paused' else ('queued' if st == 'queued' else 'downloading'),
                                    'size': mb * 1e6, 'left': left * 1e6, 'progress': float(s.get('percentage') or 0),
                                    'eta': s.get('timeleft'), 'message': st}
        h = (self._api({'mode': 'history', 'limit': 500}) or {}).get('history', {})
        for s in h.get('slots', []):
            i = s.get('nzo_id')
            if i in ids and i not in out:
                st = (s.get('status') or '').lower()
                state = 'completed' if st == 'completed' else ('failed' if st == 'failed' else 'processing')
                out[i] = {'state': state, 'size': s.get('bytes') or 0, 'left': 0, 'progress': 100,
                          'message': s.get('fail_message') or st, 'path': s.get('storage')}
        for i in ids - set(out):
            out[i] = {'state': 'missing', 'message': 'not found in SABnzbd'}
        return out

    def remove(self, did, delete_files=True):
        self._api({'mode': 'queue', 'name': 'delete', 'value': did, 'del_files': int(delete_files)})
        self._api({'mode': 'history', 'name': 'delete', 'value': did, 'del_files': int(delete_files)})


class QBittorrent:
    """qBittorrent Web API; completed torrents stop before import."""
    def __init__(self,s):
        self.s=s
        scheme='https' if s.get('ssl') else 'http'
        self.base='%s://%s:%s%s' % (scheme,s.get('host','localhost'),s.get('port',8080),(s.get('url_base') or '').rstrip('/'))
        self.opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))
        self.logged_in=False

    def _request(self,path,fields=None,body=None,content_type=None):
        if path!='/auth/login' and not self.logged_in:
            self._request('/auth/login',{'username':self.s.get('username',''),'password':self.s.get('password','')})
            self.logged_in=True
        headers={'Referer':self.base+'/'}
        if fields is not None:
            body=urllib.parse.urlencode(fields).encode();headers['Content-Type']='application/x-www-form-urlencoded'
        if content_type:headers['Content-Type']=content_type
        req=urllib.request.Request(self.base+'/api/v2'+path,data=body,headers=headers)
        try:
            with self.opener.open(req,timeout=30) as response:raw=response.read()
        except (urllib.error.URLError,TimeoutError,OSError) as error:
            raise HttpError('Cannot connect to qBittorrent: '+str(error)) from error
        text=raw.decode('utf8','replace')
        if path=='/auth/login' and text.strip() not in ('','Ok.'):raise HttpError('qBittorrent login failed')
        try:return json.loads(text)
        except ValueError:return text

    def _require_stop_limits(self):
        version=str(self._request('/app/webapiVersion') or '')
        nums=re.findall(r'\d+',version)
        if len(nums)<3 or tuple(map(int,nums[:3]))<(2,16,2):
            raise HttpError('Update qBittorrent to a version supporting stop-at-completion share limits (Web API 2.16.2 or newer)')

    def test(self):
        version=self._request('/app/version')
        self._require_stop_limits()
        return {'ok':True,'version':version}

    def add(self,source,name,category):
        self._require_stop_limits()
        tag='audarr-'+uuid.uuid4().hex
        parts=[];boundary=uuid.uuid4().hex
        def field(key,value):
            parts.append(('--'+boundary+'\r\nContent-Disposition: form-data; name="'+key+'"\r\n\r\n'+value+'\r\n').encode())
        field('tags',tag)
        field('ratioLimit','0');field('seedingTimeLimit','0');field('shareLimitsMode','MatchAny');field('shareLimitAction','Stop')
        if category:field('category',category)
        if isinstance(source,str) and source.startswith('magnet:?'):field('urls',source)
        elif isinstance(source,bytes) and source.startswith(b'd') and len(source)<=10*1024*1024:
            parts.append(('--'+boundary+'\r\nContent-Disposition: form-data; name="torrents"; filename="release.torrent"\r\nContent-Type: application/x-bittorrent\r\n\r\n').encode()+source+b'\r\n')
        else:raise HttpError('Indexer did not provide a valid torrent or magnet')
        parts.append(('--'+boundary+'--\r\n').encode())
        result=self._request('/torrents/add',body=b''.join(parts),content_type='multipart/form-data; boundary='+boundary)
        if isinstance(result,dict):
            added=result.get('added_torrent_ids') or []
            if len(added)==1 and not result.get('failure_count'):return added[0]
            raise HttpError('qBittorrent did not add the torrent')
        if str(result).strip() not in ('','Ok.'):raise HttpError('qBittorrent rejected the torrent')
        for _ in range(10):
            rows=self._request('/torrents/info?'+urllib.parse.urlencode({'tag':tag})) or []
            if isinstance(rows,list) and len(rows)==1 and rows[0].get('hash'):return rows[0]['hash']
            time.sleep(.5)
        error=HttpError('qBittorrent accepted the request but did not report the torrent; check qBittorrent before retrying')
        error.client=True
        raise error

    def status(self,ids):
        ids={str(i).lower() for i in ids};out={}
        rows=self._request('/torrents/info?'+urllib.parse.urlencode({'hashes':'|'.join(ids)})) or []
        for row in rows:
            identity=str(row.get('hash','')).lower()
            if identity not in ids:continue
            state=str(row.get('state','')).lower();progress=float(row.get('progress') or 0)
            if state in ('error','missingfiles'):status='failed'
            elif progress>=1 and state not in ('checkingup','checkingresumedata'):status='completed'
            elif state.startswith('paused') or state.startswith('stopped'):status='paused'
            elif state.startswith('queued'):status='queued'
            else:status='downloading'
            out[identity]={'state':status,'progress':round(progress*100,1),'size':row.get('size') or 0,
                           'left':row.get('amount_left') or 0,'message':state,'path':row.get('content_path')}
        for identity in ids-set(out):out[identity]={'state':'missing','message':'not found in qBittorrent'}
        return out

    def remove(self,did,delete_files=True):
        self._request('/torrents/delete',{'hashes':str(did),'deleteFiles':'true' if delete_files else 'false'})


from .torrent_clients import Aria2, Deluge, RTorrent, Transmission

TORRENT_CLIENTS = {'qbittorrent': QBittorrent, 'transmission': Transmission, 'deluge': Deluge,
                   'rtorrent': RTorrent, 'aria2': Aria2}
KINDS = {'nzbget': NZBGet, 'sabnzbd': SABnzbd, **TORRENT_CLIENTS}


def make(row):
    s = row['settings'] if isinstance(row['settings'], dict) else db.jload(row['settings'], {})
    cls = KINDS.get(row['kind'])
    if not cls:
        raise HttpError('unknown download client type %s' % row['kind'])
    return cls(s)


def get(cid):
    r = db.q1('SELECT * FROM download_clients WHERE id=?', (cid,))
    return (r, make(r)) if r else (None, None)


def first_enabled(protocol='usenet'):
    kinds=tuple(TORRENT_CLIENTS) if protocol=='torrent' else ('nzbget','sabnzbd')
    r = db.q1('SELECT * FROM download_clients WHERE enabled=1 AND kind IN (%s) ORDER BY priority, id LIMIT 1' % ','.join('?' for _ in kinds),kinds)
    return (r, make(r)) if r else (None, None)


def category(row):
    s = row['settings'] if isinstance(row['settings'], dict) else db.jload(row['settings'], {})
    return s.get('category') or ('Music' if row['kind'] == 'nzbget' else 'music')

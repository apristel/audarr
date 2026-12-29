"""slskd search/download integration; completed files stay in a dedicated shared spool."""
import base64
import datetime
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import shutil
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import quote, urlsplit

from . import config, db, importer, jobs, quality, song_import
from .util import HttpError, http, inside, norm, tokens

from .search_pacing import SearchPacer, disconnected

_pacer = SearchPacer()
_search_slots=threading.BoundedSemaphore(2)
_check_lock=threading.Lock()
_state_cache=(0,[])


def settings():
    try:
        with open(config.path('soulseek.json')) as stream:return json.load(stream)
    except FileNotFoundError:return {'enabled':False,'url':'','api_key':'','download_path':''}


def configure(body):
    old=settings();url=str(body.get('url',old.get('url',''))).rstrip('/')
    u=urlsplit(url)
    if u.scheme not in ('http','https') or not u.hostname or u.username or u.password or u.query or u.fragment:
        raise ValueError('Enter the slskd HTTP or HTTPS address without credentials')
    path=str(body.get('download_path',old.get('download_path','')))
    if not os.path.isabs(path):raise ValueError('Enter the completed-download directory as Audarr sees it')
    if any(inside(path,r['path']) or inside(r['path'],path) for r in db.q('SELECT path FROM root_folders')):
        raise ValueError('The Soulseek spool must be outside your library root folders')
    value={'enabled':bool(body.get('enabled',old.get('enabled',False))),'url':url,
           'api_key':body.get('api_key') or old.get('api_key',''),'download_path':path}
    mode=body.get('slot_mode','manual' if 'slots' in body else _mode(old))
    if mode not in ('auto','manual'):raise ValueError('Choose automatic or manual download slots')
    value['slot_mode']=mode
    try:slots=int(str(body.get('slots',old.get('slots',4)) if mode=='manual' else old.get('slots',4)))
    except (TypeError,ValueError):slots=0
    if not 1<=slots<=100:raise ValueError('Choose 1 to 100 Soulseek download slots')
    value['slots']=slots
    try:
        rate = int(str(body.get('search_per_minute', old.get('search_per_minute', 8))))
    except (ValueError, TypeError):
        rate = 0
    if not 1 <= rate <= 60:
        raise ValueError('Choose 1 to 60 Soulseek searches per minute')
    value['search_per_minute'] = rate
    if not value['api_key']:raise ValueError('Enter a slskd API key with read/write access')
    target=config.path('soulseek.json');temporary=target+'.tmp'
    with open(temporary,'w') as stream:json.dump(value,stream)
    os.chmod(temporary,0o600);os.replace(temporary,target)
    return status()


def _api(path,body=None,method=None):
    s=settings()
    if not s.get('enabled'):raise ValueError('Enable Soulseek in Settings > Download Clients first')
    return http(s['url']+'/api/v0'+path,data=body,method=method,headers={'X-API-Key':s['api_key']},timeout=4 if path=='/options/startup' else 25)


_slot_cache=None
_slot_lock=threading.Lock()


def _mode(s):
    # Pre-existing explicit limits must survive upgrades.
    return s.get('slot_mode','manual' if 'slots' in s else 'auto')


def _detected(s, refresh=False):
    global _slot_cache
    if not s.get('enabled') or config.library_only():return None
    key=(s.get('url'),hashlib.sha256(s.get('api_key','').encode()).digest())
    with _slot_lock:
        if not refresh and _slot_cache and _slot_cache[0]==key and time.monotonic()<_slot_cache[1]:
            return _slot_cache[2]
        try:
            # Use startup values since slskd applies slot changes only on restart.
            value=_api('/options/startup')['transfers']['download']['slots']
            if type(value) is not int or not 1<=value<=2147483647:value=None
        except (HttpError,OSError,ValueError,TypeError,KeyError):
            value=None
        _slot_cache=(key,time.monotonic()+300,value)
        return value


def slot_limit():
    s=settings()
    if _mode(s)=='manual':return int(s['slots'])
    return _detected(s) or 4


def status(live=False):
    s=settings();result={k:s.get(k) for k in ('enabled','url','download_path')}
    result.update(search_per_minute=s.get('search_per_minute',8),search_status=_pacer.message())
    detected=_detected(s,live)
    mode=_mode(s)
    result.update(slot_mode=mode,detected_slots=detected,
                  effective_slots=s['slots'] if mode=='manual' else detected or 4)
    result.update(slots=s.get('slots',4),api_key_set=bool(s.get('api_key')),available=bool(s.get('enabled') and not config.library_only()))
    if live and s.get('enabled'):
        data=_api('/application')
        result.update(connected=bool(data.get('server',{}).get('isLoggedIn')),username=data.get('user',{}).get('username'))
    return result


def owns(d):return str(d.get('download_id') or '').startswith('soulseek:')


def _allowed():
    if config.library_only():raise ValueError('Downloads are off in Library Only mode')
    if not settings().get('enabled'):raise ValueError('Soulseek is not enabled')


def _sign(value):
    raw=json.dumps(value,separators=(',',':')).encode()
    signature=hmac.new(config.get('host')['session_secret'].encode(),raw,hashlib.sha256).digest()
    return base64.urlsafe_b64encode(signature+raw).decode()


def _offer(token,track_id):
    try:
        if not isinstance(token,str) or len(token)>16000:raise ValueError()
        raw=base64.urlsafe_b64decode(token);signature,payload=raw[:32],raw[32:]
        expected=hmac.new(config.get('host')['session_secret'].encode(),payload,hashlib.sha256).digest()
        if not hmac.compare_digest(expected,signature):raise ValueError()
        item=json.loads(payload)
        if item['track_id']!=track_id or item['expires']<time.time():raise ValueError()
        return item
    except (ValueError,KeyError,TypeError):raise ValueError('Soulseek source expired or changed; search again') from None


def _rate():
    _allowed()
    return settings().get('search_per_minute', 8)


def _connected():
    return bool(_api('/application').get('server', {}).get('isLoggedIn'))


def _peer_results(query):
    while True:
        try:
            return _one_search(query)
        except HttpError as error:
            if not disconnected(error):
                raise
            _pacer.pause()


def _one_search(query):
    sid=str(uuid.uuid4())
    try:
        # slskd forwards this to Soulseek.NET in milliseconds, despite older
        # OpenAPI text describing seconds. Ten milliseconds silently loses peers.
        request = {'id':sid,'searchText':query,'searchTimeout':10000,'fileLimit':1000,'responseLimit':100}
        _pacer.submit(lambda: _api('/searches', request), _connected, _rate)
        # slskd can count live responses before /responses has any rows.
        # Its persistence step may outlast the requested network timeout.
        for _ in range(40):
            time.sleep(1)
            state=_api('/searches/'+sid)
            if state.get('isComplete') or any(x in str(state.get('state','')).lower() for x in ('completed','cancelled','errored')):break
        else:
            raise ValueError('slskd did not finish the search in time. Try this song again.')
        responses=_api('/searches/'+sid+'/responses') or []
        if not responses and state.get('responseCount'):
            for _ in range(3):
                time.sleep(1)
                responses=_api('/searches/'+sid+'/responses') or []
                if responses:break
        if isinstance(responses,dict):
            if 'files' in responses:
                responses=[responses]
            else:
                responses=responses.get('responses',list(responses.values()))
        return [(sid,r) for r in (responses or [])]
    finally:
        try:_api('/searches/'+sid,method='DELETE')
        except Exception:pass



def _recording(stem, artist, album):
    # Only the recording part counts. A repeated album title is not a song match.
    parts = re.split(r'\s+[-–—]\s+', stem)
    while len(parts)>1 and (norm(parts[0]) in (norm(artist),norm(album)) or
                            re.fullmatch(r'\d{1,4}(?:[x.-]\d+)?', parts[0], re.I)):
        parts.pop(0)
    name = ' - '.join(parts)
    name = re.sub(r'^\d{1,4}(?:[x.-]\d+)?[.)_ -]+\s*', '', name)
    return re.sub(r'(?i)\s*[\[(](?:flac|mp3|alac|wav|24bit|16bit)\b.*?[\])]\s*$', '', name)


def _replaceable(track_id):
    return [d for d in db.q("SELECT id,guid,selected_tracks FROM downloads WHERE download_id LIKE 'soulseek:%' AND status='blocked' AND COALESCE(output_path,'')=''")
            if db.jload(d['guid'],{}).get('track_id')==track_id]


def find_sources(track_id):
    _allowed()
    track=db.q1('''SELECT t.*,ar.name artist,al.title album FROM tracks t JOIN albums al ON al.id=t.album_id
                    JOIN artists ar ON ar.id=al.artist_id WHERE t.id=?''',(track_id,))
    if not track:raise ValueError('Song no longer exists')
    _search_slots.acquire()
    try:
        candidates=[];seen=set()
        blocked={str(db.jload(d['guid'],{}).get('username','')).casefold() for d in _replaceable(track_id)}
        artist=track['artist']
        title=track['title']
        queries=[artist+' '+title]
        # Simplify punctuation and edition/guest suffixes for peer indexes.
        short=re.split(r'(?i)\s+(?:feat\.?|ft\.?|featuring)\s+|[([]',title)[0]
        words=re.findall(r'[^\W_]+',short)
        if words:
            queries.append(artist+' '+' '.join(words))
            queries.append(' '.join(words))
            # Some peers ignore short tokens (e.g. "2 Unlimited" and "on a").
            # Simplify only the query, never the artist/title validation below.
            strong=[w for w in artist.split()+words if len(w)>=3]
            if len(strong)>=2 and any(len(w)>=3 for w in words):
                queries.append(' '.join(strong))
        for query in dict.fromkeys(queries):
            if candidates:break
            for sid,response in _peer_results(query):
                if not isinstance(response,dict):continue
                username=response.get('username') or response.get('userName') or ''
                if username.casefold() in blocked:continue
                for file in response.get('files') or []:
                    filename=file.get('filename') or file.get('fileName') or '';extension=os.path.splitext(filename)[1].lower();size=file.get('size') or 0
                    if file.get('isLocked') or extension not in config.get('media')['allowed_extensions'] or not 0<size<=512*1024*1024:continue
                    if not username or (username,filename) in seen:continue
                    seen.add((username,filename));attrs={str(a.get('type')):a.get('value') for a in file.get('attributes') or []}
                    stem=os.path.splitext(filename.replace('\\','/').rsplit('/',1)[-1])[0]
                    recording=_recording(stem,artist,track['album'])
                    title_ok=bool(norm(title)) and norm(title) in (norm(recording),norm(stem))
                    artist_ok=bool(tokens(artist)) and set(tokens(artist)).issubset(tokens(filename))
                    duration=attrs.get('Length') or attrs.get('1') or file.get('length')
                    try:duration=float(duration) if duration is not None else None
                    except (ValueError,TypeError):duration=None
                    score=(50 if title_ok else 0)+(30 if artist_ok else 0)+(10 if response.get('hasFreeUploadSlot') else 0)
                    if not artist_ok:continue
                    if not title_ok and not (len(norm(short)) >= 4 and norm(short)==norm(re.split(r'[([]',recording)[0])):continue
                    if track.get('duration') and duration:score+=10 if abs(track['duration']-float(duration))<=8 else -35
                    offer={'track_id':track_id,'username':username,'filename':filename,'size':size,'search_id':sid,'expires':time.time()+3600}
                    def numeric(value):
                        try:return int(value) if value is not None else None
                        except (ValueError,TypeError):return None
                    qid=quality.from_file(extension,numeric(attrs.get('BitDepth') or file.get('bitDepth')),numeric(attrs.get('BitRate') or file.get('bitRate')),False,None)
                    candidates.append({'token':_sign(offer),'title':stem,'username':username,'size':size,'quality':quality.title(qid),
                                       'duration':duration,'score':score,'suggested':score>=95,'quality_id':qid})
        candidates.sort(key=lambda x:(-x['score'],-x['size']))
        return {'candidates':candidates[:30]}
    finally:
        _search_slots.release()


def queue_batch(items, allow_upgrade=False, automatic_batch=None):
    _allowed()
    if not isinstance(items,list) or not 1<=len(items)<=5000:raise ValueError('Choose between 1 and 5,000 songs')
    prepared=[]
    for item in items:
        if not isinstance(item,dict) or type(item.get('track_id')) is not int:raise ValueError('Choose a destination song')
        offer=_offer(item.get('token'),item['track_id'])
        track=db.q1('''SELECT t.*,a.artist_id,f.path file_path FROM tracks t JOIN albums a ON a.id=t.album_id
                       LEFT JOIN track_files f ON f.id=t.track_file_id WHERE t.id=?''',(item['track_id'],))
        if not track:raise ValueError('A selected song no longer exists')
        replace=item.get('replace_id')
        if replace is not None:
            old=next((d for d in _replaceable(track['id']) if d['id']==replace),None)
            if not old:raise ValueError('Transfer changed. Refresh Activity before replacing it.')
            if db.jload(old['guid'])['username'].casefold()==offer['username'].casefold():
                raise ValueError('Choose a different peer')
            if importer.selected_track_ids([track],db.jload(old['selected_tracks']))!={track['id']}:
                raise ValueError('The selected song changed')
        prepared.append((track,offer,replace))
    queued=[];skipped=[]
    with db.tx() as c:
        active=list(c.execute("SELECT id,selected_tracks FROM downloads WHERE download_id LIKE 'soulseek:%' AND status IN ('queued','downloading','completed','importing','blocked')"))
        targets={}
        for r in active:
            for t in db.jload(r['selected_tracks'],[]):
                if isinstance(t,dict):targets.setdefault(t.get('id'),set()).add(r['id'])
        if len(active)+len(prepared)>5000:raise ValueError('Soulseek queue is full; wait for existing transfers')
        for track,offer,replace in prepared:
            if targets.get(track['id'],set())-{replace} or (not allow_upgrade and track.get('file_path') and os.path.isfile(track['file_path'])):
                skipped.append({'track_id':track['id'],'reason':'Already in library or Activity'});continue
            if replace is not None:
                changed=c.execute("UPDATE downloads SET status='removed',status_message='Replaced with a different peer',updated=? WHERE id=? AND status='blocked' AND download_id LIKE 'soulseek:%' AND COALESCE(output_path,'')=''",(db.now(),replace)).rowcount
                if not changed:raise ValueError('Transfer changed. Refresh Activity.')
            if allow_upgrade:offer['automatic_upgrade']=True
            if automatic_batch:offer['automatic_batch']=automatic_batch
            track.pop('file_path',None);identifier=str(uuid.uuid4())
            did=c.execute('''INSERT INTO downloads(album_id,artist_id,download_id,title,indexer,status,added,updated,guid,selected_tracks,size)
                             VALUES(?,?,?,?,?,'queued',?,?,?,?,?)''',(track['album_id'],track['artist_id'],'soulseek:'+identifier,
                             track['title'],'Soulseek',db.now(),db.now(),db.json_dumps(offer),db.json_dumps([track]),offer['size'])).lastrowid
            c.execute("INSERT INTO commands(name,body,status,queued,trigger) VALUES(?,?,'queued',?,'manual')",('SoulseekDownload',db.json_dumps({'download_id':did}),db.now()))
            queued.append({'id':did,'track_id':track['id']});targets[track['id']]={did}
    jobs._wake.set();return {'queued':queued,'skipped':skipped}


def start(download_id):
    d=db.q1('SELECT * FROM downloads WHERE id=?',(download_id,))
    if not d or not owns(d) or d['status'] not in ('queued','downloading'):return {'skipped':True}
    try:
        _allowed();offer=db.jload(d['guid']);identifier=d['download_id'].split(':',1)[1]
        try:batch=_api('/transfers/downloads/batches/'+identifier)
        except HttpError as error:
            if error.status!=404:raise
            response=_api('/transfers/downloads/batches',{'id':identifier,'username':offer['username'],
                'files':[{'filename':offer['filename'],'size':offer['size']}],
                'options':{'destination':'audarr/'+identifier,'externalId':'audarr-'+str(d['id'])}})
            batch=response.get('batch') or {}
            if response.get('failures') or not batch.get('transfers'):raise ValueError('Peer rejected the Soulseek download; try another source')
        with db.tx() as c:c.execute("UPDATE downloads SET status='downloading',status_message='Queued with Soulseek peer',updated=? WHERE id=? AND status IN ('queued','downloading')",(db.now(),d['id']))
        return {'queued':True}
    except Exception as error:
        with db.tx() as c:c.execute("UPDATE downloads SET status='blocked',status_message=?,updated=? WHERE id=? AND status IN ('queued','downloading')",('Soulseek: '+str(error)[:400],db.now(),d['id']))
        raise


def _flatten(value):
    if isinstance(value,list):
        for v in value:yield from _flatten(v)
    elif isinstance(value,dict):
        if (value.get('batchId') or value.get('id')) and 'filename' in value and 'state' in value:yield value
        for v in value.values():
            if isinstance(v,(dict,list)):yield from _flatten(v)


def _identity(t):
    return t.get('username'),t.get('filename'),t.get('size')


def _resumed(batch, offer, loose, identifier):
    """slskd may restart interrupted downloads as new unbatched transfers."""
    if (batch.get('options') or {}).get('destination')!='audarr/'+identifier:return None
    old=batch.get('transfers') or []
    if len(old)!=1 or old[0].get('exception')!='Application shut down':return None
    if _identity(old[0])!=_identity(offer):return None
    matches=[t for t in loose if t.get('id') and not t.get('batchId') and _identity(t)==_identity(offer)]
    if len(matches)!=1:return None
    def timestamp(value):
        dt=datetime.datetime.fromisoformat(value)
        return dt if dt.tzinfo else dt.replace(tzinfo=datetime.timezone.utc)
    try:delay=(timestamp(matches[0]['requestedAt'])-timestamp(old[0]['endedAt'])).total_seconds()
    except (KeyError,TypeError,ValueError):return None
    return matches[0] if 0<=delay<=60 else None


def _restore_file(root,identifier,offer,loose):
    # Never scan, import or clean the shared fallback directory as a batch.
    uuid.UUID(identifier)
    name=offer['filename'].replace('\\','/').split('/')[-1]
    if not name or name in ('.','..') or Path(name).name!=name:return
    if sum(t['filename'].replace('\\','/').split('/')[-1]==name for t in loose)!=1:return
    source=root/'unknown_batch_id'/name
    folder=root/'audarr'/identifier
    if source.parent.is_symlink() or source.is_symlink() or not source.is_file():return
    if source.stat().st_size!=offer['size'] or folder.parent.is_symlink() or folder.is_symlink():return
    folder.mkdir(parents=True,exist_ok=True)
    if any(folder.iterdir()):return
    source.rename(folder/name)


def _transfer_map(rows,all_transfers):
    transfers={str(t['batchId']):t for t in all_transfers if t.get('batchId')}
    loose=[t for t in all_transfers if not t.get('batchId')]
    if not loose:return transfers,loose
    previous=db.q("SELECT * FROM downloads WHERE download_id LIKE 'soulseek:%' AND status IN ('imported','removed','blocked') AND guid LIKE '%resumed_id%'")
    for d in rows+previous:
        key=d['download_id'].split(':',1)[1]
        if key in transfers:continue
        offer=db.jload(d['guid'],{})
        match=next((t for t in loose if t.get('id')==offer.get('resumed_id') and _identity(t)==_identity(offer)),None)
        if not match and d['status']=='downloading' and any(_identity(t)==_identity(offer) for t in loose):
            try:batch=_api('/transfers/downloads/batches/'+key)
            except HttpError:continue
            match=_resumed(batch,offer,loose,key)
            if match:
                offer['resumed_id']=match['id']
                d['guid']=db.json_dumps(offer)
                db.x("UPDATE downloads SET guid=? WHERE id=? AND download_id=? AND status='downloading'",(d['guid'],d['id'],d['download_id']))
        if match:transfers[key]=match
    return transfers,loose


def _forget(transfer):
    """Remove only a terminal entry belonging to the matched Audarr batch."""
    try:
        _api('/transfers/downloads/'+quote(transfer['username'],safe='')+'/'+
             quote(transfer['id'],safe='')+'?remove=true',method='DELETE')
    except HttpError as error:
        if error.status!=404:raise


def _transfer_message(t):
    state=str(t.get('state') or '')
    if 'Rejected' not in state:return state[:300]
    reason=str(t.get('exception') or '').lower()
    if 'banned' in reason:return 'This peer banned the request. Choose another source.'
    if 'file not shared' in reason:return 'This peer no longer shares the file. Choose another source.'
    return 'The peer rejected this transfer. Choose another source.'


def _clear_replaced_rejections(loose, transfers):
    """Only forget an unbatched rejection tied to a superseded Audarr request."""
    if not loose or not config.get('download')['remove_completed']:
        return
    owned = {t.get('id') for t in transfers.values()}
    for t in loose:
        if (not t.get('id') or t['id'] in owned or t.get('batchId') or t.get('nextAttemptAt')
                or t.get('state') != 'Completed, Rejected' or t.get('bytesTransferred') != 0
                or not all(_identity(t)) or sum(_identity(x) == _identity(t) for x in loose) != 1):
            continue
        try:
            when = datetime.datetime.fromisoformat(t['requestedAt'])
            if not when.tzinfo:
                when = when.replace(tzinfo=datetime.timezone.utc)
            stamp = when.timestamp()
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        candidates = db.q("""SELECT id,status,guid,selected_tracks,updated FROM downloads
            WHERE download_id LIKE 'soulseek:%' AND size=? AND added<=? AND updated>=?""",
            (t['size'], stamp+2, stamp-2))
        matching = [r for r in candidates if _identity(db.jload(r['guid'], {})) == _identity(t)]
        if not matching or any(r['status'] != 'removed' for r in matching):
            continue
        selections = [db.jload(r['selected_tracks'], []) for r in matching]
        if any(len(s) != 1 for s in selections):
            continue
        ids = {s[0].get('id') for s in selections}
        if len(ids) != 1 or not next(iter(ids)):
            continue
        newer = db.q("""SELECT guid,selected_tracks,download_id FROM downloads WHERE id>?
            AND status IN ('queued','downloading','completed','importing','imported')
            AND (download_id LIKE 'soulseek:%' OR download_id LIKE 'plugin:%')""",
            (max(r['id'] for r in matching),))
        if any([x.get('id') for x in db.jload(r['selected_tracks'], [])] == list(ids)
               and (r['download_id'].startswith('plugin:') or db.jload(r['guid'], {}).get('username') != t['username'])
               for r in newer):
            try:
                _forget(t)
            except Exception as error:
                logging.warning('Deferred rejected transfer cleanup: %s', error)


def _reconcile(transfers):
    # Include previous versions' terminal records and retry cleanup after outages.
    for identifier,t in transfers.items():
        state=t.get('state','')
        if 'Completed' not in state or t.get('nextAttemptAt'):continue
        d=db.q1("SELECT * FROM downloads WHERE download_id=?",('soulseek:'+identifier,))
        if not d:continue
        offer=db.jload(d['guid'],{})
        if (t.get('username'),t.get('filename'))!=(offer.get('username'),offer.get('filename')):continue
        if 'Rejected' in state and d['status']=='blocked' and d['status_message']==state:
            db.x("UPDATE downloads SET status_message=? WHERE id=? AND status='blocked' AND download_id=?",
                 (_transfer_message(t),d['id'],d['download_id']))
        if 'Cancelled' in state and not d.get('output_path'):
            with db.tx() as c:
                c.execute("""UPDATE downloads SET status='removed',status_message=?,updated=?
                    WHERE id=? AND download_id=? AND (status='downloading' OR
                    (status='blocked' AND status_message LIKE '%Cancelled%'))""",
                    (state,db.now(),d['id'],d['download_id']))
            d=db.q1('SELECT status FROM downloads WHERE id=?',(d['id'],))
        if config.get('download')['remove_completed'] and (
                (d['status']=='imported' and 'Succeeded' in state) or
                (d['status']=='removed' and ('Cancelled' in state or ('Rejected' in state and t.get('bytesTransferred')==0)))):
            try:_forget(t)
            except Exception as error:logging.warning('Soulseek cleanup deferred for %s: %s',identifier,error)


def _retry_transient(d,offer):
    if not config.get('download').get('redownload_failed') or offer.get('retried'):return False
    offer.pop('resumed_id',None)
    offer.update(retried=True,progress=0)
    with db.tx() as c:
        if not c.execute("""UPDATE downloads SET status='queued',download_id=?,guid=?,updated=?,
            status_message='Retrying interrupted Soulseek transfer' WHERE id=? AND download_id=? AND status='downloading'""",
            ('soulseek:'+str(uuid.uuid4()),db.json_dumps(offer),db.now(),d['id'],d['download_id'])).rowcount:return False
        c.execute("INSERT INTO commands(name,body,status,queued,trigger) VALUES(?,?,'queued',?,'redownload')",
                  ('SoulseekDownload',db.json_dumps({'download_id':d['id']}),db.now()))
    jobs._wake.set()
    return True


def check_downloads():
    if not settings().get('enabled') or config.library_only() or not _check_lock.acquire(blocking=False):return
    try:
        rows=[d for d in db.q("SELECT * FROM downloads WHERE status IN ('downloading','completed','importing')") if owns(d)]
        if not rows and not db.q1("SELECT id FROM downloads WHERE download_id LIKE 'soulseek:%' AND status IN ('blocked','removed','imported') LIMIT 1"):return
        transfers,loose=_transfer_map(rows,list(_flatten(_api('/transfers/downloads'))))
        # Preserve the rejection reason even if a later manual retry in slskd
        # replaced the original batch entry in the global transfer list.
        for old in db.q("SELECT download_id FROM downloads WHERE download_id LIKE 'soulseek:%' AND status='blocked' AND status_message='Completed, Rejected'"):
            key=old['download_id'].split(':',1)[1]
            if key not in transfers:
                try:batch=_api('/transfers/downloads/batches/'+key)
                except HttpError:continue
                for t in batch.get('transfers',[]):
                    if t.get('batchId')==key:transfers[key]=t
        _reconcile(transfers)
        _clear_replaced_rejections(loose, transfers)
        for d in rows:
            identifier=d['download_id'].split(':',1)[1];transfer=transfers.get(identifier)
            if d['status']=='importing' and d.get('file_matches'):
                from . import search
                mappings = db.jload(d['file_matches'])
                if mappings and all(row.get('confirmed_for') == d['download_id'] for row in mappings):
                    continue  # The durable MatchedImport command owns confirmed imports.
                search._import(d,d['output_path'],file_matches=mappings);continue
            if not transfer:
                # A missing batch must not permanently occupy a slot.
                if db.now()-d['updated']<180:continue
                try:_api('/transfers/downloads/batches/'+identifier)
                except HttpError as error:
                    if error.status==404:
                        db.x("UPDATE downloads SET status='blocked',status_message='Batch missing in slskd. Check completed files before retrying.',updated=? WHERE id=? AND download_id=? AND status='downloading'",(db.now(),d['id'],d['download_id']))
                continue
            state=str(transfer.get('state') or '');offer=db.jload(d['guid']);offer['progress']=transfer.get('percentComplete') or 0
            if 'Cancelled' in state:continue
            if transfer.get('username') and (transfer['username'],transfer.get('filename'))!=(offer['username'],offer['filename']):
                db.update('downloads',d['id'],{'status':'blocked','status_message':'Soulseek batch does not match the selected source'})
                continue
            if 'Succeeded' in state:
                root=Path(settings()['download_path']).resolve();folder=root/'audarr'/identifier
                if offer.get('resumed_id')==transfer.get('id') and not transfer.get('batchId'):
                    try:_restore_file(root,identifier,offer,loose)
                    except OSError as error:logging.warning('Cannot recover resumed transfer: %s',error)
                if not folder.is_dir():folder=root/identifier
                if not inside(str(folder.resolve()),str(root)):raise ValueError('Soulseek destination escaped the configured spool')
                audio,_,bad=importer.scan_download(str(folder))
                if bad or len(audio)!=1 or os.path.getsize(audio[0])!=offer['size']:
                    db.update('downloads',d['id'],{'status':'blocked','status_message':'Soulseek completed, but the expected audio file is missing or changed. Check the download path mapping.','output_path':str(folder)});continue
                song_import.finish(d,str(folder),audio[0]);continue
            failed=any(x in state for x in ('Errored','Cancelled','Rejected','Aborted','TimedOut')) and not transfer.get('nextAttemptAt')
            if failed and ('TimedOut' in state or 'Errored' in state) and _retry_transient(d,offer):
                if config.get('download')['remove_completed']:
                    try:_forget(transfer)
                    except Exception as error:logging.warning('Soulseek retry cleanup: %s',error)
                continue
            db.update('downloads',d['id'],{'status':'blocked' if failed else 'downloading','status_message':_transfer_message(transfer) if failed else state[:300],
                                         'guid':db.json_dumps(offer),'updated':db.now()})
    finally:_check_lock.release()


def cleanup(d):
    identifier=d['download_id'].split(':',1)[1];uuid.UUID(identifier)
    root=Path(settings()['download_path']).resolve()
    for folder in (root/'audarr'/identifier,root/identifier):
        if folder.is_dir() and not folder.is_symlink() and inside(str(folder.resolve()),str(root)):
            shutil.rmtree(folder)


def cancel(did):
    d=db.q1('SELECT * FROM downloads WHERE id=?',(did,))
    if not d or not owns(d):return
    if d['status']=='importing':raise ValueError('Import is in progress; wait for it to finish')
    identifier=d['download_id'].split(':',1)[1];offer=db.jload(d['guid'])
    try:
        if offer.get('resumed_id'):_forget({'id':offer['resumed_id'],'username':offer['username']})
        batch=_api('/transfers/downloads/batches/'+identifier)
        for transfer in batch.get('transfers') or []:
            _api('/transfers/downloads/'+quote(offer['username'],safe='')+'/'+quote(transfer['id'],safe='')+'?remove=true',method='DELETE')
    except HttpError as error:
        if error.status!=404:raise
    db.update('downloads',did,{'status':'removed','updated':db.now()})


def retry(did):
    d=db.q1('SELECT * FROM downloads WHERE id=?',(did,))
    if not d or not owns(d):raise ValueError('Soulseek download not found')
    if d.get('output_path') and os.path.isdir(d['output_path']):
        audio,_,bad=importer.scan_download(d['output_path'])
        if len(audio)==1 and not bad:
            db.update('downloads',did,{'status':'completed'})
            result=song_import.finish(d,d['output_path'],audio[0]);return {'ok':result.get('ok',False),'reason':result.get('reason')}
    cancel(did);_allowed()
    db.update('downloads',did,{'status':'queued','download_id':'soulseek:'+str(uuid.uuid4()),'output_path':None,'updated':db.now()})
    return {'ok':True,'id':jobs.enqueue('SoulseekDownload',{'download_id':did})}


def auto_search_album(album_id):
    """Queue only high-confidence individual recordings; imports verify actual tags and quality."""
    _allowed()
    from . import library
    album=db.q1('SELECT * FROM albums WHERE id=?',(album_id,))
    if not album:raise ValueError('Album not found')
    artist=db.q1('SELECT * FROM artists WHERE id=?',(album['artist_id'],))
    profile=library.quality_profile(artist['quality_profile_id'])
    if not profile:raise ValueError('Artist has no quality profile')
    if not db.q1('SELECT id FROM tracks WHERE album_id=? LIMIT 1',(album_id,)):
        library.load_tracks(album)
    tracks=db.q("""SELECT t.*,f.quality file_quality,f.path file_path FROM tracks t
        LEFT JOIN track_files f ON f.id=t.track_file_id WHERE t.album_id=? ORDER BY t.medium,t.number""",(album_id,))
    selections=[];errors=[]
    for track in tracks:
        current=track.get('file_quality') if track.get('file_path') and os.path.isfile(track['file_path']) else None
        if current and (not profile.get('upgrade_allowed') or quality.cutoff_met(profile,current)):continue
        try:
            found=find_sources(track['id'])['candidates']
            for candidate in found:
                qid=candidate.get('quality_id','unknown')
                if not candidate.get('suggested') or not quality.allowed(profile,qid):continue
                if current and not quality.is_upgrade(profile,current,qid):continue
                selections.append({'track_id':track['id'],'token':candidate['token']});break
        except Exception as error:errors.append(str(error))
    result=queue_batch(selections,allow_upgrade=True,automatic_batch=uuid.uuid4().hex) if selections else {'queued':[]}
    queued=result['queued']
    return {'grabbed':bool(queued),'queued':len(queued),'reason':'; '.join(errors[:3]) if errors else 'No confident Soulseek matches','incomplete':bool(errors)}


def continue_automatic_batch(download):
    """After every song in a partial automatic batch imported, search for the remainder."""
    offer=db.jload(download.get('guid'),{})
    batch=offer.get('automatic_batch')
    if not batch:return
    rows=db.q("SELECT status,guid FROM downloads WHERE album_id=? AND download_id LIKE 'soulseek:%'",(download['album_id'],))
    members=[r for r in rows if db.jload(r.get('guid'),{}).get('automatic_batch')==batch]
    if not members or any(r['status']!='imported' for r in members):return
    missing=db.q1('SELECT id FROM tracks WHERE album_id=? AND track_file_id IS NULL LIMIT 1',(download['album_id'],))
    if missing:jobs.enqueue('AlbumSearch',{'album_id':download['album_id']},trigger='source-fallback')

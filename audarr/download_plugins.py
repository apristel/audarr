"""Optional local download providers. JSON over stdin/stdout; no OAuth data is passed.

Providers are separately installed executables, not remotely loaded code. They run
with the service's OS permissions. Uncertain recordings stop for track mapping.
"""
import json
import hashlib
import os
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import uuid
import urllib.request
from urllib.parse import parse_qs, urlsplit
from pathlib import Path

from . import config, db, importer, jobs
from .util import inside, norm, title_match, tokens

PREFIX = 'plugin:youtube:'
_running = {}
_lock = threading.RLock()
_inspect_slots = threading.BoundedSemaphore(2)
_install_lock = threading.Lock()
MAX_PENDING = 5000


def install():
    """Install only the checksum-verified provider from this exact Audarr release."""
    if not re.fullmatch(r'\d+\.\d+\.\d+',config.VERSION):
        raise ValueError('Automatic plugin installation requires a published stable Audarr version')
    if not _install_lock.acquire(blocking=False):raise ValueError('The plugin is already being installed')
    try:
        filename='audarr-youtube.exe' if config.WINDOWS else 'audarr-youtube.pyz'
        base='https://github.com/apristel/audarr/releases/download/v'+config.VERSION+'/'
        try:
            with urllib.request.urlopen(base+'SHA256SUMS.txt',timeout=30) as response:
                checks=response.read(100000).decode()
            expected=None
            for line in checks.splitlines():
                parts=line.split()
                if len(parts)==2 and parts[1].lstrip('*')==filename:expected=parts[0]
            if not expected or not re.fullmatch(r'[0-9a-f]{64}',expected):
                raise ValueError('No verified YouTube plugin is available in this release')
            folder=config.path('plugins','youtube',config.VERSION);os.makedirs(folder,exist_ok=True)
            target=os.path.join(folder,filename);temporary=target+'.part'
            digest=hashlib.sha256();total=0
            try:
                with urllib.request.urlopen(base+filename,timeout=60) as response,open(temporary,'wb') as stream:
                    while True:
                        chunk=response.read(1024*1024)
                        if not chunk:break
                        total+=len(chunk)
                        if total>100*1024*1024:raise ValueError('Plugin package is larger than expected')
                        digest.update(chunk);stream.write(chunk)
                if digest.hexdigest()!=expected:raise ValueError('Plugin checksum failed; the existing provider was kept')
                if os.path.isfile(target) and hashlib.sha256(Path(target).read_bytes()).hexdigest()==expected:
                    os.unlink(temporary)
                else:os.replace(temporary,target)
                if not config.WINDOWS:os.chmod(target,0o755)
            finally:
                if os.path.exists(temporary):os.unlink(temporary)
        except (OSError,UnicodeError) as error:
            raise ValueError('Could not install the release plugin: '+str(error)[:250]) from None
        config.update('download_plugins',{'youtube_enabled':True,'youtube_command':target})
        return status()
    finally:_install_lock.release()


def canonical_url(raw):
    if not isinstance(raw,str) or len(raw)>2048:
        raise ValueError('Enter a YouTube video URL')
    u=urlsplit(raw.strip())
    if u.scheme!='https' or u.username or u.password or u.port not in (None,443):
        raise ValueError('Use an HTTPS YouTube video URL')
    if u.hostname=='youtu.be':
        video=u.path.strip('/')
    elif u.hostname in ('youtube.com','www.youtube.com','music.youtube.com','m.youtube.com'):
        video=(parse_qs(u.query).get('v') or [''])[0] if u.path=='/watch' else u.path.rsplit('/',1)[-1] if re.fullmatch(r'/(shorts|embed)/[^/]+',u.path) else ''
    else:
        raise ValueError('Only YouTube video URLs are supported')
    if not re.fullmatch(r'[A-Za-z0-9_-]{11}',video):
        raise ValueError('Choose a single video URL')
    return 'https://www.youtube.com/watch?v='+video


def find_sources(track_id):
    _command()
    t=db.q1('''SELECT t.*,ar.name artist,a.title album FROM tracks t JOIN albums a ON a.id=t.album_id
               JOIN artists ar ON ar.id=a.artist_id WHERE t.id=?''',(track_id,))
    if not t:
        raise ValueError('Destination song no longer exists')
    if not _inspect_slots.acquire(blocking=False):
        raise ValueError('YouTube source lookup is busy; try again shortly')
    try:
        result=call({'action':'search','query':(t['artist']+' '+t['title']+' official audio')[:300]})
    finally:
        _inspect_slots.release()
    candidates=[]
    for c in (result.get('candidates') or [])[:5]:
        if not isinstance(c,dict):continue
        try:url=canonical_url(c.get('url'))
        except ValueError:continue
        title=str(c.get('title') or '')[:500];artist=str(c.get('artist') or '')[:200]
        artist_ok=set(tokens(t['artist'])).issubset(set(tokens(title+' '+artist)))
        recording=norm(title).replace(norm(t['artist']),'').strip()
        for suffix in ('official music video','official video','official audio','lyrics video','lyrics'):
            recording=recording.removesuffix(norm(suffix)).strip()
        strong=artist_ok and title_match(recording,t['title'])>=0.85
        variants={'live','remix','karaoke','cover','instrumental','acoustic','sped','slowed'}
        strong=strong and not ((set(tokens(title))&variants)-set(tokens(t['title']+' '+t['album'])))
        if t.get('duration') and c.get('duration'):
            strong=strong and abs(t['duration']-float(c['duration']))<=max(15,t['duration']*0.12)
        candidates.append({'url':url,'title':title,'artist':artist,'duration':c.get('duration'),'suggested':strong})
    return {'candidates':candidates}


def queue_batch(items):
    """Atomically enqueue an explicit batch; duplicates and existing audio are skipped."""
    _command()
    if not isinstance(items,list) or not 1<=len(items)<=MAX_PENDING:
        raise ValueError('Choose between 1 and 5,000 songs')
    prepared=[]
    for item in items:
        if not isinstance(item,dict) or type(item.get('track_id')) is not int:
            raise ValueError('Each song needs a destination track')
        url=canonical_url(item.get('url'))
        t=db.q1('''SELECT t.*,a.artist_id,f.path file_path FROM tracks t JOIN albums a ON a.id=t.album_id
                    LEFT JOIN track_files f ON f.id=t.track_file_id WHERE t.id=?''',(item['track_id'],))
        if not t:raise ValueError('A destination song no longer exists; refresh the selection')
        prepared.append((t,url,item.get('replace_id')))
    queued=[];skipped=[]
    with db.tx() as c:
        existing=[dict(r) for r in c.execute("SELECT album_id,guid,selected_tracks,status FROM downloads WHERE download_id LIKE 'plugin:%' AND status IN ('queued','downloading','blocked','importing')")]
        used={(r['album_id'],r['guid']) for r in existing}
        targets={t.get('id') for r in existing for t in db.jload(r['selected_tracks'],[]) if isinstance(t,dict)}
        pending=sum(r['status']!='blocked' for r in existing)
        for t,url,replace in prepared:
            reason=('Already in library' if t.get('file_path') and os.path.isfile(t['file_path']) else
                    'Already queued or waiting in Activity' if t['id'] in targets or (t['album_id'],url) in used else None)
            if reason:
                skipped.append({'track_id':t['id'],'reason':reason});continue
            if pending>=MAX_PENDING:
                raise ValueError('The plugin queue is full (5,000 active songs); nothing from this batch was queued')
            if replace is not None:
                if type(replace) is not int:raise ValueError('Invalid replacement request')
                previous=c.execute('''SELECT selected_tracks FROM downloads WHERE id=? AND status='blocked'
                    AND album_id=? AND download_id LIKE 'soulseek:%' AND COALESCE(output_path,'')='' ''',(replace,t['album_id'])).fetchone()
                if not previous:raise ValueError('The request changed. Refresh Activity.')
                selection=db.jload(previous['selected_tracks'],[])
                if len(selection)!=1 or selection[0].get('id')!=t['id'] or importer.selected_track_ids([t],selection)!={t['id']}:
                    raise ValueError('The requested song changed. Refresh Activity.')
                c.execute("UPDATE downloads SET status='removed',status_message='Replaced via YouTube',updated=? WHERE id=?",(db.now(),replace))
            token=uuid.uuid4().hex;t.pop('file_path',None)
            did=c.execute('''INSERT INTO downloads(album_id,artist_id,download_id,title,indexer,status,added,updated,guid,selected_tracks)
                             VALUES(?,?,?,?,?,'queued',?,?,?,?)''',
                          (t['album_id'],t['artist_id'],PREFIX+token,t['title'],'YouTube plugin',db.now(),db.now(),url,db.json_dumps([t]))).lastrowid
            cid=c.execute("INSERT INTO commands(name,body,status,queued,trigger) VALUES(?,?,'queued',?,'manual')",
                          ('PluginDownload',db.json_dumps({'download_id':did}),db.now())).lastrowid
            queued.append({'id':did,'track_id':t['id'],'command_id':cid})
            targets.add(t['id']);used.add((t['album_id'],url));pending+=1
    jobs._wake.set()
    return {'queued':queued,'skipped':skipped}


def _kill(process):
    if process.poll() is not None:
        return
    if os.name == 'nt':
        subprocess.run(['taskkill','/PID',str(process.pid),'/T','/F'], capture_output=True,
                       creationflags=subprocess.CREATE_NO_WINDOW, timeout=15)
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    process.kill(); process.wait()


def cancel(did):
    with _lock:
        process = _running.get(did)
        if process:
            _kill(process)


def cleanup(download):
    if not owns(download):
        return
    token=download['download_id'][len(PREFIX):]
    if len(token)!=32 or any(c not in '0123456789abcdef' for c in token):
        return
    folder=config.path('plugin-downloads',token)
    if os.path.isdir(folder) and not os.path.islink(folder):
        shutil.rmtree(folder)


def owns(download):
    return str(download.get('download_id') or '').startswith(PREFIX)


def status():
    cfg = config.get('download_plugins')
    command = cfg['youtube_command']
    managed = managed_package(command)
    return {'id':'youtube', 'name':'YouTube', 'enabled':cfg['youtube_enabled'],
            'managed':bool(managed), 'package_release':managed,
            'auto_import_confident':cfg['auto_import_confident'],
            'installed':bool(shutil.which(command)), 'command':command,
            'available':bool(cfg['youtube_enabled'] and shutil.which(command) and not config.library_only())}


def managed_package(command):
    try:
        relative = Path(command).resolve().relative_to(Path(config.path('plugins','youtube')).resolve())
        if len(relative.parts)==2 and re.fullmatch(r'\d+\.\d+\.\d+', relative.parts[0]) and relative.parts[1] in ('audarr-youtube.exe','audarr-youtube.pyz'):
            return relative.parts[0]
    except (ValueError, OSError):
        pass
    return None


def uninstall():
    """Remove only our managed executable; keep music, download files and custom providers."""
    if not _install_lock.acquire(blocking=False):raise ValueError('Wait for the current plugin operation to finish')
    try:
        if db.q1("SELECT id FROM downloads WHERE download_id LIKE 'plugin:youtube:%' AND status IN ('queued','downloading','completed','importing') LIMIT 1"):
            raise ValueError('Finish or remove active YouTube downloads before uninstalling the provider')
        command=config.get('download_plugins')['youtube_command']
        if not managed_package(command):raise ValueError('This is a custom provider. Disable it here and manage its files on the server.')
        target=Path(command)
        if target.is_symlink():raise ValueError('Manage linked provider files on the server')
        if target.is_file():target.unlink()
        config.update('download_plugins',{'youtube_enabled':False,'youtube_command':config.DEFAULTS['download_plugins']['youtube_command']})
        return status()
    finally:_install_lock.release()


def catalog():
    from . import soulseek
    youtube=status();service=soulseek.status()
    release=config.VERSION if re.fullmatch(r'\d+\.\d+\.\d+',config.VERSION) else None
    base='https://github.com/apristel/audarr/releases/download/v'+release+'/' if release else ''
    return {'library_only':config.library_only(),'release':config.VERSION,'plugins':[
        dict(youtube,kind='package',title='YouTube audio',tagline='Give missing playlist songs another way into your library.',
             description='Choose songs from a playlist or across an artist. Try your indexers first, then choose recordings. Confident matches import automatically; uncertain ones wait for review. Separate from read-only Google sign-in.',
             downloads=[{'label':'Windows · .exe','url':base+'audarr-youtube.exe'},
                        {'label':'Linux / Docker · .pyz','url':base+'audarr-youtube.pyz'},
                        {'label':'SHA-256 checksums','url':base+'SHA256SUMS.txt'}] if release else []),
        dict(service,id='soulseek',kind='connector',title='Soulseek',installed=True,managed=False,
             tagline='Find selected songs through your own slskd service.',
             description='The connector is included in Audarr. Connect a running slskd service and choose peer files inside Audarr. Completed files use your shared download folder and the same match-review flow. No library sharing is configured automatically.',downloads=[])
    ]}


def _command():
    s = status()
    if config.library_only():
        raise ValueError('Downloads are off in Library Only mode')
    if not s['enabled']:
        raise ValueError('Enable the optional YouTube plugin in Settings > Download Clients first')
    executable = shutil.which(s['command'])
    if not executable:
        raise ValueError('YouTube plugin is not installed on the Audarr server; check its executable path')
    return executable


def call(payload, timeout=45, download_id=None):
    executable = _command()
    # Pass a minimal environment, never application tokens, secrets or OAuth files.
    env = {k:v for k,v in os.environ.items() if k.upper() in
           {'PATH','SYSTEMROOT','WINDIR','TEMP','TMP','TMPDIR','LANG','LC_ALL','SSL_CERT_FILE','SSL_CERT_DIR'}}
    kw = {'creationflags':subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {'start_new_session':True}
    with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
        process = subprocess.Popen([executable], stdin=subprocess.PIPE, stdout=output, stderr=errors, env=env, **kw)
        try:
            if download_id is not None:
                with _lock:
                    _running[download_id]=process
                    current=db.q1('SELECT status FROM downloads WHERE id=?',(download_id,))
                    if not current or current['status']=='removed':
                        _kill(process)
                        raise ValueError('Download cancelled')
            process.communicate(json.dumps(dict(payload, protocol=1)).encode(), timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill(process)
            raise ValueError('Download plugin timed out; the job can be retried') from None
        finally:
            if download_id is not None:
                with _lock:
                    _running.pop(download_id,None)
        output.seek(0)
        raw = output.read(1_000_001)
        if len(raw) > 1_000_000:
            raise ValueError('Download plugin response is too large')
        try:
            response = json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            raise ValueError('Download plugin returned an invalid response; check the installed plugin version') from None
        if not isinstance(response, dict) or response.get('protocol') != 1:
            raise ValueError('Download plugin protocol version is incompatible')
        if process.returncode or response.get('error'):
            raise ValueError(str(response.get('error') or 'Download plugin failed')[:500])
        return response


def inspect(url):
    if not isinstance(url, str) or len(url) > 2048:
        raise ValueError('Enter a YouTube video URL')
    if not _inspect_slots.acquire(blocking=False):
        raise ValueError('Two videos are already being checked; try again shortly')
    try:
        result = call({'action':'inspect','url':url})
    finally:
        _inspect_slots.release()
    return {k:result.get(k) for k in ('url','title','artist','duration','format')}


def queue(url, track_id):
    _command()
    if type(track_id) is not int:
        raise ValueError('Choose a destination song')
    track = db.q1('SELECT t.*,a.artist_id FROM tracks t JOIN albums a ON a.id=t.album_id WHERE t.id=?', (track_id,))
    if not track:
        raise ValueError('Destination song no longer exists')
    # Inspect before creating a job; the provider returns a canonical single-video URL.
    source = inspect(url)
    token = uuid.uuid4().hex
    with db.tx() as c:
        if c.execute("SELECT COUNT(*) FROM downloads WHERE download_id LIKE 'plugin:%' AND status IN ('queued','downloading','importing')").fetchone()[0] >= MAX_PENDING:
            raise ValueError('The plugin queue is full; wait for a download to finish')
        duplicate = c.execute("SELECT id FROM downloads WHERE guid=? AND album_id=? AND download_id LIKE 'plugin:%' AND status IN ('queued','downloading','blocked','importing')",
                              (source['url'],track['album_id'])).fetchone()
        if duplicate:
            raise ValueError('This video is already in Activity for the selected album')
        did = c.execute('''INSERT INTO downloads(album_id,artist_id,download_id,title,indexer,status,added,updated,guid,selected_tracks)
                           VALUES(?,?,?,?,?,'queued',?,?,?,?)''',
                        (track['album_id'],track['artist_id'],PREFIX+token,str(source['title'] or 'YouTube audio')[:500],
                         'YouTube plugin',db.now(),db.now(),source['url'],db.json_dumps([track]))).lastrowid
        cid = c.execute("INSERT INTO commands(name,body,status,queued,trigger) VALUES(?,?,'queued',?,'manual')",
                        ('PluginDownload',db.json_dumps({'download_id':did}),db.now())).lastrowid
    jobs._wake.set()
    return {'id':did,'command_id':cid}


def download(download_id):
    d = db.q1('SELECT * FROM downloads WHERE id=?', (download_id,))
    if d and owns(d) and d['status']=='importing' and d.get('file_matches'):
        from . import search
        return search._import(d,d['output_path'],file_matches=db.jload(d['file_matches']))
    if not d or not owns(d) or d['status'] not in ('queued','downloading'):
        return {'skipped':'download no longer queued'}
    folder = config.path('plugin-downloads', d['download_id'][len(PREFIX):])
    try:
        _command()
        os.makedirs(folder, exist_ok=True)
        if not importer.free_space_ok(folder, 512 * 1024 * 1024):
            raise ValueError('Not enough free space for a plugin download')
        db.update('downloads',d['id'],{'status':'downloading','output_path':folder,'updated':db.now(),
                                     'status_message':'Downloading audio · confident matches import automatically'})
        result = call({'action':'download','url':d['guid'],'output_dir':folder}, timeout=1800,download_id=d['id'])
        files = result.get('files')
        if not isinstance(files,list) or len(files) != 1 or not isinstance(files[0],str):
            raise ValueError('Expected one audio file from this video')
        path = os.path.realpath(os.path.join(folder,files[0]))
        if not inside(path,os.path.realpath(folder)) or not os.path.isfile(path):
            raise ValueError('Plugin output is outside its download folder or missing')
        audio, _, bad = importer.scan_download(folder)
        if bad or len(audio) != 1:
            raise ValueError('Plugin output must contain exactly one audio file and no executables')
        from . import song_import
        return song_import.finish(d,folder,path,result)
    except Exception as e:
        with db.tx() as c:
            c.execute("UPDATE downloads SET status='blocked',status_message=?,updated=? WHERE id=? AND status IN ('queued','downloading')",
                      ('Plugin download failed: '+str(e)[:400],db.now(),d['id']))
        raise


def retry(did):
    d = db.q1('SELECT * FROM downloads WHERE id=?',(did,))
    if not d or not owns(d) or d['status'] != 'blocked':
        raise ValueError('Plugin download is not waiting for a retry')
    _command()
    with db.tx() as c:
        if not c.execute("UPDATE downloads SET status='queued',status_message='Retry queued',updated=? WHERE id=? AND status='blocked'",(db.now(),did)).rowcount:
            raise ValueError('Plugin download is already queued')
        cid=c.execute("INSERT INTO commands(name,body,status,queued,trigger) VALUES(?,?,'queued',?,'manual')",('PluginDownload',db.json_dumps({'download_id':did}),db.now())).lastrowid
    jobs._wake.set()
    return {'id':cid,'ok':True}

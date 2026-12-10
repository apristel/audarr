"""Versioned official plugins with stable capability hooks and independent packages."""
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import urllib.request
import zipfile

from . import config, recognition

REGISTRY='https://raw.githubusercontent.com/apristel/audarr-plugins/main/catalog.json'
DOWNLOADS='https://github.com/apristel/audarr-plugins/releases/download/'
CAPABILITIES={'lyrics.lookup','audio.identify'}
_lock=threading.RLock()
_active={}
_slots=threading.BoundedSemaphore(2)


def version(value):
    m=re.fullmatch(r'(\d+)\.(\d+)\.(\d+)',str(value))
    if not m:raise ValueError('Invalid plugin version')
    return tuple(map(int,m.groups()))


def root():
    p=Path(config.path('extensions'));p.mkdir(mode=0o700,exist_ok=True)
    if p.is_symlink():raise ValueError('The plugin directory must not be a symbolic link')
    return p


def _read(path,default):
    try:
        if path.stat().st_size>2000000:raise ValueError('Plugin metadata is too large')
        return json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:return default


def _write(path,value):
    temporary=None
    try:
        with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=path.parent,delete=False) as stream:
            temporary=Path(stream.name);json.dump(value,stream,ensure_ascii=True,indent=2)
        os.chmod(temporary,0o600);os.replace(temporary,path)
    finally:
        if temporary:temporary.unlink(missing_ok=True)


def _validate(item):
    if not isinstance(item,dict) or not re.fullmatch(r'[a-z][a-z0-9-]{0,39}',str(item.get('id',''))):raise ValueError('Invalid plugin ID')
    if item['id'] in ('youtube','soulseek'):raise ValueError('Plugin ID is reserved')
    for key in ('version','min_core'):version(item.get(key))
    if item.get('protocol')!=1 or item.get('capability') not in CAPABILITIES:raise ValueError('This plugin needs unsupported capabilities')
    name='audarr-'+item['id']+'-'+item['version']+'.zip'
    if item.get('filename')!=name or not re.fullmatch('[0-9a-f]{64}',str(item.get('sha256',''))):raise ValueError('Invalid plugin package')
    return {k:str(item.get(k,''))[:2000] for k in ('id','version','min_core','capability','filename','sha256','title','tagline','description','privacy')}|{'protocol':1}


def registry(refresh=False):
    with _lock:
        path=root()/'catalog.json'
        bundled=Path(__file__).resolve().parent/'plugin_catalog.json'
        data=_read(path,None) or _read(bundled,{'schema':1,'plugins':[]})
        if refresh:
            request=urllib.request.Request(REGISTRY,headers={'User-Agent':'Audarr/'+config.VERSION})
            try:
                with urllib.request.urlopen(request,timeout=20) as response:raw=response.read(200001)
                if len(raw)>200000:raise ValueError('Plugin catalogue is too large')
                data=json.loads(raw)
            except (OSError,ValueError) as error:raise ValueError('Could not refresh the official plugin catalogue. Try again later.') from error
        if not isinstance(data,dict) or data.get('schema')!=1 or not isinstance(data.get('plugins'),list) or len(data['plugins'])>100:
            raise ValueError('Unsupported plugin catalogue')
        items=[_validate(item) for item in data['plugins']]
        if len({x['id'] for x in items})!=len(items):raise ValueError('Duplicate plugin IDs')
        if refresh:_write(path,{'schema':1,'plugins':items})
        return items


def _state():
    value=_read(root()/'installed.json',{})
    return value if isinstance(value,dict) else {}


def _directory(pid,release):
    if not re.fullmatch(r'[a-z][a-z0-9-]{0,39}',str(pid)):raise ValueError('Invalid plugin ID')
    version(release)
    p=root()/pid/release
    if not p.resolve().is_relative_to(root().resolve()) or (root()/pid).is_symlink() or p.is_symlink():raise ValueError('Plugin directory escaped its managed location')
    return p


def _package_path(filename):
    folder=root()/'packages';folder.mkdir(mode=0o700,exist_ok=True)
    if folder.is_symlink():raise ValueError('Plugin package cache cannot be a symbolic link')
    path=folder/filename
    if path.is_symlink():raise ValueError('Linked plugin packages cannot be installed')
    return path


def catalog(refresh=False):
    with _lock:
        items={p['id']:p for p in registry(refresh)};state=_state();rows=[]
        for pid,s in state.items():
            if pid not in items:
                manifest=_read(_directory(pid,s['version'])/'manifest.json',{})
                if manifest:items[pid]=_validate(manifest|{'sha256':s['sha256'],'filename':'audarr-'+pid+'-'+s['version']+'.zip'})
        for pid,p in items.items():
            s=state.get(pid,{});directory=_directory(pid,s.get('version',p['version']))
            installed=bool(s and (directory/'plugin.py').is_file() and (directory/'manifest.json').is_file())
            compatible=version(p['min_core'])<=version(config.VERSION)
            rows.append(p|{'kind':'feature','installed':installed,'enabled':bool(installed and s.get('enabled')),
                'managed':installed,'installed_version':s.get('version') if installed else None,'compatible':compatible,
                'available':bool(installed and s.get('enabled')),'update_available':bool(installed and version(p['version'])>version(s['version'])),
                'downloads':[{'label':'Universal plugin package · .zip','url':DOWNLOADS+pid+'-v'+p['version']+'/'+p['filename']}],
                'runtime_ready':all(recognition.tools()) if p['capability']=='audio.identify' else True})
        return rows


def install(pid):
    with _lock:
        if _active.get(pid):raise ValueError('This plugin is busy; try again when its request finishes')
        p=next((x for x in registry() if x['id']==pid),None)
        if not p:raise ValueError('Plugin is not in the official catalogue')
        if version(p['min_core'])>version(config.VERSION):raise ValueError('Update Audarr to '+p['min_core']+' before installing this plugin')
        url=DOWNLOADS+pid+'-v'+p['version']+'/'+p['filename']
        cached=_package_path(p['filename'])
        raw=cached.read_bytes() if cached.is_file() and cached.stat().st_size<=2000000 else None
        if raw is None or hashlib.sha256(raw).hexdigest()!=p['sha256']:
            try:
                with urllib.request.urlopen(url,timeout=45) as response:raw=response.read(2000001)
            except OSError:raise ValueError('Could not download the official plugin package. Try again later.') from None
        if len(raw)>2000000 or hashlib.sha256(raw).hexdigest()!=p['sha256']:raise ValueError('Plugin checksum failed; existing installation kept')
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                entries=archive.infolist()
                if len(entries)!=2 or {e.filename for e in entries}!={'plugin.py','manifest.json'} or any(e.file_size>1000000 or ((e.external_attr>>16)&0o170000) not in (0,0o100000) for e in entries):
                    raise ValueError('Invalid plugin archive')
                manifest=json.loads(archive.read('manifest.json'))
                if any(manifest.get(k)!=p.get(k) for k in ('id','version','min_core','protocol','capability')):raise ValueError('Plugin manifest does not match its catalogue entry')
                script=archive.read('plugin.py');compile(script,'plugin.py','exec')
        except (zipfile.BadZipFile,KeyError,SyntaxError,UnicodeError) as error:raise ValueError('Invalid plugin archive; existing installation kept') from error
        directory=_directory(pid,p['version']);directory.parent.mkdir(mode=0o700,exist_ok=True)
        directory.mkdir(mode=0o700,exist_ok=True)
        if (directory/'plugin.py').is_symlink() or (directory/'manifest.json').is_symlink():raise ValueError('Linked plugin files cannot be replaced')
        # A version directory is written only after all package checks pass.
        with tempfile.NamedTemporaryFile(dir=directory,delete=False) as stream:
            temporary=Path(stream.name);stream.write(script)
        os.chmod(temporary,0o600);os.replace(temporary,directory/'plugin.py')
        _write(directory/'manifest.json',manifest)
        if not cached.exists() or hashlib.sha256(cached.read_bytes()).hexdigest()!=p['sha256']:
            with tempfile.NamedTemporaryFile(dir=cached.parent,delete=False) as stream:
                temporary=Path(stream.name);stream.write(raw)
            os.chmod(temporary,0o600);os.replace(temporary,cached)
        state=_state()
        for other,s in state.items():
            m=_read(_directory(other,s['version'])/'manifest.json',{})
            if m.get('capability')==p['capability']:s['enabled']=False
        state[pid]={'version':p['version'],'sha256':p['sha256'],'enabled':True}
        _write(root()/'installed.json',state)
        return next(p for p in catalog() if p['id']==pid)


def enable(pid,value):
    if type(value) is not bool:raise ValueError('Choose enabled or disabled')
    with _lock:
        state=_state()
        if pid not in state:raise ValueError('Install this plugin first')
        capability=_read(_directory(pid,state[pid]['version'])/'manifest.json',{})['capability']
        if value:
            for other,s in state.items():
                if _read(_directory(other,s['version'])/'manifest.json',{}).get('capability')==capability:s['enabled']=False
        state[pid]['enabled']=value;_write(root()/'installed.json',state)
        return next(p for p in catalog() if p['id']==pid)


def uninstall(pid):
    with _lock:
        state=_state()
        if pid not in state:raise ValueError('Plugin is not installed')
        if _active.get(pid):raise ValueError('This plugin is busy; try again when its request finishes')
        directory=_directory(pid,state[pid]['version'])
        for name in ('plugin.py','manifest.json'):
            target=directory/name
            if target.is_symlink():raise ValueError('Linked plugin files cannot be removed')
        for name in ('plugin.py','manifest.json'):
            target=directory/name
            if target.is_file():target.unlink()
        del state[pid];_write(root()/'installed.json',state)
        return {'ok':True}


def available(capability):
    return next((p for p in catalog() if p['capability']==capability and p['available']),None)


def call(capability,payload):
    with _lock:
        plugin=available(capability)
        if not plugin:raise ValueError('Install and enable a '+('lyrics' if capability=='lyrics.lookup' else 'fingerprint')+' plugin in Plugins')
        if not _slots.acquire(blocking=False):raise ValueError('Plugins are busy. Try again shortly.')
        pid=plugin['id'];_active[pid]=_active.get(pid,0)+1
        script=_directory(pid,plugin['installed_version'])/'plugin.py'
    env={k:v for k,v in os.environ.items() if k.upper() in {'PATH','SYSTEMROOT','WINDIR','TEMP','TMP','TMPDIR','LANG','SSL_CERT_FILE','SSL_CERT_DIR'}}
    flags={'creationflags':subprocess.CREATE_NO_WINDOW} if os.name=='nt' else {'start_new_session':True}
    process=None
    try:
        with tempfile.TemporaryFile() as output,tempfile.TemporaryFile() as errors:
            process=subprocess.Popen([sys.executable,'-I',str(script)],stdin=subprocess.PIPE,stdout=output,stderr=errors,env=env,**flags)
            try:process.communicate(json.dumps(payload|{'protocol':1,'action':capability}).encode(),timeout=70)
            except subprocess.TimeoutExpired:
                from .download_plugins import _kill
                _kill(process);raise ValueError('Plugin timed out. You can try again.') from None
            output.seek(0);raw=output.read(250001)
            if len(raw)>250000:raise ValueError('Plugin response is too large')
            try:result=json.loads(raw)
            except (ValueError,UnicodeError):raise ValueError('Plugin returned an invalid response') from None
            if not isinstance(result,dict) or result.get('protocol')!=1:raise ValueError('Incompatible plugin response')
            if process.returncode or result.get('error'):raise ValueError(str(result.get('error') or 'Plugin failed')[:300])
            with _lock:
                now=_state().get(pid,{})
                if not now.get('enabled') or now.get('version')!=plugin['installed_version']:raise ValueError('Plugin was disabled or changed during the request')
            return result|{'provider':plugin['title'],'provider_id':pid}
    finally:
        with _lock:_active[pid]-=1
        _slots.release()

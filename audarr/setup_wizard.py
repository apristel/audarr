"""Resumable, optional onboarding. Stores progress and connection-test fingerprints, never credentials."""
import hashlib
import json
import os
import threading
from . import config,db,clients,indexers

_lock=threading.RLock()
STEPS=('origin','mode','lidarr','security','folders','indexers','clients','import','finish')

def _path():return config.path('setup.json')

def _read():
    try:
        with open(_path(),encoding='utf-8') as stream:value=json.load(stream)
        if not isinstance(value,dict) or value.get('state') not in ('offer','active','dismissed','completed') or value.get('step') not in STEPS or not isinstance(value.get('tested',{}),dict):return {}
        return value
    except (OSError,ValueError):return {}

def _write(value):
    temporary=_path()+'.tmp'
    with open(temporary,'w',encoding='utf-8') as stream:json.dump(value,stream)
    os.replace(temporary,_path())

def fingerprint(row):
    # Keep tests valid across unrelated preferences, invalidate edited connection settings.
    return hashlib.sha256(json.dumps({'kind':row.get('kind'),'settings':db.jload(row['settings'],{})},sort_keys=True).encode()).hexdigest()

def status():
    with _lock:
        value=_read()
        if not value:
            configured=bool(config.get('host').get('password_hash')) or any(db.q1('SELECT COUNT(*) n FROM '+table)['n'] for table in ('artists','root_folders','indexers','download_clients'))
            value={'state':'dismissed' if configured else 'offer','step':'origin','from_lidarr':False,'skipped':[],'tested':{}}
            _write(value)
        tested=value.get('tested',{})
        rows=lambda table,kind:[{'id':r['id'],'name':r['name'],'enabled':bool(r['enabled']),'tested':tested.get(kind+':'+str(r['id']))==fingerprint(r)} for r in db.q('SELECT * FROM '+table+' ORDER BY id')]
        return {**value,'library_only':config.library_only(),'security_set':bool(config.get('host').get('password_hash') and config.get('host').get('username') and config.get('host').get('auth_method')!='none'),
                'roots':[{'id':r['id'],'path':r['path'],'accessible':os.path.isdir(r['path']),'writable':os.access(r['path'],os.W_OK)} for r in db.q('SELECT id,path FROM root_folders')],
                'indexers':rows('indexers','indexer'),'clients':rows('download_clients','client'),
                'artists':db.q1('SELECT COUNT(*) n FROM artists')['n'],
                'imports_running':db.q1("SELECT COUNT(*) n FROM commands WHERE name IN ('ImportLidarr','ImportLibrary','RescanLibrary') AND status IN ('queued','started')")['n']}

def save(body):
    with _lock:
        status();value=_read()
        if body.get('restart') is True:
            value.update(state='active',step='origin',skipped=[])
        if 'state' in body:
            if body['state'] not in ('active','dismissed','completed'):raise ValueError('Invalid setup state')
            value['state']=body['state']
        if 'step' in body:
            if body['step'] not in STEPS:raise ValueError('Invalid setup step')
            value['step']=body['step']
        if 'from_lidarr' in body:
            if type(body['from_lidarr']) is not bool:raise ValueError('Choose whether you are moving from Lidarr')
            value['from_lidarr']=body['from_lidarr']
        if body.get('skip') in STEPS:value['skipped']=sorted(set(value.get('skipped',[])+[body['skip']]))
        _write(value)
        return status()

def test_connection(kind,identity):
    if kind not in ('indexer','client'):raise ValueError('Unknown connection type')
    table='indexers' if kind=='indexer' else 'download_clients'
    row=db.q1('SELECT * FROM '+table+' WHERE id=?',(int(identity),))
    if not row:raise ValueError('Connection not found')
    with _lock:
        status();value=_read();value.setdefault('tested',{}).pop(kind+':'+str(identity),None);_write(value)
    result=indexers.test({**row,'settings':db.jload(row['settings'],{})}) if kind=='indexer' else clients.make(row).test()
    # A change during the network request must not mark the new settings as tested.
    with _lock:
        status();value=_read();current=db.q1('SELECT * FROM '+table+' WHERE id=?',(int(identity),))
        if not current or fingerprint(current)!=fingerprint(row):raise ValueError('Connection settings changed. Test again.')
        value.setdefault('tested',{})[kind+':'+str(identity)]=fingerprint(row);_write(value)
    return {'ok':True,'warning':result.get('warning') if isinstance(result,dict) else None}

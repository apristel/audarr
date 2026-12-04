"""Opt-in buddy additions, separate from AudarrSync's filesystem mirror."""
import secrets
import threading
from . import buddies, buddy_batch, config, db, jobs

_lock=threading.Lock()


def get(bid):
    buddies.get(bid)
    row=db.q1('SELECT * FROM buddy_sync WHERE buddy_id=?',(int(bid),))
    if not row:return {'buddy_id':int(bid),'enabled':False,'scope':'all','artist_ids':[],
                       'settings':{},'interval_min':60,'last_run':None,'status':'Not enabled'}
    row['enabled']=bool(row['enabled']);row['artist_ids']=db.jload(row['artist_ids'],[]);row['settings']=db.jload(row['settings'],{})
    return row


def save(bid,body):
    buddy=buddies.get(bid)
    if type(body.get('enabled')) is not bool:raise ValueError('Choose whether to enable BuddySync')
    if not body['enabled']:
        db.x("UPDATE buddy_sync SET enabled=0,status='Paused; your music is kept',updated=? WHERE buddy_id=?",(db.now(),int(bid)))
        return get(bid)
    buddies.enabled()
    if buddy.get('kind')=='sync':raise ValueError('AudarrSync receivers do not share a buddy library')
    if buddy['status']!='active':raise ValueError('Approve this buddy before enabling BuddySync')
    if body.get('scope') not in ('all','artists'):raise ValueError('Choose all shared artists or selected artists')
    ids=body.get('artist_ids',[])
    if not isinstance(ids,list) or len(ids)>10000 or any(type(i) is not int or i<=0 for i in ids):raise ValueError('Invalid artist selection')
    if body['scope']=='artists' and not ids:raise ValueError('Choose at least one artist')
    interval=body.get('interval_min',60)
    if type(interval) is not int or not 15<=interval<=10080:raise ValueError('Choose an interval between 15 minutes and 7 days')
    settings=buddies._settings(body.get('settings',{}))
    with db.tx() as connection:
        connection.execute('''INSERT INTO buddy_sync(buddy_id,enabled,scope,artist_ids,settings,interval_min,status,updated)
            VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(buddy_id) DO UPDATE SET enabled=excluded.enabled,scope=excluded.scope,
            artist_ids=excluded.artist_ids,settings=excluded.settings,interval_min=excluded.interval_min,
            status=excluded.status,updated=excluded.updated''',(int(bid),1,body['scope'],db.json_dumps(sorted(set(ids))),
                db.json_dumps(settings),interval,'Enabled; waiting for the next check',db.now()))
    return get(bid)


def run(buddy_id=None):
    if not config.get('buddies')['enabled'] or not config.feature_enabled('buddies'):return {'skipped':'Buddies is disabled'}
    if not _lock.acquire(False):return {'skipped':'BuddySync is already checking'}
    checked=0
    try:
        policies=db.q('SELECT * FROM buddy_sync WHERE enabled=1'+(' AND buddy_id=?' if buddy_id is not None else ''),
                      (int(buddy_id),) if buddy_id is not None else ())
        for raw in policies:
            bid=raw['buddy_id'];policy=get(bid)
            if buddy_id is None and policy['last_run'] and db.now()-policy['last_run']<policy['interval_min']*60:continue
            try:
                buddy=buddies.public(buddies.get(bid))
                if buddy['status']!='active' or not buddy['online']:
                    db.x('UPDATE buddy_sync SET status=? WHERE buddy_id=?',('Waiting for your buddy; your music is kept',bid))
                    continue
                selected=[];seen=set();page=1
                while True:
                    catalog=buddies.request(bid,'catalog',{'page':page})
                    for artist in catalog['records']:
                        if artist['id'] in seen:raise ValueError('Buddy repeated a catalogue page; no sync was started')
                        seen.add(artist['id'])
                        if policy['scope']=='all' or artist['id'] in policy['artist_ids']:
                            selected.append({'buddy_id':bid,'artist_id':artist['id']})
                    if len(seen)>=catalog['total']:break
                    if not catalog['records'] or len(seen)>10000:raise ValueError('Buddy catalogue is incomplete or too large')
                    page+=1
                def guard():
                    buddies.enabled();current=get(bid)
                    if not current['enabled'] or current['updated']!=policy['updated']:
                        raise ValueError('BuddySync settings changed; this check stopped. Music already copied is kept.')
                guard()
                token=secrets.token_hex(16)
                buddy_batch._report(token,{'state':'preparing','artists':[]})
                db.x('UPDATE buddy_sync SET report_id=?,status=? WHERE buddy_id=?',(token,'Checking shared albums',bid))
                result=buddy_batch.run(selected,policy['settings'],token,guard=guard)
                db.x('UPDATE buddy_sync SET last_run=?,status=? WHERE buddy_id=?',(db.now(),result,bid));checked+=1
            except Exception as error:
                db.x('UPDATE buddy_sync SET last_run=?,status=? WHERE buddy_id=?',(db.now(),str(error)[:500],bid))
        return {'buddies_checked':checked}
    finally:_lock.release()

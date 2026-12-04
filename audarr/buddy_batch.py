"""Explicit artist copy selections prepared on the durable command queue."""
import json,os,re,secrets
from . import buddies,config,db,jobs


def _report(report_id,value=None):
    if not re.fullmatch(r'[a-f0-9]{32}',str(report_id)):raise ValueError('Invalid copy report')
    path=config.path('Reports','buddy-copy-'+report_id+'.json')
    if value is not None:
        os.makedirs(os.path.dirname(path),exist_ok=True)
        with open(path+'.tmp','w',encoding='utf-8') as stream:json.dump(value,stream)
        os.replace(path+'.tmp',path)
    with open(path,encoding='utf-8') as stream:return json.load(stream)


def enqueue(body):
    buddies.enabled()
    settings=buddies._settings(body)
    artists=body.get('artists')
    if not isinstance(artists,list) or not 1<=len(artists)<=100:raise ValueError('Choose between 1 and 100 artists')
    selected=[];seen=set()
    for item in artists:
        if not isinstance(item,dict):raise ValueError('Invalid artist selection')
        bid=buddies._number(item.get('buddy_id'));aid=buddies._number(item.get('artist_id'))
        if buddies.get(bid)['status']!='active':raise ValueError('Approve each selected buddy first')
        if (bid,aid) not in seen:selected.append({'buddy_id':bid,'artist_id':aid});seen.add((bid,aid))
    report_id=secrets.token_hex(16)
    _report(report_id,{'state':'queued','artists':[]})
    cid=jobs.enqueue('BuddyArtistCopy',{'artists':selected,'settings':settings,'report_id':report_id},trigger='buddy')
    return {'id':cid,'status':'queued','report_id':report_id}


def run(artists,settings,report_id=None,guard=None):
    buddies.enabled();buddies._settings(settings)
    report={'queued':0,'owned':0,'already_queued':0,'failed':0,'artists':[]}
    for item in artists:
        if guard: guard()
        bid,aid=item['buddy_id'],item['artist_id']
        result={'buddy_id':bid,'artist_id':aid,'queued':0,'owned':0,'already_queued':0,'errors':[]}
        try:
            result['source']=buddies.display_name(buddies.get(bid))
            data=buddies.request(bid,'artist',{'id':aid})
            result['name']=data['artist']['name']
            for album in data['albums']:
                if guard: guard()
                try:
                    buddies.enabled()
                    if db.q1("SELECT id FROM buddy_transfers WHERE buddy_id=? AND remote_album=? AND status IN ('queued','downloading','waiting','importing','blocked')",(bid,album['id'])):
                        result['already_queued']+=1;continue
                    record=buddies.annotate_album(buddies.request(bid,'album',{'id':album['id']}))
                    # Two selected sources must not queue competing editions of one album.
                    pending=db.q("SELECT manifest FROM buddy_transfers WHERE status IN ('queued','downloading','waiting','importing','blocked')")
                    if any((db.jload(row['manifest'],{}).get('album') or {}).get('mbid')==record['mbid'] for row in pending):
                        result['already_queued']+=1;continue
                    tracks=[track for track in record['tracks'] if track['available'] and
                            (not track['owned'] or (settings.get('upgrades') and track.get('upgrade_available')))]
                    if not tracks:result['owned']+=1;continue
                    if any(track.get('edition_mismatch') for track in tracks):raise ValueError('Different edition; choose songs from this album manually')
                    buddies.queue_transfer(bid,{**settings,'album_id':album['id'],'track_ids':[track['id'] for track in tracks]})
                    result['queued']+=1
                except Exception as error:
                    if len(result['errors'])<32:result['errors'].append({'album':album['title'],'message':str(error)[:300]})
                    report['failed']+=1
        except Exception as error:
            result['errors'].append({'message':str(error)[:300]});report['failed']+=1
        for key in ('queued','owned','already_queued'):report[key]+=result[key]
        report['artists'].append(result)
        if report_id:_report(report_id,{**report,'state':'preparing'})
    report['message']='%s album copies queued; %s already owned; %s already queued; %s need attention.' % tuple(report[k] for k in ('queued','owned','already_queued','failed'))
    if report_id:_report(report_id,{**report,'state':'completed'})
    return report['message']

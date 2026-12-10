"""Read-only catalog adapter for Music Assistant's OpenSubsonic source."""
import os
from . import db, mixtapes, playback


def song(row):
    ext=os.path.splitext(row['path'])[1].lower()
    return {'id':'t'+str(row['id']),'title':row['title'],'album':row['album'],'albumId':'b'+str(row['album_id']),
            'artist':row['artist'],'artistId':'a'+str(row['artist_id']),'parent':'b'+str(row['album_id']),
            'isDir':False,'track':row['number'],'discNumber':row['medium'],'duration':row['duration'] or 0,
            'suffix':ext.lstrip('.'),'contentType':playback.MIME.get(ext,'application/octet-stream'),
            'size':row['size'] or 0,'coverArt':'b'+str(row['album_id'])}


def catalog():
    return db.q(mixtapes.SQL+' ORDER BY ar.name COLLATE NOCASE,al.title COLLATE NOCASE,t.medium,t.number,t.id')


def playlist(identity):
    value=mixtapes.load(identity)
    by_id={r['id']:r for r in catalog()}
    entries=[song(by_id[t['id']]) for t in value['tracks'] if t['id'] in by_id]
    return {'id':identity,'name':value['name'],'owner':'Audarr','public':False,'songCount':len(entries),
            'duration':sum(x['duration'] for x in entries),'created':'2020-01-01T00:00:00Z','changed':stamp(value['updated']),'readonly':True,'entry':entries}
import hashlib
import hmac
import re
import secrets
from datetime import datetime,timezone
from . import config

def stamp(value):
    return datetime.fromtimestamp(value or 0,timezone.utc).isoformat().replace('+00:00','Z')


def create_key():
    key=secrets.token_urlsafe(32)
    config.get('host')['_music_assistant_key_hash']=hashlib.sha256(key.encode()).hexdigest()
    config.save()
    return key


def revoke_key():
    config.get('host').pop('_music_assistant_key_hash',None)
    config.save()


def authorized(query):
    key=query.get('apiKey','')
    stored=config.get('host').get('_music_assistant_key_hash','')
    return bool(stored and key and hmac.compare_digest(stored,hashlib.sha256(key.encode()).hexdigest()))


def _numeric(value,prefix):
    if not re.fullmatch(prefix+r'[1-9][0-9]*',str(value or '')):raise ValueError('Item not found')
    return int(value[1:])


def _album(row):
    return {'id':'b'+str(row['album_id']),'name':row['album'],'artist':row['artist'],
            'artistId':'a'+str(row['artist_id']),'coverArt':'b'+str(row['album_id']),
            'songCount':row.get('song_count',1),'duration':0,'created':'2020-01-01T00:00:00Z','year':int(row['release_date'][:4]) if (row.get('release_date') or '')[:4].isdigit() else None}


def _artists(rows):
    found={}
    for row in rows:
        aid=row['artist_id'];item=found.setdefault(aid,{'id':'a'+str(aid),'name':row['artist'],'albumCount':0,'coverArt':'a'+str(aid),'albums':set()})
        item['albums'].add(row['album_id'])
    return [{**{k:v for k,v in a.items() if k!='albums'},'albumCount':len(a['albums'])} for a in found.values()]


def _albums(rows):
    found={}
    for row in rows:
        item=found.setdefault(row['album_id'],_album(row));item['songCount']=item.get('_count',0)+1;item['_count']=item['songCount'];item['duration']+=row['duration'] or 0
    return [{k:v for k,v in item.items() if k!='_count'} for item in found.values()]


def dispatch(command,q):
    if command=='ping':return {}
    if command=='getOpenSubsonicExtensions':return {'openSubsonicExtensions':[{'name':'apiKeyAuthentication','versions':[1]}]}
    if command=='getLicense':return {'license':{'valid':True}}
    if command=='getMusicFolders':return {'musicFolders':{'musicFolder':[{'id':'1','name':'Audarr'}]}}
    if command=='getPlaylists':return {'playlists':{'playlist':[{'id':v['id'],'name':v['name'],'owner':'Audarr','public':False,'songCount':v['count'],'duration':v['duration'],'created':'2020-01-01T00:00:00Z','changed':stamp(v['updated']),'readonly':True} for v in mixtapes.saved_list()]}}
    if command=='getPlaylist':return {'playlist':playlist(q.get('id'))}
    if command in ('getPodcasts','getInternetRadioStations'):raise ValueError('Not supported')
    if command=='getArtistInfo2':return {'artistInfo2':{}}
    if command=='getAlbumInfo2':return {'albumInfo':{}}
    if command=='getStarred2':return {'starred2':{'artist':[],'album':[],'song':[]}}
    if command=='getTopSongs':return {'topSongs':{'song':[]}}
    rows=catalog();artists=_artists(rows);albums=_albums(rows)
    if command=='getArtists':return {'artists':{'ignoredArticles':'The El La Los Las Le Les','index':[{'name':'Audarr','artist':artists}]}}
    if command=='getArtist':
        aid=_numeric(q.get('id'),'a');a=next((x for x in artists if x['id']=='a'+str(aid)),None)
        if not a:raise ValueError('Artist not found')
        return {'artist':{**a,'album':[x for x in albums if x['artistId']==a['id']]}}
    if command=='getArtistInfo2':return {'artistInfo2':{}}
    if command=='getAlbumInfo2':return {'albumInfo':{}}
    if command=='getAlbum':
        bid=_numeric(q.get('id'),'b');a=next((x for x in albums if x['id']=='b'+str(bid)),None)
        if not a:raise ValueError('Album not found')
        return {'album':{**a,'song':[song(r) for r in rows if r['album_id']==bid]}}
    if command=='getSong':
        tid=_numeric(q.get('id'),'t');r=next((r for r in rows if r['id']==tid),None)
        if not r:raise ValueError('Song not found')
        return {'song':song(r)}
    if command=='getAlbumList2':
        size=min(max(int(q.get('size',10)),0),500);offset=max(int(q.get('offset',0)),0)
        return {'albumList2':{'album':albums[offset:offset+size]}}
    if command=='search3':
        term=q.get('query','').casefold();term='' if term=='""' else term
        def part(items,key,count,offset):
            matches=[x for x in items if term in str(x.get(key,'')).casefold()]
            start=max(int(q.get(offset,0)),0);n=min(max(int(q.get(count,20)),0),500)
            return matches[start:start+n]
        return {'searchResult3':{'artist':part(artists,'name','artistCount','artistOffset'),
                'album':part(albums,'name','albumCount','albumOffset'),
                'song':part([song(r) for r in rows],'title','songCount','songOffset')}}
    if command=='getStarred2':return {'starred2':{'artist':[],'album':[],'song':[]}}
    if command=='getTopSongs':return {'topSongs':{'song':[]}}
    raise ValueError('Not supported')

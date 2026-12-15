"""Conservative single-song confidence checks shared by download providers."""
import os
import re

from . import config, db, importer, library, tags
from .util import norm, tokens

VARIANTS={'live','remix','karaoke','cover','instrumental','acoustic','sped','slowed','clean','mono','remastered','remaster'}


def duration(path):
    try:
        import mutagen
        media=mutagen.File(path)
        return float(media.info.length) if media and media.info else None
    except Exception:
        return None


def confidence(track, artist, album, evidence, file_duration):
    """Require recording title, an identified artist and actual audio duration."""
    title=str(evidence.get('title') or '')
    names=library.artist_names(artist,album.get('artist_credit'))
    source_artists=evidence.get('artists') or [evidence.get('artist') or '']
    if not isinstance(source_artists,list):source_artists=[source_artists]
    def artist_key(value):
        value=re.sub(r'(?i)\s*(?:-\s*topic|vevo|\bofficial(?: music)?(?: channel)?)\s*$','',str(value)).strip()
        return norm(value)
    if not ({artist_key(a) for a in source_artists if a} & {norm(n) for n in names if n}):
        return False,'Artist could not be confidently verified'
    target_words=set(tokens(track['title']+' '+album['title']))
    if (set(tokens(title+' '+str(evidence.get('album') or '')))&VARIANTS)-target_words:
        return False,'The recording version may differ (live, remix, clean or another edition)'
    base=norm(title)
    for name in sorted(names,key=len,reverse=True):
        key=norm(name)
        if key and base.startswith(key):base=base[len(key):];break
    for ending in ('official music video','official video','official audio','lyrics video','lyric video','lyrics','audio'):
        base=base.removesuffix(norm(ending))
    if base!=norm(track['title']):
        return False,'Song title needs a match review'
    expected=track.get('duration')
    if not expected or not file_duration:
        return False,'Track duration could not be verified'
    if abs(float(expected)-file_duration)>max(3,min(8,float(expected)*0.03)):
        return False,'Audio duration differs from the selected recording'
    return True,'Artist, recording title and audio duration matched'


def finish(download, folder, path, evidence=None):
    """Claim an unchanged download before auto-import; uncertain files stay for review."""
    d=download
    tracks=db.q('SELECT * FROM tracks WHERE album_id=?',(d['album_id'],))
    selection=db.jload(d.get('selected_tracks'),[])
    try:
        ids=importer.selected_track_ids(tracks,selection)
        if len(ids)!=1:raise importer.ImportBlocked('Choose the destination songs for this download')
        track=next(t for t in tracks if t['id'] in ids)
        album=db.q1('SELECT * FROM albums WHERE id=?',(d['album_id'],))
        artist=db.q1('SELECT * FROM artists WHERE id=?',(album['artist_id'],))
        local=tags.read(path)
        sources=[local]+([evidence] if isinstance(evidence,dict) else [])
        measured=duration(path)
        reasons=[];trusted=False
        for source in sources:
            trusted,reason=confidence(track,artist,album,source,measured)
            reasons.append(reason)
            if trusted:break
            if source is local and local.get('artist') and local.get('title'):
                # Contradictory embedded metadata must not be overridden by a
                # more convenient source label.
                break
        if not config.get('download_plugins')['auto_import_confident']:
            trusted=False;reasons=['Automatic song import is turned off']
        if trusted and str(d.get('download_id') or '').startswith('soulseek:') and db.jload(d.get('guid'),{}).get('automatic_upgrade'):
            from . import quality
            profile=library.quality_profile(artist['quality_profile_id'])
            qid=quality.from_file(os.path.splitext(path)[1],local.get('bits'),local.get('bitrate'),local.get('vbr'),local.get('codec'))
            old=db.q1('SELECT quality,path FROM track_files WHERE id=?',(track.get('track_file_id'),)) if track.get('track_file_id') else None
            if not quality.allowed(profile,qid) or (old and os.path.isfile(old['path']) and not quality.is_upgrade(profile,old['quality'],qid)):
                trusted=False;reasons=['Downloaded file does not meet the quality profile or improve the current file']
        if trusted:
            stat=os.stat(path)
            mappings=[{'path':path,'size':stat.st_size,'mtime_ns':str(stat.st_mtime_ns),'track_id':track['id'],
                       'track':{k:track.get(k) for k in ('mbid','medium','number','title')}}]
            importer.validate_file_matches(d['album_id'],folder,mappings,selection)
            with db.tx() as c:
                claimed=c.execute("UPDATE downloads SET status='importing',file_matches=?,output_path=?,updated=? WHERE id=? AND status IN ('downloading','completed')",
                                  (db.json_dumps(mappings),folder,db.now(),d['id'])).rowcount
            if not claimed:return {'skipped':'download cancelled or already handled'}
            from . import search
            return search._import(d,folder,file_matches=mappings)
        reason=reasons[-1] if reasons else 'Recording needs confirmation'
    except (importer.ImportBlocked,StopIteration,TypeError) as error:
        reason=str(error) or 'The selected track changed; review the match'
    with db.tx() as c:
        c.execute("UPDATE downloads SET status='blocked',status_message=?,output_path=?,updated=? WHERE id=? AND status IN ('downloading','completed')",
                  ('Match review needed: '+reason,folder,db.now(),d['id']))
    return {'awaiting_track_match':True,'reason':reason}

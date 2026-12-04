"""Bounded, local library search across artist credits, album titles and song titles."""
from . import db
from .util import fold

def search(term):
    key=fold(str(term or '').strip()[:200])
    empty={'artists':[],'albums':[],'songs':[]}
    if not key:return empty
    db.conn().create_function('audarr_search_fold',1,lambda value:fold(str(value or '')),deterministic=True)
    artists=db.q('''SELECT id,name FROM artists WHERE instr(audarr_search_fold(name),?)>0
        OR instr(audarr_search_fold(aliases),?)>0 OR instr(audarr_search_fold(extra_names),?)>0
        ORDER BY CASE WHEN audarr_search_fold(name)=? THEN 0 ELSE 1 END,name,id LIMIT 8''',(key,key,key,key))
    albums=db.q('''SELECT al.id,al.title,al.artist_id,ar.name artist,
        EXISTS(SELECT 1 FROM track_files f WHERE f.album_id=al.id) on_disk
        FROM albums al JOIN artists ar ON ar.id=al.artist_id WHERE instr(audarr_search_fold(al.title),?)>0
        ORDER BY CASE WHEN audarr_search_fold(al.title)=? THEN 0 ELSE 1 END,al.title,al.id LIMIT 8''',(key,key))
    songs=db.q('''SELECT t.id,t.title,t.album_id,al.title album,al.artist_id,ar.name artist,
        CASE WHEN t.track_file_id IS NULL THEN 0 ELSE 1 END on_disk
        FROM tracks t JOIN albums al ON al.id=t.album_id JOIN artists ar ON ar.id=al.artist_id
        WHERE instr(audarr_search_fold(t.title),?)>0
        ORDER BY CASE WHEN audarr_search_fold(t.title)=? THEN 0 ELSE 1 END,t.title,t.id LIMIT 8''',(key,key))
    return {'artists':artists,'albums':albums,'songs':songs}

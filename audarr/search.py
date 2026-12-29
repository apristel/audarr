"""Searching, grabbing, RSS sync and completed/failed download handling."""
import threading
import time
from collections import Counter

from . import clients, config, db, decision, importer, indexers, library, notify, quality
from .util import HttpError, credit_names, log, inside

L = log('search')
_grab_lock = threading.Lock()
SEARCH_BUDGET_SECONDS = 85  # finish before common reverse-proxy request limits


def _blocklist_for(album_id):
    rows = db.q('SELECT source_title, guid, size FROM blocklist WHERE album_id=?', (album_id,))
    return [r['source_title'] for r in rows] + [r['guid'] for r in rows if r['guid']] + \
           ['size:%d' % r['size'] for r in rows if r['size']]


def _context(album_id):
    al = db.q1('SELECT * FROM albums WHERE id=?', (album_id,))
    if not al:
        raise ValueError('album not found')
    ar = db.q1('SELECT * FROM artists WHERE id=?', (al['artist_id'],))
    ar['names'] = library.artist_names(ar, al.get('artist_credit'))
    prof = library.quality_profile(ar['quality_profile_id'])
    others = [r['title'] for r in db.q('SELECT title FROM albums WHERE artist_id=? AND id<>?', (ar['id'], al['id']))]
    have = db.q1('''SELECT quality, COUNT(*) n FROM track_files WHERE album_id=? GROUP BY quality ORDER BY n DESC LIMIT 1''',
                 (album_id,))
    complete = False
    if have:
        st = library.get_album(album_id, with_tracks=False)
        complete = st['status'] == 'downloaded'
    return al, ar, prof, others, (have or {}).get('quality') if complete else None


def evaluate_releases(album_id, releases, review=False):
    al, ar, prof, others, have_q = _context(album_id)
    bl = _blocklist_for(album_id)
    s = config.get('search')
    out = [decision.evaluate(r, ar, al, prof, others, None if review else have_q, bl, s, al.get('track_count') or 0) for r in releases]
    return decision.rank(out)


def search_names(ar, al, limit=3):
    """Names to search an album under, best first: its credit (when that's the artist under another name), the
    current name, then the artist's other names."""
    credit = al.get('artist_credit') or ''
    names = ar.get('names') or library.artist_names(ar, credit)
    first = credit_names(credit) if credit and library.norm(credit) not in library.VA_NAMES and library.norm(credit) != library.norm(ar['name']) \
        and any(library.norm(n) in library.norm(credit) for n in names[1:] if library.norm(n)) else []
    if len(first) > 1: first = first[:1]  # the lead is more useful than a long guest lineup
    out, seen = [], set()
    for n in first + [ar['name']] + names:
        k = library.norm(n)
        if k and k not in seen:
            seen.add(k); out.append(n)
    return out[:limit]


def failed_search_details(ranked, errors, attempts):
    """Keep the evidence, rather than presenting one unrelated post as the cause."""
    limited = any(a.get('limited') or a.get('paging_unavailable') for a in attempts)
    if ranked:
        reason = 'No suitable release among %d result%s' % (len(ranked), '' if len(ranked) == 1 else 's')
    else:
        reason = 'no results' if not errors else 'Indexer search incomplete'
    if limited: reason += '; more indexer results could not be checked'
    return {'results': len(ranked), 'reason': reason, 'errors': errors,
            'limited': limited, 'attempts': attempts,
            'rejection_counts': dict(Counter(why for d in ranked for why in d.rejections)),
            'rejected_releases': [{'title': d.release.get('title') or '', 'indexer': d.release.get('indexer') or '',
                                   'quality': d.quality, 'rejections': d.rejections}
                                  for d in ranked[:10]]}


def search_album(album_id, interactive=False, _source=None, _review=False):
    if config.library_only():
        raise ValueError('Release searches and downloads are off in Library Only mode. Change the mode in Settings > General to enable them.')
    if not interactive and _source is None:
        if active_download(album_id):return {'grabbed':False,'results':0,'reason':'already downloading'}
        from . import soulseek
        order=config.get('search').get('source_priority') or ['usenet','torrent','soulseek']
        last={'grabbed':False,'results':0,'reason':'No configured sources'}
        for source in order:
            if source=='soulseek':
                if not config.get('search').get('automatic_soulseek') or not soulseek.settings().get('enabled'):continue
                try:last=soulseek.auto_search_album(album_id)
                except Exception as error:last={'grabbed':False,'reason':str(error),'incomplete':True}
            else:
                if not any(('torrent' if x.get('kind')=='torznab' else 'usenet')==source for x in indexers.enabled('search')):continue
                last=search_album(album_id,_source=source)
            if last.get('grabbed') or last.get('reason')=='already downloading':return last
        return last
    al, ar, _p, _o, _h = _context(album_id)
    if not interactive and active_download(album_id):
        return {'grabbed': False, 'results': 0, 'reason': 'already downloading'}   # two searches for one album overlapped
    results, errors, seen, attempts = [], [], set(), []
    deadline = time.monotonic() + SEARCH_BUDGET_SECONDS
    limited_indexers = set()
    checked_indexers = set()
    # Search under the name the album came out under first ("Kanye West" for The College Dropout, now that he is Ye),
    # then the current name, then a former name. The next name is only tried when nothing usable turned up, so most
    # artists still cost one search per indexer.
    names = search_names(ar, al)
    ranked = []
    for i, name in enumerate(names):
        for ix in indexers.enabled('search'):
            if _source and ('torrent' if ix.get('kind')=='torznab' else 'usenet')!=_source:continue
            checked_indexers.add(ix['id'])
            if ix['id'] in limited_indexers: continue
            try:
                attempt_start = len(attempts)
                acceptable = lambda rows: any(d.approved and d.release.get('edition', {}).get('matches', True)
                                               for d in (evaluate_releases(album_id, rows, True) if _review else evaluate_releases(album_id, rows)))
                for r in indexers.search(ix, name, al['title'], accept=acceptable, diagnostics=attempts, deadline=deadline):
                    key = (ix['id'], r.get('guid') or r.get('download_url') or (r.get('title'), r.get('size')))
                    if key not in seen:
                        seen.add(key); results.append(r)
                if any(a.get('rate_limited') for a in attempts[attempt_start:]): limited_indexers.add(ix['id'])
            except HttpError as e:
                if e.status == 429: limited_indexers.add(ix['id'])
                errors.append('%s: %s' % (ix['name'], e))
                L.warning('search on %s failed: %s', ix['name'], e)
        ranked = evaluate_releases(album_id, results, True) if _review else evaluate_releases(album_id, results)
        if any(d.approved for d in ranked) or time.monotonic() >= deadline:
            break
    for attempt in attempts:
        if attempt.get('error') and not attempt.get('fallback'):
            error = attempt['indexer'] + ': ' + attempt['error']
            if error not in errors: errors.append(error)
    incomplete = bool(errors) or any(a.get('limited') or a.get('paging_unavailable') for a in attempts)
    all_rate_limited = bool(checked_indexers) and checked_indexers <= limited_indexers
    explanation = search_explanation(al, ar, ranked, errors, attempts, interactive)
    db.x('INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)',
         ('search_explanation_' + str(album_id), db.json_dumps(explanation)))
    # A request limit or outage is not a completed search. Otherwise the
    # scheduled search would skip this unsearched album for another 12 hours.
    if not _review and (any(d.approved for d in ranked) or not incomplete):
        db.x('UPDATE albums SET last_search=? WHERE id=?', (db.now(), album_id))
    if interactive:
        return {'releases': [d.to_dict() for d in ranked], 'errors': errors, 'attempts': attempts,
                'limited': any(a.get('limited') or a.get('paging_unavailable') for a in attempts), 'explanation': explanation}
    best = next((d for d in ranked if d.approved), None)
    if not best:
        details = failed_search_details(ranked, errors, attempts)
        details['rate_limited'] = all_rate_limited
        reason = details['reason']
        db.insert('history', {'date': db.now(), 'event': 'searchFailed', 'artist_id': ar['id'], 'album_id': album_id,
                              'source_title': '', 'quality': None,
                              'data': db.json_dumps(details)})
        return {'grabbed': False, 'results': len(results), 'reason': reason,
                'incomplete': incomplete, 'rate_limited': all_rate_limited}
    # grab the best release; if its NZB can't be fetched, try the next-best (up to 3) — a broken link is not a reason to
    # give up on the album. A client that refuses everything is reported, not retried forever.
    problems = []
    # the same upload already downloading for ANOTHER album ("Coltrane" 1957 and "Coltrane" 1962): one of them is wrong
    busy = {(r['title'] or '').lower() for r in db.q("SELECT title FROM downloads WHERE album_id<>? AND status IN "
                                                     "('queued','downloading','completed','importing')", (album_id,))}
    for cand in [d for d in ranked if d.approved and (d.release.get('title') or '').lower() not in busy][:3]:
        try:
            grab(album_id, cand.release, cand.quality)
            return {'grabbed': True, 'title': cand.release['title'], 'quality': cand.quality}
        except ValueError as e:
            if 'active download' in str(e):             # another search grabbed it while this one was running
                return {'grabbed': False, 'results': len(results), 'reason': 'already downloading'}
            problems.append(str(e)); break              # no client configured etc.: the next release won't help
        except HttpError as e:
            problems.append('%s: %s' % (cand.release['title'], e))
            L.warning('Could not grab %s: %s', cand.release['title'], e)
            if getattr(e, 'client', False) or 'NZBGet' in str(e) or 'SABnzbd' in str(e):
                break                                   # the download client refused: same for every release
    if not problems:                                    # every good release is already downloading for another album
        return {'grabbed': False, 'results': len(results),
                'reason': 'the matching release is already downloading for another album with the same title'}
    reason = 'could not grab: ' + '; '.join(problems)
    db.insert('history', {'date': db.now(), 'event': 'grabFailed', 'artist_id': ar['id'], 'album_id': album_id,
                          'source_title': best.release['title'], 'quality': best.quality,
                          'data': db.json_dumps({'reason': reason})})
    return {'grabbed': False, 'results': len(results), 'reason': reason[:300]}


def search_explanation(album, artist, ranked, errors, attempts, interactive):
    """Bounded evidence without download URLs, GUIDs or credentials."""
    best = next((d for d in ranked if d.approved), None)
    incomplete = bool(errors) or any(a.get('limited') or a.get('paging_unavailable') for a in attempts)
    if best: summary = 'Best suitable result: ' + best.release['title']
    elif incomplete: summary = 'Search incomplete. Some sources or older pages could not be checked.'
    elif ranked: summary = 'Results were found, but none passed your matching and quality checks.'
    else: summary = 'The checked indexers returned no results.'
    safe_attempts = [{k: a[k] for k in ('indexer', 'type', 'artist', 'album', 'offset', 'returned',
                     'total', 'limited', 'rate_limited', 'paging_unavailable') if k in a} for a in attempts[:100]]
    return {'checked_at': db.now(), 'summary': summary, 'mode': 'interactive' if interactive else 'automatic',
            'results': len(ranked), 'approved': sum(d.approved for d in ranked), 'incomplete': incomplete,
            'artist': artist['name'], 'album': album['title'], 'attempts': safe_attempts,
            'rejection_counts': dict(Counter(reason for d in ranked for reason in d.rejections)),
            'candidates': [{'title': d.release.get('title', ''), 'indexer': d.release.get('indexer', ''),
                            'quality': quality.title(d.quality), 'score': round(d.score, 1), 'approved': d.approved,
                            'reasons': d.rejections or ['Passed artist, album, quality and safety checks.']}
                           for d in ranked[:30]],
            'next_steps': ['Open Edition to change the preferred edition.', 'Check the artist quality profile for allowed formats.',
                           'Check indexer availability in Settings > Indexers.'] if not best else []}


def active_download(album_id):
    return db.q1("SELECT * FROM downloads WHERE album_id=? AND status IN ('queued','downloading','completed','importing')",
                 (album_id,))


def grab(album_id, release, qid=None, client_id=None, track_ids=None, upgrade_only=False):
    if config.library_only():
        raise ValueError('Release searches and downloads are off in Library Only mode. Change the mode in Settings > General to enable them.')
    with _grab_lock:
        selection = None
        if track_ids is not None:
            if not isinstance(track_ids, list) or not track_ids or len(track_ids) > 500:
                raise ValueError('select between 1 and 500 songs')
            if any(type(i) is not int for i in track_ids):
                raise ValueError('song IDs must be integers')
            tracks = db.q('SELECT id, mbid, medium, number, title FROM tracks WHERE album_id=?', (album_id,))
            selection = [t for t in tracks if t['id'] in set(track_ids)]
            if upgrade_only:
                for item in selection:
                    item['upgrade_only'] = True
            if len(selection) != len(set(track_ids)):
                raise ValueError('selected songs do not belong to this album; refresh the tracklist')
        if active_download(album_id):
            raise ValueError('album already has an active download')
        al = db.q1('SELECT * FROM albums WHERE id=?', (album_id,))
        if not al:
            raise ValueError('album not found')
        protocol=release.get('protocol') or 'usenet'
        if protocol not in ('usenet','torrent'):raise ValueError('unsupported release protocol')
        row, cli = clients.get(client_id) if client_id else clients.first_enabled(protocol)
        if not cli:
            raise ValueError('no %s download client configured (Settings > Download Clients)' % protocol)
        if (row['kind'] in clients.TORRENT_CLIENTS) != (protocol=='torrent'):
            raise ValueError('The selected download client does not support this release')
        if protocol=='torrent':
            url=release.get('download_url') or ''
            if url.startswith('magnet:?'):payload=url
            else:payload,_=indexers.http(url,headers={'Accept':'application/x-bittorrent, */*'},timeout=60,raw=True)
        else:payload=indexers.download_nzb(release)
        did = cli.add(payload, release['title'], clients.category(row))
        qid = qid or quality.from_title(release['title'])
        db.insert('downloads', {'album_id': album_id, 'artist_id': al['artist_id'], 'client_id': row['id'],
                                'download_id': did, 'title': release['title'], 'indexer': release.get('indexer'),
                                'quality': qid, 'size': release.get('size'), 'status': 'queued', 'added': db.now(),
                                'updated': db.now(), 'guid': release.get('guid'),
                                'selected_tracks': db.json_dumps(selection) if selection is not None else None})
        if selection:
            db.update('albums', album_id, {'pinned': 1})
        db.insert('history', {'date': db.now(), 'event': 'grabbed', 'artist_id': al['artist_id'], 'album_id': album_id,
                              'source_title': release['title'], 'quality': qid,
                              'data': db.json_dumps({'indexer': release.get('indexer'), 'size': release.get('size'),
                                                     'client': row['name'], 'download_id': did,
                                                     'guid': release.get('guid')})})
        L.info('Grabbed %s for album %s', release['title'], al['title'])
    notify.send('grab', album_id=album_id, title=release['title'], quality=qid)
    return did


def search_missing(limit=None, cutoff=True):
    if config.library_only():
        return {'skipped': 'Library Only mode'}
    """Scheduled 'search all missing' (+ cutoff unmet). Skips albums searched in the last 12h."""
    limit = limit or config.get('search')['max_grabs_per_run']
    rows, _ = library.wanted_missing(limit=1000)
    if cutoff:
        cut, _ = library.wanted_cutoff(limit=1000)
        rows += cut
    grabbed, searched = 0, 0
    recent = time.time() - 12 * 3600
    for al in rows:
        if grabbed >= limit:
            break
        if (al.get('last_search') or 0) > recent or active_download(al['id']):
            continue
        searched += 1
        try:
            r = search_album(al['id'])
            grabbed += 1 if r.get('grabbed') else 0
            if r.get('rate_limited'):
                return {'searched': searched, 'grabbed': grabbed, 'rate_limited': True}
        except Exception as e:
            L.warning('search for %s failed: %s', al['title'], e)
    return {'searched': searched, 'grabbed': grabbed}


def rss_sync():
    if config.library_only():
        return {'skipped': 'Library Only mode'}
    """Pull each indexer's newest audio posts and grab any that match a wanted album."""
    rows, _ = library.wanted_missing(limit=5000)
    cut, _ = library.wanted_cutoff(limit=5000)
    wanted = {r['id']: r for r in rows + cut}
    if not wanted:
        return {'items': 0, 'grabbed': 0}
    from .util import tokens
    by_artist = {}
    for al in wanted.values():
        by_artist.setdefault(al['artist_id'], []).append(al)
    artists = {a['id']: a for a in db.q('SELECT * FROM artists WHERE id IN (%s)' % ','.join(str(i) for i in by_artist))}
    items, grabbed = 0, 0
    checked_priority=set()
    for ix in indexers.enabled('rss'):
        try:
            feed = indexers.rss(ix)
        except HttpError as e:
            L.warning('RSS on %s failed: %s', ix['name'], e)
            continue
        items += len(feed)
        for rel in feed:
            rt = set(tokens(rel['title']))
            for aid, als in by_artist.items():
                if not any(at and all(w in rt for w in at) for at in
                           ([w for w in tokens(n) if w != 'the'] for n in library.artist_names(artists[aid]))):
                    continue
                for al in als:
                    if active_download(al['id']):
                        continue
                    ds = evaluate_releases(al['id'], [rel])
                    if ds and ds[0].approved:
                        try:
                            source=rel.get('protocol') or 'usenet'
                            order=config.get('search').get('source_priority') or ['usenet','torrent','soulseek']
                            before=order[:order.index(source)] if source in order else []
                            if before and al['id'] not in checked_priority:
                                checked_priority.add(al['id'])
                                preferred=search_album(al['id'])
                                if preferred.get('grabbed'):
                                    grabbed+=1;break
                                if active_download(al['id']):break
                            grab(al['id'], rel, ds[0].quality); grabbed += 1
                        except Exception as e:
                            L.warning('RSS grab failed: %s', e)
                        break
    return {'items': items, 'grabbed': grabbed}


# ------------------------------------------------------------------ download handling
def check_downloads():
    if config.library_only():
        return {'skipped': 'Library Only mode'}
    from . import soulseek
    try:soulseek.check_downloads()
    except Exception as error:L.warning('Soulseek download check: %s',error)
    """Poll clients, import completed downloads, handle failures. Safe to call often."""
    active = db.q("SELECT * FROM downloads WHERE status IN ('queued','downloading','completed','importing')")
    by_client = {}
    for d in active:
        if str(d.get('download_id') or '').startswith(('plugin:','soulseek:')):
            continue
        if d.get('file_matches') and d['status']=='importing':
            continue  # the durable MatchedImport command owns this batch
        by_client.setdefault(d['client_id'], []).append(d)
    dl = config.get('download')
    for cid, dls in by_client.items():
        row, cli = clients.get(cid)
        if not cli:
            for d in dls:
                _fail(d, 'download client was removed', blocklist=False)
            continue
        try:
            st = cli.status([d['download_id'] for d in dls])
        except HttpError as e:
            L.warning('cannot reach %s: %s', row['name'], e)
            continue
        host = (db.jload(row['settings'], {}) or {}).get('host', '')
        for d in dls:
            s = st.get(str(d['download_id'])) or {'state': 'missing'}
            state = s['state']
            if state in ('queued', 'downloading', 'paused', 'processing'):
                db.update('downloads', d['id'], {'status': 'downloading' if state != 'queued' else 'queued',
                                                 'status_message': s.get('message'), 'updated': db.now()})
            elif state == 'failed':
                _fail(d, 'download failed in %s (%s)' % (row['name'], s.get('message')), blocklist=True,
                      client=cli if dl['remove_failed'] else None)
                if dl['remove_failed'] and s.get('path'):
                    importer.delete_download_folder(importer.map_remote_path(host, s.get('path')), d['title'])
            elif state == 'missing':
                if time.time() - (d['added'] or 0) > 300:
                    _fail(d, 'download disappeared from %s' % row['name'], blocklist=False)
            elif state == 'completed' and dl['enable_completed_handling']:
                path = importer.map_remote_path(host, s.get('path'))
                _import(d, path, cli if dl['remove_completed'] else None)


def _import(d, path, cli=None, force=False, file_matches=None):
    if file_matches is None:
        file_matches = db.jload(d.get('file_matches'))
    db.update('downloads', d['id'], {'status': 'importing', 'output_path': path, 'updated': db.now()})
    row=db.q1('SELECT kind FROM download_clients WHERE id=?',(d.get('client_id'),)) if d.get('client_id') else None
    torrent=bool(row and row['kind'] in clients.TORRENT_CLIENTS)
    try:
        if torrent and path and any(inside(path,r['path']) or inside(r['path'],path) for r in db.q('SELECT path FROM root_folders')):
            raise importer.ImportBlocked('Torrent download path overlaps a library root. Use a separate download folder and check remote path mappings.')
        r = importer.import_album(d['album_id'], path, d['title'], force=force, mode='copy' if torrent else None, download_id=d['download_id'],
                                  selected_tracks=db.jload(d.get('selected_tracks')), file_matches=file_matches)
    except importer.ImportBlocked as e:
        db.update('downloads', d['id'], {'status': 'blocked', 'status_message': str(e), 'updated': db.now()})
        db.insert('history', {'date': db.now(), 'event': 'importBlocked', 'artist_id': d['artist_id'],
                              'album_id': d['album_id'], 'source_title': d['title'], 'quality': d['quality'],
                              'data': db.json_dumps({'reason': str(e), 'path': path})})
        L.warning('Import blocked for %s: %s', d['title'], e)
        notify.send('failure', album_id=d['album_id'], title=d['title'], reason=str(e))
        return {'ok': False, 'reason': str(e)}
    except Exception as e:
        db.update('downloads', d['id'], {'status': 'blocked', 'status_message': 'import error: %s' % e, 'updated': db.now()})
        L.exception('Import error for %s', d['title'])
        return {'ok': False, 'reason': str(e)}
    db.update('downloads', d['id'], {'status': 'imported', 'status_message': '%d files' % r['imported'],
                                     'updated': db.now()})
    if cli:
        try:
            cli.remove(d['download_id'], delete_files=True)
        except Exception as e:
            L.warning('could not remove %s from client: %s', d['title'], e)
        importer.delete_download_folder(path, d['title'])          # what the album didn't use (extra discs, nfo…)
    elif str(d.get('download_id') or '').startswith('plugin:') and config.get('download')['remove_completed']:
        from . import download_plugins
        download_plugins.cleanup(d)
    elif str(d.get('download_id') or '').startswith('soulseek:') and config.get('download')['remove_completed']:
        from . import soulseek
        soulseek.cleanup(d)
    notify.send('import', album_id=d['album_id'], title=d['title'], quality=r.get('quality'))
    if str(d.get('download_id') or '').startswith('soulseek:'):
        from . import soulseek
        try:soulseek.continue_automatic_batch(d)
        except Exception as error:L.warning('Could not continue Soulseek album search: %s',error)
    return {'ok': True, 'result': r}


def _fail(d, reason, blocklist=True, client=None):
    db.update('downloads', d['id'], {'status': 'failed', 'status_message': reason, 'updated': db.now()})
    db.insert('history', {'date': db.now(), 'event': 'downloadFailed', 'artist_id': d['artist_id'],
                          'album_id': d['album_id'], 'source_title': d['title'], 'quality': d['quality'],
                          'data': db.json_dumps({'reason': reason})})
    if blocklist:
        add_blocklist(d, reason)
    if client:
        try:
            client.remove(d['download_id'], delete_files=True)
        except Exception:
            pass
    L.warning('Download failed: %s (%s)', d['title'], reason)
    notify.send('failure', album_id=d['album_id'], title=d['title'], reason=reason)
    if blocklist and not d.get('selected_tracks') and config.get('download')['redownload_failed']:
        recent = db.q1("SELECT COUNT(*) n FROM history WHERE album_id=? AND event='downloadFailed' AND date>?",
                       (d['album_id'], time.time() - 7 * 86400))['n']
        if recent >= 5:
            L.warning('Not re-grabbing album %s: %d failed downloads this week (left in Wanted)', d['album_id'], recent)
            db.insert('history', {'date': db.now(), 'event': 'searchFailed', 'artist_id': d['artist_id'], 'album_id': d['album_id'],
                                  'source_title': '', 'quality': None,
                                  'data': db.json_dumps({'reason': '%d failed downloads this week — automatic re-grab paused; '
                                                                   'use interactive search' % recent})})
        else:
            from . import jobs
            jobs.enqueue('AlbumSearch', {'album_id': d['album_id']}, trigger='redownload')


def add_blocklist(d, reason):
    if not db.q1('SELECT id FROM blocklist WHERE album_id=? AND source_title=?', (d['album_id'], d['title'])):
        db.insert('blocklist', {'date': db.now(), 'artist_id': d['artist_id'], 'album_id': d['album_id'],
                                'source_title': d['title'], 'guid': d.get('guid'), 'indexer': d.get('indexer'),
                                'reason': reason, 'size': d.get('size')})


def queue():
    """Activity > Queue: active + blocked downloads with live progress."""
    rows = db.q("""SELECT d.*, al.title album_title, ar.name artist_name, al.artist_id FROM downloads d
                   LEFT JOIN albums al ON al.id=d.album_id LEFT JOIN artists ar ON ar.id=d.artist_id
                   WHERE d.status IN ('queued','downloading','completed','importing','blocked') ORDER BY d.id DESC""")
    by_client = {}
    for r in rows:
        r['download_plugin'] = str(r.get('download_id') or '').startswith(('plugin:','soulseek:'))
        if str(r.get('download_id') or '').startswith('soulseek:'):
            r['progress']=(db.jload(r.get('guid'),{}) or {}).get('progress')
            if r['status']=='blocked' and not r.get('output_path'):
                r['replace_track_id']=db.jload(r.get('guid'),{}).get('track_id')
        if r['status']=='blocked':
            r['can_match']=False
            if r.get('output_path'):
                audio,_,bad=importer.scan_download(r['output_path'])
                r['can_match']=bool(audio and not bad)
        if not config.library_only() and r['status'] in ('queued', 'downloading') and not r['download_plugin']:
            by_client.setdefault(r['client_id'], []).append(r)
    for cid, rs in by_client.items():
        row, cli = clients.get(cid)
        if not cli:
            continue
        try:
            st = cli.status([r['download_id'] for r in rs])
        except HttpError:
            continue
        for r in rs:
            s = st.get(str(r['download_id'])) or {}
            r['progress'] = s.get('progress')
            r['left'] = s.get('left')
            r['eta'] = s.get('eta')
            r['client_state'] = s.get('state')
    for r in rows:
        r['quality_title'] = quality.title(r['quality'])
    from . import buddies
    return rows + buddies.activity()


def remove_from_queue(did, blocklist=False, remove_from_client=True):
    d = db.q1('SELECT * FROM downloads WHERE id=?', (did,))
    if not d:
        return
    if str(d.get('download_id') or '').startswith('soulseek:'):
        from . import soulseek
        if remove_from_client:
            soulseek.cancel(did);soulseek.cleanup(d)
        else:db.update('downloads',did,{'status':'removed','updated':db.now()})
        return
    if str(d.get('download_id') or '').startswith('plugin:'):
        from . import download_plugins
        if d['status']=='importing':
            raise ValueError('Track import is in progress; wait for it to finish before removing the job')
        db.update('downloads', did, {'status':'removed','updated':db.now()})
        download_plugins.cancel(did)
        if remove_from_client:
            download_plugins.cleanup(d)
        return
    if remove_from_client:
        row, cli = clients.get(d['client_id'])
        if cli:
            try:
                cli.remove(d['download_id'], delete_files=True)
            except Exception as e:
                L.warning('remove from client failed: %s', e)
        if d.get('output_path'):
            importer.delete_download_folder(d['output_path'], d['title'])
    if blocklist:
        add_blocklist(d, 'removed by user')
    db.update('downloads', did, {'status': 'removed', 'updated': db.now()})


def retry_import(did, force=False):
    d = db.q1('SELECT * FROM downloads WHERE id=?', (did,))
    if not d:
        raise ValueError('download not found')
    if str(d.get('download_id') or '').startswith('soulseek:'):
        if force:raise ValueError('Use Choose tracks for uncertain recordings')
        from . import soulseek
        return soulseek.retry(did)
    if str(d.get('download_id') or '').startswith('plugin:'):
        if force:
            raise ValueError('Use Choose tracks to confirm plugin downloads before importing')
        from . import download_plugins
        return download_plugins.retry(did)
    row, cli = clients.get(d['client_id'])
    return _import(d, d['output_path'], cli if config.get('download')['remove_completed'] else None, force=force)

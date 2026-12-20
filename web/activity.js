/* Calendar, Activity (queue/history/blocklist), Wanted (missing/cutoff). */
'use strict';

/* ================================================================ calendar */
let calMonth = null;
page(/^\/calendar$/, async (m, el) => {
  const today = new Date();
  calMonth = calMonth || new Date(today.getFullYear(), today.getMonth(), 1);
  const first = new Date(calMonth), start = new Date(first);
  const fdow = (S.config.ui && S.config.ui.first_day_of_week) || 0;
  start.setDate(1 - ((first.getDay() - fdow + 7) % 7));
  const end = new Date(start); end.setDate(start.getDate() + 41);
  const iso = d => d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
  const evs = await GET('/calendar?start=' + iso(start) + '&end=' + iso(end));
  if (!acceptPageData(el, evs)) return;
  const by = {};
  evs.forEach(e => { (by[e.release_date.slice(0, 10)] = by[e.release_date.slice(0, 10)] || []).push(e); });
  const days = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
  let cells = '';
  for (let i = 0; i < 7; i++) cells += '<div class="dh">' + days[(i + fdow) % 7] + '</div>';
  for (let i = 0; i < 42; i++) {
    const d = new Date(start); d.setDate(start.getDate() + i);
    const k = iso(d);
    cells += '<div class="d ' + (d.getMonth() !== first.getMonth() ? 'other ' : '') + (k === iso(today) ? 'today' : '') + '"><div class="n">' + d.getDate() + '</div>' +
      (by[k] || []).map(e => '<a class="ev ' + e.status + '" data-act="al-open" data-id="' + e.id + '" title="' + esc(e.artist_name + ' — ' + e.title) + '"><b>' + esc(e.artist_name) + '</b> ' + esc(e.title) + '</a>').join('') + '</div>';
  }
  if (window.innerWidth <= 700) {
    const inMonth = evs.filter(e => e.release_date.slice(0, 7) === iso(first).slice(0, 7));
    const days = {}; inMonth.forEach(e => { (days[e.release_date.slice(0, 10)] = days[e.release_date.slice(0, 10)] || []).push(e); });
    el.innerHTML = '<div class="toolbar">' + tbtn('cal-prev', 'chevron', 'Previous', 'style="transform:scaleX(-1)"') + tbtn('cal-today', 'calendar', 'Today') + tbtn('cal-next', 'chevron', 'Next') +
      '</div><div class="page"><h1>' + first.toLocaleDateString(undefined, { month: 'long', year: 'numeric' }) + '</h1><div class="agenda">' +
      (Object.keys(days).sort().map(d => '<div class="day"><b>' + fdate(d) + (d === iso(today) ? ' · today' : '') + '</b>' +
        days[d].map(e => '<a class="ev ' + e.status + '" data-act="al-open" data-id="' + e.id + '" style="display:flex;gap:10px;align-items:center;padding:6px 0;color:var(--text)">' + albumImg(e) +
          '<span><b>' + esc(e.artist_name) + '</b><br>' + esc(e.title) + ' ' + spill(e.status) + '</span></a>').join('') + '</div>').join('') ||
        '<div class="empty">No releases this month.</div>') + '</div></div>';
    return;
  }
  el.innerHTML = '<div class="toolbar">' + tbtn('cal-prev', 'chevron', 'Previous', 'style="transform:scaleX(-1)"') + tbtn('cal-today', 'calendar', 'Today') + tbtn('cal-next', 'chevron', 'Next') +
    '<span class="grow"></span><span class="muted small">' + evs.length + ' releases</span></div><div class="page"><h1>' + first.toLocaleDateString(undefined, { month: 'long', year: 'numeric' }) + '</h1>' +
    '<div class="row small muted" style="margin-bottom:10px;gap:16px"><span><span class="pill ok">■</span> downloaded</span><span><span class="pill err">■</span> missing</span><span><span class="pill blue">■</span> upcoming</span><span><span class="pill">■</span> unmonitored</span></div>' +
    '<div class="cal">' + cells + '</div></div>';
});
ACT['cal-prev'] = () => { calMonth.setMonth(calMonth.getMonth() - 1); route(); };
ACT['cal-next'] = () => { calMonth.setMonth(calMonth.getMonth() + 1); route(); };
ACT['cal-today'] = () => { calMonth = null; route(); };

/* ================================================================ queue */
page(/^\/activity\/queue$/, async (m, el) => {
  const rows = await GET('/queue');
  if (!acceptPageData(el, rows)) return;
  const rejected=rows.filter(r=>r.replace_track_id);
  ACT['q-replace']=async b=>{
    const selected=rejected.filter(r=>!b.dataset.id||String(r.id)===b.dataset.id);
    if(!selected.length)return refreshPage();
    const items=selected.map(r=>({song:{id:r.replace_track_id,title:r.title,album:r.album_title,artist:r.artist_name,album_id:r.album_id,replace_id:r.id}}));
    const providers=await GET('/downloadplugins').catch(()=>[]);
    if(!providers.some(p=>p.id==='youtube'&&p.enabled&&p.available))return soulseekBatch(items,{autoFind:true});
    const title=items.length===1?items[0].song.title:items.length+' songs';
    const chooser=modal('Find another source',
      '<p><b>'+esc(title)+'</b></p><p class="muted">Choose where to search. Your current requests stay in Activity until you confirm a replacement.</p>'+
      '<div class="cards"><button class="card" id="replace-peer"><b>Soulseek</b><span class="small muted">Try different peers</span></button>'+
      '<button class="card" id="replace-video"><b>YouTube</b><span class="small muted">Search videos or paste a link</span></button></div>',
      {footer:'<button class="btn" data-close>Cancel</button>'});
    $('#replace-peer',chooser).onclick=()=>{closeModal(chooser);return soulseekBatch(items,{autoFind:true});};
    $('#replace-video',chooser).onclick=()=>{closeModal(chooser);return youtubePluginBatch(items,{autoFind:true});};
  };
  el.innerHTML = '<div class="toolbar">' + tbtn('q-refresh', 'refresh', 'Refresh') + tbtn('q-check', 'download', 'Check downloads') +
    (rejected.length>1?'<button class="btn primary" data-act="q-replace">Find other sources ('+rejected.length+')</button>':'') + '</div><div class="page"><h1>Queue</h1>' +
    (!rows.length ? '<div class="empty">' + icon('download') + '<h2>Queue is empty</h2><p>Grabbed albums show up here while they download and import.</p></div>' :
      '<div class="tablewrap"><table class="t"><thead><tr><th>Status</th><th>Artist</th><th>Album</th><th>Release</th><th>Quality</th><th>Progress</th><th class="hide-sm">Size</th><th></th></tr></thead><tbody>' +
      rows.map(r => {
        const pct = r.progress != null ? r.progress : (r.output_path || r.status === 'importing' ? 100 : 0);
        return '<tr><td>' + spill(r.status) + '</td><td><a href="#/artist/' + r.artist_id + '">' + esc(r.artist_name || '') + '</a></td><td><a href="#" data-act="al-open" data-id="' + r.album_id + '">' + esc(r.album_title || '') + '</a></td>' +
          '<td style="word-break:break-word;max-width:420px"><div class="small">' + esc(r.title) + '</div>' + (r.status_message ? '<div class="small ' + (r.status === 'blocked' ? 'rej' : 'muted') + '">' + esc(r.status_message) + '</div>' : '') +
          (r.output_path && r.status === 'blocked' ? '<div class="mono small dim">' + esc(r.output_path) + '</div>' : '') + '</td>' +
          '<td>' + qpill(r.quality, r.quality_title) + '</td><td style="width:140px"><div class="bar ' + (r.status === 'blocked' ? 'warn' : 'blue') + '"><i style="width:' + pct + '%"></i></div><div class="small muted">' + Math.round(pct) + '%' + (r.eta ? ' · ' + esc(r.eta) : '') + '</div></td>' +
          '<td class="nowrap hide-sm">' + size(r.size) + '</td><td class="act">' +
          (r.replace_track_id ? '<button class="btn sm primary" data-act="q-replace" data-id="'+r.id+'">Find another source</button> ' :
          r.status === 'blocked' ? '<button class="btn sm" data-act="q-import" data-id="' + r.id + '" title="' + (r.buddy_transfer ? 'Resume buddy transfer' : 'Retry the import checks') + '">' + (r.buddy_transfer ? 'Resume' : 'Retry') + '</button> ' + (r.buddy_transfer || !r.can_match ? '' : '<button class="btn sm primary" data-act="q-match" data-id="' + r.id + '">Choose tracks</button> <button class="btn sm" data-act="q-force" data-id="' + r.id + '" ' + (r.download_plugin ? 'hidden' : '') + ' title="Import every file regardless of the checks">Import anyway</button> ') : '') +
          '<button class="iconbtn" title="Remove" data-act="q-remove" data-id="' + r.id + '">' + icon('x') + '</button></td></tr>';
      }).join('') + '</tbody></table></div>') + '</div>';
});
ACT['q-refresh'] = () => refreshPage();
ACT['q-match'] = b => trackMatchImport({downloadId:b.dataset.id});
ACT['q-check'] = () => command('CheckDownloads', {}, 'Check downloads');
ACT['q-import'] = async b => { const r = await POST('/queue/' + b.dataset.id + '/import', { force: false }); toast(b.dataset.id.startsWith('buddy-') ? 'Buddy transfer queued to resume' : r.ok ? 'Imported' : 'Still blocked: ' + r.reason, r.ok ? '' : 'warn'); refreshPage(); };
ACT['q-force'] = async b => {
  if (!(await confirmBox('Import anyway?', 'Import every audio file from this download into the album, skipping the "is this the right album" checks?', 'Import'))) return;
  const r = await POST('/queue/' + b.dataset.id + '/import', { force: true }); toast(r.ok ? 'Imported' : 'Import failed: ' + r.reason, r.ok ? '' : 'err'); refreshPage();
};
ACT['q-remove'] = async b => {
  if (b.dataset.id.startsWith('buddy-')) {
    if (await confirmBox('Cancel buddy transfer?', 'Stop copying these songs? Music already imported stays in your library.', 'Cancel transfer')) {
      await DEL('/queue/' + b.dataset.id); toast('Buddy transfer cancelled'); refreshPage();
    }
    return;
  }
  const r = await confirmBox('Remove from queue', 'Remove this download?', 'Remove', true,
    '<div class="col" style="margin-top:14px"><label class="chk"><input type="checkbox" name="client" checked> Remove from the download client (deletes its files)</label><label class="chk"><input type="checkbox" name="block"> Blocklist this release (never grab it again)</label></div>');
  if (!r) return;
  await DEL('/queue/' + b.dataset.id + '?removeFromClient=' + (r.client ? 1 : 0) + '&blocklist=' + (r.block ? 1 : 0));
  toast('Removed'); refreshPage();
};

/* ================================================================ history */
const EVENTS = { grabbed: ['blue', 'Grabbed'], imported: ['ok', 'Imported'], downloadFailed: ['err', 'Download failed'], importBlocked: ['warn', 'Import blocked'],
  searchFailed: ['', 'Nothing found'], fileDeleted: ['', 'File deleted'] };
function historySearchDetails(d) {
  const releases=Array.isArray(d.rejected_releases)?d.rejected_releases:[], attempts=Array.isArray(d.attempts)?d.attempts:[];
  if(!releases.length&&!attempts.length)return '';
  return '<details class="history-search-details"><summary class="small">Review search results</summary>'+
    (d.limited?'<p class="small warn">More indexer results existed than could be checked. This was not a complete search.</p>':'')+
    (releases.length?'<p class="small muted">Sample of rejected releases ('+releases.length+' of '+Number(d.results||0)+')</p><ul>'+releases.map(r=>'<li class="small"><b>'+esc(r.title||'')+'</b> · '+esc(r.indexer||'')+'<div class="muted">'+(r.rejections||[]).map(esc).join('; ')+'</div></li>').join('')+'</ul>':'')+
    (attempts.length?'<details><summary class="small">Queries and pages checked</summary><ul>'+attempts.map(a=>'<li class="small">'+esc(a.indexer||'')+' · '+esc(a.type==='music'?'Music search':'Text search')+' · '+esc(a.artist||'')+' / '+esc(a.album||'')+' · offset '+Number(a.offset||0)+(a.error?' · '+esc(a.error):' · '+Number(a.returned||0)+' results')+'</li>').join('')+'</ul></details>':'')+'</details>';
}
function historyTable(rows, compact) {
  const headers = (compact ? ['Event','Source','Quality','Date'] : ['Event','Artist','Album','Source','Quality','Date']).map(label => {
    if (compact) return '<th>' + label + '</th>';
    const key = label.toLowerCase(), active = key === histSort;
    const direction = active ? (histDir === 'asc' ? 'ascending' : 'descending') : 'none';
    return '<th aria-sort="' + direction + '"><button type="button" class="history-sort" data-act="h-sort" data-key="' + key + '">' +
      label + '<span aria-hidden="true">' + (active ? (histDir === 'asc' ? ' ↑' : ' ↓') : ' ↕') + '</span></button></th>';
  }).join('');
  return '<div class="tablewrap"><table class="t"><thead><tr>' + headers + '</tr></thead><tbody>' +
    rows.map(r => {
      const d = r.data || {}, ev = r.event==='searchFailed' ? (d.limited||d.errors?.length ? ['warn','Search incomplete'] : d.results>0 ? ['warn','No suitable release'] : EVENTS.searchFailed) : EVENTS[r.event] || ['', r.event];
      const detail = (r.event==='searchFailed' && d.results>0 && !d.rejected_releases ? Number(d.results)+' result'+(d.results===1?'':'s')+' rejected. Reported reason: ' : '') + (d.reason || (r.event === 'imported' ? (d.files + ' files → ' + (d.folder || '')) : r.event === 'grabbed' ? ('from ' + (d.indexer || '?') + ' via ' + (d.client || '?')) : ''));
      return '<tr><td><span class="pill ' + ev[0] + '">' + ev[1] + '</span></td>' + (compact ? '' : '<td><a href="#/artist/' + r.artist_id + '">' + esc(r.artist_name || '') + '</a></td><td><a href="#" data-act="al-open" data-id="' + r.album_id + '">' + esc(r.album_title || '') + '</a></td>') +
        '<td style="word-break:break-word"><div class="small">' + esc(r.source_title || '') + '</div>' + (detail ? '<div class="small muted mono" style="overflow-wrap:anywhere">' + esc(detail) + '</div>' : '') + (r.event==='searchFailed'?historySearchDetails(d):'') + '</td><td>' + qpill(r.quality, r.quality_title) + '</td><td class="nowrap small" title="' + new Date(r.date * 1000).toLocaleString() + '">' + ago(r.date) + '</td></tr>';
    }).join('') + '</tbody></table></div>';
}
let histPage = 1, histEvent = '', histSort = 'date', histDir = 'desc';
ACT['h-sort'] = button => {
  const key = button.dataset.key;
  histDir = key === histSort ? (histDir === 'asc' ? 'desc' : 'asc') : (['date','quality'].includes(key) ? 'desc' : 'asc');
  histSort = key;
  histPage = 1;
  refreshPage();
};
page(/^\/activity\/history$/, async (m, el) => {
  const r = await GET('/history?page=' + histPage + '&pageSize=50&sort=' + histSort + '&direction=' + histDir + (histEvent ? '&event=' + histEvent : ''));
  if (!acceptPageData(el, r)) return;
  const pages = Math.max(1, Math.ceil(r.total / 50));
  el.innerHTML = '<div class="toolbar">' + tbtn('h-refresh', 'refresh', 'Refresh') + '<span class="grow"></span><select id="hev" style="width:auto"><option value="">All events</option>' +
    Object.keys(EVENTS).map(k => '<option value="' + k + '" ' + (k === histEvent ? 'selected' : '') + '>' + (k==='searchFailed'?'Unsuccessful searches':EVENTS[k][1]) + '</option>').join('') + '</select></div><div class="page"><h1>History</h1>' +
    (!r.records.length ? '<div class="empty">No history yet.</div>' : historyTable(r.records)) +
    '<div class="pager"><button class="btn sm" data-act="h-prev" ' + (histPage <= 1 ? 'disabled' : '') + '>‹ Prev</button> Page ' + histPage + ' of ' + pages + ' · ' + r.total + ' events <button class="btn sm" data-act="h-next" ' + (histPage >= pages ? 'disabled' : '') + '>Next ›</button></div></div>';
  $('#hev', el).onchange = e => { histEvent = e.target.value; histPage = 1; refreshPage(); };
});
ACT['h-refresh'] = () => refreshPage();
ACT['h-prev'] = () => { histPage--; refreshPage(); };
ACT['h-next'] = () => { histPage++; refreshPage(); };

/* ================================================================ blocklist */
page(/^\/activity\/blocklist$/, async (m, el) => {
  const rows = await GET('/blocklist');
  if (!acceptPageData(el, rows)) return;
  el.innerHTML = '<div class="toolbar">' + tbtn('bl-clear', 'trash', 'Clear all', rows.length ? '' : 'disabled') + '</div><div class="page"><h1>Blocklist</h1><p class="muted">Releases that failed or were wrong. Audarr never grabs these again for the same album.</p>' +
    (!rows.length ? '<div class="empty">' + icon('block') + '<h2>Blocklist is empty</h2></div>' :
      '<div class="tablewrap"><table class="t"><thead><tr><th>Artist</th><th>Album</th><th>Release</th><th>Reason</th><th>Date</th><th></th></tr></thead><tbody>' +
      rows.map(r => '<tr><td>' + esc(r.artist_name || '') + '</td><td>' + esc(r.album_title || '') + '</td><td class="small" style="word-break:break-word">' + esc(r.source_title) + '<div class="dim">' + esc(r.indexer || '') + '</div></td><td class="small">' + esc(r.reason || '') + '</td><td class="nowrap small">' + ago(r.date) + '</td><td class="act"><button class="iconbtn" data-act="bl-del" data-id="' + r.id + '" title="Remove from blocklist">' + icon('x') + '</button></td></tr>').join('') +
      '</tbody></table></div>') + '</div>';
});
ACT['bl-del'] = async b => { await DEL('/blocklist/' + b.dataset.id); refreshPage(); };
ACT['bl-clear'] = async () => { if (await confirmBox('Clear blocklist', 'Remove every release from the blocklist?', 'Clear', true)) { await DEL('/blocklist/all'); refreshPage(); } };

/* ================================================================ wanted */
let wantPage = { missing: 1, cutoff: 1, mismatch: 1 }, wantSel = new Set();
page(/^\/wanted\/(missing|cutoff)$/, async (m, el) => {
  if (libraryOnly()) { location.hash = '#/wanted/mismatch'; return; }
  const kind = m[1];
  const r = await GET('/wanted/' + kind + '?page=' + wantPage[kind] + '&pageSize=50');
  if (!acceptPageData(el, r)) return;
  const pages = Math.max(1, Math.ceil(r.total / 50));
  wantSel = new Set([...wantSel].filter(id => r.records.some(x => x.id === id)));
  el.innerHTML = '<div class="toolbar">' + tbtn('w-search', 'search', 'Search selected (' + wantSel.size + ')', wantSel.size ? '' : 'disabled') + (kind !== 'mismatch' ? tbtn('w-searchall', 'search', 'Search all ' + r.total) : '') +
    (kind === 'missing' ? tbtn('w-unmon', 'bookmark', 'Unmonitor selected', wantSel.size ? '' : 'disabled') : '') + '</div><div class="page"><h1>' + { missing: 'Missing', cutoff: 'Cutoff Unmet', mismatch: 'Wrong Files' }[kind] + '</h1>' +
    '<p class="muted">' + { missing: 'Monitored, released albums with no files yet.', cutoff: 'Albums you have, but below the quality profile\'s cutoff — Audarr keeps looking for an upgrade.', mismatch: 'Album folders whose files don\'t match the album\'s tracklist — usually a different album (or a remix single) was downloaded under this name. Open one to compare tracks and files, delete the files, then search again.' }[kind] + '</p>' +
    (!r.records.length ? '<div class="empty">' + icon('ok') + '<h2>Nothing ' + { missing: 'missing', cutoff: 'to upgrade', mismatch: 'mismatched' }[kind] + '</h2></div>' :
      '<div class="tablewrap"><table class="t"><thead><tr><th><input type="checkbox" data-act="w-all"></th><th></th><th>Artist</th><th>Album</th><th>Released</th>' + (kind !== 'missing' ? '<th>Have</th>' : '') + '<th>Last searched</th><th></th></tr></thead><tbody>' +
      r.records.map(al => '<tr><td><input type="checkbox" data-act="w-pick" data-id="' + al.id + '" ' + (wantSel.has(al.id) ? 'checked' : '') + '></td><td>' + albumImg(al) + '</td><td><a href="#/artist/' + al.artist_id + '">' + esc(al.artist_name) + '</a></td>' +
        '<td><a href="#" data-act="al-open" data-id="' + al.id + '">' + esc(al.title) + '</a> ' + (al.download_status ? spill(al.download_status) : '') + '</td><td class="nowrap">' + fdate(al.release_date) + '</td>' +
        (kind !== 'missing' ? '<td>' + qpill(al.quality, al.quality_title) + (kind === 'mismatch' ? ' <span class="small muted">' + al.tracks_have + ' of ' + al.file_count + ' files match</span>' : '') + '</td>' : '') + '<td class="small muted nowrap">' + ago(al.last_search) + '</td>' +
        '<td class="act"><button class="iconbtn" title="Automatic search" data-act="al-search" data-id="' + al.id + '">' + icon('search') + '</button><button class="iconbtn" title="Interactive search" data-act="al-isearch" data-id="' + al.id + '">' + icon('user') + '</button></td></tr>').join('') +
      '</tbody></table></div><div class="pager"><button class="btn sm" data-act="w-prev" data-k="' + kind + '" ' + (wantPage[kind] <= 1 ? 'disabled' : '') + '>‹ Prev</button> Page ' + wantPage[kind] + ' of ' + pages + ' · ' + r.total + ' albums <button class="btn sm" data-act="w-next" data-k="' + kind + '" ' + (wantPage[kind] >= pages ? 'disabled' : '') + '>Next ›</button></div>') + '</div>';
  window._want = r.records;
});
ACT['w-pick'] = b => { const id = +b.dataset.id; b.checked ? wantSel.add(id) : wantSel.delete(id); refreshPage(); };
ACT['w-all'] = b => { const all = (window._want || []).map(x => x.id); if (wantSel.size === all.length) wantSel.clear(); else all.forEach(i => wantSel.add(i)); refreshPage(); };
ACT['w-search'] = () => { command('AlbumSearch', { album_ids: [...wantSel] }, 'Search ' + wantSel.size + ' albums'); wantSel.clear(); refreshPage(); };
ACT['w-searchall'] = async () => { if (await confirmBox('Search all', 'Search the indexers for every album in this list? (Large lists take a while.)', 'Search')) command('MissingAlbumSearch', {}, 'Missing album search'); };
ACT['w-unmon'] = async () => { await PUT('/album/monitor', { ids: [...wantSel], monitored: false }); toast('Unmonitored ' + wantSel.size + ' albums'); wantSel.clear(); refreshPage(); };
ACT['w-prev'] = b => { wantPage[b.dataset.k]--; refreshPage(); };
ACT['w-next'] = b => { wantPage[b.dataset.k]++; refreshPage(); };

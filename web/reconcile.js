/* Wanted > Wrong Files: album folders whose files don't match the album. Reconcile works out what each folder really
   holds (another edition, another album of the artist, a duplicate, another artist) and fixes it. */
'use strict';
const REC = { results: {}, busy: false };
const RACT = {
  edition: ['ok', 'Switch edition'], move: ['ok', 'Move to the right album'], replace: ['ok', 'Replace worse copy'],
  duplicate: ['warn', 'Recycle duplicate'], delete: ['warn', 'Recycle & search'], purge: ['err', 'Delete permanently'], keep: ['', 'Keep as is']
};
page(/^\/wanted\/mismatch$/, async (m, el) => {
  const r = await GET('/wanted/mismatch?pageSize=500');
  const rows = r.records;
  el.innerHTML = '<div class="toolbar">' + tbtn('rec-apply-all', 'check', 'Apply all suggestions', 'id="recall" disabled') + tbtn('rec-reanalyze', 'refresh', 'Analyze again') + '</div>' +
    '<div class="page"><h1>Wrong Files</h1>' +
    '<p class="muted" style="max-width:950px">These album folders hold music that <b>isn\'t the album they\'re named after</b> — usually a bad download filed under the wrong name. ' +
    'That means the album you think you have is actually missing, and the files are often a different album (sometimes one you already have). ' +
    '<b>Reconcile</b> identifies what each folder really contains and fixes it: files go to the album they really are, duplicates and other artists\' music go to the recycle bin, and Audarr then <b>searches for the real album</b>. Nothing is deleted outright — the recycle bin keeps files for ' + esc(String((S.config.media || {}).recycle_bin_days || 7)) + ' days.</p>' +
    (!rows.length ? '<div class="empty">' + icon('ok') + '<h2>Nothing to reconcile</h2><p>Every album folder matches its album.</p></div>' :
      '<div class="row small muted" id="recsum" style="margin-bottom:10px"></div><div class="tablewrap"><table class="t"><thead><tr><th></th><th>Album folder</th><th>What the files really are</th><th>Fix</th><th></th></tr></thead><tbody>' +
      rows.map(al => '<tr data-al="' + al.id + '"><td>' + albumImg(al) + '</td><td style="max-width:280px"><a href="#/artist/' + al.artist_id + '">' + esc(al.artist_name) + '</a><br><a href="#" data-act="al-open" data-id="' + al.id + '"><b>' + esc(al.title) + '</b></a>' +
        '<div class="small muted">' + al.file_count + ' files · ' + al.tracks_have + ' match the tracklist' + (al.monitored ? '' : ' · unmonitored') + '</div></td>' +
        '<td class="rec-diag"><span class="dim">waiting…</span></td><td class="rec-act"></td><td class="act rec-btn"></td></tr>').join('') + '</tbody></table></div>') + '</div>';
  window._recRows = rows;
  for (const al of rows) {
    if (location.hash !== '#/wanted/mismatch') return;
    if (!REC.results[al.id]) {
      recRow(al.id, '<span class="dim">analyzing…</span>');
      try { REC.results[al.id] = await GET('/reconcile/' + al.id); } catch (e) { REC.results[al.id] = { error: e.message }; }
    }
    recRender(al.id);
  }
  recSummary();
});
function recRow(id, html) { const tr = $('tr[data-al="' + id + '"]'); if (tr) $('.rec-diag', tr).innerHTML = html; }
function recRender(id) {
  const tr = $('tr[data-al="' + id + '"]'), r = REC.results[id];
  if (!tr || !r) return;
  if (r.applied) {
    $('.rec-diag', tr).innerHTML = '<span class="pill ok">' + icon('check', 12) + ' Done</span> <span class="small">' + esc(r.applied) + '</span>';
    $('.rec-act', tr).innerHTML = ''; $('.rec-btn', tr).innerHTML = ''; tr.style.opacity = '.6'; return;
  }
  if (r.error) { $('.rec-diag', tr).innerHTML = '<span class="rej">' + esc(r.error) + '</span>'; return; }
  const conf = r.confidence ? ' <span class="small dim" title="How well the files match MusicBrainz">' + Math.round(r.confidence * 100) + '% match</span>' : '';
  $('.rec-diag', tr).innerHTML = '<div>' + esc(r.summary) + conf + '</div><div class="small muted" style="margin-top:3px">' + esc(r.plan) + '</div>' +
    (r.tag_album || r.tag_artist ? '<div class="small dim" style="margin-top:3px">Tags: ' + esc([r.tag_artist, r.tag_album].filter(Boolean).join(' — ')) + '</div>' : '');
  const opts = (r.action ? [r.action] : []).concat(['keep', 'delete', 'purge'].filter(a => a !== r.action));
  $('.rec-act', tr).innerHTML = '<select data-al="' + id + '" style="width:auto">' + (r.action ? '' : '<option value="">Choose…</option>') +
    opts.map(a => '<option value="' + a + '">' + RACT[a][1] + (a === r.action ? ' (suggested)' : '') + '</option>').join('') + '</select>';
  $('.rec-btn', tr).innerHTML = '<button class="btn sm ' + (r.action ? 'primary' : '') + '" data-act="rec-apply" data-id="' + id + '">Apply</button>';
}
function recSummary() {
  const vals = Object.values(REC.results).filter(r => r && !r.error && !r.applied && (window._recRows || []).some(a => a.id === r.album_id));
  const sug = vals.filter(r => r.action).length;
  const b = $('#recall'); if (b) { b.disabled = !sug; b.querySelector('span').textContent = 'Apply all suggestions (' + sug + ')'; }
  const by = {}; vals.forEach(r => { const k = r.action || 'unknown'; by[k] = (by[k] || 0) + 1; });
  const lab = { edition: 'other edition', move: 'to move', replace: 'replace worse copy', duplicate: 'duplicates', delete: 'other artists', unknown: 'unidentified' };
  const s = $('#recsum'); if (s) s.innerHTML = Object.keys(by).map(k => '<span><b>' + by[k] + '</b> ' + lab[k] + '</span>').join(' · ');
}
async function recApply(id, action) {
  const res = await POST('/reconcile/' + id, { action: action });
  const al = (window._recRows || []).find(a => a.id === id) || {};
  REC.results[id] = Object.assign(REC.results[id] || {}, { applied: ({ keep: 'Kept as is', edition: 'Edition switched — tracks now match' }[res.done] ||
    (RACT[res.done] ? RACT[res.done][1] : res.done)) + (res.searching ? ' · searching for the real "' + (al.title || '') + '"' : '') });
  recRender(id); recSummary();
}
ACT['rec-apply'] = async b => {
  const id = +b.dataset.id, sel = $('select[data-al="' + id + '"]'), action = sel && sel.value;
  if (!action) { toast('Choose what to do with these files first', 'warn'); return; }
  const r = REC.results[id] || {};
  const al = (window._recRows || []).find(a => a.id === id) || {};
  const ask = {
    purge: 'Permanently delete the ' + (r.files || al.file_count || '') + ' files in this folder? They do <b>not</b> go to the recycle bin and cannot be recovered.' + (al.monitored ? ' Audarr then searches for the real "' + esc(al.title || '') + '".' : ''),
    delete: esc(r.action === 'delete' && r.plan ? r.plan : 'Move these files to the recycle bin' + (al.monitored ? ' and search for the real "' + (al.title || '') + '"' : '') + '?'),
    duplicate: esc(r.plan || 'Recycle these duplicate files?'), replace: esc(r.plan || 'Replace your copy with these files?')
  }[action];
  if (ask && !(await confirmBox(RACT[action][1], ask, action === 'purge' ? 'Delete permanently' : 'Apply', true))) return;
  b.disabled = true;
  try { await recApply(id, action); toast('Done'); }
  catch (e) {
    toast(e.message, 'err');
    // the situation changed (e.g. another folder already supplied that album): show the fresh analysis
    recRow(id, '<span class="dim">re-analyzing…</span>');
    try { REC.results[id] = await GET('/reconcile/' + id); } catch (e2) { REC.results[id] = { error: e2.message }; }
    recRender(id); recSummary();
  }
};
ACT['rec-apply-all'] = async () => {
  const todo = Object.values(REC.results).filter(r => r && r.action && !r.applied && !r.error);
  if (!todo.length) return;
  const by = {}; todo.forEach(r => { by[r.action] = (by[r.action] || 0) + 1; });
  if (!(await confirmBox('Apply all suggestions', 'Apply ' + todo.length + ' fixes: ' + Object.keys(by).map(k => by[k] + '× ' + RACT[k][1].toLowerCase()).join(', ') +
    '.<br><br>Recycled files stay in the recycle bin for ' + esc(String((S.config.media || {}).recycle_bin_days || 7)) + ' days. Unidentified folders are left for you to decide.', 'Apply all'))) return;
  let ok = 0, fail = 0;
  for (const r of todo) {
    try { await recApply(r.album_id, r.action); ok++; }
    catch (e) {                                  // the situation changed (e.g. two folders held the same album): re-analyse
      fail++; try { REC.results[r.album_id] = await GET('/reconcile/' + r.album_id); recRender(r.album_id); } catch (e2) { /* keep */ }
    }
  }
  toast('Applied ' + ok + ' fix' + (ok === 1 ? '' : 'es') + (fail ? ' · ' + fail + ' changed and were re-analysed — check them' : ''), fail ? 'warn' : '');
  recSummary();
};
ACT['rec-reanalyze'] = () => { REC.results = {}; route(); };

/* Settings pages. Each section saves to /api/v1/config/<section> or to its own CRUD endpoint. */
'use strict';

function settingsPage(el, title, intro, body) {
  el.innerHTML = '<div class="toolbar">' + tbtn('set-save', 'check', 'Save changes') + '<span class="grow"></span><span class="muted small" id="dirty"></span></div><div class="page"><h1>' + esc(title) + '</h1>' +
    (intro ? '<p class="muted" style="max-width:900px">' + intro + '</p>' : '') + body + '</div>';
  $$('input,select,textarea', el).forEach(i => i.addEventListener('input', () => { $('#dirty').textContent = 'Unsaved changes'; }));
}
async function saveSection(section, el, extra) {
  const v = readForm($('.page', el));
  const body = v[section] || {};
  if (extra) Object.assign(body, extra(v));
  await PUT('/config/' + section, body);
  S.config = await GET('/config');
  renderNav();
  $('#dirty') && ($('#dirty').textContent = '');
  toast('Saved');
}
const pref = (sec, fields) => fields.map(f => Object.assign({}, f, { k: f.type === 'heading' ? f.k || f.label : sec + '.' + f.k }));

/* ================================================================ media management */
page(/^\/settings\/media$/, async (m, el) => {
  const c = S.config.media;
  const roots = await GET('/rootfolder/stats');
  const tokens = ['{Artist Name}', '{Artist CleanName}', '{Artist Disambiguation}', '{Album Title}', '{Album Type}', '{Album Disambiguation}', '{Release Year}', '{Release Date}', '{track:00}', '{medium:0}', '{Track Title}', '{Quality Title}', '{Original Title}'];
  const tk = (id, choices = tokens) => '<div class="tokens">' + choices.map(t => '<button type="button" data-act="tok" data-t="' + esc(t) + '" data-f="' + id + '">' + esc(t) + '</button>').join('') + '</div>';
  settingsPage(el, 'Media Management', 'Where your music lives and how Audarr names it. Paths are as seen <b>inside the Audarr container</b>.',
    '<div class="section"><h3>' + icon('folder') + ' Root folders</h3>' +
    (roots.length ? '<div class="tablewrap" style="margin-bottom:12px"><table class="t"><thead><tr><th>Path</th><th>Free space</th><th>Unmapped folders</th><th></th></tr></thead><tbody>' +
      roots.map(r => '<tr><td class="mono">' + esc(r.path) + (r.accessible ? '' : ' <span class="pill err">missing</span>') + '</td><td>' + (r.free_space != null ? size(r.free_space) + ' of ' + size(r.total_space) : '—') + '</td><td>' + (r.unmapped ? '<a href="#/import">' + r.unmapped + ' to import</a>' : '0') + '</td><td class="act"><button class="iconbtn" data-act="rf-del" data-id="' + r.id + '" title="Remove">' + icon('trash') + '</button></td></tr>').join('') + '</tbody></table></div>' : '<div class="notice warn">' + icon('warn') + '<div>No root folder yet. Add the folder that holds (or will hold) one sub-folder per artist.</div></div>') +
    (S.windowsMode === 'service' ? '<div class="notice info" style="margin-bottom:12px">' + icon('info') + '<div><b>Audarr runs as a Windows service.</b> It can use folders on this PC\'s drives, but Windows services can\'t see <b>network shares</b> (<span class="mono">\\\\NAS\\Music</span>) or mapped drives. ' +
      'If your music is on a NAS, switch Audarr to start when you sign in — it then runs as you and sees everything File Explorer sees.<div style="margin-top:8px"><button class="btn sm" data-act="win-signin">' + icon('refresh', 14) + ' Switch to “Start when I sign in”</button></div></div></div>' : '') +
    '<button class="btn" data-act="rf-add">' + icon('add', 16) + ' Add root folder</button></div>' +
    '<div class="section"><h3>' + icon('rename') + ' Track naming</h3><p class="muted small">Disambiguation tokens use MusicBrainz comments when available and are empty otherwise. Changing a format does not rename existing files until you organize them.</p>' + formHtml(pref('media', [
      { k: 'rename_tracks', label: 'Rename tracks', type: 'checkbox', help: 'Off = keep the file names from the download.' },
      { k: 'colon_replacement', label: 'Replace colons', type: 'select', options: [['smart', 'Smart ("Title: Sub" → "Title - Sub")'], ['space_dash', 'Space dash'], ['dash', 'Dash'], ['delete', 'Delete'], ['underscore', 'Underscore (legacy)']] },
      { k: 'standard_track_format', label: 'Standard track format', extra: tk('f_media_standard_track_format') },
      { k: 'multi_disc_track_format', label: 'Multi-disc track format', extra: tk('f_media_multi_disc_track_format') },
      { k: 'artist_folder_format', label: 'Artist folder format', extra: tk('f_media_artist_folder_format', ['{Artist Name}', '{Artist CleanName}', '{Artist Disambiguation}']) },
      { k: 'album_folder_format', label: 'Album folder format', extra: tk('f_media_album_folder_format') },
      { k: '_ex', label: 'Examples', type: 'info', html: '<div class="example" id="ex1"></div><div class="example" id="ex2" style="margin-top:6px"></div>' }
    ]), flat({ media: c })) + '</div>' +
    '<div class="section"><h3>' + icon('import') + ' Importing</h3>' + formHtml(pref('media', [
      { k: 'import_mode', label: 'Import mode', type: 'select', options: [['move', 'Move (fast; frees the download)'], ['copy', 'Copy (keeps the download)'], ['hardlink', 'Hardlink (same disk only; falls back to copy)']] },
      { k: 'import_extra_files', label: 'Import extra files', type: 'checkbox', help: 'Copy cover art, .cue and .log files next to the album.' },
      { k: 'extra_files', label: 'Extra file types', type: 'list' },
      { k: 'allowed_extensions', label: 'Audio file types', type: 'list' },
      { k: 'delete_empty_folders', label: 'Delete empty folders', type: 'checkbox', help: 'Remove a download folder once all its audio is imported.' },
      { k: 'skip_free_space_check', label: 'Skip free space check', type: 'checkbox' },
      { k: 'min_free_space_mb', label: 'Minimum free space (MB)', type: 'number' },
      { k: 'recycle_bin', label: 'Recycle bin', type: 'path', ph: 'empty = delete permanently', help: 'Replaced or deleted files go here instead of being deleted.' },
      { k: 'recycle_bin_days', label: 'Recycle bin cleanup (days)', type: 'number' }
    ]), flat({ media: c })) + '</div>' +
    (S.platform === 'windows' ? '' : '<div class="section"><h3>' + icon('user') + ' Permissions</h3>' + formHtml(pref('media', [
      { k: 'set_permissions', label: 'Set permissions', type: 'checkbox', help: 'chmod imported files and folders (Linux / NFS shares).' },
      { k: 'chmod_folder', label: 'chmod folder', ph: '775' }, { k: 'chmod_file', label: 'chmod file', ph: '664' },
      { k: 'chown', label: 'chown (uid:gid)', ph: 'e.g. 1026:100 — leave empty to keep the container user', help: 'Only works when Audarr runs as root; usually you set the container user instead.' }
    ]), flat({ media: c })) + '</div>'));
  const ex = async () => {
    const v = readForm($('.page', el)).media;
    try { const r = await POST('/config/naming/examples', v); $('#ex1').textContent = r.single; $('#ex2').textContent = r.multi; } catch (e) { $('#ex1').textContent = e.message; }
  };
  $$('input[name^="media."]', el).forEach(i => i.addEventListener('input', ex));
  $('select[name="media.colon_replacement"]', el).addEventListener('change', ex);
  ex();
  ACT['set-save'] = () => saveSection('media', el);
});
ACT.tok = b => { const f = document.getElementById(b.dataset.f); const start = f.selectionStart ?? f.value.length, end = f.selectionEnd ?? start; f.value = f.value.slice(0, start) + b.dataset.t + f.value.slice(end); f.focus(); f.setSelectionRange(start + b.dataset.t.length, start + b.dataset.t.length); f.dispatchEvent(new Event('input')); };
ACT['rf-add'] = async () => {
  const p = await browseFolder(S.platform === 'windows' ? 'Computer' : '/data');
  if (!p) return;
  try { await POST('/rootfolder', { path: p, name: p.split(/[\\/]/).filter(Boolean).pop() }); }
  catch (e) {
    if (e.message.indexOf('WINDOWS_SERVICE_SHARE') === 0) { winSigninDialog(p); return; }
    throw e;
  }
  S.roots = await GET('/rootfolder'); toast('Root folder added'); refreshPage();
};
function winSigninDialog(path) {
  const m = modal('Network folders need “Start when I sign in”', '<p>Audarr is running as a <b>Windows service</b>. Services run as the system account, which has no access to your NAS' +
    (path ? ' — so it can\'t use <span class="mono">' + esc(path) + '</span>' : '') + '.</p>' +
    '<p>Switch Audarr to <b>start when you sign in</b>: it then runs as you and can use every share File Explorer can. Your library and settings stay as they are.</p>' +
    '<p class="muted">What happens: Audarr removes its service and adds itself to Windows start-up. It stops for a moment — then start it from <b>Start → Audarr → Start Audarr</b> (or sign out and back in) and refresh this page.</p>',
    { footer: '<button class="btn" data-close>Not now</button><button class="btn primary" data-ok>Switch now</button>' });
  m.querySelector('[data-ok]').onclick = async () => { closeModal(m); await ACT['win-signin'](null, true); };
}
ACT['win-signin'] = async (b, confirmed) => {
  if (!confirmed) { winSigninDialog(null); return; }
  await POST('/system/windows/signin-mode');
  modal('Switching…', '<p>Audarr is removing its Windows service now and will stop in a few seconds.</p><ol style="line-height:1.8"><li>Open <b>Start → Audarr → Start Audarr</b> (from now on it starts by itself when you sign in).</li><li>Wait a few seconds and <b>refresh this page</b>.</li><li>Add <span class="mono">\\\\pristel-nas\\…</span>-style network folders as root folders.</li></ol>', { footer: '<button class="btn primary" onclick="location.reload()">Refresh</button>' });
};
ACT['rf-del'] = async b => {
  if (!(await confirmBox('Remove root folder', 'Remove this root folder from Audarr? Files are not touched.', 'Remove', true))) return;
  await DEL('/rootfolder/' + b.dataset.id); S.roots = await GET('/rootfolder'); refreshPage();
};

/* ================================================================ profiles */
page(/^\/settings\/profiles$/, async (m, el) => {
  const [qp, mp] = await Promise.all([GET('/qualityprofile'), GET('/metadataprofile')]);
  S.profiles = qp; S.mprofiles = mp;
  const qt = id => (S.qdefs.find(q => q.id === id) || {}).title || id;
  el.innerHTML = '<div class="page"><h1>Profiles</h1>' +
    '<h2>Quality profiles</h2><p class="muted">Which qualities are acceptable, and the cutoff at which Audarr stops looking for upgrades.</p><div class="cards">' +
    qp.map(p => '<div class="card" data-act="qp-edit" data-id="' + p.id + '"><b>' + esc(p.name) + '</b><div class="small muted">Cutoff: ' + esc(qt(p.cutoff)) + (p.upgrade_allowed ? ' · upgrades on' : ' · no upgrades') + '</div><div class="tags">' + p.items.slice().reverse().map(i => qpill(i, qt(i))).join('') + '</div></div>').join('') +
    '<div class="card add" data-act="qp-edit" data-id="">+</div></div>' +
    '<h2>Metadata profiles</h2><p class="muted">Which MusicBrainz release types count as albums for an artist. This is how you get <i>one entry per real album</i> instead of every compilation, live bootleg and single.</p><div class="cards">' +
    mp.map(p => '<div class="card" data-act="mp-edit" data-id="' + p.id + '"><b>' + esc(p.name) + '</b><div class="small muted">' + esc(p.primary_types.join(', ')) + '</div><div class="tags">' + p.secondary_types.map(s => '<span class="pill">' + esc(s) + '</span>').join('') + '</div></div>').join('') +
    '<div class="card add" data-act="mp-edit" data-id="">+</div></div></div>';
});
ACT['qp-edit'] = b => {
  const p = S.profiles.find(x => x.id === +b.dataset.id) || { name: '', items: ['flac', 'flac-24'], cutoff: 'flac', upgrade_allowed: 1 };
  const defs = S.qdefs.slice().reverse().filter(q => q.id !== 'unknown');
  const m = modal(p.id ? 'Edit quality profile' : 'Add quality profile', formHtml([{ k: 'name', label: 'Name' }, { k: 'upgrade_allowed', label: 'Upgrades allowed', type: 'checkbox', help: 'Replace files with better quality until the cutoff is reached.' }], p) +
    '<div class="form" style="margin-top:14px"><label>Qualities</label><div class="field"><div class="col" style="gap:4px">' + defs.map(q => '<label class="chk"><input type="checkbox" data-q="' + q.id + '" ' + (p.items.includes(q.id) ? 'checked' : '') + '> ' + qpill(q.id, q.title) + '</label>').join('') +
    '</div><div class="help">Higher in the list = better.</div></div><label>Cutoff</label><div class="field"><select id="qpcut">' + defs.map(q => '<option value="' + q.id + '" ' + (q.id === p.cutoff ? 'selected' : '') + '>' + esc(q.title) + '</option>').join('') + '</select><div class="help">Once an album reaches this quality, Audarr stops upgrading it.</div></div></div>',
    { footer: (p.id ? '<button class="btn danger" data-del style="margin-right:auto">Delete</button>' : '') + '<button class="btn" data-close>Cancel</button><button class="btn primary" data-ok>Save</button>' });
  m.querySelector('[data-ok]').onclick = async () => {
    const v = readForm(m);
    const items = S.qdefs.map(q => q.id).filter(id => $('input[data-q="' + id + '"]', m) && $('input[data-q="' + id + '"]', m).checked);
    const body = { name: v.name, upgrade_allowed: v.upgrade_allowed, items: items, cutoff: $('#qpcut', m).value };
    if (p.id) await PUT('/qualityprofile/' + p.id, body); else await POST('/qualityprofile', body);
    closeModal(m); toast('Saved'); S.profiles = null; await loadShared(true); refreshPage();
  };
  const d = m.querySelector('[data-del]');
  if (d) d.onclick = async () => { await DEL('/qualityprofile/' + p.id); closeModal(m); await loadShared(true); refreshPage(); };
};
const PRIM = ['Album', 'EP', 'Single', 'Broadcast', 'Other'];
const SEC = ['Studio', 'Compilation', 'Soundtrack', 'Spokenword', 'Interview', 'Audiobook', 'Audio drama', 'Live', 'Remix', 'DJ-mix', 'Mixtape/Street', 'Demo', 'Field recording'];
const STATS = ['Official', 'Promotion', 'Bootleg', 'Pseudo-Release'];
ACT['mp-edit'] = b => {
  const p = S.mprofiles.find(x => x.id === +b.dataset.id) || { name: '', primary_types: ['Album'], secondary_types: ['Studio'], release_statuses: ['Official'] };
  const box = (list, sel, grp) => '<div class="row wrap" style="gap:6px 18px">' + list.map(x => '<label class="chk"><input type="checkbox" data-g="' + grp + '" value="' + esc(x) + '" ' + (sel.includes(x) ? 'checked' : '') + '> ' + esc(x) + '</label>').join('') + '</div>';
  const m = modal(p.id ? 'Edit metadata profile' : 'Add metadata profile', formHtml([{ k: 'name', label: 'Name' }], p) +
    '<div class="form" style="margin-top:14px"><label>Primary types</label><div class="field">' + box(PRIM, p.primary_types, 'p') + '</div>' +
    '<label>Secondary types</label><div class="field">' + box(SEC, p.secondary_types, 's') + '<div class="help">"Studio" means a release group with <i>no</i> secondary type — a normal album.</div></div>' +
    '<label>Release statuses</label><div class="field">' + box(STATS, p.release_statuses, 'r') + '<div class="help">An album is included only if at least one of its releases has one of these statuses (Official = no bootleg-only albums).</div></div></div>',
    { footer: (p.id ? '<button class="btn danger" data-del style="margin-right:auto">Delete</button>' : '') + '<button class="btn" data-close>Cancel</button><button class="btn primary" data-ok>Save</button>' });
  m.querySelector('[data-ok]').onclick = async () => {
    const pick = g => $$('input[data-g="' + g + '"]:checked', m).map(i => i.value);
    const body = { name: readForm(m).name, primary_types: pick('p'), secondary_types: pick('s'), release_statuses: pick('r') };
    if (!body.primary_types.length) { toast('Pick at least one primary type', 'warn'); return; }
    if (p.id) await PUT('/metadataprofile/' + p.id, body); else await POST('/metadataprofile', body);
    closeModal(m); toast('Saved — artists using it will refresh on their next update'); await loadShared(true); refreshPage();
  };
  const d = m.querySelector('[data-del]');
  if (d) d.onclick = async () => { await DEL('/metadataprofile/' + p.id); closeModal(m); await loadShared(true); refreshPage(); };
};

/* ================================================================ indexers */
page(/^\/settings\/indexers$/, async (m, el) => {
  const ixs = await GET('/indexer');
  el.innerHTML = '<div class="page"><h1>Indexers</h1><p class="muted">Newznab (Usenet) and Torznab (torrent) indexers. To use indexers you manage in Prowlarr, add each one with its Prowlarr proxy URL (<span class="mono">http://prowlarr:9696/&lt;id&gt;</span>) — or let Audarr import them all.</p>' +
    '<div class="cards">' + ixs.map(i => '<div class="card" data-act="ix-edit" data-id="' + i.id + '"><b>' + esc(i.name) + '</b><div class="small muted mono ellipsis">' + esc(i.settings.url || '') + '</div><div class="tags">' +
      (i.enabled ? '' : '<span class="pill err">disabled</span>') + (i.rss ? '<span class="pill ok">RSS</span>' : '') + (i.search ? '<span class="pill ok">Search</span>' : '') + '<span class="pill">priority ' + i.priority + '</span></div></div>').join('') +
    '<div class="card add" data-act="ix-edit" data-id="">+</div></div><h2>Import from Prowlarr</h2><div class="section">' + formHtml([{ k: 'url', label: 'Prowlarr URL', ph: 'http://192.168.1.10:9696' }, { k: 'api_key', label: 'Prowlarr API key', type: 'password' }]) +
    '<div class="formact"><button class="btn" data-act="ix-prowlarr">' + icon('import', 16) + ' Import indexers</button></div></div></div>';
  window._ixs = ixs;
});
function testBtn(act) { return '<button class="btn" data-act="' + act + '" style="margin-right:auto">' + icon('check', 16) + ' Test</button>'; }
ACT['ix-edit'] = b => {
  const i = (window._ixs || []).find(x => x.id === +b.dataset.id) || { name: '', kind: 'newznab', enabled: 1, rss: 1, search: 1, priority: 25, settings: { url: '', api_path: '/api', api_key: '', categories: [3000, 3010, 3040], music_search: true } };
  const v = Object.assign({}, i, flat({ settings: i.settings }));
  v['settings.categories'] = (i.settings.categories || []).join(', ');
  const m = modal(i.id ? 'Edit indexer' : 'Add indexer (Newznab)', formHtml([
    { k: 'name', label: 'Name' }, { k: 'kind', label: 'Protocol', type: 'select', options: [['newznab','Usenet (Newznab)'],['torznab','Torrent (Torznab)']] }, { k: 'enabled', label: 'Enabled', type: 'checkbox' }, { k: 'rss', label: 'Enable RSS', type: 'checkbox', help: 'Grab wanted albums as they are posted.' }, { k: 'search', label: 'Enable search', type: 'checkbox' },
    { k: 'settings.url', label: 'URL', ph: 'https://api.nzbgeek.info  or  http://prowlarr:9696/1' }, { k: 'settings.api_path', label: 'API path', ph: '/api' },
    { k: 'settings.api_key', label: 'API key', type: 'password' }, { k: 'settings.categories', label: 'Categories', help: 'Newznab audio categories: 3000 Audio, 3010 MP3, 3040 Lossless.' },
    { k: 'settings.music_search', label: 'Use music search (t=music)', type: 'checkbox', help: 'Artist+album search; Audarr falls back to plain search when unsupported.' },
    { k: 'priority', label: 'Priority', type: 'number', help: '1 (highest) – 50. Used to break ties between equal releases.' }
  ], v), { footer: (i.id ? '<button class="btn danger" data-del>Delete</button>' : '') + testBtn('ix-test') + '<button class="btn" data-close>Cancel</button><button class="btn primary" data-ok>Save</button>' });
  const body = () => { const f = readForm(m); f.settings.categories = String(f.settings.categories || '').split(',').map(x => parseInt(x, 10)).filter(Boolean); return f; };
  m._body = body;
  m.querySelector('[data-ok]').onclick = async () => { const f = body(); if (i.id) await PUT('/indexer/' + i.id, f); else await POST('/indexer', f); closeModal(m); toast('Saved'); refreshPage(); };
  const d = m.querySelector('[data-del]'); if (d) d.onclick = async () => { await DEL('/indexer/' + i.id); closeModal(m); refreshPage(); };
};
ACT['ix-test'] = async b => {
  const m = b.closest('.overlay'); b.disabled = true;
  try { const r = await POST('/indexer/test', m._body()); toast('Indexer OK — ' + r.rss_items + ' recent audio posts' + (r.music_search ? ', music search supported' : '')); }
  catch (e) { toast('Test failed: ' + e.message, 'err'); } finally { b.disabled = false; }
};
ACT['ix-prowlarr'] = async b => {
  const v = readForm(b.closest('.page'));
  const r = await POST('/prowlarr/import', v);
  toast(r.added.length ? 'Added: ' + r.added.join(', ') : 'Nothing new to add', r.added.length ? '' : 'info'); refreshPage();
};

const rpcClients={
  transmission:['Transmission',9091,'/transmission/rpc'],
  deluge:['Deluge',8112,'/json'],
  rtorrent:['rTorrent',80,'/RPC2'],
  aria2:['aria2',6800,'/jsonrpc']
};
function clientName(kind) {
  return rpcClients[kind]?.[0]||({nzbget:'NZBGet',sabnzbd:'SABnzbd',qbittorrent:'qBittorrent'})[kind]||kind;
}
function downloadFlow(clients, indexers, soul, plugins, cfg) {
  const search = cfg.search || {};
  const steps = [], notes = [];
  const library = cfg.host?.library_only;
  if (!library) {
    for (const source of search.source_priority || ['usenet','torrent','soulseek']) {
      if (source === 'soulseek') {
        if (!soul.enabled || !soul.api_key_set) notes.push('Soulseek skipped — disabled or not configured');
        else if (!search.automatic_soulseek) notes.push('Soulseek — manual only');
        else steps.push(['Soulseek', 'slskd · individual tracks']);
        continue;
      }
      const torrent = source === 'torrent', label = torrent ? 'Torrent' : 'Usenet';
      const providers = indexers?.filter(x => x.enabled && x.search && (x.kind === 'torznab') === torrent);
      const client = clients.filter(x => x.enabled && (torrent ? ['qbittorrent', ...Object.keys(rpcClients)] : ['nzbget','sabnzbd']).includes(x.kind))
        .sort((a,b) => a.priority-b.priority || a.id-b.id)[0];
      if (!providers) continue;
      if (!providers.length) notes.push(label + ' skipped — no search indexer');
      else steps.push([label, providers.map(x => x.name).join(', ') + ' → ' + (client?.name || 'No enabled client')]);
    }
    if (!indexers) notes.push('Indexer settings unavailable. Search order may be incomplete.');
    if (plugins?.some(p => p.name === 'YouTube' && p.available && p.enabled)) notes.push('YouTube — manual only');
  }
  const hint = library ? 'Automatic downloads are off in Library Only mode.' :
    !steps.length ? 'No automatic sources found.' :
    'Automatic album searches stop at the first successful grab.' +
    (steps.length > 1 ? ' If nothing is queued, Audarr tries the next source.' : '');
  return '<section class="section dl-flow"><div class="dl-head"><h3>Download flow</h3><a href="#/settings/search">Search settings ↗</a></div>' +
    '<p class="small muted">' + hint + '</p>' +
    (steps.length ? '<ol>' + steps.map(([title, detail], i) => '<li><span>' + (i+1) + '</span><div><b>' +
      esc(title) + '</b><div class="small muted">' + esc(detail) + '</div></div></li>').join('') + '</ol>' : '') +
    notes.map(n => '<span class="small muted dl-note">' + esc(n) + '</span>').join('') + '</section>';
}
/* ================================================================ download clients */
page(/^\/settings\/clients$/, async (m, el) => {
  const [cl, maps, soul, indexers, plugins] = await Promise.all([GET('/downloadclient'), GET('/remotepathmapping'), GET('/soulseek'), GET('/indexer').catch(() => null), GET('/downloadplugins').catch(() => null)]);
  const slots = soul.effective_slots === 2147483647 ? 'Unlimited slots' : soul.effective_slots + ' slots';
  const soulCard = soul.api_key_set ? '<button type="button" class="card" data-act="soulseek-settings"><b>Soulseek (slskd)</b><span class="small muted">' +
    esc(slots) + ' · ' + (soul.slot_mode==='manual'?'Manual':soul.detected_slots?'Automatic':'Fallback') +
    '</span><span class="tags">' + (soul.enabled?'<span class="pill ok">enabled</span>':'<span class="pill err">disabled</span>') + '</span></button>' : '';
  const c = S.config.download;
  settingsPage(el, 'Download Clients', '',
    downloadFlow(cl, indexers, soul, plugins, S.config) +
    (cl.some(x => x.kind==='qbittorrent' || rpcClients[x.kind]) ? '<p class="muted small">Torrent imports copy files into the library. Set seeding limits in your client. rTorrent and aria2 retain source files after job removal.</p>' : '') +
    '<div class="cards" style="margin-bottom:20px">' + cl.map(x => '<div class="card" data-act="dc-edit" data-id="' + x.id + '"><b>' + esc(x.name) + '</b><div class="small muted">' + esc(clientName(x.kind)) + ' · ' + esc(x.settings.host + ':' + x.settings.port) + (rpcClients[x.kind] ? '' : ' · category ' + esc(x.settings.category || '')) + '</div><div class="tags">' + (x.enabled ? '<span class="pill ok">enabled</span>' : '<span class="pill err">disabled</span>') + '</div></div>').join('') +
    soulCard + '<div class="card add" data-act="dc-edit" data-id="">+</div></div>' +
    '<div class="section"><h3>Additional music sources</h3><p class="muted small">Install and manage optional providers from the Plugins menu. Google sign-in remains read-only.</p><a class="btn" href="#/plugins">Open Plugins manager</a></div>' +
    '<div class="section"><h3>Completed download handling</h3>' + formHtml(pref('download', [
      { k: 'enable_completed_handling', label: 'Enable', type: 'checkbox', help: 'Import finished downloads automatically.' },
      { k: 'remove_completed', label: 'Remove completed', type: 'checkbox', help: 'Delete the job (and leftovers) from the client after a successful import.' },
      { k: 'check_interval_s', label: 'Check interval (seconds)', type: 'number' },
      { k: 'min_track_match', label: 'Minimum track match', type: 'number', help: 'Fraction (0–1) of the album\'s tracks a download must match to import automatically. Stops wrong albums, singles and TV rips.' },
      { k: 'min_tracks_for_album', label: 'Minimum files for an album', type: 'number' }
    ]), flat({ download: c })) + '</div>' +
    '<div class="section"><h3>Failed download handling</h3>' + formHtml(pref('download', [
      { k: 'redownload_failed', label: 'Redownload', type: 'checkbox', help: 'Blocklist the failed release and search for another one.' },
      { k: 'remove_failed', label: 'Remove failed', type: 'checkbox' }
    ]), flat({ download: c })) + '</div>' +
    '<div class="section"><h3>Remote path mappings</h3><p class="muted small">Only needed when the download client reports paths Audarr can\'t see (different container mounts). Example: client says <span class="mono">/downloads/Music</span>, Audarr sees <span class="mono">/data/downloads/Music</span>.</p>' +
    (maps.length ? '<div class="tablewrap" style="margin-bottom:10px"><table class="t"><thead><tr><th>Host</th><th>Remote path</th><th>Local path</th><th></th></tr></thead><tbody>' + maps.map(x => '<tr><td>' + esc(x.host) + '</td><td class="mono">' + esc(x.remote_path) + '</td><td class="mono">' + esc(x.local_path) + '</td><td class="act"><button class="iconbtn" data-act="rpm-del" data-id="' + x.id + '">' + icon('trash') + '</button></td></tr>').join('') + '</tbody></table></div>' : '') +
    '<button class="btn" data-act="rpm-add">' + icon('add', 16) + ' Add mapping</button></div>');
  window._cl = cl;
  ACT['set-save'] = () => saveSection('download', el);
});
ACT['dc-edit'] = b => {
  const x = (window._cl || []).find(c => c.id === +b.dataset.id);
  if (b.dataset.id==='-1') return ACT['soulseek-settings']();
  const pick = kind => {
    if (kind==='soulseek') return ACT['soulseek-settings']();
    const i = x || { name: clientName(kind), kind: kind, enabled: 1, priority: 1, settings: { host: 'localhost', port: rpcClients[kind]?.[1] || (kind === 'nzbget' ? 6789 : 8080), category: kind === 'nzbget' ? 'Music' : 'music' } };
    const rpc=rpcClients[i.kind];
    const v = Object.assign({}, i, flat({ settings: i.settings }));
    const fields = [{ k: 'name', label: 'Name' }, { k: 'enabled', label: 'Enabled', type: 'checkbox' }, { k: 'settings.host', label: 'Host' }, { k: 'settings.port', label: 'Port', type: 'number' },
      { k: 'settings.ssl', label: 'Use SSL', type: 'checkbox' }, { k: 'settings.url_base', label: rpc?'RPC path':'URL base', ph: rpc?rpc[2]:'usually empty',help:rpc?(i.kind==='rtorrent'?'Use an HTTP XML-RPC endpoint, not the raw SCGI port.':i.kind==='deluge'?'Connect Deluge Web to its daemon first.':'Leave blank for the default endpoint.') : '' }]
      .concat(['aria2','deluge'].includes(i.kind)?[{k:'settings.password',type:'password',label:i.kind==='aria2'?'RPC secret':'Deluge Web password'}]:i.kind !== 'sabnzbd' ? [{ k: 'settings.username', label: 'Username' }, { k: 'settings.password', label: 'Password', type: 'password' }] : [{ k: 'settings.api_key', label: 'API key', type: 'password' }])
      .concat(rpc?[]:[{ k: 'settings.category', label: 'Category', help: 'Keeps music separate from other downloads.' }])
      .concat(rpc || i.kind === 'qbittorrent' ? [] : [{ k: 'settings.priority', label: 'Client priority', type: 'number', help: 'Job priority inside the client (NZBGet: -100…900, SAB: -100 default).' }, { k: 'settings.add_paused', label: 'Add paused', type: 'checkbox' }])
      .concat([{ k: 'priority', label: 'Order', type: 'number', help: 'The lowest-numbered compatible enabled client is used.' }]);
    const m = modal((x ? 'Edit ' : 'Add ') + (clientName(i.kind)), formHtml(fields, v), { footer: (x ? '<button class="btn danger" data-del>Delete</button>' : '') + testBtn('dc-test') + '<button class="btn" data-close>Cancel</button><button class="btn primary" data-ok>Save</button>' });
    m._body = () => Object.assign(readForm(m), { kind: i.kind });
    m.querySelector('[data-ok]').onclick = async () => { const f = m._body(); if (x) await PUT('/downloadclient/' + x.id, f); else await POST('/downloadclient', f); closeModal(m); toast('Saved'); refreshPage(); };
    const d = m.querySelector('[data-del]'); if (d) d.onclick = async () => { await DEL('/downloadclient/' + x.id); closeModal(m); refreshPage(); };
  };
  if (x) return pick(x.kind);
  const options = [
    ['nzbget','NZ','Usenet','usenet'],
    ['sabnzbd','SAB','Usenet','usenet'],
    ['qbittorrent','qB','Torrent','torrent'],
    ['transmission','Tr','Torrent','torrent'],
    ['deluge','De','Torrent','torrent'],
    ['rtorrent','rT','Torrent','torrent'],
    ['aria2','a2','Torrent','torrent'],
    ['soulseek','Sl','Peer-to-peer','peer']
  ];
  const cards = options.map(([key,mark,description,group]) => {
    const name = key==='soulseek'?'Soulseek (slskd)':clientName(key);
    return '<button type="button" class="card client-choice" data-k="'+key+'" data-group="'+group+'">' +
      '<span class="client-mark" aria-hidden="true">'+mark+'</span>' +
      '<span class="client-copy"><b>'+name+'</b><span>'+description+'</span></span>' +
      '<span class="client-next" aria-hidden="true">'+icon('chevron',16)+'</span></button>';
  });
  const m = modal('Add download client', '<div class="client-choices">'+cards.join('')+'</div>', {cls:'client-picker'});
  $$('.card', m).forEach(c => c.onclick = () => { closeModal(m); pick(c.dataset.k); });
};
ACT['dc-test'] = async b => {
  const m = b.closest('.overlay'); b.disabled = true;
  try { const r = await POST('/downloadclient/test', m._body()); toast('Connected — version ' + r.version + (r.warning ? ' · ' + r.warning : ''), r.warning ? 'warn' : ''); }
  catch (e) { toast('Test failed: ' + e.message, 'err'); } finally { b.disabled = false; }
};
ACT['rpm-add'] = () => {
  const m = modal('Add remote path mapping', formHtml([{ k: 'host', label: 'Host', help: 'The download client host as entered above (or * for any).' }, { k: 'remote_path', label: 'Remote path', ph: '/downloads' }, { k: 'local_path', label: 'Local path', type: 'path' }]),
    { footer: '<button class="btn" data-close>Cancel</button><button class="btn primary" data-ok>Save</button>' });
  m.querySelector('[data-ok]').onclick = async () => { await POST('/remotepathmapping', readForm(m)); closeModal(m); refreshPage(); };
};
ACT['rpm-del'] = async b => { await DEL('/remotepathmapping/' + b.dataset.id); refreshPage(); };

/* ================================================================ search settings */
page(/^\/settings\/search$/, async (m, el) => {
  settingsPage(el, 'Search', 'How Audarr finds and judges releases.', '<div class="section">' + formHtml(pref('search', [
    { k: 'source_priority', label: 'Source order', type: 'list', help: 'List each source once, in order: usenet, torrent, soulseek. Audarr tries the next source when the previous one has no suitable match. RSS results also check preferred sources first.' },
    { k: 'automatic_soulseek', label: 'Use Soulseek in automatic searches', type: 'checkbox', help: 'Off by default. When enabled, automatic searches can download suggested matches through your configured Soulseek service.' },
    { k: 'search_on_add', label: 'Search when adding an artist', type: 'checkbox' },
    { k: 'rss_interval_min', label: 'RSS sync interval (minutes)', type: 'number', help: '0 disables RSS.' },
    { k: 'missing_search_interval_h', label: 'Missing album search (hours)', type: 'number', help: 'Periodic search for missing albums and cutoff upgrades. 0 disables it.' },
    { k: 'max_grabs_per_run', label: 'Max grabs per run', type: 'number' },
    { k: 'min_size_mb', label: 'Minimum release size (MB)', type: 'number', help: 'Smaller posts are covers, cue sheets and single tracks.' },
    { k: 'max_size_mb', label: 'Maximum release size (MB)', type: 'number' },
    { k: 'reject_words', label: 'Rejected words', type: 'list', help: 'Releases containing any of these are skipped.' },
    { k: 'required_words', label: 'Required words', type: 'list' }
  ]), flat({ search: S.config.search })) + '</div>' +
  '<div class="section"><h3>What Audarr always rejects</h3><ul class="muted small" style="margin:0;padding-left:18px;line-height:1.8"><li>TV episodes / video rips named like albums (S01E06, 1x06, 1080p, WEB-DL, documentaries)</li><li>Singles, lone tracks ("07-artist-title"), single audio files, "feat." appearances on another artist\'s song</li><li>Various-artists compilations, discographies, box sets and best-ofs (unless that is the album)</li><li>Another album by the same artist, or a different artist with a similar title</li><li>Executables / password-protected posts (malware)</li><li>Anything filed by the indexer under Movies or TV</li></ul></div>');
  ACT['set-save'] = () => saveSection('search', el);
});

/* ================================================================ connect */
page(/^\/settings\/connect$/, async (m, el) => {
  const ns = await GET('/notification');
  el.innerHTML = '<div class="page"><h1>Connect</h1><p class="muted">Tell other apps when Audarr grabs, imports or fails.</p><div class="cards">' +
    ns.map(n => '<div class="card" data-act="n-edit" data-id="' + n.id + '"><b>' + esc(n.name) + '</b><div class="small muted">' + esc(n.kind) + '</div><div class="tags">' + (n.on_grab ? '<span class="pill">grab</span>' : '') + (n.on_import ? '<span class="pill">import</span>' : '') + (n.on_failure ? '<span class="pill">failure</span>' : '') + (n.enabled ? '' : '<span class="pill err">disabled</span>') + '</div></div>').join('') +
    '<div class="card add" data-act="n-edit" data-id="">+</div></div></div>';
  window._ns = ns;
});
ACT['n-edit'] = b => {
  const x = (window._ns || []).find(n => n.id === +b.dataset.id);
  const pick = kind => {
    const n = x || { name: kind === 'plex' ? 'Plex' : 'Webhook', kind: kind, enabled: 1, on_grab: kind !== 'plex' ? 1 : 0, on_import: 1, on_failure: kind !== 'plex' ? 1 : 0, settings: {} };
    const v = Object.assign({}, n, flat({ settings: n.settings }));
    const fields = [{ k: 'name', label: 'Name' }, { k: 'enabled', label: 'Enabled', type: 'checkbox' }, { k: 'on_grab', label: 'On grab', type: 'checkbox' }, { k: 'on_import', label: 'On import', type: 'checkbox' }, { k: 'on_failure', label: 'On failure', type: 'checkbox' }]
      .concat(n.kind === 'plex' ? [{ k: 'settings.url', label: 'Plex URL', ph: 'http://192.168.1.10:32400' }, { k: 'settings.token', label: 'Plex token', type: 'password', help: 'Refreshes your Plex music libraries after each import.' }]
        : [{ k: 'settings.url', label: 'URL' }, { k: 'settings.method', label: 'Method', type: 'select', options: [['POST', 'POST'], ['PUT', 'PUT']] }, { k: 'settings.auth_header', label: 'Authorization header', type: 'password', ph: 'optional, e.g. Bearer abc…' }]);
    const m = modal((x ? 'Edit ' : 'Add ') + esc(n.kind === 'plex' ? 'Plex' : 'Webhook'), formHtml(fields, v), { footer: (x ? '<button class="btn danger" data-del>Delete</button>' : '') + testBtn('n-test') + '<button class="btn" data-close>Cancel</button><button class="btn primary" data-ok>Save</button>' });
    m._body = () => Object.assign(readForm(m), { kind: n.kind });
    m.querySelector('[data-ok]').onclick = async () => { const f = m._body(); if (x) await PUT('/notification/' + x.id, f); else await POST('/notification', f); closeModal(m); toast('Saved'); refreshPage(); };
    const d = m.querySelector('[data-del]'); if (d) d.onclick = async () => { await DEL('/notification/' + x.id); closeModal(m); refreshPage(); };
  };
  if (x) return pick(x.kind);
  const m = modal('Add connection', '<div class="cards"><div class="card" data-k="webhook"><b>Webhook</b><span class="small muted">JSON to any URL</span></div><div class="card" data-k="plex"><b>Plex Media Server</b><span class="small muted">library refresh</span></div></div>');
  $$('.card', m).forEach(c => c.onclick = () => { closeModal(m); pick(c.dataset.k); });
};
ACT['n-test'] = async b => {
  const m = b.closest('.overlay');
  try { const r = await POST('/notification/test', m._body()); toast('Test sent' + (r && r.music_libraries ? ' — music libraries: ' + (r.music_libraries.join(', ') || 'none') : '')); }
  catch (e) { toast('Test failed: ' + e.message, 'err'); }
};

/* ================================================================ metadata */
page(/^\/settings\/metadata$/, async (m, el) => {
  const md = S.config.metadata || {}, mirror = !/musicbrainz\.org/.test(md.musicbrainz_url || '');
  const GUIDE = 'https://github.com/apristel/audarr/blob/main/docs/musicbrainz-mirror.md';
  settingsPage(el, 'Metadata', 'Audarr reads artists, albums and tracklists from MusicBrainz.',
    '<h2 style="margin-top:0">Where Audarr gets music data</h2><div class="ldopts mbsrc">' +
      '<label class="ldopt"><input type="radio" name="mbsrc" value="public" ' + (mirror ? '' : 'checked') + '><span><b>Public MusicBrainz</b> <span class="pill">default</span><br>' +
        '<span class="muted small">Nothing to set up. MusicBrainz asks apps to make at most <b>one request per second</b>, so adding a big artist or refreshing a large library takes minutes instead of seconds.</span></span></label>' +
      '<label class="ldopt"><input type="radio" name="mbsrc" value="mirror" ' + (mirror ? 'checked' : '') + '><span><b>My own MusicBrainz mirror</b> <span class="pill ok">fast</span><br>' +
        '<span class="muted small">Instant, unlimited lookups from a copy of MusicBrainz on your own server. A one-time setup: about 100 GB of disk and a few hours of importing. ' +
        '<a href="' + GUIDE + '" target="_blank" rel="noopener">How to set one up</a> — there\'s a script that does it for you.</span></span></label></div>' +
    '<div id="mbmirror" class="section" style="margin-top:12px;' + (mirror ? '' : 'display:none') + '">' +
      formHtml([{ k: 'mirror_url', label: 'Mirror address', ph: 'http://192.168.1.10:5000', def: mirror ? (md.musicbrainz_url || '').replace(/\/ws\/2\/?$/, '') : '',
                  help: 'The computer running musicbrainz-docker and its web port (usually 5000). Audarr adds /ws/2 itself.' }]) +
      '<div class="formact"><button class="btn" data-act="mb-check">' + icon('search', 16) + ' Check mirror</button> <button class="btn primary" data-act="mb-use">' + icon('check', 16) + ' Use this mirror</button></div>' +
      '<div id="mbres" style="margin-top:10px"></div></div>' +
    '<details style="margin-top:22px"><summary style="cursor:pointer;font-weight:600">Advanced</summary><div class="section" style="margin-top:10px">' + formHtml(pref('metadata', [
      { k: 'musicbrainz_url', label: 'MusicBrainz API', ph: 'https://musicbrainz.org/ws/2', help: 'Set for you by the choice above.' },
      { k: 'musicbrainz_rate_limit', label: 'Requests per second', type: 'number', help: 'Public server: 1. Your own mirror: 0 (unlimited).' },
      { k: 'musicbrainz_search_url', label: 'Artist search API', help: 'Mirrors without a search index keep using the public server for search (a few requests when you add an artist).' },
      { k: 'search_rate_limit', label: 'Search requests per second', type: 'number' },
      { k: 'refresh_interval_h', label: 'Refresh artists every (hours)', type: 'number' },
      { k: 'use_deezer_images', label: 'Artist photos from Deezer', type: 'checkbox', help: 'MusicBrainz has no artist images; Deezer\'s are free and need no key.' },
      { k: 'use_wikipedia_overview', label: 'Artist biography from Wikipedia', type: 'checkbox' }
    ]), flat({ metadata: md })) + '<div class="formact"><button class="btn" data-act="md-test">' + icon('check', 16) + ' Test</button></div></div></details>');
  ACT['set-save'] = () => saveSection('metadata', el);
  el.querySelectorAll('input[name=mbsrc]').forEach(r => r.onchange = async () => {
    const v = el.querySelector('input[name=mbsrc]:checked').value;
    $('#mbmirror').style.display = v === 'mirror' ? '' : 'none';
    if (v === 'public' && mirror) {
      try { S.config.metadata = await POST('/metadata/public'); toast('Back to the public MusicBrainz server'); refreshPage(); }
      catch (e) { toast(e.message, 'err'); }
    }
  });
});
async function mbCheck(use) {
  const url = $('#f_mirror_url').value, box = $('#mbres');
  box.innerHTML = '<span class="muted"><span class="spin"></span> ' + (use ? 'Checking and switching…' : 'Checking…') + '</span>';
  try {
    const r = await POST('/metadata/check', { url: url, use: !!use });
    box.innerHTML = '<div class="notice ok">' + icon('ok') + '<div><b>That\'s a working MusicBrainz mirror</b> — answered in ' + r.ms + ' ms.' +
      (r.search ? ' It has a search index, so artist search uses it too.' : ' It has no search index, so artist search keeps using the public server (only when you add an artist).') +
      (r.saved ? '<br><b>Audarr now uses it.</b>' : '') + '</div></div>';
    if (r.saved) { S.config = await GET('/config'); toast('Using your MusicBrainz mirror'); }
  } catch (e) {
    box.innerHTML = '<div class="notice err">' + icon('warn') + '<div>' + esc(e.message) + '<br><span class="muted small">Not set up yet? See <a href="https://github.com/apristel/audarr/blob/main/docs/musicbrainz-mirror.md" target="_blank" rel="noopener">the mirror guide</a>.</span></div></div>';
  }
}
ACT['mb-check'] = () => mbCheck(false);
ACT['mb-use'] = () => mbCheck(true);
ACT['md-test'] = async () => {
  try { const r = await POST('/metadata/test'); toast('MusicBrainz OK — lookup ' + r.lookup_ms + ' ms, search ' + r.search_ms + ' ms'); }
  catch (e) { toast('Test failed: ' + e.message, 'err'); }
};

/* ================================================================ general */
page(/^\/settings\/general$/, async (m, el) => {
  const h = S.config.host;
  settingsPage(el, 'General', '',
    '<div class="section"><h3>How you use Audarr</h3><p class="muted">Organize and play the music you already own, or manage downloads too. <a href="#/settings/library-mode">Customize Library Only features</a></p>' + formHtml(pref('host', [{k:'library_only',label:'Library Only mode',type:'checkbox',help:'Keep importing, organization, metadata, artwork and playback. Optional pages are hidden by default; choose them in Settings → Library Only. Enabled Buddies remains available for shared library search and manual copies. Usenet controls and indexer/client checks are paused; existing external downloads are not cancelled.'}]),flat({host:h})) + '</div>' +
    '<div class="section"><h3>Host</h3>' + formHtml(pref('host', [
      { k: 'instance_name', label: 'Instance name' }, { k: 'port', label: 'Port', type: 'number', help: 'Restart Audarr to apply.' },
      { k: 'url_base', label: 'URL base', ph: 'e.g. /audarr for a reverse proxy', help: 'Restart to apply.' }, { k: 'bind', label: 'Bind address' },
      { k: 'update_check', label: 'Check for updates', type: 'checkbox', help: 'Once a day Audarr asks GitHub (anonymously, nothing about you is sent) whether a newer version is out, and tells you under System › Updates.' }
    ]), flat({ host: h })) + '</div>' +
    '<div class="section"><h3>Security</h3>' + formHtml(pref('host', [
      { k: 'auth_method', label: 'Authentication', type: 'select', options: [['forms', 'Login page'], ['basic', 'Basic (browser popup)'], ['none', 'None']] },
      { k: 'auth_required', label: 'Authentication required', type: 'select', options: [['disabled_for_local', 'Not for local (LAN) addresses'], ['enabled', 'Always']], help: 'Behind a reverse proxy (Cloudflare, IIS, nginx) Audarr uses the forwarded visitor address, so outside visitors always have to log in. Without a password Audarr only answers on your home network.' },
      { k: 'username', label: 'Username' },
      { k: 'password', label: 'Password', type: 'password', ph: h.password_set ? '•••••••• (unchanged)' : 'not set', help: h.password_set ? 'Leave empty to keep the current password.' : 'Login is not enforced until a password is set.' },
      { k: 'api_key', label: 'API key', ro: true, extra: '<div class="row" style="margin-top:6px"><button class="btn sm" type="button" data-act="key-copy">' + icon('copy', 14) + ' Copy</button><button class="btn sm" type="button" data-act="key-new">' + icon('refresh', 14) + ' Regenerate</button></div>', help: 'For other apps: send it as the X-Api-Key header (or ?apikey=).' }
    ]), flat({ host: h })) + '</div>' +
    twoFactorPanel(h) +
    '<div class="section"><h3>Music Assistant</h3><p class="muted">Connect your library and saved mixtapes to Music Assistant on your local network. The connection can browse and play music. <a href="#/help/music-assistant">Setup guide</a></p><p>'+(h.music_assistant_connected?'Connection key is active.':'No connection key is active.')+'</p><button class="btn" type="button" data-act="ma-key">'+(h.music_assistant_connected?'Replace connection key':'Create connection key')+'</button> '+(h.music_assistant_connected?'<button class="btn" type="button" data-act="ma-revoke">Disconnect</button>':'')+'<div id="ma-key-result"></div></div>' +
    '<div class="section"><h3>Audarr Buddies</h3><p class="muted">Share music with people you invite. Both servers connect outward through an encrypted relay; no router changes are needed. Each buddy sees only the artists you choose. Copies are always manual.</p>' +
    formHtml(pref('buddies', [{k:'enabled',label:'Enable Audarr Buddies',type:'checkbox',help:'Off by default. The Buddies tab appears only while enabled. Turning this off closes buddy connections and pauses transfers.'}]), flat({buddies:S.config.buddies || {}})) +
    '<details><summary>Advanced: relay service</summary>' + formHtml(pref('buddies', [{k:'relay_url',label:'Buddy relay',help:'Both buddies must use the same trusted HTTPS relay. Your music and library stay encrypted between your instances.'}]), flat({buddies:S.config.buddies || {}})) + '</details></div>' +
    '<div class="section"><h3>Logging & backups</h3>' + formHtml(pref('host', [{ k: 'log_level', label: 'Log level', type: 'select', options: [['info', 'Info'], ['debug', 'Debug'], ['warning', 'Warning']] }]), flat({ host: h })) +
    formHtml(pref('backup', [{ k: 'interval_days', label: 'Backup every (days)', type: 'number' }, { k: 'retention_days', label: 'Keep backups (days)', type: 'number' }]), flat({ backup: S.config.backup })) + '</div>');
  ACT['set-save'] = async () => { await saveSection('host', el); const v = readForm($('.page', el)); await PUT('/config/backup', v.backup || {}); await PUT('/config/buddies', v.buddies || {}); S.config = await GET('/config'); renderNav(); pollStatus(); };
  if (h.two_factor_enabled) {
    ['auth_method','auth_required','username','password'].forEach(key=>{const field=$('[name="host.'+key+'"]',el);if(field)field.disabled=true;});
    $('.two-factor-panel',el).insertAdjacentHTML('beforeend','<p class="muted small">To change your login method, username or password, turn off 2FA with your password and a code first, then set it up again.</p>');
  }
});
ACT['key-copy'] = () => { const v = $('input[name="host.api_key"]').value; navigator.clipboard ? navigator.clipboard.writeText(v).then(() => toast('API key copied')) : prompt('API key', v); };
ACT['key-new'] = async () => {
  if (!(await confirmBox('Regenerate API key', 'Apps using the old key will stop working until you update them.', 'Regenerate', true))) return;
  await PUT('/config/host', { regenerate_api_key: true }); S.config = await GET('/config'); refreshPage();
};

/* ================================================================ ui */
page(/^\/settings\/library-mode$/, async (_m,el)=>{
  settingsPage(el,'Library Only','Organize, rename, tag, import and play your music. No indexers or download clients are required.',
    '<div class="section"><h3>Library mode</h3>'+formHtml(pref('host',[{k:'library_only',label:'Use Library Only mode',type:'checkbox',help:'Pauses Usenet acquisition and hides download-client and indexer controls. Existing settings are retained.'}]),flat({host:S.config.host}))+'</div>'+
    '<div class="section"><h3>Optional features</h3><p class="muted">These choices apply while Library Only mode is on. Disabled pages are hidden, including when you use a customized sidebar. Turning download mode back on restores normal navigation.</p>'+formHtml(pref('library_mode',[
      {k:'buddies',label:'Buddies and shared library search',type:'checkbox',help:'Browse and manually copy shared music. Requires Audarr Buddies to be enabled in General. Off pauses buddy connections and transfers.'},
      {k:'rip',label:'CD ripping',type:'checkbox'}, {k:'youtube',label:'YouTube Music',type:'checkbox'},
      {k:'calendar',label:'Release calendar',type:'checkbox'}, {k:'discover',label:'Discover recommendations',type:'checkbox'}
    ]),flat({library_mode:S.config.library_mode||{buddies:true}}))+'</div><div class="section"><h3>Search stays in your libraries</h3><p>Search artists, albums and songs in your library, then enabled buddy libraries. No MusicBrainz or Usenet lookup is offered from the top bar in Library Only mode. Metadata refreshes for your existing library stay available.</p></div>');
  ACT['set-save']=async()=>{const values=readForm($('.page',el));await PUT('/config/library_mode',values.library_mode||{});await PUT('/config/host',values.host||{});S.config=await GET('/config');renderNav();$('#dirty').textContent='';toast('Library Only settings saved');};
});

page(/^\/settings\/ui$/, async (m, el) => {
  settingsPage(el, 'UI', '', '<div class="section">' + formHtml(pref('ui', [
    { k: 'first_day_of_week', label: 'First day of week', type: 'select', options: [[0, 'Sunday'], [1, 'Monday']] },
    { k: 'theme', label: 'Theme', type: 'select', options: [['dark', 'Dark'], ['light', 'Light']], help: 'Also switchable from the moon icon at the top.' }
  ]), flat({ ui: S.config.ui })) + '</div>');
  ACT['set-save'] = async () => {
    await saveSection('ui', el);
    const t = S.config.ui.theme; document.documentElement.dataset.theme = t; try { localStorage.setItem('audarr.theme', t); } catch (e) { /* ignore */ }
  };
});


/* ================================================================ sidebar */
page(/^\/settings\/sidebar$/, async (_m,el)=>{
  let groups=sidebarLayout();
  const labels={library:'Artists',rip:'Rip CD',buddies:'Buddies','buddy-browser':'Buddy Browser',youtube:'YouTube Music',discover:'Discover',calendar:'Calendar',activity:'Activity',wanted:'Wanted / Library checks',settings:'Settings',system:'System',plugins:'Plugins'};
  const draw=()=>{
    el.innerHTML='<div class="page sidebar-editor"><div class="row" style="justify-content:space-between;flex-wrap:wrap;gap:12px"><h1>Customize sidebar</h1><a class="btn" href="#/setup">Setup wizard</a><div class="btns"><button class="btn" id="sidebar-reset">Reset defaults</button><button class="btn primary" id="sidebar-save">Save sidebar</button></div></div><p class="muted">Make Audarr feel like yours. Move items, hide what you do not use, and give groups your own names. Changes apply after saving.</p><div class="notice info">Hiding a menu item changes navigation only. Feature permissions and background work stay controlled by General settings. This page always stays available below the menu.</div>'+
    groups.map((group,g)=>'<section class="section sidebar-edit-group"><div class="row" style="gap:10px;flex-wrap:wrap"><label class="grow">Group name<input aria-label="Name for group '+(g+1)+'" data-sidebar-name="'+g+'" maxlength="40" value="'+esc(group.name)+'"></label><div class="btns"><button class="btn sm" data-group-up="'+g+'" aria-label="Move group '+(g+1)+' up" '+(!g?'disabled':'')+'>↑</button><button class="btn sm" data-group-down="'+g+'" aria-label="Move group '+(g+1)+' down" '+(g===groups.length-1?'disabled':'')+'>↓</button><button class="btn sm" data-group-remove="'+g+'" '+(group.items.length || groups.length===1?'disabled':'')+'>Remove empty group</button></div></div>'+
      group.items.map((item,i)=>'<div class="sidebar-edit-item"><label><input type="checkbox" data-sidebar-visible="'+g+':'+i+'" '+(item.visible?'checked':'')+'> '+esc(labels[item.id])+'</label><select aria-label="Group for '+esc(labels[item.id])+'" data-sidebar-move="'+g+':'+i+'">'+groups.map((target,j)=>'<option value="'+j+'" '+(j===g?'selected':'')+'>'+esc(target.name)+'</option>').join('')+'</select><div class="btns"><button class="btn sm" data-item-up="'+g+':'+i+'" aria-label="Move '+esc(labels[item.id])+' up" '+(!i?'disabled':'')+'>↑</button><button class="btn sm" data-item-down="'+g+':'+i+'" aria-label="Move '+esc(labels[item.id])+' down" '+(i===group.items.length-1?'disabled':'')+'>↓</button></div></div>').join('')+'</section>').join('')+
      '<div class="row" style="gap:12px"><input id="sidebar-new-name" aria-label="New group name" placeholder="New group name" maxlength="40"><button class="btn" id="sidebar-add-group" '+(groups.length>=12?'disabled':'')+'>Add group</button></div></div>';
    $$('[data-sidebar-name]',el).forEach(input=>{input.oninput=()=>{groups[+input.dataset.sidebarName].name=input.value;};input.onchange=draw;});
    $$('[data-sidebar-visible]',el).forEach(input=>input.onchange=()=>{const [g,i]=input.dataset.sidebarVisible.split(':').map(Number);groups[g].items[i].visible=input.checked;});
    $$('[data-sidebar-move]',el).forEach(input=>input.onchange=()=>{const [g,i]=input.dataset.sidebarMove.split(':').map(Number);const [item]=groups[g].items.splice(i,1);groups[+input.value].items.push(item);draw();});
    for (const [attr,delta] of [['itemUp',-1],['itemDown',1]]) $$('[data-'+(delta<0?'item-up':'item-down')+']',el).forEach(button=>button.onclick=()=>{const [g,i]=button.dataset[attr].split(':').map(Number);const items=groups[g].items;[items[i],items[i+delta]]=[items[i+delta],items[i]];draw();});
    for (const [attr,delta] of [['groupUp',-1],['groupDown',1]]) $$('[data-'+(delta<0?'group-up':'group-down')+']',el).forEach(button=>button.onclick=()=>{const g=+button.dataset[attr];[groups[g],groups[g+delta]]=[groups[g+delta],groups[g]];draw();});
    $$('[data-group-remove]',el).forEach(button=>button.onclick=()=>{const g=+button.dataset.groupRemove;if (!groups[g].items.length && groups.length>1){groups.splice(g,1);draw();}});
    $('#sidebar-reset',el).onclick=()=>{groups=defaultSidebar();draw();};
    $('#sidebar-add-group',el).onclick=()=>{const name=$('#sidebar-new-name',el).value.trim();if(!name || groups.some(g=>g.name===name)){toast('Enter a unique group name','warn');return;}groups.push({name,items:[]});draw();};
    $('#sidebar-save',el).onclick=async event=>{
      const button=event.currentTarget;button.disabled=true;
      groups.forEach(group=>group.name=group.name.trim());
      try { await PUT('/config/ui',{sidebar_layout:JSON.stringify(groups)});S.config=await GET('/config');renderNav();toast('Sidebar saved');draw(); }
      catch(error){button.disabled=false;toast(error.message,'err');}
    };
  };
  draw();
});

ACT['ma-key'] = async () => {
  if(S.config.host.music_assistant_connected && !await confirmBox('Replace Music Assistant key?','The existing Music Assistant connection will stop until its key is updated.','Replace key',true))return;
  const result=await POST('/music-assistant/key',{});S.config=await GET('/config');
  const m=modal('Music Assistant connection','<p>In Music Assistant, add an <b>Open Subsonic</b> music source. Use your local Audarr address and this connection key in the API Token field.</p><input id="ma-created-key" readonly value="'+esc(result.key)+'"><p class="small muted">Copy this key now. It will not be shown again.</p>',{footer:'<button class="btn" id="ma-copy">Copy key</button><button class="btn primary" data-close>Done</button>'});
  $('#ma-copy',m).onclick=()=>navigator.clipboard.writeText(result.key).then(()=>toast('Key copied'));
};
ACT['ma-revoke'] = async () => {if(!await confirmBox('Disconnect Music Assistant?','The existing connection will stop working.','Disconnect',true))return;await DEL('/music-assistant/key');S.config=await GET('/config');refreshPage();};

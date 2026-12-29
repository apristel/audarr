/* Library: artist index, add new, library import, artist details, album details, interactive search. */
'use strict';

/* ================================================================ artist index */
const LIB = Object.assign({ view: 'posters', sort: 'name', dir: 1, filter: 'all', size: 170, select: false }, store('lib') || {});
let libSelected = new Set();
const SORTS = [['name', 'Name'], ['added', 'Date added'], ['size', 'Size on disk'], ['progress', 'Track progress'], ['albums', 'Albums'], ['last', 'Latest release']];
const FILTERS = [['all', 'All'], ['monitored', 'Monitored only'], ['unmonitored', 'Unmonitored'], ['missing', 'Missing tracks'], ['complete', 'Complete'], ['empty', 'No files']];

page(/^\/$/, async (m, el) => {
  const arts = await GET('/artist');
  if (!acceptPageData(el, arts)) return;
  S.artists = arts;
  libRender(el, arts);
});
function libRender(el, arts) {
  store('lib', LIB);
  let list = arts.slice();
  const f = LIB.filter;
  list = list.filter(a => f === 'all' || (f === 'monitored' && a.monitored) || (f === 'unmonitored' && !a.monitored) ||
    (f === 'missing' && a.track_file_count < a.track_count) || (f === 'complete' && a.track_count && a.track_file_count >= a.track_count) ||
    (f === 'empty' && !a.track_file_count));
  const key = { name: a => (a.sort_name || a.name).toLowerCase(), added: a => a.added || 0, size: a => a.size_on_disk, albums: a => a.album_count,
    progress: a => a.track_count ? a.track_file_count / a.track_count : 0, last: a => a.last_album || '' }[LIB.sort];
  list.sort((a, b) => { const x = key(a), y = key(b); return (x < y ? -1 : x > y ? 1 : 0) * LIB.dir; });
  const tot = arts.reduce((t, a) => { t.tracks += a.track_file_count; t.size += a.size_on_disk; t.mon += a.monitored ? 1 : 0; return t; }, { tracks: 0, size: 0, mon: 0 });
  el.innerHTML = '<div class="toolbar">' +
    (LIB.select ?      // mass editor: its buttons come first so they're on screen on a phone
      tbtn('lib-select', 'check', 'Done', 'class="tbtn on"') +
      tbtn('lib-pickall', 'select', libSelected.size && libSelected.size === list.length ? 'Select none' : 'Select all (' + list.length + ')') +
      (libraryOnly() ? '' : tbtn('upgrade-artists','search','Check for upgrades',libSelected.size?'':'disabled')) +
      tbtn('lib-edit', 'edit', 'Edit ' + libSelected.size, libSelected.size ? '' : 'disabled') + tbtn('lib-del', 'trash', 'Delete', libSelected.size ? '' : 'disabled') + '<span class="sep"></span>' :
      tbtn('lib-refresh', 'refresh', 'Update all') + tbtn('lib-rss', 'activity', 'RSS sync') + tbtn('lib-search', 'search', 'Search all missing') + tbtn('lib-organize', 'folder', 'Organize library') +
      '<span class="sep"></span>' + tbtn('lib-select', 'select', 'Mass editor')) +
    '<span class="grow"></span>' +
    (LIB.view === 'posters' ? '<input type="range" min="120" max="260" value="' + LIB.size + '" id="psize" title="Poster size" class="hide-sm" style="width:90px">' : '') +
    tbtn('lib-view', LIB.view === 'posters' ? 'table' : 'grid', LIB.view === 'posters' ? 'Table' : 'Posters') +
    '<select id="lsort" style="width:auto">' + SORTS.map(s => '<option value="' + s[0] + '" ' + (s[0] === LIB.sort ? 'selected' : '') + '>Sort: ' + s[1] + '</option>').join('') + '</select>' +
    '<button class="tbtn" data-act="lib-dir" title="Reverse order">' + icon('sort', 20) + '<span>' + (LIB.dir > 0 ? 'Asc' : 'Desc') + '</span></button>' +
    '<select id="lfilter" style="width:auto">' + FILTERS.map(s => '<option value="' + s[0] + '" ' + (s[0] === LIB.filter ? 'selected' : '') + '>' + s[1] + '</option>').join('') + '</select>' +
    '</div><div class="page">' +
    (!arts.length ? '<div class="empty">' + icon('library') + '<h2>Your library is empty</h2><p>Add an artist, or import the folders you already have.</p><a class="btn primary" href="#/add">' + icon('add', 16) + ' Add New Artist</a> &nbsp; <a class="btn" href="#/import">' + icon('import', 16) + ' Library Import</a></div>' :
      (LIB.view === 'posters' ? libPosters(list) : libTable(list)) +
      '<div class="row muted small" style="margin-top:22px;justify-content:center;gap:22px"><span><b>' + arts.length + '</b> artists</span><span><b>' + tot.mon + '</b> monitored</span><span><b>' + tot.tracks.toLocaleString() + '</b> tracks</span><span><b>' + size(tot.size) + '</b> on disk</span>' + (list.length !== arts.length ? '<span>showing ' + list.length + '</span>' : '') + '</div>') +
    '</div>';
  const rerender = () => libRender(el, arts);
  $('#lsort', el) && ($('#lsort', el).onchange = e => { LIB.sort = e.target.value; rerender(); });
  $('#lfilter', el) && ($('#lfilter', el).onchange = e => { LIB.filter = e.target.value; rerender(); });
  const ps = $('#psize', el);
  if (ps) ps.oninput = e => { LIB.size = +e.target.value; $('.grid', el) && $('.grid', el).style.setProperty('--poster', LIB.size + 'px'); store('lib', LIB); };
  ACT['lib-view'] = () => { LIB.view = LIB.view === 'posters' ? 'table' : 'posters'; rerender(); };
  ACT['lib-dir'] = () => { LIB.dir = -LIB.dir; rerender(); };
  ACT['lib-select'] = () => { LIB.select = !LIB.select; libSelected.clear(); rerender(); };
  ACT['lib-pick'] = (b, e) => { const id = +b.dataset.id; libSelected.has(id) ? libSelected.delete(id) : libSelected.add(id); rerender(); };
  ACT['lib-pickall'] = () => { if (libSelected.size === list.length) libSelected.clear(); else list.forEach(a => libSelected.add(a.id)); rerender(); };
  ACT['lib-sorth'] = b => { const k = b.dataset.k; if (LIB.sort === k) LIB.dir = -LIB.dir; else { LIB.sort = k; LIB.dir = 1; } rerender(); };
  ACT['lib-edit'] = () => massEdit([...libSelected]);
  ACT['lib-del'] = async () => {
    const r = await confirmBox('Delete ' + libSelected.size + ' artists', 'Remove the selected artists from Audarr?', 'Delete', true,
      '<label class="chk" style="margin-top:14px"><input type="checkbox" name="files"> Also delete their folders and files</label>');
    if (!r) return;
    for (const id of libSelected) await DEL('/artist/' + id + (r.files ? '?deleteFiles=1' : ''));
    toast('Deleted ' + libSelected.size + ' artists'); libSelected.clear(); route();
  };
}
function libPosters(list) {
  return '<div class="grid" style="--poster:' + LIB.size + 'px">' + list.map(a => {
    const pct = a.track_count ? Math.round(100 * a.track_file_count / a.track_count) : 0;
    const sel = LIB.select ? '<input type="checkbox" class="sel" data-act="lib-pick" data-id="' + a.id + '" ' + (libSelected.has(a.id) ? 'checked' : '') + '>' : '';
    return '<div class="poster" ' + (LIB.select ? 'data-act="lib-pick" data-id="' + a.id + '"' : 'onclick="location.hash=\'#/artist/' + a.id + '\'"') + ' title="' + esc(a.name) + '">' + sel +
      '<div class="img">' + artistImg(a) + (a.monitored ? '' : '<div class="unmon" title="Unmonitored"></div>') + '</div>' +
      '<div class="bar ' + (pct >= 100 ? '' : a.track_file_count ? 'warn' : 'err') + '"><i style="width:' + (a.track_count ? Math.max(pct, 2) : 0) + '%"></i></div>' +
      '<div class="cap"><b>' + esc(a.name) + '</b><span>' + a.album_count + ' albums · ' + a.track_file_count + '/' + a.track_count + ' tracks</span></div></div>';
  }).join('') + '</div>';
}
function libTable(list) {
  const th = (k, l, cls) => '<th class="sort ' + (cls || '') + '" data-act="lib-sorth" data-k="' + k + '">' + l + (LIB.sort === k ? (LIB.dir > 0 ? ' ▲' : ' ▼') : '') + '</th>';
  return '<div class="tablewrap"><table class="t"><thead><tr>' + (LIB.select ? '<th><input type="checkbox" data-act="lib-pickall" ' + (libSelected.size && libSelected.size === list.length ? 'checked' : '') + '></th>' : '') +
    '<th></th>' + th('name', 'Artist') + '<th class="hide-sm">Quality profile</th><th class="hide-sm">Metadata profile</th>' + th('albums', 'Albums') + th('progress', 'Tracks') + th('size', 'Size', 'hide-sm') + '<th class="hide-sm">Path</th></tr></thead><tbody>' +
    list.map(a => '<tr>' + (LIB.select ? '<td><input type="checkbox" data-act="lib-pick" data-id="' + a.id + '" ' + (libSelected.has(a.id) ? 'checked' : '') + '></td>' : '') +
      '<td style="width:30px">' + monBtn(a.monitored, 'artist-mon', 'data-id="' + a.id + '"') + '</td>' +
      '<td><a href="#/artist/' + a.id + '"><b>' + esc(a.name) + '</b></a>' + (a.disambiguation ? ' <span class="dim small">(' + esc(a.disambiguation) + ')</span>' : '') + '</td>' +
      '<td class="hide-sm">' + esc(a.quality_profile || '') + '</td><td class="hide-sm">' + esc(a.metadata_profile || '') + '</td>' +
      '<td>' + a.albums_with_files + ' / ' + a.album_count + '</td><td style="width:130px">' + progress(a.track_file_count, a.track_count) + '</td>' +
      '<td class="nowrap hide-sm">' + size(a.size_on_disk) + '</td><td class="mono small muted hide-sm ellipsis" style="max-width:320px" title="' + esc(a.path) + '">' + esc(a.path) + '</td></tr>').join('') +
    '</tbody></table></div>';
}
ACT['lib-refresh'] = () => command('RefreshAllArtists', {}, 'Update all artists');
ACT['lib-rss'] = () => command('RssSync', {}, 'RSS sync');
ACT['lib-search'] = async () => { if (await confirmBox('Search all missing', 'Search the indexers for every monitored album that has no files yet (and cutoff upgrades)?', 'Search')) command('MissingAlbumSearch', {}, 'Missing album search'); };
ACT['artist-mon'] = async b => {
  const on = !b.classList.contains('on');
  await PUT('/artist/' + b.dataset.id, { monitored: on });
  b.outerHTML = monBtn(on, 'artist-mon', 'data-id="' + b.dataset.id + '"');
  const a = (S.artists || []).find(x => x.id === +b.dataset.id); if (a) a.monitored = on ? 1 : 0;
};
function massEdit(ids) {
  const m = modal('Edit ' + ids.length + ' artists', formHtml([
    { k: 'monitored', label: 'Monitored', type: 'select', options: [['', 'No change'], ['1', 'Monitored'], ['0', 'Unmonitored']] },
    { k: 'quality_profile_id', label: 'Quality profile', type: 'select', options: [['', 'No change']].concat(S.profiles.map(p => [p.id, p.name])) },
    { k: 'metadata_profile_id', label: 'Metadata profile', type: 'select', options: [['', 'No change']].concat(S.mprofiles.map(p => [p.id, p.name])) },
    { k: 'albums', label: 'Albums', type: 'select', options: [['', 'No change'], ['all', 'Monitor all albums'], ['missing', 'Monitor albums I don\'t have yet'], ['none', 'Unmonitor all albums']],
      help: 'Applies to every album currently listed for these artists. Monitoring albums also monitors the artist. Nothing is searched until you press Search.' },
    { k: 'monitor_new', label: 'Monitor new albums', type: 'select', options: [['', 'No change'], ['all', 'All new albums'], ['none', 'None']] },
    { k: 'root_folder_id', label: 'Root folder', type: 'select', options: [['', 'No change']].concat(S.roots.map(r => [r.id, r.path])), help: 'Changing the root folder points the artists at the new location; tick "move files" to move them.' },
    { k: 'move_files', label: 'Move files', type: 'checkbox' }
  ]), { footer: '<button class="btn" data-close>Cancel</button><button class="btn primary" data-ok>Apply</button>' });
  m.querySelector('[data-ok]').onclick = async () => {
    const v = readForm(m), body = { ids: ids };
    if (v.monitored !== '') body.monitored = v.monitored === '1';
    ['quality_profile_id', 'metadata_profile_id', 'root_folder_id', 'monitor_new', 'albums'].forEach(k => { if (v[k] !== '') body[k] = v[k]; });
    body.move_files = v.move_files;
    const r = await PUT('/artist/editor', body);
    closeModal(m); toast('Updated ' + ids.length + ' artists' + (r.albums ? ' · ' + r.albums + ' albums ' + (v.albums === 'none' ? 'unmonitored' : 'monitored') : '')); libSelected.clear(); route();
  };
}

/* ================================================================ add new */
page(/^\/usenet\?term=(.*)$/, async (m,el,refresh)=>{
  if(refresh)return;
  if(libraryOnly()){el.innerHTML='<div class="page empty"><h1>Usenet is off in Library Only mode</h1><a class="btn" href="#/">Back to your library</a></div>';return;}
  let term;try{term=decodeURIComponent(m[1]);}catch(_){term='';}
  el.innerHTML='<div class="page"><h1>Search Usenet</h1><p class="muted">Searching configured audio indexers for “'+esc(term)+'”. Nothing is added, monitored or downloaded automatically.</p><div id="usenet-results" class="loading">Searching indexers…</div></div>';
  try{
    const result=await GET('/search/usenet?term='+encodeURIComponent(term));if(!el.isConnected)return;
    const box=$('#usenet-results',el);box.className='';
    box.innerHTML=(result.errors||[]).map(error=>'<div class="notice warn">'+esc(error)+'</div>').join('')+
      (!result.indexers?'<div class="notice info">Add an indexer in <a href="#/settings/indexers">Settings → Indexers</a> to search Usenet.</div>':'')+
      '<p>'+result.releases.length+' release(s) found. To download, match the artist and choose the album or songs using Audarr’s normal review flow.</p><a class="btn primary" href="#/add?term='+encodeURIComponent(term)+'">Find artist and choose albums…</a>'+
      (result.releases.length?'<div class="tablewrap"><table class="t"><thead><tr><th>Release</th><th>Indexer</th><th>Size</th><th>Age</th></tr></thead><tbody>'+result.releases.map(release=>'<tr><td>'+esc(release.title)+'</td><td>'+esc(release.indexer)+'</td><td>'+size(release.size)+'</td><td>'+esc(release.age_days==null?'—':release.age_days+' days')+'</td></tr>').join('')+'</tbody></table></div>':'')+
      (result.truncated_indexers?'<p class="muted">The first eight enabled indexers were searched.</p>':'');
  }catch(error){if(el.isConnected)$('#usenet-results',el).innerHTML='<div class="notice warn">'+esc(error.message)+'</div>';}
});

page(/^\/add(?:\?(.*))?$/, async (m, el) => {
  const params = new URLSearchParams(m[1]);
  el.innerHTML = '<div class="page"><h1>Add New Artist</h1><button class="btn" data-act="collection-add" style="margin-bottom:16px">Add album to a collection</button><div class="row" style="max-width:760px"><input type="search" id="addq" placeholder="Artist name, or mbid:… (MusicBrainz id)" style="font-size:16px;padding:11px 14px"><button class="btn primary" data-act="add-search">' + icon('search', 16) + ' Search</button></div>' +
    '<div class="help dim" style="margin-top:6px">Searches MusicBrainz. Tip: albums are filtered by the metadata profile you choose (e.g. studio albums only).</div><div id="addres" style="margin-top:20px"></div></div>';
  const q = $('#addq', el);
  if (params.has('album')) q.dataset.albumChoice = params.get('album');
  q.addEventListener('keydown', e => { if (e.key === 'Enter') ACT['add-search'](); });
  if (params.get('term')) { q.value = params.get('term'); ACT['add-search'](); } else q.focus();
});
ACT['collection-add'] = () => addCollectionAlbum();
function addCollectionAlbum(existing) {
  if (!S.roots.length) return toast('Add a root folder first in Settings.', 'warn');
  const m = modal('Add an album to a collection',
    '<p>Use the same name to add another album. Only this edition is added. Monitoring and downloads stay off.</p>' +
    formHtml([
      {k:'collection',label:'Collection name',ph:'Movie soundtracks'},
      {k:'reference',label:'MusicBrainz release or release-group link or ID'},
      {k:'kind',type:'select',label:'For bare IDs',options:[['release-group','Release group'],['release','Release']]},
      {k:'root_folder_id',type:'select',label:'Library folder',options:S.roots.map(r=>[r.id,r.path])},
      {k:'quality_profile_id',type:'select',label:'Quality profile',options:S.profiles.map(r=>[r.id,r.name])},
      {k:'metadata_profile_id',type:'select',label:'Metadata profile',options:S.mprofiles.map(r=>[r.id,r.name])}
    ],existing?{collection:existing.name,root_folder_id:existing.root_folder_id,
      quality_profile_id:existing.quality_profile_id,metadata_profile_id:existing.metadata_profile_id}:{}),
    {footer:'<button class="btn" data-close>Cancel</button><button class="btn primary" id="collection-save">Add album</button>'});
  const save=$('#collection-save',m);
  save.onclick=async()=>{
    save.disabled=true;
    try {
      const result=await POST('/collection/album',readForm(m));
      S.artists=null;closeModal(m);
      if(location.hash==='#/artist/'+result.artist_id)refreshPage();
      else location.hash='#/artist/'+result.artist_id;
      toast('Added '+result.title+' · '+result.tracks+' tracks');
    } catch(e) {toast(e.message,'err');save.disabled=false;}
  };
};
let addSearchRequest = 0;
ACT['add-search'] = async () => {
  const t = $('#addq').value.trim(); if (!t) return;
  const albumChoice = libraryOnly() ? undefined : $('#addq').dataset.albumChoice;
  const box = $('#addres');
  const request = ++addSearchRequest;
  box.innerHTML = '<div class="loading">Searching MusicBrainz</div>';
  let res;
  try { res = await GET('/artist/lookup?term=' + encodeURIComponent(t)); } catch (e) {
    if (request === addSearchRequest && box.isConnected !== false) box.innerHTML = '<div class="notice err">' + esc(e.message) + '</div><button class="btn" data-act="add-search">Try search again</button>';
    return;
  }
  if (request !== addSearchRequest || box.isConnected === false) return;
  if (!res.length) { box.innerHTML = '<div class="empty">No artists found for “' + esc(t) + '”.</div>'; return; }
  window._addres = res;
  box.innerHTML = '<div class="col">' + res.map((a, i) => '<div class="section row" style="margin:0;padding:12px 16px;gap:16px">' +
    '<img src="' + B + '/api/v1/mediacover/lookup?name=' + encodeURIComponent(a.name) + '" style="width:72px;height:72px;border-radius:8px;object-fit:cover;background:var(--panel2)" onerror="this.style.visibility=\'hidden\'" loading="lazy">' +
    '<div style="flex:1;min-width:0"><b style="font-size:16px">' + esc(a.name) + '</b> ' + (a.disambiguation ? '<span class="muted">(' + esc(a.disambiguation) + ')</span>' : '') +
    '<div class="muted small">' + [a.type, a.country, a.begin ? 'since ' + a.begin.slice(0, 4) : ''].filter(Boolean).map(esc).join(' · ') + ' · <a href="https://musicbrainz.org/artist/' + a.mbid + '" target="_blank" rel="noopener">MusicBrainz</a></div></div>' +
    '<span class="pill" title="Search relevance">' + a.score + '%</span>' +
    (a.in_library && albumChoice === undefined ? '<a class="btn" href="#/artist/' + a.in_library + '">' + icon('check', 16) + ' In library</a>' :
      '<button class="btn primary" data-act="add-open" data-i="' + i + '">' + icon('add', 16) + (albumChoice === undefined ? ' Add' : ' Choose album…') + '</button>') + '</div>').join('') + '</div>';
};
ACT['add-open'] = b => {
  const artist = window._addres[+b.dataset.i];
  const albumChoice = libraryOnly() ? undefined : $('#addq').dataset.albumChoice;
  if (artist.in_library && albumChoice !== undefined) {
    return artistDownloadChoices({id: artist.in_library, name: artist.name}, 'albums',
      () => { location.hash = '#/artist/' + artist.in_library; }, {filter: albumChoice});
  }
  return addArtistModal(artist, {albumChoice});
};
function addArtistModal(a, opts) {
  opts = Object.assign({}, opts || {});
  if (libraryOnly()) opts.browseOnly = true;
  if (!S.roots.length) { toast('Add a root folder first (Settings > Media Management)', 'warn'); location.hash = '#/settings/media'; return; }
  const last = store('addDefaults') || {};
  const fields = [
    { k: 'root_folder_id', label: 'Root folder', type: 'select', options: S.roots.map(r => [r.id, r.path]), def: last.root_folder_id || S.roots[0].id },
    { k: 'add_mode', label: 'What to download', type: 'select', def: 'all', options: [['all', 'All albums'], ['albums', 'Choose albums'], ['songs', 'Choose songs from an album']], help: 'All albums is the default. You can also pick albums or individual songs after the discography loads.' },
    { k: 'monitor_new', label: 'Monitor new albums', type: 'select', def: 'all', options: [['all', 'All new albums'], ['none', 'None']] },
    { k: 'quality_profile_id', label: 'Quality profile', type: 'select', options: S.profiles.map(p => [p.id, p.name]), def: last.quality_profile_id || S.profiles[0].id },
    { k: 'metadata_profile_id', label: 'Metadata profile', type: 'select', options: S.mprofiles.map(p => [p.id, p.name]), def: last.metadata_profile_id || S.mprofiles[0].id, help: 'Decides which release types count as albums (studio, EPs, live, compilations…).' },
    { k: 'search', label: 'Start search for missing albums', type: 'checkbox', def: true }
  ];
  if (!opts.browseOnly && opts.albumChoice !== undefined) {
    const mode = fields.find(field => field.k === 'add_mode');
    mode.def = 'albums';
    mode.options = [['albums', 'Choose an album']];
    mode.help = 'Review the album before starting a search.';
  }
  if (opts.browseOnly) {
    for (let i = fields.length - 1; i >= 0; i--) {
      if (['add_mode', 'monitor_new', 'search'].includes(fields[i].k)) fields.splice(i, 1);
    }
  }
  const settings = formHtml(fields);
  const recognitionOptions = opts.recognition ? '<p>' + (opts.browseOnly
    ? 'Save this artist and load their discography for browsing. Downloads stay off until you choose music to get.'
    : 'Add this artist, then confirm the album to search for.') + '</p>' +
    '<details><summary>Music folder and profiles</summary>' + settings + '</details>' : settings;
  const m = modal('Add ' + esc(a.name), '<div class="row" style="margin-bottom:16px"><img src="' + B + '/api/v1/mediacover/lookup?name=' + encodeURIComponent(a.name) + '" style="width:80px;height:80px;border-radius:8px;object-fit:cover" onerror="this.remove()"><div><b style="font-size:18px">' + esc(a.name) + '</b><div class="muted">' + esc(a.disambiguation || a.type || '') + '</div></div></div>' + recognitionOptions +
    (opts.browseOnly ? '' : '<details' + (opts.recognition ? ' hidden' : ' style="margin-top:16px"') + '><summary>Advanced: monitoring rules</summary>' + formHtml([
      {k:'monitor',label:'Monitor',type:'select',def:'all',options:[['all','All albums'],['future','Future albums only'],['missing','Missing albums'],['existing','Existing albums'],['first','First album'],['latest','Latest album'],['none','None']],help:'Optional limits for the All albums option. Album and song pickers use your explicit selections instead.'}
    ]) + '</details>'), {
    footer: '<button class="btn" data-close>Cancel</button><button class="btn primary" data-ok>' + icon('add', 16) + ' Add ' + esc(a.name) + '</button>', noFocus: true
  });
  if (!opts.browseOnly) {
    const updateChoice = () => {
      const picking = $('#f_add_mode', m).value !== 'all';
      $('#f_search', m).disabled = picking;
      $('#f_search', m).checked = !picking;
      $('#f_monitor_new', m).disabled = picking;
      $('#f_monitor_new', m).value = picking ? 'none' : 'all';
      $('#f_monitor', m).disabled = picking;
      m.querySelector('[data-ok]').textContent = picking ? (opts.recognition ? 'Continue to album' : 'Add and choose') : 'Add ' + a.name;
    };
    $('#f_add_mode', m).onchange = updateChoice;
    updateChoice();
  }
  m.querySelector('[data-ok]').onclick = async e => {
    const v = readForm(m); const button = e.currentTarget; button.disabled = true;
    store('addDefaults', v);
    try {
      const body = artistAddRequest(a, v, opts.browseOnly);
      const r = opts.path ? await POST('/libraryimport', Object.assign(body, { path: opts.path })) : await POST('/artist', body);
      closeModal(m); toast('Added ' + a.name + ' — fetching the discography'); S.artists = null;
      const finish = () => { if (opts.done) opts.done(r); else location.hash = '#/artist/' + r.id; };
      if (!opts.browseOnly && ['albums', 'songs'].includes(v.add_mode)) artistDownloadChoices(r, v.add_mode, finish,
        {filter: opts.albumChoice, suggestedAlbum: opts.recognition ? opts.albumChoice : undefined});
      else finish();
    } catch (err) { button.disabled = false; toast(err.message, 'err'); }
  };
}

function artistAddRequest(artist, values, browseOnly) {
  const body = Object.assign({ mbid: artist.mbid }, values);
  if (browseOnly || ['albums', 'songs'].includes(values.add_mode)) {
    Object.assign(body, { monitor: 'none', monitor_new: 'none', search: false });
  } else {
    body.monitor = values.monitor || 'all';
  }
  return body;
}

function artistDownloadChoices(added, mode, finish, state) {
  state = state || {};
  let timer;
  const selected = state.selected || new Set();
  state.selected = selected;
  const m = modal('Choose ' + (mode === 'songs' ? 'songs from an album' : 'albums') + ' · ' + esc(added.name),
    '<p>' + (mode === 'songs' ? 'Artist added for browsing. Pick an album, then choose songs and review releases. Whole albums and new releases stay unmonitored.' : state.existingArtist ? 'Confirm which albums you want to monitor or search for.' : 'Artist added. Choose what you want below. Albums you leave unchecked stay unmonitored, and new albums will not be added automatically.') + '</p><div id="add-album-choices" class="loading">Fetching albums and tracklists from MusicBrainz…</div>', {
      cls: 'wide', footer: '<button class="btn" data-close>Done</button>',
      onClose: () => { clearTimeout(timer); finish(); }
    });
  const load = async () => {
    if (!m.isConnected) return;
    try {
      if (added.refresh_command_id) {
        const job = await GET('/command/' + added.refresh_command_id);
        if (!m.isConnected) return;
        if (job.status === 'failed') {
          const error = new Error('Could not load the discography. Open the artist and choose Refresh to try again.');
          error.refreshFailed = true; throw error;
        }
        if (job.status !== 'completed') { timer = setTimeout(load, 1500); return; }
      }
      const artist = await GET('/artist/' + added.id);
      if (!m.isConnected) return;
      const box = $('#add-album-choices', m);
      box.className = '';
      box.innerHTML = '<input type="search" id="add-album-filter" placeholder="Filter albums" aria-label="Filter albums">' +
        (mode === 'albums' ? '<div class="row wrap" style="margin:12px 0"><button class="btn sm" id="add-albums-all">Select visible</button><button class="btn sm" id="add-albums-clear">Clear selection</button><span id="add-album-count" role="status">0 selected</span></div>' : '') +
        '<div id="add-album-rows" style="max-height:420px;overflow:auto;margin-top:12px"></div>' +
        (mode === 'albums' ? '<p><label><input type="checkbox" id="add-albums-search" checked> Search selected albums now</label></p><button class="btn primary" id="add-albums-save" disabled>Get selected albums</button>' : '') +
        '<p class="muted small">Choose songs opens a track picker and release review. Packed NZBs may require the full album download; only chosen songs are imported.</p>';
      const visible = () => artist.albums.filter(al => [al.title, al.disambiguation].filter(Boolean).join(' ').toLowerCase().includes($('#add-album-filter', m).value.trim().toLowerCase()));
      const render = () => {
        $('#add-album-rows', m).innerHTML = visible().map(al => '<div class="row" style="padding:10px 0;border-bottom:1px solid var(--border);gap:12px">' +
          (mode === 'albums' ? '<input type="checkbox" data-add-album="' + al.id + '" aria-label="Select ' + esc([al.title, al.disambiguation].filter(Boolean).join(' · ')) + '" ' + (selected.has(al.id) ? 'checked' : '') + '>' : '') +
          '<div style="flex:1"><b>' + esc(al.title) + '</b>' + (al.disambiguation ? ' <span class="muted">(' + esc(al.disambiguation) + ')</span>' : '') + '<div class="muted small">' + esc(al.album_type) + ' · ' + esc(year(al.release_date)) + ' · ' + al.track_count + ' tracks</div></div>' +
          '<button class="btn sm" data-add-songs="' + al.id + '" aria-label="Choose songs from ' + esc([al.title, al.disambiguation].filter(Boolean).join(' · ')) + '">Choose songs</button></div>').join('') || '<p class="muted">No albums found. Try a broader metadata profile on the artist page.</p>';
        $$('[data-add-album]', m).forEach(input => input.onchange = () => {
          input.checked ? selected.add(+input.dataset.addAlbum) : selected.delete(+input.dataset.addAlbum);
          update();
        });
        $$('[data-add-songs]', m).forEach(button => button.onclick = async () => {
          button.disabled = true;
          try {
            const album = await GET('/album/' + button.dataset.addSongs);
            if (!m.isConnected) return;
            if (!album.tracks.length) throw new Error('This album has no tracklist yet. Refresh the artist and try again.');
            state.filter = $('#add-album-filter', m).value;
            state.search = mode === 'albums' ? $('#add-albums-search', m).checked : false;
            state.songs = state.songs || {};
            advanceModal(m, () => chooseSongs(album.tracks.map(t => Object.assign({}, t, {album:album.title})), album.title,
              Object.assign({}, state.songs[album.id], {
                backLabel:'Back to albums',
                onBack: songState => { state.songs[album.id] = songState; artistDownloadChoices(added, mode, finish, state); },
                onDone: finish
              })));
          } catch (error) { toast(error.message, 'err'); }
          finally { button.disabled = false; }
        });
        update();
      };
      const update = () => {
        if (mode !== 'albums') return;
        $('#add-album-count', m).textContent = selected.size + ' selected';
        $('#add-albums-save', m).disabled = !selected.size;
      };
      $('#add-album-filter', m).oninput = render;
      $('#add-album-filter', m).value = state.filter || '';
      if (mode === 'albums') {
        if (state.suggestedAlbum) {
          const exact = artist.albums.filter(album => album.title.trim().toLowerCase() === state.suggestedAlbum.trim().toLowerCase());
          if (exact.length === 1) selected.add(exact[0].id);
          state.suggestedAlbum = undefined;
        }
        $('#add-albums-search', m).checked = state.search !== false;
        $('#add-albums-all', m).onclick = () => { visible().forEach(al => selected.add(al.id)); render(); };
        $('#add-albums-clear', m).onclick = () => { selected.clear(); render(); };
        $('#add-albums-save', m).onclick = async e => {
          const button = e.currentTarget; button.disabled = true;
          try {
            const ids = [...selected];
            await PUT('/album/monitor', {ids, monitored:true});
            await PUT('/artist/' + added.id, {monitored:true});
            if ($('#add-albums-search', m).checked) {
              for (const id of ids) await POST('/command', {name:'AlbumSearch', album_id:id});
            }
            toast(ids.length + ' album(s) selected');
            closeModal(m);
          } catch (error) { toast(error.message, 'err'); button.disabled = false; }
        };
      }
      render();
    } catch (error) {
      if (!m.isConnected) return;
      $('#add-album-choices', m).className = '';
      $('#add-album-choices', m).innerHTML = '<p class="notice err">' + esc(error.message) + '</p><button class="btn" id="add-albums-retry">' + (error.refreshFailed ? 'Open artist' : 'Retry') + '</button>';
      $('#add-albums-retry', m).onclick = error.refreshFailed ? () => closeModal(m) : load;
    }
  };
  load();
}

/* ================================================================ import from Lidarr */
ACT['lidarr-import'] = (_button,onDone) => {
  const last = store('lidarrUrl') || '';
  const m = modal('Import from Lidarr', '<p class="muted" style="margin-top:0">Bring your Lidarr setup over: artists with the albums you monitor, quality and metadata profiles, indexers, download clients and remote path mappings. Lidarr is only <b>read</b> — nothing in it changes.</p>' +
    '<div class="ldopts ldsrc">' +
      '<label class="ldopt"><input type="radio" name="ldsrc" value="api" checked><span><b>From a running Lidarr</b><br><span class="muted small">Its address and API key. Lidarr keeps stored API keys and passwords secret, so you type those in.</span></span></label>' +
      '<label class="ldopt"><input type="radio" name="ldsrc" value="file"><span><b>From a Lidarr backup file</b><br><span class="muted small">The <span class="mono">lidarr_backup_….zip</span> from Lidarr › System › Backup. Works even if Lidarr is gone, and brings the indexer keys and passwords along.</span></span></label>' +
    '</div><div id="ldapi" style="margin-top:12px">' +
    formHtml([{ k: 'url', label: 'Lidarr URL', ph: 'http://192.168.1.10:8686', def: last },
              { k: 'api_key', label: 'API key', type: 'password', help: 'Lidarr › Settings › General › Security › API Key' }]) +
    '</div><div id="ldfile" style="display:none;margin-top:12px"><input type="file" id="ldzip" accept=".zip,application/zip"></div>' +
    '<div class="err" id="lderr" style="color:var(--err);margin-top:10px"></div>',
    { cls: 'wide', footer: '<button class="btn" data-close>Cancel</button><button class="btn primary" data-ok>' + icon('search', 16) + ' Read Lidarr</button>' });
  const go = m.querySelector('[data-ok]'), src = () => m.querySelector('input[name=ldsrc]:checked').value;
  m.querySelectorAll('input[name=ldsrc]').forEach(r => r.onchange = () => {
    $('#ldapi', m).style.display = src() === 'api' ? '' : 'none'; $('#ldfile', m).style.display = src() === 'file' ? '' : 'none';
    go.innerHTML = icon('search', 16) + (src() === 'api' ? ' Read Lidarr' : ' Read backup');
  });
  const run = async () => {
    go.disabled = true; const label = go.innerHTML; go.innerHTML = '<span class="spin"></span> Reading…'; $('#lderr', m).textContent = '';
    try {
      let pv, cred;
      if (src() === 'file') {
        const f = $('#ldzip', m).files[0];
        if (!f) throw new Error('Choose the Lidarr backup .zip first.');
        const res = await fetch(B + '/api/v1/lidarr/preview', { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/zip' }, body: f });
        pv = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(pv.error || ('Reading the backup failed (' + res.status + ')'));
        cred = { backup: pv.backup }; pv.fromFile = f.name;
      } else {
        const v = readForm($('#ldapi', m));
        pv = await POST('/lidarr/preview', v); store('lidarrUrl', v.url); cred = v;
      }
      closeModal(m); lidarrPreview(cred, pv,onDone);
    } catch (e) { go.disabled = false; go.innerHTML = label; $('#lderr', m).textContent = e.message; }
  };
  go.onclick = run;
  m.querySelectorAll('#ldapi input').forEach(i => i.addEventListener('keydown', e => { if (e.key === 'Enter') run(); }));
};
function lidarrPreview(cred, pv,onDone) {
  const c = pv.counts, n = (x, w) => x + ' ' + w + (x === 1 ? '' : 's');
  const fresh = pv.artists.filter(a => !a.in_library);
  const rootOpts = r => {
    const o = pv.audarr_roots.map(a => ['root:' + a.id, 'Audarr root ' + a.path]);
    if (r.exists_here && !pv.audarr_roots.some(a => a.path === r.path)) o.unshift(['add', 'Add ' + r.path + ' as a root folder']);
    o.push(['skip', 'Skip the artists in this folder']);
    return o;
  };
  const sugg = r => r.suggest.action === 'root' ? 'root:' + r.suggest.root_id : r.suggest.action;
  const secretRows = pv.indexers.filter(x => x.masked && !x.exists).map(x => ({ k: 'secrets.indexer:' + x.lidarr_id, label: x.name + ' API key', type: 'password',
      help: /prowlarr/i.test(x.settings.url) ? 'This indexer goes through Prowlarr: it is your <b>Prowlarr</b> API key.' : 'From your indexer\'s account page.' }))
    .concat(pv.clients.filter(x => x.masked && !x.exists).map(x => ({ k: 'secrets.client:' + x.lidarr_id, label: x.name + ' ' + x.secret_label.toLowerCase(), type: 'password',
      help: x.kind === 'nzbget' ? 'The NZBGet password for user <span class="mono">' + esc(x.settings.username || '') + '</span>.' : 'SABnzbd › Config › General › API Key.' })));
  const what = (k, label, detail, on, dis) => '<label class="ldopt' + (dis ? ' dim' : '') + '"><input type="checkbox" name="' + k + '" ' + (on && !dis ? 'checked' : '') + (dis ? ' disabled' : '') + '><span><b>' + label + '</b><br><span class="muted small">' + detail + '</span></span></label>';
  const list = (xs, f) => xs.length ? xs.map(f).join(', ') : 'none';
  const body =
    '<div class="notice ok">' + icon('ok') + '<div>' + (pv.fromFile ? 'Read the backup <b>' + esc(pv.fromFile) + '</b> (Lidarr ' + esc(pv.version) + ')' : 'Connected to <b>Lidarr ' + esc(pv.version) + '</b>') + ': ' + n(c.artists, 'artist') + ', ' + n(c.albums, 'album') + ' (' + c.albums_monitored + ' monitored).' +
      (c.new_artists < c.artists ? ' ' + (c.artists - c.new_artists) + ' are already in Audarr and are left alone.' : '') + '</div></div>' +
    '<h3>Where your music is</h3><p class="muted small" style="margin-top:0">Lidarr\'s root folders, as Audarr should see them. Artist folders keep their names; nothing is moved.</p>' +
    '<div class="form">' + pv.roots.map((r, i) => '<label>' + esc(r.path) + '<br><span class="muted small">' + n(r.artists, 'artist') + (r.exists_here ? '' : ' · path not on this computer — pick where it is') + '</span></label><div class="field"><select name="root' + i + '">' +
      rootOpts(r).map(o => '<option value="' + esc(o[0]) + '"' + (o[0] === sugg(r) ? ' selected' : '') + '>' + esc(o[1]) + '</option>').join('') + '</select></div>').join('') + '</div>' +
    (!pv.audarr_roots.length && !pv.roots.some(r => r.exists_here) ? '<div class="notice warn">' + icon('warn') + '<div>Audarr has no root folder yet and Lidarr\'s path doesn\'t exist here. Add your music folder in <a href="#/settings/media">Settings › Media Management</a> first, then come back.</div></div>' : '') +
    '<h3>What to import</h3><div class="ldopts">' +
    what('artists', n(fresh.length, 'artist'), 'with Lidarr\'s monitored / unmonitored albums. Albums you picked by hand outside your profile are kept.', true, !fresh.length) +
    what('profiles', 'Profiles', 'Quality: ' + list(pv.quality_profiles, p => esc(p.name)) + ' · Metadata: ' + list(pv.metadata_profiles.filter(p => !p.empty), p => esc(p.name)), true) +
    what('indexers', n(pv.indexers.length, 'indexer'), list(pv.indexers, x => esc(x.name) + (x.exists ? ' (already here)' : '')), true, !pv.indexers.some(x => !x.exists)) +
    what('clients', n(pv.clients.length, 'download client'), list(pv.clients, x => esc(x.name) + ' ' + esc(x.settings.host) + ':' + x.settings.port + (x.exists ? ' (already here)' : '')), true, !pv.clients.some(x => !x.exists)) +
    what('mappings', n(pv.mappings.length, 'remote path mapping'), list(pv.mappings, x => esc(x.host) + ' ' + esc(x.remote_path) + ' → ' + esc(x.local_path)), true, !pv.mappings.length) +
    what('search', 'Search for missing albums afterwards', 'Off is gentler on your indexers — run Wanted › Search all later.', false) +
    '</div>' +
    (pv.skipped.length ? '<p class="muted small">Not imported (torrent or unsupported): ' + pv.skipped.map(esc).join(', ') + '.</p>' : '') +
    (secretRows.length ? '<h3>Keys Lidarr won\'t share</h3><p class="muted small" style="margin-top:0">Lidarr never reveals stored API keys and passwords. Type them here and those items are imported switched on; leave a box empty and the item is imported switched off, to finish later in Settings.</p>' + formHtml(secretRows) : '') +
    (fresh.length ? '<details class="ldartists"><summary>Choose artists (' + fresh.length + ')</summary><div class="ldtools"><button class="btn sm" type="button" data-all="1">All</button> <button class="btn sm" type="button" data-all="0">None</button></div><div class="ldlist">' +
      fresh.map(a => '<label><input type="checkbox" data-mbid="' + esc(a.mbid) + '" checked> <span>' + esc(a.name) + (a.monitored ? '' : ' <span class="pill">unmonitored</span>') +
        '<br><span class="muted small">' + a.albums_monitored + '/' + a.albums + ' albums monitored · ' + esc(a.quality_profile || '') + ' · ' + esc(a.metadata_profile || '') + '</span></span></label>').join('') + '</div></details>' : '');
  const m = modal('Import from Lidarr', body, { cls: 'wide', noFocus: true,
    footer: '<button class="btn" data-close>Cancel</button><button class="btn primary" data-ok>' + icon('import', 16) + ' Import</button>' });
  m.querySelectorAll('[data-all]').forEach(b => b.onclick = () => m.querySelectorAll('.ldlist input').forEach(i => { i.checked = b.dataset.all === '1'; }));
  m.querySelector('[data-ok]').onclick = async e => {
    const v = readForm(m), btn = e.currentTarget;
    const body = Object.assign({}, cred, { artists: v.artists, profiles: v.profiles, indexers: v.indexers, clients: v.clients, mappings: v.mappings, search: v.search,
      secrets: v.secrets || {}, roots: {} });
    pv.roots.forEach((r, i) => { const x = v['root' + i] || 'skip'; body.roots[r.path] = x.indexOf('root:') === 0 ? { action: 'root', root_id: Number(x.slice(5)) } : { action: x }; });
    const picked = $$('.ldlist input', m).filter(i => i.checked).map(i => i.dataset.mbid);
    if (picked.length < fresh.length) body.only = picked.length ? picked : ['-'];
    btn.disabled = true; btn.innerHTML = '<span class="spin"></span> Importing…';
    try {
      const r = await POST('/lidarr/import', body);
      closeModal(m); lidarrDone(r,onDone);
    } catch (err) { btn.disabled = false; btn.innerHTML = icon('import', 16) + ' Import'; toast(err.message, 'err'); }
  };
}
function lidarrDone(r,onDone) {
  S.artists = null; loadShared(true);
  const li = (label, xs) => xs && xs.length ? '<li><b>' + label + ':</b> ' + xs.map(esc).join(', ') + '</li>' : '';
  const m = modal('Imported from Lidarr', '<ul class="ldsum">' +
      li('Root folders added', r.root_folders) + li('Quality profiles', r.quality_profiles) + li('Metadata profiles', r.metadata_profiles) +
      li('Indexers', r.indexers) + li('Download clients', r.clients) + (r.mappings ? '<li><b>Remote path mappings:</b> ' + r.mappings + '</li>' : '') + '</ul>' +
      (r.disabled.length ? '<div class="notice warn">' + icon('warn') + '<div>Imported switched off until you add the key: ' + r.disabled.map(esc).join('; ') + '. <a href="#/settings/indexers" data-close>Settings</a></div></div>' : '') +
      (r.problems.length ? '<div class="notice err">' + icon('warn') + '<div>' + r.problems.map(esc).join('<br>') + '</div></div>' : '') +
      (r.command_id ? '<div class="notice info" id="ldprog">' + icon('refresh') + '<div><b>Adding ' + r.artists_queued + ' artists…</b><br><span class="muted" id="ldmsg">starting</span></div></div>' :
        '<p class="muted">No new artists to add' + (r.artists_skipped ? ' (' + r.artists_skipped + ' skipped — already in Audarr, not selected, or their folder was skipped)' : '') + '.</p>'),
    { footer: onDone ? '<button class="btn primary" id="lidarr-wizard-done">Continue setup</button>' : '<a class="btn primary" href="#/" data-close>Go to library</a>' });
  if (onDone) $('#lidarr-wizard-done',m).onclick=()=>{closeModal(m);onDone(r);};
  if (!r.command_id) return;
  const tick = async () => {
    if (!document.body.contains(m)) return;
    let c; try { c = await GET('/command/' + r.command_id); } catch (e) { setTimeout(tick, 3000); return; }
    const box = $('#ldprog', m);
    if (c.status === 'completed' || c.status === 'failed') {
      S.artists = null;
      box.className = 'notice ' + (c.status === 'completed' ? 'ok' : 'err');
      box.innerHTML = icon(c.status === 'completed' ? 'ok' : 'warn') + '<div><b>' + (c.status === 'completed' ? 'Done' : 'Stopped') + '</b> — ' + esc(c.message || '') + (c.status === 'completed' ? '. Each artist\'s existing files were scanned, so you can see what you have and what\'s missing.' : '') + '</div>';
      return;
    }
    $('#ldmsg', m).textContent = c.status === 'queued' ? 'waiting for other tasks' : (c.message || 'working');
    setTimeout(tick, 2000);
  };
  tick();
}

/* ================================================================ library import */
page(/^\/import$/, async (m, el) => {
  el.innerHTML = (S.setup?.state==='active' ? '<div class="notice info setup-resume">Setup is saved. <a href="#/setup">Continue setup wizard</a> when you are ready.</div>' : '') + '<div class="toolbar">' + tbtn('imp-all', 'import', 'Import all') + tbtn('imp-rescan', 'refresh', 'Rescan folders') + tbtn('lidarr-import', 'copy', 'Import from Lidarr') + '</div><div class="page"><h1>Library Import</h1>' +
    '<p class="muted">Match existing artist folders or individual albums and compilations. Album folders are identified using their audio tags and CD folders. Review the edition before importing. Nothing is moved, renamed or downloaded.</p><div id="implist"><div class="loading">Scanning</div></div></div>';
  const rows = await GET('/unmapped');
  if (!S.roots.length) { $('#implist').innerHTML = '<div class="notice warn">' + icon('warn') + '<div>Add a root folder first: <a href="#/settings/media">Settings › Media Management</a></div></div>'; return; }
  if (!rows.length) { $('#implist').innerHTML = '<div class="empty">' + icon('ok') + '<h2>Nothing to import</h2><p>Every folder in your root folders belongs to an artist.</p></div>'; return; }
  $('#implist').innerHTML = '<div class="notice info" id="impsum" style="display:none"></div><div class="tablewrap"><table class="t"><thead><tr><th>Folder</th><th>MusicBrainz match</th><th></th></tr></thead><tbody>' +
    rows.map((r, i) => '<tr data-i="' + i + '"><td class="mono small">' + esc(r.path) + '</td><td class="match"><button class="btn sm" data-act="imp-match" data-i="' + i + '">' + icon('search', 14) + ' Find match</button></td><td class="act"><button class="btn sm" data-act="imp-manual" data-i="' + i + '">Change match</button></td></tr>').join('') + '</tbody></table></div>';
  window._imp = rows;
  // auto-match the first 25 (MusicBrainz search is rate-limited)
  for (let i = 0; i < Math.min(rows.length, 25); i++) { if (location.hash !== '#/import') break; await impMatch(i); }
});
function impNorm(s) {
  return String(s || '').normalize('NFKD').replace(/[\u0300-\u036f]/g, '').replace(/Я/g, 'R').toLowerCase()
    .replace(/&/g, ' and ').replace(/^the\s+/, '').replace(/[^a-z0-9]/g, '');
}
// the candidate whose name IS the folder name (case/accents/"The"/punctuation ignored) — the only kind Import all trusts
function impConfident(r) {
  if (r.match_kind !== 'artist') return null;
  if (r.manualChoice) return r.cands.find(c => c.mbid === r.manualChoice) || null;
  if (r.explicit_match && r.cands.length===1) return r.cands[0];
  const f = impNorm(r.path.split(/[\\/]/).pop());
  const exact = (r.cands || []).filter(c => impNorm(c.name) === f);
  return exact.length === 1 ? exact[0] : null;
}
ACT['imp-all'] = async () => {
  const rows = window._imp || [];
  if (!rows.length) return;
  const last = store('addDefaults') || {};
  const m = modal('Import all ' + rows.length + ' folders', '<p class="muted" style="margin-top:0">Each folder is matched to MusicBrainz and imported with these settings. Only <b>exact name matches</b> are imported automatically; anything else stays in the list for you to choose.</p>' + formHtml([
    { k: 'quality_profile_id', label: 'Quality profile', type: 'select', options: S.profiles.map(p => [p.id, p.name]), def: last.quality_profile_id || S.profiles[0].id },
    { k: 'metadata_profile_id', label: 'Metadata profile', type: 'select', options: S.mprofiles.map(p => [p.id, p.name]), def: last.metadata_profile_id || S.mprofiles[0].id },
    { k: 'monitor', label: 'Monitor', type: 'select', def: last.monitor || 'all', options: [['all', 'All albums'], ['future', 'Future albums only'], ['missing', 'Missing albums'], ['existing', 'Existing albums'], ['none', 'None']] },
    { k: 'monitor_new', label: 'Monitor new albums', type: 'select', def: last.monitor_new || 'all', options: [['all', 'All new albums'], ['none', 'None']] },
    { k: 'search', label: 'Search for missing albums', type: 'checkbox', def: false, help: 'Off is safer for a big import — run "Search all missing" later.' }
  ]), { footer: '<button class="btn" data-close>Cancel</button><button class="btn primary" data-ok>' + icon('import', 16) + ' Import all</button>', noFocus: true });
  m.querySelector('[data-ok]').onclick = async () => {
    const v = readForm(m); closeModal(m);
    store('addDefaults', Object.assign(last, v));
    const sum = $('#impsum'); sum.style.display = '';
    let ok = 0, skipped = 0, failed = 0;
    const done = new Set();
    for (let i = 0; i < rows.length; i++) {
      if (location.hash !== '#/import') return;
      const r = rows[i], tr = $('tr[data-i="' + i + '"]');
      if (!tr || r.imported) continue;
      sum.innerHTML = icon('import') + '<div>Importing… <b>' + (i + 1) + '</b> of ' + rows.length + ' — ' + ok + ' imported, ' + skipped + ' left for you' + (failed ? ', ' + failed + ' failed' : '') + '</div>';
      if (!r.cands) await impMatch(i);
      const c = impConfident(r);
      const cell = $('.act', tr);
      if (!c) {
        skipped++;
        cell.insertAdjacentHTML('afterbegin', '<span class="pill warn">' + (r.match_kind === 'album' ? 'Review album separately' : 'Choose a match') + '</span> ');
        continue;
      }
      if (c.in_library || done.has(c.mbid)) { skipped++; cell.innerHTML = '<span class="pill">already in library</span>'; continue; }
      try {
        await POST('/libraryimport', Object.assign({ mbid: c.mbid, path: r.path }, v));
        ok++; r.imported = true; done.add(c.mbid);
        cell.innerHTML = '<span class="pill ok">' + icon('check', 12) + ' imported</span>'; tr.style.opacity = '.55';
      } catch (e) {
        if (/already in the library/.test(e.message)) { skipped++; cell.innerHTML = '<span class="pill">already in library</span>'; continue; }
        failed++; cell.innerHTML = '<span class="rej" title="' + esc(e.message) + '">' + esc(e.message.slice(0, 60)) + '</span>';
      }
    }
    S.artists = null;
    sum.className = 'notice ' + (skipped || failed ? 'warn' : 'ok');
    sum.innerHTML = icon(skipped || failed ? 'warn' : 'ok') + '<div><b>' + ok + ' artist' + (ok === 1 ? '' : 's') + ' imported.</b> ' +
      (skipped ? skipped + ' left for you (no exact match or already in the library) — pick the right artist in the list and press Import. ' : '') +
      (failed ? failed + ' failed (hover for the reason). ' : '') + 'Their discographies are loading in the background.</div>';
    toast('Imported ' + ok + ' artists' + (skipped ? ', ' + skipped + ' need a choice' : ''));
  };
};
async function impMatch(i, override) {
  const tr = $('tr[data-i="' + i + '"]'); if (!tr) return;
  const r = window._imp[i];
  const request=r.matchRequest=(r.matchRequest||0)+1;
  $('.match', tr).innerHTML = '<span class="dim">searching…</span>';
  try {
    const query = override ? '&kind=' + encodeURIComponent(override.kind) + '&term=' + encodeURIComponent(override.term) : '';
    const res = await GET('/libraryimport/match?path=' + encodeURIComponent(r.path) + query);
    if(r.matchRequest!==request || tr.isConnected===false)return;
    Object.assign(r, res, {cands: res.candidates, manualChoice: null});
    impDrawMatch(i);
  } catch (e) {
    if(r.matchRequest!==request || tr.isConnected===false)return;
    $('.match', tr).innerHTML = '<span class="rej">' + esc(e.message) + '</span>';
    $('.act', tr).innerHTML = '<button class="btn sm" data-act="imp-manual" data-i="'+i+'">Change match</button>';
  }
}
function impDrawMatch(i) {
  const r=window._imp[i],tr=$('tr[data-i="'+i+'"]');if(!tr)return;
  const album=r.match_kind==='album', selected=impConfident(r), index=selected?r.cands.indexOf(selected):r.explicit_match&&r.cands.length===1?0:-1;
  const label=c=>album ? [c.title,c.artist,c.date,c.country,c.format,c.tracks?c.tracks+' tracks':'',c.disambiguation].filter(Boolean).join(' · ') :
    c.name+(c.disambiguation?' ('+c.disambiguation+')':'')+' · '+(c.exact_name?'Exact name':'Search suggestion');
  $('.match',tr).innerHTML='<div class="small muted">'+(album?'Album / compilation':r.match_kind==='artist'?'Artist folder':'Choose folder type')+
    (r.file_count?' · '+r.file_count+' audio files':'')+'</div>'+(r.cands.length?'<select aria-label="MusicBrainz match for '+esc(lastPart(r.path))+'"><option value="">Choose a '+(album?'release / edition':'matching artist')+'…</option>'+
    r.cands.map((c,j)=>'<option value="'+j+'" '+(j===index?'selected':'')+'>'+esc(label(c))+'</option>').join('')+'</select>':'<span class="muted">'+esc(r.message||'No match found. Search again or paste a MusicBrainz link.')+'</span>');
  $('.act',tr).innerHTML='<div class="btns"><button class="btn sm" data-act="imp-manual" data-i="'+i+'">Change match</button>'+
    (r.cands.length?'<button class="btn sm primary" data-act="imp-add" data-i="'+i+'" '+(index<0?'disabled':'')+'>'+(album?'Review album':'Import artist')+'</button>':'')+'</div>';
  const select=$('select',tr);
  if(select)select.onchange=()=>{const c=select.value===''?null:r.cands[+select.value];r.manualChoice=c?.mbid||null;$('[data-act="imp-add"]',tr).disabled=!c;};
}
ACT['imp-match'] = b => impMatch(+b.dataset.i);
ACT['imp-rescan'] = () => route();
ACT['imp-manual'] = b => {
  const i=+b.dataset.i,r=window._imp[i];
  const m=modal('Change MusicBrainz match','<p>Search for the correct match or paste a MusicBrainz artist, release or release-group link. This stays attached to <b>'+esc(r.path)+'</b>.</p>'+formHtml([
    {k:'kind',label:'Match this folder as',type:'select',options:[['album','Album / compilation'],['artist','Artist folder']],def:r.match_kind||'album'},
    {k:'term',label:'Name or MusicBrainz link',def:r.match_kind==='artist'?lastPart(r.path):r.title||lastPart(r.path)}]),
    {footer:'<button class="btn" data-close>Cancel</button><button class="btn primary" data-ok>Find matches</button>'});
  m.querySelector('[data-ok]').onclick=async event=>{const v=readForm(m);event.currentTarget.disabled=true;closeModal(m);await impMatch(i,v);};
};
ACT['imp-add'] = async b => {
  const i = +b.dataset.i, r = window._imp[i], sel = $('tr[data-i="' + i + '"] select');
  if (!sel || sel.value === '') return;
  const c = r.cands[+sel.value];
  if(r.match_kind==='album') {
    b.disabled=true;try{return await impReviewAlbum(i,c);}finally{if(b.isConnected)b.disabled=false;}
  }
  addArtistModal(c, { path: r.path, browseOnly: true, done: () => { $('tr[data-i="' + i + '"]').remove(); S.artists = null; } });
};
async function impReviewAlbum(i,c) {
  const r=window._imp[i],preview=await GET('/libraryimport/album?path='+encodeURIComponent(r.path)+'&release_mbid='+encodeURIComponent(c.release_mbid));
  const a=preview.album,last=store('addDefaults')||{};
  const m=modal('Review '+esc(a.title),'<p><b>'+esc(a.artist)+'</b> · '+esc([a.date,a.country,a.format].filter(Boolean).join(' · '))+'</p><p class="mono small">'+esc(r.path)+'</p>'+
    '<p>'+preview.file_count+' local audio files · '+preview.tracks.length+' tracks in this edition · '+preview.matched_titles+' matching titles in '+preview.sampled_files+' sampled files.</p>'+
    (preview.warning?'<div class="notice warn">'+esc(preview.warning)+'</div>':'<div class="notice ok">Track count and sampled titles agree.</div>')+
    '<details><summary>View edition tracklist</summary><ol>'+preview.tracks.map(t=>'<li>'+esc(t.medium+'.'+t.number+' · '+t.title)+'</li>').join('')+'</ol></details>'+
    '<p class="muted">Adopts this album only, in its existing folder. Original files and song-artist tags are kept. Monitoring and downloads stay off.</p>'+formHtml([
      {k:'quality_profile_id',label:'Quality profile',type:'select',options:S.profiles.map(p=>[p.id,p.name]),def:last.quality_profile_id||S.profiles[0].id},
      {k:'metadata_profile_id',label:'Metadata profile',type:'select',options:S.mprofiles.map(p=>[p.id,p.name]),def:last.metadata_profile_id||S.mprofiles[0].id}]),
    {footer:'<button class="btn" data-close>Back</button><button class="btn primary" data-ok>Import this album</button>'});
  m.querySelector('[data-ok]').onclick=async event=>{
    const button=event.currentTarget;button.disabled=true;
    try {const v=readForm(m);const job=await POST('/libraryimport/album',{path:r.path,release_mbid:a.release_mbid,fingerprint:preview.fingerprint,
      quality_profile_id:+v.quality_profile_id,metadata_profile_id:+v.metadata_profile_id});
      closeModal(m);r.imported=true;const tr=$('tr[data-i="'+i+'"]');if(tr){$('.act',tr).innerHTML='<span class="pill">Import queued…</span>';const select=$('select',tr);if(select)select.disabled=true;}
      S.artists=null;toast('Album import queued');watchCommand(job.command_id,'Import '+a.title,()=>{if(tr?.isConnected)tr.remove();});
    }catch(error){button.disabled=false;toast(error.message,'err');}
  };
}

/* ================================================================ artist details */
let stopArtistUpdates = () => {};
function watchArtistUpdates(active, update) {
  let stopped = false, timer;
  const tick = async () => {
    if (stopped || !active()) return;
    try {
      if (!document.hidden && !modalStack.length) await update();
    } catch (error) { /* Keep the current view and retry after a temporary connection failure. */ }
    finally { if (!stopped && active()) timer = setTimeout(tick, 3000); }
  };
  timer = setTimeout(tick, 3000);
  return () => { stopped = true; clearTimeout(timer); };
}
page(/^\/artist\/(\d+)$/, async (m, el, refresh) => {
  if (!refresh) { stopArtistUpdates(); el._artistView = {request:0}; }
  const view = el._artistView;
  if (!view || (refresh && (document.hidden || modalStack.length))) return;
  const active = () => el.isConnected && el._artistView === view && location.hash === '#/artist/' + m[1];
  const request = ++view.request;
  const a = await GET('/artist/' + m[1]);
  if (!active() || request !== view.request) return;
  if (!refresh) stopArtistUpdates = watchArtistUpdates(active, () => currentRender());
  window._artist = a;
  const snapshot = JSON.stringify(a);
  if (refresh && snapshot === view.snapshot) return;
  view.snapshot = snapshot;
  const overviewExpanded = refresh && $('#ov', el) && $('#ov', el).classList.contains('full');
  const st = a.statistics;
  const open = store('groupsClosed') || {};
  const groups = {};
  a.albums.forEach(al => { const g = al.album_type + (al.secondary_types.length ? ' · ' + al.secondary_types.join(', ') : ''); (groups[g] = groups[g] || []).push(al); });
  const order = Object.keys(groups).sort((x, y) => (x === 'Album' ? -1 : y === 'Album' ? 1 : x.localeCompare(y)));
  el.innerHTML = '<div class="toolbar">' + tbtn('ar-add-album', 'disc', 'Add an album') + tbtn('ar-songs', 'disc', 'Choose songs') + tbtn('ar-refresh', 'refresh', 'Refresh & scan') + tbtn('ar-search', 'search', 'Search monitored') + (libraryOnly() ? '' : tbtn('upgrade-artist','search','Check for upgrades')) + tbtn('ar-rename', 'folder', 'Organize') +
    '<span class="sep"></span>' + tbtn('ar-monevery', artistAlbumsMonitored(a) ? 'bookmarkf' : 'bookmark', artistAlbumsMonitored(a) ? 'Unmonitor all albums' : 'Monitor all albums', 'aria-pressed="'+artistAlbumsMonitored(a)+'" '+(!a.albums.length?'disabled':'')+' title="Change monitoring for every album; existing files and active transfers are kept"') + tbtn('ar-artwork', 'edit', 'Change image') + tbtn('ar-edit', 'edit', 'Edit') + tbtn('ar-delete', 'trash', 'Delete') + '<span class="grow"></span>' +
    tbtn('ar-expand', 'chevd', 'Expand all') + tbtn('ar-collapse', 'chevron', 'Collapse all') + '</div>' +
    '<div class="hero"><div class="bg" style="background-image:url(' + B + '/api/v1/mediacover/artist/' + a.id + '?v=' + (window._artistArtworkRevision || 0) + ')"></div><div class="in">' +
    '<img class="pic" src="' + B + '/api/v1/mediacover/artist/' + a.id + '?v=' + (window._artistArtworkRevision || 0) + '" onerror="this.style.visibility=\'hidden\'">' +
    '<div style="min-width:0;flex:1"><h1>' + monBtn(a.monitored, 'ar-mon') + esc(a.name) + '</h1>' +
    (a.disambiguation ? '<div style="color:#b9c2cf">' + esc(a.disambiguation) + '</div>' : '') +
    (((a.extra_names || []).length + (a.aliases || []).length) ? '<div class="small" style="color:#b9c2cf;margin-top:2px" title="Audarr also searches for and recognises releases under these names">Also known as ' +
      esc((a.extra_names || []).concat(a.aliases || []).slice(0, 6).join(' · ')) + '</div>' : '') +
    '<div class="meta">' +
    '<span class="chip" title="Artist folder">' + icon('folder', 14) + '<b class="mono" style="font-size:12px">' + esc(a.path) + '</b>' + (a.path_exists ? '' : ' <span class="pill warn">not created yet</span>') + '</span>' +
    '<span class="chip">' + icon('disc', 14) + '<b>' + size(st.size) + '</b></span>' +
    '<span class="chip">Quality <b>' + esc(a.quality_profile) + '</b></span><span class="chip">Metadata <b>' + esc(a.metadata_profile) + '</b></span>' +
    '<span class="chip">' + (a.monitor_new === 'all' ? 'Monitors new albums' : 'Ignores new albums') + '</span>' +
    (a.artist_type ? '<span class="chip">' + esc(a.artist_type) + (a.country ? ' · ' + esc(a.country) : '') + '</span>' : '') +
    (a.artist_type==='Collection'?'':'<span class="chip"><a href="https://musicbrainz.org/artist/' + a.mbid + '" target="_blank" rel="noopener" style="color:#fff">' + icon('link', 14) + ' MusicBrainz</a></span>') +
    '</div><div class="row" style="gap:18px;margin-bottom:12px;color:#dfe5ec"><span><b style="font-size:20px">' + st.tracks_have + '</b> / ' + st.tracks + ' tracks</span><span><b style="font-size:20px">' + a.albums.filter(x => x.file_count).length + '</b> / ' + a.albums.length + ' albums</span>' +
    '<div style="flex:1;max-width:300px">' + progress(st.tracks_have, st.tracks) + '</div></div>' +
    (a.overview ? '<div class="ov" id="ov">' + esc(a.overview) + '</div><a href="#" class="small" data-act="ar-ov">more</a>' : '') +
    (a.status === 'refreshing' ? '<div class="notice info" style="margin-top:12px">' + icon('info') + '<div>Fetching the discography from MusicBrainz…</div></div>' : '') +
    '</div></div></div><div class="page" style="padding-top:6px">' +
    (a.unmapped && a.unmapped.length ? '<div class="notice warn">' + icon('warn') + '<div><b>' + a.unmapped.length + ' folder(s) in this artist\'s directory don\'t match any album</b> (not in the metadata profile, or named differently):<br>' + a.unmapped.map(u => '<span class="mono small">' + esc(u.path) + '</span> <a href="#" data-act="ar-mi" data-path="' + esc(u.path) + '" class="small">manual import</a>').join('<br>') + '</div></div>' : '') +
    (!a.albums.length ? '<div class="empty">' + icon('disc') + '<h2>' + (a.status === 'refreshing' ? 'Loading albums…' : 'No albums match the metadata profile') + '</h2>' + (a.status === 'refreshing' ? '' : '<p>Try a broader metadata profile (Edit).</p>') + '</div>' : '') +
    order.map(g => {
      const als = groups[g], closed = open[g];
      const have = als.filter(x => x.file_count).length;
      return '<div class="albumgroup ' + (closed ? 'closed' : '') + '" data-g="' + esc(g) + '"><div class="gh" data-act="ar-group" data-g="' + esc(g) + '">' + icon(closed ? 'chevron' : 'chevd', 16) + '<h3>' + esc(g) + '</h3><span class="muted small">' + have + ' / ' + als.length + '</span><span class="spacer"></span>' +
        '<button class="btn sm ghost" data-act="ar-monall" data-g="' + esc(g) + '" data-on="1">Monitor all</button><button class="btn sm ghost" data-act="ar-monall" data-g="' + esc(g) + '" data-on="0">Unmonitor all</button></div>' +
        '<div class="tablewrap"><table class="t"><thead><tr><th style="width:30px"></th><th style="width:50px"></th><th>Title</th><th>Released</th><th>Tracks</th><th class="hide-sm">Quality</th><th class="hide-sm">Size</th><th>Status</th><th></th></tr></thead><tbody>' +
        als.map(al => albumRow(al)).join('') + '</tbody></table></div></div>';
    }).join('') + '</div>';
  if (overviewExpanded && $('#ov', el)) {
    $('#ov', el).classList.add('full');
    const toggle = $('[data-act="ar-ov"]', el); if (toggle) toggle.textContent = 'less';
  }
});
function albumRow(al) {
  const dl = al.download_status;
  const st = dl || al.status;
  return '<tr data-al="' + al.id + '"><td>' + monBtn(al.monitored, 'al-mon', 'data-id="' + al.id + '"') + '</td><td>' + albumImg(al) + '</td>' +
    '<td>' + (!libraryOnly() && al.file_count ? '<input type="checkbox" data-up-album="'+al.id+'" aria-label="Include '+esc(al.title)+' in upgrade check" title="Check selected albums for upgrades" style="margin-right:8px">' : '') +
    '<a href="#" data-act="al-open" data-id="' + al.id + '"><b>' + esc(al.title) + '</b></a>' + (al.disambiguation ? ' <span class="dim small">(' + esc(al.disambiguation) + ')</span>' : '') + '</td>' +
    '<td class="nowrap">' + fdate(al.release_date) + '</td><td style="width:110px">' + progress(al.tracks_have, al.track_count) + '</td>' +
    '<td class="hide-sm">' + qpill(al.quality, al.quality_title) + (al.quality && !al.cutoff_met ? ' <span class="pill warn" title="Below the profile cutoff — Audarr will look for an upgrade">↑</span>' : '') + '</td>' +
    '<td class="nowrap hide-sm">' + (al.size_on_disk ? size(al.size_on_disk) : '') + '</td><td>' + spill(st) + '</td>' +
    '<td class="act">' + (al.tracks_have ? '<button class="iconbtn" title="Play album" aria-label="Play album: ' + esc(al.title) + '" data-act="play-album" data-id="' + al.id + '">' + icon('play') + '</button>' : '') + '<button class="iconbtn" title="Automatic search" data-act="al-search" data-id="' + al.id + '">' + icon('search') + '</button>' +
    '<button class="iconbtn" title="Interactive search (pick a release)" data-act="al-isearch" data-id="' + al.id + '">' + icon('user') + '</button>' +
    '<button class="iconbtn" title="Tracks & files" data-act="al-open" data-id="' + al.id + '">' + icon('list') + '</button></td></tr>';
}
ACT['ar-ov'] = (b) => { $('#ov').classList.toggle('full'); b.textContent = $('#ov').classList.contains('full') ? 'less' : 'more'; };
ACT['ar-group'] = (b, e) => { if (e.target.closest('button')) return; const g = b.dataset.g, o = store('groupsClosed') || {}; o[g] = !o[g]; store('groupsClosed', o); b.parentElement.classList.toggle('closed'); };
ACT['ar-expand'] = () => { store('groupsClosed', {}); $$('.albumgroup').forEach(x => x.classList.remove('closed')); };
ACT['ar-collapse'] = () => { const o = {}; $$('.albumgroup').forEach(x => { o[x.dataset.g] = true; x.classList.add('closed'); }); store('groupsClosed', o); };
ACT['ar-mon'] = async () => { const a = window._artist; await PUT('/artist/' + a.id, { monitored: !a.monitored }); toast(a.name + (a.monitored ? ' unmonitored' : ' monitored')); refreshPage(); };
ACT['ar-refresh'] = b => { b.classList.add('spin'); return command('RefreshArtist', { artist_id: window._artist.id }, 'Refresh ' + window._artist.name); };
ACT['ar-add-album'] = async () => {
  const artist = window._artist;
  if(artist.artist_type==='Collection')return addCollectionAlbum(artist);
  const m = modal('Add an album', '<p>Find an album, live recording, soundtrack or other release by '+esc(artist.name)+'. Your metadata profile stays the same. Adding an album does not start a download.</p><label for="extra-album-filter">Search this artist’s releases</label><input id="extra-album-filter" type="search" placeholder="Album title" style="width:100%;margin:8px 0 14px"><div id="extra-album-results" aria-live="polite">Loading releases from MusicBrainz…</div>');
  const results = $('#extra-album-results', m), filter = $('#extra-album-filter', m);
  try {
    const albums = await GET('/artist/' + artist.id + '/available-albums');
    if (!m.isConnected) return;
    function render() {
      const term = filter.value.trim().toLowerCase();
      const matches = albums.filter(x => (x.title+' '+(x.disambiguation||'')).toLowerCase().includes(term));
      results.innerHTML = matches.length ? matches.map(x => '<div class="row" style="justify-content:space-between;gap:12px;padding:9px 0;border-bottom:1px solid var(--border)"><div><b>'+esc(x.title)+'</b>'+(x.disambiguation?' <span class="muted">('+esc(x.disambiguation)+')</span>':'')+'<div class="muted small">'+esc([x.release_date, x.album_type].concat(x.secondary_types||[]).filter(Boolean).join(' · '))+'</div></div>'+(x.library_id?'<span class="muted small">In library</span>':'<button class="btn sm" data-pick-album="'+esc(x.mbid)+'">Add album</button>')+'</div>').join('') : '<p class="muted">No releases match that title.</p>';
    }
    filter.addEventListener('input', render); render();
    results.addEventListener('click', async e => {
      const button = e.target.closest('[data-pick-album]'); if (!button) return;
      button.disabled = true; button.textContent = 'Adding…';
      try {
        await POST('/artist/'+artist.id+'/available-albums', {mbid:button.dataset.pickAlbum});
        closeModal(m); toast('Album added. Choose it to search for music.'); await refreshPage();
      } catch (error) { button.disabled = false; button.textContent = 'Add album'; toast(error.message || 'Could not add album', 'err'); }
    });
  } catch (error) { if (m.isConnected) results.textContent = 'Could not load releases: '+(error.message || 'Please try again.'); }
};
ACT['ar-search'] = () => command('ArtistSearch', { artist_id: window._artist.id }, 'Search ' + window._artist.name);
function artistAlbumsMonitored(artist) { return !!artist.albums.length && artist.albums.every(album => !!album.monitored); }
ACT['ar-monevery'] = async button => {
  const a = window._artist;
  if (!a.albums.length) return;
  const on = !artistAlbumsMonitored(a);
  if (button) button.disabled = true;
  try {
    await PUT('/artist/editor', { ids: [a.id], albums: on ? 'all' : 'none' });
    toast((on ? 'Monitoring all ' : 'Unmonitored all ') + a.albums.length + ' albums' +
      (on && !libraryOnly() ? ' — Search monitored looks for releases.' : '. Existing files and active transfers are kept.'));
    await refreshPage();
  } finally { if (button) button.disabled = false; }
};
ACT['ar-monall'] = async b => {
  const ids = window._artist.albums.filter(al => (al.album_type + (al.secondary_types.length ? ' · ' + al.secondary_types.join(', ') : '')) === b.dataset.g).map(al => al.id);
  await PUT('/album/monitor', { ids: ids, monitored: b.dataset.on === '1' }); refreshPage();
};
ACT['al-mon'] = async b => {
  const on = !b.classList.contains('on');
  await PUT('/album/monitor', { ids: [+b.dataset.id], monitored: on });
  b.outerHTML = monBtn(on, 'al-mon', 'data-id="' + b.dataset.id + '"');
};
ACT['al-search'] = async b => {
  b.disabled = true;
  try {
    await command('AlbumSearch', { album_id: +b.dataset.id }, 'Whole-album search');
    const m = b.closest('.overlay');
    if (m && m.isConnected) closeModal(m);
  } finally { b.disabled = false; }
};
ACT['ar-edit'] = () => {
  const a = window._artist;
  const m = modal('Edit ' + esc(a.name), formHtml([
    { k: 'monitored', label: 'Monitored', type: 'checkbox' },
    { k: 'monitor_new', label: 'Monitor new albums', type: 'select', options: [['all', 'All new albums'], ['none', 'None']] },
    { k: 'quality_profile_id', label: 'Quality profile', type: 'select', options: S.profiles.map(p => [p.id, p.name]) },
    { k: 'metadata_profile_id', label: 'Metadata profile', type: 'select', options: S.mprofiles.map(p => [p.id, p.name]), help: 'Changing it re-fetches the discography.' },
    { k: 'path', label: 'Path', type: 'path', help: 'Where this artist\'s albums live.' },
    { k: 'move_files', label: 'Move files to the new path', type: 'checkbox' },
    { k: 'extra_names', label: 'Other names', type: 'list', ph: 'e.g. Kanye West, Yeezy',
      help: 'Searched for and recognised in release names, besides <b>' + esc(a.name) + '</b>. For artists who renamed themselves or release under another name.' +
        ((a.aliases || []).length ? ' Already known from MusicBrainz: <i>' + esc(a.aliases.join(', ')) + '</i>.' : '') }
  ], a), { footer: '<button class="btn" data-close>Cancel</button><button class="btn primary" data-ok>Save</button>' });
  m.querySelector('[data-ok]').onclick = async () => { await PUT('/artist/' + a.id, readForm(m)); closeModal(m); toast('Saved'); refreshPage(); };
};
ACT['ar-delete'] = async () => {
  const a = window._artist;
  const r = await confirmBox('Delete ' + a.name, 'Remove <b>' + esc(a.name) + '</b> from Audarr?', 'Delete', true,
    '<label class="chk" style="margin-top:14px"><input type="checkbox" name="files"> Delete the artist folder and its files <span class="dim small mono">' + esc(a.path) + '</span></label>');
  if (!r) return;
  await DEL('/artist/' + a.id + (r.files ? '?deleteFiles=1' : '')); S.artists = null; toast('Deleted ' + a.name); location.hash = '#/';
};
ACT['ar-rename'] = async () => {
  const a = window._artist, p = await GET('/artist/' + a.id + '/organize');
  const fmt = S.config.media;
  if (!p.albums.length && !p.unmatched.length) { modal('Organize ' + esc(a.name), '<div class="empty">' + icon('ok') + '<p>Every album is already in its own folder and named by your format.</p></div>'); return; }
  const body = '<p class="muted">Each album goes into <span class="mono">' + esc(fmt.album_folder_format) + '</span> inside <span class="mono">' + esc(a.path) + '</span>, tracks are named <span class="mono">' + esc(fmt.standard_track_format) + '</span>, duplicate folders of the same album are merged and emptied folders removed. Nothing is deleted; albums marked <i>Wrong files?</i> are left alone.</p>' +
    (p.albums.length ? '<div class="tablewrap"><table class="t"><thead><tr><th>Album</th><th>From</th><th>To</th><th>Files</th></tr></thead><tbody>' +
      p.albums.map((x, i) => '<tr><td><b>' + esc(x.album) + '</b></td><td class="mono small">' + (x.sources.length ? x.sources.map(z => esc(lastPart(z))).join('<br>') : '<span class="dim">(same folder)</span>') + '</td>' +
        '<td class="mono small" style="color:var(--ok)">' + esc(lastPart(x.target)) + '</td><td class="nowrap"><a href="#" data-act="org-files" data-i="' + i + '">' + x.files.length + ' file' + (x.files.length === 1 ? '' : 's') + '</a></td></tr>' +
        '<tr class="orgf" data-i="' + i + '" style="display:none"><td colspan="4">' + x.files.map(f => '<div class="mono small" style="color:var(--err)">− ' + esc(f.old) + '</div><div class="mono small" style="color:var(--ok);margin-bottom:6px">+ ' + esc(f.new) + '</div>').join('') + '</td></tr>').join('') +
      '</tbody></table></div>' : '<div class="notice ok">' + icon('ok') + '<div>All matched albums are already organized.</div></div>') +
    (p.unmatched.length ? '<div class="notice warn" style="margin-top:14px">' + icon('warn') + '<div><b>' + p.unmatched.length + ' folder(s) don\'t match any album on MusicBrainz</b> and are left as they are:<br>' + p.unmatched.map(u => '<span class="mono small">' + esc(lastPart(u)) + '</span>').join('<br>') + '</div></div>' : '');
  const m = modal('Organize ' + esc(a.name) + ' — ' + p.albums.length + ' albums, ' + p.files + ' files', body,
    { cls: 'xwide', footer: '<button class="btn" data-close>Cancel</button><button class="btn primary" data-ok ' + (p.albums.length ? '' : 'disabled') + '>' + icon('folder', 16) + ' Organize</button>' });
  m.querySelector('[data-ok]').onclick = () => { closeModal(m); command('OrganizeArtist', { artist_id: a.id }, 'Organize ' + a.name); };
};
ACT['org-files'] = b => { const r = b.closest('.overlay').querySelector('tr.orgf[data-i="' + b.dataset.i + '"]'); r.style.display = r.style.display === 'none' ? '' : 'none'; };
ACT['lib-organize'] = async () => {
  const rows = await GET('/organize');
  const todo = rows.filter(r => r.files);
  if (!rows.length) { modal('Organize library', '<div class="empty">' + icon('ok') + '<p>Everything is organized.</p></div>'); return; }
  const m = modal('Organize library', '<p class="muted">Puts every matched album into its own folder named <span class="mono">' + esc(S.config.media.album_folder_format) + '</span>, renames tracks to your format and merges duplicate album folders, for every artist below. Open an artist and use <b>Organize</b> there to see the exact file list first.</p>' +
    '<div class="tablewrap"><table class="t"><thead><tr><th>Artist</th><th>Albums</th><th>Folders merged/renamed</th><th>Files</th><th>Unmatched folders</th></tr></thead><tbody>' +
    rows.map(r => '<tr><td><a href="#/artist/' + r.artist_id + '">' + esc(r.artist) + '</a></td><td>' + r.albums + '</td><td>' + r.folders + '</td><td>' + r.files + '</td><td>' + (r.unmatched ? '<span class="pill warn">' + r.unmatched + '</span>' : '0') + '</td></tr>').join('') + '</tbody></table></div>',
    { cls: 'wide', footer: '<button class="btn" data-close>Cancel</button><button class="btn primary" data-ok ' + (todo.length ? '' : 'disabled') + '>' + icon('folder', 16) + ' Organize ' + todo.length + ' artists</button>' });
  m.querySelector('[data-ok]').onclick = () => { closeModal(m); command('OrganizeAll', {}, 'Organize library'); };
};
ACT['ar-mi'] = b => manualImport(b.dataset.path, window._artist);

/* ================================================================ album details (tracks + files + history + search) */
ACT['al-open'] = b => albumModal(+b.dataset.id);
ACT['al-isearch'] = b => albumModal(+b.dataset.id, 'search');
async function albumModal(id, tab, trackIds, options) {
  options = options || {};
  const al = await GET('/album/' + id);
  if (options.replace && !options.replace.isConnected) return;
  const open = () => modal(esc(al.title) + (al.disambiguation ? ' <span class="muted" style="font-weight:400">(' + esc(al.disambiguation) + ')</span>' : '') + ' <span class="muted" style="font-weight:400">· ' + esc(al.artist_name) + '</span>', '<div id="altabs"></div>', { cls: 'xwide album-details', noFocus: true, onClose:options.onDone,
    footer:(options.onBack ? '<button class="btn" id="album-flow-back">Back</button>' : '') + '<button class="btn" data-close>' + (options.onBack ? 'Cancel' : 'Close') + '</button>',
    footerLeft: trackIds ? '' : '<div class="album-actions"><div class="album-action-row" role="group" aria-label="Download music">' +
      '<button class="btn primary" data-act="al-songs">' + icon('download', 16) + ' Choose songs to download</button>' +
      '<button class="btn" data-act="al-search" data-id="' + al.id + '" title="Automatically choose a suitable release for the whole album">' + icon('search', 16) + ' Automatic search · whole album</button>' +
      (libraryOnly() ? '' : '<button class="btn" data-act="upgrade-album" data-id="' + al.id + '">Check for upgrades</button>') +
      '<button class="btn" id="album-interactive" title="Choose a whole-album release yourself; nothing downloads until you choose">' + icon('user', 16) + ' Interactive search · whole album</button></div>' +
      '<div class="album-action-row" role="group" aria-label="Manage local files"><button class="btn" data-act="mi-open" data-id="' + al.id + '">' + icon('import', 16) + ' Manual import</button>' + (al.extra_files.length + al.tracks.filter(t => t.track_file_id).length ? '<button class="btn" data-act="al-delfiles" data-id="' + al.id + '">' + icon('trash', 16) + ' Delete files</button>' : '') + '</div></div>' });
  const m = options.replace ? advanceModal(options.replace, open) : open();
  m._album = al;
  m._focusTrack = options.focusTrack;
  m._trackIds = trackIds || null;
  m._onGrabbed = options.onGrabbed;
  m._youtubeSources = options.youtubeSources || [];
  m._onPluginQueued = options.onPluginQueued;
  if (options.onBack) $('#album-flow-back', m).onclick = () => advanceModal(m, options.onBack);
  const tabs = [['tracks', 'Tracks & files'], ['sleeve','Sleeve Notes'], ['search', m._trackIds ? 'Releases for selected songs' : 'Interactive search · whole album'], ['explanation', 'Search details'], ['history', 'History'], ['release', 'Edition'],['memory','Time Machine']].filter(x => !libraryOnly() || !['search','explanation'].includes(x[0]));
  const show = t => {
    if(m._sleeveGuard&&!m._sleeveGuard())return;
    m._sleeveGuard=null;m._canClose=null;
    $('#altabs', m).innerHTML = '<div class="tabs">' + tabs.map(x => '<button data-tab="' + x[0] + '" class="' + (x[0] === t ? 'on' : '') + '">' + x[1] + '</button>').join('') + '</div><div id="altab"></div>';
    $$('.tabs button', m).forEach(bt => bt.onclick = () => show(bt.dataset.tab));
    Promise.resolve(({ tracks: albumTracks, sleeve:(m,a)=>albumSleeve(m,a),memory:(m,a)=>albumTimeMachine(m,a), search: albumSearch, explanation: careSearchDetails, history: albumHistory, release: albumRelease })[t](m, al)).catch(e=>{if(m.isConnected)toast(e.message,'err');});
    if(t==='tracks' && m._focusTrack){const row=$('[data-track-id="'+m._focusTrack+'"]',m);if(row){row.classList.add('search-track-match');row.scrollIntoView({block:'center'});}}
  };
  if (!m._trackIds && !libraryOnly()) $('#album-interactive', m).onclick = () => show('search');
  show(libraryOnly() && tab === 'search' ? 'tracks' : tab || 'tracks');
  return m;
}
function albumTracks(m, al) {
  const media=[...new Set(al.tracks.map(track=>track.medium))];
  const revision=Math.max(al.artwork_version||0,S.artworkRevision||0);
  const files=al.tracks.filter(track=>track.track_file_id),runtime=al.tracks.reduce((total,track)=>total+(track.duration||0),0);
  $('#altab',m).innerHTML='<section class="album-overview"><div class="album-cover-block"><div class="album-cover-frame"><span class="album-cover-placeholder">'+icon('disc',64)+'</span><img data-album-cover src="'+B+'/api/v1/mediacover/album/'+al.id+'?v='+revision+'&mbid='+encodeURIComponent(al.mbid||'')+'" alt="Album cover" onerror="this.hidden=true"></div><button class="btn" id="album-artwork">'+icon('edit',15)+' Choose artwork</button></div><div class="album-overview-main"><a class="album-credit" href="#/artist/'+al.artist_id+'" data-close>'+esc(al.artist_credit||al.artist_name)+'</a><p class="muted">'+esc([year(al.release_date),al.album_type,...al.secondary_types].filter(Boolean).join(' · '))+'</p><div class="row album-state">'+spill(al.download_status||al.status)+' '+qpill(al.quality,al.quality_title)+'</div><div class="album-statline"><div><b>'+al.tracks_have+' <span>/ '+al.track_count+'</span></b><small>Songs in your library</small></div><div><b>'+dur(runtime)+'</b><small>Running time</small></div><div><b>'+size(al.size_on_disk)+'</b><small>On disk</small></div></div>'+(files.length?'<button class="btn primary" data-act="play-album" data-id="'+al.id+'">'+icon('play',17)+' Play album</button><p class="muted small">Plays the songs already in your library.</p>':'<p class="muted">No music files in this album yet. Use Manual import to add files you already have.</p>')+'</div></section>'+
    '<div class="row music-tools" id="missing-sources" hidden><strong>'+ (al.tracks.length-files.length)+' missing</strong><button class="btn" hidden id="missing-soul">Find on Soulseek</button><button class="btn" hidden id="missing-yt">Find on YouTube</button></div>'+
    '<div class="album-track-heading"><h3>Track list</h3><span class="muted small">'+al.tracks.length+' songs'+(media.length>1?' · '+media.length+' discs':'')+'</span></div><div class="tablewrap"><table class="tracks album-tracklist"><thead><tr><th>#</th><th>Song</th><th>Length</th><th>Quality</th><th>In library</th></tr></thead><tbody>'+al.tracks.map(track=>(media.length>1&&track.number===1?'<tr><td colspan="5" class="album-disc-heading">Disc '+track.medium+'</td></tr>':'')+
    '<tr data-track-id="'+track.id+'" class="'+(track.track_file_id?'':'miss')+'"><td class="n">'+(track.track_file_id?'<button class="iconbtn track-play" title="Play song" aria-label="Play song: '+esc(track.title)+'" data-act="play-track" data-id="'+track.id+'" data-album="'+al.id+'">'+icon('play',14)+'</button>':'')+track.number+'</td><td class="album-song-title"><b>'+esc(track.title)+'</b></td><td class="nowrap small">'+dur(track.duration)+'</td><td>'+qpill(track.file_quality,track.file_quality_title)+'</td><td><span class="pill '+(track.track_file_id&&!track.file_missing?'ok':track.file_missing?'warn':'')+'">'+(track.file_missing?'File missing':track.track_file_id?'Available':'No file')+'</span></td></tr>').join('')+'</tbody></table></div>'+(!al.tracks.length?'<div class="empty small">No tracklist yet. Try Refresh & scan on the artist page.</div>':'')+
    '<details class="album-technical"><summary>Details · folders, files & MusicBrainz</summary><div class="kv small"><div>Released</div><div>'+esc(fdate(al.release_date)||'Unknown')+'</div><div>MusicBrainz</div><div><a href="https://musicbrainz.org/release-group/'+al.mbid+'" target="_blank" rel="noopener">Release group</a>'+(al.release_mbid?' · <a href="https://musicbrainz.org/release/'+al.release_mbid+'" target="_blank" rel="noopener">Tracklist edition</a>':'')+'</div></div><div class="pathbox"><span class="k">Folder on disk</span>'+esc(al.folder||'No files yet')+'</div><div class="pathbox"><span class="k">New imports go to</span>'+esc(al.expected_folder)+'</div>'+(files.length?'<h4>Audio files</h4><div class="tablewrap"><table class="tracks"><tbody>'+files.map(track=>'<tr><td><b>'+esc(track.title)+'</b></td><td class="path">'+esc(track.file_path||'')+'</td><td class="nowrap small">'+size(track.file_size)+' '+(track.bits?track.bits+'-bit':track.bitrate?track.bitrate+' kbps':'')+'</td></tr>').join('')+'</tbody></table></div>':'')+
    (al.extra_files.length?'<h4>Other files</h4><p class="muted small">Files in this folder that are not matched to a track.</p><table class="tracks"><tbody>'+al.extra_files.map(file=>'<tr><td class="path">'+esc(file.path)+'</td><td>'+size(file.size)+'</td><td>'+qpill(file.quality)+'</td><td><button class="iconbtn" title="Delete this file" data-act="tf-del" data-id="'+file.id+'">'+icon('trash',16)+'</button></td></tr>').join('')+'</tbody></table>':'')+'</details>';
  if(files.length<al.tracks.length && !libraryOnly()){
    const panel=$('#missing-sources',m);
    const offer=(provider,button)=>{
      if(!panel.isConnected)return;
      panel.hidden=false;button.hidden=false;
      button.onclick=()=>youtubePluginBatch(al.tracks.filter(t=>!t.track_file_id).map(t=>({
        song:Object.assign({album:al.title,artist:al.artist_name,album_id:al.id},t)
      })),{provider,autoFind:true});
    };
    GET('/soulseek').then(s=>{if(s.available)offer('soulseek',$('#missing-soul',m));}).catch(()=>{});
    GET('/downloadplugins').then(ps=>{if(ps.some(p=>p.id==='youtube'&&p.available))offer('youtube',$('#missing-yt',m));}).catch(()=>{});
  }
  $('#album-artwork',m).onclick=()=>chooseAlbumArtwork(al,changed=>{
    al.artwork_version=changed.artwork_version;S.artworkRevision=Math.max(S.artworkRevision||0,changed.artwork_version);
    if(m.isConnected)albumTracks(m,al);refreshPage();
  });
}
ACT['ar-artwork'] = () => chooseArtistArtwork(window._artist, result => { window._artistArtworkRevision=result.artwork_version; S.artists=null; const main=$('#main'); if(main && main._artistView) main._artistView.snapshot=null; refreshPage(); });
function chooseArtistArtwork(al,saved) {
  const search='https://www.google.com/search?tbm=isch&q='+encodeURIComponent(al.name+' artist photo');
  const m=modal('Choose artwork · '+esc(al.name),'<p>Upload an image or paste its image address. Preview it, then save it to this artist.</p><div class="artwork-editor"><div id="artwork-preview" class="artwork-preview"><span>'+icon('disc',64)+'</span></div><div class="grow"><label for="artwork-file">Image file</label><input type="file" id="artwork-file" accept="image/jpeg,image/png,image/webp"><p class="muted small">JPEG, PNG or WebP · up to 8 MB</p><label for="artwork-url">Or paste an image URL</label><input type="url" id="artwork-url" placeholder="https://…/cover.jpg"><button class="btn" id="artwork-load" style="margin-top:10px">Preview image</button><p><a href="'+search+'" target="_blank" rel="noopener noreferrer">Find an image on Google Images ↗</a></p><p class="muted small">From Google, open the image’s source and copy the image address, or save the picture and upload it here. Artwork is stored with Audarr and included in its backups.</p></div></div><p id="artwork-message" role="status"></p>',{cls:'wide',noFocus:true,footer:'<button class="btn" data-close>Cancel</button><button class="btn primary" id="artwork-save" disabled>Save artwork</button>'});
  const file=$('#artwork-file',m),url=$('#artwork-url',m),button=$('#artwork-save',m),load=$('#artwork-load',m),message=$('#artwork-message',m);let token=null,generation=0;
  const reset=()=>{generation++;token=null;button.disabled=true;message.textContent='';$('#artwork-preview',m).innerHTML='<span>'+icon('disc',64)+'</span>';};
  const preview=async()=>{
    reset();const request=generation;load.disabled=true;message.textContent='Preparing preview…';
    try{
      let body;
      if(file.files[0]){
        if(file.files[0].size>8*1024*1024)throw Error('Choose an image smaller than 8 MB.');
        const data=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result).split(',')[1]);reader.onerror=()=>reject(Error('The image file could not be read.'));reader.readAsDataURL(file.files[0]);});body={image:data};
      }else{if(!url.value.trim())throw Error('Choose an image file or paste an image URL.');body={url:url.value.trim()};}
      const result=await POST('/artist/'+al.id+'/artwork/preview',body);
      if(!m.isConnected||request!==generation)return;
      token=result.preview;$('#artwork-preview',m).innerHTML='<img src="'+result.image+'" alt="Artwork preview">';message.textContent=result.width+' × '+result.height+' pixels · Ready to save';button.disabled=false;
    }catch(error){if(m.isConnected&&request===generation)message.textContent=error.message;}
    finally{if(m.isConnected&&request===generation)load.disabled=false;}
  };
  file.onchange=()=>{url.value='';preview();};url.oninput=()=>{file.value='';reset();load.disabled=false;};
  load.onclick=preview;
  button.onclick=async()=>{
    if(!token)return;button.disabled=true;load.disabled=true;file.disabled=true;url.disabled=true;
    try{const result=await POST('/artist/'+al.id+'/artwork',{preview:token});if(!m.isConnected)return;closeModal(m);saved(result);toast('Artist image saved');}
    catch(error){if(m.isConnected){message.textContent=error.message;button.disabled=false;load.disabled=false;file.disabled=false;url.disabled=false;}}
  };
}

function chooseAlbumArtwork(al,saved) {
  const search='https://www.google.com/search?tbm=isch&q='+encodeURIComponent((al.artist_credit||al.artist_name)+' '+al.title+' album cover');
  const m=modal('Choose artwork · '+esc(al.title),'<p>Upload an image or paste its image address. Preview it, then save it to this album.</p><div class="artwork-editor"><div id="artwork-preview" class="artwork-preview"><span>'+icon('disc',64)+'</span></div><div class="grow"><label for="artwork-file">Image file</label><input type="file" id="artwork-file" accept="image/jpeg,image/png,image/webp"><p class="muted small">JPEG, PNG or WebP · up to 8 MB</p><label for="artwork-url">Or paste an image URL</label><input type="url" id="artwork-url" placeholder="https://…/cover.jpg"><button class="btn" id="artwork-load" style="margin-top:10px">Preview image</button><p><a href="'+search+'" target="_blank" rel="noopener noreferrer">Find an image on Google Images ↗</a></p><p class="muted small">From Google, open the image’s source and copy the image address, or save the picture and upload it here. Artwork is stored with Audarr and included in its backups.</p></div></div><label class="chk artwork-embed-option"><input type="checkbox" id="artwork-embed-on-save"> Embed artwork in existing track files when saving</label><p class="muted small">FLAC, MP3, M4A/ALAC, Ogg Vorbis, Opus, WAV and AIFF. Other formats are reported as unsupported.</p><button class="btn" id="artwork-embed-current">Embed the current cover in track files</button><p id="artwork-message" role="status"></p>',{cls:'wide',noFocus:true,footer:'<button class="btn" data-close>Cancel</button><button class="btn primary" id="artwork-save" disabled>Save artwork</button>'});
  const file=$('#artwork-file',m),url=$('#artwork-url',m),button=$('#artwork-save',m),load=$('#artwork-load',m),message=$('#artwork-message',m);let token=null,generation=0;
  const reset=()=>{generation++;token=null;button.disabled=true;message.textContent='';$('#artwork-preview',m).innerHTML='<span>'+icon('disc',64)+'</span>';};
  const preview=async()=>{
    reset();const request=generation;load.disabled=true;message.textContent='Preparing preview…';
    try{
      let body;
      if(file.files[0]){
        if(file.files[0].size>8*1024*1024)throw Error('Choose an image smaller than 8 MB.');
        const data=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result).split(',')[1]);reader.onerror=()=>reject(Error('The image file could not be read.'));reader.readAsDataURL(file.files[0]);});body={image:data};
      }else{if(!url.value.trim())throw Error('Choose an image file or paste an image URL.');body={url:url.value.trim()};}
      const result=await POST('/album/'+al.id+'/artwork/preview',body);
      if(!m.isConnected||request!==generation)return;
      token=result.preview;$('#artwork-preview',m).innerHTML='<img src="'+result.image+'" alt="Artwork preview">';message.textContent=result.width+' × '+result.height+' pixels · Ready to save';button.disabled=false;
    }catch(error){if(m.isConnected&&request===generation)message.textContent=error.message;}
    finally{if(m.isConnected&&request===generation)load.disabled=false;}
  };
  file.onchange=()=>{url.value='';preview();};url.oninput=()=>{file.value='';reset();load.disabled=false;};
  load.onclick=preview;
  $('#artwork-embed-current',m).onclick=()=>{closeModal(m);embedAlbumArtwork(al);};
  button.onclick=async()=>{
    if(!token)return;button.disabled=true;load.disabled=true;file.disabled=true;url.disabled=true;
    try{const result=await POST('/album/'+al.id+'/artwork',{preview:token});if(!m.isConnected)return;const embed=$('#artwork-embed-on-save',m).checked;closeModal(m);saved(result);toast('Album artwork saved');if(embed)embedAlbumArtwork(al);}
    catch(error){if(m.isConnected){message.textContent=error.message;button.disabled=false;load.disabled=false;file.disabled=false;url.disabled=false;}}
  };
}

async function embedAlbumArtwork(al) {
  let timer=null,generation=0;
  const m=modal('Embed artwork · '+esc(al.title),'<p>Add this album’s cover to its existing audio files. You can close this window while the background task continues.</p><div id="embed-status" role="status"></div><div id="embed-results"></div>',{cls:'wide',onClose:()=>{generation++;clearTimeout(timer);},footer:'<button class="btn" data-close>Close</button><button class="btn" id="embed-retry" hidden>Retry embedding</button>'});
  const status=$('#embed-status',m),results=$('#embed-results',m),retry=$('#embed-retry',m);
  const begin=async()=>{
    const request=++generation;retry.hidden=true;status.textContent='Queuing artwork update…';
    try{
      const job=await POST('/album/'+al.id+'/artwork/embed');
      const tick=async()=>{
        if(!m.isConnected||request!==generation)return;
        try{
          const report=await GET('/album/'+al.id+'/artwork/embed/'+job.token);
          if(!m.isConnected||request!==generation)return;
          status.textContent=report.state==='complete'?report.updated+' updated · '+report.already_set+' already embedded · '+report.unsupported+' unsupported · '+report.failed+' failed':report.message+' · '+report.done+' of '+report.total;
          const labels={updated:'Updated',already_set:'Already embedded',unsupported:'Unsupported',failed:'Failed'};
          results.innerHTML=report.items.length?'<div class="tablewrap"><table class="t"><thead><tr><th>File</th><th>Result</th><th>Details</th></tr></thead><tbody>'+report.items.map(item=>'<tr><td>'+esc(item.name)+'</td><td>'+esc(labels[item.status]||item.status)+'</td><td class="small">'+esc(item.message||'')+'</td></tr>').join('')+'</tbody></table></div>':'';
          if(report.state==='complete'||report.state==='error'){retry.hidden=!(report.failed||report.state==='error');return;}
        }catch(error){if(m.isConnected&&request===generation)status.textContent='Waiting to reconnect. '+error.message;}
        if(m.isConnected&&request===generation)timer=setTimeout(tick,2000);
      };await tick();
    }catch(error){if(m.isConnected&&request===generation){status.textContent=error.message;retry.hidden=false;}}
  };
  retry.onclick=begin;await begin();
}

async function albumSearch(m, al) {
  const box = $('#altab', m);
  const scope = m._trackIds ? '<div class="notice">Import only ' + m._trackIds.length + ' selected song(s). The release may download a whole album. Monitoring stays unchanged.</div>' : '<p class="muted">Whole album: choose a release to download all songs. Nothing downloads until you choose a release.</p>';
  box.innerHTML = scope + '<div class="loading">Searching indexers</div>';
  let r;
  try { r = await GET('/release?albumId=' + al.id); } catch (e) { box.innerHTML = '<div class="notice err">' + esc(e.message) + '</div>'; return; }
  const rels = r.releases;
  m._rels = rels;
  box.innerHTML = scope + careSearchSummary(r.explanation) + (r.errors.length ? '<div class="notice warn">' + icon('warn') + '<div>' + r.errors.map(esc).join('<br>') + '</div></div>' : '') +
    (r.limited ? '<div class="notice warn">Some older indexer results could not be checked. These are the results from the pages Audarr searched.</div>' : '') +
    (!rels.length ? '<div class="empty">' + icon('search') + '<h2>'+((r.errors.length||r.limited)?'Search incomplete':'No results')+'</h2><p>No results were returned by the sources checked for “' + esc(al.artist_name + ' ' + al.title) + '”.</p></div>' :
      '<div class="muted small" style="margin-bottom:8px">' + rels.length + ' results · ' + rels.filter(x => x.approved).length + ' acceptable. Rejected releases can still be grabbed manually.</div><div class="tablewrap"><table class="t"><thead><tr><th>Source</th><th>Title</th><th>Size</th><th class="hide-sm">Age</th><th>Quality</th><th>Score</th><th></th><th></th></tr></thead><tbody>' +
      rels.map((x, i) => '<tr style="' + (x.approved ? '' : 'opacity:.72') + '"><td class="small nowrap">' + esc(x.indexer) + '</td><td style="word-break:break-word">' + (x.info_url ? '<a href="' + esc(x.info_url) + '" target="_blank" rel="noopener">' + esc(x.title) + '</a>' : esc(x.title)) + '</td>' +
        '<td class="nowrap">' + size(x.size) + '</td><td class="nowrap hide-sm small">' + (x.age_days != null ? Math.round(x.age_days) + 'd' : '') + '</td><td class="nowrap">' + qpill(x.quality, x.quality_title) + (x.quality_inferred ? ' <span class="dim small" title="Not in the release name — estimated from the size">est.</span>' : '') + '</td><td class="score">' + x.score + '</td>' +
        '<td>' + (x.approved ? '<span style="color:var(--ok)" title="Accepted">' + icon('ok') + '</span>' : '<span class="tip" style="color:var(--err)" title="' + esc(x.rejections.join('\n')) + '">' + icon('block') + '</span>') + '</td>' +
        '<td class="act"><button class="btn sm ' + (x.approved ? 'primary' : '') + '" data-act="rel-grab" data-i="' + i + '">' + icon('download', 14) + '</button></td></tr>' +
        (x.approved ? '<tr><td></td><td colspan="7"><details><summary>Why this release?</summary><p>'+esc(x.explanation?.reasons?.join(' ')||'Artist and album matched; quality and safety checks passed.')+'</p><p class="muted small">'+esc(x.edition?.labels?.join(' · ')||'No special edition label')+' · '+esc(x.edition?.note||'')+'</p></details></td></tr>' : '<tr><td></td><td colspan="7" style="padding-top:0"><ul class="rej" style="margin:0;padding-left:16px">' + x.rejections.map(j => '<li>' + esc(j) + '</li>').join('') + '</ul></td></tr>')).join('') + '</tbody></table></div>') +
    (m._trackIds && !rels.some(x=>x.approved) ? '<div class="section" id="release-fallback" hidden><h3>Try another music source</h3><p class="muted small">'+((r.errors.length||r.limited)?'The indexer search was incomplete. You can choose another source.':'No suitable indexer release was found for these songs.')+'</p><div class="row music-tools"><button class="btn" id="release-youtube" hidden>YouTube fallback for selected songs</button><button class="btn" id="release-soulseek" hidden>Soulseek fallback for selected songs</button></div></div>' : '');
  if(m._trackIds && !rels.some(x=>x.approved)) {
    GET('/downloadplugins').then(providers=>{
      if(!m.isConnected||!Array.isArray(providers)||!providers.some(p=>p.id==='youtube'&&p.available))return;
      const panel=$('#release-fallback',m);if(panel){panel.hidden=false;$('#release-youtube',m).hidden=false;}
    }).catch(()=>{});
    $('#release-youtube',m).onclick=()=>{
      const songs=m._trackIds.map(id=>m._youtubeSources.find(s=>s.id===id)||al.tracks.find(s=>s.id===id)).filter(Boolean);
      return youtubePluginBatch(songs.map(song=>({song:Object.assign({album:al.title,artist:al.artist_name},song),url:song.youtube_url||'',indexerMissing:!r.errors.length&&!r.limited})),{
        autoFind:true,onQueued:result=>{if(m._onPluginQueued)m._onPluginQueued(result,m);else{closeModal(m);refreshPage();}}
      });
    };
    GET('/soulseek').then(state=>{if(m.isConnected&&state.available){$('#release-fallback',m).hidden=false;$('#release-soulseek',m).hidden=false;}}).catch(()=>{});
    $('#release-soulseek',m).onclick=()=>{
      const songs=m._trackIds.map(id=>m._youtubeSources.find(s=>s.id===id)||al.tracks.find(s=>s.id===id)).filter(Boolean);
      return soulseekBatch(songs.map(song=>({song:Object.assign({album:al.title,artist:al.artist_name},song),indexerMissing:!r.errors.length&&!r.limited})),{
        autoFind:true,onQueued:result=>{if(m._onPluginQueued)m._onPluginQueued(result,m);else{closeModal(m);refreshPage();}}
      });
    };
  }
}
ACT['rel-grab'] = async b => {
  const m = b.closest('.overlay'), x = m._rels[+b.dataset.i];
  if (!x.approved && !(await confirmBox('Grab rejected release?', 'Audarr rejected this release:<ul class="rej">' + x.rejections.map(j => '<li>' + esc(j) + '</li>').join('') + '</ul>Grab it anyway?', 'Grab anyway'))) return;
  b.disabled = true;
  try {
    await POST('/release', Object.assign({ album_id: m._album.id, release: x }, m._trackIds ? { track_ids: m._trackIds } : {}));
  } catch (e) { b.disabled = false; throw e; }
  toast('Sent to the download client: ' + x.title);
  if (!m.isConnected) return;
  if (m._onGrabbed) m._onGrabbed(m);
  else { closeModal(m); refreshPage(); }
};
async function albumHistory(m, al) {
  $('#altab', m).innerHTML = !al.history.length ? '<div class="empty">No history yet.</div>' : historyTable(al.history, true);
}
function albumRelease(m, al) { careAlbumEdition(m,al); }
ACT['rel-set'] = button => careSetEdition(button);
ACT['tf-del'] = async b => {
  const m = b.closest('.overlay');
  if (!(await confirmBox('Delete file', 'Delete this file from disk' + (S.config.media.recycle_bin ? ' (to the recycle bin)' : '') + '?', 'Delete', true))) return;
  await POST('/trackfile/delete', { ids: [+b.dataset.id] }); toast('File deleted'); b.closest('tr').remove(); refreshPage();
  if (m) { closeModal(m); albumModal(m._album.id); }
};
ACT['al-delfiles'] = async b => {
  const m = b.closest('.overlay'), al = m._album;
  const ids = al.tracks.filter(t => t.track_file_id).map(t => t.track_file_id).concat(al.extra_files.map(f => f.id));
  if (!(await confirmBox('Delete files', 'Delete the ' + ids.length + ' files of <b>' + esc(al.title) + '</b> from disk' + (S.config.media.recycle_bin ? ' (to the recycle bin)' : '') + '?', 'Delete', true))) return;
  await POST('/trackfile/delete', { ids: ids }); toast('Deleted ' + ids.length + ' files'); closeModal(m); refreshPage();
};

/* manual import: pick a folder (or use one), check the files, import into an album */
ACT['mi-open'] = async b => {
  const m = b.closest('.overlay'), al = m._album;
  const p = await browseFolder('/data/downloads');
  if (p) manualImport(p, null, al);
};
async function manualImport(path, artist, album) {
  const albums = album ? [album] : (artist ? artist.albums : []);
  if (!albums.length) { toast('Open an artist or album to choose the destination first.', 'warn'); return; }
  if (albums.length === 1) return trackMatchImport({path, album:albums[0]});
  const m = modal('Choose destination album', '<p class="muted">Next, choose the files and match each one to a song.</p><select id="mialbum">' +
    albums.map(x => '<option value="' + x.id + '">' + esc(x.title) + '</option>').join('') + '</select>',
    {footer:'<button class="btn" data-close>Cancel</button><button class="btn primary" id="mi-next">Choose tracks</button>'});
  $('#mi-next', m).onclick = async () => {
    const selected = albums.find(x => x.id === +$('#mialbum', m).value);
    await trackMatchImport({path, album:selected, replace:m});
  };
}

async function trackMatchImport({path, album, downloadId, replace}) {
  const data = await GET(downloadId ? '/queue/' + downloadId + '/tracks' :
    '/manualimport?path=' + encodeURIComponent(path) + '&albumId=' + album.id);
  album = data.album || album; path = data.path || path;
  if (data.cue && !downloadId) {
    const cue = data.cue;
    const openCue = () => modal('Split album · ' + esc(album.title),
      cue.error ? '<p class="notice warn">' + esc(cue.error) + '</p><p>Keep all original FLAC files and the matching CUE together in one folder, then try again.</p>' :
      '<p>Audarr found ' + cue.titles.length + ' tracks in <b>' + esc(cue.image) + '</b> using ' + esc(cue.sheet) + '.</p>' +
      '<p>Check that these songs belong to this album. Audarr keeps the original files and imports separate lossless tracks.</p>' +
      '<ol>' + cue.titles.map(t => '<li>' + esc(t) + '</li>').join('') + '</ol>',
      {footer:'<button class="btn" data-close>Cancel</button>' + (cue.error ? '' : '<button class="btn primary" id="cue-import">Split and import ' + cue.titles.length + ' tracks</button>')});
    const panel = replace ? advanceModal(replace, openCue) : openCue();
    if (!cue.error) {
      const submit = $('#cue-import',panel);
      submit.onclick = async () => {
        submit.disabled = true;
        try {
          await POST('/manualimport',{album_id:album.id,path,cue_stamp:cue.stamp,force:false});
          closeModal(panel); toast('Album queued for splitting and import'); refreshPage();
        } catch (e) { toast(e.message,'err'); submit.disabled = false; }
      };
    }
    return panel;
  }
  const choices = data.files.map(f => f.track_id || null);
  const identifications = new Map();
  const open = () => modal('Match tracks · ' + esc(album.title),
    '<p class="muted">Choose the files you want and their destination songs. Only those files enter your library. Strong title matches are selected for you; check the recording and edition before importing.</p>' +
    '<div class="pathbox small">' + esc(path) + '</div>' +
    (data.limited_selection ? '<p class="small muted">Destinations are limited to the songs requested for this download.</p>' : '') +
    (data.executables.length ? '<p class="notice err">This folder contains executables. Import is blocked.</p>' : '') +
    '<div class="row music-tools" style="margin:16px 0"><input id="tm-filter" type="search" placeholder="Find a file or song" aria-label="Filter source files"><button class="btn sm" id="tm-clear">Clear selection</button><span class="muted small" id="tm-count" role="status"></span></div>' +
    '<div class="tablewrap"><table class="t"><thead><tr><th>Source file</th><th>Destination song</th></tr></thead><tbody id="tm-files"></tbody></table></div><p class="small muted" id="tm-message" role="status"></p>',
    {cls:'wide', footer:'<button class="btn" data-close>Cancel</button><button class="btn primary" id="tm-import">Import selected tracks</button>'});
  const m = replace ? advanceModal(replace, open) : open();
  const button = $('#tm-import', m);
  const update = () => {
    const ids = choices.filter(Boolean), duplicate = new Set(ids).size !== ids.length;
    $('#tm-count', m).textContent = ids.length + ' selected · ' + (data.files.length - ids.length) + ' skipped';
    $('#tm-message', m).textContent = duplicate ? 'A destination song is used more than once. Choose a different song or skip that file.' : 'Files set to Skip stay out of your library. Existing equal or better quality files are kept.';
    button.disabled = !ids.length || duplicate || !!data.executables.length;
    button.textContent = 'Import ' + ids.length + ' track' + (ids.length === 1 ? '' : 's');
  };
  const render = () => {
    const q = $('#tm-filter', m).value.trim().toLowerCase();
    $('#tm-files', m).innerHTML = data.files.map((f,i) => {
      if (!(f.path + ' ' + f.title + ' ' + f.artist).toLowerCase().includes(q)) return '';
      return '<tr><td style="max-width:360px;overflow-wrap:anywhere"><b>' + esc(f.title || f.path.split(/[\\/]/).pop()) + '</b><div class="small muted">' + esc([f.artist,f.album].filter(Boolean).join(' · ')) + '</div><div class="small mono dim">' + esc(f.path.split(/[\\/]/).pop()) + ' · ' + size(f.size) + '</div></td><td><select data-track-map="' + i + '" aria-label="Destination for ' + esc(f.title || f.path) + '"><option value="">Skip this file</option>' +
        data.tracks.map(t => '<option value="' + t.id + '" ' + (choices[i] === t.id ? 'selected' : '') + '>' + t.medium + '-' + t.number + ' · ' + esc(t.title) + (t.track_file_id ? ' · In library' : '') + '</option>').join('') + '</select><div class="track-identify"><button class="btn sm" data-identify="'+i+'" '+(identifications.get(i)?.busy?'disabled':'')+'>'+(identifications.get(i)?.busy?'Listening to sample…':'Identify by audio')+'</button><div class="small muted" data-identify-result="'+i+'" role="status"></div></div></td></tr>';
    }).join('') || '<tr><td colspan="2">No files found.</td></tr>';
    $$('[data-track-map]', m).forEach(s => s.onchange = () => { choices[+s.dataset.trackMap] = +s.value || null; update(); });
    const showResult = i => {
      const result=identifications.get(i),box=$('[data-identify-result="'+i+'"]',m);if(!box||!result||result.busy)return;
      box.textContent=result.error||(!result.found?'No recording identified. Choose the destination song yourself.':[result.artist,result.title,result.album].filter(Boolean).join(' · '));
      if(result.suggested_track_id){
        const apply=document.createElement('button');apply.className='btn sm';apply.textContent='Use suggestion';
        apply.onclick=()=>{choices[i]=result.suggested_track_id;render();};box.appendChild(document.createElement('br'));box.appendChild(apply);
        const note=document.createElement('p');note.textContent=result.message;box.appendChild(note);
      }
    };
    $$('[data-identify]',m).forEach(b=>{const i=+b.dataset.identify;showResult(i);b.onclick=async()=>{
      identifications.set(i,{busy:true});render();
      try{const result=await POST('/extension-hooks/identify',{album_id:album.id,path,download_id:downloadId,file:data.files[i]});if(!m.isConnected)return;identifications.set(i,result);}
      catch(e){if(!m.isConnected)return;identifications.set(i,{error:e.message});}
      render();
    };});
    update();
  };
  $('#tm-filter', m).oninput = render;
  $('#tm-clear', m).onclick = () => { choices.fill(null); render(); };
  button.onclick = async () => {
    button.disabled = true;
    const file_matches = data.files.flatMap((f,i) => {
      if (!choices[i]) return [];
      const t = data.tracks.find(t => t.id === choices[i]);
      return [{path:f.path,size:f.size,mtime_ns:f.mtime_ns,track_id:t.id,
        track:{mbid:t.mbid,medium:t.medium,number:t.number,title:t.title}}];
    });
    try {
      await POST(downloadId ? '/queue/' + downloadId + '/tracks' : '/manualimport',
        {album_id:album.id,path,file_matches,force:false});
      closeModal(m); toast('Selected tracks queued for import'); refreshPage();
    } catch (e) { toast(e.message, 'err'); update(); }
  };
  render();
  return m;
}

// The review is scoped to this dialog. Closing it stops dispatching further searches.
ACT['upgrade-artist'] = () => {
  const ids=Array.from(document.querySelectorAll('[data-up-album]:checked'),el=>+el.dataset.upAlbum);
  return ids.length ? checkUpgrades('album',ids) : checkUpgrades('artist',[window._artist.id]);
};
ACT['upgrade-artists'] = () => checkUpgrades('artist',[...libSelected]);
ACT['upgrade-album'] = b => checkUpgrades('album',[+b.dataset.id]);

async function checkUpgrades(kind, ids) {
  let stop = false, checking = true, count = 0, errors = 0;
  const dialog = modal('Check for upgrades',
    '<p class="muted">Only existing tracks below your quality cutoff are checked. Review each match before queuing. Indexers may fetch a full release, but only selected tracks are eligible for import.</p>'+
    '<p id="up-progress" role="status">Checking your quality profiles…</p><p class="muted" id="up-wait"></p>'+
    '<div id="up-results"></div>', {cls:'wide',footer:'<button class="btn" id="up-stop">Stop search</button><button class="btn" data-close>Close</button>',onClose:()=>{stop=true;}});
  const progress=$('#up-progress',dialog), wait=$('#up-wait',dialog), results=$('#up-results',dialog), cancel=$('#up-stop',dialog);
  cancel.onclick=()=>{stop=true;cancel.disabled=true;progress.textContent='Stopping after the current search…';};
  const timer=setInterval(async()=>{
    if(!dialog.isConnected||!checking)return;
    try {const r=await GET('/soulseek/pacing');if(checking)wait.textContent=r.message;} catch {}
  },3000);
  function showOffer(album, offer) {
    count++;
    const box=document.createElement('section');
    box.style.cssText='padding:14px 0;border-top:1px solid var(--line,#80808040);overflow-wrap:anywhere';
    box.innerHTML='<b>'+esc(album.artist)+' · '+esc(album.title)+'</b><p>'+esc(offer.title)+' · '+esc(offer.provider||offer.source)+' ('+esc(offer.source)+')</p>'+
      offer.tracks.map(t=>'<label style="display:block;padding:5px"><input type="checkbox" value="'+t.id+'"> '+esc(t.title)+' · '+esc(t.quality)+' → '+esc(offer.quality)+'</label>').join('')+
      '<button class="btn primary sm" disabled>Queue selected upgrades</button> <span role="status"></span>';
    const button=$('button',box), message=$('span',box);
    const selected=()=>Array.from(box.querySelectorAll('input:checked'),el=>+el.value);
    box.onchange=()=>{button.disabled=!selected().length;};
    button.onclick=async()=>{
      button.disabled=true;box.onchange=null;
      const tracks=selected();
      box.querySelectorAll('input').forEach(el=>el.disabled=true);
      try {
        const r=await POST('/upgrade/approve',{key:offer.key,tracks});
        message.textContent='Queued '+r.queued+' · See Activity';
      } catch(e) {message.textContent=e.message+' Check again to retry.';}
    };
    results.append(box);
  }
  try {
    const plan=await POST('/upgrade/plan',{kind,ids});
    if(!plan.albums.length){progress.textContent='No upgrades needed. No existing tracks qualify under the current profiles.';return;}
    if(!plan.sources.length){progress.textContent='No search sources enabled. Check Settings.';return;}
    for(const [i,album] of plan.albums.entries()){
      if(stop||!dialog.isConnected)break;
      let remaining=album.tracks.map(t=>t.id);
      for(const source of plan.sources){
        if(!remaining.length||stop||!dialog.isConnected)break;
        const before=remaining.length;
        const groups=source==='soulseek'?remaining.map(id=>[id]):[remaining];
        for(const [j,tracks] of groups.entries()){
          if(stop||!dialog.isConnected)break;
          progress.textContent='Album '+(i+1)+' of '+plan.albums.length+' · '+album.title+' · '+source+' '+(j+1)+'/'+groups.length+' · '+count+' matches';
          try {
            const offer=await POST('/upgrade/find',{album_id:album.id,source,tracks});
            if(!dialog.isConnected)return;
            if(offer.key){
              showOffer(album,offer);
              remaining=remaining.filter(id=>!offer.tracks.some(t=>t.id===id));
              if(source!=='soulseek')break;
            }
          } catch(e){
            if(errors++<5){const p=document.createElement('p');p.textContent=album.title+' · '+source+' · '+e.message;results.append(p);}
            break;
          }
        }
        if(source!=='soulseek'&&remaining.length<before)break;
      }
    }
    progress.textContent=(stop?'Stopped. ':'')+(count?count+(count===1?' match for review.':' matches for review.'):errors?'No confirmed matches.':'No upgrade found.')+
      (errors?' '+errors+' incomplete searches.':'');
  } catch(e) {progress.textContent=e.message;}
  finally {checking=false;clearInterval(timer);wait.textContent='';cancel.hidden=true;}
}

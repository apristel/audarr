/* Explicit song selection and a browse-only YouTube Music library. */
ACT['ar-songs'] = async () => {
  const artist = window._artist;
  const songs = await GET('/artist/' + artist.id + '/songs');
  chooseSongs(songs, artist.name);
};
ACT['al-songs'] = b => {
  const previous = b.closest('.overlay'), al = previous._album;
  advanceModal(previous, () => chooseSongs(al.tracks.map(t => Object.assign({}, t, {album:al.title})), al.title,
    {backLabel:'Back to album',onBack:() => albumModal(al.id)}));
};

function chooseSongs(songs, title, options) {
  options = options || {};
  const queued = options.queued || new Set();
  const selected = new Set(options.selectedIds || []);
  const m = modal('Choose songs · ' + esc(title),
    '<p class="muted">Select the songs you want, then find available releases. Nothing downloads until you choose a release. This does not turn on monitoring.</p>' +
    '<input type="search" id="songfilter" placeholder="Filter songs or albums" aria-label="Filter songs or albums">' +
    '<div class="row wrap" style="margin:12px 0"><button class="btn sm" id="songs-all">Select visible</button><button class="btn sm" id="songs-clear">Clear selection</button><span id="songcount" role="status"></span></div><div id="songrows"></div>',
    {cls:'xwide', onClose:options.onDone, footer:'<button class="btn" id="songs-back">' + (options.onBack ? esc(options.backLabel || 'Back') : 'Cancel') + '</button><button class="btn primary" id="songs-review" disabled>Find releases</button>'});
  $('#songfilter', m).value = options.filter || '';
  const state = () => ({selectedIds:[...selected],filter:$('#songfilter', m).value,queued});
  const visible = () => {
    const q = $('#songfilter', m).value.toLowerCase().trim();
    return songs.filter(s => (s.title + ' ' + s.album).toLowerCase().includes(q));
  };
  const render = () => {
    const rows = visible();
    $('#songrows', m).innerHTML = rows.length ? '<div class="tablewrap"><table class="t"><thead><tr><th></th><th>Song</th><th>Album</th><th>Status</th></tr></thead><tbody>' + rows.map(s =>
      '<tr><td><input type="checkbox" data-song="' + s.id + '" aria-label="Select ' + esc(s.title) + '" ' + (selected.has(s.id) ? 'checked' : '') + '></td><td><b>' + esc(s.title) + '</b></td><td>' + esc(s.album) + '</td><td>' + (s.track_file_id ? '<span class="pill ok">In library</span>' : '<span class="dim">Missing</span>') + '</td></tr>').join('') + '</tbody></table></div>' :
      '<div class="empty">No songs found. If the artist is still loading, refresh the artist and try again.</div>';
    $$('[data-song]', m).forEach(input => input.onchange = () => {
      input.checked ? selected.add(+input.dataset.song) : selected.delete(+input.dataset.song); update();
    });
    update();
  };
  const update = () => {
    $('#songcount', m).textContent = selected.size + ' selected';
    $('#songs-review', m).disabled = !selected.size;
    $('#songs-review', m).textContent = new Set(songs.filter(s => selected.has(s.id)).map(s => s.album_id)).size > 1 ? 'Review selected songs' : 'Find releases';
  };
  $('#songfilter', m).oninput = render;
  $('#songs-all', m).onclick = () => { visible().forEach(s => selected.add(s.id)); render(); };
  $('#songs-clear', m).onclick = () => { selected.clear(); render(); };
  $('#songs-back', m).onclick = () => options.onBack ? advanceModal(m, () => options.onBack(state())) : closeModal(m);
  $('#songs-review', m).onclick = async e => {
    const button = e.currentTarget; button.disabled = true;
    const saved = state();
    try {
      await reviewSongs(songs.filter(s => selected.has(s.id)), {
        replace:m, queued, onDone:options.onDone,
        onBack:() => chooseSongs(songs.filter(s => !queued.has(s.album_id)), title, Object.assign({}, options, saved,
          {selectedIds:songs.filter(s => selected.has(s.id) && !queued.has(s.album_id)).map(s => s.id)}))
      });
    } catch (error) { toast(error.message, 'err'); }
    finally { if (m.isConnected) button.disabled = false; }
  };
  render();
}

async function reviewSongs(songs, options) {
  options = options || {};
  const queued = options.queued || new Set();
  const groups = new Map();
  songs.forEach(s => { if (!groups.has(s.album_id)) groups.set(s.album_id, []); groups.get(s.album_id).push(s); });
  if (!groups.size) return;
  const done = options.onDone || refreshPage;
  const openReleases = async (albumId, previous, back) => {
    const rows = groups.get(albumId);
    return albumModal(albumId, 'search', rows.map(s => s.id), {
      replace:previous, onBack:back, onDone:options.onDone,
      onGrabbed:releaseModal => {
        queued.add(albumId);
        if ([...groups.keys()].every(id => queued.has(id))) advanceModal(releaseModal, done);
        else reviewSongs(songs, Object.assign({}, options, {replace:releaseModal,queued}));
      }
    });
  };
  // One album needs no extra screen repeating the same song list.
  if (groups.size === 1) return openReleases([...groups.keys()][0], options.replace, options.onBack);
  const sent = [...groups.keys()].filter(id => queued.has(id)).length;
  const open = () => modal('Review selected songs', '<p class="muted">Choose a release for each album. ' + sent + ' of ' + groups.size + ' album requests sent. Packed releases may download the whole album; only selected songs are imported.</p>' +
    [...groups].map(([albumId, rows]) => '<div class="section"><h3>' + esc(rows[0].album) + '</h3><p>' + rows.map(r => esc(r.title)).join(' · ') + '</p>' +
      (queued.has(albumId) ? '<span class="pill ok">Sent to download client</span>' : '<button class="btn primary" data-song-album="' + albumId + '">Find releases for ' + rows.length + ' song(s)</button>') + '</div>').join(''),
    {cls:'wide',onClose:options.onDone,footer:(options.onBack ? '<button class="btn" id="review-songs-back">Back to songs</button>' : '') + '<button class="btn" data-close>Done</button>'});
  const m = options.replace ? advanceModal(options.replace, open) : open();
  if (options.onBack) $('#review-songs-back', m).onclick = () => advanceModal(m, options.onBack);
  $$('[data-song-album]', m).forEach(b => b.onclick = async () => {
    b.disabled = true;
    try { await openReleases(+b.dataset.songAlbum, m, () => reviewSongs(songs, Object.assign({}, options, {replace:null,queued}))); }
    catch (error) { toast(error.message, 'err'); }
    finally { if (m.isConnected) b.disabled = false; }
  });
}

page(/^\/youtube$/, async (_match, el) => {
  const state = await GET('/music/youtube');
  const likes = state.collections.find(p => ['LM', 'VLLM'].includes(p.source_id));
  el.innerHTML = '<div class="page music-page"><div class="music-header"><div class="music-mark" aria-hidden="true"><svg width="30" height="30" viewBox="0 0 32 32" fill="none"><circle cx="16" cy="16" r="12" stroke="currentColor" stroke-width="2"/><path d="M13 10.5 22 16l-9 5.5z" fill="currentColor"/></svg></div><div class="music-intro"><h1>YouTube Music</h1><p class="muted">Your favorites, ready for your library.</p></div></div>' +
    '<section class="music-account" aria-label="YouTube Music connection"><div class="music-account-info"><div class="music-connection ' + (state.connected ? 'is-connected' : '') + '" role="status"><i aria-hidden="true"></i>' + (state.connected ? 'Connected · read-only' : 'Not connected') + '</div>' +
    '<h2>' + (state.connected ? 'Your music is connected' : 'Bring your favorites together') + '</h2><p class="muted">' + (state.connected ? 'Refresh your likes and playlists, then choose the songs you want.' : 'Sign in with Google to browse your likes and playlists in Audarr.') + '</p><span class="music-assurance">' + icon('check',14) + ' Read-only access <span aria-hidden="true">·</span> Downloads are always your choice</span></div>' +
    '<div class="music-account-actions">' + (state.connected ? '<button class="btn primary" id="yt-refresh">' + icon('refresh',16) + ' Refresh library</button><button class="btn" id="yt-disconnect">Log out of YouTube Music</button>' : '<button class="btn primary" id="yt-connect">Connect with Google</button>') + '</div></section><p class="muted small">Google sign-in brings in liked videos classified as music and playlists you own. Some saved YouTube Music playlists and song details need a library file import.</p>' +
    '<div class="music-library-heading"><div><h2>Your saved library</h2><p class="muted small">' + state.collections.length + ' saved collection' + (state.collections.length === 1 ? '' : 's') + (likes ? ' · ' + likes.track_count + ' liked songs' : '') + (!state.connected && state.collections.length ? ' · Available while disconnected' : '') + '</p></div><button class="btn sm" id="yt-import">' + icon('import',14) + ' Import library files</button></div>' +
    '<div class="row music-playlist"><label for="yt-playlist">Browse</label><select id="yt-playlist"><option value="">Choose liked songs or a playlist</option>' + state.collections.map(p => '<option value="' + p.id + '">' + esc(p.title) + ' (' + p.track_count + ')</option>').join('') + '</select></div><div id="yt-content">' +
    (state.collections.length ? '<div class="music-empty">' + icon('disc',32) + '<h3>Pick something to explore</h3><p>Choose liked songs or a playlist above to see your tracks.</p></div>' : '<div class="music-empty">' + icon('heart',32) + '<h3>Your favorites belong here</h3><p>Connect your account or import library files to get started.</p></div>') + '</div></div>';
  $('#yt-import', el).onclick = youtubeImport;
  if ($('#yt-connect', el)) $('#yt-connect', el).onclick = youtubeConnect;
  if ($('#yt-disconnect', el)) $('#yt-disconnect', el).onclick = async e => {
    const button = e.currentTarget; button.disabled = true;
    try {
      await POST('/music/youtube/disconnect');
      toast('Logged out of YouTube Music. Saved playlists are still available.'); route();
    } catch (err) { toast(err.message, 'err'); button.disabled = false; }
  };
  let playlistRequest = 0;
  $('#yt-playlist', el).onchange = async e => {
    const request = ++playlistRequest;
    if (!e.target.value) { $('#yt-content', el).innerHTML = ''; return; }
    $('#yt-content', el).innerHTML = '<div class="loading">Opening playlist</div>';
    try {
      const data = await GET('/music/collections/' + e.target.value);
      if (el.isConnected && request === playlistRequest) youtubeTracks($('#yt-content', el), data);
    } catch (err) { if (el.isConnected && request === playlistRequest) $('#yt-content', el).innerHTML = '<div class="notice err">' + esc(err.message) + '</div>'; }
  };
  if (state.connected) {
    $('#yt-refresh', el).onclick = async e => {
      const b = e.currentTarget; b.disabled = true; b.textContent = 'Refreshing…';
      try { await POST('/music/youtube/refresh'); toast('Library refreshed. No downloads started.'); route(); }
      catch (err) { toast(err.message, 'err'); b.disabled = false; b.textContent = 'Refresh library'; }
    };
  }
});

function youtubeImport() {
  const m = modal('Import YouTube Music library', '<p>Choose <b>liked_songs.json</b> and any <b>playlist_….json</b> files from your export. You can select several files at once.</p><p class="muted">This adds a browsable snapshot. No songs are downloaded or monitored.</p><input id="yt-files" type="file" accept=".json,application/json" multiple><p id="yt-import-status" role="status"></p>',
    { footer: '<button class="btn" data-close>Cancel</button><button class="btn primary" id="yt-import-go">Import files</button>' });
  $('#yt-import-go', m).onclick = async e => {
    const files = [...$('#yt-files', m).files];
    if (!files.length) { toast('Choose at least one library file', 'warn'); return; }
    const button = e.currentTarget; button.disabled = true;
    try {
      const collections = [];
      for (const f of files) {
        if (f.size > 24 * 1024 * 1024) throw new Error(f.name + ' is too large (24 MB maximum).');
        const data = JSON.parse(await f.text());
        if (['playlists.json', 'summary.json', 'browser.json'].includes(f.name.toLowerCase())) continue;
        if (!Array.isArray(data.tracks)) throw new Error(f.name + ' does not contain playlist songs.');
        const likes = f.name.toLowerCase() === 'liked_songs.json';
        collections.push({ id: likes ? 'LM' : data.id || data.playlistId || 'file:' + f.name, title: likes ? 'Liked songs' : data.title, tracks: data.tracks });
      }
      if (!collections.length) throw new Error('Choose liked_songs.json or a playlist file containing songs.');
      // Validate locally before sending; import one file per request to stay below the server body limit.
      for (let i = 0; i < collections.length; i++) {
        $('#yt-import-status', m).textContent = 'Importing ' + (i + 1) + ' of ' + collections.length;
        await POST('/music/youtube/import', { collections: [collections[i]] });
      }
      closeModal(m); toast('Library imported. No downloads started.'); route();
    } catch (err) { toast(err.message, 'err'); button.disabled = false; }
  };
}

// Browser timers can be delayed in the Google tab. Resume immediately when Audarr
// regains focus and serialize checks so focus/visibility events cannot race each other.
function watchGoogleSignIn(flow, callbacks) {
  let stopped = false, checking = false, timer = null;
  const stop = () => {
    stopped = true; clearTimeout(timer);
    window.removeEventListener('focus', resume);
    window.removeEventListener('pageshow', resume);
    document.removeEventListener('visibilitychange', resume);
  };
  const finish = message => { stop(); callbacks.ended(message); };
  const check = async () => {
    if (stopped || checking) return;
    clearTimeout(timer);
    if (Date.now() >= flow.expires) { finish('The code expired. Close this window and start sign-in again.'); return; }
    checking = true;
    let delay = 10;
    try {
      const result = await POST('/music/youtube/oauth/poll', {flow_id:flow.flow_id});
      if (stopped) return;
      if (result.state === 'connected') { stop(); callbacks.connected(); return; }
      if (result.state !== 'pending') { finish(result.message || 'Sign-in ended. Close this window and try again.'); return; }
      callbacks.status(result.message || 'Waiting for you to approve read-only access on Google…');
      delay = Math.max(5, result.interval || 5);
    } catch (err) {
      if (stopped) return;
      if (err.status >= 400 && err.status < 500) {
        finish(err.message || 'Sign-in session ended. Close this window and try again.'); return;
      }
      callbacks.status('Sign-in check interrupted. Retrying shortly…');
    } finally {
      checking = false;
      if (!stopped) timer = setTimeout(check, delay * 1000);
    }
  };
  const resume = () => { if (!document.hidden) check(); };
  window.addEventListener('focus', resume);
  window.addEventListener('pageshow', resume);
  document.addEventListener('visibilitychange', resume);
  timer = setTimeout(check, Math.max(5, flow.interval || 5) * 1000);
  return stop;
}

async function youtubeConnect() {
  let state;
  try { state = await GET('/music/youtube'); } catch (e) { toast(e.message, 'err'); return; }
  let flow = null, stopWatching = () => {};
  const m = modal('Connect YouTube Music', '<div id="yt-google-body"><p>Sign in on Google to import your music likes and playlists you own. Audarr never sees your Google password.</p><p class="muted">Google provides account-wide YouTube read access. Audarr cannot use this permission to change playlists or post comments. Google includes liked music videos, but may omit saved playlists from other creators and some song details. You can import library files for those. Reading the library does not start music downloads.</p>' +
    (state.oauth_reconnect_required ? '<div class="notice warn">Reconnect your Google account to use this sign-in option. If you previously granted management permissions, remove Audarr from your Google account connections first.</div>' : '') +
    (!state.sync_available ? '<div class="notice warn">Google sign-in needs ytmusicapi installed on the Audarr server. You can still import exported library files.</div>' : '') +
    '<div id="yt-google-ready" ' + (!state.oauth_configured ? 'hidden' : '') + '><button class="btn primary" id="yt-google-start" ' + (!state.sync_available ? 'disabled' : '') + '>Sign in with Google</button></div>' +
    '<p class="muted small">' + (state.oauth_provider === 'shared' ? 'Audarr handles the Google app setup for you. No Google Cloud account is needed. Sign-in and token renewal pass through Audarr’s sign-in service; library requests go directly from this server to Google. <a href="https://apristel.github.io/audarr/privacy.html" target="_blank" rel="noopener">Privacy</a>.' : 'This server uses a custom Google app.') + '</p>' +
    '<details id="yt-google-setup" style="margin-top:18px"><summary>Advanced: use your own Google app</summary><p>Optional: most installations can use Audarr’s shared sign-in. To use a separate app, enable <b>YouTube Data API v3</b> in your Google Cloud project and create an OAuth client of type <b>TVs and Limited Input devices</b>. If the app is in Testing, add your account as a test user.</p><p><a href="https://console.cloud.google.com/auth/clients" target="_blank" rel="noopener">Open Google Cloud setup</a></p>' +
    formHtml([{k:'client_id', label:'Google client ID', ph:'…apps.googleusercontent.com'}, {k:'client_secret',label:'Google client secret',type:'password'}]) +
    '<p class="muted small">Saved privately on this Audarr server. Changing apps disconnects the current account.</p><button class="btn" id="yt-google-save" ' + (!state.sync_available || state.oauth_environment_managed ? 'disabled' : '') + '>Use custom Google app</button>' +
    (state.oauth_provider === 'custom' && !state.oauth_environment_managed ? ' <button class="btn" id="yt-google-shared">Use Audarr sign-in instead</button>' : '') + '</details></div><p id="yt-google-status" role="status"></p>',
    { onClose: () => {
      stopWatching();
      if (flow) POST('/music/youtube/oauth/cancel', {flow_id:flow.flow_id}).catch(() => {});
    }});
  $('#yt-google-save', m).onclick = async e => {
    const button = e.currentTarget; button.disabled = true;
    try {
      await POST('/music/youtube/oauth/configure', readForm($('#yt-google-setup', m)));
      $('#yt-google-setup', m).open = false;
      $('#yt-google-setup input[type=password]', m).value = '';
      $('#yt-google-ready', m).hidden = false;
      $('#yt-google-status', m).textContent = 'Setup saved. Choose Sign in with Google to connect your account.';
    } catch (err) { $('#yt-google-status', m).textContent = err.message; }
    finally { button.disabled = false; }
  };
  const shared = $('#yt-google-shared', m);
  if (shared) shared.onclick = async () => {
    shared.disabled = true;
    try {
      await POST('/music/youtube/oauth/configure', {use_shared:true});
      closeModal(m); youtubeConnect();
    } catch (error) { $('#yt-google-status', m).textContent = error.message; shared.disabled = false; }
  };
  $('#yt-google-start', m).onclick = async e => {
    const button = e.currentTarget; button.disabled = true;
    try {
      const response = await POST('/music/youtube/oauth/start');
      if (!m.isConnected) { POST('/music/youtube/oauth/cancel', {flow_id:response.flow_id}).catch(() => {}); return; }
      flow = Object.assign(response, {expires:Date.now() + response.expires_in * 1000});
      $('#yt-google-body', m).innerHTML = '<p>Open Google, enter this code, and choose the account you use for YouTube Music:</p><div class="row" style="gap:16px;flex-wrap:wrap;margin:16px 0"><span class="mono" id="yt-google-code" style="font-size:28px;font-weight:bold;letter-spacing:3px;user-select:all">' + esc(flow.user_code) + '</span><button class="btn" id="yt-google-copy" type="button">Copy code</button><span id="yt-copy-status" class="muted small" role="status"></span></div>' +
        '<p><a class="btn primary" href="' + esc(flow.verification_url) + '" target="_blank" rel="noopener noreferrer">Continue on Google</a></p><p class="muted">Keep this window open. After you approve read-only access, Audarr will load your likes and playlists.</p><p class="muted small">The permission should say view your YouTube account. It should not ask to manage videos, playlists, or comments.</p>';
      $('#yt-google-status', m).textContent = 'Waiting for Google approval…';
      $('#yt-google-copy', m).onclick = async () => {
        const code = $('#yt-google-code', m).textContent;
        const status = $('#yt-copy-status', m);
        try {
          if (navigator.clipboard && window.isSecureContext) {
            await navigator.clipboard.writeText(code);
          } else {
            const input = document.createElement('textarea');
            input.value = code;
            input.style.cssText = 'position:fixed;opacity:0';
            m.appendChild(input);
            try {
              input.select();
              if (!document.execCommand('copy')) throw new Error('Copy unavailable');
            } finally { input.remove(); $('#yt-google-copy', m).focus(); }
          }
          status.textContent = 'Code copied';
        } catch (err) {
          status.textContent = 'Select the code and copy it manually.';
        }
      };
      stopWatching = watchGoogleSignIn(flow, {
        status: message => { if (m.isConnected) $('#yt-google-status', m).textContent = message; },
        ended: message => {
          if (m.isConnected) $('#yt-google-status', m).textContent = message;
          flow = null;
        },
        connected: async () => {
          flow = null;
          if (!m.isConnected) return;
          $('#yt-google-body', m).innerHTML = '<div class="loading">Connected. Reading your likes and playlists…</div><p class="muted">This can take a minute for large playlists. No music downloads are started.</p>';
          $('#yt-google-status', m).textContent = '';
          try {
            await POST('/music/youtube/refresh');
            if (m.isConnected) closeModal(m);
            toast('YouTube Music connected and library imported.'); route();
          } catch (err) {
            if (m.isConnected) closeModal(m);
            toast('Connected, but library refresh failed: ' + err.message, 'warn'); route();
          }
        }
      });
    } catch (err) { $('#yt-google-status', m).textContent = err.message; button.disabled = false; }
  };
}

function youtubeTracks(el, collection) {
  const selected = new Set();
  const choices = new Map();
  const view = {};
  el._youtubeView = view;
  const active = () => el.isConnected && el._youtubeView === view;
  const matchKnown = () => collection.tracks.forEach((t, i) => { if (!choices.has(i) && t.matches.length === 1) choices.set(i, t.matches[0]); });
  matchKnown();
  el.innerHTML = '<div class="row music-heading"><h2>' + esc(collection.title) + '</h2><span class="muted small">Updated ' + esc(new Date(collection.updated * 1000).toLocaleString()) + '</span><button class="btn sm" id="yt-remove">Remove playlist</button></div>' +
    '<p class="muted">Select any songs you want. Audarr will help match missing artists and albums before you choose releases. Nothing downloads until you choose a release.</p>' +
    '<div class="row music-tools" style="margin-bottom:12px"><input type="search" id="yt-filter" placeholder="Filter songs or artists" aria-label="Filter songs or artists"><button class="btn" id="yt-pick">Select visible songs</button><button class="btn" id="yt-clear">Clear</button><button class="btn primary" id="yt-review" disabled>Review selected songs</button></div><p id="yt-selected" role="status"></p><div id="yt-tracks"></div>';
  const visible = () => {
    const q = $('#yt-filter', el).value.trim().toLowerCase();
    return collection.tracks.map((t, i) => [t, i]).filter(([t]) => (t.title + ' ' + t.artists.join(' ')).toLowerCase().includes(q));
  };
  const update = () => {
    const pending = [...selected].filter(i => !choices.has(i)).length;
    $('#yt-selected', el).textContent = selected.size + ' selected' + (pending ? ' · ' + pending + ' need matching. Continue to match them without leaving this playlist.' : selected.size ? ' · Ready to choose releases.' : ' · Select songs to get started.');
    $('#yt-review', el).disabled = !selected.size;
    $('#yt-review', el).textContent = pending ? 'Match selected songs' : 'Review selected songs';
  };
  const render = () => {
    $('#yt-tracks', el).innerHTML = '<div class="tablewrap"><table class="t"><thead><tr><th></th><th>Song</th><th>Artist</th><th>Album / library match</th><th></th></tr></thead><tbody>' + visible().map(([t, i]) => {
      const match = choices.get(i);
      return '<tr><td><input type="checkbox" data-yt-pick="' + i + '" aria-label="Select ' + esc(t.title) + '" ' + (selected.has(i) ? 'checked' : '') + '></td><td><b>' + esc(t.title) + '</b>' + (match && match.track_file_id ? ' <span class="pill ok">In library</span>' : '') + '</td><td>' + esc(t.artists.join(', ') || (match && match.artist) || 'Artist not supplied by YouTube') + '</td><td>' +
        (t.matches.length > 1 ? '<select data-yt-edition="' + i + '" aria-label="Choose album for ' + esc(t.title) + '"><option value="">Choose album edition</option>' + t.matches.map(r => '<option value="' + r.id + '" ' + (match && match.id === r.id ? 'selected' : '') + '>' + esc(r.album) + '</option>').join('') + '</select>' : esc(match ? match.album : t.album || 'No library match')) +
        (match && match.title !== t.title ? '<div class="muted small">Matched to: ' + esc(match.title) + '</div>' : '') + '</td><td>' +
        '<button class="btn sm" data-yt-artist="' + i + '">' + (match ? 'Change match' : 'Match song') + '</button></td></tr>';
    }).join('') + '</tbody></table></div>';
    $$('[data-yt-pick]', el).forEach(b => b.onchange = () => {
      const i = +b.dataset.ytPick; b.checked ? selected.add(i) : selected.delete(i); update();
    });
    $$('[data-yt-edition]', el).forEach(b => b.onchange = () => {
      const i = +b.dataset.ytEdition;
      const match = collection.tracks[i].matches.find(r => r.id === +b.value);
      match ? choices.set(i, match) : choices.delete(i); render();
    });
    $$('[data-yt-artist]', el).forEach(b => b.onclick = () => { const i = +b.dataset.ytArtist; selected.add(i); render(); resolve(i, null, choices.has(i)); });
    update();
  };
  $('#yt-filter', el).oninput = render;
  $('#yt-pick', el).onclick = () => { visible().forEach(([_t, i]) => selected.add(i)); render(); };
  $('#yt-clear', el).onclick = () => { selected.clear(); render(); };
  const proceed = () => {
    if (!active()) return;
    const pending = [...selected].find(i => !choices.has(i));
    if (pending !== undefined) { resolve(pending, proceed); return; }
    const songs = [...new Map([...selected].map(i => choices.get(i)).map(r => [r.id, r])).values()];
    const queued = new Set();
    reviewSongs(songs, {queued,onDone:() => {
      if (active()) {
        for (const i of selected) if (queued.has(choices.get(i).album_id)) selected.delete(i);
        render();
      }
    }});
  };
  const resolve = (i, next, change) => {
    const track = collection.tracks[i];
    const matched = song => {
      if (!active()) return;
      choices.set(i, song); render();
      if (next) next();
    };
    if (track.matches.length > 1 && !change) {
      youtubeChooseMatch(track.matches, track.title, matched); return;
    }
    youtubeFindArtist(track, artist => {
      if (!active()) return;
      youtubeLoadArtist(artist, async (songs, loading) => {
        if (!active()) return;
        const refreshed = await GET('/music/collections/' + collection.id);
        if (!active() || !loading.isConnected) return;
        collection = refreshed;
        closeModal(loading);
        matchKnown(); render();
        const match = choices.get(i);
        if (!change && match && songs.some(s => s.id === match.id)) matched(match);
        else youtubeChooseMatch(songs, track.title, matched);
      });
    }, active);
  };
  $('#yt-review', el).onclick = proceed;
  $('#yt-remove', el).onclick = async () => {
    if (await confirmBox('Remove playlist?', 'Remove this imported snapshot from Audarr? Your YouTube Music playlist and music files stay as they are.', 'Remove')) {
      await DEL('/music/collections/' + collection.id); route();
    }
  };
  render();
}

function youtubeFindArtist(track, onArtist, active) {
  const m = modal('Match artist · ' + esc(track.title),
    '<p class="muted">Choose the artist for this song. New artists are added with all albums unmonitored. You will return to your playlist; this starts no downloads.</p>' +
    '<div class="row"><input type="search" id="yt-artist-query" aria-label="Artist name" placeholder="Enter artist name"><button class="btn" id="yt-artist-search">Search artists</button></div><div id="yt-artist-results" style="margin-top:16px"></div>',
    {cls:'wide',footer:'<button class="btn" data-close>Back to playlist</button>'});
  const query = $('#yt-artist-query', m), button = $('#yt-artist-search', m), box = $('#yt-artist-results', m);
  query.value = track.artists[0] || '';
  let request = 0;
  const search = async () => {
    const term = query.value.trim(); if (!term) { query.focus(); return; }
    const current = ++request;
    button.disabled = true; box.innerHTML = '<div class="loading">Searching artists…</div>';
    try {
      const rows = await GET('/artist/lookup?term=' + encodeURIComponent(term));
      if (!m.isConnected || !active() || current !== request) return;
      box.innerHTML = rows.map((a, i) => '<div class="section row music-artist-result">' +
        '<span class="music-artist-avatar" aria-hidden="true"><span>' + esc(a.name.slice(0, 1)) + '</span><img src="' + B + '/api/v1/mediacover/lookup?name=' + encodeURIComponent(a.name) + '" alt="" loading="lazy" onerror="this.remove()"></span>' +
        '<div class="grow"><b>' + esc(a.name) + '</b><p class="muted small">' + esc([a.disambiguation, a.type, a.country, a.begin ? 'since ' + a.begin.slice(0,4) : ''].filter(Boolean).join(' · ')) + '</p>' +
        '<a class="small" href="https://musicbrainz.org/artist/' + esc(a.mbid) + '" target="_blank" rel="noopener">MusicBrainz</a>' + (a.in_library ? ' <span class="pill ok">In library</span>' : '') + '</div>' +
        '<button class="btn" data-yt-add="' + i + '">' + (a.in_library ? 'Use this artist' : 'Add and match song') + '</button></div>').join('') || '<p class="muted">No artists found. Try a different name above.</p>';
      $$('[data-yt-add]', m).forEach(b => b.onclick = () => {
        if (!active()) { closeModal(m); return; }
        const artist = rows[+b.dataset.ytAdd];
        closeModal(m);
        if (artist.in_library) onArtist({id:artist.in_library,name:artist.name});
        else addArtistModal(artist, {browseOnly:true,done:onArtist});
      });
    } catch (err) { if (m.isConnected && current === request) box.innerHTML = '<div class="notice err">' + esc(err.message) + '</div>'; }
    finally { if (m.isConnected && current === request) button.disabled = false; }
  };
  button.onclick = search;
  query.onkeydown = e => { if (e.key === 'Enter') search(); };
  if (query.value) search();
}

function youtubeLoadArtist(artist, onLoaded) {
  let timer;
  const m = modal('Matching songs · ' + esc(artist.name), '<p>Your playlist selection is saved. Loading albums and tracklists; no downloads are started.</p><div id="yt-match-progress" class="loading">Loading artist…</div>',
    {cls:'wide',footer:'<button class="btn" data-close>Back to playlist</button>',onClose:() => clearTimeout(timer)});
  const load = async () => {
    if (!m.isConnected) return;
    try {
      if (artist.refresh_command_id) {
        const job = await GET('/command/' + artist.refresh_command_id);
        if (!m.isConnected) return;
        if (job.status === 'failed') throw new Error('Artist metadata could not load. Refresh the artist, then try matching again.');
        if (job.status !== 'completed') { timer = setTimeout(load, 1500); return; }
      }
      const songs = (await GET('/artist/' + artist.id + '/songs')).map(s => Object.assign({}, s, {artist:artist.name}));
      if (!m.isConnected) return;
      // Keep cancellation effective while the playlist is rematched too.
      await onLoaded(songs, m);
      if (m.isConnected) closeModal(m);
    } catch (err) {
      if (!m.isConnected) return;
      const box = $('#yt-match-progress', m); box.className = 'notice err'; box.textContent = err.message;
    }
  };
  load();
}

function youtubeChooseMatch(songs, title, onMatch) {
  const m = modal('Match song · ' + esc(title), '<p class="muted">Choose the song and album edition you meant. YouTube titles can differ from album tracklists. This only matches the song; you choose a download release next.</p>' +
    '<input type="search" id="yt-song-query" aria-label="Filter artist songs" placeholder="Filter songs or albums"><div id="yt-song-results" style="margin-top:12px"></div>',
    {cls:'wide',footer:'<button class="btn" data-close>Back to playlist</button>'});
  const query = $('#yt-song-query', m);
  const normalized = title.toLowerCase().trim();
  query.value = songs.some(s => s.title.toLowerCase().includes(normalized)) ? title : '';
  const render = () => {
    const term = query.value.trim().toLowerCase();
    const rows = songs.filter(s => (s.title + ' ' + s.album).toLowerCase().includes(term));
    $('#yt-song-results', m).innerHTML = rows.slice(0,100).map(s => '<div class="section row"><div class="grow"><b>' + esc(s.title) + '</b><p class="muted small">' + esc(s.album) + (s.release_date ? ' · ' + esc(s.release_date.slice(0,4)) : '') + '</p></div><button class="btn" data-yt-match="' + s.id + '">Use this song</button></div>').join('') +
      (rows.length > 100 ? '<p class="muted">Showing the first 100 matches. Filter above to narrow the list.</p>' : '') +
      (!rows.length ? '<p class="muted">No songs found. Try another filter. If this song is missing, check the artist’s metadata profile includes singles and EPs, then refresh the artist.</p>' : '');
    $$('[data-yt-match]', m).forEach(b => b.onclick = () => {
      const song = songs.find(s => s.id === +b.dataset.ytMatch);
      closeModal(m); onMatch(song);
    });
  };
  query.oninput = render; render();
}

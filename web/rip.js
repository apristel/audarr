/* Rip CD: remote ripping stations (any PC with a CD drive) -> MusicBrainz Disc ID -> AccurateRip -> FLAC -> library. */
'use strict';
let ripTimer = null;
const RIPST = { identified: ['blue', 'Choose the album'], unknown: ['warn', 'Unknown disc'], queued: ['purple', 'Starting…'], ripping: ['purple', 'Ripping'],
  finalizing: ['purple', 'Verifying & encoding'], rereading: ['warn', 'Re-reading tracks'], done: ['ok', 'In your library'], failed: ['err', 'Failed'], cancelled: ['', 'Cancelled'], removed: ['', 'Disc removed'] };

page(/^\/rip$/, async (m, el, refresh) => {
  const st = await GET('/rip');
  const open = modalStack.length;
  el.innerHTML = '<div class="toolbar">' + tbtn('rip-add', 'add', 'Add ripping station') + '</div><div class="page"><h1>Rip CD</h1>' +
    (S.platform === 'windows' ? '<p class="muted" style="max-width:900px">This PC\'s own CD drive is ready to use as the <b>This PC</b> station. ' + 'To rip on another computer, use <b>Add ripping station</b>.</p>' : '') + '<p class="muted" style="max-width:900px">Rip CDs on <b>any computer with a CD drive</b> — your laptop, a desktop — straight into this library. Audarr identifies the exact pressing by its <b>MusicBrainz Disc ID</b>, checks every track against <b>AccurateRip</b> (other people\'s rips of the same pressing), encodes FLAC, tags it and files it like any download.</p>' +
    (!st.agents.length ? '<div class="empty">' + icon('disc') + '<h2>No ripping station yet</h2><p>Add the computer your CD drive is plugged into: download a small program and double-click it — nothing to install.</p><button class="btn primary" data-act="rip-add">' + icon('add', 16) + ' Add ripping station</button></div>' :
      st.agents.map(ripAgent).join('')) +
    (st.recent.length ? '<h2>Recent rips</h2><div class="tablewrap"><table class="t"><thead><tr><th>Album</th><th>Disc ID</th><th>Drive</th><th>Result</th><th>When</th></tr></thead><tbody>' +
      st.recent.map(j => { const c = j.chosen ? JSON.parse(j.chosen) : {}; return '<tr><td>' + ripArtist(c.artist, j.artist_id) + ' — ' + (j.album_id ? '<a href="#" data-act="al-open" data-id="' + j.album_id + '">' : '') + esc(c.title || '?') + (j.album_id ? '</a>' : '') + '</td><td class="mono small brk">' + esc(j.discid) + '</td><td class="small">' + esc(j.drive_model || '') + '</td><td>' + ripPill(j.state) + ' <span class="small muted">' + esc(j.message || '') + '</span></td><td class="small nowrap">' + ago(j.updated) + '</td></tr>'; }).join('') + '</tbody></table></div>' : '') +
    '<h2>Ripping options</h2><div class="section">' + formHtml([
      { k: 'rip.max_rereads', label: 'Re-read tracks that don\'t verify', type: 'number', help: 'Up to this many extra reads of a track that doesn\'t match AccurateRip. The drive cache is flushed before each re-read so the drive really reads the disc again.' },
      { k: 'rip.verify_unknown', label: 'Test & copy unknown discs', type: 'checkbox', help: 'Disc not in AccurateRip: read every track twice and compare (twice as slow, but proves the rip is consistent).' },
      ...(S.platform === 'windows' ? [{ k: 'rip.local_station', label: 'Use this PC\'s CD drive', type: 'checkbox', help: 'Audarr runs the ripper for this computer\'s own drive itself (the “This PC” station) — no download or pairing needed. Other computers still use Add ripping station.' }] : []),
      { k: 'rip.agent_url', label: 'Ripper connects to', ph: 'e.g. http://192.168.1.10:8690 (empty = this page\'s address)', help: 'The address AudarrRipper.exe uses. Set your LAN address here when you open Audarr through HTTPS or a remote proxy — rips upload hundreds of MB and should stay on your network. Download the ripper again after changing it.' }
    ], flat({ rip: S.config.rip || {} })) + '<div class="formact"><button class="btn" data-act="rip-opts">Save options</button></div></div>' +
    '</div>';
  window._rip = st;
  clearTimeout(ripTimer);
  ripTimer = setTimeout(() => { const typing = document.activeElement && /INPUT|SELECT/.test(document.activeElement.tagName); if (location.hash === '#/rip' && !modalStack.length && !typing) refreshPage(); else if (location.hash === '#/rip') ripTimer = setTimeout(refreshPage, 3000); }, 2000);
});
function ripArtist(name, id) { return id ? '<a href="#/artist/' + id + '" title="Open the artist in your library">' + esc(name || '') + '</a>' : esc(name || ''); }
function ripPill(s) { const x = RIPST[s] || ['', s]; return '<span class="pill ' + x[0] + '">' + x[1] + '</span>'; }
function ripAgent(a) {
  const drives = (a.drives || []).map(d => esc(d.letter + ': ' + (d.vendor + ' ' + d.product).trim())).join(', ');
  const active = a.jobs.filter(j => !['removed', 'cancelled'].includes(j.state));
  const job = active[0];
  return '<div class="section ripst"><div class="riphead"><h3>' + icon('system') + esc(a.name) + '</h3>' +
    (a.online ? '<span class="pill ok">online</span>' : '<span class="pill">' + (a.last_seen ? 'offline · seen ' + ago(a.last_seen) : 'waiting for first connection') + '</span>') +
    '<span class="btns"><button class="iconbtn" title="Pair a computer (download + code)" data-act="rip-cmd" data-id="' + a.id + '">' + icon('download', 16) + '</button><button class="iconbtn" title="Remove station" data-act="rip-del" data-id="' + a.id + '">' + icon('trash', 16) + '</button></span>' +
    '<div class="ripmeta small muted">' + esc(a.hostname || '') + (drives ? ' · ' + drives : '') + '</div></div>' +
    (a.outdated ? '<div class="notice warn">' + icon('warn') + '<div>This ripper is version ' + esc(a.version) + '; version ' + esc(a.latest_version) + ' adds automatic re-reading of tracks that don\'t verify. Close it, <a href="#" data-act="rip-cmd" data-id="' + a.id + '">download the new one</a> and start it again (it asks for a pairing code once).</div></div>' : '') +
    (!job ? '<div class="muted">' + (a.online ? icon('disc', 16) + ' Insert a CD in ' + (drives || 'the drive') + '.' : 'Start AudarrRipper.exe on that computer (it remembers the pairing).') + '</div>' : ripJob(job)) + '</div>';
}
function ripJob(j) {
  const toc = j.toc || {}, n = (toc.last || 0) - (toc.first || 0) + 1, mins = Math.round(((toc.leadout || 0) - ((toc.offsets || [0])[0] || 0)) / 75 / 60);
  let h = '<div class="row wrap" style="gap:10px;margin-bottom:12px">' + ripPill(j.state) + '<span class="muted small">' + n + ' tracks · ' + mins + ' min · Disc ID <span class="mono brk">' + esc(j.discid) + '</span>' +
    ' · read offset ' + (j.read_offset > 0 ? '+' : '') + j.read_offset + (j.offset_known ? '' : ' <span class="pill warn" title="This drive is not in AccurateRip\'s drive list; rips may not verify">unknown drive</span>') + '</span></div>';
  if (j.state === 'identified' || j.state === 'unknown') {
    if (j.candidates.length) {
      h += '<div class="muted small" style="margin-bottom:8px">' + (j.candidates[0].exact ? 'MusicBrainz knows this exact disc:' : 'No exact match; closest releases by track layout:') + '</div><div class="col">' +
        j.candidates.map((c, i) => '<div class="ripcand">' +
          '<img src="https://coverartarchive.org/release/' + c.release_mbid + '/front-250" onerror="this.style.visibility=\'hidden\'">' +
          '<div class="info"><b style="font-size:15px">' + ripArtist(c.artist, c.artist_id) + ' — ' + esc(c.title) + '</b>' + (c.artist_id ? ' <span class="pill ok" title="This artist is already in your library">in library</span>' : '') + (c.disambiguation ? ' <span class="muted">(' + esc(c.disambiguation) + ')</span>' : '') +
          '<div class="small muted">' + [fdate(c.date), c.country, c.format, c.media > 1 ? 'disc ' + c.medium + ' of ' + c.media : '', c.rg_type, c.status].filter(Boolean).map(esc).join(' · ') + ' · <a href="https://musicbrainz.org/release/' + c.release_mbid + '" target="_blank" rel="noopener">MusicBrainz</a></div>' +
          '<div class="small dim" style="margin-top:4px">' + c.tracks.slice(0, 30).map(t => t.number + '. ' + esc(t.title)).join(' · ') + '</div></div>' +
          '<button class="btn primary" data-act="rip-start" data-job="' + j.id + '" data-rel="' + c.release_mbid + '">' + icon('disc', 16) + ' Rip to library</button></div>').join('') + '</div>';
    } else {
      h += '<div class="notice warn">' + icon('warn') + '<div>MusicBrainz doesn\'t know this disc yet. Paste the MusicBrainz release link of your CD and Audarr will rip it as that release.</div></div>';
    }
    h += '<div class="row ripmbrow"><input type="text" placeholder="…or paste a MusicBrainz release link/id" id="ripmb' + j.id + '"><button class="btn" data-act="rip-start" data-job="' + j.id + '">Use this release</button>' +
      '<span class="spacer"></span><button class="btn ghost" data-act="rip-eject" data-job="' + j.id + '">Eject</button></div>';
  } else {
    const c = j.chosen ? JSON.parse(j.chosen) : {};
    const titles = {}; (c.tracks || []).forEach(t => { titles[t.number] = t.title; });
    const keys = Object.keys(j.tracks || {}).sort((a, b) => a - b);
    h += '<div class="ripalbum"><img src="https://coverartarchive.org/release/' + c.release_mbid + '/front-250" onerror="this.style.visibility=\'hidden\'"><div class="info"><b>' + ripArtist(c.artist, j.artist_id) + ' — ' + esc(c.title) + '</b><div class="small muted">' + esc(j.message || '') + '</div></div><span class="btns">' +
      (['queued', 'ripping'].includes(j.state) ? '<button class="btn" data-act="rip-cancel" data-job="' + j.id + '">Cancel</button>' : '') +
      (j.state === 'done' && j.album_id ? '<button class="btn primary" data-act="al-open" data-id="' + j.album_id + '">' + icon('list', 16) + ' Open album</button>' : '') +
      (j.state === 'failed' ? '<button class="btn" data-act="rip-start" data-job="' + j.id + '" data-rel="' + c.release_mbid + '">Try again</button>' : '') +
      (j.artist_id ? '<a class="btn" href="#/artist/' + j.artist_id + '">' + icon('user', 16) + ' Artist</a>' : '') + '</span></div>' +
      '<table class="tracks riptracks"><tbody>' + keys.map(k => {
        const t = j.tracks[k], pos = k - toc.first + 1, pct = t.pct || 0;
        const reads = (t.rips || []).length;
        const AR = {
          accurate: ['ok', 'accurate (' + t.confidence + ')', 'Bit-identical to ' + t.confidence + ' other rips of this pressing in AccurateRip'],
          consistent: ['blue', 'consistent', 'Two reads were bit-identical (drive cache flushed in between). AccurateRip has no entry for it — disc not in the database or a different pressing.'],
          inconsistent: ['err', 'inconsistent', 'Every read came back different — the disc is probably scratched. The last read was kept; clean the disc and rip again if you hear clicks.'],
          mismatch: ['warn', 'not verified', 'Different from every AccurateRip entry'],
          rereading: ['purple', 're-reading', 'Did not verify — reading it again'],
          'not in database': ['', 'not in AccurateRip', 'This disc is not in AccurateRip and re-reading for verification is off']
        }[t.ar];
        const ar = (AR ? '<span class="pill ' + AR[0] + '" title="' + esc(AR[2]) + '">' + esc(AR[1]) + '</span>' : (t.ar ? '<span class="pill">' + esc(t.ar) + '</span>' : '')) +
          (reads > 1 ? ' <span class="small dim" title="Times this track was read">×' + reads + '</span>' : '');
        const label = { queued: 'waiting', ripping: 'reading' + (t.speed ? ' · ' + t.speed + 'x' : ''), uploaded: 'ripped', encoded: 'encoded' }[t.state] || t.state || '';
        return '<tr><td class="n">' + pos + '</td><td class="ttl">' + esc(titles[pos] || ('Track ' + pos)) + '</td><td class="prog"><div class="bar ' + (t.state === 'ripping' ? 'blue' : '') + '"><i style="width:' + (['uploaded', 'encoded'].includes(t.state) ? 100 : pct) + '%"></i></div></td>' +
          '<td class="small muted nowrap lbl">' + esc(label) + (t.errors ? ' <span class="rej">' + t.errors + ' read errors</span>' : '') + '</td><td class="ar">' + ar + '</td></tr>';
      }).join('') + '</tbody></table>';
  }
  return h;
}
ACT['rip-add'] = async () => {
  const name = prompt('Name this ripping station (e.g. "Adam\'s laptop")', 'Laptop');
  if (name === null) return;
  const a = await POST('/rip/agent', { name: name || 'Ripping station' });
  ripShowPairing(a.id, a);
  refreshPage();
};
ACT['rip-cmd'] = async b => { ripShowPairing(+b.dataset.id, await POST('/rip/agent/' + b.dataset.id + '/code')); };
let pairTimer = null;
async function ripShowPairing(agentId, pc) {
  const srv = (await GET('/rip/server')).server;
  const dl = B + '/rip/AudarrRipper.exe';
  const m = modal('Pair a ripping station', '<ol style="line-height:1.9;padding-left:20px;margin:0">' +
    '<li>On the computer with the CD drive, download <b>AudarrRipper.exe</b>:<div style="margin:8px 0 4px"><a class="btn primary" href="' + esc(dl) + '" download="AudarrRipper.exe">' + icon('download', 16) + ' Download AudarrRipper.exe</a></div>' +
    '<span class="small muted">Everyone gets the same program — it is paired by the code below, not by the download.</span></li>' +
    '<li>Run it. Windows may say <i>“Windows protected your PC”</i> because it\'s new and unsigned: <b>More info → Run anyway</b>.</li>' +
    '<li>It asks two things — type:<div class="kv" style="margin:10px 0;grid-template-columns:150px 1fr;align-items:center">' +
    '<div>Audarr address</div><div><span class="mono" style="font-size:15px;user-select:all">' + esc(srv) + '</span></div>' +
    '<div>Pairing code</div><div><span id="paircode" class="mono" style="font-size:30px;letter-spacing:.18em;font-weight:700;color:var(--accent);user-select:all">' + esc(pc.code) + '</span>' +
    ' <span class="small muted" id="paircount"></span></div></div></li>' +
    '<li>Keep its window open, insert a CD and pick the album on this page. Next time the ripper remembers the pairing.</li></ol>' +
    '<div class="row" style="margin-top:12px"><button class="btn sm" data-act="rip-newcode" data-id="' + agentId + '">' + icon('refresh', 14) + ' New code</button></div>',
    { noFocus: true, onClose: () => clearInterval(pairTimer) });
  m._exp = pc.expires;
  const tick = () => {
    const left = Math.round(m._exp - Date.now() / 1000), el = $('#paircount', m);
    if (!el) return clearInterval(pairTimer);
    el.textContent = left > 0 ? 'valid ' + Math.floor(left / 60) + ':' + String(left % 60).padStart(2, '0') : 'expired — get a new code';
    if (left <= 0) $('#paircode', m).style.opacity = '.35';
  };
  clearInterval(pairTimer); pairTimer = setInterval(tick, 1000); tick();
}
ACT['rip-newcode'] = async b => {
  const m = b.closest('.overlay'), pc = await POST('/rip/agent/' + b.dataset.id + '/code');
  $('#paircode', m).textContent = pc.code; $('#paircode', m).style.opacity = ''; m._exp = pc.expires;
};
ACT['rip-del'] = async b => { if (await confirmBox('Remove ripping station', 'Remove this station? Its command stops working.', 'Remove', true)) { await DEL('/rip/agent/' + b.dataset.id); refreshPage(); } };
ACT['rip-start'] = async b => {
  let rel = b.dataset.rel;
  if (!rel) { rel = ($('#ripmb' + b.dataset.job) || {}).value || ''; if (!rel.trim()) { toast('Paste a MusicBrainz release link first', 'warn'); return; } }
  b.disabled = true;
  try { await POST('/rip/job/' + b.dataset.job + '/start', { release_mbid: rel }); toast('Ripping started'); }
  catch (e) { b.disabled = false; throw e; }
  refreshPage();
};
ACT['rip-cancel'] = async b => { if (await confirmBox('Cancel rip', 'Stop ripping this disc?', 'Stop', true)) { await POST('/rip/job/' + b.dataset.job + '/cancel'); refreshPage(); } };
ACT['rip-eject'] = async b => { await POST('/rip/job/' + b.dataset.job + '/eject'); toast('Ejecting'); };

ACT['rip-opts'] = async b => { await PUT('/config/rip', readForm(b.closest('.section')).rip || {}); S.config = await GET('/config'); toast('Saved'); };

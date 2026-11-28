/* Rip CD: remote ripping stations (any PC with a CD drive) -> MusicBrainz Disc ID -> AccurateRip -> FLAC -> library. */
'use strict';
let ripTimer = null;
const RIPST = { identified: ['blue', 'Choose the album'], unknown: ['warn', 'Unknown disc'], queued: ['purple', 'Starting…'], ripping: ['purple', 'Ripping'],
  finalizing: ['purple', 'Verifying & encoding'], done: ['ok', 'In your library'], failed: ['err', 'Failed'], cancelled: ['', 'Cancelled'], removed: ['', 'Disc removed'] };

page(/^\/rip$/, async (m, el, refresh) => {
  const st = await GET('/rip');
  const open = modalStack.length;
  el.innerHTML = '<div class="toolbar">' + tbtn('rip-add', 'add', 'Add ripping station') + '</div><div class="page"><h1>Rip CD</h1>' +
    '<p class="muted" style="max-width:900px">Rip CDs on <b>any computer with a CD drive</b> — your laptop, a desktop — straight into this library. Audarr identifies the exact pressing by its <b>MusicBrainz Disc ID</b>, checks every track against <b>AccurateRip</b> (other people\'s rips of the same pressing), encodes FLAC, tags it and files it like any download.</p>' +
    (!st.agents.length ? '<div class="empty">' + icon('disc') + '<h2>No ripping station yet</h2><p>Add the computer your CD drive is plugged into. On Windows it\'s one line in PowerShell — nothing to install.</p><button class="btn primary" data-act="rip-add">' + icon('add', 16) + ' Add ripping station</button></div>' :
      st.agents.map(ripAgent).join('')) +
    (st.recent.length ? '<h2>Recent rips</h2><div class="tablewrap"><table class="t"><thead><tr><th>Album</th><th>Disc ID</th><th>Drive</th><th>Result</th><th>When</th></tr></thead><tbody>' +
      st.recent.map(j => { const c = j.chosen ? JSON.parse(j.chosen) : {}; return '<tr><td>' + (j.album_id ? '<a href="#" data-act="al-open" data-id="' + j.album_id + '">' : '') + esc((c.artist || '') + ' — ' + (c.title || '?')) + (j.album_id ? '</a>' : '') + '</td><td class="mono small">' + esc(j.discid) + '</td><td class="small">' + esc(j.drive_model || '') + '</td><td>' + ripPill(j.state) + ' <span class="small muted">' + esc(j.message || '') + '</span></td><td class="small nowrap">' + ago(j.updated) + '</td></tr>'; }).join('') + '</tbody></table></div>' : '') +
    '</div>';
  window._rip = st;
  clearTimeout(ripTimer);
  ripTimer = setTimeout(() => { if (location.hash === '#/rip' && !modalStack.length) refreshPage(); else if (location.hash === '#/rip') ripTimer = setTimeout(refreshPage, 3000); }, 2000);
});
function ripPill(s) { const x = RIPST[s] || ['', s]; return '<span class="pill ' + x[0] + '">' + x[1] + '</span>'; }
function ripAgent(a) {
  const drives = (a.drives || []).map(d => esc(d.letter + ': ' + (d.vendor + ' ' + d.product).trim())).join(', ');
  const active = a.jobs.filter(j => !['removed', 'cancelled'].includes(j.state));
  const job = active[0];
  return '<div class="section"><h3>' + icon('system') + esc(a.name) + ' <span class="small muted" style="font-weight:400">' + esc(a.hostname || '') + (drives ? ' · ' + drives : '') + '</span><span class="spacer"></span>' +
    (a.online ? '<span class="pill ok">online</span>' : '<span class="pill">' + (a.last_seen ? 'offline · seen ' + ago(a.last_seen) : 'waiting for first connection') + '</span>') +
    ' <button class="iconbtn" title="Show the command again" data-act="rip-cmd" data-id="' + a.id + '">' + icon('copy', 16) + '</button><button class="iconbtn" title="Remove station" data-act="rip-del" data-id="' + a.id + '">' + icon('trash', 16) + '</button></h3>' +
    (!job ? '<div class="muted">' + (a.online ? icon('disc', 16) + ' Insert a CD in ' + (drives || 'the drive') + '.' : 'Start the ripping station on that computer (copy icon above).') + '</div>' : ripJob(job)) + '</div>';
}
function ripJob(j) {
  const toc = j.toc || {}, n = (toc.last || 0) - (toc.first || 0) + 1, mins = Math.round(((toc.leadout || 0) - ((toc.offsets || [0])[0] || 0)) / 75 / 60);
  let h = '<div class="row wrap" style="gap:10px;margin-bottom:12px">' + ripPill(j.state) + '<span class="muted small">' + n + ' tracks · ' + mins + ' min · Disc ID <span class="mono">' + esc(j.discid) + '</span>' +
    ' · read offset ' + (j.read_offset > 0 ? '+' : '') + j.read_offset + (j.offset_known ? '' : ' <span class="pill warn" title="This drive is not in AccurateRip\'s drive list; rips may not verify">unknown drive</span>') + '</span></div>';
  if (j.state === 'identified' || j.state === 'unknown') {
    if (j.candidates.length) {
      h += '<div class="muted small" style="margin-bottom:8px">' + (j.candidates[0].exact ? 'MusicBrainz knows this exact disc:' : 'No exact match; closest releases by track layout:') + '</div><div class="col">' +
        j.candidates.map((c, i) => '<div class="row" style="gap:14px;padding:10px;border:1px solid var(--line);border-radius:8px;align-items:flex-start">' +
          '<img src="https://coverartarchive.org/release/' + c.release_mbid + '/front-250" style="width:84px;height:84px;border-radius:6px;object-fit:cover;background:var(--panel2);flex:none" onerror="this.style.visibility=\'hidden\'">' +
          '<div style="flex:1;min-width:0"><b style="font-size:15px">' + esc(c.artist) + ' — ' + esc(c.title) + '</b>' + (c.disambiguation ? ' <span class="muted">(' + esc(c.disambiguation) + ')</span>' : '') +
          '<div class="small muted">' + [fdate(c.date), c.country, c.format, c.media > 1 ? 'disc ' + c.medium + ' of ' + c.media : '', c.rg_type, c.status].filter(Boolean).map(esc).join(' · ') + ' · <a href="https://musicbrainz.org/release/' + c.release_mbid + '" target="_blank" rel="noopener">MusicBrainz</a></div>' +
          '<div class="small dim" style="margin-top:4px">' + c.tracks.slice(0, 30).map(t => t.number + '. ' + esc(t.title)).join(' · ') + '</div></div>' +
          '<button class="btn primary" data-act="rip-start" data-job="' + j.id + '" data-rel="' + c.release_mbid + '">' + icon('disc', 16) + ' Rip to library</button></div>').join('') + '</div>';
    } else {
      h += '<div class="notice warn">' + icon('warn') + '<div>MusicBrainz doesn\'t know this disc yet. Paste the MusicBrainz release link of your CD and Audarr will rip it as that release.</div></div>';
    }
    h += '<div class="row" style="margin-top:12px"><input type="text" placeholder="…or paste a MusicBrainz release link/id" id="ripmb' + j.id + '" style="max-width:520px"><button class="btn" data-act="rip-start" data-job="' + j.id + '">Use this release</button>' +
      '<span class="spacer"></span><button class="btn ghost" data-act="rip-eject" data-job="' + j.id + '">Eject</button></div>';
  } else {
    const c = j.chosen ? JSON.parse(j.chosen) : {};
    const titles = {}; (c.tracks || []).forEach(t => { titles[t.number] = t.title; });
    const keys = Object.keys(j.tracks || {}).sort((a, b) => a - b);
    h += '<div class="row" style="gap:14px;margin-bottom:10px"><img src="https://coverartarchive.org/release/' + c.release_mbid + '/front-250" style="width:64px;height:64px;border-radius:6px;object-fit:cover" onerror="this.style.visibility=\'hidden\'"><div><b>' + esc(c.artist) + ' — ' + esc(c.title) + '</b><div class="small muted">' + esc(j.message || '') + '</div></div><span class="spacer"></span>' +
      (['queued', 'ripping'].includes(j.state) ? '<button class="btn" data-act="rip-cancel" data-job="' + j.id + '">Cancel</button>' : '') +
      (j.state === 'done' && j.album_id ? '<button class="btn primary" data-act="al-open" data-id="' + j.album_id + '">' + icon('list', 16) + ' Open album</button>' : '') +
      (j.state === 'failed' ? '<button class="btn" data-act="rip-start" data-job="' + j.id + '" data-rel="' + c.release_mbid + '">Try again</button>' : '') + '</div>' +
      '<table class="tracks"><tbody>' + keys.map(k => {
        const t = j.tracks[k], pos = k - toc.first + 1, pct = t.pct || 0;
        const ar = t.ar === 'accurate' ? '<span class="pill ok" title="Matches ' + t.confidence + ' other rips in AccurateRip">accurate (' + t.confidence + ')</span>' :
          t.ar === 'mismatch' ? '<span class="pill warn" title="Different from every AccurateRip entry — scratch, or a different pressing/drive offset">not verified</span>' :
            t.ar ? '<span class="pill">' + esc(t.ar) + '</span>' : '';
        const label = { queued: 'waiting', ripping: 'reading' + (t.speed ? ' · ' + t.speed + 'x' : ''), uploaded: 'ripped', encoded: 'encoded' }[t.state] || t.state || '';
        return '<tr><td class="n">' + pos + '</td><td style="width:40%">' + esc(titles[pos] || ('Track ' + pos)) + '</td><td style="width:28%"><div class="bar ' + (t.state === 'ripping' ? 'blue' : '') + '"><i style="width:' + (['uploaded', 'encoded'].includes(t.state) ? 100 : pct) + '%"></i></div></td>' +
          '<td class="small muted nowrap">' + esc(label) + (t.errors ? ' <span class="rej">' + t.errors + ' read errors</span>' : '') + '</td><td>' + ar + '</td></tr>';
      }).join('') + '</tbody></table>';
  }
  return h;
}
ACT['rip-add'] = async () => {
  const name = prompt('Name this ripping station (e.g. "Adam\'s laptop")', 'Laptop');
  if (name === null) return;
  const a = await POST('/rip/agent', { name: name || 'Ripping station' });
  ripShowCommand(a.token);
  refreshPage();
};
ACT['rip-cmd'] = async b => { const r = await GET('/rip/agent/' + b.dataset.id + '/token'); ripShowCommand(r.token); };
function ripShowCommand(token) {
  const url = location.origin + B + '/rip/agent.ps1?t=' + token;
  const cmd = 'powershell -NoProfile -ExecutionPolicy Bypass -Command "irm \'' + url + '\' | iex"';
  const m = modal('Start the ripping station', '<p>On the computer with the CD drive, open <b>PowerShell</b> (Start → type “powershell” → Enter), paste this line and press Enter:</p>' +
    '<div class="example" style="color:var(--text);user-select:all" id="ripcmd">' + esc(cmd) + '</div>' +
    '<div class="row" style="margin-top:10px"><button class="btn primary" data-act="rip-copy">' + icon('copy', 16) + ' Copy command</button></div>' +
    '<ul class="muted small" style="margin-top:16px;line-height:1.7"><li>Nothing is installed — PowerShell compiles a small CD reader in memory and connects to Audarr.</li><li>Keep that window open while ripping; insert a CD and pick the album here.</li><li>Windows 10/11. The command contains this station\'s private key — don\'t share it.</li></ul>', { noFocus: true });
  m._cmd = cmd;
}
ACT['rip-copy'] = b => {
  const cmd = b.closest('.overlay')._cmd;
  (navigator.clipboard ? navigator.clipboard.writeText(cmd) : Promise.reject()).then(() => toast('Copied — paste it into PowerShell'), () => {
    const r = document.createRange(); r.selectNodeContents($('#ripcmd')); const s = getSelection(); s.removeAllRanges(); s.addRange(r); toast('Selected — press Ctrl+C', 'info');
  });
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

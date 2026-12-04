/* System: status/health, tasks, backups, logs. Loaded last — starts the app. */
'use strict';

page(/^\/system\/status$/, async (m, el) => {
  const [st, h, roots, stats] = await Promise.all([GET('/system/status'), GET('/health'), GET('/rootfolder/stats'), GET('/stats')]);
  if (!acceptPageData(el, [st, h, roots, stats])) return;
  el.innerHTML = '<div class="page"><div class="row" style="justify-content:space-between;gap:16px"><h1>Status</h1><button class="btn" data-act="sys-restart">' + icon('refresh',16) + ' Restart Audarr</button></div>' +
    '<h2>Health</h2>' + (h.length ? h.map(x => '<div class="notice ' + (x.type === 'error' ? 'err' : x.type === 'warning' ? 'warn' : 'info') + '">' + icon(x.type === 'notice' ? 'info' : 'warn') + '<div>' + '<a class="health-link" href="' + esc(x.wikiUrl || '#/system/logs') + '">' + '<b>' + esc(x.source) + '</b> — ' + esc(x.message) + '</a>' + '</div></div>').join('') :
      '<div class="notice ok">' + icon('ok') + '<div>Everything looks good.</div></div>') +
    '<h2>Library</h2><div class="cards"><div class="stat"><b>' + stats.artists + '</b><span>artists</span></div><div class="stat"><b>' + stats.albums + '</b><span>albums (' + stats.monitored + ' monitored)</span></div>' +
    '<div class="stat"><b>' + stats.files.toLocaleString() + '</b><span>track files</span></div><div class="stat"><b>' + size(stats.size) + '</b><span>on disk</span></div>' +
    '<div class="stat"><b>' + stats.missing + '</b><span>missing albums</span></div><div class="stat"><b>' + stats.queue + '</b><span>in the queue</span></div></div>' +
    '<h2>Disk space</h2><div class="tablewrap"><table class="t"><thead><tr><th>Location</th><th>Free</th><th>Total</th><th style="width:30%"></th></tr></thead><tbody>' +
    roots.map(r => { const used = r.total_space ? 100 - Math.round(100 * r.free_space / r.total_space) : 0; return '<tr><td class="mono">' + esc(r.path) + '</td><td>' + size(r.free_space) + '</td><td>' + size(r.total_space) + '</td><td><div class="bar ' + (used > 90 ? 'err' : used > 80 ? 'warn' : '') + '"><i style="width:' + used + '%"></i></div></td></tr>'; }).join('') +
    '</tbody></table></div><h2>About</h2><div class="section"><div class="kv"><div>Version</div><div>' + esc(st.version) + '</div><div>Python</div><div>' + esc(st.python) + '</div>' +
    '<div>Operating system</div><div>' + esc(st.os) + '</div><div>Config folder</div><div class="mono">' + esc(st.configDir) + '</div><div>Database</div><div>' + size(st.database) + '</div>' +
    '<div>Uptime</div><div>' + ago(st.startTime).replace(' ago', '') + '</div><div>API</div><div class="mono">' + esc(location.origin + B) + '/api/v1</div>' +
    '<div>Made by</div><div><a href="https://github.com/apristel" target="_blank" rel="noopener">apristel</a> · free software (GPL-3.0)</div>' +
    '<div>Links</div><div><a href="https://github.com/apristel/audarr" target="_blank" rel="noopener">GitHub</a> · <a href="https://apristel.github.io/audarr/" target="_blank" rel="noopener">Website</a> · ' +
    '<a href="https://github.com/apristel/audarr/blob/main/CHANGELOG.md" target="_blank" rel="noopener">Changelog</a> · <a href="https://github.com/apristel/audarr/issues" target="_blank" rel="noopener">Report a problem</a></div></div></div></div>';
});

/* ---------------------------------------------------------------- updates */
// release notes are Markdown: a small, escape-first renderer (headings, lists, bold/italic, code, links)
function mdLite(src) {
  const inline = t => esc(t).replace(/`([^`]+)`/g, '<code>$1</code>').replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>').replace(/\*([^*\s][^*]*)\*/g, '<i>$1</i>')
    .replace(/\[([^\]]+)\]\((https:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
  let html = '', list = 0, code = false;
  for (const raw of String(src || '').split(/\r?\n/)) {
    const ln = raw.replace(/\s+$/, '');
    if (/^```/.test(ln)) { html += code ? '</pre>' : '<pre class="mono small">'; code = !code; continue; }
    if (code) { html += esc(ln) + '\n'; continue; }
    const li = ln.match(/^(\s*)[-*] (.*)$/);
    if (li) { const lvl = li[1].length >= 2 ? 2 : 1; while (list < lvl) { html += '<ul>'; list++; } while (list > lvl) { html += '</ul>'; list--; } html += '<li>' + inline(li[2]) + '</li>'; continue; }
    while (list) { html += '</ul>'; list--; }
    const h = ln.match(/^(#{1,4}) (.*)$/);
    if (h) html += '<h' + Math.min(4, h[1].length + 2) + '>' + inline(h[2]) + '</h' + Math.min(4, h[1].length + 2) + '>';
    else if (/^!\[/.test(ln)) continue;                                   // screenshots stay on GitHub
    else if (ln.trim()) html += '<p>' + inline(ln) + '</p>';
  }
  while (list) { html += '</ul>'; list--; }
  return html + (code ? '</pre>' : '');
}
page(/^\/system\/updates$/, async (m, el) => {
  const u = await GET('/system/update');
  const installing = updateBusy(u);
  const when = u.published ? new Date(u.published).toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' }) : '';
  const head = u.available
    ? '<div class="notice info">' + icon('download') + '<div><b>Audarr ' + esc(u.latest) + ' is available</b>' + (when ? ' (released ' + esc(when) + ')' : '') + '. You have ' + esc(u.current) + '.</div></div>'
    : u.cached_release_older ? '<div class="notice info">' + icon('info') + '<div><b>Running Audarr ' + esc(u.current) + '</b>. Saved release information is older than this installation. Choose Check now to refresh it.</div></div>'
    : u.latest ? '<div class="notice ok">' + icon('ok') + '<div><b>You have the latest Audarr</b> (' + esc(u.current) + ').</div></div>'
    : '<div class="notice warn">' + icon('warn') + '<div>Not checked yet' + (u.error ? ': ' + esc(u.error) : '') + '.</div></div>';
  let how = '';
  if (u.available && u.can_install) {
    how = '<div class="section"><h3>Install</h3><p class="muted">Audarr downloads the installer from GitHub, checks it against the release\'s checksums and installs it. ' +
      (u.kind === 'windows-service' ? 'It runs as a service, so no questions are asked.' : 'Windows asks once for permission (the installer needs administrator rights).') +
      ' Audarr is away for about a minute; your settings and library stay exactly as they are.</p>' +
      '<button class="btn primary" data-act="up-install" ' + (installing ? 'disabled' : '') + '>' + icon('download', 16) + ' Install ' + esc(u.latest) + ' now</button><div id="upmsg" role="status" class="small muted" style="margin-top:10px">' + esc(u.install?.message || '') + '</div></div>';
  } else if (u.available && u.steps.length) {
    how = '<div class="section"><h3>How to update (' + (u.kind === 'docker' ? 'Docker' : 'from source') + ')</h3><p class="muted">' +
      (u.kind === 'docker' ? 'A container can\'t replace itself. On the machine that runs it:' : 'In the folder Audarr is in:') + '</p>' +
      u.steps.map(s => '<div class="row" style="margin:6px 0"><code class="mono" style="flex:1;padding:8px 10px;border-radius:8px;background:var(--bg2,rgba(127,127,127,.12));overflow-x:auto;white-space:nowrap">' + esc(s) + '</code>' +
        '<button class="btn sm" data-act="up-copy" data-t="' + esc(s.split('   ')[0].trim()) + '">' + icon('copy', 14) + '</button></div>').join('') +
      '<p class="small muted">Your settings and library live in the config volume and are kept. Tools like Watchtower can do this for you automatically.</p></div>';
  } else if (u.available) {
    how = '<div class="section"><p>Download it from <a href="' + esc(u.url) + '" target="_blank" rel="noopener">GitHub</a>.</p></div>';
  }
  el.innerHTML = '<div class="page"><div class="row" style="justify-content:space-between;gap:16px;flex-wrap:wrap;margin-bottom:18px"><h1 style="margin:0">Updates</h1><div class="row"><button class="btn primary" data-act="up-check">' + icon('refresh',16) + ' Check now</button><button class="btn" data-act="sys-restart" ' + (installing ? 'disabled' : '') + '>' + icon('refresh',16) + ' Restart Audarr</button><a class="btn" href="https://github.com/apristel/audarr/releases" target="_blank" rel="noopener">All releases</a></div></div>' + head +
    '<p class="small muted">' + (u.checked ? 'Last checked ' + ago(u.checked) + '. ' : '') + (u.enabled ? 'Audarr checks once a day (Settings › General).' : 'Daily checks are off (Settings › General); "Check now" still works.') + '</p>' +
    how + (u.notes ? '<div class="section relnotes"><h3>' + (u.available ? 'What\'s new in ' + esc(u.latest) : u.cached_release_older ? 'Last retrieved release: ' + esc(u.latest) : 'This release: ' + esc(u.latest || u.current)) + '</h3>' + mdLite(u.notes) +
      '<p class="small"><a href="' + esc(u.url) + '" target="_blank" rel="noopener">Read it on GitHub</a></p></div>' : '') + '</div>';
  if (installing) monitorUpdate(el, u.current);
});
ACT['up-check'] = async b => {
  const previous = b.innerHTML;
  b.disabled = true; b.textContent = 'Checking…';
  try { const r = await POST('/system/update/check'); toast(r.error ? 'Could not reach GitHub' : r.available ? 'Audarr ' + r.latest + ' is available' : r.cached_release_older ? 'GitHub returned release information older than your installation' : 'You have the latest Audarr', r.error ? 'err' : ''); }
  catch (error) { toast(error.message, 'err'); }
  finally { b.disabled = false; b.innerHTML = previous; refreshPage(); }
};
ACT['up-copy'] = async b => { try { await navigator.clipboard.writeText(b.dataset.t); toast('Copied'); } catch (e) { toast('Select the text and copy it', 'warn'); } };
function updateBusy(u) {
  return ['downloading','verifying','starting','elevating','installing'].includes(u.install?.state);
}
async function monitorUpdate(el, from) {
  const marker = el._updateMonitor = {};
  const active = () => el.isConnected && el._updateMonitor === marker && location.hash === '#/system/updates';
  for (let i = 0; i < 450 && active(); i++) {
    await new Promise(resolve => setTimeout(resolve, 2000));
    if (!active()) return;
    let s = null; try { s = await GET('/system/update'); } catch (_) { /* temporarily restarting */ }
    if (!active()) return;
    if (s && s.current !== from) { toast('Audarr ' + s.current + ' is installed'); location.reload(); return; }
    const msg = $('#upmsg',el);
    if (msg) msg.textContent = s ? (s.install?.message || 'Working…') : 'Installing… Audarr will be back in a moment.';
    if (s && !updateBusy(s)) {
      if (s.install?.state === 'error') toast(s.install.message,'err');
      const button = $('[data-act="up-install"]',el); if (button) button.disabled = false;
      const restart = $('[data-act="sys-restart"]',el); if (restart) restart.disabled = false;
      return;
    }
  }
  if (active()) {
    const msg = $('#upmsg',el);
    if (msg) msg.textContent = 'This update is taking longer than expected. Refresh this page to check its status, or check Audarr in Windows Services.';
  }
}
ACT['up-install'] = async b => {
  b.disabled = true;
  try {
    const u = await GET('/system/update');
    if (updateBusy(u)) { refreshPage(); return; }
    if (!await confirmBox('Install Audarr ' + u.latest + '?', 'Audarr downloads and installs the update, then starts again by itself. Your settings and library are kept.', 'Install')) { b.disabled = false; return; }
    await POST('/system/update/install');
    const el = b.closest('.page');
    const restart = $('[data-act="sys-restart"]',el); if (restart) restart.disabled = true;
    await monitorUpdate(el,u.current);
  } catch (error) { b.disabled = false; toast(error.message,'err'); }
};
ACT['sys-restart'] = async b => {
  if (!await confirmBox('Restart Audarr?', 'Audarr will briefly disconnect while it restarts. Wait for any active recording or import to finish first.', 'Restart')) return;
  b.disabled = true;
  const previous = b.innerHTML;
  try {
    const before = await GET('/system/status');
    await POST('/system/restart');
    b.textContent = 'Restarting…';
    for (let i=0;i<60;i++) {
      await new Promise(resolve=>setTimeout(resolve,2000));
      let current=null;try { current=await GET('/system/status'); } catch (_) { /* restarting */ }
      if (current && current.startTime !== before.startTime) { toast('Audarr restarted'); location.reload();return; }
    }
    throw Error('Audarr has not reconnected yet. Check the Audarr service in Windows Services, then refresh this page.');
  } catch (error) { toast(error.message,'err'); }
  finally { b.disabled=false;b.innerHTML=previous; }
};

page(/^\/system\/tasks$/, async (m, el) => {
  const r = await GET('/system/task');
  if (!acceptPageData(el, r)) return;
  el.innerHTML = '<div class="toolbar">' + tbtn('t-refresh', 'refresh', 'Refresh') + '</div><div class="page"><h1>Tasks</h1><h2>Scheduled</h2><div class="tablewrap"><table class="t"><thead><tr><th>Task</th><th>Interval</th><th>Last run</th><th>Took</th><th>Next run</th><th></th></tr></thead><tbody>' +
    r.tasks.map(t => '<tr><td><b>' + esc(t.name.replace(/([a-z])([A-Z])/g, '$1 $2')) + '</b><div class="small muted">' + esc(t.description) + '</div></td><td class="nowrap">' + (t.interval_min >= 1440 ? Math.round(t.interval_min / 1440) + ' day(s)' : t.interval_min >= 60 ? Math.round(t.interval_min / 60) + ' hour(s)' : t.interval_min + ' min') + '</td>' +
      '<td class="nowrap small">' + ago(t.last_run) + '</td><td class="small">' + (t.last_duration ? (t.last_duration < 1 ? '<1s' : Math.round(t.last_duration) + 's') : '') + '</td><td class="nowrap small">' + (t.running ? '<span class="pill purple">running</span>' : ago(t.next_run)) + '</td>' +
      '<td class="act"><button class="btn sm" data-act="t-run" data-n="' + t.name + '">' + icon('play', 14) + ' Run now</button></td></tr>').join('') +
    '</tbody></table></div><h2>Recent commands</h2><div class="tablewrap"><table class="t"><thead><tr><th>Command</th><th>Trigger</th><th>Status</th><th>Queued</th><th>Duration</th><th>Message</th></tr></thead><tbody>' +
    r.commands.map(c => '<tr><td>' + esc(c.name) + '</td><td class="small muted">' + esc(c.trigger || '') + '</td><td>' + '<span class="pill ' + ({ completed: 'ok', failed: 'err', started: 'purple', queued: 'blue' }[c.status] || '') + '">' + esc(c.status) + '</span></td>' +
      '<td class="nowrap small">' + ago(c.queued) + '</td><td class="small">' + (c.ended && c.started ? Math.max(0, Math.round(c.ended - c.started)) + 's' : '') + '</td><td class="small" style="word-break:break-word">' + esc(c.message || '') + '</td></tr>').join('') +
    '</tbody></table></div></div>';
});
ACT['t-refresh'] = () => refreshPage();
ACT['t-run'] = b => command(b.dataset.n, {}, b.dataset.n.replace(/([a-z])([A-Z])/g, '$1 $2'));

page(/^\/system\/backup$/, async (m, el) => {
  const rows = await GET('/system/backup');
  if (!acceptPageData(el, rows)) return;
  el.innerHTML = '<div class="toolbar">' + tbtn('b-now', 'backup', 'Back up now') + tbtn('b-upload', 'import', 'Restore from file') + '</div><div class="page"><h1>Backups</h1><p class="muted">A backup holds the database and settings (not your music). <b>Restore</b> puts Audarr back the way it was at that moment and restarts it — your current state is backed up first, so a restore can be undone. A backup from another Audarr (say, Docker → Windows) works too: use <b>Restore from file</b>.</p>' +
    (!rows.length ? '<div class="empty">' + icon('backup') + '<h2>No backups yet</h2></div>' : '<div class="tablewrap"><table class="t"><thead><tr><th>Name</th><th>Type</th><th>Size</th><th>Date</th><th></th></tr></thead><tbody>' +
      rows.map(r => '<tr><td><a href="' + B + '/api/v1/system/backup/' + r.type + '/' + encodeURIComponent(r.name) + '">' + esc(r.name) + '</a></td><td>' + esc(r.type) + '</td><td>' + size(r.size) + '</td><td>' + new Date(r.time * 1000).toLocaleString() + '</td><td class="act"><button class="btn sm" data-act="b-restore" data-t="' + r.type + '" data-n="' + esc(r.name) + '">' + icon('refresh', 14) + ' Restore</button> <button class="iconbtn" data-act="b-del" data-t="' + r.type + '" data-n="' + esc(r.name) + '">' + icon('trash') + '</button></td></tr>').join('') +
      '</tbody></table></div>') + '</div>';
});
ACT['b-now'] = async () => { const r = await POST('/system/backup'); toast('Backup created: ' + r.file); refreshPage(); };
async function restoreRun(send, label) {
  const ok = await confirmBox('Restore ' + label + '?', 'Audarr will go back to how it was when this backup was made — artists, albums, history and all settings. Your music files are not touched. The current state is saved as a new backup first, and Audarr restarts (about 10 seconds).', 'Restore', true);
  if (!ok) return;
  const m = modal('Restoring', '<div class="notice info">' + icon('refresh') + '<div id="rsmsg">Checking the backup…</div></div>', { footer: false });
  let r;
  try { r = await send(); }
  catch (e) { closeModal(m); toast(e.message, 'err'); return; }
  $('#rsmsg', m).innerHTML = 'Backup is good (' + r.artists + ' artists). Current state saved as <span class="mono">' + esc(r.safety_backup) + '</span>.<br>Restarting Audarr…';
  await new Promise(x => setTimeout(x, 4000));
  for (let i = 0; i < 60; i++) {
    try { const res = await fetch(B + '/ping', { cache: 'no-store' }); if (res.ok) { location.reload(); return; } } catch (e) {}
    await new Promise(x => setTimeout(x, 1000));
  }
  $('#rsmsg', m).innerHTML = 'Audarr hasn\'t come back yet. If it runs as a Windows service it may take a little longer; otherwise start it again.';
}
ACT['b-restore'] = b => restoreRun(() => POST('/system/backup/restore', { type: b.dataset.t, name: b.dataset.n }), b.dataset.n);
ACT['b-upload'] = () => {
  const inp = document.createElement('input'); inp.type = 'file'; inp.accept = '.zip,application/zip';
  inp.onchange = () => {
    const f = inp.files[0]; if (!f) return;
    restoreRun(async () => {
      const res = await fetch(B + '/api/v1/system/backup/restore', { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/zip' }, body: f });
      const j = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(j.error || ('Restore failed (' + res.status + ')'));
      return j;
    }, f.name);
  };
  inp.click();
};
ACT['b-del'] = async b => { await DEL('/system/backup/' + b.dataset.t + '/' + encodeURIComponent(b.dataset.n)); refreshPage(); };

let logPage = 1, logLevel = '';
page(/^\/system\/logs$/, async (m, el) => {
  const r = await GET('/log?page=' + logPage + '&pageSize=100' + (logLevel ? '&level=' + logLevel : ''));
  if (!acceptPageData(el, r)) return;
  const pages = Math.max(1, Math.ceil(r.total / 100));
  el.innerHTML = '<div class="toolbar">' + tbtn('l-refresh', 'refresh', 'Refresh') + '<span class="grow"></span><select id="llev" style="width:auto"><option value="">All levels</option><option value="warning" ' + (logLevel === 'warning' ? 'selected' : '') + '>Warnings & errors</option><option value="error" ' + (logLevel === 'error' ? 'selected' : '') + '>Errors</option></select></div>' +
    '<div class="page"><h1>Logs</h1><div class="tablewrap"><table class="t"><thead><tr><th>Level</th><th>Time</th><th>Component</th><th>Message</th></tr></thead><tbody>' +
    r.records.map(x => '<tr><td><span class="pill ' + ({ error: 'err', warning: 'warn', info: 'blue' }[x.level] || '') + '">' + esc(x.level) + '</span></td><td class="nowrap small">' + new Date(x.time * 1000).toLocaleString() + '</td><td class="small">' + esc(x.logger) + '</td><td class="mono small" style="white-space:pre-wrap;word-break:break-word">' + esc(x.message) + '</td></tr>').join('') +
    '</tbody></table></div><div class="pager"><button class="btn sm" data-act="l-prev" ' + (logPage <= 1 ? 'disabled' : '') + '>‹ Newer</button> Page ' + logPage + ' of ' + pages + ' <button class="btn sm" data-act="l-next" ' + (logPage >= pages ? 'disabled' : '') + '>Older ›</button></div></div>';
  $('#llev', el).onchange = e => { logLevel = e.target.value; logPage = 1; refreshPage(); };
});
ACT['l-refresh'] = () => refreshPage();
ACT['l-prev'] = () => { logPage--; refreshPage(); };
ACT['l-next'] = () => { logPage++; refreshPage(); };

boot();

/* System: status/health, tasks, backups, logs. Loaded last — starts the app. */
'use strict';

page(/^\/system\/status$/, async (m, el) => {
  const [st, h, roots, stats] = await Promise.all([GET('/system/status'), GET('/health'), GET('/rootfolder/stats'), GET('/stats')]);
  el.innerHTML = '<div class="page"><h1>Status</h1>' +
    '<h2>Health</h2>' + (h.length ? h.map(x => '<div class="notice ' + (x.type === 'error' ? 'err' : x.type === 'warning' ? 'warn' : 'info') + '">' + icon(x.type === 'notice' ? 'info' : 'warn') + '<div><b>' + esc(x.source) + '</b> — ' + esc(x.message) + '</div></div>').join('') :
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

page(/^\/system\/tasks$/, async (m, el) => {
  const r = await GET('/system/task');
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

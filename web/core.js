/* Audarr web UI — core: API, router, icons, modals, toasts, forms, shared caches. No build step, no framework. */
'use strict';
const B = window.URL_BASE || '';
const $ = (s, el) => (el || document).querySelector(s);
const $$ = (s, el) => Array.from((el || document).querySelectorAll(s));
const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const ACT = {};          // data-act handlers
const PAGES = [];        // [regex, render]
const S = { profiles: null, mprofiles: null, roots: null, config: null, health: [], artists: null };

/* ---------------------------------------------------------------- API */
async function api(path, opts) {
  opts = opts || {};
  const init = { method: opts.method || 'GET', headers: { 'Accept': 'application/json' }, credentials: 'same-origin' };
  if (opts.body !== undefined) { init.body = JSON.stringify(opts.body); init.headers['Content-Type'] = 'application/json'; }
  let r;
  try { r = await fetch(B + '/api/v1' + path, init); }
  catch (e) { throw new Error('Cannot reach Audarr — is it running?'); }
  if (r.status === 401) { if (!S.authTransition) location.href = B + '/login'; throw new Error('Not logged in'); }
  let data = null;
  const txt = await r.text();
  try { data = txt ? JSON.parse(txt) : null; } catch (e) { data = txt; }
  if (!r.ok) {
    const error = new Error((data && data.error) || ('HTTP ' + r.status));
    error.status = r.status;
    throw error;
  }
  if (init.method !== 'GET') {
    if (/^\/(artist|command)(\/|$)/.test(path)) S.artists = null;
    scheduleStatus();
  }
  return data;
}
const GET = p => api(p);
const POST = (p, b) => api(p, { method: 'POST', body: b || {} });
const PUT = (p, b) => api(p, { method: 'PUT', body: b || {} });
const DEL = (p, b) => api(p, { method: 'DELETE', body: b });

async function command(name, body, label) {
  const c = await POST('/command', Object.assign({ name: name }, body || {}));
  toast((label || name) + ' started', 'info');
  watchCommand(c.id, label || name);
  return c;
}
function watchCommand(id, label, onDone) {
  let n = 0;
  const tick = async () => {
    n++;
    let c;
    try { c = await GET('/command/' + id); } catch (e) {
      if (e.status === 404 || e.status === 401) return;
      setTimeout(tick, 4000); return;
    }
    if (c.status === 'completed') { S.artists = null; scheduleStatus(); toast(label + ' finished' + (c.message && c.message !== 'done' ? ' — ' + c.message : '')); (onDone || refreshPage)(c); return; }
    if (c.status === 'failed') { scheduleStatus(); toast(label + ' failed: ' + c.message, 'err'); refreshPage(); return; }
    setTimeout(tick, n < 10 ? 1500 : 4000);
  };
  setTimeout(tick, 1200);
}

/* ---------------------------------------------------------------- formatting */
function size(n) {
  n = Number(n || 0); if (!n) return '0 B';
  const u = ['B', 'KB', 'MB', 'GB', 'TB']; let i = 0;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
  return (i < 2 ? n.toFixed(0) : n.toFixed(1)) + ' ' + u[i];
}
function fdate(d) {
  if (!d) return '';
  if (typeof d === 'number') d = new Date(d * 1000);
  else if (/^\d{4}$/.test(d)) return d;
  else if (/^\d{4}-\d{2}$/.test(d)) { const x = new Date(d + '-01T00:00:00'); return x.toLocaleDateString(undefined, { year: 'numeric', month: 'short' }); }
  else d = new Date(String(d).length === 10 ? d + 'T00:00:00' : d);
  if (isNaN(d)) return '';
  return d.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' });
}
function ago(ts) {
  if (!ts) return 'never';
  const s = Date.now() / 1000 - ts, f = Math.abs(s), fut = s < 0;
  const v = f < 60 ? [Math.round(f), 'second'] : f < 3600 ? [Math.round(f / 60), 'minute'] : f < 86400 ? [Math.round(f / 3600), 'hour'] : [Math.round(f / 86400), 'day'];
  const t = v[0] + ' ' + v[1] + (v[0] === 1 ? '' : 's');
  return fut ? 'in ' + t : t + ' ago';
}
function dur(s) { s = Math.round(s || 0); if (!s) return ''; return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0'); }
function lastPart(p) { return String(p || '').split(/[\\/]/).filter(Boolean).pop() || ''; }
function year(d) { return d ? String(d).slice(0, 4) : ''; }
const LOSSLESS = ['flac', 'flac-24', 'alac', 'wav', 'wavpack'];
function qpill(q, title) { if (!q) return ''; return '<span class="pill ' + (LOSSLESS.includes(q) ? 'q-lossless' : 'blue') + '">' + esc(title || q) + '</span>'; }
const STATUS = {
  downloaded: ['ok', 'Downloaded'], partial: ['warn', 'Partial'], missing: ['err', 'Missing'], upcoming: ['blue', 'Upcoming'],
  unmonitored: ['', 'Unmonitored'], queued: ['purple', 'Queued'], downloading: ['purple', 'Downloading'], importing: ['purple', 'Importing'],
  completed: ['purple', 'Importing'], blocked: ['warn', 'Import blocked'], failed: ['err', 'Failed'], imported: ['ok', 'Imported'],
  mismatch: ['err', 'Wrong files?']
};
function spill(st) { const s = STATUS[st] || ['', st]; return '<span class="pill ' + s[0] + '"' + (st === 'mismatch' ? ' title="The files in this album\'s folder don\'t match its tracklist — probably a different album was downloaded. Open it to compare, then search again."' : '') + '>' + esc(s[1]) + '</span>'; }
function initials(n) { return esc((n || '?').replace(/^the\s+/i, '').split(/\s+/).slice(0, 2).map(w => w[0]).join('').toUpperCase()); }
function artistImg(a, cls) {
  return '<img class="' + (cls || '') + '" loading="lazy" src="' + B + '/api/v1/mediacover/artist/' + a.id + '?v=' + (window._artistArtworkRevision || 0) + '" alt="" onerror="this.replaceWith(phEl(\'' + initials(a.name).replace(/'/g, '') + '\'))">';
}
function albumImg(al, cls) {
  return '<img class="' + (cls || 'thumb') + '" loading="lazy" src="' + B + '/api/v1/mediacover/album/' + al.id + '?v=' + Math.max(al.artwork_version||0,S.artworkRevision||0)+'&mbid='+encodeURIComponent(al.mbid||'') + '" alt="" onerror="this.style.visibility=\'hidden\'">';
}
window.phEl = function (t) { const d = document.createElement('div'); d.className = 'ph'; d.textContent = t; return d; };
function progress(have, total, st) {
  const pct = total ? Math.min(100, Math.round(100 * have / total)) : (have ? 100 : 0);
  const cls = pct >= 100 ? '' : (have ? 'partial' : 'none');
  return '<div class="progress-label" title="' + have + ' of ' + total + ' tracks"><i class="' + cls + '" style="width:' + (have ? pct : 100) + '%"></i><span>' + have + ' / ' + total + '</span></div>';
}

/* ---------------------------------------------------------------- icons (inline SVG, stroke style) */
const IC = {
  discover: '<circle cx="12" cy="12" r="9"/><path d="m16 8-2.5 5.5L8 16l2.5-5.5z"/>',
  library: '<path d="M4 4h4v16H4zM10 4h4v16h-4zM16 5l4 1-3 14-4-1z"/>',
  add: '<path d="M12 5v14M5 12h14"/>', import: '<path d="M12 3v12M7 10l5 5 5-5M4 21h16"/>',
  calendar: '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/>',
  activity: '<path d="M3 12h4l3-8 4 16 3-8h4"/>', wanted: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1"/>',
  settings: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>',
  system: '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>',
  refresh: '<path d="M21 12a9 9 0 1 1-3-6.7L21 8M21 3v5h-5"/>', search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>', edit: '<path d="M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/>',
  trash: '<path d="M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6"/>', rename: '<path d="M4 7V4h16v3M9 20h6M12 4v16"/>',
  grid: '<rect x="3" y="3" width="7" height="7"/><rect x="14" y="3" width="7" height="7"/><rect x="3" y="14" width="7" height="7"/><rect x="14" y="14" width="7" height="7"/>',
  table: '<path d="M3 5h18M3 12h18M3 19h18"/>', sort: '<path d="M7 4v16M3 16l4 4 4-4M17 20V4M13 8l4-4 4 4"/>',
  filter: '<path d="M3 4h18l-7 9v6l-4 2v-8z"/>', check: '<path d="M20 6 9 17l-5-5"/>', x: '<path d="M18 6 6 18M6 6l12 12"/>',
  bookmark: '<path d="M6 3h12v18l-6-4-6 4z"/>', bookmarkf: '<path d="M6 3h12v18l-6-4-6 4z" fill="currentColor"/>',
  folder: '<path d="M3 6a2 2 0 0 1 2-2h4l2 3h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
  disc: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="2"/>', heart: '<path d="M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.7l-1-1.1a5.5 5.5 0 1 0-7.8 7.8L12 21l8.8-8.6a5.5 5.5 0 0 0 0-7.8z"/>',
  warn: '<path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0zM12 9v4M12 17h.01"/>',
  ok: '<circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/>', info: '<circle cx="12" cy="12" r="9"/><path d="M12 16v-4M12 8h.01"/>',
  download: '<path d="M12 3v12M7 10l5 5 5-5M4 21h16"/>', play: '<path d="M6 4l14 8-14 8z"/>', list: '<path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/>',
  chevron: '<path d="m9 6 6 6-6 6"/>', chevd: '<path d="m6 9 6 6 6-6"/>', select: '<rect x="3" y="3" width="18" height="18" rx="3"/><path d="m8 12 3 3 5-6"/>',
  backup: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5M12 15V3"/>', copy: '<rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1"/>',
  block: '<circle cx="12" cy="12" r="9"/><path d="m5.6 5.6 12.8 12.8"/>', link: '<path d="M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7"/>'
};
function icon(n, s) { return '<svg width="' + (s || 18) + '" height="' + (s || 18) + '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' + (IC[n] || '') + '</svg>'; }
function tbtn(act, ic, label, attrs) { return '<button class="tbtn" data-act="' + act + '" ' + (attrs || '') + '>' + icon(ic, 20) + '<span>' + esc(label) + '</span></button>'; }
function monBtn(on, act, attrs) { return '<button class="mon ' + (on ? 'on' : '') + '" title="' + (on ? 'Monitored — click to unmonitor' : 'Unmonitored — click to monitor') + '" data-act="' + act + '" ' + (attrs || '') + '>' + icon(on ? 'bookmarkf' : 'bookmark') + '</button>'; }

/* ---------------------------------------------------------------- toasts / modals */
function toast(msg, kind) {
  const t = document.createElement('div');
  t.className = 'toast ' + (kind || '');
  t.textContent = msg;
  $('#toasts').appendChild(t);
  setTimeout(() => { t.style.opacity = '0'; t.style.transition = 'opacity .4s'; }, kind === 'err' ? 7000 : 3500);
  setTimeout(() => t.remove(), kind === 'err' ? 7500 : 4000);
}
let modalStack = [];
function modal(title, body, opts) {
  opts = opts || {};
  const o = document.createElement('div');
  o.className = 'overlay';
  o.innerHTML = '<div class="modal ' + (opts.cls || '') + '"><header><h2>' + title + '</h2>' + (opts.headerRight || '') +
    '<button class="iconbtn" data-close>' + icon('x') + '</button></header><div class="body">' + body + '</div>' +
    (opts.footer !== false ? '<footer>' + (opts.footerLeft ? '<div class="left">' + opts.footerLeft + '</div>' : '') + (opts.footer || '<button class="btn closebtn" data-close>Close</button>') + '</footer>' : '') + '</div>';
  o.addEventListener('mousedown', e => { if (e.target === o) closeModal(o); });
  o.addEventListener('click', e => { if (e.target.closest('[data-close]')) closeModal(o); });
  document.body.appendChild(o);
  modalStack.push(o);
  const f = o.querySelector('input:not([type=checkbox]):not([readonly]), select, textarea');
  if (f && !opts.noFocus) setTimeout(() => f.focus(), 30);
  if (opts.onClose) o._onClose = opts.onClose;
  if (opts.canClose) o._canClose = opts.canClose;
  return o;
}
function closeModal(o) {
  o = o || modalStack[modalStack.length - 1];
  if (!o) return;
  if (o._canClose && !o._canClose()) return false;
  modalStack = modalStack.filter(x => x !== o);
  const onClose = o._onClose;
  o._onClose = null;
  o.remove();
  if (onClose) onClose();
  return true;
}
// Moving to the next step is not cancelling or completing the whole flow.
function advanceModal(o, openNext) {
  if (o) {
    o._onClose = null;
    closeModal(o);
  }
  return openNext();
}
document.addEventListener('keydown', e => { if (e.key === 'Escape' && modalStack.length) closeModal(); });
function confirmBox(title, text, okLabel, danger, extra) {
  return new Promise(res => {
    const m = modal(esc(title), '<p style="margin:0">' + text + '</p>' + (extra || ''), { cls: 'confirm',
      footer: '<button class="btn" data-close>Cancel</button><button class="btn ' + (danger ? 'danger' : 'primary') + '" data-ok>' + esc(okLabel || 'OK') + '</button>',
      onClose: () => res(null), noFocus: true
    });
    m.querySelector('[data-ok]').onclick = () => { const vals = readForm(m); m._onClose = null; closeModal(m); res(vals); };
  });
}

/* ---------------------------------------------------------------- form builder
   field: {k, label, type: text|number|password|select|checkbox|textarea|list|path|info, options:[[v,l]], help, ph, warn} */
function formHtml(fields, vals) {
  vals = vals || {};
  return '<div class="form">' + fields.map(f => {
    if (f.type === 'heading') return '<div></div><h3 style="margin:10px 0 0">' + esc(f.label) + '</h3>';
    const v = vals[f.k] !== undefined ? vals[f.k] : (f.def !== undefined ? f.def : '');
    let inp;
    const id = 'f_' + f.k.replace(/\W/g, '_');
    if (f.type === 'checkbox') inp = '<label class="switch"><input type="checkbox" name="' + f.k + '" id="' + id + '" ' + (v ? 'checked' : '') + '><span></span></label>';
    else if (f.type === 'select') inp = '<select name="' + f.k + '" id="' + id + '">' + f.options.map(o => '<option value="' + esc(o[0]) + '" ' + (String(o[0]) === String(v) ? 'selected' : '') + '>' + esc(o[1]) + '</option>').join('') + '</select>';
    else if (f.type === 'textarea') inp = '<textarea name="' + f.k + '" id="' + id + '" placeholder="' + esc(f.ph || '') + '">' + esc(v) + '</textarea>';
    else if (f.type === 'list') inp = '<input type="text" name="' + f.k + '" id="' + id + '" data-list value="' + esc((v || []).join(', ')) + '" placeholder="' + esc(f.ph || 'comma separated') + '">';
    else if (f.type === 'info') inp = '<div style="padding-top:7px">' + (f.html || esc(v)) + '</div>';
    else if (f.type === 'path') inp = '<div class="inline"><input type="text" name="' + f.k + '" id="' + id + '" value="' + esc(v) + '" placeholder="' + esc(f.ph || '/data/media/Audio') + '"><button class="btn" type="button" data-act="browse" data-target="' + id + '">' + icon('folder', 16) + '</button></div>';
    else inp = '<input type="' + (f.type || 'text') + '" name="' + f.k + '" id="' + id + '" value="' + esc(v) + '" placeholder="' + esc(f.ph || '') + '"' + (f.ro ? ' readonly' : '') + (f.type === 'number' ? ' step="any"' : '') + '>';
    return '<label for="' + id + '">' + esc(f.label) + '</label><div class="field">' + inp + (f.extra || '') +
      (f.help ? '<div class="help">' + f.help + '</div>' : '') + (f.warn ? '<div class="help warn">' + f.warn + '</div>' : '') + '</div>';
  }).join('') + '</div>';
}
function readForm(root) {
  const out = {};
  $$('input[name], select[name], textarea[name]', root).forEach(el => {
    const k = el.name;
    let v;
    if (el.type === 'checkbox') v = el.checked;
    else if (el.dataset.list !== undefined) v = el.value.split(',').map(s => s.trim()).filter(Boolean);
    else if (el.type === 'number') v = el.value === '' ? null : Number(el.value);
    else v = el.value;
    setPath(out, k, v);
  });
  return out;
}
function setPath(o, k, v) { const p = k.split('.'); let c = o; p.slice(0, -1).forEach(x => { c = c[x] = c[x] || {}; }); c[p[p.length - 1]] = v; }
function flat(o, pre, out) { out = out || {}; Object.keys(o || {}).forEach(k => { const v = o[k]; if (v && typeof v === 'object' && !Array.isArray(v)) flat(v, (pre || '') + k + '.', out); else out[(pre || '') + k] = v; }); return out; }

/* folder browser (for root folders, paths, manual import) */
ACT.browse = async el => {
  const target = document.getElementById(el.dataset.target);
  const pick = await browseFolder(target.value || '/');
  if (pick) { target.value = pick; target.dispatchEvent(new Event('input')); target.dispatchEvent(new Event('change')); }
};
function browseFolder(start) {
  return new Promise(resolve=>{
    let current=null,sequence=0,edits=0,validated=null;
    const hint=S.platform==='windows'?'Folders are on this Windows computer. Type a full path and choose Go, or browse a drive.':'Folders are on the computer running Audarr. In Docker, use the folder path mapped inside the container.';
    const m=modal('Choose a folder','<div class="row" style="gap:8px"><input type="text" id="bpath" aria-label="Folder path" placeholder="Type a folder path"><button class="btn" id="bgo">Go</button></div><div id="berror" role="alert" class="err" style="margin-top:8px"></div><div class="browser" id="blist" style="margin-top:10px"></div><div class="help dim" style="margin-top:8px">'+esc(hint)+'</div>',{
      footer:'<button class="btn" data-close>Cancel</button><button class="btn primary" data-ok disabled>Choose</button>',onClose:()=>{sequence++;resolve(null);}
    });
    const input=$('#bpath',m),choose=m.querySelector('[data-ok]');
    const load=async(path,strict=false)=>{
      const request=++sequence,version=edits;choose.disabled=true;$('#berror',m).textContent='';
      try{
        const result=await GET('/filesystem?path='+encodeURIComponent(path||'')+(strict?'&strict=true':''));
        if(!m.isConnected||request!==sequence)return false;
        current=result.path;validated=result.path;
        if(version===edits)input.value=current==='Computer'?'':current;
        choose.disabled=current==='Computer'||version!==edits;
        $('#blist',m).innerHTML=(result.parent?'<a href="#" data-p="'+esc(result.parent)+'">'+icon('folder',16)+' ..</a>':'')+
          result.directories.map(dir=>'<a href="#" data-p="'+esc(dir.path)+'">'+icon('folder',16)+esc(dir.name)+'</a>').join('')+
          (result.hint?'<div class="dim small" style="padding:10px">'+esc(result.hint)+'</div>':'');
        if(!result.directories.length)$('#blist',m).innerHTML+='<p class="dim small">No subfolders</p>';
        return true;
      }catch(error){if(m.isConnected&&request===sequence){validated=null;$('#berror',m).textContent=error.message;}return false;}
    };
    $('#blist',m).addEventListener('click',event=>{const link=event.target.closest('a');if(link){event.preventDefault();load(link.dataset.p);}});
    input.addEventListener('input',()=>{edits++;validated=null;choose.disabled=true;});
    input.addEventListener('keydown',event=>{if(event.key==='Enter'){event.preventDefault();load(input.value.trim(),true);}});
    $('#bgo',m).onclick=()=>load(input.value.trim(),true);
    choose.onclick=()=>{if(choose.disabled||!validated||validated==='Computer')return;m._onClose=null;sequence++;closeModal(m);resolve(validated);};
    load(start||(S.platform==='windows'?'Computer':'/data'));
  });
}

/* ---------------------------------------------------------------- caches */
async function loadShared(force) {
  if (force || !S.profiles) {
    const r = await Promise.all([GET('/qualityprofile'), GET('/metadataprofile'), GET('/rootfolder'), GET('/config'), GET('/qualitydefinition')]);
    S.profiles = r[0]; S.mprofiles = r[1]; S.roots = r[2]; S.config = r[3]; S.qdefs = r[4];
    renderNav();
  }
}
function pname(list, id) { const p = (list || []).find(x => x.id === id); return p ? p.name : '—'; }

/* ---------------------------------------------------------------- navigation */
const NAV = [
  ['#/', 'library', 'Library', [['#/', 'Artists'], ['#/add', 'Add New'], ['#/import', 'Library Import'], ['#/library-health', 'Library health']]],
  ['#/discover', 'discover', 'Discover', [['#/discover','Find artists'],['#/discover/mixtapes','Mixtape Maker']]],
  ['#/buddies', 'user', 'Buddies'],
  ['#/calendar', 'calendar', 'Calendar'],
  ['#/rip', 'disc', 'Rip CD'],
  ['#/youtube', 'heart', 'YouTube Music'],
  ['#/activity/queue', 'activity', 'Activity', [['#/activity/queue', 'Queue'], ['#/activity/history', 'History'], ['#/activity/blocklist', 'Blocklist']], 'queue'],
  ['#/wanted/missing', 'wanted', 'Wanted', [['#/wanted/missing', 'Missing'], ['#/wanted/cutoff', 'Cutoff Unmet'], ['#/wanted/mismatch', 'Wrong Files']]],
  ['#/settings/media', 'settings', 'Settings', [['#/settings/media', 'Media Management'], ['#/settings/profiles', 'Profiles'], ['#/settings/indexers', 'Indexers'],
    ['#/settings/clients', 'Download Clients'], ['#/settings/search', 'Search'], ['#/settings/connect', 'Connect'], ['#/settings/metadata', 'Metadata'], ['#/settings/general', 'General'], ['#/settings/library-mode', 'Library Only'], ['#/settings/ui', 'UI'], ['#/setup', 'Setup wizard']]],
  ['#/system/status', 'system', 'System', [['#/system/status', 'Status'], ['#/system/time-machine','Library Time Machine'], ['#/system/sync', 'AudarrSync'], ['#/system/tasks', 'Tasks'], ['#/system/updates', 'Updates'], ['#/system/backup', 'Backup'], ['#/system/logs', 'Logs']], 'health'],
  ['#/buddy-library', 'library', 'Buddy Browser'],
  ['#/plugins', 'grid', 'Plugins']
];
let badges = { queue: 0, health: 0, healthLevel: '' };
function libraryOnly() { return !!S.config?.host?.library_only; }
function libraryFeature(name) { return !libraryOnly() || (S.config?.library_mode?.[name] ?? name==='buddies'); }
function optionalFeature(hash) {
  const key=(hash||'').replace(/^#/, '').split(/[/?]/)[1];
  return ({calendar:'calendar',discover:'discover',youtube:'youtube',rip:'rip',buddies:'buddies','buddy-library':'buddies'})[key];
}
const SIDEBAR_IDS = ['library','discover','buddies','calendar','rip','youtube','activity','wanted','settings','system','buddy-browser','plugins'];
function defaultSidebar() {
  return [
    {name:'Library',items:['library','rip','youtube']},
    {name:'Explore',items:['discover','buddy-browser','calendar']},
    {name:'Manage',items:['buddies','activity','wanted']},
    {name:'System',items:['settings','plugins','system']}
  ].map(group=>({name:group.name,items:group.items.map(id=>({id,visible:true}))}));
}
function sidebarLayout() {
  try {
    const groups=JSON.parse(S.config?.ui?.sidebar_layout || 'null');
    if (!Array.isArray(groups) || !groups.length) return defaultSidebar();
    const seen=new Set();
    const result=groups.map(group=>({name:String(group.name).slice(0,40),items:group.items.filter(item=>{
      if (!SIDEBAR_IDS.includes(item.id) || seen.has(item.id)) return false;
      seen.add(item.id);return true;
    }).map(item=>({id:item.id,visible:item.visible!==false}))}));
    for (const id of SIDEBAR_IDS) if (!seen.has(id)) {
      const target=id==='buddy-browser' ? result.find(group=>group.items.some(item=>item.id==='discover')) : id==='plugins' ? result.find(group=>group.items.some(item=>item.id==='settings')) : null;
      (target||result[result.length-1]).items.push({id,visible:true});
    }
    return result;
  } catch (_) { return defaultSidebar(); }
}
let sidebarHash='';
function renderNav() {
  document.documentElement.dataset.libraryOnly = String(libraryOnly());
  const h=location.hash || '#/', changed=h!==sidebarHash;sidebarHash=h;
  let closed=store('sidebarCollapsed');
  if(!Array.isArray(closed)){closed=sidebarLayout().slice(1).map(group=>group.name);store('sidebarCollapsed',closed);}
  const isLib=h==='#/' || h.startsWith('#/artist') || h==='#/add' || h.startsWith('#/import') || h==='#/library-health';
  const entry=item=>{
    if (!item.visible || (['buddies','buddy-browser'].includes(item.id) && !S.config?.buddies?.enabled)) return null;
    const feature=({'buddy-browser':'buddies',buddies:'buddies',rip:'rip',youtube:'youtube',calendar:'calendar',discover:'discover'})[item.id];
    if(feature&&!libraryFeature(feature))return null;
    const index=SIDEBAR_IDS.indexOf(item.id);let n=NAV[index];
    if (item.id==='library') n=[...n.slice(0,2),'Artists',...n.slice(3)];
    if (libraryOnly() && item.id==='wanted') n=['#/wanted/mismatch','wanted','Library checks',[['#/wanted/mismatch','Wrong Files']]];
    const on=item.id==='library' ? isLib : h.split('/')[1]===n[0].split('/')[1];
    const badge=n[4]==='queue' && badges.queue ? '<span class="badge">'+badges.queue+'</span>' :
      n[4]==='health' && badges.health ? '<span class="badge '+badges.healthLevel+'">'+badges.health+'</span>' : '';
    const subs=(n[3]||[]).filter(sub=>!(item.id==='library'&&sub[0]==='#/')).filter(sub=>!libraryOnly() || !['#/settings/indexers','#/settings/clients','#/settings/search','#/activity/blocklist','#/wanted/missing','#/wanted/cutoff'].includes(sub[0]));
    return {on,html:'<div class="grp '+(on?'open':'')+'"><a class="nav '+(on?'on':'')+'" href="'+n[0]+'">'+icon(n[1])+esc(n[2])+badge+'</a>'+
      (subs.length?'<div class="sub">'+subs.map(sub=>'<a href="'+sub[0]+'" class="'+(h===sub[0] || (sub[0]==='#/' && h.startsWith('#/artist'))?'on':'')+'">'+esc(sub[1])+'</a>').join('')+'</div>':'')+'</div>'};
  };
  $('#side').innerHTML=sidebarLayout().map((group,index)=>{
    const entries=group.items.map(entry).filter(Boolean);if (!entries.length) return '';
    if (changed && entries.some(item=>item.on)) closed=closed.filter(name=>name!==group.name);
    return '<details class="sidebar-group" data-sidebar-group="'+index+'" '+(!closed.includes(group.name)?'open':'')+'><summary>'+esc(group.name)+'</summary>'+entries.map(item=>item.html).join('')+'</details>';
  }).join('')+'<a class="sidebar-customize" href="#/help">'+icon('info',14)+' Help & guides</a><a class="sidebar-customize" href="#/settings/sidebar">'+icon('edit',14)+' Customize sidebar</a>'+
    '<a class="sig" href="https://github.com/apristel/audarr" target="_blank" rel="noopener" title="Audarr is free software by apristel">Audarr '+esc(S.version||'')+' · <span>apristel</span></a>';
  const groups=sidebarLayout();
  $$('[data-sidebar-group]').forEach(details=>details.ontoggle=()=>{
    const name=groups[+details.dataset.sidebarGroup].name;
    const names=new Set(store('sidebarCollapsed') || []);
    if (details.open) names.delete(name);else names.add(name);
    store('sidebarCollapsed',[...names]);
  });
}
try { console.info('%c♪ Audarr%c — your music, sorted. Made by apristel · https://github.com/apristel/audarr', 'color:#19b37a;font-weight:700;font-size:14px', 'color:#9aa3b1'); } catch (e) {}
function page(rx, fn) { PAGES.push([rx, fn]); }
let currentRender = null, renderSeq = 0;
// Only pages whose data is safe to replace participate. Forms and matching workflows
// keep their own state; a background update must never discard an unfinished edit.
const LIVE_PAGES = /^#(?:\/$|\/calendar$|\/rip$|\/activity\/(queue|history|blocklist)$|\/wanted\/(missing|cutoff)$|\/system\/(status|tasks|backup|logs)$)/;
function livePageBusy() {
  const main = $('#main'), focus = document.activeElement;
  return document.hidden || modalStack.length || (main && focus && main.contains(focus) &&
    (focus.matches('input,select,textarea,[contenteditable="true"]'))) ||
    (window.getSelection && String(window.getSelection()).length > 0);
}
function acceptPageData(el, data) {
  if (!el.isConnected) return false;
  const snapshot = JSON.stringify(data);
  if (el._liveRefresh && (livePageBusy() || snapshot === el._dataSnapshot)) return false;
  el._dataSnapshot = snapshot;
  return true;
}
async function refreshLivePage() {
  if (LIVE_PAGES.test(location.hash || '#/') && !livePageBusy() && currentRender) {
    try { await currentRender(true); } catch (e) { /* retain the view; retry next tick */ }
  }
}
async function route() {
  const seq = ++renderSeq;
  document.body.classList.remove('nav-open');
  while (modalStack.length) { if (closeModal() === false) break; }
  const h = (location.hash || '#/').slice(1) || '/';
  renderNav();
  // Give each route its own node: late requests cannot overwrite a different page.
  const oldMain = $('#main'), main = oldMain.cloneNode(false);
  oldMain.replaceWith(main);
  currentRender = null;
  for (const [rx, fn] of PAGES) {
    const m = h.match(rx);
    if (m) {
      let running = false, pending = false;
      const render = async (live, initial) => {
        if (seq !== renderSeq) return;
        if (running) { if (!live) pending = true; return; }
        running = true; main._liveRefresh = !!live;
        try { await fn(m, main, !initial); }
        finally {
          running = false; main._liveRefresh = false;
          if (pending && seq === renderSeq) { pending = false; refreshPage(); }
        }
      };
      currentRender = live => render(live, false);
      main.innerHTML = '<div class="loading">Loading</div>';
      try { await loadShared(); if (seq === renderSeq) {
        const feature=optionalFeature(h);
        if(feature&&!libraryFeature(feature))main.innerHTML='<div class="page empty"><h1>This feature is off in Library Only mode</h1><p>Your library remains available. Enable this optional feature when you want to use it.</p><a class="btn" href="#/settings/library-mode">Library Only settings</a></div>';
        else await render(false, true);
      } }
      catch (e) { if (seq === renderSeq) main.innerHTML = '<div class="page"><div class="notice err">' + icon('warn') + '<div><b>Something went wrong.</b><br>' + esc(e.message) + '</div></div></div>'; }
      if (seq === renderSeq) window.scrollTo(0, 0);
      return;
    }
  }
  main.innerHTML = '<div class="page"><div class="empty">' + icon('warn') + '<h2>Page not found</h2><a href="#/">Back to the library</a></div></div>';
}
function refreshPage() { if (currentRender) return currentRender(false).catch(e => toast(e.message, 'err')); }
window.addEventListener('hashchange', route);
document.addEventListener('click', e => {
  const el = e.target.closest('[data-act]');
  if (!el) return;
  const fn = ACT[el.dataset.act];
  if (fn) { e.preventDefault(); e.stopPropagation(); Promise.resolve(fn(el, e)).catch(err => toast(err.message, 'err')); }
});
ACT['nav-toggle'] = () => document.body.classList.toggle('nav-open');
ACT.theme = () => {
  const r = document.documentElement, t = r.dataset.theme === 'light' ? 'dark' : 'light';
  r.dataset.theme = t; try { localStorage.setItem('audarr.theme', t); } catch (e) { /* private mode */ }
};
function store(k, v) { try { if (v === undefined) return JSON.parse(localStorage.getItem('audarr.' + k)); localStorage.setItem('audarr.' + k, JSON.stringify(v)); } catch (e) { return null; } }

/* ---------------------------------------------------------------- top search (local artists, albums and songs) */
(function () {
  const q=$('#q'),drop=$('#qdrop');let sel=-1,items=[],request=0,timer=null,notes=[];
  const only=()=>!!S.config?.host?.library_only;
  const shared=()=>!!S.config?.buddies?.enabled&&(!only()||(S.config?.library_mode?.buddies??true));
  const close=()=>{request++;clearTimeout(timer);items=[];sel=-1;drop.style.display='none';};
  const render=()=>{
    const labels={artist:'Artists',album:'Albums',song:'Songs','buddy-artist':'Buddy artists','buddy-album':'Buddy albums','buddy-song':'Buddy songs'};let previous='';
    drop.innerHTML=items.map((item,index)=>{
      const heading=labels[item.kind]&&item.kind!==previous?'<div class="search-section">'+labels[item.kind]+'</div>':'';previous=item.kind;
      const remote=item.kind.startsWith('buddy-');
      const href=item.kind==='usenet'?'#/usenet?term='+encodeURIComponent(item.title):remote?'#/buddy-library/'+item.buddy_id+'/artist/'+(item.artist_id||item.id):'#/artist/'+(item.artist_id||item.id);
      const image=item.kind==='artist'?'<img src="'+B+'/api/v1/mediacover/artist/'+item.id+'" onerror="this.style.visibility=\'hidden\'">':icon(item.kind==='usenet'?'search':item.kind.endsWith('song')?'play':'disc',18);
      const link='<a href="'+href+'" data-search-result="'+index+'" class="'+(index===sel?'sel':'')+'">'+image+'<span><b>'+esc(item.kind==='usenet'?'Search Usenet for “'+item.title+'”':item.title)+'</b>'+(item.detail?'<small>'+esc(item.detail)+'</small>':'')+'</span></a>';
      return heading+(remote?'<div class="search-buddy-row">'+link+'<button class="btn sm" data-search-copy="'+index+'" aria-label="Copy '+esc([item.title,item.artist,item.album].filter(Boolean).join(' · '))+' from '+esc(item.buddy_name)+'">Copy…</button></div>':link);
    }).join('')+notes.map(note=>'<p class="search-section">'+esc(note)+'</p>').join('');drop.style.display='block';
  };
  const activate=async index=>{
    const item=items[index];if(!item)return;close();q.value='';q.blur();
    if(item.kind==='artist')location.hash='#/artist/'+item.id;
    else if(item.kind==='usenet'){if(!only())location.hash='#/usenet?term='+encodeURIComponent(item.title);}
    else if(item.kind.startsWith('buddy-')){
      if(item.kind==='buddy-artist')location.hash='#/buddy-library/'+item.buddy_id+'/artist/'+item.id;
      else try{await buddySearchCopy(item);}catch(error){toast(error.message,'err');}
    }
    else try{await albumModal(item.kind==='album'?item.id:item.album_id,'tracks',null,item.kind==='song'?{focusTrack:item.id}:{});}catch(error){toast(error.message,'err');}
  };
  q.addEventListener('input',()=>{
    const term=q.value.trim().slice(0,200);close();notes=[];if(!term)return;const sequence=request;
    timer=setTimeout(async()=>{
      try{
        const result=await GET('/library/search?term='+encodeURIComponent(term));
        if(sequence!==request || q.value.trim().slice(0,200)!==term)return;
        items=[...(result.artists||[]).map(item=>({...item,kind:'artist',title:item.name})),
          ...(result.albums||[]).map(item=>({...item,kind:'album',detail:item.artist+(item.on_disk?'':' · No files yet')})),
          ...(result.songs||[]).map(item=>({...item,kind:'song',detail:item.artist+' · '+item.album+(item.on_disk?'':' · No file yet')}))];
        notes=shared()?['Checking buddy libraries…']:[];render();
        if(shared()){
          try{
            const remote=await GET('/library/buddy-search?term='+encodeURIComponent(term));
            if(sequence!==request || q.value.trim().slice(0,200)!==term)return;
            notes=[];
            for(const buddy of remote.buddies||[]){
              if(buddy.error)notes.push(buddy.name+': '+buddy.error);
              if(buddy.limited)notes.push(buddy.name+': '+buddy.limited);
              for(const [key,kind] of [['artists','artist'],['albums','album'],['songs','song']])for(const match of buddy[key]||[])items.push({...match,kind:'buddy-'+kind,title:match.title||match.name,buddy_id:buddy.id,buddy_name:buddy.name,detail:'Shared by '+buddy.name+(match.artist?' · '+match.artist:'')+(match.album?' · '+match.album:'')});
            }
          }catch(error){if(sequence!==request)return;notes=['Buddy search is unavailable. Local results are still available.'];}
        }
        if(sequence!==request)return;
        if(!items.length){notes.push('No matches in the libraries searched.');if(!only())items.push({kind:'usenet',title:term,detail:'Search configured indexers. Nothing downloads automatically.'});}
        render();
      }catch(error){if(sequence===request){drop.innerHTML='<p class="search-section">'+esc('Could not search the library: '+error.message)+'</p>';drop.style.display='block';}}
    },180);
  });
  q.addEventListener('keydown',event=>{
    if(event.key==='ArrowDown'||event.key==='ArrowUp'){
      sel=event.key==='ArrowDown'?Math.min(sel+1,items.length-1):Math.max(sel-1,0);if(items.length)render();event.preventDefault();
    }else if(event.key==='Enter'){event.preventDefault();activate(sel<0?0:sel);}
    else if(event.key==='Escape'){q.value='';close();}
  });
  const closeAfterFocus=()=>setTimeout(()=>{if(document.activeElement!==q&&!drop.contains?.(document.activeElement))close();},150);
  q.addEventListener('blur',closeAfterFocus);
  drop.addEventListener('focusout',closeAfterFocus);
  drop.addEventListener('mousedown',event=>{if(event.target.closest('[data-search-result]')||event.target.closest('[data-search-copy]'))event.preventDefault();});
  drop.addEventListener('click',event=>{const copy=event.target.closest('[data-search-copy]');if(copy&&copy.dataset.searchCopy!==undefined){event.preventDefault();const item=items[+copy.dataset.searchCopy];close();q.value='';buddySearchCopy(item).catch(error=>toast(error.message,'err'));return;}const item=event.target.closest('[data-search-result]');if(item){event.preventDefault();activate(+item.dataset.searchResult);}});
  document.addEventListener('keydown',event=>{if(event.key==='/'&&!/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)){event.preventDefault();q.focus();}});
})();

/* ---------------------------------------------------------------- phone layout: label table cells
   On small screens tables are shown as cards (app.css); every cell gets its column header as a label. Cells with
   no header text (images, checkboxes, monitor toggles, action buttons) are marked tight so they sit side by side. */
function labelTables(root) {
  $$('table.t', root || document).forEach(t => {
    const heads = $$('thead th', t).map(th => th.textContent.replace(/[▲▼]/g, '').trim());
    if (!heads.length) return;
    $$('tbody tr', t).forEach(tr => {
      let i = 0;
      Array.from(tr.children).forEach(td => {
        const span = +td.getAttribute('colspan') || 1;
        const h = heads[i] || '';
        if (!td.hasAttribute('data-label')) {
          td.setAttribute('data-label', h);
          if (!h && !td.classList.contains('act')) td.classList.add('cell-tight');
          if (!h && td.classList.contains('act')) td.classList.add('cell-tight');
          // short values (date, size, quality, country…) sit two to a row on phones instead of one per line
          if (h && td.textContent.trim().length <= 24 && !td.querySelector('button, select, input, textarea, .bar, img')) td.classList.add('cell-half');
        }
        i += span;
      });
    });
  });
}
let labelPending = false;
new MutationObserver(() => {
  if (labelPending) return;
  labelPending = true;
  requestAnimationFrame(() => { labelPending = false; labelTables(); });
}).observe(document.body, { childList: true, subtree: true });

/* ---------------------------------------------------------------- health + badges poll */
let statusRequest = null, statusTimer = null;
function scheduleStatus() {
  clearTimeout(statusTimer);
  statusTimer = setTimeout(() => { pollStatus(); refreshLivePage(); }, 150);
}
async function pollStatus() {
  if (statusRequest) return statusRequest;
  statusRequest = updateStatus();
  try { await statusRequest; } finally { statusRequest = null; }
}
async function updateStatus() {
  try {
    const [health, stats] = await Promise.allSettled([GET('/health'), GET('/stats')]);
    const h = health.status === 'fulfilled' ? health.value : S.health;
    const st = stats.status === 'fulfilled' ? stats.value : null;
    S.health = h;
    const errs = h.filter(x => x.type === 'error').length, warns = h.filter(x => x.type === 'warning').length;
    const next = { queue: st ? Number(st.queue || 0) + Number(st.blocked || 0) : badges.queue, health: errs + warns, healthLevel: errs ? 'err' : 'warn' };
    const changed = JSON.stringify(next) !== JSON.stringify(badges);
    badges = next;
    $('#healthbtn').innerHTML = (errs || warns) ? '<span style="color:var(--' + (errs ? 'err' : 'warn') + ')">' + icon('warn') + '</span>' : '';
    $('#healthbtn').title = h.map(x => x.message).join('\n') || 'All good';
    if (changed) renderNav();
  } catch (e) { /* offline: keep last state */ }
}
function registerPwa() {
  if ('serviceWorker' in navigator && window.isSecureContext) {
    navigator.serviceWorker.register(B + '/sw.js', { scope: B + '/' }).catch(() => { /* not installable here */ });
  }
}
/* ---------------------------------------------------------------- "Install app" (PWA) */
let installEvt = null;
const isStandalone = () => (window.matchMedia && matchMedia('(display-mode: standalone)').matches) || navigator.standalone === true;
function showInstallBtn() {
  const b = $('#installbtn'); if (!b) return;
  b.style.display = isStandalone() || store('installHidden') ? 'none' : '';
}
window.addEventListener('beforeinstallprompt', e => { e.preventDefault(); installEvt = e; showInstallBtn(); });
window.addEventListener('appinstalled', () => { installEvt = null; store('installHidden', true); showInstallBtn(); toast('Audarr is installed — find it on your home screen / app list'); });
ACT['pwa-install'] = async () => {
  if (installEvt) {                                   // Chrome / Edge / Android: the browser's own install dialog
    installEvt.prompt();
    const r = await installEvt.userChoice.catch(() => null);
    if (r && r.outcome === 'accepted') { installEvt = null; showInstallBtn(); }
    return;
  }
  const ua = navigator.userAgent, ios = /iPhone|iPad|iPod/.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1);
  const android = /Android/.test(ua), safariMac = /Macintosh/.test(ua) && /Safari/.test(ua) && !/Chrome|Chromium|Edg|Firefox/.test(ua);
  const firefox = /Firefox|FxiOS/.test(ua), edge = /Edg\//.test(ua);
  const pub = S.publicUrl, here = location.origin + B;
  let h;
  if (!window.isSecureContext) {
    h = '<p style="margin-top:0">Phones and browsers only install apps from a <b>secure (https) address</b>. You opened Audarr at <span class="mono">' + esc(here) + '</span>, which is plain http.</p>' +
      (pub ? '<p>Open Audarr at your secure address and press <b>Install app</b> there:</p><p><a class="btn primary" href="' + esc(pub) + '/">' + icon('link', 16) + ' Open ' + esc(pub.replace(/^https:\/\//, '')) + '</a></p>'
           : '<p>Put Audarr behind an https address first (Cloudflare, a reverse proxy with a certificate…), open it there, and this button will install it.</p>');
  } else if (ios) {
    h = '<ol class="steps"><li>Tap the <b>Share</b> button <span class="muted">(the square with an arrow, at the bottom' + (/iPad/.test(ua) ? ' or top' : '') + ' of Safari)</span>.</li>' +
      '<li>Scroll down and tap <b>Add to Home Screen</b>.</li><li>Tap <b>Add</b>. Audarr opens full-screen from its icon, like any app.</li></ol>' +
      (/CriOS|FxiOS|EdgiOS/.test(ua) ? '<p class="muted small">In Chrome/Firefox on iPhone the Share button is in the address bar or the ⋯ menu; if Add to Home Screen is missing, open this page in Safari.</p>' : '');
  } else if (android) {
    h = '<ol class="steps"><li>Open the browser menu <b>⋮</b> (top right).</li><li>Tap <b>Install app</b> (or <b>Add to Home screen</b>).</li><li>Confirm. Audarr gets its own icon and opens without the browser bar.</li></ol>';
  } else if (safariMac) {
    h = '<ol class="steps"><li>In the menu bar choose <b>File › Add to Dock…</b></li><li>Click <b>Add</b>. Audarr opens in its own window from the Dock.</li></ol>';
  } else if (firefox) {
    h = '<p style="margin-top:0">Firefox doesn\'t install web apps on computers. Open this page in <b>Chrome</b> or <b>Edge</b> and press <b>Install app</b> — or on your phone, use the browser menu’s <b>Add to Home screen</b>.</p>';
  } else {
    h = '<ol class="steps"><li>Look for the <b>install icon</b> at the right end of the address bar <span class="muted">(a screen with a down arrow)</span> and click it —</li>' +
      '<li>or open the menu <b>⋮</b> › ' + (edge ? '<b>Apps › Install this site as an app</b>' : '<b>Cast, save and share › Install page as app…</b>') + '.</li>' +
      '<li>Audarr opens in its own window and shows up with your other apps.</li></ol>' +
      '<p class="muted small">Not offered? The browser may think it\'s already installed — check your app list.</p>';
  }
  const m = modal('Install Audarr as an app', h, { cls: 'confirm', footer: '<button class="btn ghost" data-act="pwa-hide">Hide this button</button><button class="btn primary" data-close>OK</button>', noFocus: true });
  m.querySelector('[data-act=pwa-hide]').onclick = () => { store('installHidden', true); showInstallBtn(); closeModal(m); toast('Hidden — you can still install from the browser menu'); };
};
async function boot() {
  registerPwa();
  try {
    const st = await GET('/system/status');
    $('#ver').textContent = 'v' + st.version; S.version = st.version; S.publicUrl = st.publicUrl; S.artworkRevision=st.artworkRevision||0;
    S.platform = st.platform; S.windowsMode = st.windows_mode;
    if (st.authentication !== 'none') $('#logoutbtn').style.display = '';
    document.title = st.instanceName || 'Audarr';
  } catch (e) { /* route() will show the error */ }
  showInstallBtn();
  await route();
  offerSetup().catch(()=>{});
  pollStatus();
  setInterval(() => { if (!document.hidden) { pollStatus(); refreshLivePage(); } }, 3000);
}
document.addEventListener('visibilitychange', () => { if (!document.hidden) scheduleStatus(); });
window.addEventListener('focus', scheduleStatus);

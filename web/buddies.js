/* Audarr Buddies: explicit sharing, browsing and manual copies. */
'use strict';

function buddiesEnabled() { return !!(S.config && S.config.buddies && S.config.buddies.enabled); }
function buddyAction(fn) { return async (...args) => {try{return await fn(...args);}catch(error){toast(error.message,'err');}}; }
function buddyPortrait(bid, kind, row) {
  return '<div class="buddy-art"><span>' + esc(initials(row.name || row.title)) + '</span><img loading="lazy" alt="" src="' + B + '/api/v1/buddies/' + bid + '/cover/' + kind + '/' + row.id + '" onerror="this.remove()"></div>';
}
function buddyStatus(b) {
  if (b.status === 'active') return b.online ? '<span class="pill ok">Connected · encrypted</span>' : '<span class="pill" title="' + esc(b.connection_message || 'Waiting for your buddy') + '">Reconnecting automatically</span>';
  if (b.expires < Date.now()/1000) return '<span class="pill warn">Invitation expired</span>';
  return '<span class="pill blue">' + ({inviting:'Invitation ready',pending:'Needs your approval',waiting:'Waiting for approval'}[b.status] || esc(b.status)) + '</span>';
}
function buddyConnections(el, state, select, renamed = () => {}) {
  const box = $('#buddy-connections', el); if (!box) return;
  box.innerHTML = state.buddies.map(b => '<article class="buddy-connection">' + buddyAvatar(b) + '<div class="grow"><h3>' + esc(b.name) + '</h3>' + buddyStatus(b) + (b.sync?.enabled?' <span class="pill blue" title="'+esc(b.sync.status||'')+'">BuddySync on</span>':'') +
    (b.nickname && b.status !== 'inviting' && b.peer_name && b.peer_name !== b.name ? '<p class="small muted">Instance: ' + esc(b.peer_name) + '</p>' : '') +
    (b.compatibility?.version?'<p class="buddy-version">'+esc(b.compatibility.version)+(b.compatibility.capabilities?.includes('sync-client-v1')?' · AudarrSync receiver':' · Compatible buddy protocol')+'</p>':'')+'<p class="small muted">You share: ' + (b.share_all ? 'your entire library' : b.artist_ids.length ? b.artist_ids.length + ' selected artist(s)' : 'nothing yet') + '</p></div><div class="btns">' +
    (b.status === 'active' && !b.compatibility?.capabilities?.includes('sync-client-v1') ? '<button class="btn primary" data-buddy-browse="' + b.id + '">Browse library</button>' : b.status === 'pending' ? '<button class="btn primary" data-buddy-approve="' + b.id + '">Review connection</button>' : '') +
    '<button class="btn" data-buddy-policy="' + b.id + '">Sharing</button><span class="buddy-card-divider"></span><button class="iconbtn" title="Rename buddy" data-buddy-rename="' + b.id + '" aria-label="Rename ' + esc(b.name) + '">' + icon('edit',16) + '</button><button class="iconbtn" data-buddy-remove="' + b.id + '" title="Remove buddy">' + icon('x') + '</button></div>' +
    (b.fingerprint && b.status !== 'active' ? '<p class="buddy-fingerprint small muted">Connection fingerprint: <span class="mono">' + esc(b.fingerprint) + '</span></p>' : '') + '</article>').join('') ||
    '<div class="buddy-welcome"><div>' + icon('heart',32) + '</div><h2>Great collections deserve good company.</h2><p>Invite someone you trust, choose what you share, and explore each other’s music.</p><p class="muted small">Nothing is shared until you choose it. Nothing copies automatically.</p></div>';
  $$('[data-buddy-browse]', box).forEach(b => b.onclick = () => select(+b.dataset.buddyBrowse));
  $$('[data-buddy-rename]', box).forEach(button => button.onclick = () => {
    const buddy = state.buddies.find(b => b.id === +button.dataset.buddyRename);
    buddyRename(buddy, result => {
      Object.assign(buddy, result);
      buddyConnections(el, state, select, renamed);
      renamed(result);
    });
  });
  $$('[data-buddy-policy]', box).forEach(button => button.onclick = buddyAction(() => buddyPolicy(state.buddies.find(b => b.id === +button.dataset.buddyPolicy))));
  $$('[data-buddy-approve]', box).forEach(button => button.onclick = buddyAction(async () => {
    const b = state.buddies.find(b => b.id === +button.dataset.buddyApprove);
    if (!await confirmBox('Connect with ' + esc(b.name) + '?', '<p>Confirm this fingerprint with your buddy before approving. Both screens should show the same value.</p><p class="mono buddy-code">' + esc(b.fingerprint) + '</p><p>They can browse and copy only the music you choose to share. They cannot change your settings or delete your music.</p>', 'Approve buddy')) return;
    await POST('/buddies/' + b.id + '/approve'); toast('Buddy approved');
  }));
  $$('[data-buddy-remove]', box).forEach(button => button.onclick = buddyAction(async () => {
    if (!await confirmBox('Remove buddy?', 'Revoke their access and cancel unfinished transfers? Music already copied stays in each person’s library.', 'Remove buddy')) return;
    await DEL('/buddies/' + button.dataset.buddyRemove); toast('Buddy access revoked');
  }));
}

page(/^\/(?:buddies|buddy-library(?:\/(\d+))?)$/, async (_m, el, refresh) => {
  if (refresh) return; // preserve browser/search state; the small connection list updates separately
  if (!buddiesEnabled()) {
    el.innerHTML = '<div class="page"><div class="empty">' + icon('user',40) + '<h1>Audarr Buddies is off</h1><p>Enable it in Settings → General when you want to share with someone you trust.</p><a class="btn" href="#/settings/general">Open settings</a></div></div>'; return;
  }
  const browsing=location.hash.startsWith('#/buddy-library'),routeHash=location.hash;
  const view = el._buddyView = {selected:_m[1]?+_m[1]:'all', request:0, stopped:false, names:new Map()};
  const active = () => el.isConnected && el._buddyView === view && location.hash === routeHash;
  if(browsing) el.innerHTML='<div class="page buddy-page buddy-library-page"><header class="buddy-library-heading"><div><span class="eyebrow">SHARED COLLECTIONS</span><h1>Your friends’ music.</h1><p class="muted">See what they have. Open an artist, explore their albums, and choose what belongs in your collection.</p></div><a class="btn" href="#/buddies">'+icon('user',16)+' Manage buddies</a></header><div id="buddy-library"></div></div>';
  else el.innerHTML = '<div class="page buddy-page"><section class="buddy-hero"><div><span class="eyebrow">AUDARR BUDDIES · PRIVATE SHARING</span><h1>Good music<br><em>travels.</em></h1><p>A friend’s collection. Your next favorite.<br>Share what you choose. Copy what you love.</p><div class="btns"><button class="btn primary" id="buddy-invite">' + icon('add',16) + ' Invite a buddy</button><button class="btn" id="buddy-join">I have an invitation</button><a class="btn" href="#/buddy-library">Open Buddy Browser</a></div></div><div class="buddy-orbit" aria-hidden="true"><span>♪</span><i></i><b>↔</b><i></i><span>♫</span></div></section>' +
    '<div class="buddy-assurances"><span>' + icon('ok',16) + ' Encrypted between instances</span><span>' + icon('check',16) + ' Your sharing choices</span><span>' + icon('download',16) + ' You control every connection</span></div>' +
    '<section class="buddy-profile" id="buddy-profile"></section><div id="buddy-connections"><div class="loading">Connecting to your buddies</div></div><div id="buddy-library"></div><div id="buddy-transfers"></div></div>';
  if(!browsing){$('#buddy-invite',el).onclick = buddyAction(() => buddyPolicy(null, false));
  $('#buddy-join',el).onclick = buddyAction(() => buddyPolicy(null, true));}
  const select = async bid => {
    if(!browsing){location.hash='#/buddy-library/'+bid;return;}
    view.selected=bid;
    if(view.browser)await view.browser.select(bid);
  };
  const renamed = buddy => {
    if (!active()) return;
    view.names.set(buddy.id, buddy.name);
    (S.buddyNames||(S.buddyNames={}))[buddy.id]=buddy.name;
    if(view.browser)view.browser.rename();
    const title = $('#buddy-library-title', el);
    if (view.selected === buddy.id && title) title.textContent = 'Library shared by ' + buddy.name;
  };
  let snapshot = '';
  const tick = async () => {
    try {
      if (!active()) return;
      if (!document.hidden && !modalStack.length) {
        const state = await GET('/buddies'); if (!active() || modalStack.length) return;
        state.buddies=state.buddies.filter(b=>b.kind!=='sync'&&!b.compatibility?.capabilities?.includes('sync-client-v1'));
        const next = JSON.stringify(state);
        if (next !== snapshot) {
          snapshot = next; state.buddies.forEach(renamed);
          if(browsing){if(!view.browser)view.browser=buddyBrowser($('#buddy-library',el),view,active);
          view.browser.update(state.buddies);}
          else {buddyProfile(el,state.profile);buddyConnections(el,state,select,renamed); buddyTransfers($('#buddy-transfers',el),state.transfers);}
          if (typeof view.selected==='number' && !state.buddies.some(b => b.id===view.selected && b.status==='active')) select('all');
        }
      }
    } catch(error) { if(active()&&!snapshot)$(browsing?'#buddy-library':'#buddy-connections',el).innerHTML='<div class="notice warn">'+esc(error.message)+'</div>'; }
    finally { if(active())setTimeout(tick,3000); }
  };
  await tick();
});

function buddyBrowser(el,view,active) {
  let buddies=[],scope=view.selected||'all',term='',epoch=0,connectionKey='',cache=new Map();
  const selected=new Map();
  el.innerHTML='<section class="section buddy-browser"><div class="row" style="justify-content:space-between;gap:12px;flex-wrap:wrap"><h2 id="buddy-library-title">All buddy libraries</h2><button class="btn" id="buddy-library-refresh">'+icon('refresh',16)+' Refresh libraries</button></div><div class="buddy-browser-controls"><label>Show libraries from<select id="buddy-source" aria-label="Browse buddy libraries"><option value="all">All buddies</option></select></label><label class="grow">Filter this collection (optional)<input id="buddy-search" type="search" placeholder="All artists shown by default" aria-label="Search shared artists"></label><button class="btn" id="buddy-find">Apply filter</button></div><div id="buddy-browser-status" role="status"></div><div id="buddy-catalog"></div><div id="buddy-browser-more"></div></section>';
    const name=id=>view.names.get(id)||'Your buddy';
  const sources=()=>buddies.filter(b=>b.status==='active'&&(scope==='all'||b.id===scope));
  const controls=()=>{
    const source=$('#buddy-source',el);
    source.innerHTML='<option value="all">All buddies</option>'+buddies.filter(b=>b.status==='active').map(b=>'<option value="'+b.id+'">'+esc(name(b.id))+(b.online?'':' · Offline')+'</option>').join('');source.value=String(scope);
    $('#buddy-library-title',el).textContent=scope==='all'?'All buddy libraries':'Library shared by '+name(scope);
  };
  const draw=()=>{
    if(!active())return;
    const rows=[];const statuses=[];const more=[];
    for(const buddy of sources()){
      const data=cache.get(buddy.id);
      if(!buddy.online)statuses.push('<span class="pill">'+esc(name(buddy.id))+' · Offline</span>');
      else if(!data||data.loading)statuses.push('<span class="pill blue">'+esc(name(buddy.id))+' · Loading</span>');
      if(data?.error)statuses.push('<div class="notice warn"><b>'+esc(name(buddy.id))+'</b> — '+esc(data.error)+' <button class="btn sm" data-buddy-retry="'+buddy.id+'">Retry</button></div>');
      if(data)for(const artist of data.records)rows.push({buddy,artist});
      if(data&&data.records.length<data.total)more.push('<button class="btn" data-buddy-more="'+buddy.id+'" '+(data.loading?'disabled':'')+'>More from '+esc(name(buddy.id))+' · '+data.records.length+' of '+data.total+'</button>');
    }
    rows.sort((a,b)=>a.artist.name.localeCompare(b.artist.name)||name(a.buddy.id).localeCompare(name(b.buddy.id)));
    $('#buddy-browser-status',el).innerHTML=statuses.join('')+'<p class="muted small">'+rows.length+' shared artist result(s)'+(scope==='all'?' across '+sources().length+' buddies':'')+'. The same artist can be available from more than one buddy.</p>';
    const content=$('#buddy-catalog',el);
    content.innerHTML='<div class="buddy-selection"><span>'+selected.size+' artists selected</span><button class="btn sm" id="buddy-select-visible" '+(!rows.length?'disabled':'')+'>Select visible</button><button class="btn sm" id="buddy-clear-selection" '+(!selected.size?'disabled':'')+'>Clear selection</button><span class="grow"></span><button class="btn primary" id="buddy-copy-selection" '+(!selected.size?'disabled':'')+'>Copy selected artists…</button></div>'+(rows.length?'<div class="buddy-grid">'+rows.map(({buddy,artist})=>'<div class="buddy-select-card"><label class="buddy-select-toggle"><input type="checkbox" data-select-buddy="'+buddy.id+'" data-select-artist="'+artist.id+'" aria-label="Select '+esc(artist.name)+' from '+esc(name(buddy.id))+'" '+(selected.has(buddy.id+':'+artist.id)?'checked':'')+'> Select artist</label><button class="buddy-card" data-browse-buddy="'+buddy.id+'" data-browse-artist="'+artist.id+'">'+buddyPortrait(buddy.id,'artist',artist)+'<b>'+esc(artist.name)+'</b><span class="buddy-source-label">'+buddyAvatar(buddy)+' '+esc(name(buddy.id))+'</span><span>'+esc([artist.country,artist.disambiguation].filter(Boolean).join(' · '))+'</span></button></div>').join('')+'</div>':sources().some(b=>b.online&&(!cache.has(b.id)||cache.get(b.id).loading))?'<div class="loading">Opening shared libraries…</div>':'<div class="empty"><h3>'+(sources().some(b=>b.online)?'No shared artists found':'No buddy libraries online yet')+'</h3><p>'+(term?'Try another artist name.':'Connect a buddy and ask them to choose which artists to share.')+'</p></div>');
    const add=({buddy,artist})=>{if(selected.size<100)selected.set(buddy.id+':'+artist.id,{buddy_id:buddy.id,artist_id:artist.id,name:artist.name,source:name(buddy.id)});};
    $$('[data-select-buddy]',el).forEach(input=>input.onchange=()=>{const key=input.dataset.selectBuddy+':'+input.dataset.selectArtist;if(input.checked){if(selected.size>=100&&!selected.has(key)){input.checked=false;toast('Up to 100 artists can be copied in one selection.');return;}const row=rows.find(r=>r.buddy.id===+input.dataset.selectBuddy&&r.artist.id===+input.dataset.selectArtist);if(row)add(row);}else selected.delete(key);draw();});
    $('#buddy-select-visible',el).onclick=()=>{rows.forEach(add);if(selected.size===100)toast('Up to 100 artists can be copied in one selection.');draw();};
    $('#buddy-clear-selection',el).onclick=()=>{selected.clear();draw();};
    $('#buddy-copy-selection',el).onclick=()=>buddyCopySelection([...selected.values()],()=>{selected.clear();if(active())draw();});
    const reportButton=document.createElement('button');reportButton.className='btn sm';reportButton.textContent='Last copy report';
    reportButton.onclick=()=>{const id=typeof store==='function'?store('buddyLastCopyReport'):S.buddyLastCopyReport;if(id)buddyCopyReport(id);else toast('No artist copy report is saved in this browser yet.');};
    $('#buddy-clear-selection',el).after(reportButton);
    $('#buddy-browser-more',el).innerHTML=more.join('');
    $$('[data-browse-buddy]',el).forEach(button=>button.onclick=()=>buddyArtist(+button.dataset.browseBuddy,+button.dataset.browseArtist));
    $$('[data-buddy-more]',el).forEach(button=>button.onclick=()=>loadOne(+button.dataset.buddyMore,false,epoch));
    $$('[data-buddy-retry]',el).forEach(button=>button.onclick=()=>loadOne(+button.dataset.buddyRetry,true,epoch));
  };
  const loadOne=async(id,reset,generation)=>{
    const previous=cache.get(id);if(!reset&&previous?.loading)return;
    const page=reset?1:(previous?.page||0)+1;
    cache.set(id,{records:reset?[]:previous?.records||[],total:previous?.total||0,page,loading:true,error:''});draw();
    try{
      const data=await GET('/buddies/'+id+'/catalog?page='+page+'&search='+encodeURIComponent(term));
      if(!active()||generation!==epoch)return;
      const records=[...(reset?[]:previous?.records||[]),...data.records];
      cache.set(id,{records:[...new Map(records.map(row=>[row.id,row])).values()],total:data.total,page,loading:false,error:''});
    }catch(error){if(!active()||generation!==epoch)return;cache.set(id,{records:previous?.records||[],total:previous?.total||0,page:previous?.page||0,loading:false,error:error.message});}
    draw();
  };
  const load=async()=>{const generation=++epoch;cache=new Map();controls();draw();await Promise.allSettled(sources().filter(b=>b.online).map(b=>loadOne(b.id,true,generation)));};
  $('#buddy-source',el).onchange=()=>{scope=$('#buddy-source',el).value==='all'?'all':+$('#buddy-source',el).value;view.selected=scope;load();};
  $('#buddy-find',el).onclick=()=>{term=$('#buddy-search',el).value.trim();load();};
  $('#buddy-search',el).onkeydown=event=>{if(event.key==='Enter')$('#buddy-find',el).onclick();};
  $('#buddy-library-refresh',el).onclick=load;
  return {
    select:async id=>{scope=id;view.selected=id;await load();},
    rename:()=>{controls();draw();},
    update:rows=>{
      rows=rows.filter(row=>row.kind!=='sync'&&!row.compatibility?.capabilities?.includes('sync-client-v1'));
      for(const [key,item] of selected)if(!rows.some(row=>row.id===item.buddy_id&&row.status==='active'))selected.delete(key);
      buddies=rows;const key=JSON.stringify(rows.filter(b=>b.status==='active').map(b=>[b.id,b.online]));
      if(scope!=='all'&&!rows.some(b=>b.id===scope&&b.status==='active'))scope='all';
      controls();if(key!==connectionKey){connectionKey=key;load();}else draw();
    }
  };
}

function buddyCopySelection(artists,queued=()=>{}) {
  if(!artists.length)return;
  const m=modal('Copy '+artists.length+' selected artists', '<p>Copy available albums and songs into your library. Existing songs are skipped; nothing is monitored and no Usenet searches start.</p><div class="buddy-artist-picker">'+artists.map(artist=>'<p><b>'+esc(artist.name)+'</b> <span class="muted">'+esc(artist.source)+'</span></p>').join('')+'</div>'+buddyDestination()+'<p class="muted small">Selections continue in the background after you leave this page. Albums already queued from another selected source are skipped. Edition conflicts and unavailable buddies are reported.</p><div id="buddy-batch-error" role="status"></div>',{cls:'wide',footer:'<button class="btn" data-close>Cancel</button><button class="btn primary" id="buddy-batch-start">Copy artists to my library</button>'});
  $('#buddy-batch-start',m).onclick=async()=>{
    const button=$('#buddy-batch-start',m);button.disabled=true;
    try{
      const job=await POST('/buddies/copy-artists',{...readForm($('.body',m)),artists:artists.map(({buddy_id,artist_id})=>({buddy_id,artist_id}))});
      S.buddyLastCopyReport=job.report_id;if(typeof store==='function')store('buddyLastCopyReport',job.report_id);
      closeModal(m);queued();toast('Preparing artist copies. Follow album transfers in Activity.');
      const returnPage=location.hash;
      watchCommand(job.id,'Selected artist copies',async result=>{
        if(location.hash!==returnPage||modalStack.length)return;
        await buddyCopyReport(job.report_id);
      });
    }catch(error){if(m.isConnected){$('#buddy-batch-error',m).textContent=error.message;button.disabled=false;}}
  };
}

async function buddyCopyReport(id) {
  try{
    const details=await GET('/buddies/copy-report/'+id);
    modal('Artist copy results','<p>'+esc(details.message||('Copy preparation: '+details.state))+'</p>'+(details.artists||[]).map(artist=>'<section class="section"><h3>'+esc(artist.name||'Artist '+artist.artist_id)+'</h3><p class="muted">'+esc(artist.source||'')+'</p><p>'+artist.queued+' queued · '+artist.owned+' already owned · '+artist.already_queued+' already queued</p>'+(artist.errors||[]).map(error=>'<p class="muted">'+esc([error.album,error.message].filter(Boolean).join(' — '))+'</p>').join('')+'</section>').join(''),{cls:'wide',footer:'<button class="btn" data-close>Close</button>'});
  }catch(error){toast('Could not open copy report: '+error.message,'err');}
}

function buddyRename(buddy, saved = () => {}) {
  const m = modal('Rename buddy', '<label for="buddy-name">Buddy name</label><input id="buddy-name" type="text" maxlength="100" required value="' + esc(buddy.name) + '" placeholder="e.g. Sam’s music server">' +
    '<p class="muted small">This name is private to your instance. Renaming keeps the same connection, sharing choices and transfers.</p><div id="buddy-name-message" role="status"></div>',
    {footer:'<button class="btn" data-close>Cancel</button><button class="btn primary" id="buddy-name-save">Save name</button>'});
  const input = $('#buddy-name', m), button = $('#buddy-name-save', m);
  button.onclick = async () => {
    const name = input.value.trim();
    if (!name || name.length > 100) { $('#buddy-name-message', m).textContent = 'Enter a buddy name between 1 and 100 characters.'; input.focus(); return; }
    button.disabled = true;
    try {
      const result = await PUT('/buddies/' + buddy.id + '/name', {name});
      if (!m.isConnected) return;
      closeModal(m); saved(result); toast('Buddy renamed');
    } catch (error) { if (m.isConnected) $('#buddy-name-message', m).textContent = error.message; }
    finally { if (m.isConnected) button.disabled = false; }
  };
  input.onkeydown = e => { if (e.key === 'Enter' && !button.disabled) button.onclick(); };
}

function buddyTransfers(el, rows) {
  if (!rows.length) {el.innerHTML='';return;}
  el.innerHTML='<h2>Recent copies</h2><div class="section">'+rows.map(r=>'<div class="buddy-transfer"><div class="grow"><b>'+esc(r.title||'Selected songs')+'</b><p class="small muted">'+esc(r.message||r.status)+'</p>'+(['downloading','waiting'].includes(r.status)?'<div class="bar blue"><i style="width:'+Math.min(100,r.total?100*r.done/r.total:0)+'%"></i></div><span class="small muted">'+size(r.done)+' / '+size(r.total)+'</span>':'')+'</div><span class="pill '+(r.status==='completed'?'ok':'')+'">'+esc(r.status)+'</span>'+(['waiting','blocked','failed'].includes(r.status)?'<button class="btn sm" data-buddy-resume="'+r.id+'">Resume</button>':'')+(['queued','downloading','waiting','blocked'].includes(r.status)?'<button class="iconbtn" data-buddy-cancel="'+r.id+'" title="Cancel transfer">'+icon('x')+'</button>':'')+'</div>').join('')+'</div>';
  $$('[data-buddy-resume]',el).forEach(b=>b.onclick=buddyAction(async()=>{await POST('/buddies/transfers/'+b.dataset.buddyResume+'/retry');toast('Copy queued to resume');}));
  $$('[data-buddy-cancel]',el).forEach(b=>b.onclick=buddyAction(async()=>{await DEL('/buddies/transfers/'+b.dataset.buddyCancel);toast('Copy cancelled');}));
}

async function buddyPolicy(buddy, joining) {
  const page=$('#main');
  const artists = await GET('/artist');
  if(!page.isConnected)return;
  const mode=buddy?(buddy.share_all?'all':buddy.artist_ids.length?'artists':'none'):'none';
  const m=modal(buddy?'Sharing with '+esc(buddy.name):joining?'Connect with a buddy':'Invite a buddy',
    (!buddy?'<label for="buddy-name">Buddy name</label><input id="buddy-name" type="text" maxlength="100" required placeholder="e.g. Sam’s music server"><p class="muted small">Choose a name you’ll recognize. Only you see this name.</p>':'')+
    (joining?'<label for="buddy-invite-code">Invitation code</label><textarea id="buddy-invite-code" rows="4" placeholder="Paste your buddy’s invitation code"></textarea>':'')+
    '<p class="eyebrow">WHAT YOU SHARE</p><p>Choose what <b>this buddy</b> can browse and copy. You can change this any time.</p><label for="buddy-scope">Share with this buddy</label><select id="buddy-scope"><option value="none" '+(mode==='none'?'selected':'')+'>Nothing yet</option><option value="artists" '+(mode==='artists'?'selected':'')+'>Selected artists</option><option value="all" '+(mode==='all'?'selected':'')+'>My entire library</option></select>'+
    '<div id="buddy-artist-picker"><input id="buddy-policy-filter" type="search" placeholder="Filter artists…" aria-label="Filter artists to share"><div class="buddy-artist-picker">'+artists.map(a=>'<label class="chk" data-buddy-name="'+esc(a.name.toLowerCase())+'"><input type="checkbox" data-buddy-share="'+a.id+'" '+(buddy&&buddy.artist_ids.includes(a.id)?'checked':'')+'> '+esc(a.name)+'</label>').join('')+'</div></div>'+
    '<p class="muted small">Sharing includes the selected artists’ album details, songs and cached artwork. New music by shared artists becomes visible too. Your buddy chooses what to copy or explicitly enables BuddySync.</p>' + (buddy&&buddy.status==='active'?'<section class="buddy-sync-sharing"><div><p class="eyebrow">WHAT YOU RECEIVE</p><h3>BuddySync</h3><p class="muted small">Automatically copy new music from this buddy. Your existing music stays yours.</p></div><button class="btn" id="buddy-configure-sync">'+(buddy.sync?.enabled?'Manage BuddySync':'Set up BuddySync')+'</button></section>':'') + '<div id="buddy-policy-message" role="status"></div>',
    {cls:'wide',footer:'<button class="btn" data-close>Cancel</button><button class="btn primary" id="buddy-policy-save">'+(buddy?'Save sharing':joining?'Connect to buddy':'Create invitation')+'</button>'});
  const scope=$('#buddy-scope',m),picker=$('#buddy-artist-picker',m);
  scope.onchange=()=>picker.style.display=scope.value==='artists'?'':'none';scope.onchange();
  if(buddy&&buddy.status==='active')$('#buddy-configure-sync',m).onclick=()=>{const draft={...buddy,share_all:scope.value==='all',artist_ids:scope.value==='artists'?$$('[data-buddy-share]:checked',m).map(x=>+x.dataset.buddyShare):[]};return buddySyncSettings(buddy,m,()=>buddyPolicy(draft,false));};
  $('#buddy-policy-filter',m).oninput=e=>$$('[data-buddy-name]',picker).forEach(label=>label.style.display=label.dataset.buddyName.includes(e.target.value.toLowerCase())?'':'none');
  $('#buddy-policy-save',m).onclick=async e=>{
    const button=e.currentTarget;button.disabled=true;
    try {
      const body={share_all:scope.value==='all',artist_ids:scope.value==='artists'?$$('[data-buddy-share]:checked',m).map(x=>+x.dataset.buddyShare):[]};
      if(!buddy){body.name=$('#buddy-name',m).value.trim();if(!body.name||body.name.length>100)throw Error('Enter a buddy name between 1 and 100 characters.');}
      if(scope.value==='artists'&&!body.artist_ids.length)throw Error('Choose at least one artist, or select Nothing yet.');
      const result=buddy?await PUT('/buddies/'+buddy.id,body):await POST(joining?'/buddies/join':'/buddies/invite',Object.assign(body,joining?{code:$('#buddy-invite-code',m).value.trim()}:{}));
      if(!m.isConnected)return;
      if(result.code) {
        advanceModal(m,()=>{
          const invite=modal('Your buddy invitation','<p>Send this code privately to your buddy. It expires in 24 hours. After they enter it, return here to review and approve the connection.</p><textarea id="buddy-code" readonly rows="5" aria-label="Buddy invitation code">'+esc(result.code)+'</textarea><p class="muted small">Your buddy must run a version of Audarr that includes Buddies and enable it in Settings.</p>',{cls:'wide',footer:'<button class="btn primary" id="buddy-copy">Copy invitation</button><button class="btn" data-close>Done</button>'});
          $('#buddy-copy',invite).onclick=async()=>{try{await navigator.clipboard.writeText(result.code);toast('Invitation copied');}catch{const field=$('#buddy-code',invite);field.focus();field.select();toast('Select and copy the invitation code','info');}};
          return invite;
        });
      } else {closeModal(m);toast(buddy?'Sharing updated':'Waiting for your buddy to approve. Compare the connection fingerprints together.');}
    }catch(error){if(m.isConnected)$('#buddy-policy-message',m).innerHTML='<div class="notice err">'+esc(error.message)+'</div>';}
    finally{if(m.isConnected)button.disabled=false;}
  };
}

async function buddyArtist(bid, aid) {
  if(location.hash.startsWith('#/buddy-library')){location.hash='#/buddy-library/'+bid+'/artist/'+aid;return;}
  const m=modal('Shared by '+esc(S.buddyNames?.[bid]||'your buddy'),'<div class="loading">Opening albums</div>',{cls:'xwide'});
  try {
    const data=await GET('/buddies/'+bid+'/artist/'+aid);if(!m.isConnected)return;
    $('.body',m).innerHTML='<div class="row"><div class="grow"><h2>'+esc(data.artist.name)+'</h2><p class="muted">'+data.albums.length+' shared albums · Copy an album or choose individual songs.</p></div><button class="btn primary" id="buddy-copy-artist">Copy artist…</button></div><div class="buddy-grid buddy-albums">'+data.albums.map(al=>'<button class="buddy-card" data-buddy-album="'+al.id+'">'+buddyPortrait(bid,'album',al)+'<b>'+esc(al.title)+'</b><span>'+esc((al.release_date||'').slice(0,4))+' · '+al.available+'/'+al.track_count+' songs available</span></button>').join('')+'</div>';
    $$('[data-buddy-album]',m).forEach(b=>b.onclick=()=>buddyAlbum(bid,+b.dataset.buddyAlbum,m));
    $('#buddy-copy-artist',m).onclick=()=>buddyCopyArtist(bid,data,m);
  }catch(error){if(m.isConnected)$('.body',m).innerHTML='<div class="notice warn">'+esc(error.message)+'</div>';}
}

page(/^\/buddy-library\/(\d+)\/artist\/(\d+)$/, async (match,el,refresh)=>{
  if(refresh)return;
  if(!buddiesEnabled()){el.innerHTML='<div class="page empty"><h1>Audarr Buddies is off</h1><a class="btn" href="#/settings/general">Open settings</a></div>';return;}
  const bid=+match[1],aid=+match[2],route=location.hash;
  const active=()=>el.isConnected&&location.hash===route;
  el.innerHTML='<div class="page buddy-page buddy-library-page"><a class="btn" href="#/buddy-library/'+bid+'">← Back to shared library</a><div id="buddy-artist-page" class="loading">Opening albums…</div></div>';
  try{
    const [data,state]=await Promise.all([GET('/buddies/'+bid+'/artist/'+aid),GET('/buddies')]);if(!active())return;
    const buddy=state.buddies.find(row=>row.id===bid);const source=buddy?.name||'Your buddy';
    (S.buddyNames||(S.buddyNames={}))[bid]=source;
    const box=$('#buddy-artist-page',el);box.className='';
    box.innerHTML='<header class="buddy-artist-heading">'+buddyPortrait(bid,'artist',data.artist)+'<div><p class="eyebrow">SHARED BY '+esc(source)+'</p><h1>'+esc(data.artist.name)+'</h1><p class="muted">'+data.albums.length+' albums · '+data.albums.reduce((n,album)=>n+album.available,0)+' available songs</p><div class="btns"><button class="btn primary" id="buddy-copy-artist">Choose albums to copy…</button><a class="btn" href="#/buddy-library">All buddy libraries</a></div></div></header><h2>Albums</h2><div class="buddy-grid buddy-albums">'+data.albums.map(album=>'<button class="buddy-card" data-buddy-album="'+album.id+'">'+buddyPortrait(bid,'album',album)+'<b>'+esc(album.title)+'</b><span>'+esc((album.release_date||'').slice(0,4))+' · '+album.available+'/'+album.track_count+' songs</span></button>').join('')+'</div>';
    $$('[data-buddy-album]',box).forEach(button=>button.onclick=()=>buddyAlbum(bid,+button.dataset.buddyAlbum));
    $('#buddy-copy-artist',box).onclick=()=>buddyCopyArtist(bid,data);
  }catch(error){if(active())$('#buddy-artist-page',el).innerHTML='<div class="notice warn">'+esc(error.message)+'</div>';}
});

function buddyDestination() {
  return '<div class="section"><h3>Save to your library</h3>'+formHtml([
    {k:'root_folder_id',label:'Root folder',type:'select',options:(S.roots||[]).map(r=>[r.id,r.path]),def:S.roots&&S.roots[0]&&S.roots[0].id},
    {k:'quality_profile_id',label:'Quality profile',type:'select',options:(S.profiles||[]).map(r=>[r.id,r.name]),def:S.profiles&&S.profiles[0]&&S.profiles[0].id},
    {k:'metadata_profile_id',label:'Metadata profile',type:'select',options:(S.mprofiles||[]).map(r=>[r.id,r.name]),def:S.mprofiles&&S.mprofiles[0]&&S.mprofiles[0].id}
  ])+'<label class="chk buddy-upgrade-option"><input type="checkbox" name="upgrades"> Include better-quality copies of songs I own</label><p class="muted small">Off by default. Upgrades must match your tracklist, improve the known quality, and be allowed by the artist’s quality profile. Existing artists keep their settings; new artists are not monitored.</p></div>';
}

async function buddySearchCopy(item) {
  if(!buddiesEnabled()||!libraryFeature('buddies'))throw Error('Enable Buddies in your current mode first.');
  (S.buddyNames||(S.buddyNames={}))[item.buddy_id]=item.buddy_name;
  if(item.kind==='buddy-artist'){
    const data=await GET('/buddies/'+item.buddy_id+'/artist/'+item.id);buddyCopyArtist(item.buddy_id,data);
  }else await buddyAlbum(item.buddy_id,item.kind==='buddy-song'?item.album_id:item.id,undefined,{track:item.kind==='buddy-song'?item.id:null});
}

async function buddyAlbum(bid, aid, previous, options={}) {
  const m=advanceModal(previous,()=>modal('Choose songs to copy','<div class="loading">Checking your library</div>',{cls:'xwide',footer:'<button class="btn" id="buddy-album-back">Back to artist</button><button class="btn primary" id="buddy-copy-songs" disabled>Copy selected songs</button>'}));
  let data;
  $('#buddy-album-back',m).onclick=()=>{if(data)advanceModal(m,()=>buddyArtist(bid,data.artist_id));else closeModal(m);};
  try {
    data=await GET('/buddies/'+bid+'/album/'+aid);if(!m.isConnected)return;
    $('.body',m).innerHTML='<p class="eyebrow">Shared by '+esc(S.buddyNames?.[bid]||'your buddy')+'</p><h2>'+esc(data.title)+'</h2><p class="muted">'+esc(data.artist.name)+' · '+esc(data.release_date||'')+'</p><div class="buddy-copy-summary"><span><strong>'+((data.copy_summary?.owned||0)+(data.copy_summary?.upgrade||0))+'</strong>already owned</span><span><strong>'+(data.copy_summary?.missing||0)+'</strong>missing songs</span><span><strong>'+(data.copy_summary?.upgrade||0)+'</strong>quality upgrades available</span></div><label class="chk"><input type="checkbox" id="buddy-all-songs" checked> Select all available songs you do not own</label><div class="buddy-song-list">'+data.tracks.map(t=>'<label class="buddy-song"><input type="checkbox" data-buddy-song="'+t.id+'" '+(!t.available||t.owned||t.edition_mismatch?'disabled':'checked')+'><span class="dim">'+t.medium+'–'+t.number+'</span><b>'+esc(t.title)+'</b><span class="muted small">'+(t.upgrade_available?'You: '+esc(qualityLabel(t.local_quality))+' → Buddy: '+esc(qualityLabel(t.quality)):t.owned?'Already in your library':t.edition_mismatch?'Different edition':t.available?esc(qualityLabel(t.quality))+' · '+size(t.size):'Not shared')+'</span></label>').join('')+'</div>'+buddyDestination()+'<div id="buddy-copy-message" role="status"></div>';
    if(options.track){$$('[data-buddy-song]',m).forEach(input=>{input.checked=!input.disabled&&+input.dataset.buddySong===options.track;});$('#buddy-all-songs',m).checked=false;}
    const button=$('#buddy-copy-songs',m),update=()=>{const picks=$$('[data-buddy-song]:checked',m),count=picks.length,total=picks.reduce((sum,pick)=>sum+Number((data.tracks.find(t=>t.id===+pick.dataset.buddySong)||{}).size||0),0);button.disabled=!count;button.textContent='Copy '+count+' song'+(count===1?'':'s')+' · '+size(total);};
    $$('[data-buddy-song]',m).forEach(i=>i.onchange=update);
    $('input[name=upgrades]',m).onchange=e=>{const upgrades=e.target.checked;$$('[data-buddy-song]',m).forEach(input=>{const track=data.tracks.find(t=>t.id===+input.dataset.buddySong);input.disabled=!track.available||track.edition_mismatch||(track.owned&&!(upgrades&&track.upgrade_available));input.checked=!input.disabled;});update();};
    $('#buddy-all-songs',m).onchange=e=>{$$('[data-buddy-song]:not(:disabled)',m).forEach(i=>i.checked=e.target.checked);update();};update();
    button.onclick=async()=>{
      button.disabled=true;
      try {
        const body=Object.assign(readForm($('.body',m)),{album_id:aid,track_ids:$$('[data-buddy-song]:checked',m).map(i=>+i.dataset.buddySong)});
        await POST('/buddies/'+bid+'/transfer',body);if(!m.isConnected)return;closeModal(m);toast('Selected songs queued. Follow their progress in Activity.');
      }catch(error){if(m.isConnected){$('#buddy-copy-message',m).innerHTML='<div class="notice err">'+esc(error.message)+'</div>';update();}}
    };
  }catch(error){if(m.isConnected)$('.body',m).innerHTML='<div class="notice warn">'+esc(error.message)+'</div>';}
}
function qualityLabel(q){return (q||'Audio').replace(/-/g,' ').toUpperCase();}

function buddyCopyArtist(bid,data,previous) {
  const sent=new Set();let queued=0;
  const m=advanceModal(previous,()=>modal('Copy from '+esc(S.buddyNames?.[bid]||'your buddy')+' · '+esc(data.artist.name),'<p>Choose albums to copy. Audarr copies available songs you do not already own; it does not monitor this artist or start indexer searches.</p><div class="buddy-artist-picker">'+data.albums.map(al=>'<label class="chk"><input type="checkbox" data-buddy-copy-album="'+al.id+'" checked> '+esc(al.title)+' <span class="muted small">'+al.available+' songs</span></label>').join('')+'</div>'+buddyDestination()+'<div id="buddy-artist-message" role="status"></div>',{cls:'wide',footer:'<button class="btn" data-close>Cancel</button><button class="btn primary" id="buddy-copy-albums">Copy selected albums</button>'}));
  $('#buddy-copy-albums',m).onclick=async e=>{
    const button=e.currentTarget;button.disabled=true;const settings=readForm($('.body',m));
    try{
      const picks=$$('[data-buddy-copy-album]:checked:not(:disabled)',m);
      if(!picks.length)throw Error('Choose at least one album.');
      for(const pick of picks){
        if(!m.isConnected)return;const id=+pick.dataset.buddyCopyAlbum;
        $('#buddy-artist-message',m).textContent='Checking '+(sent.size+1)+' of '+data.albums.length+' albums…';
        const album=await GET('/buddies/'+bid+'/album/'+id);if(!m.isConnected)return;
        const tracks=album.tracks.filter(t=>t.available&&(!t.owned||(settings.upgrades&&t.upgrade_available))&&!t.edition_mismatch).map(t=>t.id);
        if(album.tracks.some(t=>t.available&&!t.owned&&t.edition_mismatch))throw Error('This album uses a different edition. Match its edition in your library before copying it.');
        if(tracks.length){await POST('/buddies/'+bid+'/transfer',Object.assign({},settings,{album_id:id,track_ids:tracks}));queued++;}
        sent.add(id);if(!m.isConnected)return;pick.checked=false;pick.disabled=true;
      }
      closeModal(m);toast(queued?'Artist copies queued. Existing songs were skipped. Follow progress in Activity.':'No new songs to copy. The selected songs are already in your library.');
    }catch(error){if(m.isConnected){$('#buddy-artist-message',m).innerHTML='<div class="notice err">'+esc(error.message)+'</div>';button.disabled=false;}}
  };
}

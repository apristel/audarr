/* Artist discovery stays browse-only until the user explicitly adds an artist. */
function discoverPortrait(artist, cls) {
  return '<div class="discover-portrait ' + (cls || '') + '"><span aria-hidden="true">' + initials(artist.name) + '</span><img src="' + B + '/api/v1/mediacover/lookup?name=' + encodeURIComponent(artist.name) + '" alt="" loading="lazy" onerror="this.remove()"></div>';
}

page(/^\/discover$/, async (_m, el) => {
  el.innerHTML='<div class="page discover-page"><nav class="discover-modes" aria-label="Discover views"><a href="#/discover" class="on">Find artists</a><a href="#/discover/mixtapes">Mixtape Maker</a></nav><p class="muted">Finding your next discovery…</p></div>';
  const view = {}; el._discoverView = view;
  const active = () => el.isConnected && el._discoverView === view && location.hash === '#/discover';
  let data, tab = 'all', timer, signature = '', request = 0;
  const all = () => [...data.similar, ...data.playlist, ...data.adventurous];
  const load = async (fresh) => {
    if (!active()) return;
    const seq = ++request;
    clearTimeout(timer);
    try {
      const next = fresh ? await POST('/discover/refresh') : await GET('/discover');
      if (!active() || seq !== request) return;
      data = next;
      const key = JSON.stringify(data);
      if (key !== signature && !modalStack.length) { signature = key; render(); }
    } catch (error) {
      if (!active() || seq !== request) return;
      if (!data) el.innerHTML = '<div class="page"><h1>Discover</h1><a class="btn" href="#/discover/mixtapes">Open Mixtape Maker</a><div class="notice err">' + esc(error.message) + '</div><button class="btn" id="discover-retry">Try again</button></div>';
      if (!data) $('#discover-retry', el).onclick = () => load();
      else if (fresh) toast(error.message, 'err');
    } finally {
      if (active() && seq === request) {
        const refreshButton=$('#discover-refresh',el);if(refreshButton)refreshButton.disabled=!!(data&&data.refreshing);
        if(data&&data.refreshing || modalStack.length) timer = setTimeout(() => { if (!document.hidden) return load(); else timer = setTimeout(() => load(), 4000); }, 2500);
      }
    }
  };
  const add = card => discoverResolve(card, artist => {
    if (artist.in_library) { toast(artist.name + ' is already in your library'); load(); return; }
    addArtistModal(artist, {done:() => { S.artists = null; load(); }});
  });
  const renderCards = rows => '<div class="discover-grid">' + rows.map((a, i) => '<article class="discover-card" style="--card-delay:' + Math.min(i,7) * 35 + 'ms">' +
    '<button class="discover-hide iconbtn" data-discover-hide="' + a.key + '" aria-label="Not interested in ' + esc(a.name) + '" title="Not interested">' + icon('x',16) + '</button>' +
    '<button class="discover-art" data-discover-explore="' + a.key + '" aria-label="Explore ' + esc(a.name) + '">' + discoverPortrait(a) + '<span class="discover-art-hint">Explore artist ' + icon('link',15) + '</span></button>' +
    '<div class="discover-card-copy"><p class="discover-reason">' + esc(a.reason) + '</p><h3>' + esc(a.name) + '</h3>' +
    (a.seeds && a.seeds.length > 1 ? '<p class="muted small">Also connected to ' + esc(a.seeds.slice(1).join(', ')) + '</p>' : '') +
    '<div class="discover-card-actions"><button class="btn sm" data-discover-explore="' + a.key + '">Explore</button><button class="btn sm primary" data-discover-add="' + a.key + '">' + icon('add',14) + ' Add artist</button></div></div></article>').join('') + '</div>';
  const section = (kind, number, title, description, rows) => (tab === 'all' || tab === kind) && rows.length ?
    '<section class="discover-section"><div class="discover-section-heading"><span class="discover-number">' + number + '</span><div><h2>' + title + '</h2><p>' + description + '</p></div>' + (tab === 'all' && rows.length > 5 ? '<button class="btn sm ghost" style="margin-left:auto" data-discover-tab="' + kind + '">View all ' + rows.length + '</button>' : '<span class="discover-section-count">' + rows.length + ' artists</span>') + '</div>' + renderCards(tab === 'all' ? rows.slice(0,5) : rows) + '</section>' : '';
  const render = () => {
    const count = all().length;
    el.innerHTML = '<div class="page discover-page"><nav class="discover-modes" aria-label="Discover views"><a href="#/discover" class="on">Find artists</a><a href="#/discover/mixtapes">Mixtape Maker</a></nav><header class="discover-page-head"><div class="discover-wordmark">' + icon('discover',20) + ' DISCOVER</div><button class="btn sm ghost" id="discover-hidden">Hidden artists' + (data.hidden.length ? ' (' + data.hidden.length + ')' : '') + '</button></header>' +
      '<section class="discover-hero"><div class="discover-hero-copy"><span class="discover-eyebrow">YOUR MUSIC. NEW CONNECTIONS.</span><h1>Meet your<br><em>next favorite.</em></h1><p>Artists connected to the music you already love.<br>A few familiar sounds. A few new directions.</p><div class="discover-hero-actions"><button class="btn primary" id="discover-tune">' + icon('discover',17) + ' Shape your mix</button><button class="btn" id="discover-refresh" ' + (data.refreshing ? 'disabled' : '') + '>' + icon('refresh',16) + (data.refreshing ? ' Finding artists…' : ' Fresh mix') + '</button></div>' +
      '<div class="discover-basis">' + (data.library_count ? 'Inspired by ' + data.library_count + ' artists in your library' : data.custom_seeds.length ? 'Inspired by the artists you picked' : 'Start with an artist you love. No library required.') + (data.playlist_count ? ' + your saved playlists' : '') + '</div></div>' +
      '<div class="discover-hero-art" aria-hidden="true"><div class="discover-orbit"></div><div class="discover-record"><span>audarr<span>ON REPEAT / UP NEXT</span></span></div>' + data.seeds.slice(0,3).map((a,i) => discoverPortrait(a,'discover-seed discover-seed-' + i)).join('') + '<span class="discover-stamp">A GOOD PLACE<br>TO GET LOST.</span></div></section>' +
      '<div class="discover-filterbar"><div class="discover-filters" aria-label="Discovery sections">' + [['all','For you'],['similar','Because you like…'],['playlist','From your playlists'],['adventurous','Something different']].map(([key,label]) => '<button class="' + (tab === key ? 'on' : '') + '" data-discover-tab="' + key + '" aria-pressed="' + (tab === key) + '">' + label + '</button>').join('') + '</div><span class="muted small">' + (data.refreshing ? '<span class="discover-live"></span> Building your mix' : count + ' artists to explore') + '</span></div>' +
      (data.errors ? '<div class="notice warn">Some recommendations are temporarily unavailable. Your saved suggestions and playlists are still here.</div>' : '') +
      section('similar','01','Because you like…','New connections, rooted in your collection.',data.similar) +
      section('playlist','02','From your playlists','Already in your favorites. Not in your Audarr library yet.',data.playlist) +
      ((!data.playlist.length && (tab === 'all' || tab === 'playlist')) ? '<section class="discover-playlist-invite"><div class="discover-invite-mark">' + icon('heart',27) + '</div><div><h2>' + (data.playlist_count ? 'No new playlist artists right now.' : 'Let your playlists join the mix.') + '</h2><p>' + (data.playlist_count ? 'Artists already in your library and suggestions you’ve hidden are left out. Browse or refresh your saved playlists in YouTube Music.' : 'Connect YouTube Music or import a library file to find artists from your likes and playlists. It’s optional—Discover also works from your library.') + '</p></div><a class="btn" href="#/youtube">' + (data.playlist_count || data.connected ? 'Open YouTube Music' : 'Connect or import') + ' ' + icon('link',15) + '</a></section>' : '') +
      section('adventurous','03','Something different','Follow a connection a little further.',data.adventurous) +
      (data.refreshing && !(tab === 'playlist') && !(tab === 'similar' && data.similar.length) && !(tab === 'adventurous' && data.adventurous.length) && !count ? '<div class="discover-loading" role="status"><div class="discover-live"></div><h2>Connecting the dots.</h2><p>Finding artists from your music. Suggestions appear as they arrive.</p><div class="discover-skeletons">' + '<div></div>'.repeat(4) + '</div></div>' : '') +
      (!data.refreshing && (tab === 'all' ? !count : tab === 'similar' ? !data.similar.length : tab === 'adventurous' ? !data.adventurous.length : false) ? '<div class="discover-empty"><div class="discover-empty-icon">' + icon('discover',36) + '</div><h2>' + (data.hidden.length ? 'Make room for a new direction.' : 'A great mix starts with you.') + '</h2><p>Choose an artist with Shape your mix, or add artists to your library. We’ll find the connections.</p><button class="btn" id="discover-empty-tune">Choose an artist</button></div>' : '') +
      '<footer class="discover-credit"><span>Discovery never starts a download.</span><span>Similar artists by <a href="https://listenbrainz.org" target="_blank" rel="noopener">ListenBrainz</a> · Metadata by <a href="https://musicbrainz.org" target="_blank" rel="noopener">MusicBrainz</a></span></footer></div>';
    $$('[data-discover-tab]',el).forEach(b=>b.onclick=()=>{tab=b.dataset.discoverTab;render();});
    $$('[data-discover-explore]',el).forEach(b=>b.onclick=()=>discoverResolve(all().find(a=>a.key===b.dataset.discoverExplore), a=>discoverExplore(a,add)));
    $$('[data-discover-add]',el).forEach(b=>b.onclick=()=>add(all().find(a=>a.key===b.dataset.discoverAdd)));
    $$('[data-discover-hide]',el).forEach(b=>b.onclick=async()=>{
      const artist=all().find(a=>a.key===b.dataset.discoverHide);b.disabled=true;
      try {await POST('/discover/dismiss',{key:artist.key,name:artist.name});await load();}
      catch(error){toast(error.message,'err');b.disabled=false;}
    });
    $('#discover-refresh',el).onclick=async()=>{ $('#discover-refresh',el).disabled=true;await load(true); };
    $('#discover-tune',el).onclick=()=>discoverTune(data,load);
    if($('#discover-empty-tune',el)) $('#discover-empty-tune',el).onclick=()=>discoverTune(data,load);
    $('#discover-hidden',el).onclick=()=>discoverHidden(data,load);
  };
  await load();
});

function discoverResolve(card, done) {
  if (card.mbid) { done(card); return; }
  const m=modal(card.name ? 'Find ' + esc(card.name) : 'Choose an artist','<p class="muted">Choose the right artist before continuing.</p><div class="row"><input type="search" id="discover-name" aria-label="Artist name"><button class="btn" id="discover-find">Search</button></div><div id="discover-results"></div>',{cls:'wide'});
  $('#discover-name',m).value=card.name;
  let request=0;
  const search=async()=>{
    const term=$('#discover-name',m).value.trim();if(!term)return;
    const seq=++request;$('#discover-results',m).innerHTML='<div class="loading">Finding artists…</div>';
    try {
      const rows=await GET('/artist/lookup?term='+encodeURIComponent(term));if(!m.isConnected||seq!==request)return;
      $('#discover-results',m).innerHTML=rows.map((a,i)=>'<div class="discover-result">'+discoverPortrait(a)+'<div><h3>'+esc(a.name)+'</h3><p class="muted small">'+esc([a.disambiguation,a.type,a.country].filter(Boolean).join(' · '))+'</p></div><button class="btn" data-discover-choose="'+i+'">Choose artist</button></div>').join('')||'<p class="muted">No artists found. Try a different name.</p>';
      $$('[data-discover-choose]',m).forEach(b=>b.onclick=()=>{const a=rows[+b.dataset.discoverChoose];closeModal(m);done(Object.assign({},card,a));});
    }catch(error){if(m.isConnected&&seq===request)$('#discover-results',m).innerHTML='<p class="notice err">'+esc(error.message)+'</p>';}
  };
  $('#discover-find',m).onclick=search;$('#discover-name',m).onkeydown=e=>{if(e.key==='Enter')search();};search();
}

function discoverExplore(card, add) {
  const m=modal('Explore artist','<div class="loading">Getting to know '+esc(card.name)+'…</div>',{cls:'wide',footer:'<button class="btn" data-close>Back to Discover</button><button class="btn primary" id="discover-detail-add">'+icon('add',16)+' Add artist</button>'});
  $('#discover-detail-add',m).onclick=()=>{closeModal(m);add(card);};
  const load=async()=>{
    try{
      const a=await GET('/discover/artist/'+encodeURIComponent(card.mbid));if(!m.isConnected)return;
      $('.modal > .body',m).innerHTML='<div class="discover-detail-hero">'+discoverPortrait(a)+'<div><p class="discover-eyebrow">'+esc(card.reason||'YOUR NEXT DISCOVERY')+'</p><h2>'+esc(a.name)+'</h2><p class="muted">'+esc([a.disambiguation,a.type,a.country].filter(Boolean).join(' · '))+'</p><a href="https://musicbrainz.org/artist/'+esc(a.mbid)+'" target="_blank" rel="noopener">View on MusicBrainz '+icon('link',13)+'</a></div></div><h3>Albums to explore</h3><div class="discover-album-list">'+a.albums.map(r=>'<div>'+icon('disc',23)+'<span>'+esc(r.title)+'</span><span class="muted small">'+esc(year(r.date))+'</span></div>').join('')+'</div>'+(!a.albums.length?'<p class="muted">No albums listed yet. You can still add this artist with a broader metadata profile.</p>':'')+'<p class="muted small" style="margin-top:20px">Adding opens your album and song choices before any download begins.</p>';
      $('#discover-detail-add',m).onclick=()=>{closeModal(m);add(Object.assign({},card,a));};
    }catch(error){if(m.isConnected){$('.modal > .body',m).innerHTML='<div class="notice err">'+esc(error.message)+'</div><button class="btn" id="discover-detail-retry">Try again</button>';$('#discover-detail-retry',m).onclick=load;}}
  };load();
}

function discoverTune(data, reload) {
  const m=modal('Shape your mix','<p>Pick an artist to guide your recommendations. This doesn’t add them to your library or download anything.</p><div id="discover-your-seeds">'+data.custom_seeds.map((a,i)=>'<div class="discover-result"><b>'+esc(a.name)+'</b><button class="btn sm" data-discover-unseed="'+i+'">Remove</button></div>').join('')+'</div><button class="btn primary" id="discover-pick-seed">'+icon('add',16)+' Choose an artist</button>',{cls:'wide'});
  $$('[data-discover-unseed]',m).forEach(b=>b.onclick=async()=>{
    b.disabled=true;try{await POST('/discover/seed',Object.assign({},data.custom_seeds[+b.dataset.discoverUnseed],{remove:true}));closeModal(m);await reload();}catch(e){toast(e.message,'err');b.disabled=false;}
  });
  $('#discover-pick-seed',m).onclick=()=>{closeModal(m);discoverResolve({name:'',reason:'Picked by you'},async a=>{
    try{await POST('/discover/seed',{mbid:a.mbid,name:a.name});await reload(true);toast('Your mix is now inspired by '+a.name);}
    catch(e){toast(e.message,'err');}
  });};
}

function discoverHidden(data, reload) {
  const m=modal('Hidden artists','<p class="muted">Bring an artist back into your recommendations whenever you like.</p>'+data.hidden.map((a,i)=>'<div class="discover-result"><b>'+esc(a.name)+'</b><button class="btn sm" data-discover-restore="'+i+'">Restore</button></div>').join('')+(!data.hidden.length?'<p>No hidden artists yet. Use the × on a suggestion to hide it.</p>':''),{cls:'wide'});
  $$('[data-discover-restore]',m).forEach(b=>b.onclick=async()=>{
    b.disabled=true;try{await POST('/discover/dismiss',Object.assign({},data.hidden[+b.dataset.discoverRestore],{hidden:false}));b.textContent='Restored';await reload();}catch(e){toast(e.message,'err');b.disabled=false;}
  });
}

'use strict';
function mixtapeChooseSongs(options,tracks,filters){
  return new Promise(resolve=>{
    const selected=new Map(tracks.map(t=>[t.id,t]));let sequence=0,offset=0,rows=[],total=0,selectedOnly=false,timer,genreTimer;
    const m=modal('Choose your songs','<div class="mix-picker-filters"><label>Search songs, albums or artists<input id="pick-query" type="search" maxlength="100" placeholder="Find something for your tape"></label><label>Artist<select id="pick-artist"><option value="">All artists</option>'+options.artists.map(a=>'<option value="'+a.id+'">'+esc(a.name)+'</option>').join('')+'</select></label><label>Album<select id="pick-album"></select></label><label>Genre<select id="pick-genre"><option value="">All genres</option></select></label></div><p id="genre-progress" class="small muted" role="status"></p><button class="btn sm" id="genre-rescan">Refresh genres</button><div class="row"><button class="btn sm" id="pick-selected">Show selected</button><button class="btn sm" id="pick-page">Select this page</button><button class="btn sm" id="pick-clear">Clear selection</button></div><p id="pick-status" role="status" class="small muted"></p><div id="pick-rows" class="mix-picker-rows"></div><div class="row"><button class="btn sm" id="pick-prev">Previous</button><span id="pick-page-info" class="small muted"></span><button class="btn sm" id="pick-next">Next</button></div>',{cls:'wide',canClose:()=>!m._busy,onClose:()=>{sequence++;clearTimeout(timer);clearTimeout(genreTimer);resolve(null);},footer:'<span id="pick-total" class="grow small"></span><button class="btn" data-close>Cancel</button><button class="btn primary" id="pick-use" disabled>Use selected songs</button>'});
    const get=s=>$(s,m),status=get('#pick-status'),use=get('#pick-use');
    function summary(){
      const songs=[...selected.values()],seconds=songs.reduce((n,t)=>n+(t.duration||0),0),unknown=songs.filter(t=>!t.duration).length;
      get('#pick-total').textContent=songs.length+'/120 songs · '+dur(seconds)+(unknown?' + '+unknown+' unknown lengths':'')+' · '+filters.minutes+'-minute guide';
      use.disabled=!songs.length||m._busy;use.textContent='Use '+songs.length+' songs';
    }
    function albums(){const aid=Number(get('#pick-artist').value);get('#pick-album').innerHTML='<option value="">All albums</option>'+(options.albums||[]).filter(a=>!aid||a.artist_id===aid).map(a=>'<option value="'+a.id+'">'+esc(a.artist+' · '+a.title)+'</option>').join('');}
    function render(){
      get('#pick-rows').innerHTML=rows.length?rows.map(t=>'<label class="mix-picker-song"><input type="checkbox" data-pick="'+t.id+'" '+(selected.has(t.id)?'checked ':'')+(t.available===false?'disabled ':'')+'><span><b>'+esc(t.title)+'</b><small>'+esc(t.artist)+' · '+esc(t.album)+(t.available===false?' · File unavailable':'')+'</small></span><span class="small muted">'+(t.duration?dur(t.duration):'—')+'</span></label>').join(''):'<p class="muted">'+(selectedOnly?'No songs selected yet.':'No songs found. Try another search or album.')+'</p>';
      $$('[data-pick]',m).forEach(input=>input.onchange=()=>{if(m._busy)return;if(input.checked){if(selected.size>=120){input.checked=false;status.textContent='A tape can contain up to 120 songs.';return;}const song=rows.find(t=>t.id===Number(input.dataset.pick));selected.set(song.id,song);}else selected.delete(Number(input.dataset.pick));summary();if(selectedOnly)load();});
      get('#pick-prev').disabled=offset===0;get('#pick-next').disabled=offset+50>=total;get('#pick-page-info').textContent=total?(offset+1)+'–'+Math.min(offset+50,total)+' of '+total+' songs':'0 songs';summary();
    }
    async function load(){
      const request=++sequence;clearTimeout(timer);status.textContent='';get('#pick-rows').innerHTML='<p class="muted">Finding your songs…</p>';get('#pick-page').disabled=true;
      try{
        let result;
        if(selectedOnly){const q=get('#pick-query').value.trim().toLocaleLowerCase(),aid=Number(get('#pick-artist').value),alid=Number(get('#pick-album').value),matches=[...selected.values()].filter(t=>(!aid||t.artist_id===aid)&&(!alid||t.album_id===alid)&&(!q||(t.title+' '+t.artist+' '+t.album).toLocaleLowerCase().includes(q)));result={total:matches.length,tracks:matches.slice(offset,offset+50)};}
        else result=await GET('/discover/mixtapes/tracks?'+new URLSearchParams({query:get('#pick-query').value,artist_id:get('#pick-artist').value,album_id:get('#pick-album').value,genre:get('#pick-genre').value,offset}));
        if(!m.isConnected||request!==sequence)return;rows=result.tracks;total=result.total;render();get('#pick-page').disabled=m._busy;
      }catch(e){if(m.isConnected&&request===sequence){get('#pick-rows').innerHTML='';status.textContent=e.message;}}
    }
    const reset=()=>{offset=0;load();};
    get('#pick-query').oninput=()=>{sequence++;clearTimeout(timer);timer=setTimeout(reset,200);};
    get('#pick-artist').onchange=()=>{albums();reset();};get('#pick-album').onchange=reset;get('#pick-genre').onchange=reset;
    get('#pick-selected').onclick=()=>{selectedOnly=!selectedOnly;if(selectedOnly)get('#pick-genre').value='';get('#pick-selected').textContent=selectedOnly?'Browse library':'Show selected';reset();};
    get('#pick-prev').onclick=()=>{offset=Math.max(0,offset-50);load();};get('#pick-next').onclick=()=>{offset+=50;load();};
    get('#pick-page').onclick=()=>{for(const t of rows){if(t.available!==false&&!selected.has(t.id)&&selected.size<120)selected.set(t.id,t);}render();};
    get('#pick-clear').onclick=()=>{selected.clear();if(selectedOnly)reset();else render();};
    use.onclick=async()=>{
      if(m._busy||!selected.size)return;m._busy=true;sequence++;clearTimeout(timer);const controls=$$('button,input,select',m).map(c=>[c,c.disabled]);controls.forEach(([c])=>c.disabled=true);
      try{const result=await POST('/discover/mixtapes/selection',{track_ids:[...selected.keys()],filters});m._busy=false;m._onClose=null;closeModal(m);resolve(result);}
      catch(e){if(m.isConnected)status.textContent=e.message;m._busy=false;controls.forEach(([c,d])=>c.disabled=d);summary();}
    };
    async function genreStatus(start=false){
      try{const value=start?await POST('/discover/mixtapes/genres/scan',{}):await GET('/discover/mixtapes/genres');if(!m.isConnected)return;
        const select=get('#pick-genre'),previous=select.value;select.innerHTML='<option value="">All genres</option>'+value.genres.map(g=>'<option value="'+esc(g.name)+'">'+esc(g.name)+' ('+g.count+')</option>').join('');select.value=previous;
        get('#genre-progress').textContent=value.error|| (value.running?'Reading genre tags: '+value.done+' of '+(value.total||'…')+' songs.':value.indexed?'Genres come from your music files. Refresh after changing tags.':'Reading genre tags from your music files.');
        get('#genre-rescan').disabled=value.running;
        if(value.running)genreTimer=setTimeout(()=>genreStatus(false),1500);
        else if(!value.indexed&&!value.error)genreStatus(true);
        else if(previous&&select.value!==previous)reset();
      }catch(e){if(m.isConnected)get('#genre-progress').textContent='Genres unavailable: '+e.message;}
    }
    get('#genre-rescan').onclick=()=>genreStatus(true);
    albums();summary();load();genreStatus();
  });
}
function discoverTabs(mixtapes=false){
  return '<nav class="discover-modes" aria-label="Discover views"><a href="#/discover" class="'+(!mixtapes?'on':'')+'">Find artists</a><a href="#/discover/mixtapes" class="'+(mixtapes?'on':'')+'">Mixtape Maker</a></nav>';
}

page(/^\/discover\/mixtapes$/,async(_match,el)=>{
  el.innerHTML='<div class="page mixtape-page">'+discoverTabs(true)+'<section class="mixtape-hero"><div><p class="mixtape-eyebrow">FRESH EARS. FAMILIAR SHELVES.</p><h1>A little mix.<br><em>All yours.</em></h1><p>Turn the music you already own into something worth rediscovering. Choose the songs, set the order and make a tape that sounds like you. Need inspiration? Ask Audarr for a suggestion.</p><span class="mixtape-local">Your library only · No downloads</span></div><div class="mixtape-cassette" aria-hidden="true"><div class="cassette-label"><span>AUDARR / PERSONAL COLLECTION</span><b id="cassette-title">From the shelves</b><small id="cassette-runtime">A NEW REASON TO PRESS PLAY</small></div><div class="cassette-window"><i></i><span>••••••••••••••••••••••••••</span><i></i></div><div class="cassette-bottom"><b>A</b><span>MADE FROM YOUR MUSIC</span><b>45</b></div></div></section><p id="mixtape-message" role="status" class="small muted">Opening your library…</p><div id="mixtape-builder"></div><div id="mixtape-draft"></div><section class="mixtape-shelf"><div class="row"><div><p class="mixtape-eyebrow">KEEP THE GOOD ONES</p><h2>Your saved tapes</h2></div><span class="small muted">Playlists live in Audarr. Music files stay put.</span></div><div id="mixtape-saved"></div></section></div>';
  let options,draft=null,busy=false,genrePoll,desiredGenre='';
  const message=$('#mixtape-message',el),builder=$('#mixtape-builder',el),workbench=$('#mixtape-draft',el),shelf=$('#mixtape-saved',el);
  const active=()=>el.isConnected;
  const ids=()=>draft.tracks.map(t=>t.id);
  const note=(text,error=false)=>{message.textContent=text;message.className='small '+(error?'notice err':'muted');};
  const run=async(action)=>{
    if(busy)return;busy=true;const controls=$$('button,input,select',el).map(button=>[button,button.disabled]);controls.forEach(([b])=>b.disabled=true);
    try{await action();}catch(e){if(active())note(e.message,true);}finally{busy=false;controls.forEach(([b,disabled])=>{if(b.isConnected)b.disabled=disabled;});}
  };
  const choose=()=>run(async()=>{const f={...readFilters(),artist_id:null,decade:null,query:'',genre:''};const result=await mixtapeChooseSongs(options,draft?.tracks||[],f);if(!result||!active())return;draft={name:'My mixtape',...draft,...result};restoreFilters(f);draw();note('Your songs, in your order. Reorder, name and save your tape when ready.');});
  const readFilters=()=>({minutes:Number($('#mix-minutes',el).value),artist_id:Number($('#mix-artist',el).value)||null,decade:Number($('#mix-decade',el).value)||null,query:$('#mix-query',el).value,genre:$('#mix-genre',el).value,variety:$('#mix-variety',el).checked});
  const restoreFilters=f=>{for(const [key,value] of Object.entries({'mix-minutes':f.minutes,'mix-artist':f.artist_id||'','mix-decade':f.decade||'','mix-query':f.query||'','mix-genre':f.genre||''}))$('#'+key,el).value=String(value);$('#mix-variety',el).checked=f.variety;};
  const showSaved=()=>{
    shelf.innerHTML=options.saved.length?'<div class="mixtape-saved-grid">'+options.saved.map(m=>'<article class="mixtape-saved-card"><span class="mixtape-mini" aria-hidden="true">◉ ━ ◉</span><div><h3>'+esc(m.name)+'</h3><p class="small muted">'+m.count+' songs · '+dur(m.duration)+' · '+esc(new Date(m.updated*1000).toLocaleDateString())+'</p></div><button class="btn" data-mix-load="'+m.id+'">Open mix</button><button class="iconbtn" data-mix-delete="'+m.id+'" aria-label="Delete '+esc(m.name)+'">'+icon('trash',16)+'</button></article>').join('')+'</div>':'<p class="mixtape-shelf-empty">Find a combination you love, give it a name and save it here.</p>';
    $$('[data-mix-load]',shelf).forEach(button=>button.onclick=()=>run(async()=>{const value=await GET('/discover/mixtapes/'+button.dataset.mixLoad);if(!active())return;draft=value;desiredGenre=value.filters.genre||'';restoreFilters(value.filters);draw();workbench.scrollIntoView?.({behavior:'smooth',block:'start'});note(value.missing_count?value.missing_count+' songs are unavailable. You can play the remaining songs; saving keeps the available tracks shown.':'Saved mixtape opened. Edit it, export it or press Play.');}));
    $$('[data-mix-delete]',shelf).forEach(button=>button.onclick=async()=>{
      const saved=options.saved.find(m=>m.id===button.dataset.mixDelete);
      if(!await confirmBox('Delete saved mixtape?','Remove this saved playlist? Your music files will stay in the library.','Delete mixtape',true))return;
      run(async()=>{await DEL('/discover/mixtapes/'+saved.id,{revision:saved.revision});if(!active())return;options.saved=options.saved.filter(m=>m.id!==saved.id);if(draft?.id===saved.id){delete draft.id;delete draft.revision;draw();}showSaved();note('Saved mixtape removed. Your music is unchanged.');});
    });
  };
  const summary=()=>{
    const total=draft.tracks.reduce((s,t)=>s+(t.duration||0),0),artists=new Set(draft.tracks.map(t=>t.artist_id)).size;
    $('#cassette-title',el).textContent=draft.name||'Untitled mixtape';$('#cassette-runtime',el).textContent=draft.tracks.length+' SONGS / '+dur(total);
    return {total,artists};
  };
  const draw=()=>{
    if(!active()||!draft)return;
    const {total,artists}=summary();
    workbench.innerHTML='<section class="mixtape-workbench"><div class="mixtape-result-head"><div><p class="mixtape-eyebrow">THE TRACK LIST</p><label for="mix-name">Give this mix a name</label><input id="mix-name" maxlength="80" value="'+esc(draft.name)+'"><p class="small muted">'+draft.tracks.length+' songs · '+artists+' artists · '+dur(total)+' · '+draft.filters.minutes+'-minute guide'+'</p></div><div class="mixtape-result-actions"><button class="btn" id="mix-add">Choose songs</button><button class="btn primary" id="mix-play" '+(!draft.tracks.length?'disabled':'')+'>'+icon('play',16)+' Play mixtape</button><button class="btn" id="mix-save" '+(!draft.tracks.length?'disabled':'')+'>'+(draft.id?'Save changes':'Save mixtape')+'</button></div></div><div class="mixtape-tracks">'+draft.tracks.map((t,i)=>'<article class="mixtape-track"><button class="iconbtn" data-mix-play="'+i+'" aria-label="Play from '+esc(t.title)+'">'+icon('play',14)+'</button><img src="'+B+'/api/v1/mediacover/album/'+t.album_id+'?art=2" alt="" loading="lazy" onerror="this.hidden=true"><div class="grow"><b>'+esc(t.title)+'</b><p class="small muted">'+esc(t.artist)+' · '+esc(t.album)+'</p></div><span class="small muted">'+dur(t.duration)+'</span><div class="mixtape-track-tools"><button class="btn sm" data-mix-swap="'+i+'">Swap</button><button class="iconbtn" data-mix-move="'+i+'" data-direction="-1" aria-label="Move '+esc(t.title)+' up" '+(!i?'disabled':'')+'>↑</button><button class="iconbtn" data-mix-move="'+i+'" data-direction="1" aria-label="Move '+esc(t.title)+' down" '+(i===draft.tracks.length-1?'disabled':'')+'>↓</button><button class="iconbtn" data-mix-remove="'+i+'" aria-label="Remove '+esc(t.title)+' from mix">'+icon('x',14)+'</button></div></article>').join('')+'</div><div class="mixtape-export"><div><label for="mix-export-mode">Export M3U playlist</label><select id="mix-export-mode"><option value="relative">Paths relative to music root</option><option value="server">Server file paths</option></select><button class="btn sm" id="mix-export" '+(!draft.tracks.length?'disabled':'')+'>Download .m3u8</button></div><p class="small muted">Relative playlists belong in your music root folder. Export references the files; it does not copy audio or include login credentials. Edits apply the next time you press Play.</p></div></section>';
    $('#mix-add',el).onclick=choose;
    $('#mix-name',el).oninput=e=>{draft.name=e.target.value;summary();};
    const play=tid=>run(async()=>{await playerStartMix(ids(),draft.name,tid);if(active())note('Playing your library mixtape.');});
    $('#mix-play',el).onclick=()=>play();
    $$('[data-mix-play]',workbench).forEach(b=>b.onclick=()=>play(draft.tracks[+b.dataset.mixPlay].id));
    $$('[data-mix-remove]',workbench).forEach(b=>b.onclick=()=>{if(busy)return;draft.tracks.splice(+b.dataset.mixRemove,1);draw();note('Song removed from this mix. The library file is kept.');});
    $$('[data-mix-move]',workbench).forEach(b=>b.onclick=()=>{if(busy)return;const from=+b.dataset.mixMove,to=from+Number(b.dataset.direction);if(to<0||to>=draft.tracks.length)return;[draft.tracks[from],draft.tracks[to]]=[draft.tracks[to],draft.tracks[from]];draw();});
    $$('[data-mix-swap]',workbench).forEach(b=>b.onclick=()=>run(async()=>{note('Finding another library song that fits…');const value=await POST('/discover/mixtapes/swap',{filters:draft.filters,track_ids:ids(),index:Number(b.dataset.mixSwap)});if(!active())return;draft={...draft,...value};draw();note('Song swapped. Review it before saving.');}));
    $('#mix-save',el).onclick=()=>run(async()=>{
      const saved=await POST('/discover/mixtapes',{id:draft.id,revision:draft.revision,name:draft.name,track_ids:ids(),filters:draft.filters});if(!active())return;
      draft=saved;options.saved=(await GET('/discover/mixtapes')).saved;if(!active())return;draw();showSaved();note('Mixtape saved in Audarr and included in configuration backups.');
    });
    $('#mix-export',el).onclick=()=>run(async()=>{
      const data=await POST('/discover/mixtapes/export',{name:draft.name,track_ids:ids(),mode:$('#mix-export-mode',el).value});if(!active())return;
      const url=URL.createObjectURL(new Blob([data.content],{type:'audio/x-mpegurl;charset=utf-8'})),link=document.createElement('a');link.href=url;link.download=data.filename;document.body.appendChild(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);note('Playlist exported. Your audio files remain in the library.');
    });
  };
  try{
    options=await GET('/discover/mixtapes');if(!active())return;
    builder.innerHTML='<div class="mixtape-start"><div><h2>Every song belongs here because you chose it.</h2><p class="muted">Browse your library, check the songs you want and build your own track list.</p></div><button class="btn primary" id="mix-choose">Choose songs</button></div><details class="mixtape-suggestions"><summary>Want a starting point? Suggest a mix</summary><section class="mixtape-controls"><div><label for="mix-minutes">Make room for</label><select id="mix-minutes">'+[15,30,45,60,90,120,180,240].map(n=>'<option value="'+n+'" '+(n===45?'selected':'')+'>'+n+' minutes</option>').join('')+'</select></div><div><label for="mix-artist">Artist</label><select id="mix-artist"><option value="">Your whole library</option>'+options.artists.map(a=>'<option value="'+a.id+'">'+esc(a.name)+'</option>').join('')+'</select></div><div><label for="mix-decade">Release decade</label><select id="mix-decade"><option value="">Every decade</option>'+options.decades.map(n=>'<option value="'+n+'">'+n+'s</option>').join('')+'</select></div><div><label for="mix-genre">Genre</label><select id="mix-genre"><option value="">All genres</option></select><span id="mix-genre-status" class="small muted"></span></div><div class="mixtape-query"><label for="mix-query">Search your collection</label><input id="mix-query" type="search" maxlength="100" placeholder="Artist, album or song"></div><div class="mixtape-control-bottom"><label><input type="checkbox" id="mix-variety" checked> Spread tracks across artists</label><button class="btn primary" id="mix-generate" '+(!options.catalogued_tracks?'disabled':'')+'>Suggest a mix</button></div></section></details>';
    async function refreshSuggestionGenres(start=false){
      try{const data=start?await POST('/discover/mixtapes/genres/scan',{}):await GET('/discover/mixtapes/genres');if(!active())return;
        const select=$('#mix-genre',el),previous=select.value||desiredGenre;select.innerHTML='<option value="">All genres</option>'+(data.genres||[]).map(g=>'<option value="'+esc(g.name)+'">'+esc(g.name)+' ('+g.count+')</option>').join('');
        if(previous){select.value=previous;if(select.value)desiredGenre='';}
        $('#mix-genre-status',el).textContent=data.error||(data.running?'Scanning genres: '+data.done+' of '+(data.total||'…')+' songs':'Choose a genre from your tagged music.');
        if(data.running)genrePoll=setTimeout(()=>refreshSuggestionGenres(),1500);
        else if(!data.indexed&&!data.error)refreshSuggestionGenres(true);
      }catch(e){if(active())$('#mix-genre-status',el).textContent='Genres unavailable: '+e.message;}
    }
    $('.mixtape-suggestions',el).ontoggle=e=>{if(e.target.open){clearTimeout(genrePoll);refreshSuggestionGenres();}else clearTimeout(genrePoll);};
    $('#mix-genre',el).onchange=()=>{desiredGenre='';};
    $('#mix-choose',el).onclick=choose;
    $('#mix-generate',el).onclick=()=>run(async()=>{note('Finding a new combination in your library…');const value=await POST('/discover/mixtapes/generate',{filters:readFilters()});if(!active())return;draft=value;draw();workbench.scrollIntoView?.({behavior:'smooth',block:'start'});note('Your mix is ready to review. Swap, reorder or remove songs; nothing plays until you choose.');});
    $('#mix-query',el).onkeydown=e=>{if(e.key==='Enter')$('#mix-generate',el).click();};
    showSaved();note((options.library_tracks??options.catalogued_tracks)?'Pick songs from your library. Your selections stay checked as you browse artists and albums.':'Add music files to your library first, then choose your songs here.');
  }catch(e){if(active())note(e.message,true);}
});

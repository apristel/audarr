/* Optional download providers installed on the Audarr server. */
ACT['download-plugin-settings'] = async () => {
  const providers = await GET('/downloadplugins');
  const p = providers.find(p => p.id === 'youtube');
  const m = modal('YouTube download plugin',
    '<p class="muted">A separate provider fetches audio on this server. It does not use Google sign-in. Confident artist, title and duration matches import automatically; uncertain recordings wait in Activity.</p>' +
    '<p class="small">Plugin: <b>' + (p.installed ? 'Installed' : 'Not installed') + '</b>. Install Audarr’s optional provider below, or enter an existing executable path. The package is verified against this release’s checksum. FFmpeg is included with Audarr’s Windows installer and Docker image. Manage packages and direct downloads in Plugins → Browse plugins.</p>' +
    formHtml([{k:'youtube_enabled',label:'Enable plugin',type:'checkbox'},
      {k:'auto_import_confident',label:'Import confident song matches automatically',type:'checkbox'},
      {k:'youtube_command',label:'Plugin executable',help:'Full path to audarr-youtube.exe (Windows), or audarr-youtube on PATH. Executable only; no shell commands or arguments.'}],
      {youtube_enabled:p.enabled,youtube_command:p.command,auto_import_confident:p.auto_import_confident!==false}),
    {footer:'<button class="btn" data-close>Cancel</button><button class="btn" id="plugin-install">Install / update provider</button><button class="btn primary" id="plugin-save">Save</button>'});
  $('#plugin-install',m).onclick=async()=>{
    const b=$('#plugin-install',m);b.disabled=true;b.textContent='Installing verified package…';
    try{await POST('/downloadplugins/youtube/install',{});closeModal(m);toast('YouTube provider installed and enabled');refreshPage();}
    catch(e){toast(e.message,'err');if(m.isConnected){b.disabled=false;b.textContent='Install / update provider';}}
  };
  $('#plugin-save', m).onclick = async () => {
    await PUT('/config/download_plugins', readForm(m));
    S.config = await GET('/config'); closeModal(m); toast('Plugin settings saved'); refreshPage();
  };
};

async function youtubePluginDownload(song, initialUrl, onQueued) {
  if (libraryOnly()) { toast('Downloads are off in Library Only mode.', 'warn'); return; }
  const providers = await GET('/downloadplugins');
  if (!providers.find(p => p.id === 'youtube' && p.available)) {
    toast('Install and enable the YouTube plugin in Settings → Download Clients.', 'warn'); return;
  }
  const m = modal('Download with YouTube plugin',
    '<p class="muted">Destination: <b>' + esc(song.title) + '</b>' + (song.album ? ' · ' + esc(song.album) : '') + '</p>' +
    '<p class="small muted">Use a single video URL. Audio keeps its original lossy quality; converting it to FLAC would not improve it. Confident matches import automatically. Only uncertain recordings need your help in Activity.</p>' +
    '<label for="plugin-url">Video URL</label><input id="plugin-url" type="url" placeholder="https://www.youtube.com/watch?v=…" style="width:100%;margin:8px 0"><div id="plugin-source" role="status"></div>',
    {footer:'<button class="btn" data-close>Cancel</button><button class="btn" id="plugin-inspect">Check video</button><button class="btn primary" id="plugin-download" disabled>Download audio</button>'});
  let checked = null;
  const input = $('#plugin-url',m), go = $('#plugin-download',m), check = $('#plugin-inspect',m);
  input.value = initialUrl || '';
  input.oninput = () => { checked=null; go.disabled=true; $('#plugin-source',m).textContent=''; };
  check.onclick = async () => {
    const requested=input.value.trim(); check.disabled=true; go.disabled=true; checked=null;
    $('#plugin-source',m).textContent='Checking video…';
    try {
      const data=await POST('/downloadplugins/youtube/inspect',{url:requested});
      if (!m.isConnected || input.value.trim()!==requested) return;
      checked={input:requested,url:data.url};
      $('#plugin-source',m).innerHTML='<div class="section"><b>'+esc(data.title)+'</b><p class="small muted">'+esc(data.artist||'')+' · '+esc(data.format||'Original audio')+'</p></div>';
      go.disabled=false;
    } catch(e) { if(m.isConnected) $('#plugin-source',m).textContent=e.message; }
    finally { if(m.isConnected) check.disabled=false; }
  };
  go.onclick=async()=>{
    if(!checked || checked.input!==input.value.trim())return;
    go.disabled=true; check.disabled=true; input.disabled=true;
    try {
      await POST('/downloadplugins/youtube/download',{url:checked.url,track_id:song.id});
      closeModal(m); toast('Audio download queued. Confident matches import automatically.');
      if(onQueued)onQueued(); refreshPage();
    } catch(e) { toast(e.message,'err'); if(m.isConnected){go.disabled=false;check.disabled=false;input.disabled=false;} }
  };
  input.focus();
}

async function youtubePluginBatch(items, options = {}) {
  if (libraryOnly()) { toast('Downloads are off in Library Only mode.', 'warn'); return; }
  const soul=options.provider==='soulseek',name=soul?'Soulseek':'YouTube',apiRoot=soul?'/soulseek':'/downloadplugins/youtube';
  const providers=await GET(soul?'/soulseek':'/downloadplugins');
  if (!(soul?providers.available:providers.some(p=>p.id==='youtube'&&p.available))) { toast('Configure '+name+' in Settings → Download Clients.','warn');return; }
  const rows=[...new Map(items.map(item=>[item.song.id,item])).values()].map(item=>({
    song:item.song,url:soul?'':item.url||'',candidates:[],picked:!item.song.track_file_id,
    status:item.indexerMissing?'No suitable indexer release found':item.song.track_file_id?'Already in library':'Indexer search not checked',
    source:soul?'Find a Soulseek source':item.url?'Playlist video':'Choose or find a YouTube source'
  }));
  if(!rows.length)return;
  let busy=false,searching=false,stop=false;
  const m=modal(name+' · '+rows.length+' song'+(rows.length===1?'':'s'),
    '<p class="muted">Review the suggested recordings. Only checked songs with a source will download. Uncertain imports wait in Activity.</p>'+
    '<div class="row music-tools" style="margin-bottom:14px"><button class="btn" id="batch-find">Find matches</button><button class="btn sm" id="batch-missing">Select missing songs</button><button class="btn sm" id="batch-clear">Clear</button><button class="btn sm" id="batch-indexers">Check indexers</button></div>'+
    '<p id="batch-message" role="status"></p><div class="tablewrap"><table class="t"><thead><tr><th></th><th>Song / album</th><th>'+name+' recording</th><th>Indexer result</th></tr></thead><tbody id="batch-rows"></tbody></table></div>',
    {cls:'xwide',footer:'<button class="btn" data-close>Cancel</button><button class="btn primary" id="batch-download">Download selected via YouTube</button>'});
  const go=$('#batch-download',m),check=$('#batch-indexers',m),find=$('#batch-find',m);
  const update=()=>{
    const picked=rows.filter(r=>r.picked),missing=picked.filter(r=>!r.url.trim()).length;
    const ready=picked.length-missing;
    go.disabled=busy||!ready;check.disabled=busy;find.disabled=searching?stop:busy||!missing;
    find.textContent=searching?(stop?'Stopping…':'Stop search'):'Find matches';
    $('#batch-missing',m).disabled=busy;$('#batch-clear',m).disabled=busy;
    go.textContent='Download '+ready+' song'+(ready===1?'':'s')+' via '+name;
    if(!busy)$('#batch-message',m).textContent=ready+' ready'+(missing?' · '+missing+' still need a recording':'');
  };
  const render=()=>{
    $('#batch-rows',m).innerHTML=rows.map((r,i)=>'<tr><td><input type="checkbox" data-batch-pick="'+i+'" '+(r.picked?'checked ':'')+(busy||r.done?'disabled ':'')+'aria-label="Download '+esc(r.song.title)+'"></td><td><b>'+esc(r.song.title)+'</b><div class="small muted">'+esc(r.song.artist||'')+' · '+esc(r.song.album||'')+'</div></td><td style="min-width:260px">'+
      (r.candidates.length?'<select data-batch-source="'+i+'" '+(busy?'disabled':'')+' aria-label="'+name+' recording for '+esc(r.song.title)+'"><option value="">Choose a recording</option>'+r.candidates.map(c=>'<option value="'+esc(soul?c.token:c.url)+'" '+(r.url===(soul?c.token:c.url)?'selected':'')+'>'+esc(c.title)+' · '+esc(c.artist||c.username||'')+(c.quality?' · '+esc(c.quality)+' · '+size(c.size):'')+'</option>').join('')+'</select>':'')+
      (soul?'':'<input type="url" data-batch-url="'+i+'" value="'+esc(r.url)+'" placeholder="YouTube video URL" '+(busy?'disabled':'')+' aria-label="Video URL for '+esc(r.song.title)+'" style="width:100%;margin-top:5px">')+'<div class="small muted">'+esc(r.source)+'</div></td><td class="small">'+esc(r.status)+'</td></tr>').join('');
    $$('[data-batch-pick]',m).forEach(el=>el.onchange=()=>{rows[+el.dataset.batchPick].picked=el.checked;update();});
    $$('[data-batch-url]',m).forEach(el=>el.oninput=()=>{rows[+el.dataset.batchUrl].url=el.value;update();});
    $$('[data-batch-source]',m).forEach(el=>el.onchange=()=>{rows[+el.dataset.batchSource].url=el.value;render();});
    update();
  };
  $('#batch-missing',m).onclick=()=>{rows.forEach(r=>r.picked=!r.done&&!r.song.track_file_id);render();};
  $('#batch-clear',m).onclick=()=>{rows.forEach(r=>r.picked=false);render();};
  check.onclick=async()=>{
    busy=true;render();const targets=rows.filter(r=>r.picked),albumIds=[...new Set(targets.map(r=>r.song.album_id))];
    try {
      for(let i=0;i<albumIds.length;i++) {
        if(!m.isConnected)return;
        $('#batch-message',m).textContent='Checking indexers · album '+(i+1)+' of '+albumIds.length+'…';
        const group=targets.filter(r=>r.song.album_id===albumIds[i]);
        try {
          const result=await GET('/release?albumId='+albumIds[i]);if(!m.isConnected)return;
          const available=(result.releases||[]).some(r=>r.approved),incomplete=!!(result.errors?.length||result.limited);
          group.forEach(r=>{r.status=available?'Indexer release available — use Find releases':incomplete?'Search incomplete — choose your source':'No suitable indexer release found';r.picked=!r.done&&!available&&!incomplete&&!r.song.track_file_id;});
        } catch(e) { group.forEach(r=>{r.status='Indexer check failed: '+e.message;r.picked=false;}); }
        render();
      }
    } finally {busy=false;if(m.isConnected)render();}
  };
  find.onclick=async()=>{
    if(searching){stop=true;update();return;}
    if(busy)return;
    const pacing=soul&&typeof setInterval==='function'?setInterval(async()=>{
      if(!m.isConnected)return;
      try{const s=await GET('/soulseek/pacing');if(s.message&&searching)$('#batch-message',m).textContent=s.message;}catch{}
    },3000):null;
    stop=false;searching=true;busy=true;render();const needed=rows.filter(r=>r.picked&&!r.url.trim());
    try {
      for(let i=0;i<needed.length;i++) {
        if(!m.isConnected||stop)break;
        const row=needed[i];$('#batch-message',m).textContent='Finding sources · '+(i+1)+' of '+needed.length+' · '+row.song.title;
        try {
          const result=await POST(apiRoot+'/search',{track_id:row.song.id});if(!m.isConnected)return;
          row.candidates=result.candidates||[];
          const suggested=row.candidates.find(c=>c.suggested);
          row.url=suggested?(soul?suggested.token:suggested.url):'';
          row.source=suggested?'Suggested recording — check the title and edition':row.candidates.length?'Choose the correct recording above':soul?'No sources found. Try again later.':'No candidates found — paste a video URL';
        } catch(e) { row.source=e.message; }
        render();
      }
    } finally {if(pacing)clearInterval(pacing);searching=false;busy=false;if(m.isConnected)render();}
  };
  go.onclick=async()=>{
    if(busy)return;
    const picked=rows.filter(r=>r.picked&&r.url.trim());if(!picked.length)return;
    busy=true;render();$('#batch-message',m).textContent='Queuing selected songs…';
    try {
      const result=await POST(apiRoot+'/batch',{items:picked.map(r=>Object.assign({track_id:r.song.id},r.song.replace_id?{replace_id:r.song.replace_id}:{},soul?{token:r.url}:{url:r.url.trim()}))});
      if(!m.isConnected)return;
      const queued=result.queued||[],skipped=result.skipped||[];
      if(queued.length||skipped.length){
        if(rows.some(r=>r.picked&&!r.url.trim())){
          picked.forEach(r=>{r.picked=false;r.url='';r.candidates=[];r.source='Already queued or in library';r.done=true;});
          toast(queued.length+' queued. Choose recordings for the remaining songs.');return;
        }
        closeModal(m);toast(queued.length+' queued · '+skipped.length+' already in your library or Activity');if(options.onQueued)options.onQueued(result);else refreshPage();}
    } catch(e) {if(m.isConnected)toast(e.message,'err');}
    finally {busy=false;if(m.isConnected)render();}
  };
  render();
  if(options.autoFind && !find.disabled)find.onclick();
  return m;
}

function soulseekBatch(items,options={}) {return youtubePluginBatch(items,Object.assign({},options,{provider:'soulseek'}));}

ACT['soulseek-settings']=async()=>{
  const state=await GET('/soulseek');
  if (!state.api_key_set) state.enabled=true;
  const m=modal('Soulseek · slskd', '<p class="muted">Search peers, download selected songs and import confident matches automatically. slskd runs separately; its completed folder must be accessible to Audarr.</p>'+formHtml([
    {k:'enabled',label:'Enable Soulseek',type:'checkbox'},
    {k:'url',label:'slskd address',ph:'http://server:5030'},
    {k:'api_key',label:'API key',type:'password',help:state.api_key_set?'Saved. Leave blank to keep the current key.':'Use a read/write slskd API key.'},
    {k:'search_per_minute',label:'Searches per minute',type:'number',help:'1–60. Default 8, evenly spaced across all searches and retries. Download slots are separate.'},
    {k:'slot_mode',label:'Download slots',type:'select',options:[['auto','Automatic · follow slskd'],['manual','Manual override']]},
    {k:'slots',label:'Manual limit',type:'number',help:'Enter 1–100. This controls Audarr only. Extra songs wait in Audarr.'},
    {k:'download_path',label:'Completed folder in Audarr',help:'The slskd download root as seen by this Audarr server, outside your library roots.'}
  ],state)+'<p id="slot-status" role="status"></p><p id="soulseek-test" role="status"></p>',{cls:'wide',footer:'<button class="btn" data-close>Cancel</button><button class="btn" id="soulseek-check">Test saved connection</button><button class="btn primary" id="soulseek-save">Save</button>'});
  if(state.search_status)$('#soulseek-test',m).textContent=state.search_status;
  const mode=$('#f_slot_mode',m), limit=$('#f_slots',m), info=$('#slot-status',m);
  let detected=state.detected_slots;
  limit.min=1;limit.max=100;limit.step=1;
  const updateSlots=()=>{
    const auto=mode.value==='auto', n=Number(limit.value);
    limit.disabled=auto;
    const invalid=!auto&&(!Number.isInteger(n)||n<1||n>100);
    const over=!auto&&detected&&n>detected;
    $('#soulseek-save',m).disabled=invalid;
    info.className=invalid||over?'notice warn':'muted';
    const server=detected===2147483647?'unlimited':detected;
    info.textContent=invalid?'Enter a whole number from 1 to 100.':
      over?'Audarr exceeds the '+detected+' slots available in slskd. Extra transfers may time out.':
      auto?(detected?'Following slskd · '+server+' slots':'Server limit unavailable. Audarr will use 4 slots.'):
      'Audarr · '+n+' slots. '+(detected?'slskd · '+server+' slots.':'Server limit unavailable. Check your slskd settings.');
  };
  mode.onchange=limit.oninput=updateSlots;updateSlots();
  $('#soulseek-save',m).onclick=async()=>{await PUT('/soulseek',readForm(m));closeModal(m);toast('Soulseek settings saved');refreshPage();};
  $('#soulseek-check',m).onclick=async()=>{try{const result=await GET('/soulseek?test=true');detected=result.detected_slots;updateSlots();$('#soulseek-test',m).textContent=result.connected?'Connected as '+result.username:'Service reached; Soulseek is not logged in.';}catch(e){$('#soulseek-test',m).textContent=e.message;}};
};

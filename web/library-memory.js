'use strict';

page(/^\/system\/time-machine$/,async(match,el)=>{
  el.innerHTML='<div class="page memory-page"><section class="memory-hero"><p class="eyebrow">LIBRARY TIME MACHINE</p><h1>Change your library.<br><em>Keep a way back.</em></h1><p>Review the file changes Audarr makes, then restore an earlier name, cover or embedded artwork when you need to.</p></section><div id="memory-content"></div></div>';
  await memoryPanel($('#memory-content',el),null,true);
});

function memoryCard(entry){
  const labels={recording:'Recording changes',complete:'Recorded',failed:'Stopped · review changes',undone:'Undone',partial_undo:'Undo interrupted',undoing:'Undoing'};
  return '<article class="memory-card"><div class="grow"><span class="pill '+(entry.state==='undone'?'ok':'')+'">'+esc(labels[entry.state]||entry.state)+'</span><h3>'+esc(entry.title)+'</h3><p class="muted small">'+esc(new Date(entry.created*1000).toLocaleString())+' · '+entry.total+' file change'+(entry.total===1?'':'s')+(entry.snapshot_bytes?' · '+size(entry.snapshot_bytes)+' in snapshots':' · No audio copy needed')+'</p>'+(entry.message?'<p class="small">'+esc(entry.message)+'</p>':'')+'</div><div class="memory-actions">'+(entry.count&&!entry.active?'<button class="btn" data-memory-review="'+entry.id+'">Review undo</button>':'')+(!entry.active?'<button class="btn sm" data-memory-forget="'+entry.id+'">Forget history</button>':'')+'</div></article>';
}

async function memoryPanel(el,albumId,showSettings=false){
  el.innerHTML='<p class="muted">Loading recorded changes…</p>';
  const data=await GET('/time-machine'+(albumId?'?albumId='+albumId:''));if(!el.isConnected)return;
  el.innerHTML=(showSettings?'<section class="memory-settings section"><div><h2>Your safety shelf</h2><p class="muted">Renames keep a change record. Replacing artwork or embedded tags also saves a byte-for-byte original. New changes are recorded from this update onward.</p></div><div class="row"><label><input type="checkbox" id="memory-enabled" '+(data.settings.enabled?'checked':'')+'> Record library changes</label><label>Snapshot limit <input id="memory-limit" type="number" min="64" max="32768" value="'+Math.round(data.settings.limit_bytes/1024**2)+'" style="width:100px"> MB</label><button class="btn" id="memory-settings-save">Save</button></div></section>':'')+
    '<p class="small muted" id="memory-usage"></p><div id="memory-list"></div><div id="memory-pages" class="row"></div><p class="small muted memory-footnote">Undo checks every affected file before starting and refuses changed files or occupied names. It cannot recover deleted music or undo another program’s changes. Snapshots stay in your persistent configuration volume under TimeMachine; standard Audarr configuration backups exclude these audio copies. Back up that folder separately if you need its history after a disk failure. History is never automatically removed to make room.</p>';
  const list=$('#memory-list',el),usage=$('#memory-usage',el);let previous='',offset=0,sequence=0;
  const draw=value=>{
    usage.textContent=size(value.settings.used_bytes)+' of '+size(value.settings.limit_bytes)+' used for original file snapshots · '+(value.settings.enabled?'Recording on':'Recording off');
    $('#memory-pages',el).innerHTML=(offset?'<button class="btn sm" id="memory-newer">Newer changes</button>':'')+(offset+200<value.total?'<button class="btn sm" id="memory-older">Older changes</button>':'');
    const newer=$('#memory-newer',el),older=$('#memory-older',el);
    if(newer)newer.onclick=()=>{offset=Math.max(0,offset-200);previous='';tick();};if(older)older.onclick=()=>{offset+=200;previous='';tick();};
    const signature=JSON.stringify(value.entries);if(signature===previous)return;previous=signature;
    list.innerHTML=value.entries.length?value.entries.map(memoryCard).join(''):'<div class="memory-empty"><span>↶</span><h3>A fresh start.</h3><p>Future organization, cover changes and artwork embedding will appear here'+(albumId?' for this album':'')+'.</p></div>';
    $$('[data-memory-review]',list).forEach(button=>button.onclick=()=>memoryReview(button.dataset.memoryReview));
    $$('[data-memory-forget]',list).forEach(button=>button.onclick=async()=>{
      if(!await confirmBox('Forget this change history?','This removes its undo record and original-file snapshots. Your current music and artwork stay as they are. You will no longer be able to undo this change.','Forget history',true))return;
      button.disabled=true;try{await DEL('/time-machine/'+button.dataset.memoryForget);await tick();}catch(e){toast(e.message,'err');if(button.isConnected)button.disabled=false;}
    });
  };
  let timer;
  const tick=async()=>{if(!el.isConnected)return;const request=++sequence,position=offset;clearTimeout(timer);try{const value=await GET('/time-machine?offset='+position+(albumId?'&albumId='+albumId:''));if(el.isConnected&&request===sequence&&position===offset)draw(value);}catch(e){if(el.isConnected&&request===sequence)usage.textContent='Waiting to reconnect. '+e.message;}if(el.isConnected&&request===sequence)timer=setTimeout(tick,4000);};
  if(showSettings)$('#memory-settings-save',el).onclick=async()=>{
    const button=$('#memory-settings-save',el);button.disabled=true;
    try{await PUT('/time-machine/settings',{enabled:$('#memory-enabled',el).checked,max_mb:Number($('#memory-limit',el).value)});toast('Time Machine settings saved');await tick();}
    catch(e){toast(e.message,'err');}finally{if(button.isConnected)button.disabled=false;}
  };
  draw(data);timer=setTimeout(tick,4000);
}

async function memoryReview(id){
  const m=modal('Review undo','<p id="memory-plan">Checking the current files and original snapshots…</p>',{cls:'wide',canClose:()=>!m._busy,footer:'<button class="btn" data-close>Cancel</button><button class="btn primary" id="memory-undo" disabled>Undo these changes</button>'});
  try{
    const plan=await POST('/time-machine/'+id+'/preview',{});if(!m.isConnected)return;
    $('#memory-plan',m).outerHTML='<div><h3>'+esc(plan.title)+'</h3><p class="muted">'+plan.items.length+' file change'+(plan.items.length===1?'':'s')+' will be reversed. No downloads or deleted-song recovery.</p>'+
      (plan.conflicts.length?'<div class="notice err"><div><b>Nothing will change until these conflicts are resolved.</b><ul>'+plan.conflicts.slice(0,50).map(x=>'<li>'+esc(x)+'</li>').join('')+'</ul></div></div>':'<div class="notice ok">Current files match the recorded change. Original filenames and snapshots are available.</div>')+
      '<div class="memory-plan">'+plan.items.slice(0,200).map(i=>'<div><b>'+esc(i.action)+'</b><p class="mono small">'+esc(i.from)+'<br>→ '+esc(i.to)+'</p></div>').join('')+'</div>'+(plan.items.length>200?'<p class="small muted">Showing the first 200 changes. All '+plan.items.length+' are included in this undo.</p>':'')+'</div>';
    const button=$('#memory-undo',m);button.disabled=!plan.can_undo;
    button.onclick=async()=>{
      if(m._busy)return;m._busy=true;button.disabled=true;button.textContent='Restoring originals…';
      try{const result=await POST('/time-machine/'+id+'/undo',{receipt:plan.receipt});m._busy=false;closeModal(m);S.artists=null;S.artworkRevision=Date.now();toast(result.restored+' file changes undone');}
      catch(e){m._busy=false;button.textContent='Review again';button.disabled=false;toast(e.message,'err');button.onclick=()=>{closeModal(m);memoryReview(id);};}
    };
  }catch(e){if(m.isConnected)$('#memory-plan',m).textContent=e.message;}
}

async function albumTimeMachine(m,album){
  const el=$('#altab',m);await memoryPanel(el,album.id);
}

async function albumSleeve(m,album){
  const el=$('#altab',m);el.innerHTML='<p class="muted">Opening the sleeve…</p>';
  let data=await GET('/album/'+album.id+'/sleeve');if(!el.isConnected)return;
  let dirty=false,busy=false;
  const guard=()=>{if(busy){toast('Wait for the attachment or notes to finish saving.','warn');return false;}if(dirty){toast('Save or discard your sleeve notes before leaving this album tab.','warn');return false;}return true;};
  m._sleeveGuard=guard;m._canClose=guard;
  const draw=()=>{
    el.innerHTML='<section class="sleeve-heading"><div><p class="eyebrow">SLEEVE NOTES</p><h2>There’s more to an album.</h2><p class="muted">Keep its booklet, sleeve scans, credits, pressing details and your own story together.</p></div><a class="btn sm" href="#/system/time-machine">Library Time Machine</a></section><div class="sleeve-layout"><section><label for="sleeve-text"><b>Your notes & credits</b></label><textarea id="sleeve-text" maxlength="20000" rows="13" placeholder="Who played on it? A favorite memory? Where did you find this edition?">'+esc(data.notes)+'</textarea><div class="row sleeve-save"><span class="small muted" id="sleeve-state">Saved in Audarr’s configuration and included in configuration backups.</span><button class="btn sm" id="sleeve-discard" disabled>Discard edits</button><button class="btn primary" id="sleeve-save" disabled>Save notes</button></div></section><section><div class="row sleeve-attachment-heading"><h3>Inside the sleeve</h3><button class="btn" id="sleeve-add">Add image or PDF</button><input type="file" id="sleeve-file" hidden accept="image/jpeg,image/png,image/webp,application/pdf"></div><p class="small muted">Up to 16 attachments per album, 8 MB each. Images are reduced to a clean JPEG; PDFs download as original files. Nothing is written into your music folders.</p><div class="sleeve-files">'+data.files.map(item=>{
      const url=B+'/api/v1/album/'+album.id+'/sleeve/'+item.id;
      return '<article class="sleeve-file">'+(item.mime==='image/jpeg'?'<a href="'+url+'" target="_blank" rel="noopener"><img src="'+url+'" alt="'+esc(item.name)+'" loading="lazy"></a>':'<a class="sleeve-pdf" href="'+url+'">PDF<br><small>Download booklet</small></a>')+'<div><a href="'+url+'" '+(item.mime==='image/jpeg'?'target="_blank" rel="noopener"':'')+'>'+esc(item.name)+'</a><p class="small muted">'+size(item.size)+'</p><button class="btn sm danger" data-sleeve-remove="'+item.id+'">Remove</button></div></article>';
    }).join('')+'</div>'+(!data.files.length?'<div class="sleeve-empty">A back cover. A signed sleeve. That booklet you always lose.<br>Add the pieces that make this copy yours.</div>':'')+'</section></div>';
    const text=$('#sleeve-text',el),save=$('#sleeve-save',el),discard=$('#sleeve-discard',el),add=$('#sleeve-add',el),file=$('#sleeve-file',el),state=$('#sleeve-state',el);
    const update=()=>{dirty=text.value!==data.notes;text.disabled=busy;save.disabled=!dirty||busy;discard.disabled=!dirty||busy;add.disabled=dirty||busy;$$('[data-sleeve-remove]',el).forEach(b=>b.disabled=dirty||busy);state.textContent=busy?'Saving…':dirty?'Unsaved changes · save or discard before changing attachments.':'Saved in Audarr’s configuration and included in configuration backups.';};
    text.oninput=update;discard.onclick=()=>{text.value=data.notes;update();};
    save.onclick=async()=>{if(busy)return;busy=true;update();try{data=await PUT('/album/'+album.id+'/sleeve',{notes:text.value,revision:data.revision});dirty=false;toast('Sleeve notes saved');}catch(e){toast(e.message,'err');}finally{busy=false;if(el.isConnected)update();}};
    add.onclick=()=>file.click();
    file.onchange=async()=>{
      const chosen=file.files[0];if(!chosen||busy)return;if(chosen.size>8*1024**2){toast('Choose an attachment smaller than 8 MB','err');file.value='';return;}
      busy=true;update();
      try{
        const encoded=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result).split(',')[1]);reader.onerror=()=>reject(Error('Could not read this file'));reader.readAsDataURL(chosen);});
        data=await POST('/album/'+album.id+'/sleeve',{name:chosen.name,data:encoded,revision:data.revision});if(el.isConnected)draw();toast('Added to the sleeve');
      }catch(e){toast(e.message,'err');}finally{busy=false;if(el.isConnected){file.value='';const input=$('#sleeve-text',el);input.dispatchEvent(new Event('input'));}}
    };
    $$('[data-sleeve-remove]',el).forEach(button=>button.onclick=async()=>{
      if(!await confirmBox('Remove sleeve attachment?','This removes the copy stored in Audarr. Your original uploaded file and music stay untouched. Configuration backups may contain earlier copies.','Remove attachment',true))return;
      busy=true;update();try{data=await DEL('/album/'+album.id+'/sleeve/'+button.dataset.sleeveRemove,{revision:data.revision});if(el.isConnected)draw();}
      catch(e){toast(e.message,'err');}finally{busy=false;if(el.isConnected)$('#sleeve-text',el).dispatchEvent(new Event('input'));}
    });
  };draw();
}

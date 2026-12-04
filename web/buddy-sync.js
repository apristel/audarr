/* Explicit, per-connection subscriptions. Source removals never delete local music. */
async function buddySyncSettings(buddy,previous,onBack){
  const policy=await GET('/buddies/'+buddy.id+'/sync');
  if(previous&&!previous.isConnected)return;
  const open=()=>modal('BuddySync · '+esc(buddy.name),'<p class="eyebrow">KEEP THE MUSIC COMING</p><p>Automatically copy new shared music into your library. Your existing songs stay, even if your buddy removes theirs. Disabling BuddySync stops future checks; copies already queued remain in Activity.</p><label class="chk"><input type="checkbox" id="buddy-sync-enabled" '+(policy.enabled?'checked':'')+'> Enable BuddySync with '+esc(buddy.name)+'</label><section class="section"><label for="buddy-sync-scope">What should stay in sync?</label><select id="buddy-sync-scope"><option value="all" '+(policy.scope==='all'?'selected':'')+'>All artists this buddy shares, including new artists</option><option value="artists" '+(policy.scope==='artists'?'selected':'')+'>Only artists I choose</option></select><div id="buddy-sync-artists"><p class="muted small">'+policy.artist_ids.length+' artists selected</p><button class="btn" id="buddy-sync-load-artists">Choose shared artists…</button><div id="buddy-sync-artist-list"></div></div><label for="buddy-sync-interval">Check for additions</label><select id="buddy-sync-interval">'+[[15,'Every 15 minutes'],[60,'Every hour'],[360,'Every 6 hours'],[1440,'Every day']].map(([n,label])=>'<option value="'+n+'" '+(policy.interval_min===n?'selected':'')+'>'+label+'</option>').join('')+'</select></section>'+buddyDestination()+'<div class="notice">Only available songs that match your local tracklist are copied. Edition conflicts are reported. No indexer searches start.</div><p id="buddy-sync-status" class="muted" role="status">'+esc(policy.status||'Not enabled')+'</p>',{cls:'wide',footer:(onBack?'<button class="btn" id="buddy-sync-back">Back to sharing</button>':'')+'<button class="btn" data-close>Close</button><button class="btn" id="buddy-sync-check" '+(!policy.enabled?'disabled':'')+'>Check now</button><button class="btn primary" id="buddy-sync-save">Save BuddySync</button>'});
  const m=advanceModal(previous,open);
  if(onBack)$('#buddy-sync-back',m).onclick=()=>advanceModal(m,onBack);
  const selected=new Set(policy.artist_ids),settings=policy.settings||{};
  for(const key of ['root_folder_id','quality_profile_id','metadata_profile_id','upgrades']){const field=$('[name="'+key+'"]',m);if(field&&settings[key]!=null){if(field.type==='checkbox')field.checked=!!settings[key];else field.value=settings[key];}}
  const scope=$('#buddy-sync-scope',m);scope.onchange=()=>$('#buddy-sync-artists',m).hidden=scope.value!=='artists';scope.onchange();
  $('#buddy-sync-load-artists',m).onclick=async e=>{
    const button=e.currentTarget;button.disabled=true;
    try{
      const rows=[];let page=1;while(true){const r=await GET('/buddies/'+buddy.id+'/catalog?page='+page);if(!m.isConnected)return;rows.push(...r.records);if(rows.length>=r.total)break;if(!r.records.length||rows.length>10000)throw Error('Could not load a complete artist list. Try again.');page++;}
      $('#buddy-sync-artist-list',m).innerHTML='<input type="search" id="buddy-sync-filter" placeholder="Filter shared artists…" aria-label="Filter shared artists"><div class="buddy-artist-picker">'+rows.map(a=>'<label class="chk" data-sync-name="'+esc(a.name.toLowerCase())+'"><input type="checkbox" data-sync-artist="'+a.id+'" '+(selected.has(a.id)?'checked':'')+'> '+esc(a.name)+'</label>').join('')+'</div>';
      $$('[data-sync-artist]',m).forEach(input=>input.onchange=()=>input.checked?selected.add(+input.dataset.syncArtist):selected.delete(+input.dataset.syncArtist));
      $('#buddy-sync-filter',m).oninput=e=>$$('[data-sync-name]',m).forEach(row=>row.hidden=!row.dataset.syncName.includes(e.target.value.toLowerCase()));
    }catch(error){$('#buddy-sync-status',m).textContent=error.message;}finally{button.disabled=false;}
  };
  $('#buddy-sync-save',m).onclick=async e=>{
    const button=e.currentTarget;button.disabled=true;
    try{
      const enabled=$('#buddy-sync-enabled',m).checked;
      const result=await PUT('/buddies/'+buddy.id+'/sync',enabled?{enabled,scope:scope.value,artist_ids:[...selected],interval_min:+$('#buddy-sync-interval',m).value,settings:readForm($('.body',m))}:{enabled:false});
      $('#buddy-sync-status',m).textContent=enabled?'Saved. New shared music will copy automatically at the next scheduled check.':result.status;
      $('#buddy-sync-check',m).disabled=!enabled;toast(enabled?'BuddySync enabled':'BuddySync paused');
    }catch(error){$('#buddy-sync-status',m).textContent=error.message;}finally{button.disabled=false;}
  };
  $('#buddy-sync-check',m).onclick=async e=>{
    const button=e.currentTarget;button.disabled=true;
    try{const job=await POST('/buddies/'+buddy.id+'/sync/check');$('#buddy-sync-status',m).textContent='Checking shared albums. Copies appear in Activity.';watchCommand(job.id,'BuddySync',async()=>{if(!m.isConnected)return;const r=await GET('/buddies/'+buddy.id+'/sync');$('#buddy-sync-status',m).textContent=r.status;button.disabled=false;});}
    catch(error){$('#buddy-sync-status',m).textContent=error.message;button.disabled=false;}
  };
}

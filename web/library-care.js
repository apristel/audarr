/* Library care uses the existing album dialogs and never repairs files silently. */
page(/^\/library-health$/, async (match,el) => {
  if(el._careStop)el._careStop();
  el.classList.add('page');
  let category='',term='',offset=0,stopped=false,timer,request=0;
  el._careStop=()=>{stopped=true;clearTimeout(timer);};
  el.innerHTML='<header class="care-heading"><div><p class="eyebrow">YOUR COLLECTION, IN GOOD SHAPE</p><h1>Library health</h1><p class="muted">Find gaps, check files, and tidy the details. You decide what changes.</p></div><button class="btn primary" id="health-scan">'+icon('refresh',16)+' Check library</button></header><div id="care-report" aria-live="polite"></div>';
  const load=async()=>{
    const seq=++request;
    try {
      const r=await GET('/library/health?category='+encodeURIComponent(category)+'&term='+encodeURIComponent(term)+'&offset='+offset);
      if(stopped||!el.isConnected||seq!==request)return;
      $('#health-scan',el).disabled=!!r.scan;
      $('#health-scan',el).textContent=r.scan?'Checking library…':'Check library';
      $('#care-report',el).innerHTML=(!r.checked_at?'<div class="section"><h2>A little care goes a long way</h2><p>Check albums already in your library for unavailable files, incomplete tracklists, missing covers, stored tags and possible duplicates.</p><p class="muted">This is a read-only review. It won’t download, rename or delete music.</p></div>':
        '<p class="muted small">Last checked '+esc(new Date(r.checked_at*1000).toLocaleString())+' · '+r.albums_checked+' albums · '+r.files_checked+' file records</p><div class="care-cards">'+Object.entries(r.categories).map(([key,label])=>'<button class="care-card '+(key===category?'selected':'')+'" data-care-category="'+key+'"><strong>'+Number(r.counts?.[key]||0)+'</strong><span>'+esc(label)+'</span></button>').join('')+'</div><p class="muted small">'+esc(r.scope)+'</p>'+(r.truncated?'<div class="notice warn">Showing the first 10,000 findings. Counts include all findings; review these and check again.</div>':'')+
        '<div class="row care-filter"><label for="care-term">Filter findings</label><input id="care-term" type="search" value="'+esc(term)+'" placeholder="Artist, album or file…"><button class="btn" id="care-apply">Filter</button><button class="btn" id="care-clear">Show all</button></div>'+
        '<div class="care-findings">'+(r.records.length?r.records.map(row=>'<article class="care-finding"><div class="grow"><span class="pill">'+esc(r.categories[row.category])+'</span><h3>'+esc([row.artist,row.album].filter(Boolean).join(' · ')||'Library storage')+'</h3><p>'+esc(row.message)+'</p>'+(row.path?'<details><summary>File location</summary><p class="path">'+esc(row.path)+'</p></details>':'')+'</div>'+(row.album_id?'<button class="btn" data-care-album="'+row.album_id+'" data-care-tab="'+(row.category==='edition'?'release':'tracks')+'">Review album</button>':'<a class="btn" href="#/settings/media">Check root folders</a>')+'</article>').join(''):'<div class="empty">'+icon('ok',32)+'<h2>'+(Object.values(r.counts||{}).some(Number)?'No findings in this view':'Looking good')+'</h2><p>No items need attention in this view.</p></div>')+'</div><div class="row"><button class="btn" id="care-prev" '+(!offset?'disabled':'')+'>Previous</button><span>'+r.total+' findings</span><button class="btn" id="care-next" '+(offset+100>=r.total?'disabled':'')+'>Next</button></div>');
      $$('[data-care-category]',el).forEach(button=>button.onclick=()=>{category=category===button.dataset.careCategory?'':button.dataset.careCategory;offset=0;load();});
      $$('[data-care-album]',el).forEach(button=>button.onclick=()=>albumModal(+button.dataset.careAlbum,button.dataset.careTab));
      if(r.checked_at){
        $('#care-apply',el).onclick=()=>{term=$('#care-term',el).value;offset=0;load();};
        $('#care-term',el).onkeydown=e=>{if(e.key==='Enter')$('#care-apply',el).click();};
        $('#care-clear',el).onclick=()=>{term='';category='';offset=0;load();};
        $('#care-prev',el).onclick=()=>{offset=Math.max(0,offset-100);load();};
        $('#care-next',el).onclick=()=>{offset+=100;load();};
      }
      clearTimeout(timer);if(r.scan)timer=setTimeout(load,2500);
      if(r.last_scan?.status==='failed')$('#care-report',el).insertAdjacentHTML('afterbegin','<div class="notice err">The last check did not finish: '+esc(r.last_scan.message||'Try checking again.')+'</div>');
    }catch(error){if(!stopped&&seq===request)$('#care-report',el).innerHTML='<div class="notice err">'+esc(error.message)+'</div>';}
  };
  $('#health-scan',el).onclick=async()=>{try{await POST('/library/health/scan');await load();}catch(e){toast(e.message,'err');}};
  await load();return()=>{stopped=true;clearTimeout(timer);};
});

const EDITION_CHOICES={any:'Any edition',standard:'Standard / no special label',remaster:'Remastered',deluxe:'Deluxe / expanded',anniversary:'Anniversary',live:'Live',mono:'Mono',stereo:'Stereo'};
function careAlbumEdition(m,al){
  let pref={prefer:'any',strict:false};try{pref=typeof al.edition_policy==='string'?JSON.parse(al.edition_policy):al.edition_policy||pref;}catch{}
  const rels=al.releases||[],current=rels.find(r=>r.mbid===al.release_mbid);
  $('#altab',m).innerHTML='<section class="section"><p class="eyebrow">WHAT YOU WANT TO FIND</p><h3>Download edition preference</h3><p class="muted">Used for future automatic and interactive searches. It doesn’t change your files or expected tracklist.</p><div class="row"><label for="edition-prefer">Prefer</label><select id="edition-prefer">'+Object.entries(EDITION_CHOICES).map(([id,label])=>'<option value="'+id+'" '+(pref.prefer===id?'selected':'')+'>'+esc(label)+'</option>').join('')+'</select><button class="btn primary" id="edition-save">Save preference</button></div><label class="chk"><input type="checkbox" id="edition-strict" '+(pref.strict?'checked':'')+'> Require this edition label for automatic selection</label><p class="muted small">Edition labels come from release names, not audio analysis. An unlabeled release cannot be confirmed as an original mastering.</p><p id="edition-saved" role="status"></p></section><section class="section"><p class="eyebrow">HOW YOUR FILES ARE MATCHED</p><h3>Expected tracklist</h3><p>Current: '+esc(current?[current.disambiguation||current.title,current.date,current.country,current.format,current.tracks+' songs'].filter(Boolean).join(' · '):al.track_count+' songs')+'</p><p class="muted">Choose the edition that matches your copy. Preview the change first; music files stay where they are.</p>'+
    (rels.length?'<div class="row"><input type="search" id="edition-filter" placeholder="Filter editions: deluxe, CD, country…" aria-label="Filter editions"></div><div class="tablewrap"><table class="t"><thead><tr><th></th><th>Edition</th><th>Date / country</th><th>Format</th><th>Songs</th></tr></thead><tbody>'+rels.map(r=>'<tr data-edition-row><td><input type="radio" name="rel" value="'+esc(r.mbid)+'" aria-label="'+esc([r.title,r.disambiguation,r.date,r.country,r.format,r.tracks+' songs'].filter(Boolean).join(' · '))+'" '+(r.mbid===al.release_mbid?'checked':'')+'></td><td>'+esc(r.title)+'<div class="muted small">'+esc(r.disambiguation||'No special edition label')+(r.mbid===al.release_mbid?' · Current':'')+'</div></td><td>'+esc([r.date,r.country].filter(Boolean).join(' · '))+'</td><td>'+esc(r.format)+'</td><td>'+r.tracks+'</td></tr>').join('')+'</tbody></table></div><button class="btn primary" data-act="rel-set">Preview selected tracklist</button>':'<p class="muted">No editions cached yet. Refresh & scan the artist to load them.</p>')+'</section>';
  $('#edition-save',m).onclick=async e=>{const button=e.currentTarget;button.disabled=true;try{const value=await PUT('/album/'+al.id+'/edition-preference',{prefer:$('#edition-prefer',m).value,strict:$('#edition-strict',m).checked});al.edition_policy=value;$('#edition-saved',m).textContent='Saved. Future searches will use this preference.';}catch(error){toast(error.message,'err');}finally{button.disabled=false;}};
  if(rels.length)$('#edition-filter',m).oninput=e=>{$$('[data-edition-row]',m).forEach(row=>row.hidden=!row.textContent.toLowerCase().includes(e.target.value.toLowerCase()));};
}

async function careSetEdition(button){
  const m=button.closest('.overlay'),pick=$('input[name=rel]:checked',m);if(!pick)return;
  if(pick.value===m._album.release_mbid){toast('This tracklist is already selected.');return;}
  button.disabled=true;
  try{
    const r=await GET('/album/'+m._album.id+'/edition-preview?release_mbid='+encodeURIComponent(pick.value));
    const yes=await confirmBox('Use this tracklist?', '<p>'+r.current_tracks+' → <b>'+r.new_tracks+' songs</b> · '+r.added+' added or changed · '+r.removed+' removed or changed</p><p>'+esc(r.message)+'</p><p>'+r.files+' existing file records will be re-matched. Songs absent from the new tracklist may appear under Other files.</p><details><summary>Preview songs</summary><ol>'+r.tracks.map(t=>'<li>'+esc(t.title)+'</li>').join('')+'</ol></details>','Use this tracklist');
    if(!yes||!m.isConnected)return;
    await PUT('/album/'+m._album.id+'/release',{release_mbid:pick.value});toast('Tracklist updated');closeModal(m);await albumModal(m._album.id,'release');refreshPage();
  }catch(error){toast(error.message,'err');}finally{button.disabled=false;}
}

function careSearchSummary(r){
  if(!r?.summary)return '';
  return '<section class="search-explanation section"><p class="eyebrow">WHY THESE RESULTS?</p><h3>'+esc(r.summary)+'</h3><p>'+r.results+' results · '+r.approved+' suitable'+(r.incomplete?' · Some sources were not fully checked':'')+'</p><p class="muted small">Quality ranks first. Edition preference breaks ties, followed by matching confidence, size, grabs and age. “Best suitable” is a recommendation; a download may still fail.</p><details><summary>Sources, queries and rejection counts</summary>'+r.attempts.map(a=>'<p class="small"><b>'+esc(a.indexer)+'</b> · '+esc([a.artist,a.album].filter(Boolean).join(' '))+' · offset '+(a.offset||0)+' · '+(a.returned??'?')+' results'+(a.rate_limited?' · rate limited':a.limited?' · more pages unavailable':'')+'</p>').join('')+Object.entries(r.rejection_counts||{}).map(([reason,n])=>'<p>'+n+' × '+esc(reason)+'</p>').join('')+'<a class="btn sm" href="#/settings/indexers" data-close>Indexer settings</a> <a class="btn sm" href="#/settings/profiles" data-close>Quality profiles</a></details></section>';
}
async function careSearchDetails(m,al){
  const box=$('#altab',m);box.innerHTML='<div class="loading">Loading the last search</div>';
  try{const r=await GET('/album/'+al.id+'/search-explanation');box.innerHTML=r.summary?'<p class="muted small">Last checked '+esc(new Date(r.checked_at*1000).toLocaleString())+' · '+esc(r.mode)+' search</p>'+careSearchSummary(r)+'<div class="care-findings">'+r.candidates.map(c=>'<article class="care-finding"><div><b>'+esc(c.title)+'</b><p class="muted small">'+esc(c.indexer)+' · '+esc(c.quality)+' · score '+c.score+'</p><p>'+c.reasons.map(esc).join('<br>')+'</p></div><span class="pill '+(c.approved?'ok':'')+'">'+(c.approved?'Suitable':'Rejected')+'</span></article>').join('')+'</div>':'<div class="empty"><h2>No saved search yet</h2><p>Your next automatic or interactive search will save its explanation here. Opening this tab does not contact indexers.</p></div>';}catch(e){box.innerHTML='<div class="notice err">'+esc(e.message)+'</div>';}
}

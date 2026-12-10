/* Optional provider results stay bound to the currently playing library file. */
'use strict';
const LYRICS={modal:null,request:0,cleanup:null,song:null,barCleanup:null,barRequest:0};

function playerLyricsClose() {
  ++LYRICS.request;
  if(LYRICS.cleanup){LYRICS.cleanup();LYRICS.cleanup=null;}
  if(LYRICS.modal){closeModal(LYRICS.modal);LYRICS.modal=null;}
}

function playerLyricsChanged() {
  const reopen=LYRICS.modal?.isConnected;
  playerLyricsClose();LYRICS.song=null;
  playerLyricsBar();
  if(reopen&&PLAYER.tracks.length)playerLyrics();
}

function playerLyricsData(track,refresh=false) {
  const key=PLAYER.generation+':'+track.id;
  if(refresh||LYRICS.song?.key!==key){
    const song={key,promise:GET('/extension-hooks/lyrics/'+track.id+(refresh?'?refresh=true':''))};LYRICS.song=song;
    song.promise.catch(()=>{if(LYRICS.song===song)LYRICS.song=null;});
  }
  return LYRICS.song.promise;
}

function lyricIndex(lines,seconds) {
  let lo=0,hi=lines.length;
  while(lo<hi){const mid=(lo+hi)>>1;if(lines[mid].time<=seconds)lo=mid+1;else hi=mid;}
  return lo-1;
}

async function playerLyricsBar() {
  const request=++LYRICS.barRequest;
  if(LYRICS.barCleanup){LYRICS.barCleanup();LYRICS.barCleanup=null;}
  const bar=PLAYER.root?$('#player-lyric-line',PLAYER.root):null;if(!bar)return;
  bar.hidden=true;bar.textContent='';bar.onclick=()=>playerLyrics();
  const track=PLAYER.tracks[PLAYER.index],generation=PLAYER.generation;if(!track)return;
  const current=()=>request===LYRICS.barRequest&&generation===PLAYER.generation;
  try {
    const data=await playerLyricsData(track);if(!current())return;
    const lines=data.lines||[];if(!lines.length)return;
    const tick=()=>{
      if(!current())return;
      const index=lyricIndex(lines,PLAYER.audio.currentTime);
      bar.textContent=index<0?'♫ · Lyrics start shortly':lines[index].text||'♪';bar.hidden=false;
    };
    const events=['timeupdate','seeked','loadedmetadata'];
    events.forEach(event=>PLAYER.audio.addEventListener(event,tick));
    LYRICS.barCleanup=()=>events.forEach(event=>PLAYER.audio.removeEventListener(event,tick));tick();
  }catch(_){/* Missing lyrics or a provider outage must never interrupt music. */}
}

async function playerLyrics(refresh=false) {
  const track=PLAYER.tracks[PLAYER.index];if(!track)return;
  playerLyricsClose();
  const request=++LYRICS.request,generation=PLAYER.generation;
  const m=modal('Lyrics','<p class="muted">'+esc(track.artist||PLAYER.album.artist)+' · '+esc(track.title)+'</p><div id="lyrics-content" role="status">Looking for lyrics…</div>',{cls:'lyrics-modal'});
  LYRICS.modal=m;
  const current=()=>m.isConnected&&request===LYRICS.request&&generation===PLAYER.generation;
  try {
    const data=await playerLyricsData(track,refresh);
    if(!current())return;
    const box=$('#lyrics-content',m),lines=data.lines||[];
    box.innerHTML=data.needs_plugin?'<p>'+esc(data.message)+'</p><a class="btn" href="#/plugins/browse" id="lyrics-plugins">Browse plugins</a>':
      data.instrumental?'<p class="lyrics-instrumental">Instrumental ♫</p>':
      lines.length?'<div class="lyrics-lines">'+lines.map((line,i)=>'<button class="lyrics-line" data-lyric="'+i+'">'+esc(line.text||'♪')+'</button>').join('')+'</div>':
      data.found?'<pre class="lyrics-plain">'+esc(data.text)+'</pre>':'<p class="muted">No lyrics found for this recording.</p>';
    box.innerHTML+='<div class="lyrics-tools"><span class="small muted">'+esc(data.source||'')+'</span>'+(!data.local&&!data.needs_plugin?'<button class="btn sm" id="lyrics-refresh">Try again</button>':'')+
      (data.can_save?'<button class="btn sm" id="lyrics-save">Save '+(lines.length?'.lrc':'lyrics')+' beside song</button>':'')+'</div>';
    if(refresh)playerLyricsBar();
    const plugins=$('#lyrics-plugins',m);if(plugins)plugins.onclick=()=>playerLyricsClose();
    const retry=$('#lyrics-refresh',m);if(retry)retry.onclick=()=>playerLyrics(true);
    const save=$('#lyrics-save',m);if(save)save.onclick=async()=>{
      save.disabled=true;
      try{const result=await POST('/extension-hooks/lyrics/'+track.id+'/save',{receipt:data.receipt});if(current()){save.textContent='Saved '+result.filename;toast('Lyrics saved beside this song');}}
      catch(e){if(current()){toast(e.message,'err');save.disabled=false;}}
    };
    const buttons=$$('[data-lyric]',m),list=$('.lyrics-lines',m);let active=-1,manualUntil=0;
    const pauseFollowing=()=>{manualUntil=Date.now()+5000;};
    const resume=()=>{manualUntil=0;if(buttons[active])buttons[active].classList.remove('active');active=-2;tick();};
    if(list)for(const event of ['wheel','touchstart','pointerdown','keydown'])list.addEventListener(event,pauseFollowing,{passive:true});
    buttons.forEach(button=>button.onclick=()=>{if(current()){PLAYER.audio.currentTime=lines[+button.dataset.lyric].time;resume();}});
    const tick=()=>{
      if(!current()){cleanup();return;}
      const index=lyricIndex(lines,PLAYER.audio.currentTime);
      if(index===active)return;
      if(buttons[active])buttons[active].classList.remove('active');active=index;
      if(buttons[active]){
        buttons[active].classList.add('active');
        if(list&&Date.now()>=manualUntil){
          const offset=buttons[active].getBoundingClientRect().top-list.getBoundingClientRect().top+list.scrollTop;
          list.scrollTo({top:Math.max(0,offset-list.clientHeight/2+buttons[active].offsetHeight/2),behavior:'smooth'});
        }
      }
    };
    const cleanup=()=>{
      for(const event of ['timeupdate','seeked'])PLAYER.audio.removeEventListener(event,event==='seeked'?resume:tick);
      if(list)for(const event of ['wheel','touchstart','pointerdown','keydown'])list.removeEventListener(event,pauseFollowing);
    };
    if(lines.length){PLAYER.audio.addEventListener('timeupdate',tick);PLAYER.audio.addEventListener('seeked',resume);LYRICS.cleanup=cleanup;tick();}
    // Modal dismissal also removes the audio listener while playback is paused.
    const observer=new MutationObserver(()=>{if(!m.isConnected){cleanup();observer.disconnect();if(LYRICS.modal===m)LYRICS.modal=null;}});
    observer.observe(document.body,{childList:true,subtree:true});
    const previous=LYRICS.cleanup;LYRICS.cleanup=()=>{if(previous)previous();observer.disconnect();};
  }catch(e){if(current())$('#lyrics-content',m).textContent=e.message;}
}

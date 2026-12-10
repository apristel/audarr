/* Optional provider results stay bound to the currently playing library file. */
'use strict';
const LYRICS={modal:null,request:0,cleanup:null};

function playerLyricsChanged() {
  ++LYRICS.request;
  if(LYRICS.cleanup){LYRICS.cleanup();LYRICS.cleanup=null;}
  if(LYRICS.modal){closeModal(LYRICS.modal);LYRICS.modal=null;}
}

async function playerLyrics(refresh=false) {
  const track=PLAYER.tracks[PLAYER.index];if(!track)return;
  playerLyricsChanged();
  const request=++LYRICS.request,generation=PLAYER.generation;
  const m=modal('Lyrics','<p class="muted">'+esc(PLAYER.album.artist)+' · '+esc(track.title)+'</p><div id="lyrics-content" role="status">Looking for lyrics…</div>',{cls:'lyrics-modal'});
  LYRICS.modal=m;
  const current=()=>m.isConnected&&request===LYRICS.request&&generation===PLAYER.generation;
  try {
    const data=await GET('/extension-hooks/lyrics/'+track.id+(refresh?'?refresh=true':''));
    if(!current())return;
    const box=$('#lyrics-content',m),lines=data.lines||[];
    box.innerHTML=data.needs_plugin?'<p>'+esc(data.message)+'</p><a class="btn" href="#/plugins/browse" id="lyrics-plugins">Browse plugins</a>':
      data.instrumental?'<p class="lyrics-instrumental">Instrumental ♫</p>':
      lines.length?'<div class="lyrics-lines">'+lines.map((line,i)=>'<button class="lyrics-line" data-lyric="'+i+'">'+esc(line.text||'♪')+'</button>').join('')+'</div>':
      data.found?'<pre class="lyrics-plain">'+esc(data.text)+'</pre>':'<p class="muted">No lyrics found for this recording.</p>';
    box.innerHTML+='<div class="lyrics-tools"><span class="small muted">'+esc(data.source||'')+'</span>'+(!data.local&&!data.needs_plugin?'<button class="btn sm" id="lyrics-refresh">Try again</button>':'')+
      (data.can_save?'<button class="btn sm" id="lyrics-save">Save '+(lines.length?'.lrc':'lyrics')+' beside song</button>':'')+'</div>';
    const plugins=$('#lyrics-plugins',m);if(plugins)plugins.onclick=()=>playerLyricsChanged();
    const retry=$('#lyrics-refresh',m);if(retry)retry.onclick=()=>playerLyrics(true);
    const save=$('#lyrics-save',m);if(save)save.onclick=async()=>{
      save.disabled=true;
      try{const result=await POST('/extension-hooks/lyrics/'+track.id+'/save',{receipt:data.receipt});if(current()){save.textContent='Saved '+result.filename;toast('Lyrics saved beside this song');}}
      catch(e){if(current()){toast(e.message,'err');save.disabled=false;}}
    };
    const buttons=$$('[data-lyric]',m);let active=-1;
    buttons.forEach(button=>button.onclick=()=>{if(current())PLAYER.audio.currentTime=lines[+button.dataset.lyric].time;});
    const tick=()=>{
      if(!current()){cleanup();return;}
      let index=-1;for(let i=0;i<lines.length&&lines[i].time<=PLAYER.audio.currentTime;i++)index=i;
      if(index===active)return;
      if(buttons[active])buttons[active].classList.remove('active');active=index;
      if(buttons[active])buttons[active].classList.add('active');
    };
    const cleanup=()=>PLAYER.audio.removeEventListener('timeupdate',tick);
    if(lines.length){PLAYER.audio.addEventListener('timeupdate',tick);LYRICS.cleanup=cleanup;tick();}
    // Modal dismissal also removes the audio listener while playback is paused.
    const observer=new MutationObserver(()=>{if(!m.isConnected){cleanup();observer.disconnect();if(LYRICS.modal===m)LYRICS.modal=null;}});
    observer.observe(document.body,{childList:true,subtree:true});
    const previous=LYRICS.cleanup;LYRICS.cleanup=()=>{if(previous)previous();observer.disconnect();};
  }catch(e){if(current())$('#lyrics-content',m).textContent=e.message;}
}

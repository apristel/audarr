/* One browser player, retained while pages and album dialogs change. */
'use strict';
const PLAYER = {album:null, tracks:[], index:0, request:0, generation:0, audio:null, root:null};

function playerInit() {
  if (PLAYER.root) return;
  const root = document.createElement('section');
  root.id = 'music-player'; root.hidden = true; root.setAttribute('aria-label','Music player');
  root.innerHTML = '<img id="player-cover" alt=""><div class="player-info"><b id="player-title"></b><span id="player-album"></span><span id="player-state" role="status"></span><button id="player-lyric-line" class="player-lyric-line" hidden title="Open full lyrics" aria-label="Open full lyrics"></button></div>' +
    '<div class="player-transport"><button class="iconbtn" id="player-prev" aria-label="Previous track">&#9664;</button><audio id="player-audio" controls preload="metadata" aria-label="Audio playback"></audio><button class="iconbtn" id="player-next" aria-label="Next track">&#9654;</button></div>' +
    '<button class="iconbtn" id="player-lyrics" aria-label="Show lyrics" title="Lyrics">♫</button><button class="iconbtn" id="player-queue" aria-label="Show play queue">' + icon('list') + '</button><button class="iconbtn" id="player-close" aria-label="Stop playback">' + icon('x') + '</button>';
  document.body.appendChild(root); PLAYER.root = root; PLAYER.audio = $('#player-audio',root);
  $('#player-prev',root).onclick = () => {
    if (PLAYER.audio.currentTime > 3) PLAYER.audio.currentTime = 0;
    else if (PLAYER.index > 0) playerLoad(PLAYER.index-1);
  };
  $('#player-next',root).onclick = () => playerLoad(PLAYER.index+1);
  $('#player-close',root).onclick = playerStop;
  $('#player-queue',root).onclick = playerQueue;
  $('#player-lyrics',root).onclick = () => playerLyrics();
  PLAYER.audio.onended = () => {
    if (PLAYER.index+1 < PLAYER.tracks.length) playerLoad(PLAYER.index+1);
    else $('#player-state',root).textContent = 'Finished';
  };
  PLAYER.audio.onplaying = () => { $('#player-state',root).textContent = (PLAYER.index+1)+' of '+PLAYER.tracks.length; };
  PLAYER.audio.onwaiting = () => { $('#player-state',root).textContent = 'Buffering…'; };
  PLAYER.audio.onerror = () => {
    if (!PLAYER.tracks.length) return;
    $('#player-state',root).textContent = 'Unable to play this file. It may be unavailable or unsupported by this browser.';
  };
  $('#player-cover',root).onerror = e => { e.target.style.visibility = 'hidden'; };
}

function playerStop() {
  ++PLAYER.request; ++PLAYER.generation;
  if (PLAYER.audio) { PLAYER.audio.pause(); PLAYER.audio.removeAttribute('src'); PLAYER.audio.load(); }
  PLAYER.tracks = []; PLAYER.album = null;
  if (typeof playerLyricsChanged === 'function') playerLyricsChanged();
  if (PLAYER.root) PLAYER.root.hidden = true;
  document.body.classList.remove('has-player');
  if (navigator.mediaSession) { navigator.mediaSession.metadata = null; navigator.mediaSession.playbackState = 'none'; }
}

async function playerStart(alid, tid) {
  const request = ++PLAYER.request;
  const album = await GET('/playback/album/'+Number(alid));
  if (request !== PLAYER.request) return;
  if (!album.tracks.length) throw new Error('No playable library files were found for this album.');
  let index = 0;
  if (tid !== undefined) {
    index = album.tracks.findIndex(t => t.id === Number(tid));
    if (index < 0) throw new Error('This song is no longer available in your library.');
    // A track Play button plays that song only; Play album creates an album queue.
    album.tracks = [album.tracks[index]]; index = 0;
  }
  playerInit(); PLAYER.album = album; PLAYER.tracks = album.tracks;
  PLAYER.root.hidden = false; document.body.classList.add('has-player');
  playerLoad(index);
}

function playerLoad(index) {
  if (index < 0 || index >= PLAYER.tracks.length) return;
  const generation = ++PLAYER.generation;
  PLAYER.index = index;
  const track = PLAYER.tracks[index], album = PLAYER.album, root = PLAYER.root, audio = PLAYER.audio;
  if (typeof playerLyricsChanged === 'function') playerLyricsChanged();
  audio.pause();
  $('#player-title',root).textContent = track.title;
  const artist=track.artist||album.artist,albumTitle=track.album||album.title,albumId=track.album_id||album.id;
  $('#player-album',root).textContent = artist+' · '+albumTitle;
  $('#player-state',root).textContent = 'Loading…';
  const cover = $('#player-cover',root); cover.style.visibility = 'visible'; cover.src = B+'/api/v1/mediacover/album/'+albumId+'?art=2';
  $('#player-prev',root).disabled = false;
  $('#player-next',root).disabled = index+1 >= PLAYER.tracks.length;
  audio.src = B+'/api/v1/playback/track/'+track.id+'/stream';
  audio.load();
  const promise = audio.play();
  if (promise) promise.catch(error => {
    if (generation !== PLAYER.generation || error.name === 'AbortError') return;
    $('#player-state',root).textContent = error.name === 'NotAllowedError' ? 'Press Play to start listening.' : 'Unable to play this file. Try another track or browser.';
  });
  if (navigator.mediaSession && typeof MediaMetadata !== 'undefined') {
    navigator.mediaSession.metadata = new MediaMetadata({title:track.title,artist,album:albumTitle});
    for (const [action,fn] of Object.entries({play:()=>audio.play().catch(()=>{}),pause:()=>audio.pause(),previoustrack:()=>$('#player-prev',root).click(),nexttrack:()=>playerLoad(PLAYER.index+1),stop:playerStop})) {
      try { navigator.mediaSession.setActionHandler(action,fn); } catch (_) {}
    }
  }
}

async function playerStartMix(ids,name,startTid) {
  const request=++PLAYER.request;
  const mix=await POST('/playback/mixtape',{track_ids:ids,name});
  if(request!==PLAYER.request)return;
  const index=startTid===undefined?0:mix.tracks.findIndex(t=>t.id===startTid);
  if(index<0)throw Error('This song is no longer available. Reload the mixtape.');
  playerInit();PLAYER.album=mix;PLAYER.tracks=mix.tracks;PLAYER.root.hidden=false;document.body.classList.add('has-player');playerLoad(index);
  if(mix.missing_count)toast(mix.missing_count+' unavailable songs skipped','warn');
}

function playerQueue() {
  if (!PLAYER.tracks.length) return;
  const album = PLAYER.album;
  const m = modal('Play queue', '<p class="muted">'+esc(album.artist)+' · '+esc(album.title)+'</p><div class="player-queue-list">'+PLAYER.tracks.map((t,i)=>'<button class="btn'+(i===PLAYER.index?' primary':'')+'" data-play-index="'+i+'"><span>'+ (i+1) +'. '+esc(t.title)+'</span><span class="muted small">'+dur(t.duration)+'</span></button>').join('')+'</div>');
  $$('[data-play-index]',m).forEach(button => button.onclick = () => {
    if (PLAYER.album === album) playerLoad(Number(button.dataset.playIndex));
    closeModal(m);
  });
}

ACT['play-album'] = button => playerStart(button.dataset.id);
ACT['play-track'] = button => playerStart(button.dataset.album, button.dataset.id);

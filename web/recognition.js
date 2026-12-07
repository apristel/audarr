/* Record only while the Identify Song dialog is listening. */
'use strict';

ACT['identify-song'] = async () => {
  const controller = new AbortController();
  const m = modal('Identify song',
    '<p>Keep the music playing near your microphone while Audarr listens. SongRec sends an audio fingerprint to Shazam to find a match.</p>' +
    '<div class="recognition-visual" data-recognition-visual aria-hidden="true" hidden><div class="recognition-wave">' +
    '<i></i>'.repeat(9) + '</div></div><p class="recognition-status muted" role="status"></p><div class="recognition-result"></div>' +
    '<div class="notice info" data-mic-help hidden><div>' +
    '<p>Open Audarr in your regular browser and tap the mic, then Listen. Matches saved there will appear in History here.</p>' +
    '<button type="button" class="btn sm" data-copy-browser-link>Copy Audarr link</button>' +
    '<input type="url" data-browser-link aria-label="Audarr browser link" readonly hidden></div></div>', {
      footer: '<button class="btn" data-close>Close</button><button class="btn primary" data-listen disabled>Listen</button>',
      headerRight: '<button class="btn sm" data-song-history>History</button>',
      onClose: () => controller.abort(),
    });
  const status = $('.recognition-status', m);
  const result = $('.recognition-result', m);
  const visual = $('[data-recognition-visual]', m);
  const listen = $('[data-listen]', m);
  const historyButton = $('[data-song-history]', m);
  const micHelp = $('[data-mic-help]', m);
  const copyLink = $('[data-copy-browser-link]', m);
  const browserLink = $('[data-browser-link]', m);
  browserLink.value = new URL(B + '/', location.origin).href;
  copyLink.onclick = async () => {
    try {
      await navigator.clipboard.writeText(browserLink.value);
      copyLink.textContent = 'Link copied';
    } catch {
      browserLink.hidden = false;
      browserLink.focus();
      browserLink.select();
    }
  };
  historyButton.onclick = () => {
    closeModal(m);
    recognitionHistory();
  };
  const installed = navigator.standalone || window.matchMedia('(display-mode: standalone)').matches;
  if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
    status.textContent = !window.isSecureContext
      ? 'Open Audarr over HTTPS to use your microphone.'
      : 'Microphone recording is unavailable here.';
    micHelp.hidden = !window.isSecureContext;
    return;
  }
  let captureSeconds;
  try {
    const {available, capture_seconds} = await GET('/music/identify');
    if (!m.isConnected) return;
    if (!available) {
      status.textContent = 'Song recognition requires FFmpeg and SongRec on the Audarr server.';
      return;
    }
    captureSeconds = capture_seconds || 15;
  } catch (error) {
    status.textContent = error.message;
    return;
  }

  listen.disabled = false;
  listen.onclick = async () => {
    listen.disabled = true;
    result.replaceChildren();
    micHelp.hidden = true;
    status.textContent = 'Waiting for microphone access…';
    const promptHint = setTimeout(() => {
      status.textContent = 'Still waiting for microphone access. If no permission prompt appears, try the regular browser.';
      micHelp.hidden = false;
    }, 8000);
    let countdown;
    const stopCountdown = () => clearInterval(countdown);
    controller.signal.addEventListener('abort', stopCountdown, {once: true});
    try {
      const clip = await recognitionRecord(controller.signal, captureSeconds * 1000, () => {
        clearTimeout(promptHint);
        micHelp.hidden = true;
        visual.hidden = false;
        visual.dataset.phase = 'listening';
        const until = performance.now() + captureSeconds * 1000;
        const tick = () => {
          const seconds = Math.max(1, Math.ceil((until - performance.now()) / 1000));
          status.textContent = 'Listening… ' + seconds + 's remaining';
        };
        tick();
        countdown = setInterval(tick, 250);
      });
      stopCountdown();
      visual.dataset.phase = 'matching';
      status.textContent = 'Finding the song…';
      const response = await fetch(B + '/api/v1/music/identify', {
        method: 'POST', credentials: 'same-origin', body: clip,
        headers: {'Content-Type': clip.type, 'Accept': 'application/json'}, signal: controller.signal,
      });
      if (response.status === 401) {
        location.href = B + '/login';
        return;
      }
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.error || 'Song recognition is unavailable. Try again.');
      if (controller.signal.aborted) return;
      recognitionResult(m, result, data);
      status.textContent = data.track ? 'Song identified.' : 'No match. Try a louder or clearer part of the song.';
    } catch (error) {
      if (controller.signal.aborted) return;
      const blocked = ['NotAllowedError', 'SecurityError'].includes(error.name);
      if (blocked) {
        status.textContent = installed ? 'The installed app was denied microphone access.'
          : 'Microphone access was denied. Check the microphone permission for this site and for your browser.';
      } else {
        status.textContent = error.name === 'NotFoundError' ? 'No microphone was found.' :
          error.name === 'NotReadableError' ? 'The microphone is unavailable. Close other apps using it and try again.' : error.message;
      }
      micHelp.hidden = !(blocked || error.name === 'NotSupportedError');
    } finally {
      clearTimeout(promptHint);
      stopCountdown();
      visual.hidden = true;
      controller.signal.removeEventListener('abort', stopCountdown);
      if (m.isConnected) {
        listen.disabled = false;
        listen.textContent = 'Listen again';
      }
    }
  };
};

function recognitionHistory() {
  const path = '/music/identify/history';
  const m = modal('Song history',
    '<div data-history-list><ul class="recognition-history"></ul>' +
    '<p data-history-status class="recognition-status muted" role="status"></p>' +
    '<button class="btn" data-history-more hidden>Show more</button></div>' +
    '<div data-history-detail hidden><button class="btn sm" data-history-back>Back to history</button>' +
    '<div data-saved-result></div></div>', {
      footer: '<button class="btn" data-close>Close</button><button class="btn primary" data-identify-new>Identify a song</button>',
    });
  const list = $('[data-history-list]', m);
  const detail = $('[data-history-detail]', m);
  const status = $('[data-history-status]', m);
  const more = $('[data-history-more]', m);
  const back = $('[data-history-back]', m);
  const rows = $('.recognition-history', m);
  let cursor = null;
  let selected;

  $('[data-identify-new]', m).onclick = () => {
    closeModal(m);
    ACT['identify-song']();
  };
  back.onclick = () => {
    detail.hidden = true;
    list.hidden = false;
    selected.focus();
  };

  function open(entry, button) {
    selected = button;
    recognitionResult(m, $('[data-saved-result]', m), {track: entry});
    detail.hidden = false;
    list.hidden = true;
    back.focus();
  }

  async function load() {
    more.disabled = true;
    status.textContent = 'Loading song history…';
    try {
      const {entries, next} = await GET(path + (cursor ? '?before=' + encodeURIComponent(cursor) : ''));
      if (!m.isConnected) return;
      for (const entry of entries) {
        const row = document.createElement('li');
        row.innerHTML = '<button type="button" class="recognition-history-song"><span><strong>' + esc(entry.title) +
          '</strong><small class="muted">' + esc([entry.artist, entry.album].filter(Boolean).join(' · ')) +
          '</small></span><small class="muted">' + esc(new Date(entry.identified_at).toLocaleDateString()) +
          '</small></button>';
        row.firstElementChild.onclick = event => open(entry, event.currentTarget);
        rows.append(row);
      }
      cursor = next;
      more.hidden = !cursor;
      more.textContent = 'Show more';
      status.textContent = rows.children.length ? '' : 'Songs you identify will appear here.';
    } catch (error) {
      if (!m.isConnected) return;
      status.textContent = error.message;
      more.hidden = false;
      more.textContent = 'Retry';
    } finally {
      more.disabled = false;
    }
  }
  more.onclick = load;
  load();
}

async function recognitionRecord(signal, durationMs, onStart) {
  const stream = await navigator.mediaDevices.getUserMedia({audio: true});
  const release = () => stream.getTracks().forEach(track => track.stop());
  try {
    if (signal.aborted) throw signal.reason;
    // Leave the permission request plain and disable speech processing on the granted track.
    stream.getAudioTracks()[0]?.applyConstraints?.({
      echoCancellation: {ideal: false}, noiseSuppression: {ideal: false}, autoGainControl: {ideal: false},
    }).catch(() => {});
    const mime = ['audio/webm;codecs=opus', 'audio/mp4', 'audio/webm', 'audio/ogg;codecs=opus', 'audio/ogg']
      .find(type => MediaRecorder.isTypeSupported?.(type));
    const recorder = new MediaRecorder(stream, mime ? {mimeType: mime} : undefined);
    const parts = [];
    let timer;
    const abort = () => {
      if (recorder.state !== 'inactive') recorder.stop();
      release();
    };
    try {
      return await new Promise((resolve, reject) => {
        signal.addEventListener('abort', abort, {once: true});
        recorder.ondataavailable = event => { if (event.data.size) parts.push(event.data); };
        recorder.onerror = () => reject(new Error('Could not record audio from this microphone.'));
        recorder.onstop = () => {
          if (signal.aborted) return reject(signal.reason);
          if (!parts.length) return reject(new Error('No audio was recorded. Try again.'));
          const type = (parts[0].type || recorder.mimeType || mime || '').split(';')[0].trim().toLowerCase()
            .replace(/^video\/(mp4|webm)$/, 'audio/$1');
          if (!['audio/webm', 'audio/mp4', 'audio/ogg'].includes(type)) {
            return reject(new DOMException('This browser recorded an unsupported audio format.', 'NotSupportedError'));
          }
          resolve(new Blob(parts, {type}));
        };
        recorder.start();
        timer = setTimeout(abort, durationMs);
        onStart();
      });
    } finally {
      clearTimeout(timer);
      signal.removeEventListener('abort', abort);
    }
  } finally {
    release();
  }
}

function recognitionResult(m, container, {track}) {
  if (!track) return;
  const browsing = libraryOnly();
  container.innerHTML = '<div class="recognition-track"><strong>' + esc(track.title) + '</strong><span class="muted">' +
    esc([track.artist, track.album].filter(Boolean).join(' · ')) + '</span></div>' +
    '<div class="row wrap recognition-actions">' +
    '<button class="btn" data-recognition-add="artist">Add artist</button>' +
    '<button class="btn" data-recognition-add="album"' + (browsing ? ' disabled' : '') + '>Add album</button>' +
    '<button class="btn primary" data-recognition-add="song"' + (browsing ? ' disabled' : '') + '>Add song</button></div>' +
    (browsing ? '<p class="muted small">Album and song downloads are off in Library Only mode.</p>' : '');
  $$('[data-recognition-add]', container).forEach(button => {
    button.onclick = () => recognitionAdd(m, track, button.dataset.recognitionAdd);
  });
}

function recognitionKey(value) {
  return (value || '').normalize('NFKC').trim().toLowerCase();
}

function recognitionChooseSong(artist, track) {
  loadArtistSongs(artist, (songs, loading) => {
    const title = recognitionKey(track.title);
    const album = recognitionKey(track.album);
    const exact = songs.filter(song => recognitionKey(song.title) === title);
    const onAlbum = album ? exact.filter(song => recognitionKey(song.album) === album) : [];
    const candidates = onAlbum.length ? onAlbum : exact;
    const selectedIds = candidates.length === 1 ? [candidates[0].id] : [];
    const filter = songs.some(song => song.title.toLowerCase().includes(track.title.trim().toLowerCase())) ? track.title : '';
    advanceModal(loading, () => chooseSongs(songs, artist.name, {single: true, filter, selectedIds}));
  }, {title: 'Find ' + track.title, cancel: 'Cancel'});
}

function recognitionAdd(previous, track, mode) {
  const addAlbum = mode === 'album';
  const addSong = mode === 'song';
  const picker = modal('Find ' + esc(track.artist),
    '<form class="row recognition-artist-search" hidden><input type="search" aria-label="Artist name" required>' +
    '<button type="submit" class="btn">Search</button></form>' +
    '<p data-artist-lookup role="status"></p><div class="recognition-artist-matches"></div>', {
      footer: '<button class="btn" data-close>Back</button>',
    });
  const status = $('[data-artist-lookup]', picker);
  const form = $('.recognition-artist-search', picker);
  const name = $('input', form);
  name.value = track.artist;
  const results = $('.recognition-artist-matches', picker);
  let request = 0;
  const choose = artist => {
    closeModal(picker);
    closeModal(previous);
    if (!artist.in_library) {
      return addArtistModal(artist, {recognition: true, browseOnly: !addAlbum,
        albumChoice: addAlbum ? track.album : undefined,
        done: addSong ? added => recognitionChooseSong(added, track) : undefined});
    }
    const goToArtist = () => { location.hash = '#/artist/' + artist.in_library; };
    if (addAlbum) return artistDownloadChoices({id: artist.in_library, name: artist.name}, 'albums', goToArtist,
      {filter: track.album, suggestedAlbum: track.album, existingArtist: true});
    if (addSong) return recognitionChooseSong({id: artist.in_library, name: artist.name}, track);
    toast(artist.name + ' is already in your library.', 'info');
    goToArtist();
  };

  async function search(term, direct) {
    if (!term) return;
    const current = ++request;
    status.textContent = 'Looking up the artist…';
    results.replaceChildren();
    try {
      const artists = await GET('/artist/lookup?' + new URLSearchParams({term}));
      if (current !== request || !picker.isConnected) return;
      const exact = artists.filter(artist => [artist.name, artist.matched_alias].some(value => recognitionKey(value) === recognitionKey(term)));
      if (direct && exact.length === 1) return choose(exact[0]);
      status.textContent = artists.length ? 'Choose the artist that matches this song.' : 'No matching artist found.';
      results.innerHTML = artists.map((artist, index) =>
        '<button type="button" class="btn recognition-artist-match" data-artist-option="' + index + '">' +
        '<strong>' + esc(artist.name) + '</strong><small class="muted">' +
        esc([artist.disambiguation, artist.country, artist.begin ? 'Since ' + year(artist.begin) : '',
          artist.in_library ? 'In your library' : ''].filter(Boolean).join(' · ')) +
        '</small></button>').join('');
      $$('[data-artist-option]', results).forEach(button => {
        button.onclick = () => choose(artists[Number(button.dataset.artistOption)]);
      });
    } catch (error) {
      if (current === request && picker.isConnected) status.textContent = error.message;
    } finally {
      if (current === request && picker.isConnected) form.hidden = false;
    }
  }
  form.onsubmit = event => {
    event.preventDefault();
    search(name.value.trim(), false);
  };
  search(track.artist, true);
}

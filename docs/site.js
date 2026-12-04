'use strict';
(() => {
  const $ = selector => document.querySelector(selector);
  const all = selector => [...document.querySelectorAll(selector)];
  const guide = 'https://github.com/apristel/audarr/blob/main/docs/';
  const features = {
    organize: {
      chapter:'01 / A HOME FOR YOUR COLLECTION', title:'Turn a folder full of files<br>into <em>your library.</em>',
      description:'Maybe you’ve spent years collecting FLACs, ripping CDs, and moving folders between drives. Audarr helps you see what’s there, fix the names, and fill in the artwork.',
      points:['Import existing music and browse by artist or album.','Rename and organize files with your own naming rules.','Save album covers and embed artwork into supported tracks.'],
      note:'Just organizing? Library Only mode keeps download tools out of your way. Switch optional features on when you want them.',
      link:'library-only.md',linkText:'Explore Library Only mode',image:'screenshots/refresh/artist.png',alt:'Boston artist page showing six albums, audio quality and library completion',
      caption:'An artist’s collection: albums, editions, audio quality, file sizes and completion at a glance.',hint:'Explore the artist view',below:'One artist. Their albums. A clear view of what you have.'
    },
    listen: {
      chapter:'02 / PRESS PLAY. STAY A WHILE.',title:'Put on an album.<br><em>Keep exploring.</em>',
      description:'You came to tidy a few albums and rediscovered an old favorite. Hit Play on the album—or just that one track—and keep browsing.',
      points:['Play music already in your library from the web interface.','A persistent player follows you between pages.','Queue tracks, skip, seek and adjust the volume.'],
      note:'Playback uses the formats supported by your browser. Audarr plays your local files; it doesn’t stream audio from YouTube.',
      image:'screenshots/refresh/album.png',alt:'Boston album details with Play album and individual track play buttons',caption:'Open an album to play it, pick an individual track, inspect its files or change its cover art.',hint:'Look inside an album',below:'Your track list, cover art and playback in one place.'
    },
    youtube: {
      chapter:'03 / FROM LIKED TO LOVED',title:'Your favorites already<br>have <em>a head start.</em>',
      description:'That song you liked on the drive home shouldn’t disappear into an endless list. Connect with Google, bring in your music likes and playlists you own, and explore them in Audarr.',
      points:['Built-in Google-verified sign-in. No cookies or Google Cloud setup.','Browse songs and artists, review matches, and see what’s in your library.','Choose the music you want to add. Connecting or refreshing never starts a download.'],
      note:'Read-only access: Audarr cannot edit your Google playlists or post for you. Google’s API returns liked videos classified as music and owned playlists. Some saved playlists and song details require file import.',
      link:'song-selection-youtube-preview.md',linkText:'How connection and imports work',image:'screenshots/refresh/youtube.png',alt:'Connected read-only YouTube Music library with liked songs and artist matching controls',caption:'Your saved YouTube Music likes in Audarr. Browse, match artists and songs, then decide what belongs in your collection.',hint:'See your favorites in Audarr',below:'Google sign-in included. Your next steps are always your choice.'
    },
    discover: {
      chapter:'04 / FOLLOW YOUR TASTE',title:'Find your next<br><em>“where have you been?”</em>',
      description:'Love a particular band? Discover suggests related artists and a few paths you might not have tried. Start with your collection, add inspirations, or explore artists from saved playlists.',
      points:['See why an artist is being recommended.','Explore first, then decide whether to add them.','Use discovery without connecting YouTube.'],
      note:'Recommendations don’t start downloads. Discover is optional, and hidden by default in Library Only mode.',
      link:'discover.md',linkText:'See how discovery works',image:'screenshots/refresh/discover.png',alt:'Audarr Discover showing artist recommendations based on library and listening inspirations',caption:'Discover artists connected to the music you already enjoy, with explanations for each recommendation.',hint:'Explore Discover',below:'A starting point for a listening rabbit hole.'
    },
    collect: {
      chapter:'05 / YOUR COLLECTION, YOUR CALL',title:'The discography.<br>Or just <em>the good bit.</em>',
      description:'Want every studio album? Add an artist and monitor the lot. Only want a few albums—or one song you can’t get out of your head? Pick those instead.',
      points:['Automatic album searches follow your quality preferences.','Interactive search lets you compare releases and read rejection reasons.','Choose single or multiple songs to keep from a release.'],
      note:'Optional Usenet downloads need your own indexers and NZBGet or SABnzbd. A packed NZB may require downloading the full release; only your selected songs are imported.',
      image:'screenshots/tour-songs.jpg',alt:'Audarr song selection with individual track checkboxes and release review',caption:'Select tracks before reviewing releases. A packed release may need a full download; only selected songs are imported.',hint:'See song selection',below:'Full albums when you want them. Individual songs when you don’t.',width:1440,height:900
    },
    cd: {
      chapter:'06 / FROM THE SHELF TO THE SERVER',title:'Your old CDs.<br><em>A new lease on life.</em>',
      description:'Your music server is in a cupboard. Your laptop has a CD drive. Use the Audarr ripping station on that PC and send the finished album straight into your server’s library.',
      points:['Identify the disc through MusicBrainz Disc ID.','Correct drive read offset and verify supported discs with AccurateRip.','Encode to FLAC, tag the tracks, add artwork and import.'],
      note:'The Windows installer includes a local ripping station. Remote ripping uses the separate Audarr Ripper application and a compatible CD drive.',
      image:'screenshots/rip-cd.jpg',alt:'Audarr remote CD ripping interface with track verification and progress',caption:'The CD ripping view identifies your disc, tracks extraction progress and verifies tracks before importing.',hint:'See CD ripping',below:'The drive can be on your desk. The library can be on your server.',width:1919,height:1032
    }
  };
  const featureTabs = all('[data-feature]');
  const panel = $('#feature-panel');
  function chooseFeature(key, focus=false) {
    const f = features[key]; if (!f) return;
    featureTabs.forEach(tab => {const active = tab.dataset.feature === key;tab.setAttribute('aria-selected',String(active));tab.tabIndex=active?0:-1;if(active&&focus)tab.focus();});
    panel.setAttribute('aria-labelledby','tab-'+key);
    // All content comes from the static feature descriptions above.
    panel.innerHTML='<div class="feature-copy"><span class="chapter">'+f.chapter+'</span><h3>'+f.title+'</h3><p>'+f.description+'</p><ul>'+f.points.map(p=>'<li>'+p+'</li>').join('')+'</ul><p class="feature-footnote">'+f.note+'</p>'+(f.link?'<a class="inline-link" href="'+guide+f.link+'">'+f.linkText+' ↗</a>':'')+'</div><figure><a class="screenshot screen-frame" href="'+f.image+'"><img src="'+f.image+'" width="'+(f.width||1919)+'" height="'+(f.height||975)+'" alt="'+f.alt+'"><span class="image-hint">'+f.hint+' <span aria-hidden="true">⤢</span></span></a><figcaption>'+f.below+'</figcaption></figure>';
    panel.querySelector('.screenshot').dataset.caption=f.caption;
  }
  featureTabs.forEach(tab=>tab.addEventListener('click',()=>chooseFeature(tab.dataset.feature)));
  all('[data-open-feature]').forEach(link=>link.addEventListener('click',()=>chooseFeature(link.dataset.openFeature)));
  function arrowTabs(tabs, callback) {
    tabs.forEach((tab,index)=>tab.addEventListener('keydown',event=>{
      let next;
      if(event.key==='ArrowRight')next=(index+1)%tabs.length;
      else if(event.key==='ArrowLeft')next=(index-1+tabs.length)%tabs.length;
      else if(event.key==='Home')next=0;
      else if(event.key==='End')next=tabs.length-1;
      else return;
      event.preventDefault();callback(tabs[next]);tabs[next].focus();
    }));
  }
  arrowTabs(featureTabs,tab=>chooseFeature(tab.dataset.feature));

  const platformTabs=all('[data-platform]');
  function choosePlatform(key) {
    platformTabs.forEach(tab=>{const active=tab.dataset.platform===key;tab.setAttribute('aria-selected',String(active));tab.tabIndex=active?0:-1;});
    all('.install-pane').forEach(pane=>pane.hidden=pane.id!=='install-'+key);
  }
  platformTabs.forEach(tab=>tab.addEventListener('click',()=>choosePlatform(tab.dataset.platform)));
  arrowTabs(platformTabs,tab=>choosePlatform(tab.dataset.platform));
  all('[data-copy]').forEach(button=>button.addEventListener('click',async()=>{
    const text=document.getElementById(button.dataset.copy).textContent;
    try {await navigator.clipboard.writeText(text);button.textContent='Copied ✓';$('#site-status').textContent='Copied to clipboard.';}
    catch {$('#site-status').textContent='Clipboard unavailable. Select and copy the code below.';button.textContent='Select code below';const range=document.createRange();range.selectNodeContents(document.getElementById(button.dataset.copy));const selection=window.getSelection();selection.removeAllRanges();selection.addRange(range);}
  }));

  const imageDialog=$('#image-dialog'),large=$('#image-large'),stage=$('#image-stage');
  const gallery=[];
  function registerImage(image) {const url=new URL(image.url,location.href).href;if(!gallery.some(item=>item.url===url))gallery.push({...image,url});}
  all('a.screenshot').forEach(link=>registerImage({url:link.href,caption:link.dataset.caption||link.textContent.trim(),alt:link.querySelector('img')?.alt||link.dataset.caption}));
  Object.values(features).forEach(f=>registerImage({url:f.image,caption:f.caption,alt:f.alt}));
  let selected=0;
  function showImage(index) {
    selected=(index+gallery.length)%gallery.length;
    const item=gallery[selected];stage.classList.remove('actual');stage.scrollTop=0;stage.scrollLeft=0;
    $('#image-zoom').textContent='Actual size';$('#image-zoom').setAttribute('aria-pressed','false');
    large.classList.add('loading');large.src=item.url;large.alt=item.alt||item.caption;
    $('#image-caption').textContent=item.caption;$('#image-count').textContent=String(selected+1).padStart(2,'0')+' / '+String(gallery.length).padStart(2,'0');$('#image-original').href=item.url;
  }
  large.addEventListener('load',()=>large.classList.remove('loading'));
  large.addEventListener('error',()=>{large.classList.remove('loading');$('#image-caption').textContent='This screenshot could not load. Try Open original.';});
  document.addEventListener('click',event=>{
    const link=event.target.closest('a.screenshot');if(!link||event.ctrlKey||event.metaKey||event.shiftKey||event.altKey||typeof imageDialog.showModal!=='function')return;
    event.preventDefault();registerImage({url:link.href,caption:link.dataset.caption||link.textContent.trim(),alt:link.querySelector('img')?.alt});
    showImage(gallery.findIndex(item=>item.url===link.href));imageDialog.showModal();
  });
  $('#image-prev').addEventListener('click',()=>showImage(selected-1));$('#image-next').addEventListener('click',()=>showImage(selected+1));
  $('#image-zoom').addEventListener('click',()=>{const actual=stage.classList.toggle('actual');$('#image-zoom').textContent=actual?'Fit to screen':'Actual size';$('#image-zoom').setAttribute('aria-pressed',String(actual));});
  imageDialog.addEventListener('keydown',event=>{if(event.key==='ArrowRight'){event.preventDefault();showImage(selected+1);}else if(event.key==='ArrowLeft'){event.preventDefault();showImage(selected-1);}});
  all('[data-close]').forEach(button=>button.addEventListener('click',()=>document.getElementById(button.dataset.close).close()));
  all('dialog').forEach(dialog=>dialog.addEventListener('click',event=>{if(event.target!==dialog)return;const box=dialog.getBoundingClientRect();if(event.clientX<box.left||event.clientX>box.right||event.clientY<box.top||event.clientY>box.bottom)dialog.close();}));
  const videoDialog=$('#video-dialog'),video=$('#feature-tour');
  all('[data-video]').forEach(button=>button.addEventListener('click',()=>{if(typeof videoDialog.showModal!=='function'){location.href='demo.mp4';return;}videoDialog.showModal();video.focus();}));
  videoDialog.addEventListener('close',()=>video.pause());
})();

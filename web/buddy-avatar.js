/* A profile for this instance. Peer images arrive over the encrypted buddy link. */
'use strict';
function buddyAvatar(buddy, own=false) {
  return '<span class="buddy-avatar">'+icon('user',24)+(buddy?.avatar_hash?'<img alt="" src="'+B+'/api/v1/buddies/'+(own?'profile':buddy.id)+'/avatar?v='+encodeURIComponent(buddy.avatar_hash)+'" onerror="this.remove()">':'')+'</span>';
}
function buddyProfile(el, profile) {
  const box=$('#buddy-profile',el);if(!box)return;
  box.innerHTML=buddyAvatar(profile,true)+'<div class="grow"><h3>Your buddy image</h3><p class="muted small">This image represents '+esc(profile?.name||'this Audarr')+' to your buddies. Choose a photo, logo, or something that feels like you.</p></div><button class="btn" id="buddy-edit-avatar">Change image</button>';
  $('#buddy-edit-avatar',box).onclick=()=>buddyAvatarEditor(updated=>buddyProfile(el,updated),profile);
}
function buddyCrop(width,height,zoom,x,y) {
  const size=Math.min(width,height)/Math.max(1,Math.min(4,+zoom||1));
  return {x:(width-size)*Math.max(0,Math.min(100,+x||0))/100,y:(height-size)*Math.max(0,Math.min(100,+y||0))/100,size};
}
async function buddyAvatarEditor(saved,current={}) {
  let generation=0,picture=null,drag=null;
  const m=modal('Your buddy image','<p>Upload a picture, paste an image here, or use its image address. Drag to position it, then zoom to frame your avatar.</p><div class="buddy-avatar-editor"><div class="buddy-crop-wrap"><canvas id="buddy-crop" width="256" height="256" aria-label="Avatar crop preview; use the position sliders to adjust" tabindex="0"></canvas><span>How your buddies see you</span></div><div class="grow"><label for="buddy-avatar-file">Choose an image</label><input id="buddy-avatar-file" type="file" accept="image/jpeg,image/png,image/webp"><p class="muted small">JPEG, PNG or WebP · up to 8 MB · paste images with Ctrl+V</p><label for="buddy-avatar-url">Or paste an image URL</label><input id="buddy-avatar-url" type="url" placeholder="https://…/image.jpg"><button id="buddy-avatar-load" class="btn sm">Load image</button><label for="buddy-avatar-zoom">Zoom</label><input id="buddy-avatar-zoom" type="range" min="1" max="4" step="0.01" value="1" disabled><label for="buddy-avatar-x">Horizontal position</label><input id="buddy-avatar-x" type="range" min="0" max="100" step="0.1" value="50" disabled><label for="buddy-avatar-y">Vertical position</label><input id="buddy-avatar-y" type="range" min="0" max="100" step="0.1" value="50" disabled></div></div><p id="buddy-avatar-message" role="status" class="muted small">Your image is shared with approved buddies. Updating or removing it reaches connected buddies automatically.</p>',{cls:'wide',noFocus:true,onClose:()=>{generation++;picture=null;},footerLeft:'<button class="btn danger" id="buddy-avatar-remove">Remove image</button>',footer:'<button class="btn" data-close>Cancel</button><button class="btn primary" id="buddy-avatar-save" disabled>Save buddy image</button>'});
  const canvas=$('#buddy-crop',m),context=canvas.getContext('2d'),zoom=$('#buddy-avatar-zoom',m),x=$('#buddy-avatar-x',m),y=$('#buddy-avatar-y',m),save=$('#buddy-avatar-save',m),message=$('#buddy-avatar-message',m);
  const draw=()=>{context.clearRect(0,0,256,256);if(!picture)return;const crop=buddyCrop(picture.width,picture.height,zoom.value,x.value,y.value);context.drawImage(picture,crop.x,crop.y,crop.size,crop.size,0,0,256,256);};
  [zoom,x,y].forEach(input=>input.oninput=draw);
  const load=async body=>{
    const request=++generation;picture=null;save.disabled=true;[zoom,x,y].forEach(input=>input.disabled=true);message.textContent='Preparing your image…';draw();
    try {
      const result=await POST('/buddies/profile/avatar/preview',body);
      if(!m.isConnected||request!==generation)return;
      const img=new Image();img.src=result.image;await img.decode();
      if(!m.isConnected||request!==generation)return;
      picture=img;zoom.value='1';x.value='50';y.value='50';[zoom,x,y].forEach(input=>input.disabled=false);draw();save.disabled=false;message.textContent='Drag the image or use the sliders. Only the circular area is shown to buddies.';
    }catch(error){if(m.isConnected&&request===generation)message.textContent=error.message;}
  };
  const file=async selected=>{
    if(!selected)return;
    const request=++generation;
    picture=null;save.disabled=true;draw();
    if(selected.size>8*1024*1024){message.textContent='Choose an image smaller than 8 MB.';return;}
    try{const raw=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result);reader.onerror=()=>reject(new Error('Could not read the image file.'));reader.readAsDataURL(selected);});if(m.isConnected&&request===generation)await load({image:raw.split(',')[1]});}catch(error){if(request===generation)message.textContent=error.message;}
  };
  $('#buddy-avatar-file',m).onchange=event=>file(event.target.files[0]);
  $('#buddy-avatar-load',m).onclick=()=>load({url:$('#buddy-avatar-url',m).value.trim()});
  m.addEventListener('paste',event=>{const image=[...(event.clipboardData?.items||[])].find(item=>item.type.startsWith('image/'));if(image){event.preventDefault();file(image.getAsFile());}});
  canvas.onpointerdown=event=>{if(!picture)return;canvas.setPointerCapture(event.pointerId);drag={px:event.clientX,py:event.clientY,x:+x.value,y:+y.value};};
  canvas.onpointermove=event=>{if(!drag||!picture)return;const crop=buddyCrop(picture.width,picture.height,zoom.value,x.value,y.value),scale=canvas.getBoundingClientRect().width;x.value=String(drag.x-(event.clientX-drag.px)*crop.size/scale/Math.max(1,picture.width-crop.size)*100);y.value=String(drag.y-(event.clientY-drag.py)*crop.size/scale/Math.max(1,picture.height-crop.size)*100);draw();};
  canvas.onpointerup=canvas.onpointercancel=canvas.onlostpointercapture=()=>{drag=null;};
  save.onclick=async()=>{if(!picture||save.disabled)return;save.disabled=true;try{const result=await POST('/buddies/profile/avatar',{image:canvas.toDataURL('image/jpeg',.88).split(',')[1]});if(!m.isConnected)return;closeModal(m);saved(result);toast('Buddy image saved. Connected buddies will see it shortly.');}catch(error){if(m.isConnected){message.textContent=error.message;save.disabled=false;}}};
  $('#buddy-avatar-remove',m).onclick=async()=>{if(!await confirmBox('Remove your buddy image?','Your buddies will see the default icon after their next profile update.','Remove image'))return;try{const result=await DEL('/buddies/profile/avatar');closeModal(m);saved(result);toast('Buddy image removed');}catch(error){message.textContent=error.message;}};
  $('#buddy-avatar-remove',m).hidden=!current.avatar_hash;
  if(current.avatar_hash){const request=++generation;const img=new Image();img.src=B+'/api/v1/buddies/profile/avatar?v='+encodeURIComponent(current.avatar_hash);img.decode().then(()=>{if(m.isConnected&&request===generation){picture=img;[zoom,x,y].forEach(input=>input.disabled=false);draw();save.disabled=false;}}).catch(()=>{});}
}

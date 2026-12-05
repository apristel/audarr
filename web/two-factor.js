/* Optional owner authenticator setup. QR generation and verification stay on the server. */
'use strict';
function twoFactorPanel(host) {
  const enabled = host.two_factor_enabled;
  return '<div class="section two-factor-panel"><div class="row" style="gap:12px;flex-wrap:wrap"><h3 style="margin:0">Authenticator two-factor authentication</h3><span class="pill '+(enabled?'ok':'')+'">'+(enabled?'On':'Optional · Off')+'</span></div><p>Add a code from Google Authenticator, Microsoft Authenticator, Aegis or another compatible app after your password. No online account or Google Cloud setup is needed.</p>'+
    (enabled?'<p class="muted">Sign-in is required on every network. '+Number(host.recovery_codes_remaining||0)+' recovery codes remain. API-key integrations keep working; protect your API key like a password.</p><div class="btns"><button class="btn" data-act="two-factor-recovery">Replace recovery codes</button><button class="btn" data-act="two-factor-disable">Turn off 2FA</button></div>':
    '<p class="muted">Scan a QR code, confirm your first code, then save recovery codes. Save any username or password changes above before starting.</p><button class="btn primary" data-act="two-factor-start">Set up authenticator</button>')+'</div>';
}

function twoFactorDialog(action) {
  let token = '', savingCodes = false, busy = false, saved = false;
  const starting = action === 'start';
  const m = modal(starting?'Set up authenticator':action==='disable'?'Turn off two-factor authentication':'Replace recovery codes', '', {
    cls:'two-factor-dialog',
    footer:'<button class="btn" data-close>Cancel</button><button class="btn primary" id="two-factor-next">'+(starting?'Continue':action==='disable'?'Turn off 2FA':'Create new codes')+'</button>',
    canClose:()=>{
      if (busy) return false;
      if (savingCodes && !saved) { $('#two-factor-error',m).textContent='Save your recovery codes, then check the confirmation below.';return false; }
      return true;
    },
    onClose:()=>{ S.authTransition=false;if(token)POST('/security/two-factor/cancel',{setup_token:token}).catch(()=>{}); if(savingCodes||action==='disable')refreshPage(); }
  });
  const body=$('.body',m), next=$('#two-factor-next',m);
  const errorHtml='<p id="two-factor-error" class="err" role="alert" aria-live="polite"></p>';
  body.innerHTML='<p>'+(starting?'Confirm your Audarr password to start. Two-factor authentication stays off until you verify a code. Enabling it will require sign-in on your home network too.':action==='disable'?'Confirm your password and an authenticator or unused recovery code. Password sign-in will remain enabled.':'Confirm your password and an authenticator or unused recovery code. Your old recovery codes will stop working.')+'</p><label for="two-factor-password">Current Audarr password</label><input id="two-factor-password" type="password" autocomplete="current-password">'+
    (starting?'':'<label for="two-factor-code">Authenticator or recovery code</label><input id="two-factor-code" autocomplete="one-time-code" maxlength="40" spellcheck="false">')+errorHtml;
  const showCodes=codes=>{
    savingCodes=true;token='';
    body.innerHTML='<p class="eyebrow">'+(starting?'TWO-FACTOR AUTHENTICATION IS ON':'NEW RECOVERY CODES')+'</p><h3>Keep a way back in.</h3><p>Save these somewhere safe outside Audarr. Each code replaces your authenticator code once; your password is still required. These codes are shown only now.</p><pre id="two-factor-codes" style="user-select:all;line-height:1.9;max-height:280px;overflow:auto">'+codes.map(esc).join('\n')+'</pre><div class="btns"><button class="btn" id="two-factor-copy">Copy codes</button><button class="btn" id="two-factor-download">Download codes</button></div><label style="display:flex;align-items:center;gap:10px;margin-top:18px"><input type="checkbox" id="two-factor-saved"> I saved my recovery codes somewhere safe</label>'+errorHtml;
    $('footer',m).innerHTML='<button class="btn primary" id="two-factor-done" disabled>Done</button>';
    $('#two-factor-saved',m).onchange=e=>{saved=e.target.checked;$('#two-factor-done',m).disabled=!saved;};
    $('#two-factor-done',m).onclick=()=>{if(saved){codes=[];closeModal(m);toast('Two-factor authentication settings saved');}};
    $('#two-factor-copy',m).onclick=async()=>{try{await navigator.clipboard.writeText(codes.join('\n'));toast('Recovery codes copied');}catch{$('#two-factor-error',m).textContent='Copy is unavailable. Select the codes above or download them.';}};
    $('#two-factor-download',m).onclick=()=>{
      const url=URL.createObjectURL(new Blob(['Audarr recovery codes\nKeep these private. Each code works once, together with your password.\n\n'+codes.join('\n')+'\n'],{type:'text/plain'}));
      const link=document.createElement('a');link.href=url;link.download='Audarr-recovery-codes.txt';document.body.appendChild(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
    };
  };
  let step=starting?'password':'manage';
  next.onclick=async()=>{
    if(busy)return;busy=true;S.authTransition=true;next.disabled=true;$('#two-factor-error',m).textContent='';
    try {
      if(step==='password') {
        const result=await POST('/security/two-factor/start',{password:$('#two-factor-password',m).value});
        token=result.setup_token;
        body.innerHTML='<p>1. Open your authenticator app and choose <b>Add account → Scan QR code</b>.</p><div style="text-align:center"><img id="two-factor-qr" src="'+result.qr_image+'" alt="Scan this QR code with your authenticator app" width="240" height="240" style="max-width:100%;height:auto;background:white;border-radius:12px"></div><details><summary>Can’t scan? Enter the setup key</summary><p class="mono" style="overflow-wrap:anywhere;user-select:all">'+esc(result.secret)+'</p><p class="muted small">Time based · 6 digits · SHA1 · 30 seconds. Keep this key private.</p></details><p>2. Enter the six-digit code shown for Audarr. This setup expires in 10 minutes.</p><label for="two-factor-code">Authenticator code</label><input id="two-factor-code" inputmode="numeric" autocomplete="one-time-code" maxlength="6" pattern="[0-9]{6}" spellcheck="false">'+errorHtml;
        step='verify';next.textContent='Verify & enable';$('#two-factor-code',m).focus();
      } else if(step==='verify') {
        const result=await POST('/security/two-factor/confirm',{setup_token:token,code:$('#two-factor-code',m).value.trim()});
        showCodes(result.recovery_codes);
        try {S.config=await GET('/config');} catch { /* Recovery codes must remain visible if a later refresh fails. */ }
      } else {
        const result=await POST('/security/two-factor/'+action,{password:$('#two-factor-password',m).value,code:$('#two-factor-code',m).value.trim()});
        if(action==='disable'){busy=false;closeModal(m);toast('Two-factor authentication turned off');}
        else showCodes(result.recovery_codes);
        try {S.config=await GET('/config');} catch { /* The completed security operation is already saved. */ }
      }
    } catch(error) {$('#two-factor-error',m).textContent=error.message;}
    finally {busy=false;if(!savingCodes)S.authTransition=false;next.disabled=false;}
  };
  m.addEventListener('keydown',e=>{if(e.key==='Enter'&&e.target.tagName==='INPUT'&&!savingCodes){e.preventDefault();next.click();}});
  $('#two-factor-password',m).focus();
  return m;
}
ACT['two-factor-start']=()=>twoFactorDialog('start');
ACT['two-factor-disable']=()=>twoFactorDialog('disable');
ACT['two-factor-recovery']=()=>twoFactorDialog('recovery');

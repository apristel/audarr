/* Optional, resumable first-run help. Existing settings editors remain the source of truth. */
'use strict';
function setupSteps(state) {
  return ['origin','mode',...(state.from_lidarr?['lidarr']:[]),'security','folders',...(state.library_only?[]:['indexers','clients']),'import','finish'];
}
async function offerSetup() {
  const state=S.setup=await GET('/setup');
  if (state.state!=='offer' || location.hash==='#/setup') return;
  let decided=false;
  const m=modal('Welcome to Audarr','<p>Would you like a hand getting started? The setup wizard can help move your Lidarr setup, secure Audarr, connect your music folders, and configure optional downloads.</p><p class="muted">You can do it yourself and reopen the wizard from Settings whenever you like.</p>',{
    footer:'<button class="btn" id="setup-no">No thanks</button><button class="btn primary" id="setup-yes">Help me set up</button>',
    onClose:()=>{if(!decided)PUT('/setup',{state:'dismissed'}).catch(()=>{});}
  });
  $('#setup-no',m).onclick=async event=>{event.currentTarget.disabled=true;try{S.setup=await PUT('/setup',{state:'dismissed'});decided=true;closeModal(m);}catch(error){event.currentTarget.disabled=false;toast(error.message,'err');}};
  $('#setup-yes',m).onclick=async event=>{event.currentTarget.disabled=true;try{S.setup=await PUT('/setup',{restart:true});decided=true;closeModal(m);location.hash='#/setup';}catch(error){event.currentTarget.disabled=false;toast(error.message,'err');}};
}
page(/^\/setup$/,async(_m,el)=>{
  const view=el._setupView={};
  const active=()=>el.isConnected && el._setupView===view && location.hash==='#/setup';
  const state=S.setup=await GET('/setup');
  if(!active())return;
  await loadShared(true);if(!active())return;
  const names={origin:'Moving from Lidarr?',mode:'Your Audarr',lidarr:'Move from Lidarr',security:'Login & security',folders:'Music folders',indexers:'Indexers',clients:'Download clients',import:'Your existing music',finish:'Ready to explore'};
  const steps=setupSteps(state),step=steps.includes(state.step)?state.step:'mode',position=steps.indexOf(step);
  const act=fn=>async event=>{const button=event.currentTarget;button.disabled=true;const error=$('#setup-error',el);if(error)error.textContent='';try{await fn(button);}catch(err){if(active()){button.disabled=false;$('#setup-error',el).textContent=err.message;}}};
  const save=async body=>{S.setup=await PUT('/setup',body);if(active())refreshPage();};
  const move=async(delta,extra={})=>{await save(Object.assign({state:'active',step:steps[Math.max(0,Math.min(steps.length-1,position+delta))]},extra));};
  if(state.state!=='active'){
    el.innerHTML='<div class="page setup-wizard"><span class="eyebrow">YOUR MUSIC, YOUR WAY</span><h1>A little help getting settled.</h1><p class="muted">Move from Lidarr, organize your existing music, or set up download management. We will walk through one choice at a time and keep the settings you already have.</p><div class="section"><h2>Would you like the wizard’s help?</h2><p>You can stop and resume at any point. Starting again does not erase your library or connections.</p><div class="btns"><button class="btn" id="setup-decline">No thanks</button><button class="btn primary" id="setup-start">Start setup wizard</button></div></div><p id="setup-error" role="alert"></p></div>';
    $('#setup-start',el).onclick=act(()=>save({restart:true}));
    $('#setup-decline',el).onclick=act(async()=>{S.setup=await PUT('/setup',{state:'dismissed'});location.hash='#/';});return;
  }
  let body='';
  if(step==='origin')body='<p>Are you moving from Lidarr? Audarr can read a running Lidarr or a backup file, preview what it finds, and bring across your choices. Lidarr itself stays unchanged.</p><div class="setup-choices"><button class="section" id="setup-lidarr-yes"><h2>Yes, I use Lidarr</h2><p>Help me bring my setup and library over.</p></button><button class="section" id="setup-lidarr-no"><h2>No, start fresh</h2><p>I will connect folders and optional services myself.</p></button></div>';
  if(step==='mode')body='<p>How would you like to use Audarr?</p><div class="ldopts"><label class="ldopt"><input type="radio" name="setup_mode" value="library" '+(state.library_only?'checked':'')+'><span><b>Library Only</b><br>Organize, tag, browse and play music you own. Keep CD ripping, YouTube browsing and buddy sharing. No indexers or download clients needed.</span></label><label class="ldopt"><input type="radio" name="setup_mode" value="full" '+(!state.library_only?'checked':'')+'><span><b>Library & downloads</b><br>All library features, plus Usenet release searches and download management.</span></label></div><p class="muted small">You can change this in General settings later. Existing connection settings are kept.</p>';
  if(step==='lidarr')body='<p>Start with a preview. Choose what to import, map the old folders to locations this Audarr can access, and review any keys that Lidarr could not provide.</p><div class="notice info">Moving from a Windows service to a NAS folder? Choose “Start when I sign in” when Audarr explains the Windows folder limitation.</div><button class="btn primary" id="setup-lidarr-open">Read my Lidarr setup</button><p class="muted">After importing, the next steps check the folders and connections it brought over. You can also do this later.</p><p>'+state.artists+' artist(s) currently in Audarr.</p>';
  if(step==='security')body=(state.security_set?'<div class="notice ok">Login is configured. Continue with it, or change it below.</div>':'<div class="notice info">Choose a login to protect this Audarr instance.</div>')+formHtml([
    {k:'username',label:'Username',def:S.config.host.username||''},
    {k:'password',label:'New password',type:'password',help:'At least 8 characters. Leave blank to keep an existing login.'},
    {k:'confirm_password',label:'Confirm new password',type:'password'}
  ])+'<p class="muted small">Saving a new login enables the login page for all connections and keeps this browser signed in. Passwords are never saved in wizard progress.</p>';
  if(step==='folders')body='<p>Choose the folder that contains your artist folders, such as Music. Audarr uses the paths visible to the computer or container running it.</p>'+state.roots.map(root=>'<div class="section row"><span class="grow mono">'+esc(root.path)+'</span><span class="pill '+(root.accessible&&root.writable?'ok':'warn')+'">'+(root.accessible?(root.writable?'Accessible':'Not writable'):'Not accessible')+'</span></div>').join('')+'<button class="btn primary" id="setup-root">Browse music folders</button>'+(S.windowsMode==='service'?'<p class="muted small">Windows services use local drives. For a NAS or mapped drive, Audarr will help you switch to starting when you sign in.</p>':'');
  if(step==='indexers'||step==='clients'){
    const items=step==='indexers'?state.indexers:state.clients,kind=step==='indexers'?'indexer':'client';
    body='<p>'+(kind==='indexer'?'Using only Soulseek? Skip this step and add slskd under Download clients. An indexer finds Usenet releases. Add your existing service and test its connection. You can add more than one.':'Choose Soulseek (slskd), NZBGet, SABnzbd or qBittorrent, enter its connection details, and test that Audarr can reach it.')+'</p>'+items.map(item=>'<div class="section row" style="gap:12px"><span class="grow"><b>'+esc(item.name)+'</b><span class="pill '+(item.enabled?(item.tested?'ok':'warn'):'')+'">'+(!item.enabled?'Disabled':item.tested?'Tested':'Needs test')+'</span></span><button class="btn" data-setup-edit="'+item.id+'">Edit</button><button class="btn" data-setup-test="'+item.id+'" '+(!item.enabled?'disabled':'')+'>Test connection</button></div>').join('')+'<button class="btn primary" id="setup-add">Add '+(kind==='indexer'?'indexer':'download client')+'</button><p class="muted small">Enabled connections must pass a test before Continue. Use Skip for now if you want to configure them later.</p>';
  }
  if(step==='import')body='<p>Already have music on disk? Audarr can scan your music folders, help match artists, and show which albums and songs you have.</p><div class="notice info">Review folder matches before importing. Coming from Lidarr? Its artist import may still be running; you can return here afterward.</div><p>'+state.artists+' artist(s) in Audarr'+(state.imports_running?' · '+state.imports_running+' import/scan task(s) still running':'')+'.</p><div class="btns"><button class="btn primary" id="setup-import">Review existing library</button><button class="btn" id="setup-rescan">Scan music folders</button></div><p class="muted small">The library import screen includes a Continue setup link so you can return when you are ready.</p>';
  if(step==='finish'){
    const checks=[['Login & security',state.security_set,'#/settings/general'],['Accessible music folder',state.roots.some(r=>r.accessible&&r.writable),'#/settings/media']];
    if(!state.library_only)checks.push(['Tested indexer',state.indexers.some(i=>i.enabled&&i.tested),'#/settings/indexers'],['Tested download client',state.clients.some(i=>i.enabled&&i.tested),'#/settings/clients']);
    body='<p>Your mode: <b>'+(state.library_only?'Library Only':'Library & downloads')+'</b>. Settings you skipped stay available whenever you need them.</p>'+checks.map(([label,ok,href])=>'<a class="section setup-check" href="'+href+'"><span>'+label+'</span><span class="pill '+(ok?'ok':'warn')+'">'+(ok?'Ready':'Needs attention')+'</span></a>').join('')+(state.imports_running?'<div class="notice info">Library work is still running. Follow progress in System → Tasks; finishing the wizard does not cancel it.</div>':'')+'<p class="muted">Finishing saves your progress and returns to the library. It does not start a release search. Automatic downloads follow your configured monitoring and RSS settings.</p>';
  }
  el.innerHTML='<div class="page setup-wizard"><div class="row" style="justify-content:space-between;gap:12px"><span class="eyebrow">AUDARR SETUP · '+(position+1)+' OF '+steps.length+'</span><button class="btn sm" id="setup-later">Finish later</button></div><div class="setup-progress">'+steps.map((key,i)=>'<span class="'+(i===position?'on':i<position?'done':'')+'">'+esc(names[key])+'</span>').join('')+'</div><h1>'+names[step]+'</h1><div class="section setup-content">'+body+'</div><p class="err" id="setup-error" role="alert"></p><div class="row" style="justify-content:space-between;gap:12px"><button class="btn" id="setup-back" '+(!position?'disabled':'')+'>Back</button><div class="btns">'+(!['origin','mode','finish'].includes(step)?'<button class="btn" id="setup-skip">Skip for now</button>':'')+(step!=='origin'?'<button class="btn primary" id="setup-next">'+(step==='finish'?'Finish setup':'Continue')+'</button>':'')+'</div></div></div>';
  $('#setup-later',el).onclick=()=>{location.hash='#/';};
  $('#setup-back',el).onclick=act(()=>move(-1));
  const skip=$('#setup-skip',el);if(skip)skip.onclick=act(async()=>{if(await confirmBox('Skip '+names[step]+'?', 'You can return to this step later. Any unfinished settings will still appear in Status.', 'Skip for now'))await move(1,{skip:step});else skip.disabled=false;});
  if(step==='origin'){
    $('#setup-lidarr-yes',el).onclick=act(()=>move(1,{from_lidarr:true}));$('#setup-lidarr-no',el).onclick=act(()=>move(1,{from_lidarr:false}));return;
  }
  if(step==='lidarr')$('#setup-lidarr-open',el).onclick=()=>ACT['lidarr-import'](null,()=>{if(active())refreshPage();});
  if(step==='folders')$('#setup-root',el).onclick=act(async button=>{await ACT['rf-add']();if(active())button.disabled=false;});
  if(step==='indexers'||step==='clients'){
    const kind=step==='indexers'?'indexer':'client',edit=kind==='indexer'?'ix-edit':'dc-edit';
    const rows=await GET(kind==='indexer'?'/indexer':'/downloadclient');if(!active())return;
    if(kind==='indexer')window._ixs=rows;else window._cl=rows;
    $('#setup-add',el).onclick=()=>ACT[edit]({dataset:{id:''}});
    $$('[data-setup-edit]',el).forEach(button=>button.onclick=()=>ACT[edit]({dataset:{id:button.dataset.setupEdit}}));
    $$('[data-setup-test]',el).forEach(button=>button.onclick=act(async()=>{const result=await POST('/setup/test',{kind,id:+button.dataset.setupTest});if(result.warning)toast(result.warning,'warn');if(active())refreshPage();}));
  }
  if(step==='import'){
    $('#setup-import',el).onclick=()=>{location.hash='#/import';};
    $('#setup-rescan',el).onclick=act(async button=>{await command('RescanLibrary',{},'Scan music folders');button.disabled=false;});
  }
  $('#setup-next',el).onclick=act(async()=>{
    if(step==='mode'){
      const only=$('input[name="setup_mode"]:checked',el).value==='library';
      await PUT('/config/host',{library_only:only});
      const next=state.from_lidarr?'lidarr':'security';await save({step:next});return;
    }
    if(step==='security'){
      const values=readForm($('.setup-content',el));
      if(values.password){
        if(!String(values.username||'').trim())throw Error('Choose a username.');
        if(values.password.length<8)throw Error('Use a password with at least 8 characters.');
        if(values.password!==values.confirm_password)throw Error('The passwords do not match.');
        await PUT('/config/host',{username:values.username.trim(),password:values.password,auth_method:'forms',auth_required:'enabled'});
      }else if(!state.security_set)throw Error('Choose a username and password, or explicitly skip this step.');
    }
    if(step==='folders'&&!state.roots.some(root=>root.accessible&&root.writable))throw Error('Add an accessible, writable music folder, or skip for now.');
    if(step==='indexers'||step==='clients'){
      const items=(step==='indexers'?state.indexers:state.clients).filter(item=>item.enabled);
      if(!items.length||items.some(item=>!item.tested))throw Error('Add and test your enabled connections, or skip for now.');
    }
    if(step==='finish'){S.setup=await PUT('/setup',{state:'completed',step:'finish'});location.hash='#/';toast('Setup saved. Enjoy your music.');return;}
    await move(1);
  });
});

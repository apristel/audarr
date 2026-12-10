'use strict';

page(/^\/plugins(?:\/(browse))?$/, async (match,el) => {
  const browsing=!!match[1];
  const data=await GET('/plugins');if(!el.isConnected)return;
  const plugins=data.plugins.filter(p=>browsing || p.installed);
  const enabled=data.plugins.filter(p=>p.enabled&&p.installed).length;
  el.innerHTML='<div class="page plugins-page"><section class="plugins-hero"><div><p class="plugins-eyebrow">YOUR AUDARR, YOUR SOURCES</p><h1>A little more possibility.</h1><p>Add the sources that suit your collection. Manage them here, and keep every download your choice.</p></div><div class="plugins-summary"><b>'+data.plugins.filter(p=>p.installed).length+'</b><span>installed or included</span><small>'+enabled+' enabled</small></div></section>'+
    '<nav class="plugins-tabs" aria-label="Plugin views"><a href="#/plugins" class="'+(!browsing?'active':'')+'">Installed</a><a href="#/plugins/browse" class="'+(browsing?'active':'')+'">Browse plugins</a></nav>'+
    (data.library_only?'<div class="notice info">Library Only mode is on. You can manage plugins here; music downloads remain off.</div>':'')+
    '<div class="plugins-heading"><div><h2>'+(browsing?'Find your next source.':'Your plugin shelf.')+'</h2><p class="muted">'+(browsing?'Available from Audarr. Install directly or download the package for your server.':'See what is installed, configure connections and turn sources on or off.')+'</p></div></div>'+
    (plugins.length?'<div class="plugins-grid">'+plugins.map(p=>pluginCard(p,data)).join('')+'</div>':'<div class="empty"><h2>No optional packages installed</h2><a class="btn primary" href="#/plugins/browse">Browse plugins</a></div>')+
    '<p class="plugins-footnote">Google sign-in stays read-only and separate from download plugins. Packages run with Audarr’s service-account permissions. Install only providers you trust.</p></div>';
  $$('[data-plugin-config]',el).forEach(b=>b.onclick=()=>ACT[b.dataset.pluginConfig==='youtube'?'download-plugin-settings':'soulseek-settings']());
  $$('[data-plugin-enable]',el).forEach(b=>b.onclick=()=>pluginAction(b,async()=>{
    const p=data.plugins.find(p=>p.id===b.dataset.pluginEnable);
    if(p.id==='youtube')await PUT('/config/download_plugins',{youtube_enabled:!p.enabled});
    else await PUT('/soulseek',{enabled:!p.enabled});
    toast(p.enabled?'Plugin disabled':'Plugin enabled');
  }));
  $$('[data-plugin-install]',el).forEach(b=>b.onclick=()=>pluginAction(b,async()=>{
    b.textContent='Installing verified package…';await POST('/downloadplugins/youtube/install',{});toast('Provider installed and enabled');
  }));
  $$('[data-plugin-uninstall]',el).forEach(b=>b.onclick=async()=>{
    if(!await confirmBox('Uninstall YouTube provider','Remove the managed provider executable? Your music and downloaded files are kept. You can reinstall it from Browse plugins.','Uninstall',true))return;
    return pluginAction(b,async()=>{await POST('/downloadplugins/youtube/uninstall',{});toast('Provider uninstalled');});
  });
  $$('[data-plugin-test]',el).forEach(b=>b.onclick=async()=>{
    b.disabled=true;try{const s=await GET('/soulseek?test=true');toast(s.connected?'Connected as '+s.username:'slskd is reachable; its Soulseek account is not connected',s.connected?'ok':'warn');}catch(e){toast(e.message,'err');}finally{b.disabled=false;}
  });
});

function pluginCard(p,data) {
  const youtube=p.id==='youtube', configured=youtube?p.installed:!!p.api_key_set;
  const badge=p.kind==='connector'?'Included connector':p.installed?'Installed package':'Optional package';
  const version=p.package_release?'Package for Audarr '+p.package_release:p.kind==='connector'?'Included with Audarr':p.installed?'Custom installation':'Install when you need it';
  const canToggle=youtube?p.installed:configured;
  return '<article class="plugin-card '+(youtube?'plugin-youtube':'plugin-soulseek')+'"><div class="plugin-card-top"><span class="plugin-symbol" aria-hidden="true">'+(youtube?'▶':'⇄')+'</span><span class="pill '+(p.enabled&&p.installed?'ok':'')+'">'+(p.enabled&&p.installed?'Enabled':badge)+'</span></div>'+
    '<p class="plugins-eyebrow">'+esc(badge)+'</p><h3>'+esc(p.title)+'</h3><p class="plugin-tagline">'+esc(p.tagline)+'</p><p class="muted">'+esc(p.description)+'</p>'+
    '<div class="plugin-version">'+esc(version)+(p.installed?' · '+(p.enabled?'On':'Off'):'')+'</div>'+
    (youtube&&p.installed?'<details class="plugin-details"><summary>Installation details</summary><p class="mono small">'+esc(p.command)+'</p><p class="small">'+(p.managed?'Stored in Audarr’s configuration folder, retained across container updates.':'Managed outside Audarr. You can enable or disable it here; its files stay under your control.')+'</p></details>':'')+
    '<div class="plugin-controls">'+(youtube?'<button class="btn '+(!p.installed?'primary':'')+'" data-plugin-install="youtube">'+(!p.installed?'Install plugin':p.package_release&&p.package_release!==data.release?'Update plugin':'Reinstall / update')+'</button>':'')+
    '<button class="btn" data-plugin-config="'+p.id+'">'+(youtube?'Settings':'Configure service')+'</button>'+
    (canToggle?'<button class="btn" data-plugin-enable="'+p.id+'">'+(p.enabled?'Disable':'Enable')+'</button>':'')+
    (!youtube&&p.enabled?'<button class="btn" data-plugin-test="soulseek">Test connection</button>':'')+
    (youtube&&p.managed?'<button class="btn danger" data-plugin-uninstall="youtube">Uninstall</button>':'')+'</div>'+
    (p.downloads.length?'<details class="plugin-downloads"><summary>Download package directly</summary><p class="small muted">For Audarr '+esc(data.release)+'. These links download the files directly from the official release.</p><div>'+p.downloads.map(d=>'<a class="btn sm" href="'+esc(d.url)+'" target="_blank" rel="noopener">'+esc(d.label)+' ↓</a>').join('')+'</div></details>':
    '<div class="plugin-service-note">No connector package to install. slskd runs separately; use Settings to connect its address, API key and shared download folder.</div>')+'</article>';
}

async function pluginAction(button, action) {
  const previous=button.textContent;button.disabled=true;
  try {await action();S.config=await GET('/config');renderNav();refreshPage();}
  catch(e){toast(e.message,'err');}
  finally{if(button.isConnected){button.disabled=false;button.textContent=previous;}}
}

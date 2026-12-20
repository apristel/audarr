const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm'), fs=require('node:fs'),path=require('node:path');

test('Soulseek shows fallback, refreshes detection and warns on excessive overrides',async()=>{
  const nodes={'#f_slots':{value:'10'},'#f_slot_mode':{value:'auto'}};
  const ctx={ACT:{},GET:async url=>url.includes('test')?{detected_slots:8,connected:true,username:'user'}:{detected_slots:null},
    formHtml:()=>'',modal:()=>({}),$:id=>nodes[id]??={}};
  vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../web/download-plugins.js'),'utf8'),ctx);
  await ctx.ACT['soulseek-settings']();
  const limit=nodes['#f_slots'],mode=nodes['#f_slot_mode'],info=nodes['#slot-status'];
  assert.equal(limit.disabled,true);
  assert.match(info.textContent,/4 slots/);
  await nodes['#soulseek-check'].onclick();
  assert.match(info.textContent,/8 slots/);
  mode.value='manual';mode.onchange();
  assert.equal(limit.disabled,false);
  assert.match(info.textContent,/exceeds/);
  limit.value='1.5';limit.oninput();
  assert.equal(nodes['#soulseek-save'].disabled,true);
  limit.value='7';limit.oninput();
  assert.equal(nodes['#soulseek-save'].disabled,false);
  assert.match(info.textContent,/7 slots/);
});

test('Download Clients lists the saved service and Add opens its shared editor',async()=>{
  const pages=[], card={dataset:{k:'soulseek'}};
  let editor=0, picker='';
  const ctx={ACT:{'soulseek-settings':()=>editor++},window:{},S:{config:{download:{}}},
    page:(re,fn)=>pages.push([re,fn]),esc:String,tbtn:()=>'',formHtml:()=>'',flat:x=>x,icon:()=>'',
    GET:async url=>url==='/soulseek'?{api_key_set:true,enabled:true,effective_slots:10,slot_mode:'manual'}:[],
    modal:(title,html)=>{picker=html;return {};},closeModal(){},$$:s=>s==='.card'?[card]:[]};
  vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../web/settings.js'),'utf8'),ctx);
  const el={};
  await pages.find(([re])=>re.test('/settings/clients'))[1](null,el);
  assert.match(el.innerHTML,/10 slots/);
  ctx.ACT['dc-edit']({dataset:{id:''}});
  assert.match(picker,/data-k="soulseek"/);
  card.onclick();
  ctx.ACT['dc-edit']({dataset:{id:'-1'}});
  assert.equal(editor,2);
});

test('Rejected jobs offer replacement while files ready for review offer matching',async()=>{
  const pages=[], rows=[{id:5,status:'blocked',replace_track_id:9,title:'Song'},{id:6,status:'blocked',replace_track_id:10,title:'Other'}];
  let picks;
  const ctx={ACT:{},page:(re,fn)=>pages.push([re,fn]),esc:String,tbtn:()=>'',icon:()=>'',size:String,
    GET:async()=>rows,acceptPageData:()=>true,spill:String,qpill:String,soulseekBatch:items=>picks=items};
  vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../web/activity.js'),'utf8'),ctx);
  const el={},render=pages.find(([re])=>re.test('/activity/queue'))[1];
  await render(null,el);
  assert.doesNotMatch(el.innerHTML,/Choose tracks/);
  assert.match(el.innerHTML,/Find other sources/);
  await ctx.ACT['q-replace']({dataset:{id:'5'}});
  assert.equal(picks.length,1);
  assert.equal(picks[0].song.replace_id,5);
  const buttons={};
  ctx.GET=async url=>url==='/queue'?rows:[{id:'youtube',enabled:true,available:true}];
  ctx.modal=()=>({});ctx.closeModal=()=>{};ctx.$=id=>buttons[id]??={};
  ctx.youtubePluginBatch=items=>picks=items;
  await ctx.ACT['q-replace']({dataset:{}});
  assert.equal(picks.length,1);
  await buttons['#replace-video'].onclick();
  assert.equal(picks.length,2);
  assert.equal(picks[1].song.replace_id,6);
  rows.push({id:7,status:'blocked',can_match:true,output_path:'/music'});
  await render(null,el);
  assert.equal(el.innerHTML.match(/Choose tracks/g).length,1);
});

test('Download flow reflects source priority, skipped indexers and manual providers',()=>{
  const ctx={ACT:{},window:{},page(){},esc:String};
  vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../web/settings.js'),'utf8'),ctx);
  const clients=[{kind:'nzbget',name:'NZBGet',enabled:true,priority:1},{kind:'sabnzbd',name:'Second',enabled:true,priority:2}];
  const indexers=[{kind:'newznab',name:'NZBgeek',enabled:true,search:true},{kind:'torznab',enabled:true,search:false}];
  const render=(search,host={})=>ctx.downloadFlow(clients,indexers,{enabled:true,api_key_set:true},
    [{name:'YouTube',enabled:true,available:true}],{search,host});
  const html=render({automatic_soulseek:true});
  assert.match(html,/NZBgeek → NZBGet.*slskd/);
  assert.doesNotMatch(html,/Second/);
  assert.match(html,/Torrent skipped/);
  assert.match(html,/YouTube — manual only/);
  assert.match(render({}),/Soulseek — manual only/);
  assert.match(render({automatic_soulseek:true,source_priority:['soulseek','usenet','torrent']}),/slskd.*NZBgeek/);
  assert.doesNotMatch(render({automatic_soulseek:true},{library_only:true}),/<li>/);
});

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

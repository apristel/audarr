const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

function fixture() {
  const fields = new Map(), button = {}, requests = [], picks = [];
  let captured;
  const modal = {querySelector:()=>button};
  const context = vm.createContext({libraryOnly:()=>false,
    ACT:{}, page(){}, window:{}, location:{hash:''},
    S:{roots:[{id:1,path:'/music'}],profiles:[{id:1,name:'Any'}],mprofiles:[{id:1,name:'Albums'}]},
    store:()=>({monitor:'none',add_mode:'songs',search:false,monitor_new:'none'}),
    esc:String, icon:()=>'', B:'',
    formHtml(definitions) {
      captured = (captured || []).concat(definitions);
      for (const field of definitions) fields.set('#f_'+field.k, {value:field.def,checked:!!field.def});
      return '';
    },
    modal:()=>modal, $:selector=>fields.get(selector), closeModal(){}, toast(){},
    readForm:()=>Object.fromEntries(captured.map(field=>[field.k,field.type==='checkbox' ? fields.get('#f_'+field.k).checked : fields.get('#f_'+field.k).value])),
    POST:async(url,body)=>{requests.push({url,body});return {id:7,name:'Example',refresh_command_id:12};}
  });
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../web/library.js'),'utf8'),context);
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../web/library-care.js'),'utf8'),context);
  context.artistDownloadChoices = (...args)=>picks.push(args);
  context.addArtistModal({name:'Example',mbid:'example'});
  return {context,fields,button,requests,picks};
}

test('every add starts with all albums and immediate search, regardless of previous choices', async()=>{
  const f=fixture();
  assert.equal(f.fields.get('#f_add_mode').value,'all');
  assert.equal(f.fields.get('#f_search').checked,true);
  assert.equal(f.fields.get('#f_monitor_new').value,'all');
  await f.button.onclick({currentTarget:f.button});
  assert.equal(f.requests[0].body.monitor,'all');
  assert.equal(f.requests[0].body.search,true);
  assert.equal(f.picks.length,0);
  assert.equal(f.context.location.hash,'#/artist/7');
});

for (const mode of ['albums','songs']) test(mode+' waits for explicit choices and opens the corresponding picker',async()=>{
  const f=fixture(), choice=f.fields.get('#f_add_mode');
  choice.value=mode;choice.onchange();
  assert.equal(f.fields.get('#f_search').checked,false);
  assert.equal(f.fields.get('#f_search').disabled,true);
  assert.equal(f.fields.get('#f_monitor_new').value,'none');
  await f.button.onclick({currentTarget:f.button});
  assert.equal(f.requests.length,1);
  assert.equal(f.requests[0].body.monitor,'none');
  assert.equal(f.requests[0].body.search,false);
  assert.equal(f.requests[0].body.monitor_new,'none');
  assert.equal(f.picks[0][1],mode);
  assert.equal(f.picks[0][0].refresh_command_id,12);
  assert.equal(f.context.location.hash,'');
});

test('browse-only imports remain unmonitored',()=>{
  const {context}=fixture();
  const body=context.artistAddRequest({mbid:'example'},{},true);
  assert.equal(body.monitor,'none');assert.equal(body.search,false);assert.equal(body.monitor_new,'none');
});

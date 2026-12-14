const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

test('naming settings offer disambiguation for artist folders, album folders and tracks', async () => {
  const pages = [], fields = [], node = {textContent:'', addEventListener(){}};
  const ctx = vm.createContext({
    ACT:{}, S:{config:{media:{}}, platform:'windows'}, B:'',
    page:(re,fn)=>pages.push([re,fn]), esc:String, icon:()=>'', tbtn:()=>'',
    GET:async()=>[], POST:async()=>({single:'',multi:''}),
    flat:()=>({}), formHtml:defs=>{fields.push(...defs);return '';},
    readForm:()=>({media:{}}), $:()=>node, $$:()=>[], document:{}
  });
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../web/settings.js'),'utf8'),ctx);
  await pages.find(([re])=>re.test('/settings/media'))[1](null,{innerHTML:''});
  const get=key=>fields.find(f=>f.k==='media.'+key).extra;
  assert.match(get('artist_folder_format'),/\{Artist Disambiguation\}/);
  assert.doesNotMatch(get('artist_folder_format'),/\{Album Disambiguation\}/);
  for(const field of ['album_folder_format','standard_track_format','multi_disc_track_format']){
    assert.match(get(field),/\{Artist Disambiguation\}/);
    assert.match(get(field),/\{Album Disambiguation\}/);
  }
});

test('inserting a naming token respects the cursor and replaces a selection', () => {
  const field={value:'Artist - Album',selectionStart:0,selectionEnd:6,focus(){},
    setSelectionRange(start,end){this.selectionStart=start;this.selectionEnd=end;},
    dispatchEvent(event){this.event=event.type;}};
  const ctx=vm.createContext({ACT:{},page(){},document:{getElementById:()=>field},Event:class{constructor(type){this.type=type;}}});
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../web/settings.js'),'utf8'),ctx);
  ctx.ACT.tok({dataset:{f:'artist',t:'{Artist Disambiguation}'}});
  assert.equal(field.value,'{Artist Disambiguation} - Album');
  assert.equal(field.selectionStart,'{Artist Disambiguation}'.length);
  assert.equal(field.event,'input');
});

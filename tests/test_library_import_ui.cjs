const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
const path=require('node:path');

function fixture(row) {
  const cells={'.match':{innerHTML:''},'.act':{innerHTML:''},select:{value:'',onchange:null},'[data-act="imp-add"]':{disabled:true}};
  const tr={isConnected:true};
  const ctx=vm.createContext({ACT:{},window:{_imp:[row]},store:()=>null,page(){},esc:String,icon:()=>'',
    lastPart:p=>p.split(/[\\/]/).pop(),$: (selector,root)=>selector.startsWith('tr[')?tr:cells[selector]});
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../web/library.js'),'utf8'),ctx);
  return {ctx,cells,tr};
}

test('a 100% upstream artist score is not treated as a folder match',()=>{
  const row={path:'/music/2001 - Now That’s What I Call Christmas',match_kind:'artist',cands:[{mbid:'wrong',name:'Windows98',score:100}]};
  const {ctx,cells}=fixture(row);assert.equal(ctx.impConfident(row),null);ctx.impDrawMatch(0);
  assert.doesNotMatch(cells['.match'].innerHTML,/100%/);assert.match(cells['.match'].innerHTML,/Search suggestion/);
  assert.match(cells['.act'].innerHTML,/Change match/);assert.match(cells['.act'].innerHTML,/disabled/);
});

test('compilation candidates require edition review and are never bulk artist imports',()=>{
  const row={path:'/music/Compilation',match_kind:'album',file_count:20,cands:[{title:'Compilation',artist:'Various Artists',date:'2001',tracks:20,release_mbid:'release'}]};
  const {ctx,cells}=fixture(row);assert.equal(ctx.impConfident(row),null);ctx.impDrawMatch(0);
  assert.match(cells['.match'].innerHTML,/Choose a release \/ edition/);assert.match(cells['.act'].innerHTML,/Review album/);
  assert.match(cells['.act'].innerHTML,/disabled/);
});

test('an explicit single-release link selects that edition but still requires review',()=>{
  const row={path:'/music/Compilation',match_kind:'album',explicit_match:true,cands:[{title:'Compilation',artist:'Various Artists',release_mbid:'release'}]};
  const {ctx,cells}=fixture(row);ctx.impDrawMatch(0);
  assert.match(cells['.match'].innerHTML,/value="0" selected/);assert.doesNotMatch(cells['.act'].innerHTML,/disabled/);
  assert.match(cells['.act'].innerHTML,/Review album/);
});

test('ambiguous artist names are left for a choice; explicit choices survive bulk matching',()=>{
  const row={path:'/music/The Band',match_kind:'artist',cands:[{name:'The Band',mbid:'a'},{name:'The Band',mbid:'b'}]};
  const {ctx}=fixture(row);assert.equal(ctx.impConfident(row),null);
  row.manualChoice='b';assert.equal(ctx.impConfident(row).mbid,'b');
});

test('late automatic search results cannot overwrite a newer manual match',async()=>{
  const row={path:'/music/Album',match_kind:'album',cands:[]};const {ctx,cells}=fixture(row);const pending=[];
  ctx.GET=url=>new Promise(resolve=>pending.push({url,resolve}));
  const auto=ctx.impMatch(0);const manual=ctx.impMatch(0,{kind:'album',term:'https://musicbrainz.org/release/chosen'});
  pending[1].resolve({match_kind:'album',explicit_match:true,candidates:[{title:'Chosen edition',artist:'Various Artists'}]});await manual;
  pending[0].resolve({match_kind:'artist',candidates:[{name:'Wrong artist',mbid:'wrong'}]});await auto;
  assert.equal(row.match_kind,'album');assert.equal(row.cands[0].title,'Chosen edition');
  assert.match(pending[1].url,/path=%2Fmusic%2FAlbum/);assert.match(cells['.match'].innerHTML,/Chosen edition/);
});

test('plugin cards use direct package downloads and distinguish included connectors',()=>{
  const ctx=vm.createContext({page(){},esc:String});vm.runInContext(fs.readFileSync(path.join(__dirname,'../web/plugins.js'),'utf8'),ctx);
  const youtube=ctx.pluginCard({id:'youtube',kind:'package',installed:true,managed:true,enabled:true,title:'YouTube',tagline:'Songs',description:'Optional',package_release:'0.9.19',command:'/config/provider',downloads:[{label:'Windows',url:'https://github.com/apristel/audarr/releases/download/v0.9.19/audarr-youtube.exe'}]},{release:'0.9.19'});
  assert.match(youtube,/releases\/download\/v0.9.19\/audarr-youtube.exe/);assert.match(youtube,/data-plugin-uninstall/);assert.match(youtube,/data-plugin-enable/);
  assert.doesNotMatch(youtube,/apristel.github.io/);
  const soulseek=ctx.pluginCard({id:'soulseek',kind:'connector',installed:true,title:'Soulseek',tagline:'Peers',description:'Included',downloads:[]},{release:'0.9.19'});
  assert.match(soulseek,/Included connector/);assert.doesNotMatch(soulseek,/data-plugin-install|data-plugin-uninstall/);
});

test('feature plugins have independent versions and do not expose source-connector settings',()=>{
  const ctx=vm.createContext({page(){},esc:String});vm.runInContext(fs.readFileSync(path.join(__dirname,'../web/plugins.js'),'utf8'),ctx);
  const html=ctx.pluginCard({id:'lyrics',kind:'feature',capability:'lyrics.lookup',installed:true,enabled:true,installed_version:'0.1.0',version:'0.2.0',update_available:true,compatible:true,runtime_ready:true,min_core:'0.9.21',title:'Lyrics',downloads:[]},{});
  assert.match(html,/Installed 0.1.0/);assert.match(html,/Update 0.2.0 available/);assert.match(html,/data-plugin-install="lyrics"/);
  assert.doesNotMatch(html,/data-plugin-config|soulseek-settings|YouTube/);
});

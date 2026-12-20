const {test}=require('node:test');const assert=require('node:assert/strict');const fs=require('node:fs');const vm=require('node:vm');
function fixture(){const ctx=vm.createContext({page(){},ACT:{},esc:s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;'),qpill:()=>'',ago:()=>'',Date});vm.runInContext(fs.readFileSync('web/activity.js','utf8'),ctx);return ctx;}
test('history distinguishes empty searches, rejected releases and incomplete searches',()=>{
 const ctx=fixture(),row={event:'searchFailed',artist_id:1,album_id:2,date:0};
 assert.match(ctx.historyTable([{...row,data:{results:0,reason:'no results'}}]),/>Nothing found</);
 const legacy=ctx.historyTable([{...row,data:{results:3,reason:'Artist name not found'}}]);
 assert.match(legacy,/>No suitable release</);assert.match(legacy,/3 results rejected/);assert.match(legacy,/Reported reason/);
 assert.match(ctx.historyTable([{...row,data:{results:3,limited:true}}]),/>Search incomplete</);
 assert.match(ctx.historyTable([{...row,data:{results:0,errors:['offline']}}]),/>Search incomplete</);
});
test('saved search evidence escapes indexer metadata and shows the checked pages',()=>{
 const html=fixture().historySearchDetails({results:12,rejected_releases:[{title:'<script>bad</script>',indexer:'<img>',rejections:['wrong <artist>']}],attempts:[{indexer:'<img>',type:'search',artist:'Artist',album:'Album',offset:100,returned:100}]});
 assert.match(html,/1 of 12/);assert.match(html,/offset 100/);assert.match(html,/&lt;script&gt;/);assert.doesNotMatch(html,/<script>|<img>/);
});
test('history sorting toggles and resets pagination without changing the event filter',()=>{
 const ctx=fixture();ctx.refreshPage=()=>{};
 vm.runInContext("histPage=3;histEvent='grabbed'",ctx);
 ctx.ACT['h-sort']({dataset:{key:'artist'}});
 assert.equal(vm.runInContext('[histPage,histEvent,histSort,histDir].join()',ctx),'1,grabbed,artist,asc');
 assert.match(ctx.historyTable([]),/aria-sort="ascending"/);
 ctx.ACT['h-sort']({dataset:{key:'artist'}});
 assert.equal(vm.runInContext('histDir',ctx),'desc');
 assert.doesNotMatch(ctx.historyTable([],true),/h-sort/);
});

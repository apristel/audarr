const {test}=require('node:test');const assert=require('node:assert/strict');const fs=require('node:fs');const vm=require('node:vm');
function fixture(){
 const nodes={},calls=[],saved=[];let dialog;
 const element=()=>({value:'',checked:false,disabled:false,files:[],textContent:'',innerHTML:'',isConnected:true});
 const ctx=vm.createContext({B:'',esc:String,icon:()=>'',toast(){},FileReader:class{readAsDataURL(){this.result='data:image/png;base64,dGVzdA==';this.onload();}},
  $:(s,m)=>m.nodes[s]||(m.nodes[s]=element()),
  modal:(title,html,options)=>dialog={title,html,options,nodes:{},isConnected:true},closeModal:m=>m.isConnected=false,
  POST:async(url,body)=>{calls.push([url,body]);if(ctx.fail)throw Error('Image could not be read');if(ctx.post)return ctx.post(url,body);return url.endsWith('/preview')?{preview:'token',image:'data:image/jpeg;base64,aW1hZ2U=',width:300,height:300}:{ok:true,artwork_version:10};}
 });
 const source=fs.readFileSync(require('node:path').join(__dirname,'../web/library.js'),'utf8');
 vm.runInContext(source.slice(source.indexOf('function chooseAlbumArtwork('),source.indexOf('async function embedAlbumArtwork(')),ctx);
 ctx.embedAlbumArtwork=al=>calls.push(['embed',al.id]);ctx.chooseAlbumArtwork({id:2,title:'Album',artist_name:'Artist'},result=>saved.push(result));
 return {ctx,calls,saved,dialog,get:s=>ctx.$(s,dialog)};
}
test('artwork preview never saves until the user clicks Save, and keeps embedding optional',async()=>{
 const f=fixture();f.get('#artwork-url').value='https://example.test/cover.jpg';await f.get('#artwork-load').onclick();
 assert.equal(f.calls.length,1);assert.equal(f.get('#artwork-save').disabled,false);assert.match(f.get('#artwork-preview').innerHTML,/Artwork preview/);
 await f.get('#artwork-save').onclick();assert.equal(f.calls.length,2);assert.equal(f.saved.length,1);assert.equal(f.dialog.isConnected,false);
});
test('embedding starts only after a cover is saved and the option was selected',async()=>{
 const f=fixture();f.get('#artwork-url').value='https://example.test/cover.jpg';await f.get('#artwork-load').onclick();f.get('#artwork-embed-on-save').checked=true;
 await f.get('#artwork-save').onclick();assert.equal(f.calls[1][0],'/album/2/artwork');assert.deepEqual(f.calls[2],['embed',2]);
});
test('failed preview preserves input and leaves Save disabled',async()=>{
 const f=fixture();f.ctx.fail=true;f.get('#artwork-url').value='https://example.test/page';await f.get('#artwork-load').onclick();
 assert.equal(f.get('#artwork-url').value,'https://example.test/page');assert.equal(f.get('#artwork-save').disabled,true);assert.match(f.get('#artwork-message').textContent,/could not/);
});
test('a changed URL invalidates a pending response and a failed save can be retried',async()=>{
 const f=fixture();let done;f.ctx.post=()=>new Promise(resolve=>done=resolve);f.get('#artwork-url').value='https://example.test/old';const pending=f.get('#artwork-load').onclick();
 f.get('#artwork-url').value='https://example.test/new';f.get('#artwork-url').oninput();done({preview:'old',image:'old',width:1,height:1});await pending;
 assert.equal(f.get('#artwork-save').disabled,true);
 f.ctx.post=null;await f.get('#artwork-load').onclick();f.ctx.fail=true;await f.get('#artwork-save').onclick();
 assert.equal(f.dialog.isConnected,true);assert.equal(f.get('#artwork-save').disabled,false);assert.equal(f.get('#artwork-url').disabled,false);
});


test('artist image previews and saves through artist endpoints',async()=>{
 const nodes={},calls=[];let dialog,saved;
 const element=()=>({value:'',disabled:false,files:[],textContent:'',innerHTML:'',isConnected:true});
 const ctx=vm.createContext({esc:String,icon:()=>'',toast(){},$:(s,m)=>m.nodes[s]||(m.nodes[s]=element()),
  modal:(title,html,options)=>dialog={title,html,options,nodes:{},isConnected:true},closeModal:m=>m.isConnected=false,
  POST:async(url,body)=>{calls.push([url,body]);return url.endsWith('/preview')?{preview:'token',image:'data:image/jpeg;base64,aW1hZ2U=',width:300,height:300}:{ok:true,artwork_version:10};}});
 const source=fs.readFileSync(require('node:path').join(__dirname,'../web/library.js'),'utf8');
 vm.runInContext(source.slice(source.indexOf('function chooseArtistArtwork('),source.indexOf('function chooseAlbumArtwork(')),ctx);
 ctx.chooseArtistArtwork({id:5,name:'Artist'},result=>saved=result);
 const get=s=>ctx.$(s,dialog);get('#artwork-url').value='https://example.test/artist.jpg';await get('#artwork-load').onclick();
 assert.equal(calls[0][0],'/artist/5/artwork/preview');assert.equal(get('#artwork-save').disabled,false);
 await get('#artwork-save').onclick();assert.equal(calls[1][0],'/artist/5/artwork');assert.equal(saved.artwork_version,10);assert.equal(dialog.isConnected,false);
});

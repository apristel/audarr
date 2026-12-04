const {test}=require('node:test');const assert=require('node:assert/strict');const fs=require('node:fs');const vm=require('node:vm');
const source=fs.readFileSync(require('node:path').join(__dirname,'../web/buddy-avatar.js'),'utf8');const ctx=vm.createContext({});vm.runInContext(source,ctx);
test('avatar crop keeps a square within wide tall and zoomed images at every slider extreme',()=>{
 for(const [w,h] of [[1600,600],[600,1600],[256,256]])for(const zoom of [1,2,4])for(const x of [0,50,100])for(const y of [0,50,100]){
  const crop=ctx.buddyCrop(w,h,zoom,x,y);assert.ok(crop.size>0);assert.ok(crop.x>=0&&crop.y>=0);assert.ok(crop.x+crop.size<=w+.001);assert.ok(crop.y+crop.size<=h+.001);
 }
 assert.equal(ctx.buddyCrop(1000,500,1,50,50).x,250);assert.equal(ctx.buddyCrop(500,1000,1,50,50).y,250);
});

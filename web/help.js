'use strict';
function helpInline(value){
  let out=esc(value);
  out=out.replace(/\[([^\]]+)\]\(([^)]+)\)/g,(_m,label,url)=>{
    if(/^[\w-]+\.md(?:#[\w-]+)?$/.test(url))return '<a href="#/help/'+url.split('.')[0]+'">'+label+'</a>';
    if(/^https?:\/\//i.test(url))return '<a href="'+url.replace(/"/g,'&quot;')+'" target="_blank" rel="noopener noreferrer">'+label+'</a>';
    return label;
  });
  return out.replace(/`([^`]+)`/g,'<code>$1</code>').replace(/\*\*([^*]+)\*\*/g,'<strong>$1</strong>');
}
function helpMarkdown(raw){
  let result='',list=false,code=false;
  for(const line of raw.split(/\r?\n/)){
    if(line.startsWith('```')){if(list){result+='</ul>';list=false;}result+=code?'</code></pre>':'<pre><code>';code=!code;continue;}
    if(code){result+=esc(line)+'\n';continue;}
    const bullet=/^\s*[-*] (.*)/.exec(line),heading=/^(#{1,4})\s+(.+)/.exec(line);
    if(!bullet&&list){result+='</ul>';list=false;}
    if(bullet){if(!list){result+='<ul>';list=true;}result+='<li>'+helpInline(bullet[1])+'</li>';}
    else if(heading){const n=heading[1].length;result+='<h'+n+'>'+helpInline(heading[2])+'</h'+n+'>';}
    else if(line.trim())result+='<p>'+helpInline(line)+'</p>';
  }
  if(list)result+='</ul>';if(code)result+='</code></pre>';return result;
}
page(/^\/help(?:\/([\w-]+))?$/,async(match,el)=>{
  const item=HELP_DOCS.find(d=>d.id===match[1]);
  if(item){el.innerHTML='<div class="page help-page"><a href="#/help">← All help guides</a><article class="section help-article">'+helpMarkdown(item.text)+'</article></div>';return;}
  el.innerHTML='<div class="page help-page"><h1>Help & guides</h1><p class="muted">Find your way around Audarr, from first setup to playing and sharing your music.</p><label for="help-search">Search guides</label><input id="help-search" type="search" placeholder="Try mixtapes, Buddies or library import"><div id="help-list" class="help-grid"></div></div>';
  const draw=()=>{const q=$('#help-search',el).value.trim().toLowerCase(),items=HELP_DOCS.filter(d=>(d.title+' '+d.text).toLowerCase().includes(q));$('#help-list',el).innerHTML=items.length?items.map(d=>'<a class="section help-card" href="#/help/'+esc(d.id)+'"><strong>'+esc(d.title)+'</strong><span>Read guide →</span></a>').join(''):'<p class="muted">No guides match that search.</p>';};
  $('#help-search',el).oninput=draw;draw();
});

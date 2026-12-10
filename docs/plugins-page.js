'use strict';
const managerTabs=Array.from(document.querySelectorAll('[data-manager-view]'));
function showManagerView(button) {
  for(const tab of managerTabs){
    const active=tab===button;tab.setAttribute('aria-selected',String(active));tab.tabIndex=active?0:-1;
    document.getElementById(tab.getAttribute('aria-controls')).hidden=!active;
  }
}
managerTabs.forEach((button,index)=>{
  button.addEventListener('click',()=>showManagerView(button));
  button.addEventListener('keydown',event=>{
    const next=event.key==='ArrowRight'?(index+1)%managerTabs.length:event.key==='ArrowLeft'?(index+managerTabs.length-1)%managerTabs.length:event.key==='Home'?0:event.key==='End'?managerTabs.length-1:null;
    if(next===null)return;event.preventDefault();showManagerView(managerTabs[next]);managerTabs[next].focus();
  });
});

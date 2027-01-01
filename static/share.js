const token=location.pathname.split('/')[2];
const app=document.getElementById('app');
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;',
'>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt=n=>!n?'—':n<1024?n+' B':n<1048576?(n/1024).toFixed(1)+' KB':
n<1073741824?(n/1048576).toFixed(1)+' MB':(n/1073741824).toFixed(2)+' GB';
const folderIcon='<svg width="34" height="34" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>';
const fileIcon='<svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M6 2h8l4 4v16H6z"/><path d="M14 2v4h4"/></svg>';
let DATA=null,curPath=null,view=localStorage.getItem('tgdrive-share-view')||'list';
function thumb(it){
if(it.kind==='folder')return folderIcon;
const mime=it.mime||'';
if(mime.startsWith('image/'))return '<img loading="lazy" src="/s/'+token+'/preview?i='+it.i+'">';
if(mime.startsWith('video/'))return '<video preload="metadata" muted src="/s/'+token+'/preview?i='+it.i+'#t=0.1"></video>';
return fileIcon}
function children(){
const prefix=curPath+'/';
return DATA.items.filter(it=>it.path.startsWith(prefix)&&
!it.path.slice(prefix.length).includes('/'))
.sort((a,b)=>(a.kind===b.kind?a.name.localeCompare(b.name):a.kind==='folder'?-1:1))}
function render(){
const parts=curPath.split('/');
const crumbs=parts.map((p,i)=>'<a data-crumb="'+i+'">'+esc(p)+'</a>').join(' / ');
const kids=DATA.kind==='file'?DATA.items:children();
const actions=it=>it.kind==='file'
?'<a class="btn" href="/s/'+token+'/preview?i='+it.i+'" target="_blank" rel="noopener">Preview</a> '+
'<a class="btn" href="/s/'+token+'/download?i='+it.i+'">Download</a>':'';
app.innerHTML='<div class="toolbar"><span class="muted">Shared via GramDrive — no account needed.'+
(DATA.expires?' Expires '+new Date(DATA.expires*1000).toLocaleDateString()+'.':'')+'</span>'+
'<span style="flex:1"></span>'+(DATA.permission==='edit'&&DATA.kind==='folder'
?'<label class="btn">Upload file<input id="upFile" type="file" hidden></label> ':'')
+'<button id="viewBtn">'+(view==='grid'?'List view':'Grid view')+'</button></div>'+
'<div class="crumbs">'+crumbs+'</div>'+
(kids.length?(view==='grid'
?'<div class="grid">'+kids.map(it=>'<div class="tile"><div class="thumb" data-open="'+esc(it.path)+'">'+thumb(it)+'</div>'+
'<div style="word-break:break-all;margin:8px 0">'+esc(it.name)+'</div>'+
'<div class="muted">'+(it.kind==='folder'?'Folder':fmt(it.size))+'</div><p>'+actions(it)+'</p></div>').join('')+'</div>'
:'<table><thead><tr><th>Name</th><th>Size</th><th></th></tr></thead><tbody>'+
kids.map(it=>'<tr class="node"><td class="name" data-open="'+esc(it.path)+'">'+thumb(it)+esc(it.name)+'</td>'+
'<td class="muted">'+(it.kind==='folder'?'—':fmt(it.size))+'</td>'+
'<td style="text-align:right">'+actions(it)+'</td></tr>').join('')+'</tbody></table>')
:'<p class="muted">Nothing here.</p>');
const up=document.getElementById('upFile');
if(up)up.onchange=async()=>{if(!up.files[0])return;
const fd=new FormData();fd.append('file',up.files[0]);
const r=await fetch('/s/'+token+'/upload',{method:'POST',body:fd});
if(r.ok)location.reload();
else{const d=await r.json().catch(()=>({}));
alert(d.error||'Upload failed')}};
document.getElementById('viewBtn').onclick=()=>{
view=view==='grid'?'list':'grid';
localStorage.setItem('tgdrive-share-view',view);render()};
app.querySelectorAll('[data-crumb]').forEach(a=>a.onclick=()=>{
curPath=parts.slice(0,+a.dataset.crumb+1).join('/');render()});
app.querySelectorAll('[data-open]').forEach(el=>el.onclick=()=>{
const it=DATA.items.find(x=>x.path===el.dataset.open);
if(it&&it.kind==='folder'){curPath=it.path;render()}
else if(it)window.open('/s/'+token+'/preview?i='+it.i,'_blank')})}
async function load(){
const r=await fetch('/api/share/'+token);
const d=await r.json();
if(!r.ok){app.innerHTML='<div class="card"><h1>Link unavailable</h1><p class="muted">'+
esc(d.error||'This share link is invalid or expired.')+'</p></div>';return}
if(d.password_required){
app.innerHTML='<div class="card"><h1>'+esc(d.name)+'</h1><p class="muted">This share is '+
'password protected.</p><input id="pw" type="password" '+
'placeholder="Password"><p><button id="go">Unlock</button></p>'+
'<div class="error" id="err"></div></div>';
document.getElementById('go').onclick=async()=>{
const res=await fetch('/s/'+token+'/unlock',{method:'POST',
headers:{'Content-Type':'application/json'},
body:JSON.stringify({password:document.getElementById('pw').value})});
if(res.ok)load();else document.getElementById('err').textContent=
'Wrong password.'};
return}
DATA=d;curPath=d.name;render()}
load();

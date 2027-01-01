function parseCsv(text){const rows=[];let row=[],cell='',quoted=false;
for(let i=0;i<text.length;i++){const ch=text[i];
if(quoted){if(ch==='"'){if(text[i+1]==='"'){cell+='"';i++}else quoted=false}
else cell+=ch}
else if(ch==='"'&&cell==='')quoted=true;
else if(ch===','){row.push(cell);cell=''}
else if(ch==='\n'||ch==='\r'){if(ch==='\r'&&text[i+1]==='\n')i++;
row.push(cell);cell='';rows.push(row);row=[]}
else cell+=ch}
if(cell!==''||row.length){row.push(cell);rows.push(row)}
return rows.filter(r=>r.length>1||r[0]!=='')}
function csvCell(v){return /[",\n\r]/.test(v)?'"'+v.replace(/"/g,'""')+'"':v}
const q=new URLSearchParams(location.search),id=q.get('id');
const app=location.pathname.split('/').pop();
const names={document:'Document Opener',video:'Video Opener',
pdf:'PDF Opener',spreadsheet:'Spreadsheet Opener',ppt:'PPT Opener'};
document.getElementById('appName').textContent=names[app]||'Opener';
const stage=document.getElementById('stage');
let mode='text',fileName='';
function escHtml(t){return String(t??'').replace(/[&<>"']/g,ch=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]))}
async function load(){
let d;
try{const r=await fetch('/api/opener/text?id='+id);
d=await r.json();
if(!r.ok)throw new Error(d.error||'Could not load document')}
catch(e){stage.innerHTML='<div class="card"><h3>Could not load this '+
'document</h3><p class="muted">'+escHtml(e.message)+'</p>'+
'<button onclick="load()">Retry</button></div>';return}fileName=d.name||'';window.__author=d.author||'Me';
document.getElementById('fileName').textContent=fileName;
document.title=(names[app]||'Opener')+' — '+fileName;
if(app==='video'){mode='view';
stage.innerHTML='<div id="toolbar">'+
'<button data-film="play">Play / Pause</button>'+
'<button data-film="back">-10s</button><button data-film="fwd">+10s</button>'+
'<button data-film="loop">Loop</button>'+
'<select id="speed"><option>0.5</option><option selected>1</option>'+
'<option>1.5</option><option>2</option></select>'+
'<input id="vol" type="range" min="0" max="1" step="0.05" value="1" '+
'style="width:110px" title="Volume">'+
'<button data-film="full">Fullscreen</button></div>'+
'<video id="filmVideo" controls autoplay src="/api/preview?id='+id+'">'+
'<track kind="subtitles" label="Subtitles" default src="/api/subtitle?id='+
id+'"></video>';
const fv=document.getElementById('filmVideo');
stage.querySelectorAll('[data-film]').forEach(b=>b.onclick=()=>{
const a=b.dataset.film;
if(a==='play')fv.paused?fv.play():fv.pause();
else if(a==='back')fv.currentTime=Math.max(0,fv.currentTime-10);
else if(a==='fwd')fv.currentTime+=10;
else if(a==='loop'){fv.loop=!fv.loop;
document.getElementById('note').textContent='Loop '+(fv.loop?'on':'off')}
else if(a==='full')fv.requestFullscreen&&fv.requestFullscreen()});
document.getElementById('speed').onchange=e=>fv.playbackRate=+e.target.value;
document.getElementById('vol').oninput=e=>fv.volume=+e.target.value;
document.getElementById('note').textContent=
'Video Opener player with sidecar subtitles. Trimming/rendering is not '+
'bundled; comments and presence work below.'}
else if(app==='pdf'){mode='view';
stage.innerHTML='<div id="toolbar">'+
'<button data-zoom="out">Zoom -</button>'+
'<button data-zoom="fit">Fit page</button>'+
'<button data-zoom="in">Zoom +</button>'+
'<a href="/api/download?id='+id+'"><button>Download PDF</button></a></div>'+
'<iframe id="pdfFrame" src="/api/preview?id='+id+'#zoom=page-fit"></iframe>';
let zoom=100;
stage.querySelectorAll('[data-zoom]').forEach(b=>b.onclick=()=>{
const a=b.dataset.zoom;
zoom=a==='fit'?'page-fit':Math.min(300,Math.max(25,
(typeof zoom==='number'?zoom:100)+(a==='in'?25:-25)));
document.getElementById('pdfFrame').src=
'/api/preview?id='+id+'#zoom='+zoom});
document.getElementById('note').textContent=
'PDF Opener viewer. Annotate via comments below; PDF write-back is not bundled.'}
else if(app==='spreadsheet'&&/\.csv$/i.test(fileName)){mode='grid';
const rows=parseCsv(d.text||'');
const cols=Math.max(1,...rows.map(r=>r.length));
stage.innerHTML='<div id="toolbar">'+
'<button id="addRow">+ Row</button><button id="addCol">+ Column</button>'+
'<button id="delRow">Delete last row</button>'+
'<button id="sumCol">Sum first column</button></div>'+
'<table id="gridTable">'+rows.map(r=>'<tr>'+Array.from({length:cols},
(_,i)=>'<td><input value="'+escHtml(r[i]||'')+
'"></td>').join('')+'</tr>').join('')+'</table>';
const gt=document.getElementById('gridTable');
document.getElementById('addRow').onclick=()=>{
const n=gt.rows[0]?gt.rows[0].cells.length:1;
const tr=gt.insertRow();
for(let i=0;i<n;i++)tr.insertCell().innerHTML='<input value="">'};
document.getElementById('addCol').onclick=()=>{
[...gt.rows].forEach(tr=>tr.insertCell().innerHTML='<input value="">')};
document.getElementById('delRow').onclick=()=>{
if(gt.rows.length>1)gt.deleteRow(gt.rows.length-1)};
document.getElementById('sumCol').onclick=()=>{
let total=0;
[...gt.rows].forEach(tr=>{const v=parseFloat(
tr.cells[0].querySelector('input').value);if(!isNaN(v))total+=v});
document.getElementById('note').textContent=
'First column total: '+total}}
else if(app==='ppt'){mode='desk';
const slides=(d.text||'').split(/\n{2,}/).filter(x=>x.trim().length);
stage.innerHTML='<div id="toolbar"><button id="addSlide">+ Slide</button></div>'+
'<div id="slides">'+(slides.length?slides:['']).map((t,i)=>
'<div class="slide"><h3>Slide '+(i+1)+'</h3>'+
'<div contenteditable="true" class="slide-body">'+escHtml(t)+
'</div></div>').join('')+'</div>';
document.getElementById('addSlide').onclick=()=>{
const box=document.getElementById('slides');
const n=box.querySelectorAll('.slide').length+1;
box.insertAdjacentHTML('beforeend','<div class="slide"><h3>Slide '+n+
'</h3><div contenteditable="true" class="slide-body"></div></div>')};
if(d.note)document.getElementById('note').textContent=d.note}
else{mode='text';
const paras=(d.text||'').split(/\n{2,}|\n/).filter(x=>x.trim().length);
stage.innerHTML='<div id="toolbar">'+
[['bold','<b>B</b>'],['italic','<i>I</i>'],['underline','<u>U</u>'],
['h1','Heading'],['h2','Subheading'],['ul','• List'],['ol','1. List'],
['quote','Quote'],['p','Paragraph'],['undo','Undo'],['redo','Redo'],
['left','Align left'],['center','Centre'],['right','Align right']].map(b=>
'<button data-fmt="'+b[0]+'">'+b[1]+'</button>').join('')+'</div>'+
'<div id="editor" contenteditable="true">'+
(paras.length?paras.map(p=>'<p>'+escHtml(p)+'</p>').join(''):'<p></p>')+
'</div>';
stage.querySelectorAll('[data-fmt]').forEach(b=>b.onclick=()=>{
document.getElementById('editor').focus();
const f=b.dataset.fmt;
if(f==='h1')document.execCommand('formatBlock',false,'h1');
else if(f==='h2')document.execCommand('formatBlock',false,'h2');
else if(f==='p')document.execCommand('formatBlock',false,'p');
else if(f==='quote')document.execCommand('formatBlock',false,'blockquote');
else if(f==='ul')document.execCommand('insertUnorderedList');
else if(f==='ol')document.execCommand('insertOrderedList');
else if(f==='left')document.execCommand('justifyLeft');
else if(f==='center')document.execCommand('justifyCenter');
else if(f==='right')document.execCommand('justifyRight');
else document.execCommand(f)});
if(d.note)document.getElementById('note').textContent=d.note}
loadComments();heartbeat();setInterval(heartbeat,10000)}
async function loadComments(){
const r=await fetch('/api/comments?id='+id);const d=await r.json();
document.getElementById('comments').innerHTML=
(d.comments||[]).map(c=>'<p><b>'+escHtml(c.author)+'</b> '+escHtml(c.body)+'</p>').join('')
||'<p class="muted">No comments yet.</p>'}
document.getElementById('cadd').onclick=async()=>{
const body=document.getElementById('cbody').value.trim();if(!body)return;
await fetch('/api/comments',{method:'POST',
headers:{'Content-Type':'application/json'},
body:JSON.stringify({id:id,author:window.__author||'Me',body:body})});
document.getElementById('cbody').value='';loadComments()};
async function heartbeat(){
const r=await fetch('/api/collab/presence',{method:'POST',
headers:{'Content-Type':'application/json'},
body:JSON.stringify({id:id,name:window.__author||'Me',cursor:{app:app}})});
const d=await r.json();
document.getElementById('presence').textContent=
(d.presence||[]).length+' here now'}
document.getElementById('saveBtn').onclick=async()=>{
if(mode==='view'){document.getElementById('note').textContent='Viewer mode: nothing to save here. Use comments to annotate.';return}
let text;
if(mode==='grid'){text=[...stage.querySelectorAll('tr')].map(tr=>
[...tr.querySelectorAll('input')].map(i=>csvCell(i.value)).join(',')).join('\n')}
else if(mode==='desk')text=[...stage.querySelectorAll('.slide-body')]
.map(el=>el.innerText).join('\n\n');
else text=document.getElementById('editor').innerText;
const r=await fetch('/api/opener/save-direct',{method:'POST',
headers:{'Content-Type':'application/json'},
body:JSON.stringify({id:id,text:text})});
const d=await r.json();
document.getElementById('note').textContent=r.ok?
'Saved to GramDrive ('+d.size+' bytes). Previous version kept in history.':
('Save failed: '+(d.error||r.status))};
load();

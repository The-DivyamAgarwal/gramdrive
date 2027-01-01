const app=document.getElementById('app');
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const folderIcon='<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#0f6b4f" stroke-width="2"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>';
const fileIcon='<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#6b7268" stroke-width="2"><path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><path d="M14 3v6h6"/></svg>';
async function api(path,opts){const r=await fetch(path,opts);const d=await r.json().catch(()=>({}));
if(!r.ok)throw new Error(d.error||('HTTP '+r.status));return d}
const post=(path,body)=>api(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
let trail=[{id:'root',name:'My Drive'}];

async function boot(){const s=await api('/api/state');
const avatar=document.getElementById('avatar');
avatar.hidden=!s.logged_in;
avatar.textContent=s.logged_in?(s.full_name||s.username).trim().split(/\s+/)
.map(w=>w[0]).join('').slice(0,2).toUpperCase():'';
avatar.title=s.logged_in?(s.full_name||s.username):'';
document.getElementById('topSearchWrap').hidden=!s.logged_in;
document.getElementById('settingsBtn').hidden=!s.logged_in;

document.getElementById('side').hidden=!s.logged_in;
if(!s.configured)return setupView(s);
if(!s.logged_in)return loginView();
homeView();}

function setupView(state){let step=1;const d={sheets_url:(state&&state.sheets_url)||'',sheets_from_file:!!(state&&state.sheets_url)};
const tour=[['Home, My Drive, Recents, Starred','Your drive at a glance: starred files, recent uploads and storage use on Home.'],
['Upload anything, even folders','Drag files or whole folders in, or use + New. Files above Telegram limits are split into chunks automatically and joined back on download.'],
['Preview in the browser','Images, video, audio, PDFs and text open inline with seeking. Videos pick up sidecar subtitles automatically.'],
['Share links','Share any file or folder with an expiring, optionally password-protected link. Recipients never see your Telegram ids.'],
['Immich photos & videos','The Immich view shows every photo and video. Per-folder toggles control what syncs.'],
['My Devices','See every device you logged in from and what you uploaded from each.'],
['Trash, duplicates, storage','Deleted files wait 30 days in Trash. The duplicate finder reclaims wasted space; the dashboard breaks down storage by type.'],
['Addons','WebDAV for GNOME Files, rclone, Nextcloud and Kodi; Jellyfin/Plex libraries; Immich external library; OCR content search.'],
['File openers + collaboration','Open documents in Document Opener, Video Opener, PDF Opener, Spreadsheet Opener or PPT Opener with save-back, version history, comments and live presence.'],
['Folder MCP servers','Turn any folder into an MCP server link for your AI tools — choose readable or writeable when you create it.'],
['Backup that looks after itself','Every change backs up the index to Telegram and pins it. Restart or log in and GramDrive restores itself if the index is missing.'],
['Security','Password or Telegram OTP login, forgot-password via Telegram, settings locked behind password/OTP, automatic updates with rollback.']];
function dots(){return '<div class="wizdots">'+[1,2,3,4,5].map(n=>
'<span class="'+(n===step?'on':'')+'"></span>').join('')+'</div>'}
function show(){let body='';
if(step===1)body=`<h2>Welcome to GramDrive</h2>
<p>Files live in Telegram, sent to a bot you own. This server keeps only the index.</p>
<label>Full name</label><input id="w_name" value="${esc(d.full_name||'')}" autocomplete="name">
<label>Telegram user id</label><input id="w_uid" value="${esc(d.user_id||'')}" inputmode="numeric">
<p class="muted">Your numeric Telegram id — message <b>@userinfobot</b> to see it.</p>
<label>Bot token</label><input id="w_tok" value="${esc(d.bot_token||'')}" placeholder="123456:ABC-DEF...">
<p class="muted">In Telegram, message <b>@BotFather</b>, send <b>/newbot</b>, copy the token, then open your new bot and press <b>Start</b>.</p>
<p><button class="primary" id="w_next">Next</button></p>`;
else if(step===2)body=`<h2>Where should files go?</h2>
<p>By default files are sent to your bot chat. A private channel keeps
them tidier and lets GramDrive pin its index backup there.</p>
<label>Private channel id (optional)</label>
<input id="w_chat" value="${esc(d.chat_id||'')}" placeholder="-100...">
<p class="muted">Create a private channel, add your bot as admin, and
paste the channel id. Leave blank to use your bot chat.</p>
<label>Google Sheets backup URL (optional, recommended)</label>
<input id="w_sheets" value="${esc(d.sheets_url||'')}" placeholder="https://script.google.com/macros/s/.../exec">
<p class="muted">Skip the restore hassle: GramDrive mirrors its index
backup to your Google Sheet on every change, and a fresh signup reads
it straight back. Make a Sheet, open Extensions → Apps Script, paste
the short script from the README, deploy as a web app (execute as you,
access: anyone with the link), and paste its URL here. No Google
password or credentials are stored — only this URL. It is also saved
to <b>sheets-sync.txt</b> next to the server, so a restart or a move to a
new server keeps syncing with no setup again.${d.sheets_from_file?' <b>Loaded from sheets-sync.txt</b> — leave it as is to keep syncing.':''}</p>
<p><button id="w_back">Back</button>
<button class="primary" id="w_next">Next</button></p>`;
else if(step===3)body=`<h2>Create your password</h2>
<label>Password (8+ characters)</label>
<input id="w_p1" type="password" autocomplete="new-password">
<label>Password again</label>
<input id="w_p2" type="password" autocomplete="new-password">
<p><button id="w_back">Back</button>
<button class="primary" id="w_next">Create my drive</button></p>`;
else if(step===4)body=`<h2>Bring your files over</h2>
<p>Import from another drive now, or skip and do it later from Backup.</p>
<label>Provider <select id="w_impProvider">
<option value="gdrive">Google Drive</option>
<option value="onedrive">OneDrive</option>
<option value="dropbox">Dropbox</option>
<option value="box">Box</option>
<option value="pcloud">pCloud</option></select></label>
<label>Access token <input id="w_impToken" type="password"></label>
<div id="whelp"></div><p><button id="w_impList">List files</button></p><div id="w_impFiles"></div>
<p><button id="w_skip">Skip for now</button>
<button class="primary" id="w_next">Continue</button></p>`;
else body=`<h2>Your GramDrive tour</h2>
<p>Take the guided tour of your new drive — arrows will point at each
part and explain what it does.</p>
<p><button class="primary" id="w_tour">Start guided tour</button>
<button id="w_done">Skip tour</button></p>`;
app.innerHTML='<div class="card wiz">'+dots()+body+
'<div class="error" id="err"></div></div>';
const err=document.getElementById('err');
const back=document.getElementById('w_back');
if(back)back.onclick=()=>{step--;show()};
const next=document.getElementById('w_next');
if(next)next.onclick=async()=>{try{
if(step===1){d.full_name=w_name.value.trim();d.user_id=w_uid.value.trim();
d.bot_token=w_tok.value.trim();
if(!d.full_name||!d.user_id||!d.bot_token)
throw new Error('Full name, user id and bot token are all required');
step=2;show()}
else if(step===2){d.chat_id=w_chat.value.trim();d.sheets_url=w_sheets.value.trim();step=3;show()}
else if(step===3){if(w_p1.value.length<8)
throw new Error('Password needs 8+ characters');
if(w_p1.value!==w_p2.value)throw new Error('Passwords do not match');
await post('/api/setup',{full_name:d.full_name,username:d.full_name,
password:w_p1.value,user_id:d.user_id,bot_token:d.bot_token,
chat_id:d.chat_id,sheets_url:d.sheets_url||''});step=4;show()}
else if(step===4){step=5;show()}
}catch(e){err.textContent=e.message}};
const skip=document.getElementById('w_skip');
if(skip)skip.onclick=()=>{step=5;show()};
const done=document.getElementById('w_done');
if(done)done.onclick=()=>boot();
const tourBtn=document.getElementById('w_tour');
if(tourBtn)tourBtn.onclick=async()=>{await boot();startTour()};
const whelp=document.getElementById('whelp');
if(whelp)whelp.innerHTML=importHelpHtml();
const impList=document.getElementById('w_impList');
if(impList)impList.onclick=async()=>{try{
const r=await post('/api/import/list',
{provider:w_impProvider.value,access_token:w_impToken.value});
const box=document.getElementById('w_impFiles');
box.innerHTML=r.files.length?r.files.map((f,i)=>
'<label><input type="checkbox" class="w_impPick" data-i="'+i+
'" style="width:auto"> '+esc(f.name)+'</label>').join('')+
'<p><button id="w_impRun">Import selected</button></p>'
:'No files found.';
const run=document.getElementById('w_impRun');
if(run)run.onclick=async()=>{try{
const picks=[...box.querySelectorAll('.w_impPick:checked')]
.map(c=>r.files[+c.dataset.i]);
const out=await post('/api/import/run',
{provider:w_impProvider.value,access_token:w_impToken.value,files:picks});
box.innerHTML='Imported '+out.imported.length+' file(s) into Imported/.';
}catch(e){err.textContent=e.message}};
}catch(e){err.textContent=e.message}};}
show()}

function loginView(){app.innerHTML=`<div class="card"><h2>Welcome back</h2>
<label>Username</label><input id="u" autocomplete="username">
<label>Password</label><input id="p" type="password" autocomplete="current-password">
<p><button class="primary" id="go">Log in</button>
<button id="forgot">Forgot password?</button>
<button id="otpLogin">Login with Telegram OTP</button></p>
<div id="otpBox"></div><div id="forgotBox"></div><div class="error" id="err"></div></div>`;
document.getElementById('otpLogin').onclick=async()=>{
const box=document.getElementById('otpBox');
try{await post('/api/otp/request',{purpose:'login'});
box.innerHTML='<p class="muted">A 6-digit code was sent to your Telegram '+
'via the bot. It expires in 10 minutes and works once.</p>'+
'<label>Code<input id="ocode" inputmode="numeric" autocomplete="one-time-code"></label>'+
'<p><button class="primary" id="ogo">Log in with code</button></p>';
document.getElementById('ogo').onclick=async()=>{
try{await post('/api/login',{username:u.value,
otp:document.getElementById('ocode').value});boot()}
catch(e){document.getElementById('err').textContent=e.message}}}
catch(e){document.getElementById('err').textContent=e.message}};
document.getElementById('forgot').onclick=async()=>{
const box=document.getElementById('forgotBox');
try{await post('/api/forgot/request',{});
box.innerHTML='<p class="muted">A 6-digit code was sent to your Telegram '+
'via the bot. It expires in 10 minutes.</p>'+
'<label>Code<input id="fcode" inputmode="numeric" autocomplete="one-time-code"></label>'+
'<label>New password<input id="fnew" type="password"></label>'+
'<p><button class="primary" id="fgo">Reset password</button></p>';
document.getElementById('fgo').onclick=async()=>{
try{await post('/api/forgot/reset',{code:document.getElementById('fcode').value,
new_password:document.getElementById('fnew').value});
box.innerHTML='<p>Password reset. Log in with the new password.</p>'}
catch(e){document.getElementById('err').textContent=e.message}}}
catch(e){document.getElementById('err').textContent=e.message}};
const go=async()=>{try{await post('/api/login',{username:u.value,password:p.value});boot()}
catch(e){err.textContent=e.message}};
document.getElementById('go').onclick=go;
document.getElementById('p').onkeydown=e=>{if(e.key==='Enter')go()}}

function openerLabel(name){const ext=(name.split('.').pop()||'').toLowerCase();
if(['doc','docx','odt','rtf','txt','md'].includes(ext))return'Document Opener';
if(['mp4','webm','mov','mkv','avi'].includes(ext))return'Video Opener';
if(ext==='pdf')return'PDF Opener';
if(['xls','xlsx','ods','csv'].includes(ext))return'Spreadsheet Opener';
if(['ppt','pptx','odp'].includes(ext))return'PPT Opener';return null}
function fmtSize(n){if(!n)return'—';const u=['B','KB','MB','GB'];let i=0;
while(n>=1024&&i<3){n/=1024;i++}return n.toFixed(i?1:0)+' '+u[i]}
function fmtDate(t){return t?new Date(t*1000).toLocaleDateString():'—'}


function previewFile(n){
const url='/api/preview?id='+n.id;
const ext=(n.name.split('.').pop()||'').toLowerCase();
const mime=n.mime||'';
let body;
if(mime.startsWith('image/')||['png','jpg','jpeg','gif','webp','svg','bmp','avif'].includes(ext))
body='<img src="'+url+'" style="max-width:100%;max-height:70vh">';
else if(mime.startsWith('video/')||['mp4','webm','mov','mkv'].includes(ext))
body='<video src="'+url+'" controls autoplay crossorigin="anonymous" '+
'style="max-width:100%;max-height:70vh">'+
'<track kind="subtitles" label="Subtitles" default src="/api/subtitle?id='+n.id+'"></video>';
else if(mime.startsWith('audio/')||['mp3','wav','ogg','m4a','flac'].includes(ext))
body='<audio src="'+url+'" controls autoplay style="width:100%"></audio>';
else if(ext==='pdf'||mime==='application/pdf')
body='<iframe src="'+url+'" style="width:100%;height:70vh;border:1.5px solid var(--ink)"></iframe>';
else if(['txt','md','py','js','ts','json','css','html','xml','csv','log','sh','c','cpp','h','java','rs','go','yml','yaml','toml','ini'].includes(ext)||mime.startsWith('text/'))
body='<pre id="pvText" style="text-align:left;overflow:auto;max-height:70vh;white-space:pre-wrap">Loading…</pre>';
else body='<p class="muted">No inline preview for this file type. Download it instead.</p>';
const ov=document.createElement('div');
ov.style.cssText='position:fixed;inset:0;background:rgba(20,24,20,.72);'+
'display:flex;align-items:center;justify-content:center;z-index:50;padding:18px';
ov.innerHTML='<div class="card" style="max-width:860px;width:100%;text-align:center">'+
'<h2 style="word-break:break-all">'+esc(n.name)+'</h2>'+body+
'<p><a href="/api/download?id='+n.id+'"><button class="primary">Download</button></a> '+
'<button id="pvClose">Close</button></p></div>';
document.body.appendChild(ov);
const close=()=>ov.remove();
ov.querySelector('#pvClose').onclick=close;
ov.onclick=e=>{if(e.target===ov)close()};
const pre=ov.querySelector('#pvText');
if(pre)fetch(url).then(r=>r.text()).then(t=>pre.textContent=t.slice(0,200000))
.catch(e=>pre.textContent='Could not load preview: '+e.message)}

function thumbHtml(n,w){
if(n.kind==='folder')return folderIcon;
const mime=n.mime||'';
if(mime.startsWith('image/'))return '<img loading="lazy" src="/api/preview?id='+n.id+
'" style="max-width:'+w+'px;max-height:'+(w*0.6)+'px;object-fit:cover;border:1.5px solid var(--ink)">';
if(mime.startsWith('video/'))return '<video preload="metadata" muted src="/api/preview?id='+n.id+
'#t=0.1" style="max-width:'+w+'px;max-height:'+(w*0.6)+'px;border:1.5px solid var(--ink)"></video>';
return fileIcon}
function actionsHtml(n){return `
${n.kind==='file'&&openerLabel(n.name)?`<a href="/api/opener/open?id=${n.id}" target="_blank" rel="noopener"><button>Open in ${openerLabel(n.name)}</button></a>`:''}
${n.kind==='file'?`<button data-preview="${n.id}">Preview</button><button data-dl="${n.id}">Download</button>`:''}
${n.kind==='file'&&n.name.toLowerCase().endsWith('.zip')?`<button data-extract="${n.id}">Extract</button>`:''}
<button data-star="${n.id}">${n.starred?'Unstar':'Star'}</button>
${n.kind==='folder'?`<button data-immich="${n.id}" data-mode="${esc(n.immich_sync||'both')}">Immich sync: ${esc(n.immich_sync||'both')}</button><button data-mcp="${n.id}">Make MCP server</button>`:''}
<button data-rename="${n.id}" data-name="${esc(n.name)}">Rename</button>
<button data-move="${n.id}">Move</button>
<button data-share="${n.id}" data-name="${esc(n.name)}">Share</button>
<button class="danger" data-del="${n.id}" data-name="${esc(n.name)}">Delete</button>`}
async function trashView(){const data=await api('/api/trash');
app.innerHTML=`<div class="toolbar"><button id="backDrive">Back to drive</button>
<button class="danger" id="emptyTrash">Empty trash</button></div>
<div class="crumbs">Trash</div>
<table><thead><tr><th>Name</th><th>Size</th><th>Trashed</th><th></th></tr></thead>
<tbody>${data.nodes.length?data.nodes.map(n=>`<tr><td>${n.kind==='folder'?folderIcon:fileIcon}${esc(n.name)}</td>
<td class="muted">${n.kind==='folder'?'—':fmtSize(n.size)}</td>
<td class="muted">${fmtDate(n.trashed_at)} (${n.days_left} day(s) left)</td><td class="actions">
<button data-restore="${n.id}">Restore</button>
<button class="danger" data-perm="${n.id}" data-name="${esc(n.name)}">Delete forever</button>
</td></tr>`).join(''):'<tr><td colspan="4" class="empty">Trash is empty.</td></tr>'}
</tbody></table><div class="error" id="err"></div>`;
const err=document.getElementById('err');
document.getElementById('backDrive').onclick=()=>driveView();
document.getElementById('emptyTrash').onclick=async()=>{
if(!await uiConfirm('Permanently delete everything in trash?','Delete forever'))return;
try{await post('/api/trash/empty',{});trashView()}catch(e){err.textContent=e.message}};
app.querySelectorAll('[data-restore]').forEach(b=>b.onclick=async()=>{
try{await post('/api/trash/restore',{id:b.dataset.restore});trashView()}
catch(e){err.textContent=e.message}});
app.querySelectorAll('[data-perm]').forEach(b=>b.onclick=async()=>{
if(!await uiConfirm('Delete "'+b.dataset.name+'" forever? This cannot be undone.','Delete forever'))return;
try{await post('/api/trash/delete',{id:b.dataset.perm});trashView()}
catch(e){err.textContent=e.message}})}
async function dupView(){
app.innerHTML='<div class="toolbar"><button id="backDrive">Back to drive</button></div>'+
'<div class="crumbs">Duplicate finder</div><p class="muted">Scanning by content hash…</p>';
document.getElementById('backDrive').onclick=()=>driveView();
const data=await api('/api/duplicates');
app.innerHTML=`<div class="toolbar"><button id="backDrive">Back to drive</button>
<button class="danger" id="delDups">Delete selected to trash</button></div>
<div class="crumbs">Duplicate finder</div>
<p class="muted">${data.groups.length?data.groups.length+' duplicate group(s), '+
fmtSize(data.wasted)+' wasted. The oldest copy in each group is kept; extras are pre-selected.'
:'No duplicates found.'}</p>
${data.groups.map((g,gi)=>`<div class="card" style="margin:12px 0"><b>${fmtSize(g.size)} each</b>
<span class="muted">hash ${g.hash}… · ${g.files.length} copies · ${fmtSize(g.wasted)} wasted</span>
${g.files.map((f,fi)=>`<label style="display:block;margin:6px 0">
<input type="checkbox" data-dup="${f.id}" ${fi?'checked':''} style="width:auto">
${esc(f.path)} <span class="muted">${fmtDate(f.created)}${fi?'':' (keep)'}</span></label>`).join('')}
</div>`).join('')}<div class="error" id="err"></div>`;
const err=document.getElementById('err');
document.getElementById('backDrive').onclick=()=>driveView();
document.getElementById('delDups').onclick=async()=>{
const ids=[...app.querySelectorAll('[data-dup]:checked')].map(c=>c.dataset.dup);
if(!ids.length){err.textContent='Nothing selected.';return}
if(!await uiConfirm('Move '+ids.length+' duplicate(s) to trash?','Move to trash'))return;
try{for(const id of ids)await post('/api/delete',{id});dupView()}
catch(e){err.textContent=e.message}}}
async function driveView(searchQ){window.__refresh=()=>driveView(searchQ);const parent=trail[trail.length-1];
const data=searchQ?await api('/api/search?q='+encodeURIComponent(searchQ)+
(localStorage.getItem('tgdrive-ocr')==='1'?'&ocr=1':'')+
'&type='+(localStorage.getItem('tgdrive-filter-type')||'all'))
:await api('/api/list?parent='+encodeURIComponent(parent.id));
const crumbs=searchQ?`Search: ${esc(searchQ)}`
:trail.map((t,i)=>`<a data-crumb="${i}" data-drop-crumb="${i}">${esc(t.name)}</a>`).join(' / ');
app.innerHTML=`<div class="toolbar">
<button class="primary" id="uploadBtn">Upload file</button>
<input type="file" id="fileInput" hidden multiple>
<button id="uploadFolderBtn">Upload folder</button>
<input type="file" id="folderInput" hidden webkitdirectory>
<span class="muted">or drag files / folders here</span>
<button id="folderBtn">New folder</button>
<button id="trashBtn">Trash</button>
<button id="dupBtn">Duplicates</button>
<button id="viewBtn">${localStorage.getItem('tgdrive-view')==='grid'?'List view':'Grid view'}</button>
<input id="search" placeholder="Search files and folders" value="${esc(searchQ||'')}">
<label class="muted"><input type="checkbox" id="ocrSearch" style="width:auto"> OCR / content search</label>
</div><div class="crumbs">${crumbs}</div><div class="muted" id="storageLine"></div>
${localStorage.getItem('tgdrive-view')==='grid'
?`<div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:14px;margin:14px 0">
${data.nodes.length?data.nodes.map(n=>`<div class="tile" draggable="true" data-drag="${n.id}" ${n.kind==='folder'?`data-drop="${n.id}"`:''}>
${n.starred?'<span class="tile-star">★</span>':''}
<button class="tile-menu-btn" data-menu="${n.id}" aria-label="More actions">•••</button>
<div class="tile-menu" id="menu-${n.id}" hidden>${actionsHtml(n)}</div>
<div class="tile-thumb" data-open="${n.id}">${thumbHtml(n,190)}</div>
<div class="tile-name">${esc(n.name)}</div>
<div class="muted">${n.kind==='folder'?'Folder':fmtSize(n.size)}</div>
</div>`).join('')
:'<p class="empty">Nothing here yet. Upload a file or create a folder.</p>'}</div>`
:`<table><thead><tr><th>Name</th><th>Size</th><th>Modified</th><th></th></tr></thead>
<tbody>${data.nodes.length?data.nodes.map(n=>`<tr class="node" draggable="true" data-drag="${n.id}" ${n.kind==='folder'?`data-drop="${n.id}"`:''}>
<td class="name" data-open="${n.id}"><span style="display:inline-block;vertical-align:middle;margin-right:8px">${thumbHtml(n,40)}</span>${esc(n.name)}</td>
<td class="muted">${n.kind==='folder'?'—':fmtSize(n.size)}</td>
<td class="muted">${fmtDate(n.modified)}</td>
<td class="actions">${actionsHtml(n)}</td></tr>`).join('')
:'<tr><td colspan="4" class="empty">Nothing here yet. Upload a file or create a folder.</td></tr>'}
</tbody></table>`}
<div id="progress" hidden><p class="muted" id="progressText"></p>
<div style="height:10px;border:1.5px solid var(--ink);background:var(--field)">
<div id="progressBar" style="height:100%;width:0;background:var(--accent);transition:width .2s"></div></div></div>
<div class="error" id="err"></div>`;
const err=document.getElementById('err');
document.getElementById('trashBtn').onclick=()=>trashView();
document.getElementById('dupBtn').onclick=()=>dupView();
document.getElementById('viewBtn').onclick=()=>{
localStorage.setItem('tgdrive-view',
localStorage.getItem('tgdrive-view')==='grid'?'list':'grid');driveView(searchQ)};
api('/api/stats').then(st=>{const el=document.getElementById('storageLine');
if(el)el.textContent='Storage used: '+fmtSize(st.total)+' — video '+
st.categories.video.count+' ('+fmtSize(st.categories.video.size)+'), photos '+
st.categories.photos.count+' ('+fmtSize(st.categories.photos.size)+'), documents '+
st.categories.documents.count+' ('+fmtSize(st.categories.documents.size)+'), music '+
st.categories.music.count+' ('+fmtSize(st.categories.music.size)+'), other '+
st.categories.other.count+' ('+fmtSize(st.categories.other.size)+')'+
(st.trash_count?', trash '+st.trash_count+' ('+fmtSize(st.trash_size)+')':'')}).catch(()=>{});
wireCommon(data.nodes,err);
app.querySelectorAll('[data-menu]').forEach(b=>b.onclick=e=>{
e.stopPropagation();
const m=document.getElementById('menu-'+b.dataset.menu);
const open=!m.hidden;
app.querySelectorAll('.tile-menu').forEach(x=>x.hidden=true);
m.hidden=open});
if(!window.__menuClose){window.__menuClose=true;
document.addEventListener('click',()=>{
document.querySelectorAll('.tile-menu').forEach(x=>x.hidden=true)})}
app.querySelectorAll('[data-extract]').forEach(b=>b.onclick=async()=>{
try{const r=await post('/api/extract',{id:b.dataset.extract});
err.textContent='Extracted '+r.files+' file(s) to '+r.folder+'/';
setTimeout(()=>driveView(),900)}catch(e){err.textContent=e.message}});
app.querySelectorAll('[data-crumb]').forEach(a=>a.onclick=()=>{
trail=trail.slice(0,+a.dataset.crumb+1);driveView()});
app.querySelectorAll('[data-open]').forEach(td=>td.onclick=()=>{
const n=data.nodes.find(x=>x.id===td.dataset.open);
if(n.kind==='folder'){trail.push({id:n.id,name:n.name});driveView()}
else previewFile(n)});
app.querySelectorAll('[data-preview]').forEach(b=>b.onclick=()=>{
const n=data.nodes.find(x=>x.id===b.dataset.preview);previewFile(n)});
app.querySelectorAll('[data-dl]').forEach(b=>b.onclick=()=>location.href='/api/download?id='+b.dataset.dl);
app.querySelectorAll('[data-rename]').forEach(b=>b.onclick=async()=>{
const name=await uiPrompt('Rename to',b.dataset.name);if(!name)return;
try{await post('/api/rename',{id:b.dataset.rename,name});driveView(searchQ)}catch(e){err.textContent=e.message}});
app.querySelectorAll('[data-move]').forEach(b=>b.onclick=async()=>{
try{const r=await fetch('/api/folders');const d=await r.json();
const dest=await uiModal('Move to folder',
'<select id="moveDest" style="width:100%;padding:10px;border-radius:10px">'+
'<option value="root">My Drive (root)</option>'+
(d.folders||[]).filter(f=>f.id!==b.dataset.move).map(f=>
'<option value="'+f.id+'">'+esc(f.path)+'</option>').join('')+'</select>',
[{label:'Cancel',value:null},
{label:'Move here',primary:true,
value:back=>back.querySelector('#moveDest').value}]);
if(dest===null)return;
await post('/api/move',{id:b.dataset.move,parent:dest});
driveView(searchQ)}catch(e){err.textContent=e.message}});
app.querySelectorAll('[data-share]').forEach(b=>b.onclick=async()=>{const perm=await uiModal('Share permission','<p class="muted">Allow editing via this share link, or view only?</p>',[{label:'View only',value:'view'},{label:'Allow editing',primary:true,value:'edit'}]);if(!perm)return;
const days=await uiPrompt('Share "'+b.dataset.name+'" — link expires in how many days? (0 = never)','7');
if(days===null)return;
const password=await uiPrompt('Optional password for this link (leave blank for none)','');
if(password===null)return;
try{const r=await post('/api/share',{id:b.dataset.share,
expires_days:parseFloat(days),password:password||undefined,permission:perm});
await uiShowLink('Share link — no account needed',
location.origin+r.path)}catch(e){err.textContent=e.message}});
app.querySelectorAll('[data-del]').forEach(b=>b.onclick=async()=>{
if(!await uiConfirm('Move "'+b.dataset.name+'" to trash?','Move to trash'))return;
try{await post('/api/delete',{id:b.dataset.del});driveView(searchQ)}catch(e){err.textContent=e.message}});
document.getElementById('folderBtn').onclick=async()=>{
const name=await uiPrompt('Folder name','');if(!name)return;
try{await post('/api/folder',{name,parent:parent.id});driveView()}catch(e){err.textContent=e.message}};
function xhrUpload(fd,onProgress){return new Promise((resolve,reject)=>{
const xhr=new XMLHttpRequest();xhr.open('POST','/api/upload');
xhr.upload.onprogress=e=>{if(e.lengthComputable)onProgress(e.loaded/e.total)};
xhr.onload=()=>{let d={};try{d=JSON.parse(xhr.responseText)}catch(_){}
if(xhr.status<300)resolve(d);else reject(new Error(d.error||('Upload failed '+xhr.status)))};
xhr.onerror=()=>reject(new Error('Upload failed'));
xhr.send(fd)})}
async function ensureFolder(name,parentId){
const r=await post('/api/folder',{name,parent:parentId,ensure:true});return r.id}
async function uploadEntries(entries){
const errors=[];let done=0;
const box=document.getElementById('progress'),bar=document.getElementById('progressBar'),
txt=document.getElementById('progressText');
box.hidden=false;
const folderCache=new Map();
async function parentFor(relDir){
if(!relDir)return parent.id;
if(folderCache.has(relDir))return folderCache.get(relDir);
const parts=relDir.split('/').filter(Boolean);let cur=parent.id,path='';
for(const part of parts){path=path?path+'/'+part:part;
if(folderCache.has(path)){cur=folderCache.get(path);continue}
cur=await ensureFolder(part,cur);folderCache.set(path,cur)}
return cur}
for(const {file,rel} of entries){
const big=file.size>19*1024*1024;
txt.textContent='Uploading '+(done+1)+' of '+entries.length+': '+rel+
(big?' ('+(file.size/1048576).toFixed(0)+' MB — will be split into chunks and saved in the background)':'');
try{const dir=rel.includes('/')?rel.slice(0,rel.lastIndexOf('/')):'';
const fd=new FormData();fd.append('file',file);
fd.append('parent',await parentFor(dir));
await xhrUpload(fd,frac=>{
bar.style.width=Math.round((done+frac)/entries.length*100)+'%';
txt.textContent='Uploading '+(done+1)+' of '+entries.length+': '+rel+
' — '+Math.round(frac*100)+'%'+(big&&frac>=1?' (splitting into chunks…)':'')})}
catch(e){errors.push(rel+': '+e.message)}
done++}
bar.style.width='100%';
txt.textContent='Uploaded '+(entries.length-errors.length)+' of '+entries.length+' file(s).';
err.innerHTML=errors.map(esc).join('<br>');
setTimeout(()=>driveView(),errors.length?4000:600)}
const fi=document.getElementById('fileInput');
document.getElementById('uploadBtn').onclick=()=>fi.click();
fi.onchange=()=>uploadEntries([...fi.files].map(f=>({file:f,rel:f.name})));
const fdi=document.getElementById('folderInput');
document.getElementById('uploadFolderBtn').onclick=()=>fdi.click();
fdi.onchange=()=>uploadEntries([...fdi.files].map(f=>(
{file:f,rel:f.webkitRelativePath||f.name})));
async function entriesFromDrop(items){
const out=[];
async function walk(entry,path){
if(entry.isFile){const file=await new Promise(r=>entry.file(r));
out.push({file,rel:path+file.name})}
else if(entry.isDirectory){const reader=entry.createReader();
let batch;do{batch=await new Promise(r=>reader.readEntries(r));
for(const child of batch)await walk(child,path+entry.name+'/')}while(batch.length)}}
for(const item of items){const entry=item.webkitGetAsEntry&&item.webkitGetAsEntry();
if(entry)await walk(entry,'');
else{const f=item.getAsFile();if(f)out.push({file:f,rel:f.name})}}
return out}
app.ondragover=e=>{e.preventDefault()};
app.ondrop=async e=>{if(window.__dragId)return;e.preventDefault();
const entries=await entriesFromDrop([...e.dataTransfer.items]);
if(entries.length)uploadEntries(entries)};
const ocrBox=document.getElementById('ocrSearch');
ocrBox.checked=localStorage.getItem('tgdrive-ocr')==='1';
ocrBox.onchange=()=>localStorage.setItem('tgdrive-ocr',ocrBox.checked?'1':'0');
document.getElementById('search').onkeydown=e=>{
if(e.key==='Enter')driveView(e.target.value.trim()||undefined)}}

function setNav(name){document.querySelectorAll('[data-nav]').forEach(a=>
a.classList.toggle('active',a.dataset.nav===name))}
document.querySelectorAll('[data-nav]').forEach(a=>a.onclick=()=>{
const v=a.dataset.nav;setNav(v);
if(v==='home')homeView();else if(v==='drive'){trail=[{id:'root',name:'My Drive'}];driveView()}
else if(v==='immich')immichView();else if(v==='devices')devicesView();
else if(v==='shared')sharedView();else if(v==='recents')listView('Recents','/api/recents');
else if(v==='starred')listView('Starred','/api/starred');
else if(v==='trash')trashView();else if(v==='addons')addonsView();
else if(v==='backup')backupView()});
window.addEventListener('unhandledrejection',e=>{
const err=document.getElementById('err');
if(err)err.textContent=(e.reason&&e.reason.message)||'Something went wrong';
e.preventDefault()});
document.querySelectorAll('[data-new]').forEach(b=>b.onclick=()=>{
const c=b.dataset.new;setNav('drive');driveView().then(()=>{
if(c==='file')document.getElementById('uploadBtn').click();
else if(c==='folder-upload')document.getElementById('uploadFolderBtn').click();
else document.getElementById('folderBtn').click()})});
document.getElementById('newBtn').onclick=e=>{
const wrap=document.getElementById('newWrap');
if(matchMedia('(hover:none)').matches){e.stopPropagation();
wrap.classList.toggle('open')}
else document.getElementById('newMenu')
.querySelector('[data-new="file"]').focus()};
document.addEventListener('click',e=>{
const wrap=document.getElementById('newWrap');
if(wrap&&!wrap.contains(e.target))wrap.classList.remove('open')});
function nodeRows(nodes){return nodes.length?`<table><thead><tr><th>Name</th>
<th>Size</th><th>Modified</th><th></th></tr></thead><tbody>${nodes.map(n=>`
<tr class="node"><td class="name" data-open2="${n.id}">
<span style="display:inline-block;vertical-align:middle;margin-right:8px">${thumbHtml(n,40)}</span>${esc(n.name)}${n.starred?' ★':''}</td>
<td class="muted">${n.kind==='folder'?'—':fmtSize(n.size)}</td>
<td class="muted">${fmtDate(n.modified)}</td>
<td class="actions">${actionsHtml(n)}</td></tr>`).join('')}</tbody></table>`
:'<p class="empty">Nothing here yet.</p>'}
function uiModal(title,bodyHtml,buttons){return new Promise(resolve=>{
const back=document.createElement('div');back.className='modal-back';
back.innerHTML='<div class="modal" role="dialog" aria-label="'+esc(title)+'">'+
'<h3>'+esc(title)+'</h3>'+bodyHtml+'<div class="row"></div></div>';
document.body.appendChild(back);
const row=back.querySelector('.row');
const done=v=>{back.remove();document.removeEventListener('keydown',keys);resolve(v)};
const keys=e=>{if(e.key==='Escape')done(null);
if(e.key==='Enter'&&back.querySelector('input'))done(back.querySelector('input').value)};
document.addEventListener('keydown',keys);
back.onclick=e=>{if(e.target===back)done(null)};
for(const b of buttons){const btn=document.createElement('button');
btn.textContent=b.label;if(b.primary)btn.className='primary';
btn.onclick=()=>done(typeof b.value==='function'?b.value(back):b.value);
row.appendChild(btn)}
const input=back.querySelector('input');if(input){input.focus();input.select()}})}
async function uiPrompt(title,initial){return uiModal(title,
'<input value="'+esc(initial||'')+'">',
[{label:'Cancel',value:null},
{label:'OK',primary:true,value:b=>b.querySelector('input').value}])}
async function uiConfirm(title,okLabel){return !!(await uiModal(title,'',
[{label:'Cancel',value:null},
{label:okLabel||'OK',primary:true,value:true}]))}
async function uiShowLink(title,link){await uiModal(title,
'<input readonly value="'+esc(link)+'">',
[{label:'Copy link',value:b=>{const i=b.querySelector('input');
i.select();try{navigator.clipboard.writeText(link)}catch(_){}return true}},
{label:'Close',primary:true,value:true}])}
function importHelpHtml(){return '<details class="card" style="margin:14px 0">'+
'<summary><b>How to get an access token</b></summary>'+
'<p class="muted">The token is used once for this import and never stored. '+
'Tokens expire (about an hour), so get a fresh one each time.</p>'+
'<p><b>Google Drive</b>: open '+
'<a href="https://developers.google.com/oauthplayground" target="_blank" rel="noopener">OAuth Playground</a>'+
', select Drive API v3, tick the drive.readonly scope, Authorize APIs, '+
'Exchange authorization code for tokens, copy the Access token.</p>'+
'<p><b>OneDrive</b>: open '+
'<a href="https://developer.microsoft.com/en-us/graph/graph-explorer" target="_blank" rel="noopener">Graph Explorer</a>'+
', sign in, run any query, open the Access token tab, copy the token.</p>'+
'<p><b>Dropbox</b>: open '+
'<a href="https://www.dropbox.com/developers/apps" target="_blank" rel="noopener">Dropbox App Console</a>'+
', create an app, set files.metadata.read + files.content.read, '+
'Generate access token.</p>'+
'<p><b>Box</b>: open '+
'<a href="https://app.box.com/developers/console" target="_blank" rel="noopener">Box Developer Console</a>'+
', create a Custom App, generate a Developer Token (valid 60 minutes).</p>'+
'<p><b>pCloud</b>: open '+
'<a href="https://docs.pcloud.com" target="_blank" rel="noopener">pCloud API docs</a>'+
' and follow OAuth 2.0 to get an access token for your account.</p>'+
'<p class="muted">MEGA and iCloud do not offer a simple access-token API, '+
'so they cannot be imported this way. For those, download the files and '+
'upload them here, or mount them with rclone and copy into the WebDAV '+
'folder (see Addons).</p></details>'}
function startTour(){
const steps=[
['#newBtn','+ New','Hover here for Add file, Add folder and New folder. Big files are split into chunks automatically and joined again when opened.'],
['#side','Sidebar','Home, My Drive, Immich photos, My Devices, Shared with me, Recents, Starred, Trash, Addons and Backup — everything lives here.'],
['#topSearchWrap','Search','Search by name across all folders, or use the filter for type and content (OCR) search.'],
['[data-nav="immich"]','Immich','Your photos and videos: timeline, albums, favourites, people, pets and places, with search.'],
['[data-nav="backup"]','Backup','Import from Google Drive, OneDrive, Dropbox, Box or pCloud. Your index also backs itself up to Telegram on every change.'],
['[data-nav="addons"]','Addons','WebDAV for rclone, Nextcloud and Kodi, plus Jellyfin, Plex and Immich routes.'],
['#settingsBtn','Settings','Profile, security, backup and updates, storage, File openers, activity and shared links. Log out lives here too.'],
['#avatar','Your account','Your initials from your full name. Click to open Settings.']];
let i=0;
const spot=document.createElement('div');spot.id='tourSpot';
const tip=document.createElement('div');tip.id='tourTip';
document.body.append(spot,tip);
const end=()=>{spot.remove();tip.remove()};
const show=()=>{
while(i<steps.length&&!document.querySelector(steps[i][0]))i++;
if(i>=steps.length)return end();
const[sel,title,text]=steps[i];
const el=document.querySelector(sel);
el.scrollIntoView({block:'center'});
const r=el.getBoundingClientRect(),pad=6;
spot.style.left=(r.left-pad)+'px';spot.style.top=(r.top-pad)+'px';
spot.style.width=(r.width+pad*2)+'px';
spot.style.height=(r.height+pad*2)+'px';
tip.innerHTML='<div class="arrow"></div><h3>'+esc(title)+'</h3>'+
'<p class="muted">'+esc(text)+'</p>'+
'<p class="muted">Step '+(i+1)+' of '+steps.length+'</p>'+
'<div class="row"><button id="tourSkip">Skip tour</button><span>'+
(i>0?'<button id="tourBack">Back</button> ':'')+
'<button class="primary" id="tourNext">'+
(i===steps.length-1?'Done':'Next')+'</button></span></div>';
const tw=340,th=tip.offsetHeight||220;
let left=r.right+18,top=Math.max(12,Math.min(r.top,innerHeight-th-12));
let arrow='left:-9px;top:28px;transform:rotate(-45deg)';
if(left+tw>innerWidth-12){left=Math.max(12,r.left-tw-18);
arrow='right:-9px;top:28px;transform:rotate(135deg)'}
if(left<12){left=Math.max(12,Math.min(r.left,innerWidth-tw-12));
top=r.bottom+18;arrow='left:28px;top:-9px;transform:rotate(45deg)'}
tip.style.left=left+'px';tip.style.top=top+'px';
tip.querySelector('.arrow').style.cssText=arrow;
document.getElementById('tourSkip').onclick=end;
const back=document.getElementById('tourBack');
if(back)back.onclick=()=>{i--;show()};
document.getElementById('tourNext').onclick=()=>{i++;show()}};
show()}
function wireRows(nodes){const err=document.getElementById('err');
app.querySelectorAll('[data-open2]').forEach(td=>td.onclick=()=>{
const n=nodes.find(x=>x.id===td.dataset.open2);
if(n.kind==='folder'){trail=[{id:'root',name:'My Drive'},{id:n.id,name:n.name}];setNav('drive');driveView()}
else previewFile(n)});
app.querySelectorAll('[data-preview]').forEach(b=>b.onclick=()=>{
previewFile(nodes.find(x=>x.id===b.dataset.preview))});
app.querySelectorAll('[data-dl]').forEach(b=>b.onclick=()=>location.href='/api/download?id='+b.dataset.dl);
wireCommon(nodes,err)}
function wireCommon(nodes,err){
app.querySelectorAll('[data-star]').forEach(b=>b.onclick=async()=>{
try{await post('/api/star',{id:b.dataset.star});b.textContent=b.textContent.includes('★')?'Star':'★ Starred'}catch(e){if(err)err.textContent=e.message}});
app.querySelectorAll('[data-immich]').forEach(b=>b.onclick=async()=>{
const order=['both','photos','videos',''];const cur=b.dataset.mode||'both';
const next=order[(order.indexOf(cur)+1)%order.length];
try{await post('/api/folder/immich',{id:b.dataset.immich,mode:next});
b.dataset.mode=next;b.textContent='Immich sync: '+(next||'off')}catch(e){if(err)err.textContent=e.message}});
app.querySelectorAll('[data-mcp]').forEach(b=>b.onclick=async()=>{
const mode=await uiModal('MCP server access',
'<p class="muted">Readable links can list, search and read this folder. Writeable links can also create, upload, rename, move, trash and share inside it.</p>',
[{label:'Cancel',value:null},
{label:'Readable',primary:true,value:'read'},
{label:'Writeable',value:'write'}]);
if(!mode)return;
try{const r=await post('/api/mcp/create',{id:b.dataset.mcp,mode});
const link=location.origin+r.path;
try{await navigator.clipboard.writeText(link)}catch(_){}
await uiShowLink('MCP server ('+r.mode+') for "'+r.folder+'" — give this link to your AI',link)}
catch(e){if(err)err.textContent=e.message}});
const refresh=window.__refresh||(()=>boot());
app.querySelectorAll('[data-extract]').forEach(b=>b.onclick=async()=>{
try{const r=await post('/api/extract',{id:b.dataset.extract});
if(err)err.textContent='Extracted '+r.files+' file(s) to '+r.folder+'/';
setTimeout(refresh,900)}catch(e){if(err)err.textContent=e.message}});
app.querySelectorAll('[data-rename]').forEach(b=>b.onclick=async()=>{
const name=await uiPrompt('Rename to',b.dataset.name);if(!name)return;
try{await post('/api/rename',{id:b.dataset.rename,name});refresh()}
catch(e){if(err)err.textContent=e.message}});
app.querySelectorAll('[data-move]').forEach(b=>b.onclick=async()=>{
try{const r=await fetch('/api/folders');const d=await r.json();
const dest=await uiModal('Move to folder',
'<select id="moveDest" style="width:100%;padding:10px;border-radius:10px">'+
'<option value="root">My Drive (root)</option>'+
(d.folders||[]).filter(f=>f.id!==b.dataset.move).map(f=>
'<option value="'+f.id+'">'+esc(f.path)+'</option>').join('')+'</select>',
[{label:'Cancel',value:null},
{label:'Move here',primary:true,
value:back=>back.querySelector('#moveDest').value}]);
if(dest===null)return;
await post('/api/move',{id:b.dataset.move,parent:dest});refresh()}
catch(e){if(err)err.textContent=e.message}});
app.querySelectorAll('[data-share]').forEach(b=>b.onclick=async()=>{
const perm=await uiModal('Share permission','<p class="muted">Allow editing via this share link, or view only?</p>',[{label:'View only',value:'view'},{label:'Allow editing',primary:true,value:'edit'}]);if(!perm)return;
const days=await uiPrompt('Share "'+b.dataset.name+'" — link expires in how many days? (0 = never)','7');
if(days===null)return;
const password=await uiPrompt('Optional password for this link (leave blank for none)','');
if(password===null)return;
try{const r=await post('/api/share',{id:b.dataset.share,
expires_days:parseFloat(days),password:password||undefined,permission:perm});
await uiShowLink('Share link — no account needed',location.origin+r.path)}
catch(e){if(err)err.textContent=e.message}});
app.querySelectorAll('[data-del]').forEach(b=>b.onclick=async()=>{
if(!await uiConfirm('Move "'+b.dataset.name+'" to trash?','Move to trash'))return;
try{await post('/api/delete',{id:b.dataset.del});refresh()}
catch(e){if(err)err.textContent=e.message}})}
async function homeView(){window.__refresh=homeView;setNav('home');const d=await api('/api/home');
app.innerHTML=`<div class="crumbs">Home</div><div class="muted" id="storageLine"></div>
<h3>Starred</h3>${nodeRows(d.starred)}<h3>Recents</h3>${nodeRows(d.recents)}
<div class="error" id="err"></div>`;
wireRows([...d.starred,...d.recents]);
api('/api/stats').then(st=>{const el=document.getElementById('storageLine');
if(el)el.textContent='Storage used: '+fmtSize(st.total)}).catch(()=>{})}
async function listView(title,path){window.__refresh=()=>listView(title,path);const d=await api(path);
app.innerHTML=`<div class="crumbs">${title}</div>${nodeRows(d.nodes)}
<div class="error" id="err"></div>`;wireRows(d.nodes)}
async function immichView(){setNav('immich');
app.innerHTML='<div class="crumbs">Immich</div><p class="muted">Loading photos…</p>';
let remote=null;try{remote=await api('/api/immich-remote')}catch(e){}
if(remote&&remote.configured&&remote.url){
app.innerHTML=`<div class="crumbs">Immich
<a href="${esc(remote.url)}" target="_blank" rel="noopener"><button>Open in new tab</button></a></div>
<iframe src="${esc(remote.url)}" title="Immich"
style="width:100%;height:calc(100vh - 150px);border:1px solid var(--line);border-radius:14px;background:#000"></iframe>
<p class="muted">Your Immich server, embedded. If this stays blank,
your Immich (or its reverse proxy) is sending X-Frame-Options/CSP
headers that block embedding — use Open in new tab, or allow framing
from GramDrive in the proxy config.</p><div class="error" id="err"></div>`;
return}
const d=await api('/api/immich');
let tab='timeline',filter='';
const tile=n=>`<div class="imm-tile">
<div data-open2="${n.id}" class="imm-pic" title="${esc(n.name)}">${thumbHtml(n,320)}</div>
${n.starred?'<span class="imm-star">★</span>':''}
<button class="imm-dots" data-dots="${n.id}" aria-label="More actions">•••</button>
<div class="imm-menu" id="immMenu-${n.id}" hidden>
<button data-star="${n.id}">${n.starred?'Unfavourite':'Favourite'}</button>
<button data-tagp="${n.id}">Tag person</button>
<button data-tagpet="${n.id}">Tag pet</button>
<button data-place="${n.id}">Set place</button>
<button data-dl="${n.id}">Download</button>
<button data-immdelete="${n.id}">Delete</button></div></div>`;
const grid=list=>'<div class="imm-grid">'+
(list.map(tile).join('')||'<p class="empty">Nothing here yet.</p>')+'</div>';
function matches(n){if(!filter)return true;const f=filter.toLowerCase();
return n.name.toLowerCase().includes(f)||(n.place||'').toLowerCase().includes(f)||
(n.tags||[]).some(t=>t.name.toLowerCase().includes(f))}
function render(){let body='';
const list=d.nodes.filter(matches);
if(tab==='timeline'){const groups={};
for(const n of list){const dt=new Date((n.taken_at||n.created)*1000);
const key=dt.toLocaleDateString(undefined,{month:'long',year:'numeric'});
(groups[key]=groups[key]||[]).push(n)}
body=Object.keys(groups).map(k=>'<h3>'+esc(k)+'</h3>'+grid(groups[k])).join('')
||'<p class="empty">No photos or videos yet.</p>'}
else if(tab==='albums')body=d.albums.map(a=>'<h3>'+esc(a.name)+' ('+a.count+')</h3>'+
grid(list.filter(n=>n.parent_id===a.id))).join('')||'<p class="empty">No albums yet.</p>';
else if(tab==='favourites')body=grid(list.filter(n=>n.starred));
else if(tab==='people'||tab==='pets'){const names=tab==='people'?d.people:d.pets;
body=(names.length?names.map(name=>'<h3>'+esc(name)+'</h3>'+grid(list.filter(n=>
(n.tags||[]).some(t=>t.kind===tab&&t.name===name)))).join('')
:'<p class="empty">No '+tab+' tagged yet. Use Tag '+(tab==='people'?'person':'pet')+
' on any photo. Automatic face/pet recognition needs an ML model, so tagging is manual here.</p>')}
else if(tab==='places'){body=(d.places.map(pl=>'<h3>'+esc(pl)+'</h3>'+
grid(list.filter(n=>n.place===pl))).join(''))+
(list.some(n=>n.lat)?'<h3>GPS locations</h3>'+list.filter(n=>n.lat).map(n=>
'<p>'+esc(n.name)+' — '+n.lat.toFixed(5)+', '+n.lon.toFixed(5)+
' <a target="_blank" rel="noopener" href="https://www.openstreetmap.org/?mlat='+
n.lat+'&mlon='+n.lon+'#map=12/'+n.lat+'/'+n.lon+'">View on map</a></p>').join(''):'')+
(!d.places.length&&!list.some(n=>n.lat)?'<p class="empty">No places yet. GPS is read from photo EXIF automatically; use Set place to name a location.</p>':'')}
app.innerHTML=`<div class="crumbs">Immich</div>
<p><input id="immichSearch" placeholder="Search people, pets, places, filenames"
value="${esc(filter)}" style="max-width:560px"></p>
<p>${['timeline','albums','favourites','people','pets','places'].map(t=>
'<button data-itab="'+t+'"'+(t===tab?' class="primary"':'')+'>'+
t[0].toUpperCase()+t.slice(1)+'</button>').join(' ')}</p>
<p class="muted">Tip: run Immich separately and add its URL + API key
in Settings, Immich server — this tab then shows real Immich photos
and face groups. Until then, this built-in grid is used.</p>
<p class="muted">Timeline uses photo EXIF dates and GPS when present.
People/pets are tagged manually (no ML model bundled). Per-folder sync
toggles in My Drive control the Immich addon route.</p>
${body}<div class="error" id="err"></div>`;
wireRows(d.nodes);
document.getElementById('immichSearch').oninput=e=>{filter=e.target.value;
const pos=e.target.selectionStart;render();
const box=document.getElementById('immichSearch');box.focus();
box.setSelectionRange(pos,pos)};
app.querySelectorAll('[data-itab]').forEach(b=>b.onclick=()=>{tab=b.dataset.itab;render()});
const tag=async(id,kind)=>{const name=await uiPrompt('Name','');if(!name)return;
await post('/api/immich/tag',{id,kind,name});immichView()};
app.querySelectorAll('[data-tagp]').forEach(b=>b.onclick=()=>tag(b.dataset.tagp,'people'));
app.querySelectorAll('[data-tagpet]').forEach(b=>b.onclick=()=>tag(b.dataset.tagpet,'pets'));
app.querySelectorAll('[data-place]').forEach(b=>b.onclick=async()=>{
const place=await uiPrompt('Place name','');if(place===null)return;
await post('/api/immich/place',{id:b.dataset.place,place});immichView()});
app.querySelectorAll('[data-star]').forEach(b=>b.onclick=async()=>{
await post('/api/star',{id:b.dataset.star});immichView()});
app.querySelectorAll('[data-dots]').forEach(b=>b.onclick=e=>{
e.stopPropagation();const m=document.getElementById('immMenu-'+b.dataset.dots);
const open=!m.hidden;app.querySelectorAll('.imm-menu').forEach(x=>x.hidden=true);
m.hidden=open});
app.querySelectorAll('[data-immdelete]').forEach(b=>b.onclick=async()=>{
if(await uiConfirm('Move to trash?','Move to trash')){
await post('/api/delete',{id:b.dataset.immdelete});immichView()}})}
render()}

async function devicesView(){setNav('devices');const d=await api('/api/devices');
app.innerHTML=`<div class="crumbs">My Devices</div>
${d.devices.length?d.devices.map(dev=>`<div class="card" style="max-width:none;margin:14px 0">
<h3>${esc(dev.name)}${dev.current?' (this device)':''}</h3>
<p class="muted">First seen ${fmtDate(dev.first_seen)} · last seen ${fmtDate(dev.last_seen)}</p>
${dev.uploads.length?`<p>Uploaded from this device:</p><ul>${dev.uploads.map(u=>
`<li>${esc(u.name)} <span class="muted">(${fmtSize(u.size)}, ${fmtDate(u.created)})</span></li>`).join('')}</ul>`
:'<p class="muted">No uploads recorded from this device yet.</p>'}</div>`).join('')
:'<p class="empty">No devices recorded yet — log in to register this one.</p>'}
<div class="error" id="err"></div>`}
async function sharedView(){setNav('shared');const d=await api('/api/shared-with-me');
app.innerHTML=`<div class="crumbs">Shared with me</div>
<p class="muted">Share links you created (view or edit), newest first.</p>
${d.shares.length?`<table><thead><tr><th>Name</th><th>Permission</th><th>Expires</th><th></th></tr></thead>
<tbody>${d.shares.map(sh=>`<tr class="node"><td class="name">${esc(sh.name)}</td>
<td class="muted">${esc(sh.permission||'view')}</td>
<td class="muted">${sh.expires?fmtDate(sh.expires):'never'}</td>
<td class="actions"><button data-copy="${esc(sh.path)}">Copy link</button>
<a href="${esc(sh.path)}" target="_blank" rel="noopener"><button>Open</button></a></td></tr>`).join('')}
</tbody></table>`:'<p class="empty">No share links yet. Use Share on any file or folder.</p>'}
<div class="error" id="err"></div>`;
app.querySelectorAll('[data-copy]').forEach(b=>b.onclick=async()=>{
try{await navigator.clipboard.writeText(location.origin+b.dataset.copy);
b.textContent='Copied'}catch(_){await uiShowLink('Copy link',location.origin+b.dataset.copy)}})}
async function addonsView(){setNav('addons');let d=null;try{d=(await api('/addons')).addons||{}}catch(e){d={webdav:{url:'/dav/'},ocr_search:{tesseract_installed:false}}}
app.innerHTML=`<div class="crumbs">Addons</div>
<div class="card" style="max-width:none;margin:14px 0"><h3>Jellyfin</h3>
<p class="muted">Setup creates Movies and Shows folders, then download the
STRM pack and add it as a Jellyfin library.</p>
<p><button class="primary" id="jellySetup">Set up Jellyfin (Movies + Shows)</button>
<a href="/addons/jellyfin.zip"><button>Download jellyfin.zip</button></a></p></div>
<div class="card" style="max-width:none;margin:14px 0"><h3>Connected apps</h3>
<p class="muted">WebDAV ${esc((d.webdav||{}).url||'/dav/')} for rclone / Nextcloud / Kodi /
GNOME Files · library & playlist for Plex/Kodi · photos route for Immich ·
OCR search ${(d.ocr_search||{}).tesseract_installed?'(tesseract installed)':'(install tesseract for photo OCR)'}.
Full setup steps are in the README (Addon setup guides); addon tokens are in Settings.</p></div>
<div class="error" id="err"></div>`;
document.getElementById('jellySetup').onclick=async()=>{try{
const r=await post('/api/addons/jellyfin/setup',{});
document.getElementById('err').textContent=r.created.length?
'Created: '+r.created.join(', '):'Movies and Shows already exist.'}
catch(e){document.getElementById('err').textContent=e.message}}}
async function backupView(){setNav('backup');
app.innerHTML=`<div class="crumbs">Backup</div>
<div class="card" style="max-width:none;margin:14px 0"><h3>Import a backup</h3>
<p class="muted">Bring files in from Google Drive, OneDrive or Dropbox with
your own access token (never stored). They land in the Imported folder,
chunked above Telegram limits.</p>
<label>Provider</label><select id="impProvider">
<option value="gdrive">Google Drive</option>
<option value="onedrive">OneDrive</option>
<option value="dropbox">Dropbox</option>
<option value="box">Box</option>
<option value="pcloud">pCloud</option></select>
<label>Access token</label><input id="impToken" type="password">
<div id="bkHelp"></div><p><button class="primary" id="impList">List files</button></p>
<div id="impFiles"></div><div class="error" id="err"></div></div>
<div class="card" style="max-width:none;margin:14px 0"><h3>GramDrive index backup</h3>
<p class="muted">Automatic on every change, pinned in Telegram. Manual backup
and restore live in Settings.</p>
<p><button id="goSettings">Open Settings</button></p></div>`;
document.getElementById('goSettings').onclick=()=>settingsView();
document.getElementById('bkHelp').innerHTML=importHelpHtml();
document.getElementById('impList').onclick=async()=>{try{
const r=await post('/api/import/list',{provider:impProvider.value,access_token:impToken.value});
document.getElementById('impFiles').innerHTML=
r.files.map(f=>`<label style="font-weight:400"><input type="checkbox" class="impPick" data-id="${esc(f.id)}" data-name="${esc(f.name)}" style="width:auto"> ${esc(f.name)} <span class="muted">(${fmtSize(f.size)})</span></label>`).join('')
+'<p><button class="primary" id="impRun">Import selected</button></p>';
document.getElementById('impRun').onclick=async()=>{try{
const files=[...document.querySelectorAll('.impPick:checked')].map(c=>({id:c.dataset.id,name:c.dataset.name}));
const out=await post('/api/import/run',{provider:impProvider.value,access_token:impToken.value,files});
document.getElementById('err').textContent='Imported '+out.imported.length+' file(s) into Imported/'}
catch(e){document.getElementById('err').textContent=e.message}}}
catch(e){document.getElementById('err').textContent=e.message}}}

async function settingsView(){const s=await api('/api/settings');
app.innerHTML=`<div class="settings-layout">
<nav class="settings-nav" id="settingsNav"></nav>
<div class="card" id="settingsCard"><h2>Settings</h2>
<p>Changes save automatically. The bot token is stored
server-side only and is never shown here.</p><p class="muted" id="savedNote"></p>
<h3 class="set-head">Personal info</h3>
<label>Full name</label><input id="fname" value="${esc(s.full_name||s.username)}">
<label>Username</label><input id="u" value="${esc(s.username)}">
<label>Telegram user id</label><input id="uid" value="${esc(s.user_id)}">
<label>Private channel id (optional)</label><input id="chat" value="${esc(s.chat_id)}">
<label>New bot token (leave blank to keep current)</label><input id="tok" placeholder="123456:ABC-DEF...">
<h3 class="set-head">Security</h3>
<label>New password (leave blank to keep current)</label><input id="np" type="password" autocomplete="new-password">
<label>Current password (only needed to change password, bot token or Immich key)</label><input id="curpw" type="password" autocomplete="current-password">
<h3 class="set-head">Backup &amp; updates</h3>
<label><input id="autobk" type="checkbox" ${s.auto_backup?'checked':''}
style="width:auto"> Automatic index backup on every change</label>
<label><input id="autoupd" type="checkbox" ${s.auto_update?'checked':''}
style="width:auto"> Automatic updates (on by default)</label>
<p class="muted">GramDrive version ${esc(s.version||'')}. When a newer
GitHub release appears, GramDrive backs up its database and current code
to data/backups, installs the update, runs migrations and restarts.
Your files, settings and login stay intact; a failed update rolls back.
<button id="updCheck" type="button">Check for updates now</button>
<span id="updOut"></span></p>
<p class="muted">Whenever a file or folder is uploaded, renamed, moved or
deleted, a fresh backup of the folder structure (with each file's Telegram
message link/address and the hashed password) is sent to Telegram and
pinned, debounced so a folder upload makes one backup, not hundreds. On
server restart and on login, the last backup message is checked and the
index is restored from it if it is missing or stale.
Last backup: ${s.last_backup_at?new Date(s.last_backup_at*1000).toLocaleString():'never'}${s.last_backup_error?' (last attempt failed: '+esc(s.last_backup_error)+')':''}</p>
<label>Google Sheets backup URL</label>
<input id="sheetsUrl" value="${esc(s.sheets_url||'')}" placeholder="https://script.google.com/macros/s/.../exec">
<p class="muted">Index backup is mirrored to this Sheet on every change
(Apps Script web app URL — see README for the script). Restore reads it
back in one click, no pinned-message hunting. The link also lives in
<b>sheets-sync.txt</b> next to the server${s.sheets_url_source==='sheets-sync.txt'?' (loaded from there on startup)':''}:
paste it there instead if you prefer, and carry that file over when the
server shifts — GramDrive reads it on startup.</p>
<p><button class="primary" id="restoreSheets">Restore from Google Sheet</button></p>
<p><button id="backupNow">Back up index now</button>
<button class="primary" id="restorePinned">Restore from pinned backup</button></p>
<label>Restore index from a backup file (replaces the current index)</label>
<input id="restoreFile" type="file" accept=".json,application/json">
<p><button class="primary" id="restoreBtn">Restore</button></p>
<label>Telegram OTP</label><input id="otp" inputmode="numeric" autocomplete="one-time-code">
<p><button id="otpRestore" style="font-size:12px;padding:4px 10px">Send OTP</button></p>
<h3 class="set-head">Storage</h3><div id="statsList" class="muted">Loading…</div>
<h3 class="set-head">Addons &amp; import</h3>
<p class="muted">Jellyfin / rclone / Kodi token</p>
<p class="muted">Generate a token for Jellyfin, rclone, Nextcloud or Kodi:
use it as the password with your username on /dav/, or as a Bearer token.
Shown once; generating a new one revokes the old. Jellyfin STRM pack:
<a href="/addons/jellyfin.zip">jellyfin.zip</a> (video .strm files +
sidecar subtitles). See the README (Addon setup guides).</p>
<label>Password or OTP <input id="tokPw" type="password"></label>
<button id="genToken">Generate addon token</button>
<p class="muted" id="tokOut"></p>
<p class="muted"><b>Import from Google Drive / OneDrive / Dropbox</b></p>
<p class="muted">Paste your own OAuth access token (Google OAuth
Playground with Drive read scope, or Microsoft Graph Explorer). It is
used for this import only and never stored.</p>
<label>Provider <select id="impProvider"><option value="gdrive">Google Drive</option>
<option value="onedrive">OneDrive</option></select></label>
<label>Access token <input id="impToken" type="password"></label>
<button id="impList">List files</button>
<div id="impFiles"></div>
<h3 class="set-head">File openers</h3>
<p class="muted">Document Opener, Spreadsheet Opener, Video Opener, PDF Opener and PPT Opener
are integrated directly into GramDrive — no URLs, no setup. Opening a
document, sheet, video, PDF or presentation launches its bundled
editor; saving writes back to GramDrive with version history, comments
and presence.</p>
<h3 class="set-head">Immich server</h3>
<p class="muted">Run Immich separately (its own server stack) and
GramDrive's Immich tab will show its photos and face groups here.
Create an API key in Immich under Account Settings, then paste the
server URL (for example http://localhost:2283) and key. The key stays
on this server and is never shown again. Leave blank to use the
built-in photo grid instead.</p>
<label>Immich server URL</label>
<input id="immichUrl" value="${esc(s.immich_url||'')}" placeholder="http://localhost:2283">
<label>Immich API key${s.immich_key_configured?' (saved — paste to replace)':''}</label>
<input id="immichKey" type="password" placeholder="API key">
<h3 class="set-head">Appearance</h3>
<p class="muted">Background and accent colours apply live and are
remembered on this device. Defaults: black background, green accent.</p>
<label>Background colour</label>
<input id="bgColor" type="color" value="#0a0a0a" style="width:72px;height:40px;padding:2px">
<label>Accent colour</label>
<input id="accentColor" type="color" value="#10b981" style="width:72px;height:40px;padding:2px">
<p class="muted">Preloaded themes</p>
<p>${[['Portfolio Black','#0a0a0a','#10b981'],['Midnight Blue','#050914','#3b82f6'],
['Warm Paper','#f4f1ea','#0b8a5f'],['Crimson Night','#120607','#ef4444'],
['Amber Terminal','#0d0a02','#f59e0b']].map(t=>
'<button data-preset="'+t[1]+'|'+t[2]+'">'+t[0]+'</button>').join(' ')}</p>
<h3 class="set-head">Make MCP</h3>
<p class="muted">Turn a folder into an MCP server link for your
AI. Choose <b>Readable</b> (list, search, read) or <b>Writeable</b>
(also create, upload, rename, move, trash, share links — never
permanent delete). Anyone with the link gets that access inside the
folder, so treat it like a share link and revoke it here when done.
Every MCP write is audit-logged under Activity.</p>
<label>Folder <select id="mcpFolder"></select></label>
<label>Access <select id="mcpMode"><option value="read" selected>Readable</option><option value="write">Writeable</option></select></label>
<p><button class="primary" id="mcpMake">Make MCP server</button></p>
<div id="mcpList" class="muted">Loading…</div>
<h3 class="set-head">Activity</h3><p class="muted"><b>Audit log</b></p><div id="auditList" class="muted">Loading…</div>
<h3 class="set-head">Shared links</h3><div id="sharesList" class="muted">Loading…</div>
<div id="logoutWrap" style="border-top:1px solid var(--line);margin-top:28px;padding-top:18px">
<button id="logoutBtn">Log out</button><p class="muted" style="margin-top:14px">GramDrive © 2026–2027 Divyam Agarwal · AGPL-3.0 · <a href="https://github.com/The-DivyamAgarwal/gramdrive" target="_blank" rel="noopener">Source code</a></p></div>
<div class="error" id="err"></div></div></div>`;
(async()=>{try{const st=await api('/api/stats');
document.getElementById('statsList').innerHTML=
'Total used: <b>'+fmtSize(st.total)+'</b><br>'+
[['Video','video'],['Photos','photos'],['Documents','documents'],
['Music','music'],['Other','other']].map(([label,key])=>
label+': '+st.categories[key].count+' file(s), '+
fmtSize(st.categories[key].size)).join('<br>')+
'<br>Trash: '+st.trash_count+' item(s), '+fmtSize(st.trash_size);
const au=await api('/api/audit');
document.getElementById('auditList').innerHTML=au.entries.length?
au.entries.map(e=>new Date(e.ts*1000).toLocaleString()+' — '+
esc(e.event)+(e.detail?' — '+esc(e.detail):'')).join('<br>')
:'No activity yet.'}catch(e){}})();
document.getElementById('otpRestore').onclick=async()=>{try{
await post('/api/otp/request',{purpose:'restore'});
err.textContent='OTP sent to your Telegram. It expires in 10 minutes.'}
catch(e){err.textContent=e.message}};
(async()=>{try{const r=await api('/api/shares');
const box=document.getElementById('sharesList');
box.innerHTML=r.shares.length?r.shares.map(sh=>
esc(sh.name||'(deleted)')+' — '+location.origin+'/s/'+sh.token+
(sh.has_password?' (password)':'')+
(sh.expires?' expires '+new Date(sh.expires*1000).toLocaleDateString():' never expires')+
' <button data-revoke="'+sh.token+'">Revoke</button>').join('<br>')
:'No shared links yet. Use Share on any file or folder.';
box.querySelectorAll('[data-revoke]').forEach(b=>b.onclick=async()=>{
await post('/api/share/revoke',{token:b.dataset.revoke});settingsView()});
}catch(e){}})();
(()=>{const card=document.getElementById('settingsCard');
const heads=[...card.querySelectorAll('.set-head')].filter(h=>h.parentNode===card);
const nav=document.getElementById('settingsNav');
const secs=heads.map((h,i)=>{const sec=document.createElement('section');
sec.className='set-sec';h.parentNode.insertBefore(sec,h);
let node=h;while(node&&!(node!==h&&node.classList&&
node.classList.contains('set-head'))&&!(node.id==='logoutWrap')&&
!(node.querySelector&&node.querySelector('#logoutBtn'))){
const next=node.nextSibling;sec.appendChild(node);node=next}
return sec});
heads.forEach((h,i)=>{const b=document.createElement('button');
b.textContent=h.textContent;b.className='set-nav-item'+(i===0?' on':'');
b.onclick=()=>{secs.forEach((x,j)=>x.style.display=j===i?'':'none');
nav.querySelectorAll('.set-nav-item').forEach((x,j)=>
x.classList.toggle('on',j===i))};
nav.appendChild(b);if(i>0)secs[i].style.display='none'})})();
document.getElementById('updCheck').onclick=async()=>{try{
const r=await post('/api/update/check',{});
document.getElementById('updOut').textContent=r.update_available?
'Update available: v'+r.latest+' (you have v'+r.current+')':
'Up to date (v'+r.current+')'}
catch(e){document.getElementById('updOut').textContent=e.message}};
document.getElementById('genToken').onclick=async()=>{
try{const r=await post('/api/addon-token',
{password:document.getElementById('tokPw').value});
document.getElementById('tokOut').textContent='Token (copy now): '+r.token}
catch(e){err.textContent=e.message}};
document.getElementById('impList').onclick=async()=>{
const box=document.getElementById('impFiles');box.textContent='Listing…';
try{const r=await post('/api/import/list',
{provider:document.getElementById('impProvider').value,
access_token:document.getElementById('impToken').value});
box.innerHTML=r.files.map((f,i)=>'<label style="display:block">'+
'<input type="checkbox" data-imp="'+i+'" style="width:auto"> '+
esc(f.name)+' <span class="muted">'+fmtSize(f.size)+'</span></label>').join('')+
'<button id="impRun" class="primary">Import selected</button>';
document.getElementById('impRun').onclick=async()=>{
const sel=[...box.querySelectorAll('[data-imp]:checked')]
.map(c=>r.files[+c.dataset.imp]);
try{const done=await post('/api/import/run',
{provider:document.getElementById('impProvider').value,
access_token:document.getElementById('impToken').value,files:sel});
box.textContent='Imported '+done.imported.length+' file(s) into Imported/'}
catch(e){err.textContent=e.message}}}
catch(e){box.textContent='';err.textContent=e.message}};
document.getElementById('backupNow').onclick=async()=>{try{
const r=await post('/api/backup',{});
err.textContent='Backup sent to Telegram ('+r.items+' item(s))'+
(r.message_link?' - '+r.message_link:'')}catch(e){err.textContent=e.message}};
document.getElementById('restoreSheets').onclick=async()=>{try{
const r=await post('/api/restore-sheets',{});
err.textContent='Restored '+r.items+' item(s) from Google Sheet';boot()}
catch(e){err.textContent=e.message}};
document.getElementById('restorePinned').onclick=async()=>{try{
const r=await post('/api/restore-pinned',{});
err.textContent='Index restored from pinned backup: '+r.items+' item(s).'}
catch(x){err.textContent=x.message}};
document.getElementById('restoreBtn').onclick=async()=>{try{
const f=document.getElementById('restoreFile').files[0];
if(!f){err.textContent='Choose a backup file first, or use Restore from pinned backup.';return}
const backup=JSON.parse(await f.text());
const r=await post('/api/restore',{backup});
err.textContent='Index restored: '+r.items+' item(s).'}catch(x){
err.textContent=x.message}};
const autosave=async()=>{try{
await post('/api/settings',{username:u.value,full_name:fname.value,user_id:uid.value,chat_id:chat.value,
bot_token:tok.value,new_password:np.value,current_password:document.getElementById('curpw').value,
auto_backup:document.getElementById('autobk').checked,auto_update:document.getElementById('autoupd').checked,sheets_url:document.getElementById('sheetsUrl').value,immich_url:document.getElementById('immichUrl').value,immich_api_key:document.getElementById('immichKey').value});
np.value='';tok.value='';document.getElementById('immichKey').value='';document.getElementById('savedNote').textContent='Saved automatically';
err.textContent=''}catch(e){err.textContent=e.message}};
for(const id of ['fname','u','uid','chat','tok','np','curpw','autobk','autoupd',
'sheetsUrl','immichUrl','immichKey'])
document.getElementById(id).addEventListener('change',autosave);
const bgC=document.getElementById('bgColor'),acC=document.getElementById('accentColor');
bgC.value=localStorage.getItem('tgdrive-bg')||'#0a0a0a';
acC.value=localStorage.getItem('tgdrive-accent')||'#10b981';
bgC.oninput=()=>{localStorage.setItem('tgdrive-bg',bgC.value);applyColors()};
acC.oninput=()=>{localStorage.setItem('tgdrive-accent',acC.value);applyColors()};
document.querySelectorAll('[data-preset]').forEach(b=>b.onclick=()=>{
const [bg,ac]=b.dataset.preset.split('|');
localStorage.setItem('tgdrive-bg',bg);localStorage.setItem('tgdrive-accent',ac);
bgC.value=bg;acC.value=ac;applyColors()});
(async()=>{try{const r=await api('/api/list?parent=root');
const sel=document.getElementById('mcpFolder');
sel.innerHTML=r.nodes.filter(n=>n.kind==='folder').map(n=>
'<option value="'+n.id+'">'+esc(n.name)+'</option>').join('')
||'<option value="">No folders yet</option>';
const draw=async()=>{const m=await api('/api/mcp/list');
const box=document.getElementById('mcpList');
box.innerHTML=m.servers.length?m.servers.map(sv=>
esc(sv.folder)+' ['+(sv.mode||'readable')+'] — '+location.origin+sv.path+
' <button data-mcpcopy="'+sv.path+'">Copy link</button>'+
' <button data-mcprevoke="'+sv.path+'">Revoke</button>').join('<br>')
:'No MCP servers yet.';
box.querySelectorAll('[data-mcpcopy]').forEach(b=>b.onclick=async()=>{
try{await navigator.clipboard.writeText(location.origin+b.dataset.mcpcopy);
err.textContent='MCP link copied'}catch(e){
await uiShowLink('MCP server link',location.origin+b.dataset.mcpcopy)}});
box.querySelectorAll('[data-mcprevoke]').forEach(b=>b.onclick=async()=>{
await post('/api/mcp/revoke',{path:b.dataset.mcprevoke});draw()})};
await draw();
document.getElementById('mcpMake').onclick=async()=>{try{
const r2=await post('/api/mcp/create',{id:sel.value,mode:document.getElementById('mcpMode').value});
await uiShowLink('MCP server link ('+r2.mode+') for '+r2.folder,location.origin+r2.path);
draw()}catch(e){err.textContent=e.message}}
}catch(e){}})()}

document.getElementById('settingsBtn').onclick=settingsView;
document.getElementById('avatar').onclick=()=>settingsView();
document.getElementById('filterBtn').onclick=e=>{e.stopPropagation();
const panel=document.getElementById('filterPanel');
panel.hidden=!panel.hidden};
document.addEventListener('click',e=>{
const panel=document.getElementById('filterPanel');
if(panel&&!panel.hidden&&!panel.contains(e.target))panel.hidden=true});
document.getElementById('topSearch').onkeydown=e=>{
if(e.key!=='Enter')return;
const q=e.target.value.trim();
localStorage.setItem('tgdrive-ocr',
document.getElementById('filterOcr').checked?'1':'0');
localStorage.setItem('tgdrive-filter-type',
document.getElementById('filterType').value);
setNav('drive');driveView(q||undefined)};
document.addEventListener('click',async e=>{if(e.target.id==='logoutBtn'){await post('/api/logout',{});trail=[{id:'root',name:'My Drive'}];boot()}});
const sunIcon='<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg> Dark';
const moonIcon='<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 12.8A9 9 0 1 1 11.2 3 7 7 0 0 0 21 12.8z"/></svg> Light';
function applyTheme(t){document.documentElement.dataset.theme=t;
document.getElementById('themeBtn').innerHTML=t==='dark'?moonIcon:sunIcon;
applyColors()}
function applyColors(){const bg=localStorage.getItem('tgdrive-bg');
const ac=localStorage.getItem('tgdrive-accent');
if(bg)document.documentElement.style.setProperty('--paper',bg);
if(ac)document.documentElement.style.setProperty('--accent',ac)}
applyTheme(localStorage.getItem('tgdrive-theme')||
(matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light'));
document.getElementById('themeBtn').onclick=()=>{
const next=document.documentElement.dataset.theme==='dark'?'light':'dark';
localStorage.setItem('tgdrive-theme',next);applyTheme(next)};
document.addEventListener('dragstart',e=>{
const el=e.target.closest('[data-drag]');if(!el)return;
window.__dragId=el.dataset.drag;
e.dataTransfer.effectAllowed='move';
try{e.dataTransfer.setData('text/plain',window.__dragId)}catch(_){}});
document.addEventListener('dragend',()=>{window.__dragId=null;
document.querySelectorAll('.drop-hi').forEach(x=>x.classList.remove('drop-hi'))});
function dropTarget(e){return e.target.closest(
'[data-drop],[data-drop-crumb],[data-nav="drive"],[data-nav="home"],'+
'[data-nav="trash"]')}
document.addEventListener('dragover',e=>{if(!window.__dragId)return;
const t=dropTarget(e);if(!t)return;e.preventDefault();
e.dataTransfer.dropEffect='move';
document.querySelectorAll('.drop-hi').forEach(x=>{if(x!==t)x.classList.remove('drop-hi')});
t.classList.add('drop-hi')});
document.addEventListener('dragleave',e=>{const t=dropTarget(e);
if(t)t.classList.remove('drop-hi')});
document.addEventListener('drop',async e=>{if(!window.__dragId)return;
const t=dropTarget(e);const id=window.__dragId;window.__dragId=null;
document.querySelectorAll('.drop-hi').forEach(x=>x.classList.remove('drop-hi'));
if(!t)return;e.preventDefault();e.stopPropagation();
try{
if(t.dataset.drop){if(t.dataset.drop===id)return;
await post('/api/move',{id:id,parent:t.dataset.drop})}
else if(t.dataset.dropCrumb!==undefined){
await post('/api/move',{id:id,parent:trail[+t.dataset.dropCrumb].id})}
else if(t.dataset.nav==='drive'||t.dataset.nav==='home'){
await post('/api/move',{id:id,parent:'root'})}
else if(t.dataset.nav==='trash'){
await post('/api/delete',{id:id})}
driveView()}catch(err){const el=document.getElementById('err');
if(el)el.textContent=err.message}});
boot();

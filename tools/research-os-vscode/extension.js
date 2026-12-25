
const vscode=require('vscode');
const http=require('http');
const fs=require('fs');const path=require('path');const os=require('os');const cp=require('child_process');

function cfg(){const c=vscode.workspace.getConfiguration('researchos');
 return {base:(c.get('baseUrl')||'http://127.0.0.1:8010').replace(/\/$/,''),actor:c.get('actor')||'owner'};}

function req(method,path,body){
 return new Promise((resolve,reject)=>{
  const {base,actor}=cfg();const u=new URL(base+path);
  const data=body?JSON.stringify(body):null;
  const r=http.request({hostname:u.hostname,port:u.port,path:u.pathname,method,
   headers:{'Content-Type':'application/json','X-Actor':actor,...(data?{'Content-Length':Buffer.byteLength(data)}:{})},
   timeout:300000},res=>{
    let t='';res.on('data',c=>t+=c);
    res.on('end',()=>{try{resolve(JSON.parse(t))}catch(e){resolve(t)}});
   });
  r.on('timeout',()=>{r.destroy(new Error('timeout'))});
  r.on('error',reject);
  if(data)r.write(data);
  r.end();
 });
}


// ---------- Agent: read/write files, run commands (with approval) ----------
function wsRoot(){const f=vscode.workspace.workspaceFolders;return f&&f.length?f[0].uri.fsPath:os.homedir();}
function safePath(p){
 const root=wsRoot();const full=path.resolve(root,p||'.');
 if(full!==root&&!full.startsWith(root+path.sep))throw new Error('path นอก workspace: '+p);
 return full;
}
async function approve(title,detail){
 const pick=await vscode.window.showWarningMessage(title,{modal:true,detail},'อนุญาต','ปฏิเสธ');
 return pick==='อนุญาต';
}
async function showDiff(full,newContent){
 const tmp=path.join(os.tmpdir(),'research-os-preview-'+Date.now()+path.extname(full));
 fs.writeFileSync(tmp,newContent,'utf8');
 const left=fs.existsSync(full)?vscode.Uri.file(full):vscode.Uri.parse('untitled:empty');
 await vscode.commands.executeCommand('vscode.diff',left,vscode.Uri.file(tmp),'Research OS จะแก้: '+path.basename(full));
}
const TOOLS={
 list_files:async a=>{
  const dir=safePath(a.path||'.');
  return fs.readdirSync(dir,{withFileTypes:true}).slice(0,200)
   .map(e=>(e.isDirectory()?'[dir] ':'')+e.name).join('\n')||'(ว่าง)';
 },
 read_file:async a=>{
  const full=safePath(a.path);
  return fs.readFileSync(full,'utf8').slice(0,12000);
 },
 search_text:async a=>{
  const root=wsRoot();const hits=[];
  const walk=d=>{for(const e of fs.readdirSync(d,{withFileTypes:true})){
   if(hits.length>=40)return;
   if(['node_modules','vendor','.git','storage'].includes(e.name))continue;
   const p=path.join(d,e.name);
   if(e.isDirectory())walk(p);
   else if(/\.(php|js|ts|json|md|txt|py|blade\.php|css|html)$/.test(e.name)){
    const lines=fs.readFileSync(p,'utf8').split('\n');
    lines.forEach((l,i)=>{if(l.includes(a.query)&&hits.length<40)hits.push(path.relative(root,p)+':'+(i+1)+': '+l.trim().slice(0,160));});
   }}};
  walk(safePath(a.path||'.'));
  return hits.join('\n')||'ไม่พบ';
 },
 write_file:async a=>{
  const full=safePath(a.path);
  await showDiff(full,a.content||'');
  if(!await approve('Research OS จะเขียนไฟล์นี้?','ไฟล์: '+full+'\nดู diff ที่เปิดอยู่ก่อนกดอนุญาต'))return 'ผู้ใช้ปฏิเสธการเขียนไฟล์';
  fs.mkdirSync(path.dirname(full),{recursive:true});
  fs.writeFileSync(full,a.content||'','utf8');
  const doc=await vscode.workspace.openTextDocument(full);
  await vscode.window.showTextDocument(doc,{preview:false});
  return 'เขียนไฟล์แล้ว: '+a.path;
 },
 replace_in_file:async a=>{
  const full=safePath(a.path);
  const cur=fs.readFileSync(full,'utf8');
  if(!cur.includes(a.find))return 'ไม่พบข้อความที่จะแทนที่ใน '+a.path;
  const next=cur.replace(a.find,a.replace||'');
  await showDiff(full,next);
  if(!await approve('Research OS จะแก้ไฟล์นี้?','ไฟล์: '+full+'\nดู diff ที่เปิดอยู่ก่อนกดอนุญาต'))return 'ผู้ใช้ปฏิเสธการแก้ไฟล์';
  fs.writeFileSync(full,next,'utf8');
  const doc=await vscode.workspace.openTextDocument(full);
  await vscode.window.showTextDocument(doc,{preview:false});
  return 'แก้ไฟล์แล้ว: '+a.path;
 },
 run_command:async a=>{
  if(!await approve('Research OS จะรันคำสั่งนี้?',a.command))return 'ผู้ใช้ปฏิเสธการรันคำสั่ง';
  return await new Promise(resolve=>{
   cp.exec(a.command,{cwd:wsRoot(),timeout:120000,maxBuffer:1024*1024},(err,stdout,stderr)=>{
    resolve(((stdout||'')+(stderr||'')).slice(0,8000)||(err?('error: '+err.message):'(ไม่มี output)'));
   });
  });
 }
};
function extractJson(t){
 const i=t.indexOf('{');if(i<0)return null;
 let depth=0,inStr=false,esc=false;
 for(let j=i;j<t.length;j++){const c=t[j];
  if(esc){esc=false;continue;}
  if(c==='\\'){esc=true;continue;}
  if(c==='"')inStr=!inStr;
  if(inStr)continue;
  if(c==='{')depth++;
  if(c==='}'&&--depth===0){try{return JSON.parse(t.slice(i,j+1));}catch(e){return null;}}
 }
 return null;
}
async function askModel(prompt){
 const r=await req('POST','/api/v1/platform/tools',{tool:'generate',input:{prompt}});
 return (r.result&&r.result.text)||JSON.stringify(r);
}
async function runAgent(view,userText,withSelection){
 const sel=vscode.window.activeTextEditor&&vscode.window.activeTextEditor.document.getText(vscode.window.activeTextEditor.selection);
 const openFile=vscode.window.activeTextEditor?vscode.window.activeTextEditor.document.uri.fsPath:'';
 let convo='คุณคือ Research OS Agent ใน VS Code workspace: '+wsRoot()+'\nไฟล์ที่เปิดอยู่: '+openFile+
  (withSelection&&sel?'\nโค้ดที่ผู้ใช้เลือก:\n'+sel.slice(0,6000):'')+
  '\n\nเครื่องมือที่ใช้ได้ ตอบเป็น JSON อย่างเดียว ห้ามมีข้อความอื่น:\n'+
  '{"tool":"list_files","path":"."}\n{"tool":"read_file","path":"relative/path"}\n'+
  '{"tool":"search_text","query":"คำค้น","path":"."}\n'+
  '{"tool":"write_file","path":"relative/path","content":"เนื้อไฟล์เต็ม"}\n'+
  '{"tool":"replace_in_file","path":"relative/path","find":"ข้อความเดิม","replace":"ข้อความใหม่"}\n'+
  '{"tool":"run_command","command":"คำสั่ง PowerShell"}\n'+
  'เมื่อเสร็จหรือตอบได้เลย ให้ตอบ {"final":"คำตอบภาษาไทย"}\n'+
  'กฎ: อ่านไฟล์ก่อนแก้เสมอ แก้ทีละจุดเล็ก ๆ ใช้ replace_in_file ก่อน write_file ทับทั้งไฟล์\n\nผู้ใช้: '+userText;
 for(let step=0;step<8;step++){
  const reply=await askModel(convo);
  const obj=extractJson(reply);
  if(!obj||obj.final!==undefined)return obj?String(obj.final):reply;
  if(!TOOLS[obj.tool])return reply;
  view.webview.postMessage({type:'step',text:'🔧 '+obj.tool+' '+(obj.path||obj.command||obj.query||'')});
  let result;
  try{result=await TOOLS[obj.tool](obj);}catch(e){result='error: '+e.message;}
  view.webview.postMessage({type:'step',text:'↩ '+String(result).slice(0,300)});
  convo+='\n\nคุณเรียกเครื่องมือ: '+JSON.stringify(obj).slice(0,2000)+'\nผลลัพธ์:\n'+String(result).slice(0,8000)+'\n\nทำขั้นต่อไป หรือตอบ {"final":"..."}';
 }
 return 'ทำครบ 8 ขั้นแล้วยังไม่จบ ลองสั่งให้แคบลงอีกนิดครับ';
}

let viewRef=null;
async function status(){
 try{const ops=await req('GET','/api/v1/platform/operations');
  const os=ops.research_os||{};const m=((ops.adapter_models||{}).data||[])[0];
  return {ok:os.status==='ok',text:(os.status||'down')+' · '+((ops.providers||{}).active||'-')+' · '+(m?m.id:'-')};
 }catch(e){return {ok:false,text:'ต่อ Laravel 8010 ไม่ได้: '+e.message};}
}
async function pushStatus(){if(viewRef)viewRef.webview.postMessage({type:'status',...(await status())});}

class ChatView{
 resolveWebviewView(view){
  viewRef=view;
  view.webview.options={enableScripts:true};
  view.webview.html=html();
  view.webview.onDidReceiveMessage(async msg=>{
   if(msg.type==='ready'){pushStatus();}
   if(msg.type==='chat'){
    const t0=Date.now();
    try{
     let text;
     if(msg.agent){text=await runAgent(view,msg.text,msg.withSelection);}
     else{
      const sel=vscode.window.activeTextEditor&&vscode.window.activeTextEditor.document.getText(vscode.window.activeTextEditor.selection);
      const prompt=msg.text+(msg.withSelection&&sel?'\n\n--- โค้ดที่เลือกใน VS Code ---\n'+sel.slice(0,12000):'');
      const r=await req('POST','/api/v1/platform/tools',{tool:'generate',input:{prompt}});
      text=(r.result&&r.result.text)||JSON.stringify(r,null,2);
     }
     view.webview.postMessage({type:'reply',text,secs:((Date.now()-t0)/1000).toFixed(1)});
    }catch(e){view.webview.postMessage({type:'reply',text:'error: '+e.message+'\nเช็กว่า Laravel 8010 เปิดอยู่ไหม',secs:''});}
   }
   if(msg.type==='insert'){
    const ed=vscode.window.activeTextEditor;
    if(ed)ed.edit(b=>b.insert(ed.selection.active,msg.text));
    else vscode.window.showWarningMessage('เปิดไฟล์ก่อน แล้วค่อยกดแทรกโค้ด');
   }
   if(msg.type==='copy'){vscode.env.clipboard.writeText(msg.text);vscode.window.showInformationMessage('คัดลอกแล้ว');}
  });
 }
}

function html(){return `<!DOCTYPE html><html lang="th"><head><meta charset="utf-8">
<style>
body{font-family:var(--vscode-font-family);color:var(--vscode-foreground);margin:0;display:flex;flex-direction:column;height:100vh}
#status{padding:8px 12px;font-size:12px;color:var(--vscode-descriptionForeground);border-bottom:1px solid var(--vscode-panel-border)}
.dot{display:inline-block;width:8px;height:8px;border-radius:50%;background:#999;margin-right:6px}.dot.ok{background:#22c55e}.dot.bad{background:#ef4444}
#log{flex:1;overflow-y:auto;padding:12px;display:flex;flex-direction:column;gap:10px}
.msg{padding:10px 13px;border-radius:16px;line-height:1.6;white-space:pre-wrap;max-width:92%;font-size:13.5px}
.me{align-self:flex-end;background:var(--vscode-button-background);color:var(--vscode-button-foreground)}
.ai{align-self:flex-start;background:var(--vscode-editorWidget-background)}
.meta{display:flex;gap:2px}.meta button{border:0;background:transparent;color:var(--vscode-descriptionForeground);cursor:pointer;padding:4px 7px;border-radius:7px}
.meta button:hover{background:var(--vscode-toolbar-hoverBackground)}
.wrap{display:flex;flex-direction:column}.wrap.me{align-items:flex-end}.wrap.ai{align-items:flex-start}
.chips{display:flex;gap:6px;flex-wrap:wrap;padding:0 12px 8px}
.chip{border:1px solid var(--vscode-panel-border);background:transparent;color:inherit;border-radius:999px;padding:6px 12px;cursor:pointer;font-size:12px}
.composer{margin:0 10px 10px;border:1px solid var(--vscode-panel-border);border-radius:22px;padding:10px 10px 8px 16px}
textarea{width:100%;border:0;outline:0;resize:none;background:transparent;color:inherit;font:inherit;min-height:44px}
.bar{display:flex;align-items:center;gap:6px}.hint{font-size:11px;color:var(--vscode-descriptionForeground);margin-right:auto}
.iconbtn{width:32px;height:32px;border-radius:50%;border:1px solid var(--vscode-panel-border);background:transparent;color:inherit;cursor:pointer}
.send{width:34px;height:34px;border-radius:50%;border:0;background:#3b82f6;color:#fff;cursor:pointer}
.send:disabled{opacity:.4}
label.sel{font-size:11.5px;color:var(--vscode-descriptionForeground);display:flex;gap:5px;align-items:center}
</style></head><body>
<div id="status"><span class="dot" id="dot"></span><span id="stext">กำลังเช็กสถานะ…</span></div>
<div id="log"></div>
<div class="chips">
<button class="chip" onclick="preset('สวัสดี แนะนำตัวสั้น ๆ')">✨ แนะนำตัว</button>
<button class="chip" onclick="preset('อ่านไฟล์ที่เปิดอยู่แล้วอธิบายให้หน่อย',true)">💻 อธิบายโค้ดที่เลือก</button>
<button class="chip" onclick="preset('สรุปสถานะระบบ Research OS ให้หน่อย')">📊 สรุปสถานะ</button>
</div>
<div class="composer">
<textarea id="prompt" placeholder="ถาม Research OS…">สวัสดี แนะนำตัวสั้น ๆ</textarea>
<div class="bar">
<label class="sel"><input type="checkbox" id="agent" checked> Agent อ่าน/เขียนไฟล์</label><label class="sel"><input type="checkbox" id="withsel"> แนบโค้ดที่เลือก</label>
<span class="hint" id="gen"></span>
<button class="send" id="btn" onclick="send()" title="ส่ง">↑</button>
</div></div>
<script>
const vscode=acquireVsCodeApi();let pending=null,last='';
function add(text,who){
 const w=document.createElement('div');w.className='wrap '+who;
 const d=document.createElement('div');d.className='msg '+who;d.textContent=text;w.appendChild(d);
 if(who==='ai'){
  const m=document.createElement('div');m.className='meta';
  const c=document.createElement('button');c.textContent='⧉ คัดลอก';c.onclick=()=>vscode.postMessage({type:'copy',text:d.textContent});
  const i=document.createElement('button');i.textContent='⬇ แทรกในไฟล์';i.onclick=()=>vscode.postMessage({type:'insert',text:d.textContent});
  const r=document.createElement('button');r.textContent='↻ ถามซ้ำ';r.onclick=()=>{if(last){document.getElementById('prompt').value=last;send()}};
  m.append(c,i,r);w.appendChild(m);
 }
 const log=document.getElementById('log');log.appendChild(w);log.scrollTop=log.scrollHeight;return d;
}
function preset(t,sel){document.getElementById('prompt').value=t;document.getElementById('withsel').checked=!!sel;send()}
function send(){
 const t=document.getElementById('prompt').value.trim();if(!t)return;last=t;
 add(t,'me');pending=add('โมเดลกำลังคิด…','ai');
 document.getElementById('btn').disabled=true;document.getElementById('gen').textContent='รอโมเดลตอบ…';
 vscode.postMessage({type:'chat',text:t,withSelection:document.getElementById('withsel').checked,agent:document.getElementById('agent').checked});
}
document.getElementById('prompt').addEventListener('keydown',e=>{if(e.key==='Enter'&&(e.ctrlKey||e.metaKey))send()});
window.addEventListener('message',e=>{
 const m=e.data;
 if(m.type==='reply'){if(pending)pending.textContent=m.text;document.getElementById('btn').disabled=false;
  document.getElementById('gen').textContent=m.secs?'ใช้เวลา '+m.secs+' วิ':'';}
 if(m.type==='step'){const d=document.createElement('div');d.style.cssText='font-size:11.5px;color:var(--vscode-descriptionForeground);white-space:pre-wrap;padding:0 4px';d.textContent=m.text;const log=document.getElementById('log');log.insertBefore(d,pending?pending.parentNode:null);log.scrollTop=log.scrollHeight;}
 if(m.type==='status'){document.getElementById('dot').className='dot '+(m.ok?'ok':'bad');
  document.getElementById('stext').textContent=m.text;}
 if(m.type==='clear'){document.getElementById('log').innerHTML='';add('สวัสดีครับ พิมพ์ข้อความด้านล่างได้เลย','ai');}
});
add('สวัสดีครับ พิมพ์ข้อความด้านล่างได้เลย หรือกดชิปคำสั่ง','ai');
vscode.postMessage({type:'ready'});
</script></body></html>`;}

function activate(ctx){
 ctx.subscriptions.push(vscode.window.registerWebviewViewProvider('researchos.chat',new ChatView()));
 ctx.subscriptions.push(vscode.commands.registerCommand('researchos.openChat',()=>vscode.commands.executeCommand('workbench.view.extension.researchos')));
 ctx.subscriptions.push(vscode.commands.registerCommand('researchos.newChat',()=>{if(viewRef)viewRef.webview.postMessage({type:'clear'});}));
 ctx.subscriptions.push(vscode.commands.registerCommand('researchos.refreshStatus',pushStatus));
}
function deactivate(){}
module.exports={activate,deactivate};

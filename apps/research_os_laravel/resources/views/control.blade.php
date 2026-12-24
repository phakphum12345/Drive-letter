<!DOCTYPE html>
<html lang="th">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Research OS Control</title>
<style>
*{box-sizing:border-box}body{margin:0;font-family:Segoe UI,system-ui,sans-serif;background:linear-gradient(135deg,#0f172a,#1e1b4b 55%,#0c4a6e);color:#e2e8f0;min-height:100vh}
.wrap{max-width:1100px;margin:0 auto;padding:28px 18px 48px}
h1{margin:0;font-size:30px}h1 span{background:linear-gradient(90deg,#38bdf8,#a78bfa,#f472b6);-webkit-background-clip:text;background-clip:text;color:transparent}
.sub{color:#94a3b8;margin:6px 0 22px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:14px;margin-bottom:14px}
.card{background:rgba(255,255,255,.06);border:1px solid rgba(255,255,255,.12);border-radius:16px;padding:16px}
.card h3{margin:0 0 8px;font-size:14px;color:#94a3b8}
.big{font-size:20px;font-weight:700}.dot{display:inline-block;width:10px;height:10px;border-radius:50%;background:#64748b;margin-right:8px}
.dot.ok{background:#34d399;box-shadow:0 0 10px #34d399}.dot.bad{background:#f87171}
button{background:linear-gradient(90deg,#0284c7,#7c3aed);color:#fff;border:0;border-radius:10px;padding:10px 18px;font-size:15px;cursor:pointer}
button:disabled{opacity:.5}button.ghost{background:rgba(255,255,255,.08);border:1px solid rgba(255,255,255,.18)}
textarea,select,input{width:100%;background:rgba(0,0,0,.35);color:#e2e8f0;border:1px solid rgba(255,255,255,.18);border-radius:10px;padding:11px;font-size:15px;font-family:inherit}
textarea{min-height:90px}.row{display:flex;gap:10px;flex-wrap:wrap;align-items:center}.grow{flex:1 1 200px}
pre{background:rgba(0,0,0,.45);border-radius:12px;padding:14px;overflow:auto;max-height:380px;white-space:pre-wrap;font-size:13px}
label{font-size:13px;color:#94a3b8;display:block;margin-bottom:6px}.mt{margin-top:14px}.answer{font-size:16px;line-height:1.7;white-space:pre-wrap}
</style></head><body><div class="wrap">
<h1>Research OS <span>Control Panel</span></h1>
<p class="sub">Laravel 8010 to shim 8795 to Research OS 8787 / adapter 8788 to llama-16k local</p>
<div class="grid">
<div class="card"><h3>Laravel</h3><div class="big"><span class="dot" id="d-laravel"></span><span id="s-laravel">...</span></div></div>
<div class="card"><h3>Research OS API</h3><div class="big"><span class="dot" id="d-os"></span><span id="s-os">...</span></div></div>
<div class="card"><h3>Provider</h3><div class="big" id="s-provider">...</div></div>
<div class="card"><h3>Model</h3><div class="big" id="s-model">...</div></div>
</div>
<div class="card"><div class="row">
<button onclick="refresh()" id="btn-refresh">Refresh status</button>
<button class="ghost" onclick="controlHealth()">Control: health</button>
<button class="ghost" onclick="showOps()">Operations snapshot</button>
</div></div>
<div class="card mt">
<label>คุยกับโมเดล local ผ่าน tools/generate</label>
<textarea id="prompt">สวัสดี แนะนำตัวสั้น ๆ</textarea>
<div class="row mt"><button onclick="generate()" id="btn-gen">ส่งให้โมเดล</button><span id="gen-status" class="sub" style="margin:0"></span></div>
<div class="answer mt" id="answer"></div>
</div>
<div class="card mt">
<label>เรียก tool ตรง</label>
<div class="row">
<div class="grow"><select id="tool"><option>echo</option><option>health</option><option>operations</option><option>generate</option></select></div>
<div class="grow"><input id="tool-input" value='{"x":1}'></div>
<button onclick="callTool()">Invoke</button>
</div></div>
<div class="card mt"><label>Output</label><pre id="out">พร้อมใช้งาน</pre></div>
</div>
<script>
const out=document.getElementById('out');
function show(x){out.textContent=typeof x==='string'?x:JSON.stringify(x,null,2)}
async function api(p,o){const r=await fetch(p,o);const t=await r.text();try{return JSON.parse(t)}catch(e){return t}}
function post(p,b){return api(p,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b)})}
function setDot(id,ok){document.getElementById(id).className='dot '+(ok?'ok':'bad')}
async function refresh(){
 const b=document.getElementById('btn-refresh');b.disabled=true;
 try{
  const h=await api('/api/health');
  document.getElementById('s-laravel').textContent=h.status||'down';setDot('d-laravel',h.status==='ok');
  const ops=await api('/api/v1/platform/operations');const os=ops.research_os||{};
  document.getElementById('s-os').textContent=(os.status||'down')+' '+(os.version||'');setDot('d-os',os.status==='ok');
  document.getElementById('s-provider').textContent=(ops.providers||{}).active||'-';
  const m=((ops.adapter_models||{}).data||[])[0];
  document.getElementById('s-model').textContent=m?m.id:'-';show(ops);
 }catch(e){show('error: '+e)}
 b.disabled=false;
}
async function showOps(){show(await api('/api/v1/platform/operations'))}
async function controlHealth(){show(await post('/api/v1/platform/control',{command:{action:'health'}}))}
async function generate(){
 const b=document.getElementById('btn-gen'),st=document.getElementById('gen-status'),a=document.getElementById('answer');
 b.disabled=true;st.textContent='โมเดลกำลังคิด...';a.textContent='';const t0=Date.now();
 try{
  const r=await post('/api/v1/platform/tools',{tool:'generate',input:{prompt:document.getElementById('prompt').value}});
  a.textContent=(r.result&&r.result.text)||JSON.stringify(r);
  st.textContent='ใช้เวลา '+((Date.now()-t0)/1000).toFixed(1)+' วิ';show(r);
 }catch(e){a.textContent='error: '+e;st.textContent=''}
 b.disabled=false;
}
async function callTool(){
 let input={};try{input=JSON.parse(document.getElementById('tool-input').value||'{}')}catch(e){show('input ไม่ใช่ JSON');return}
 show(await post('/api/v1/platform/tools',{tool:document.getElementById('tool').value,input}));
}
refresh();
</script>
</body>
</html>

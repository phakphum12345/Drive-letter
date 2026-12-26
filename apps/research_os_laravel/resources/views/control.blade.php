<!DOCTYPE html>
<html lang="th"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Research OS</title>
<style>
*{box-sizing:border-box}
body{margin:0;font-family:Segoe UI,system-ui,sans-serif;background:#fff;color:#111827}
.app{display:flex;height:100dvh;overflow:hidden}
/* sidebar แบบโครงต้นฉบับ */
.side{width:280px;flex:0 0 280px;background:#f7f7f8;border-right:1px solid #e5e7eb;padding:16px 12px;display:flex;flex-direction:column;gap:4px}
.logo{font-size:19px;font-weight:800;padding:4px 10px 12px}
.logo span{background:linear-gradient(90deg,#2563eb,#9333ea,#db2777);-webkit-background-clip:text;background-clip:text;color:transparent}
.side button{display:flex;justify-content:flex-start;gap:10px;align-items:center;width:100%;text-align:left;background:transparent;border:0;color:#1f2937;padding:10px 12px;border-radius:12px;font-size:15px;cursor:pointer}
.side button:hover{background:#ececf1}
.side button.active{background:#e0e7ff;font-weight:700}
.side .kbd{color:#9ca3af;font-size:12px;margin-left:auto}
.search{width:100%;border:1px solid #e5e7eb;background:#fff;border-radius:12px;padding:10px 12px;font-size:14px;margin:2px 0 8px}
.sec{color:#6b7280;font-size:12px;font-weight:700;padding:16px 12px 6px}
#history{overflow-y:auto;min-height:0}
#history .hist{font-size:13.5px;color:#374151;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;display:block}
.profile{margin-top:auto;border-top:1px solid #e5e7eb;padding:12px 10px 2px;font-size:14px}
.profile .sub{color:#6b7280;font-size:12px;margin-top:2px}
.dot{display:inline-block;width:9px;height:9px;border-radius:50%;background:#9ca3af;margin-right:7px}
.dot.ok{background:#16a34a}.dot.bad{background:#dc2626}
/* main กลางจอ */
.main{flex:1;padding:26px 28px 28px;min-height:100vh;display:flex;flex-direction:column}
.wrap{width:100%;max-width:820px;margin:0 auto;padding:0 20px;display:flex;flex-direction:column;flex:1;min-height:0}
.panel{display:none;flex:1;min-height:0;flex-direction:column;overflow-y:auto;padding:28px 0 24px}
.panel.active{display:flex}
h1{font-size:30px;font-weight:700;text-align:center;margin:6vh 0 8px}
.panel:not(#panel-chat) h1{text-align:left;margin:0 0 4px;font-size:26px}
.sub{color:#6b7280;text-align:center;margin:0 0 22px}
.panel:not(#panel-chat) .sub{text-align:left}
.chatlog{flex:1;min-height:0;overflow-y:auto;display:flex;flex-direction:column;gap:12px;padding:8px 2px}
.msg{padding:12px 16px;border-radius:20px;line-height:1.65;white-space:pre-wrap;max-width:78%;font-size:15.5px;overflow-wrap:anywhere;word-break:break-word;min-width:0}
.msg.me{align-self:flex-end;background:#f0f0f2;color:#111827;border-radius:20px}
.msg.ai{align-self:flex-start;background:transparent;padding:4px 2px;max-width:100%}
/* composer แคปซูล */
.composer{flex:0 0 auto;border:1px solid #d1d5db;border-radius:28px;padding:12px 12px 10px 20px;box-shadow:0 4px 24px rgba(0,0,0,.06);background:#fff}
.composer textarea{width:100%;border:0;outline:0;resize:none;font:inherit;font-size:16px;min-height:52px;max-height:140px}
.composer .bar{display:flex;align-items:center;gap:8px}
.composer .hint{color:#9ca3af;font-size:12.5px;margin-right:auto}
.send{width:40px;height:40px;border-radius:50%;border:0;background:#3b82f6;color:#fff;font-size:18px;cursor:pointer}
.iconbtn{width:38px;height:38px;border-radius:50%;border:1px solid #e5e7eb;background:#fff;font-size:17px;cursor:pointer;color:#374151}
.iconbtn:hover{background:#f3f4f6}
.modepill{border:1px solid #e5e7eb;background:#fff;border-radius:999px;padding:9px 16px;font-size:14px;cursor:pointer}
.modepill:hover{background:#f3f4f6}
.msgwrap{display:flex;flex-direction:column;max-width:100%;min-width:0}
.msgwrap.me{align-items:flex-end}.msgwrap.ai{align-items:flex-start}
.msgmeta{display:flex;gap:2px;align-items:center;color:#9ca3af;font-size:12.5px;padding:2px 4px}
.msgmeta button{border:0;background:transparent;cursor:pointer;color:#6b7280;font-size:14px;padding:5px 7px;border-radius:8px}
.msgmeta button:hover{background:#f3f4f6}
.msgmeta button.on{color:#2563eb;background:#dbeafe}
.titlepill{border:1px solid #e5e7eb;background:#fff;border-radius:999px;padding:7px 16px;font-size:14px;max-width:260px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.topbar .spacer{flex:1}
.menuwrap{position:relative}
.menu{position:absolute;right:0;top:46px;background:#fff;border:1px solid #e5e7eb;border-radius:16px;box-shadow:0 12px 36px rgba(0,0,0,.13);padding:6px;min-width:210px;display:none;z-index:30}
.menu.open{display:block}
.menu button{display:block;width:100%;text-align:left;border:0;background:transparent;padding:10px 12px;border-radius:10px;font-size:14.5px;cursor:pointer;height:auto}
.menu button:hover{background:#f3f4f6}
.attachchip{display:none;align-items:center;gap:8px;background:#eff6ff;border:1px solid #bfdbfe;color:#1d4ed8;border-radius:999px;padding:5px 12px;font-size:13px;margin-bottom:8px}
.attachchip button{border:0;background:transparent;cursor:pointer;color:#1d4ed8}
.send:disabled{opacity:.4}
.chips{display:flex;gap:8px;justify-content:center;flex-wrap:wrap;padding:14px 0 4px}
.chip{border:1px solid #e5e7eb;background:#fff;border-radius:999px;padding:9px 16px;font-size:14px;cursor:pointer}
.chip:hover{background:#f3f4f6}
/* การ์ด/ฟอร์มหน้าอื่น */
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:14px}
.card{border:1px solid #e5e7eb;border-radius:20px;padding:18px;margin-bottom:14px;background:#fff}
.card h3{margin:0 0 6px;font-size:15px}.card .hint{color:#6b7280;font-size:13px;margin:0 0 12px;line-height:1.5}
.stat{font-size:13px;color:#6b7280}.big{font-size:20px;font-weight:800;margin-top:4px}
label{font-size:13px;color:#6b7280;display:block;margin-bottom:6px}
select,input{width:100%;border:1px solid #d1d5db;border-radius:12px;padding:11px;font:inherit;font-size:15px;margin-bottom:10px;background:#fff}
button.act{background:#2563eb;color:#fff;border:0;border-radius:999px;padding:11px 20px;font-size:15px;cursor:pointer;font-weight:600}
button.act:disabled{opacity:.5}
button.ghost{background:#fff;border:1px solid #d1d5db;border-radius:999px;padding:11px 18px;font-size:15px;cursor:pointer}
.row{display:flex;gap:10px;flex-wrap:wrap;align-items:center}
pre{background:#0b1120;color:#e2e8f0;border-radius:16px;padding:16px;overflow:auto;white-space:pre-wrap;word-break:break-word;font-size:13px;line-height:1.55;flex:1}
.toast{position:fixed;right:22px;bottom:22px;background:#14532d;color:#fff;padding:13px 18px;border-radius:14px;display:none;z-index:9;max-width:420px}
.toast.err{background:#991b1b}

.topbar{flex:0 0 auto;display:flex;align-items:center;gap:6px;padding:10px 14px;border-bottom:1px solid #f0f0f2}
.topbar button{width:38px;height:38px;border:0;background:transparent;border-radius:10px;font-size:17px;cursor:pointer;color:#374151}
.topbar button:hover:not(:disabled){background:#f3f4f6}
.topbar button:disabled{opacity:.3;cursor:default}
.topbar .title{font-weight:700;font-size:15px;margin-left:6px}
.side{transition:width .18s ease,flex-basis .18s ease}
.side.collapsed{width:64px;flex-basis:64px;padding:16px 8px}
.side.collapsed .logo,.side.collapsed .search,.side.collapsed .sec,.side.collapsed #history,.side.collapsed .profile .sub,.side.collapsed .profile b,.side.collapsed .kbd,.side.collapsed .lbl{display:none}
.side.collapsed button{justify-content:center;padding:10px 0}
.side.collapsed .profile{text-align:center}
@media(max-width:820px){.side{display:none}.side.open{display:flex;position:fixed;z-index:20;height:100dvh;box-shadow:0 0 40px rgba(0,0,0,.2)}}

.menu{min-width:250px}.menu button{width:100%!important;height:auto!important;white-space:nowrap;line-height:1.45;text-align:left}/*menu-fix*/
.msg.pending{display:flex;align-items:center;gap:10px}
.msg.pending::before{content:'';width:18px;height:18px;flex:0 0 auto;border-radius:50%;border:3px solid rgba(148,163,184,.35);border-top-color:#38bdf8;animation:ros-spin .8s linear infinite}
@keyframes ros-spin{to{transform:rotate(360deg)}}
.main{max-width:none!important;width:100%;padding:0!important}.wrap{max-width:none!important;width:100%}.panel{display:none!important}.panel.active{display:flex!important;flex-direction:column;flex:1;min-height:0;overflow-y:auto;padding:20px 28px}#panel-github{overflow:hidden!important}#gh-detail{flex:1;min-height:0}#gh-list{flex:0 1 auto;max-height:38%;overflow-y:auto}/* ros-scroll-fix-v4 */
#panel-github{overflow-y:scroll!important;height:100%!important}
#gh-detail{height:190px!important;max-height:190px!important;overflow-y:scroll!important;overflow-x:hidden!important}
#panel-github::-webkit-scrollbar,#gh-detail::-webkit-scrollbar{width:12px}
#panel-github::-webkit-scrollbar-thumb{background:#c4c9d1;border-radius:8px}
#gh-detail::-webkit-scrollbar-thumb{background:#475569;border-radius:8px}
</style></head><body>
<div class="app">
<aside class="side">
<div class="logo">Research OS <span>Control</span></div>
<button onclick="newChat()">✎ <span class="lbl">New chat</span> <span class="kbd">Ctrl+Shift+O</span></button>
<input class="search" placeholder="Search" oninput="filterNav(this.value)">
<nav class="nav">
<button data-panel="chat" class="active">🤖 <span class="lbl">AI Chat</span></button>
<button data-panel="dash">📊 <span class="lbl">Dashboard</span></button>
<button data-panel="tools">🧰 <span class="lbl">Tools</span></button>
<button data-panel="platform">⚙️ <span class="lbl">Platform</span></button>
<button data-panel="github">&#128025; <span class="lbl">GitHub</span></button>
<button data-panel="system">&#128421; <span class="lbl">System</span></button>
<button data-panel="knowledge">&#128218; <span class="lbl">Knowledge</span></button>
<button data-panel="control">&#127899; <span class="lbl">Control</span></button>
<button data-panel="copilot">&#129302; <span class="lbl">Copilot</span></button>
<button data-panel="launch">&#128640; <span class="lbl">Launch Desk</span></button>
<button data-panel="conversations">&#128172; <span class="lbl">Conversations</span></button>
<button data-panel="plugins">&#129513; <span class="lbl">Plugins</span></button>
<button data-panel="ailab">&#129514; <span class="lbl">AI Lab</span></button>
<button data-panel="account">&#128100; <span class="lbl">Account</span></button>
<button data-panel="output">📋 <span class="lbl">Output / Log</span></button>
</nav>
<div class="sec">History</div>
<div id="history"></div>
<div class="profile"><span class="dot" id="d-os"></span><b>owner</b><div class="sub">Laravel 8010 · shim 8795 · OS 8787 · adapter 8788<br><span id="s-model">Typhoon2.5-Qwen3-4B local</span></div></div>
</aside>

<main class="main">
<div class="topbar">
<button onclick="toggleSide()" title="พับ/กางแถบซ้าย">☰</button>
<button id="btn-back" onclick="navBack()" title="ย้อนกลับ (Alt+←)" disabled>←</button>
<button id="btn-fwd" onclick="navFwd()" title="ไปข้างหน้า (Alt+→)" disabled>→</button>
<span class="titlepill" id="chat-title">แชทใหม่</span>
<span class="title" id="top-title" style="display:none">AI Chat</span>
<span class="spacer"></span>
<button onclick="shareChat()" title="แชร์แชทนี้">➤</button>
<span class="menuwrap"><button onclick="document.getElementById('chat-menu').classList.toggle('open')" title="เมนูเพิ่มเติม">•••</button>
<span class="menu" id="chat-menu">
<button onclick="menuAct(newChat)">✎ แชทใหม่</button>
<button onclick="menuAct(exportChat)">⬇ ส่งออกแชท (.txt)</button>
<button onclick="menuAct(shareChat)">➤ แชร์ / คัดลอกแชท</button>
<button onclick="menuAct(()=>go('output'))">📋 ดู Output / Log</button>
<button onclick="menuAct(()=>refresh())">⟳ Refresh status</button>
<button onclick="menuAct(clearChat)">🗑 ล้างข้อความในแชท</button>
</span></span>
</div>
<div class="wrap">

<section class="panel active" id="panel-chat">
<h1>เริ่มจากตรงไหนดี?</h1>
<div class="chatlog" id="chatlog"></div>
<div class="composer">
<span class="attachchip" id="attach-chip">📎 <span id="attach-name"></span><button onclick="clearAttach()" title="เอาไฟล์ออก">✕</button></span>
<textarea id="prompt" placeholder="ถาม Research OS…">สวัสดี แนะนำตัวสั้น ๆ</textarea>
<div class="bar">
<button class="iconbtn" onclick="document.getElementById('attach').click()" title="แนบไฟล์ข้อความ">+</button>
<input type="file" id="attach" accept=".txt,.md,.json,.php,.js,.py,.csv,.log" style="display:none" onchange="onAttach(this)">
<span class="hint" id="gen-status">Ctrl+Enter เพื่อส่ง</span>
<button class="modepill" id="mode-pill" onclick="toggleMode()" title="สลับโหมดตอบ">Instant</button>
<button class="iconbtn" id="btn-mic" onclick="dictate()" title="พูดแทนพิมพ์">🎙</button>
<button class="send" id="btn-gen" onclick="generate()" title="ส่ง">↑</button>
</div>
</div>
<div class="chips">
<button class="chip" onclick="preset('สวัสดี แนะนำตัวสั้น ๆ')">✨ แนะนำตัว</button>
<button class="chip" onclick="preset('สรุปสถานะระบบ Research OS ให้หน่อย')">📊 สรุปสถานะระบบ</button>
<button class="chip" onclick="preset('เขียนฟังก์ชัน PHP เช็ก health ของ API ให้หน่อย')">💻 ขอโค้ด PHP</button>
<button class="chip" onclick="go('platform')">⚙️ <span class="lbl">Platform</span> functions</button>
</div>
</section>

<section class="panel" id="panel-dash">
<h1>Dashboard</h1><p class="sub">สถานะระบบทั้งหมด</p>
<div class="grid">
<div class="card"><div class="stat">Laravel</div><div class="big"><span class="dot" id="d-laravel"></span><span id="s-laravel">…</span></div></div>
<div class="card"><div class="stat">Research OS API</div><div class="big" id="s-os">…</div></div>
<div class="card"><div class="stat">Provider</div><div class="big" id="s-provider">…</div></div>
<div class="card"><div class="stat">Project</div><div class="big" id="s-project">…</div></div>
<div class="card"><div class="stat">Google Workspace</div><div class="big" id="s-google">…</div></div>
</div>
<div class="card"><div class="row">
<button class="act" onclick="refresh(this)">⟳ Refresh status</button>
<button class="ghost" onclick="controlHealth(this)">Control: health</button>
<button class="ghost" onclick="showOps(this)">Operations snapshot</button>
</div></div>
</section>

<section class="panel" id="panel-tools">
<h1>Tools</h1><p class="sub">เลือก tool จากรายการ ไม่ต้องพิมพ์ JSON</p>
<div class="card">
<label>Tool</label>
<select id="tool" onchange="toolHint()">
<option value="echo">echo — ส่งค่ากลับมาตรง ๆ</option>
<option value="health">health — สถานะระบบรวม</option>
<option value="operations">operations — snapshot เต็ม</option>
<option value="generate">generate — ให้โมเดลตอบข้อความ</option>
</select>
<label id="tool-input-label">ข้อความ / ค่าที่ส่ง</label>
<input id="tool-input" value="hello from UI">
<button class="act" onclick="callTool(this)">Invoke tool</button>
</div><div class="card" style="margin-top:12px"><h3>&#129520; Emulator tools</h3><button class="act" onclick="emuLoad(this)">โหลด tools</button><div id="emu-list" style="margin-top:12px"></div></div><div class="card" style="margin-top:12px"><h3>&#9881; งานเบื้องหลัง (Jobs)</h3><button class="act" onclick="jobsLoad(this)">โหลด jobs</button><div id="jobs-list" style="margin-top:12px"></div></section>

<section class="panel" id="panel-platform">
<h1>Platform</h1><p class="sub">ฟังก์ชันครบทุกตัว เลือกจากรายการแล้วกดปุ่ม</p>
<div class="grid">
<div class="card"><h3>👤 Identity</h3><p class="hint">ยืนยันตัวตน actor</p>
<label>Actor</label><input id="f-actor" value="owner">
<button class="act" onclick="fnIdentity(this)">Resolve identity</button></div>
<div class="card"><h3>🛡️ Authorization</h3><p class="hint">ถามสิทธิ์ว่า actor ทำสิ่งนี้ได้ไหม</p>
<label>Capability</label><select id="f-cap"><option>tools.invoke</option><option>workflow.dispatch</option><option>messaging.publish</option><option>evidence.record</option><option>audit.record</option><option>control.execute</option></select>
<label>Resource</label><input id="f-res" value="project-001">
<button class="act" onclick="fnAuth(this)">Decide</button></div>
<div class="card"><h3>🔀 Workflow</h3><p class="hint">สั่งงาน workflow</p>
<label>Command</label><select id="f-wf-cmd"><option>research.start</option><option>research.pause</option><option>research.resume</option><option>research.complete</option></select>
<label>Topic</label><input id="f-wf-topic" value="test from UI">
<button class="act" onclick="fnWorkflow(this)">Dispatch</button></div>
<div class="card"><h3>✉️ Messaging</h3><p class="hint">ส่งข้อความเข้า topic</p>
<label>Topic</label><select id="f-msg-topic"><option>research.events</option><option>research.alerts</option><option>system.notice</option></select>
<label>ข้อความ</label><input id="f-msg-text" value="hello from UI">
<button class="act" onclick="fnMessaging(this)">Publish</button></div>
<div class="card"><h3>🧾 Evidence</h3><p class="hint">บันทึกหลักฐานลง ledger</p>
<label>ชนิด</label><select id="f-ev-kind"><option>note</option><option>test-result</option><option>screenshot</option><option>report</option></select>
<label>รายละเอียด</label><input id="f-ev-text" value="บันทึกจากหน้า UI">
<button class="act" onclick="fnEvidence(this)">Record evidence</button></div>
<div class="card"><h3>📜 Audit</h3><p class="hint">บันทึกเหตุการณ์ลง audit log</p>
<label>Action</label><select id="f-au-action"><option>ui.open</option><option>ui.click</option><option>config.change</option><option>manual.check</option></select>
<button class="act" onclick="fnAudit(this)">Record audit</button></div>
<div class="card"><h3>🔢 Contract version</h3><p class="hint">เช็กเวอร์ชันสัญญา API</p>
<label>Version</label><select id="f-ver"><option>1.0.0</option><option>0.9.0</option><option>2.0.0</option></select>
<button class="act" onclick="fnVersion(this)">Check version</button></div>
</div></section>

<section class="panel" id="panel-github">
<h1>GitHub</h1><p class="sub">บัญชีและ repositories จาก backend โดยตรง</p>
<div class="card">
<div class="row"><button class="act" onclick="ghLoad(this)">โหลด repositories</button><span class="sub" id="gh-account" style="margin:0"></span></div>
<pre id="gh-detail" style="flex:1;min-height:320px;margin-top:12px">จอแสดงผล: คลิก repository ด้านล่างเพื่อดูรายละเอียด</pre>
<div id="gh-list" style="margin-top:12px"></div>
</div>
</section>
<section class="panel" id="panel-system">
<h1>System</h1><p class="sub">Projects / Providers / Metrics</p><div class="card"><button class="act" onclick="sysLoad(this)">โหลด System</button><div id="sys-list" style="margin-top:12px"></div></div></section>
<section class="panel" id="panel-knowledge">
<h1>Knowledge</h1><p class="sub">Memory search / Artifacts / Graph</p><div class="card"><div class="row"><input id="mem-q" placeholder="research" style="flex:1"><button class="act" onclick="memSearch(this)">ค้น</button><button class="act" onclick="knowLoad(this)">โหลด artifacts</button></div><div id="know-list" style="margin-top:12px"></div></div></section>
<section class="panel" id="panel-control">
<h1>Control Center</h1><p class="sub">Packages / Audits / Google Workspace</p><div class="card"><button class="act" onclick="ctlLoad(this)">โหลด Control</button><div id="ctl-list" style="margin-top:12px"></div></div></section>
<section class="panel" id="panel-copilot">
<h1>Copilot</h1><p class="sub">Chat with repository context</p><div class="card"><div class="row"><input id="cop-q" placeholder="Ask about this repo" style="flex:1"><button class="act" onclick="copChat(this)">ส่ง</button></div><div id="cop-list" style="margin-top:12px;white-space:pre-wrap"></div></div></section>
<section class="panel" id="panel-launch">
<h1>Launch Desk</h1><p class="sub">Launch readiness plan</p><div class="card"><div class="row"><input id="launch-q" placeholder="Describe the launch" style="flex:1"><button class="act" onclick="launchRun(this)">ส่ง</button></div><div id="launch-list" style="margin-top:12px;white-space:pre-wrap"></div></div></section>
<section class="panel" id="panel-conversations">
<h1>Conversations</h1><p class="sub">Cloud sessions</p><div class="card"><button class="act" onclick="convLoad(this)">โหลด sessions</button><div id="conv-list" style="margin-top:12px"></div></div></section>
<section class="panel" id="panel-plugins">
<h1>Plugins</h1><p class="sub">Google Workspace services / AI connections</p><div class="card"><div class="row"><button class="act" onclick="plugLoad(this)">โหลด plugins</button><button class="act" onclick="plugSave(this)">บันทึก services</button></div><div id="plug-list" style="margin-top:12px"></div></div></section>
<section class="panel" id="panel-ailab">
<h1>AI Lab</h1><p class="sub">Generate / Answer with memory / Memory commit / Analyze / Checkpoints</p><div class="card"><div class="row"><input id="lab-q" placeholder="prompt / question / text" style="flex:1"></div><div class="row" style="margin-top:8px;flex-wrap:wrap;gap:8px"><button class="act" onclick="labRun(this,'generate')">Generate</button><button class="act" onclick="labRun(this,'answer')">Answer+memory</button><button class="act" onclick="labRun(this,'commit')">Memory commit</button><button class="act" onclick="labRun(this,'analyze')">Analyze</button><button class="act" onclick="labRun(this,'checkpoints')">โหลด checkpoints</button><button class="act" onclick="labRun(this,'health')">Owner health</button></div><div id="lab-list" style="margin-top:12px;white-space:pre-wrap"></div></div></section>
<section class="panel" id="panel-account">
<h1>Account</h1><p class="sub">Auth status / Providers / Device pairing</p><div class="card"><div class="row" style="flex-wrap:wrap;gap:8px"><button class="act" onclick="accLoad(this)">โหลด account</button><button class="act" onclick="accPair(this)">Pair device (QR)</button><button class="act" onclick="accSignout(this)">Sign out</button></div><div id="acc-list" style="margin-top:12px;white-space:pre-wrap;word-break:break-all"></div></div></section>
<section class="panel" id="panel-output">
<h1>Output / Log</h1><p class="sub">ผลลัพธ์ดิบล่าสุดจากทุกปุ่มที่กด</p>
<pre id="out">พร้อมใช้งาน</pre>
<div class="row" style="padding-top:12px"><button class="ghost" onclick="document.getElementById('out').textContent='ล้างแล้ว'">ล้าง log</button></div>
</section>

</div></main></div>
<div class="toast" id="toast"></div>
<script>
const out=document.getElementById('out');
function show(x){out.textContent=typeof x==='string'?x:JSON.stringify(x,null,2)}
function addHistory(t){const d=document.createElement('button');d.className='hist';d.textContent=t;d.onclick=()=>go('output');const h=document.getElementById('history');h.prepend(d);while(h.children.length>12)h.lastChild.remove()}
function toast(msg,err){addHistory(msg);const t=document.getElementById('toast');t.textContent=msg;t.className='toast'+(err?' err':'');t.style.display='block';setTimeout(()=>t.style.display='none',4200)}
const TITLES={chat:'AI Chat',dash:'Dashboard',tools:'Tools',platform:'Platform',output:'Output / Log'};
let navStack=['chat'],navIdx=0;
function go(name,push=true){
 const _m=document.querySelector('.main');if(_m)_m.scrollTop=0;window.scrollTo(0,0);
 document.querySelectorAll('.panel').forEach(p=>p.classList.toggle('active',p.id==='panel-'+name));
 const _p=document.getElementById('panel-'+name);if(_p)_p.scrollTop=0;const _w=document.querySelector('.wrap');if(_w)_w.scrollTop=0;
 document.querySelectorAll('.nav button').forEach(b=>b.classList.toggle('active',b.dataset.panel===name));
 document.getElementById('top-title').textContent=TITLES[name]||name;
 if(push&&navStack[navIdx]!==name){navStack=navStack.slice(0,navIdx+1);navStack.push(name);navIdx++}
 document.getElementById('btn-back').disabled=navIdx<=0;
 document.getElementById('btn-fwd').disabled=navIdx>=navStack.length-1;
 if(innerWidth<=820)document.querySelector('.side').classList.remove('open');
}
function navBack(){if(navIdx>0){navIdx--;go(navStack[navIdx],false)}}
function navFwd(){if(navIdx<navStack.length-1){navIdx++;go(navStack[navIdx],false)}}
function toggleSide(){const sd=document.querySelector('.side');if(innerWidth<=820)sd.classList.toggle('open');else sd.classList.toggle('collapsed')}
document.addEventListener('keydown',e=>{
 if(e.altKey&&e.key==='ArrowLeft'){e.preventDefault();navBack()}
 if(e.altKey&&e.key==='ArrowRight'){e.preventDefault();navFwd()}
 if(e.ctrlKey&&e.shiftKey&&(e.key==='O'||e.key==='o')){e.preventDefault();newChat()}
});
document.querySelectorAll('.nav button').forEach(b=>b.onclick=()=>go(b.dataset.panel));
async function api(p,o){const r=await fetch(p,o);const t=await r.text();let d;try{d=JSON.parse(t)}catch(e){d=t}if(!r.ok)throw new Error("HTTP "+r.status+" "+(typeof d==="string"?d:JSON.stringify(d)).slice(0,200));return d}
function post(p,b){return api(p,{method:'POST',headers:{'Content-Type':'application/json','X-Actor':(document.getElementById('f-actor')||{}).value||'owner'},body:JSON.stringify(b)})}
async function run(btn,label,fn){
 if(btn)btn.disabled=true;
 try{const r=await fn();show(r);toast(label+' สำเร็จ');return r}
 catch(e){show('error: '+e);toast(label+' ไม่สำเร็จ: '+e,true)}
 finally{if(btn)btn.disabled=false}
}
function setDot(id,ok){document.getElementById(id).className='dot '+(ok?'ok':'bad')}
async function refresh(btn){
 return run(btn,'Refresh status',async()=>{
  const h=await api('/api/health');
  document.getElementById('s-laravel').textContent=h.status||'down';setDot('d-laravel',h.status==='ok');
  const ops=await api('/api/v1/platform/operations');const os=ops.research_os||{};
  document.getElementById('s-os').textContent=(os.status||'down')+' '+(os.version||'');setDot('d-os',os.status==='ok');
  document.getElementById('s-provider').textContent=(ops.providers||{}).active||'-';
  const m=((ops.adapter_models||{}).data||[])[0];
  document.getElementById('s-model').textContent=m?m.id:'-';
  const pr=((ops.projects||{}).projects||[])[0];
  document.getElementById('s-project').textContent=pr?pr.display_name:'-';
  document.getElementById('s-google').textContent=os.google_workspace_connected?'connected':'not connected';
  return ops;
 });
}
function showOps(btn){return run(btn,'Operations',()=>api('/api/v1/platform/operations'))}
function controlHealth(btn){return run(btn,'Control health',()=>post('/api/v1/platform/control',{command:{action:'health'}}))}
function preset(t){document.getElementById('prompt').value=t;generate()}
let lastPrompt='',mode='instant',attachedText='';
function copyText(t,btn){navigator.clipboard.writeText(t).then(()=>toast('คัดลอกแล้ว'))}
function shareText(t){if(navigator.share)navigator.share({text:t}).catch(()=>{});else copyText(t)}
function transcript(){return [...document.querySelectorAll('#chatlog .msg')].map(m=>(m.classList.contains('me')?'เรา: ':'AI: ')+m.textContent).join('\n\n')}
function shareChat(){shareText(transcript())}
function exportChat(){const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([transcript()],{type:'text/plain'}));a.download='research-os-chat.txt';a.click();toast('ส่งออกแชทแล้ว')}
function clearChat(){document.getElementById('chatlog').innerHTML='';document.getElementById('chat-title').textContent='แชทใหม่'}
function menuAct(fn){document.getElementById('chat-menu').classList.remove('open');fn()}
document.addEventListener('click',e=>{if(!e.target.closest('.menuwrap'))document.getElementById('chat-menu').classList.remove('open')});
function toggleMode(){mode=mode==='instant'?'detail':'instant';document.getElementById('mode-pill').textContent=mode==='instant'?'Instant':'ละเอียด';toast(mode==='instant'?'โหมด Instant: ตอบสั้นตรง':'โหมดละเอียด: ตอบเต็ม')}
function onAttach(inp){const f=inp.files[0];if(!f)return;f.text().then(t=>{attachedText=t.slice(0,12000);document.getElementById('attach-name').textContent=f.name;document.getElementById('attach-chip').style.display='inline-flex';toast('แนบ '+f.name+' แล้ว จะส่งไปกับข้อความถัดไป')})}
function clearAttach(){attachedText='';document.getElementById('attach').value='';document.getElementById('attach-chip').style.display='none'}
function dictate(){const SR=window.SpeechRecognition||window.webkitSpeechRecognition;if(!SR){toast('เบราว์เซอร์นี้ไม่รองรับพูดแทนพิมพ์ ลอง Chrome หรือ Edge',true);return}
 const r=new SR();r.lang='th-TH';const b=document.getElementById('btn-mic');b.textContent='●';b.style.color='#dc2626';
 r.onresult=e=>{document.getElementById('prompt').value=e.results[0][0].transcript};
 r.onend=()=>{b.textContent='🎙';b.style.color=''};r.onerror=r.onend;r.start();toast('กำลังฟัง… พูดได้เลย')}
function addMsg(text,who){
 const wrap=document.createElement('div');wrap.className='msgwrap '+who;
 const d=document.createElement('div');d.className='msg '+who;d.textContent=text;wrap.appendChild(d);
 const meta=document.createElement('div');meta.className='msgmeta';
 if(who==='me'){
  meta.innerHTML='<span>Today</span>';
  const c=document.createElement('button');c.textContent='⧉';c.title='คัดลอก';c.onclick=()=>copyText(d.textContent);
  const sh=document.createElement('button');sh.textContent='⬆';sh.title='แชร์';sh.onclick=()=>shareText(d.textContent);
  meta.append(c,sh);
 }else{
  const like=document.createElement('button');like.textContent='👍';like.title='ชอบคำตอบนี้';
  const dis=document.createElement('button');dis.textContent='👎';dis.title='ไม่ชอบคำตอบนี้';
  like.onclick=()=>{like.classList.toggle('on');dis.classList.remove('on');toast('บันทึกว่าชอบคำตอบนี้')};
  dis.onclick=()=>{dis.classList.toggle('on');like.classList.remove('on');toast('บันทึกว่าไม่ชอบคำตอบนี้')};
  const c=document.createElement('button');c.textContent='⧉';c.title='คัดลอก';c.onclick=()=>copyText(d.textContent);
  const sh=document.createElement('button');sh.textContent='⬆';sh.title='แชร์';sh.onclick=()=>shareText(d.textContent);
  const re=document.createElement('button');re.textContent='↻';re.title='ถามซ้ำ';re.onclick=()=>{if(lastPrompt){document.getElementById('prompt').value=lastPrompt;generate()}};
  meta.append(like,dis,c,sh,re);
 }
 wrap.appendChild(meta);
 const log=document.getElementById('chatlog');log.appendChild(wrap);
 requestAnimationFrame(()=>log.scrollTop=log.scrollHeight);
 return d;
}
function renderToolCard(el,r){
 const res=((r.metadata||{}).tool_results||{})['schedule.generate']||{};
 const pv=(r.metadata||{}).preview||{};
 el.innerHTML='<div style="border:1px solid #e5e7eb;border-radius:14px;padding:12px 14px;background:#f9fafb">'
 +'<b>schedule.generate</b> '+(res.completed?'OK':'-')
 +'<div>assignments: '+(res.assignments_created??'-')+' | conflicts: '+((res.conflicts||[]).length)
 +' | uncovered: '+((res.uncovered_requirements||[]).length)+'</div>'
 +'<div>preview: '+(pv.preview_id||'-')+' ('+(pv.status||'-')+')</div>'
 +(pv.preview_id&&pv.status==='pending'?'<button id="pv-confirm" style="margin-top:8px">Confirm preview</button>':'')
 +'</div>';
 const btn=el.querySelector('#pv-confirm');
 if(btn)btn.onclick=async()=>{btn.disabled=true;try{const c=await post('/api/owner/schedule/previews/'+pv.preview_id+'/confirm',{});btn.textContent='Confirmed: '+(c.status||'ok');show(c)}catch(e){btn.disabled=false;toast('confirm failed: '+e,true)}};
}
async function generate(){
 const b=document.getElementById('btn-gen'),st=document.getElementById('gen-status');
 const input=document.getElementById('prompt');const text=input.value.trim();if(!text)return;input.value='';input.dispatchEvent(new Event('input',{bubbles:true}));input.focus();
 lastPrompt=text;
 if(document.getElementById('chat-title').textContent==='แชทใหม่')document.getElementById('chat-title').textContent=text.slice(0,32);
 const sendText=(mode==='instant'?text+'\n(ตอบสั้น ตรงประเด็น)':text+'\n(ตอบละเอียด มีขั้นตอน)')+(attachedText?'\n\n--- ไฟล์แนบ ---\n'+attachedText:'');
 clearAttach();
 addMsg(text,'me');const pending=addMsg('โมเดลกำลังคิด…','ai');pending.classList.add('pending');
 b.disabled=true;st.textContent='รอโมเดลตอบ…';const t0=Date.now();
 try{
  if(text.startsWith('/schedule')){
   const input=JSON.parse(text.slice(9).trim()||'{}');
   const r=await post('/api/v1/emulator/run',{tool:'schedule.generate',input});
   pending.classList.remove('pending');renderToolCard(pending,r);
   st.textContent='tool done '+((Date.now()-t0)/1000).toFixed(1)+'s';show(r);
  }else{
  const r=await post('/api/v1/platform/tools',{tool:'generate',input:{prompt:'\u0e15\u0e2d\u0e1a\u0e40\u0e1b\u0e47\u0e19\u0e20\u0e32\u0e29\u0e32\u0e44\u0e17\u0e22\u0e40\u0e2a\u0e21\u0e2d\n\n'+sendText}});
  pending.classList.remove('pending');pending.textContent=(r.result&&r.result.text)||JSON.stringify(r);
  st.textContent='ใช้เวลา '+((Date.now()-t0)/1000).toFixed(1)+' วิ';show(r);
  }
 }catch(e){pending.classList.remove('pending');pending.textContent='error: '+e;st.textContent='';if(!input.value)input.value=text}
 b.disabled=false;
}
document.getElementById('prompt').addEventListener('keydown',e=>{if(e.key==='Enter'&&(e.ctrlKey||e.metaKey))generate()});
function toolHint(){
 const t=document.getElementById('tool').value;
 document.getElementById('tool-input-label').textContent=t==='generate'?'ข้อความให้โมเดลตอบ':t==='echo'?'ข้อความที่จะ echo กลับ':'tool นี้ไม่ต้องใส่ค่า';
}
function callTool(btn){
 const tool=document.getElementById('tool').value;
 const v=document.getElementById('tool-input').value;
 const input=tool==='generate'?{prompt:v}:tool==='echo'?{text:v}:{};
 return run(btn,'Tool '+tool,()=>post('/api/v1/platform/tools',{tool,input}));
}
function fnIdentity(btn){return run(btn,'Identity',()=>post('/api/v1/platform/identity',{}))}
function fnAuth(btn){return run(btn,'Authorization',()=>post('/api/v1/platform/authorization',{capability:document.getElementById('f-cap').value,resource:document.getElementById('f-res').value}))}
function fnWorkflow(btn){return run(btn,'Workflow',()=>post('/api/v1/platform/workflow',{command:document.getElementById('f-wf-cmd').value,payload:{topic:document.getElementById('f-wf-topic').value}}))}
function fnMessaging(btn){return run(btn,'Messaging',()=>post('/api/v1/platform/messaging',{topic:document.getElementById('f-msg-topic').value,payload:{text:document.getElementById('f-msg-text').value}}))}
function fnEvidence(btn){return run(btn,'Evidence',()=>post('/api/v1/platform/evidence',{evidence:{kind:document.getElementById('f-ev-kind').value,text:document.getElementById('f-ev-text').value}}))}
function fnAudit(btn){return run(btn,'Audit',()=>post('/api/v1/platform/audit',{event:{action:document.getElementById('f-au-action').value}}))}
function fnVersion(btn){return run(btn,'Version check',()=>post('/api/v1/platform/version/check',{contract_version:document.getElementById('f-ver').value}))}
function newChat(){clearChat();addMsg('สวัสดีครับ พิมพ์ข้อความด้านล่างได้เลย หรือกดชิปคำสั่ง','ai');go('chat');document.getElementById('prompt').focus()}
function filterNav(q){document.querySelectorAll('.nav button,.hist').forEach(b=>b.style.display=b.textContent.toLowerCase().includes(q.toLowerCase())?'':'none')}
addMsg('สวัสดีครับ พิมพ์ข้อความด้านล่างได้เลย หรือกดชิปคำสั่ง','ai');
refresh();
</script>
<style>
/* ros-sidebar-v2 */
.ros-more{position:relative}
.ros-fly{position:absolute;left:calc(100% + 8px);top:0;background:#fff;border:1px solid #e5e7eb;border-radius:14px;box-shadow:0 12px 36px rgba(0,0,0,.14);padding:6px;min-width:240px;display:none;z-index:40}
.ros-fly.open{display:block}
.ros-fly button,.ros-pmenu button{display:block;width:100%!important;height:auto!important;text-align:left;border:0;background:transparent;padding:10px 12px;border-radius:10px;font-size:14.5px;cursor:pointer;white-space:nowrap}
.ros-fly button:hover,.ros-pmenu button:hover{background:#f3f4f6}
.ros-item{display:flex;align-items:center;gap:2px}
.ros-item .ros-title{flex:1;text-align:left;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.ros-item .ros-mini{flex:0 0 auto;width:auto!important;padding:4px 6px!important;font-size:12px;opacity:.55}
.ros-item .ros-mini:hover{opacity:1}
.ros-empty{font-size:13px;color:#9ca3af;padding:4px 12px}
.side.collapsed .ros-empty,.side.collapsed .ros-extra,.side.collapsed #ros-pinned{display:none}
.profile{position:relative;cursor:pointer}
.ros-pmenu{position:absolute;left:0;bottom:calc(100% + 8px);background:#fff;border:1px solid #e5e7eb;border-radius:14px;box-shadow:0 12px 36px rgba(0,0,0,.14);padding:6px;min-width:250px;display:none;z-index:40}
.ros-pmenu.open{display:block}
.ros-overlay{position:fixed;inset:0;background:rgba(0,0,0,.35);display:none;z-index:60;align-items:center;justify-content:center}
.ros-overlay.open{display:flex}
.ros-settings{background:#fff;border-radius:18px;width:min(760px,92vw);height:min(520px,88vh);display:flex;overflow:hidden}
.ros-setnav{width:210px;flex:0 0 210px;border-right:1px solid #e5e7eb;padding:16px 10px;overflow-y:auto}
.ros-setnav button{display:block;width:100%;text-align:left;border:0;background:transparent;padding:10px 12px;border-radius:10px;font-size:14.5px;cursor:pointer}
.ros-setnav button.active{background:#f3f4f6;font-weight:700}
.ros-setbody{flex:1;padding:22px;overflow-y:auto}
.ros-setbody h2{margin:0 0 14px;font-size:18px}
.ros-row{display:flex;justify-content:space-between;align-items:center;gap:14px;padding:12px 0;border-bottom:1px solid #f3f4f6;font-size:14.5px}
.ros-row .sub{color:#6b7280;font-size:13px}
</style>
<script>
/* ros-sidebar-v2 */
(function(){
const side=document.querySelector('.side'),nav=document.querySelector('.nav');
const more=document.createElement('div');more.className='ros-more';
more.innerHTML='<button id="ros-more-btn">••• <span class="lbl">เพิ่มเติม</span></button><div class="ros-fly" id="ros-fly">'
+'<button data-act="schedule">🕐 ตั้งเวลาไว้</button>'
+'<button data-act="data">🗄 Data / Output</button>'
+'<button data-act="insight">🔍 การหาข้อมูลเชิงลึก</button>'
+'<button data-act="custom">🎛 ปรับแต่งแถบด้านข้าง</button></div>';
nav.after(more);
const sec=document.querySelector('.sec');sec.textContent='ปักหมุด';
const hist=document.getElementById('history');hist.style.display='none';
sec.insertAdjacentHTML('afterend','<div id="ros-pinned"></div><div class="sec ros-extra">โปรเจกต์</div><button class="ros-extra" id="ros-project">📁 <span class="lbl">Research OS Project 001</span></button><div class="sec ros-extra">ล่าสุด</div><div id="ros-recent" class="ros-extra"></div>');
document.getElementById('ros-project').onclick=()=>go('dash');
const fly=document.getElementById('ros-fly');
document.getElementById('ros-more-btn').onclick=e=>{e.stopPropagation();const r=e.currentTarget.getBoundingClientRect();fly.style.left=(r.right+8)+'px';fly.style.top=r.top+'px';fly.classList.toggle('open')};
fly.onclick=e=>{const a=e.target.dataset.act;if(!a)return;fly.classList.remove('open');
 if(a==='schedule'){go('platform');toast('ตั้งเวลาผ่าน Workflow: เลือก command แล้วกด Dispatch')}
 if(a==='data')go('output');
 if(a==='insight'){showOps(null);go('output')}
 if(a==='custom'){document.querySelectorAll('.ros-extra').forEach(el=>el.style.display=el.style.display==='none'?'':'none');toast('สลับการแสดงโปรเจกต์/ล่าสุดแล้ว')}};
const KEY='ros_chats';
const load=()=>{try{return JSON.parse(localStorage.getItem(KEY))||[]}catch(e){return[]}};
const store=c=>localStorage.setItem(KEY,JSON.stringify(c.slice(0,20)));
let curId=null;
function render(){
 const chats=load();
 const item=c=>'<div class="ros-item"><button class="ros-title" data-act="open" data-id="'+c.id+'">'+c.title.replace(/</g,'&lt;')+'</button><button class="ros-mini" data-act="pin" data-id="'+c.id+'" title="ปักหมุด">📌</button><button class="ros-mini" data-act="del" data-id="'+c.id+'" title="ลบ">✕</button></div>';
 const pin=chats.filter(c=>c.pinned),rec=chats.filter(c=>!c.pinned);
 document.getElementById('ros-pinned').innerHTML=pin.length?pin.map(item).join(''):'<div class="ros-empty">ยังไม่มีแชทที่ปักหมุด</div>';
 document.getElementById('ros-recent').innerHTML=rec.length?rec.map(item).join(''):'<div class="ros-empty">ยังไม่มีประวัติแชท</div>';
}
function saveChat(){
 const msgs=[...document.querySelectorAll('#chatlog .msg')].map(m=>({who:m.classList.contains('me')?'me':'ai',text:m.textContent}));
 if(!msgs.some(m=>m.who==='me'))return;
 const title=document.getElementById('chat-title').textContent||'แชท';
 let chats=load();const old=chats.find(c=>c.id===curId);
 if(old){old.title=title;old.msgs=msgs;old.at=Date.now()}
 else{curId=Date.now();chats.unshift({id:curId,title,msgs,pinned:false,at:curId})}
 chats.sort((a,b)=>b.at-a.at);store(chats);render();
}
side.addEventListener('click',e=>{
 const b=e.target.closest('[data-act]');if(!b||!b.dataset.id)return;
 let chats=load();const c=chats.find(x=>x.id==b.dataset.id);if(!c)return;
 if(b.dataset.act==='pin'){c.pinned=!c.pinned;store(chats);render()}
 if(b.dataset.act==='del'){store(chats.filter(x=>x.id!=b.dataset.id));if(curId==b.dataset.id)curId=null;render();toast('ลบแชทแล้ว')}
 if(b.dataset.act==='open'){saveChat();clearChat();curId=c.id;c.msgs.forEach(m=>addMsg(m.text,m.who));document.getElementById('chat-title').textContent=c.title;go('chat')}
});
const _gen=generate;generate=async function(){await _gen();saveChat()};
const _new=newChat;newChat=function(){saveChat();curId=null;_new()};
const prof=document.querySelector('.profile');
const pm=document.createElement('div');pm.className='ros-pmenu';
pm.innerHTML='<button data-p="profile">👤 โปรไฟล์</button><button data-p="settings">⚙ การตั้งค่า</button><button data-p="help">❓ วิธีใช้</button><button data-p="clear">🧹 ล้างข้อมูลในเครื่อง</button>';
prof.appendChild(pm);
prof.onclick=e=>{if(e.target.closest('.ros-pmenu'))return;pm.classList.toggle('open')};
pm.onclick=e=>{const a=e.target.dataset.p;if(!a)return;pm.classList.remove('open');
 if(a==='profile'){fnIdentity(null);go('output')}
 if(a==='settings')document.getElementById('ros-overlay').classList.add('open');
 if(a==='help')toast('Ctrl+Enter ส่งข้อความ · Ctrl+Shift+O แชทใหม่ · Alt+←/→ ย้อนกลับ/ไปข้างหน้า');
 if(a==='clear'){localStorage.removeItem(KEY);curId=null;render();toast('ล้างประวัติแชทในเครื่องแล้ว')}};
document.addEventListener('click',e=>{if(!e.target.closest('.ros-more'))fly.classList.remove('open');if(!e.target.closest('.profile'))pm.classList.remove('open')});
const ov=document.createElement('div');ov.className='ros-overlay';ov.id='ros-overlay';
ov.innerHTML='<div class="ros-settings"><div class="ros-setnav"><button class="active" data-s="general">⚙ การตั้งค่าทั่วไป</button><button data-s="account">👤 บัญชี</button><button data-s="display">🎨 การแสดงผล</button><button data-s="about">ℹ เกี่ยวกับระบบ</button></div><div class="ros-setbody" id="ros-setbody"></div></div>';
document.body.appendChild(ov);
ov.onclick=e=>{if(e.target===ov)ov.classList.remove('open')};
const pages={
 general:'<h2>การตั้งค่าทั่วไป</h2><div class="ros-row"><div>โหมดตอบ<div class="sub">Instant ตอบสั้น / ละเอียด ตอบเต็มขั้นตอน</div></div><button class="ghost" onclick="toggleMode()">สลับโหมด</button></div><div class="ros-row"><div>ส่งออกแชทปัจจุบัน<div class="sub">บันทึกเป็นไฟล์ .txt</div></div><button class="ghost" onclick="exportChat()">ส่งออก</button></div>',
 account:'<h2>บัญชี</h2><div class="ros-row"><div>Actor<div class="sub">ตัวตนที่ใช้เรียก API</div></div><b>owner</b></div><div class="ros-row"><div>โปรเจกต์<div class="sub">project-001</div></div><b>Research OS Project 001</b></div><div class="ros-row"><div>โมเดล<div class="sub">local ผ่าน adapter 8788</div></div><b>'+document.getElementById('s-model').textContent+'</b></div>',
 display:'<h2>การแสดงผล</h2><div class="ros-row"><div>ขนาดตัวอักษร<div class="sub">ปรับทั้งหน้า</div></div><input type="range" min="13" max="19" value="15" style="width:160px" oninput="document.body.style.fontSize=this.value+\'px\'"></div><div class="ros-row"><div>แถบด้านข้าง<div class="sub">พับ/ขยาย</div></div><button class="ghost" onclick="toggleSide()">สลับ</button></div>',
 about:'<h2>เกี่ยวกับระบบ</h2><div class="ros-row"><div>Laravel</div><b>8010</b></div><div class="ros-row"><div>Platform shim</div><b>8795</b></div><div class="ros-row"><div>Research OS API</div><b>8787</b></div><div class="ros-row"><div>Adapter</div><b>8788</b></div><div class="ros-row"><div>Ollama</div><b>11434</b></div>'};
const body=document.getElementById('ros-setbody');body.innerHTML=pages.general;
ov.querySelectorAll('.ros-setnav button').forEach(b=>b.onclick=()=>{ov.querySelectorAll('.ros-setnav button').forEach(x=>x.classList.toggle('active',x===b));body.innerHTML=pages[b.dataset.s]});
render();
})();
</script><script>
/* ros-google-v1 */
(function(){
const G='/api/v1/google-workspace/oauth';
async function gStatus(el){
 try{const r=await fetch(G+'/status');const d=await r.json();
  el.innerHTML=d.connected?('เชื่อมแล้ว: <b>'+((d.account||{}).email||'Google account')+'</b> <button class="ghost" id="ros-g-disc">ตัดการเชื่อม</button>')
   :'ยังไม่ได้เชื่อมบัญชี <button class="act" id="ros-g-conn">เพิ่มบัญชี Google</button>';
  const c=document.getElementById('ros-g-conn'),x=document.getElementById('ros-g-disc');
  if(c)c.onclick=async()=>{c.disabled=true;c.textContent='กำลังเปิด Google…';
   try{const rr=await fetch(G+'/start',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});const dd=await rr.json();
    if(dd.authorization_url)location.href=dd.authorization_url;else throw new Error('no authorization_url')}
   catch(e){toast('เริ่มเชื่อม Google ไม่สำเร็จ: '+e,true);c.disabled=false;c.textContent='เพิ่มบัญชี Google'}};
  if(x)x.onclick=async()=>{if(!confirm('ตัดการเชื่อม Google Workspace? token ใน backend จะถูกลบ'))return;
   await fetch(G+'/disconnect',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});
   toast('ตัดการเชื่อม Google แล้ว');gStatus(el);refresh()};
 }catch(e){el.textContent='เช็กสถานะ Google ไม่ได้: '+e}
}
document.querySelectorAll('.ros-setnav button').forEach(b=>{
 if(b.dataset.s!=='account')return;
 b.addEventListener('click',()=>{
  const body=document.getElementById('ros-setbody');
  if(document.getElementById('ros-g-row'))return;
  const row=document.createElement('div');row.className='ros-row';row.id='ros-g-row';
  row.innerHTML='<div>Google Workspace<div class="sub">Gmail · Drive · Calendar · Contacts</div></div><div id="ros-g-state">กำลังเช็ก…</div>';
  body.appendChild(row);gStatus(document.getElementById('ros-g-state'));
 });
});
})();
</script><script>
async function ghLoad(btn){
 btn.disabled=true;
 try{
  const acc=await (await fetch('/api/v1/github/accounts')).json();
  const a=(acc.accounts||[])[0];
  document.getElementById('gh-account').textContent=a?('บัญชี: '+a.login):'ยังไม่ได้เชื่อมบัญชี';
  const r=await (await fetch('/api/v1/github/repositories')).json();
  const repos=r.repositories||[];
  document.getElementById('gh-list').innerHTML='<div class="sub">'+repos.length+' repositories (click name = dashboard)</div>'
   +repos.map(x=>'<div style="padding:7px 2px;border-bottom:1px solid rgba(128,128,128,.15);cursor:pointer;overflow-wrap:anywhere" onclick="ghDash(\''+x.full_name+'\')"><b>'+x.full_name+'</b> '+(x.private?' (private)':'')+' <span class="sub">'+(x.default_branch||'')+'</span></div>').join('');
  show(r);
 }catch(e){toast('โหลด GitHub ไม่สำเร็จ: '+e,true)}
 btn.disabled=false;
}
async function ghDash(repo){
 const el=document.getElementById('gh-detail');el.style.display='block';el.textContent='กำลังโหลด '+repo+' …';
 try{
  const d=await (await fetch('/api/v1/github/dashboard?repository='+encodeURIComponent(repo))).json();
  el.textContent=[d.repository,'branch: '+d.default_branch+'  |  '+d.visibility+'  |  issues: '+d.open_issues_count+'  |  forks: '+d.forks_count+'  |  watchers: '+d.watchers_count,'updated: '+d.updated_at,d.url,'','recent commits:'].concat((d.commits||[]).map(c=>'  '+c.sha+'  '+(c.date||'').slice(0,10)+'  '+c.author+'  '+c.message)).join('\n');show(d);
 }catch(e){el.textContent='error: '+e}
}
</script>
</body></html>
<style>
/* ros-fold-v1 */
.side .sec{cursor:pointer;user-select:none;display:flex;align-items:center;gap:6px}
.side .sec .ros-arrow{font-size:11px;color:#9ca3af;transition:transform .15s ease}
.side .sec.ros-folded .ros-arrow{transform:rotate(-90deg)}
.side.collapsed .sec{display:none}
</style>
<script>
/* ros-fold-v1 */
(function(){
 function targets(sec){
  const out=[];let el=sec.nextElementSibling;
  while(el && !el.classList.contains('sec')){out.push(el);el=el.nextElementSibling}
  return out;
 }
 document.querySelectorAll('.side .sec').forEach(sec=>{
  const key='ros_fold_'+sec.textContent.trim();
  const arrow=document.createElement('span');
  arrow.className='ros-arrow';arrow.textContent='\u25BE';
  sec.appendChild(arrow);
  const apply=folded=>{
   sec.classList.toggle('ros-folded',folded);
   targets(sec).forEach(el=>el.style.display=folded?'none':'');
  };
  apply(localStorage.getItem(key)==='1');
  sec.onclick=()=>{
   const folded=!sec.classList.contains('ros-folded');
   localStorage.setItem(key,folded?'1':'0');
   apply(folded);
  };
 });
})();
</script>
<style>
/* ros-side-scroll-v1 */
.side{overflow-y:auto;overflow-x:hidden}
.side>*{flex-shrink:0}
.side .profile{position:sticky;bottom:0;background:#f7f7f8;padding-top:10px;margin-top:auto;z-index:5}
.ros-collapse-btn{align-self:flex-end;width:auto!important;padding:8px 12px!important;font-size:16px}
.side.collapsed .ros-collapse-btn{align-self:center}
.ros-fly{position:fixed;z-index:60}
.ros-open-btn{display:none}
@media(max-width:820px){.ros-open-btn{display:block}}
</style>
<script>
/* ros-side-scroll-v1 */
(function(){
 const side=document.querySelector('.side');
 const btn=document.querySelector('.main button[onclick="toggleSide()"]');
 if(side && btn){
  const openBtn=btn.cloneNode(true);
  openBtn.classList.add('ros-open-btn');
  const topbar=document.querySelector('.topbar');
  if(topbar)topbar.insertBefore(openBtn,topbar.firstChild);
  btn.classList.add('ros-collapse-btn');
  side.insertBefore(btn,side.firstChild);
 }
})();

async function emuLoad(btn){const el=document.getElementById('emu-list');el.textContent='...';
 try{const r=await (await fetch('/api/v1/emulator/tools')).json();
 el.innerHTML=(r.tools||[]).map(t=>'<div class="row"><b>'+t.name+'</b><span class="sub" style="margin:0">'+(t.description||'')+'</span></div>').join('')||'none';
 }catch(e){el.textContent='error: '+e}}
async function jobsLoad(btn){const el=document.getElementById('jobs-list');el.textContent='...';
 try{const r=await (await fetch('/api/v1/jobs')).json();const jobs=r.jobs||[];
 el.innerHTML=jobs.length?jobs.map(j=>'<div class="row"><b>'+(j.job_id||j.id||'')+'</b><span class="sub" style="margin:0">'+(j.status||'')+' '+(j.kind||j.type||'')+'</span></div>').join(''):'<span class="sub">count: '+(r.count??0)+'</span>';
 show(r);
 }catch(e){el.textContent='error: '+e}}

async function sysLoad(btn){const el=document.getElementById('sys-list');el.textContent='...';
 try{
 const [pr,pv,mt,cn]=await Promise.all(['/api/v1/projects','/api/v1/providers','/api/v1/observability/metrics','/api/v1/ai/connections'].map(u=>fetch(u).then(r=>r.json())));
 let h='<h3>Projects ('+(pr.configured_count??0)+')</h3>';
 h+=(pr.projects||[]).map(x=>'<div class="row"><b>'+x.display_name+'</b><span class="sub" style="margin:0">'+x.project_id+' v'+x.version+' | '+(x.capabilities||[]).join(', ')+'</span></div>').join('');
 h+='<h3>Providers (active: '+pv.active+')</h3>';
 h+=(pv.providers||[]).map(x=>'<div class="row"><b>'+x+'</b></div>').join('');
 h+='<h3>AI connections</h3>';
 h+=(cn.providers||[]).map(x=>'<div class="row"><b>'+x.label+'</b><span class="sub" style="margin:0">'+x.state+'</span></div>').join('');
 const m=mt.metrics||{};
 h+='<h3>Metrics</h3><div class="row"><b>uptime</b><span class="sub" style="margin:0">'+Math.round(mt.uptime_seconds||0)+'s</span></div>';
 h+='<div class="row"><b>requests</b><span class="sub" style="margin:0">'+(m.requests_total??0)+' | avg '+Math.round((m.duration_ms||{}).average||0)+'ms | max '+Math.round((m.duration_ms||{}).max||0)+'ms</span></div>';
 h+='<div class="row"><b>status</b><span class="sub" style="margin:0">'+Object.entries(m.responses_by_status||{}).map(([k,v])=>k+':'+v).join(' ')+'</span></div>';
 el.innerHTML=h;
 }catch(e){el.textContent='error: '+e}}

async function memSearch(btn){const el=document.getElementById('know-list');const q=document.getElementById('mem-q').value.trim()||'research';el.textContent='...';
 try{const r=await (await fetch('/api/v1/memory/search?limit=10&q='+encodeURIComponent(q))).json();
 el.innerHTML='<h3>Memory hits: '+(r.count??0)+'</h3>'+(r.hits||[]).map(x=>'<div class="row"><b>'+x.title+'</b><span class="sub" style="margin:0">'+x.artifact_id+' | score '+x.score+' | '+x.status+'</span></div>').join('');
 }catch(e){el.textContent='error: '+e}}
async function knowLoad(btn){const el=document.getElementById('know-list');el.textContent='...';
 try{const [a,g]=await Promise.all(['/api/v1/knowledge/artifacts','/api/v1/knowledge/graph'].map(u=>fetch(u).then(r=>r.json())));
 el.innerHTML='<h3>Artifacts: '+(a.artifacts||[]).length+' | Graph nodes: '+(g.nodes||[]).length+' edges: '+(g.edges||[]).length+'</h3>'
 +(a.artifacts||[]).map(x=>'<div class="row"><b>'+x.title+'</b><span class="sub" style="margin:0">'+x.artifact_id+' | '+x.status+'</span></div>').join('');
 }catch(e){el.textContent='error: '+e}}

async function ctlLoad(btn){const el=document.getElementById('ctl-list');el.textContent='...';
 try{
 const [pk,au,gw]=await Promise.all(['/api/v1/control-center/packages','/api/v1/control-center/audits','/api/v1/google-workspace/dashboard'].map(u=>fetch(u).then(r=>r.json())));
 let h='<h3>Packages: '+(pk.count??0)+' ('+(pk.status||'')+')</h3>';
 h+=(pk.packages||[]).map(x=>'<div class="row"><b>'+x.name+'</b><span class="sub" style="margin:0">'+x.function_status+' | '+x.page_status+' | risk '+x.risk+'</span></div>').join('');
 h+='<h3>Audits: '+(au.count??0)+'</h3>';
 h+=(au.audits||[]).map(x=>'<div class="row"><b>'+x.audit_id+'</b><span class="sub" style="margin:0">'+x.status+' | '+x.source+'</span></div>').join('');
 h+='<h3>Google Workspace: '+(gw.connected_count??0)+'/'+(gw.total_count??0)+' connected</h3>';
 h+=(gw.services||[]).map(x=>'<div class="row"><b>'+x.service+'</b><span class="sub" style="margin:0">'+x.state+'</span></div>').join('');
 el.innerHTML=h;
 }catch(e){el.textContent='error: '+e}}

async function copChat(btn){const el=document.getElementById('cop-list');const q=document.getElementById('cop-q').value.trim();if(!q)return;el.textContent='...';
 try{const r=await (await fetch('/api/v1/copilot/chat',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({message:q})})).json();
 el.textContent=(r.reply||r.text||JSON.stringify(r,null,2));
 }catch(e){el.textContent='error: '+e}}

async function launchRun(btn){const el=document.getElementById('launch-list');const q=document.getElementById('launch-q').value.trim();if(!q)return;el.textContent='...';
 try{const t=await (await fetch('/api/v1/launch-desk/run',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:q})})).text();
 let plan=null;for(const line of t.split('\n')){if(line.startsWith('data:')){try{const j=JSON.parse(line.slice(5));if(j.plan)plan=j.plan}catch(e){}}}
 if(!plan){el.textContent=t.slice(0,2000);return}
 el.innerHTML='<h3>Readiness: '+plan.readiness_score+'/100</h3>'
 +(plan.readiness||[]).map(x=>'<div class="row"><b>'+x.area+'</b><span class="sub" style="margin:0">'+x.score+' | '+x.status+' | '+x.next_action+'</span></div>').join('')
 +'<h3>Owner checklist</h3>'+(plan.owner_checklist||[]).map(x=>'<div class="row"><span>'+x+'</span></div>').join('')
 +'<h3>Launch copy</h3><p>'+(plan.launch_copy||'')+'</p>';
 }catch(e){el.textContent='error: '+e}}

async function convLoad(btn){const el=document.getElementById('conv-list');el.textContent='...';
 try{const r=await (await fetch('/api/v1/conversations/cloud')).json();
 el.innerHTML='<h3>Sessions: '+(r.count??0)+'</h3>'+(r.sessions||[]).map(x=>'<div class="row"><b>'+(x.title||x.session_id||x.id||'')+'</b><span class="sub" style="margin:0">'+(x.updated_at||x.created_at||'')+'</span></div>').join('');
 }catch(e){el.textContent='error: '+e}}

async function plugLoad(btn){const el=document.getElementById('plug-list');el.textContent='...';
 try{const [gw,cn]=await Promise.all(['/api/v1/google-workspace/dashboard','/api/v1/ai/connections'].map(u=>fetch(u).then(r=>r.json())));
 let h='<h3>Google Workspace: '+(gw.connected_count??0)+'/'+(gw.total_count??0)+' connected</h3>';
 h+=(gw.services||[]).map(x=>'<div class="row"><label><input type="checkbox" data-service="'+x.service+'"'+(x.enabled?' checked':'')+'> <b>'+x.service+'</b></label><span class="sub" style="margin:0">'+x.state+'</span></div>').join('');
 h+='<h3>AI connections</h3>'+(cn.providers||[]).map(x=>'<div class="row"><b>'+x.label+'</b><span class="sub" style="margin:0">'+x.state+'</span></div>').join('');
 el.innerHTML=h;
 }catch(e){el.textContent='error: '+e}}
async function plugSave(btn){const el=document.getElementById('plug-list');
 const enabled=[...el.querySelectorAll('input[data-service]:checked')].map(i=>i.dataset.service);
 try{const r=await (await fetch('/api/v1/google-workspace/services',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({enabled_services:enabled})})).json();
 show(r);plugLoad(btn);
 }catch(e){el.textContent='error: '+e}}

async function labRun(btn,mode){const el=document.getElementById('lab-list');const q=document.getElementById('lab-q').value.trim();el.textContent='...';
 const post=(u,b)=>fetch(u,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b)}).then(r=>r.text());
 try{let t='';
 if(mode==='generate')t=await post('/api/v1/ai/generate',{prompt:q,mode:'standard'});
 else if(mode==='answer')t=await post('/api/v1/ai/answer-with-memory',{question:q});
 else if(mode==='commit')t=await post('/api/v1/memory/commit',{conversation:q,confirm:true});
 else if(mode==='analyze')t=await post('/api/v1/conversations/analyze',{conversation:q});
 else if(mode==='checkpoints')t=await (await fetch('/api/v1/platform/work-checkpoints')).text();
 else if(mode==='health')t=await (await fetch('/api/owner/health')).text();
 try{const j=JSON.parse(t);el.textContent=j.text||j.answer||JSON.stringify(j,null,2)}catch(e){el.textContent=t.slice(0,3000)}
 }catch(e){el.textContent='error: '+e}}

async function accLoad(btn){const el=document.getElementById('acc-list');el.textContent='...';
 try{const [st,pr]=await Promise.all(['/api/v1/auth/status','/api/v1/auth/providers'].map(u=>fetch(u).then(r=>r.json())));
 el.innerHTML='<h3>'+(st.connected?'Connected':'Not connected')+'</h3>'
 +'<div class="row"><b>'+(st.account?.email||st.email||'')+'</b><span class="sub" style="margin:0">'+(st.account?.role||st.role||'')+'</span></div>'
 +'<h3>Providers</h3>'+(pr.providers||[]).map(x=>'<div class="row"><b>'+x.name+'</b><span class="sub" style="margin:0">'+(x.available?'available':'not configured')+'</span></div>').join('');
 }catch(e){el.textContent='error: '+e}}
async function accPair(btn){const el=document.getElementById('acc-list');el.textContent='...';
 try{const r=await (await fetch('/api/v1/auth/pairing/start',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'})).json();
 el.innerHTML='<h3>Pairing link</h3><p>'+(r.pairing_url||JSON.stringify(r))+'</p><p class="sub">Open on the other device to approve. pairing_id: '+(r.pairing_id||'')+'</p>';
 }catch(e){el.textContent='error: '+e}}
async function accSignout(btn){if(!confirm('Sign out?'))return;const el=document.getElementById('acc-list');
 try{const r=await (await fetch('/api/v1/auth/google/signout',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'})).json();
 el.textContent=JSON.stringify(r,null,2);
 }catch(e){el.textContent='error: '+e}}
</script>
<style>/* ros-scroll-fix-v1 */
.main{min-height:0!important;overflow:hidden!important}
.wrap{min-height:0!important;overflow:hidden!important}
.panel.active{overflow-y:auto!important;max-height:100%!important}
#gh-detail{max-height:45vh!important;overflow:auto!important}
pre{max-height:60vh}
</style>
<style>/* ros-scroll-fix-v2 */
#gh-detail{overflow:visible!important;max-height:none!important}
</style>
<style>/* ros-scroll-fix-v3 */
.panel.active{overflow-y:scroll!important}
#gh-detail{height:190px!important;max-height:190px!important;overflow-y:scroll!important;overflow-x:hidden!important}
.panel.active::-webkit-scrollbar,#gh-detail::-webkit-scrollbar{width:12px}
.panel.active::-webkit-scrollbar-thumb{background:#c4c9d1;border-radius:8px}
#gh-detail::-webkit-scrollbar-thumb{background:#475569;border-radius:8px}
.panel.active::-webkit-scrollbar-track{background:#f1f3f5}
#gh-detail::-webkit-scrollbar-track{background:#0b1120}
</style>

const API_BASE_URL=(window.RESEARCH_OS_API_BASE_URL||(['127.0.0.1','localhost'].includes(location.hostname)||location.hostname.startsWith('100.')?location.origin:'https://research-os-api-phakphoum-v0wf.onrender.com')).replace(/\/$/,'');
const state={sessionId:null,sending:false,messages:[],deepMode:true,account:null,chatWide:false,chatSessions:[]};
let agentNextCursor=null;
let agentPermissionGrants=new Map();
let historyNextCursor=null;
let knowledgeNextCursor=null;
const stages=['define','plan','gather','verify','synthesize','remember'];
const $=id=>document.getElementById(id);
function appendMessageNode(message){
  const node=document.createElement('div');
  node.className=`message ${message.role||'assistant'}`;
  node.textContent=message.content||'';
  $('messages').appendChild(node);
  if(message.meta){
    const meta=document.createElement('small');
    meta.className='chat-response-meta';
    meta.textContent=[message.meta.route,message.meta.provider,message.meta.model].filter(Boolean).join(' ยท ');
    if(meta.textContent)node.appendChild(meta);
  }
  return node;
}
function chatStorageKey(){
  const account=state.account||{};
  const identity=String(account.user_id||account.email||'').trim().toLowerCase();
  return identity?'research-os-chat-history:'+encodeURIComponent(identity):null;
}
function renderChatHistoryOptions(){
  const select=$('chatHistory');
  if(!select)return;
  select.textContent='';
  const placeholder=document.createElement('option');
  placeholder.value='';
  placeholder.textContent='History on this device';
  select.appendChild(placeholder);
  state.chatSessions.forEach(session=>{
    const option=document.createElement('option');
    option.value=session.id;
    option.textContent=session.title||'New conversation';
    select.appendChild(option);
  });
  select.value=state.sessionId||'';
}
function persistChatHistory(){
  const key=chatStorageKey();
  if(!key||!state.sessionId)return;
  const firstUser=state.messages.find(message=>message.role==='user');
  const title=(firstUser?.content||'New conversation').replace(/\s+/g,' ').slice(0,72);
  const session={id:state.sessionId,title,updated_at:Date.now(),messages:state.messages.slice(-100)};
  state.chatSessions=state.chatSessions.filter(item=>item.id!==session.id);
  state.chatSessions.unshift(session);
  state.chatSessions.sort((a,b)=>Number(b.updated_at||0)-Number(a.updated_at||0));
  state.chatSessions=state.chatSessions.slice(0,50);
  try{
    localStorage.setItem(key,JSON.stringify(state.chatSessions));
    $('chatHistoryStatus').textContent='Saved locally on this device';
  }catch(error){
    $('chatHistoryStatus').textContent='Local save unavailable';
  }
  renderChatHistoryOptions();
}
function renderChatSession(session){
  state.sessionId=session.id;
  state.messages=Array.isArray(session.messages)?session.messages.slice(-100):[];
  $('messages').textContent='';
  if(state.messages.length){
    state.messages.forEach(appendMessageNode);
    const last=$('messages').lastElementChild;
    last?.scrollIntoView({block:'end'});
  }else{
    $('messages').innerHTML='<div class="empty-state"><div class="empty-icon">โฆ</div><b>Your research workspace is ready.</b><span>Start a new investigation when you are ready.</span></div>';
  }
  $('researchTitle').textContent=session.title||'เน€เธฃเธดเนเธกเธ•เนเธเธเธฒเธฃเธงเธดเธเธฑเธข';
  $('researchState').textContent='HISTORY';
  $('chatHistoryStatus').textContent='Local history ยท '+new Date(Number(session.updated_at||Date.now())).toLocaleString();
  renderChatHistoryOptions();
}
function clearChatStateForSignedOut(statusText='Sign in to view local conversation history.'){
  state.chatSessions=[];
  state.messages=[];
  state.sessionId=null;
  $('messages').textContent='';
  $('researchTitle').textContent='เน€เธฃเธดเนเธกเธ•เนเธเธเธฒเธฃเธงเธดเธเธฑเธข';
  $('researchState').textContent='READY';
  $('chatHistoryStatus').textContent=statusText;
  renderChatHistoryOptions();
}
function restoreLocalChatHistory(){
  const key=chatStorageKey();
  state.chatSessions=[];
  state.messages=[];
  state.sessionId=null;
  $('messages').textContent='';
  $('researchTitle').textContent='เน€เธฃเธดเนเธกเธ•เนเธเธเธฒเธฃเธงเธดเธเธฑเธข';
  $('researchState').textContent='READY';
  if(!key){
    $('chatHistoryStatus').textContent='Sign in to view local conversation history.';
    renderChatHistoryOptions();
    return;
  }
  try{
    const raw=localStorage.getItem(key);
    const sessions=raw?JSON.parse(raw):[];
    state.chatSessions=Array.isArray(sessions)?sessions.filter(item=>item&&typeof item.id==='string'&&Array.isArray(item.messages)).slice(0,50):[];
    state.chatSessions.sort((a,b)=>Number(b.updated_at||0)-Number(a.updated_at||0));
    if(state.chatSessions.length)renderChatSession(state.chatSessions[0]);
    else{
      state.sessionId=crypto.randomUUID();
      state.messages=[];
      $('messages').innerHTML='<div class="empty-state"><div class="empty-icon">โฆ</div><b>Your research workspace is ready.</b><span>Start a new investigation when you are ready.</span></div>';
      $('researchTitle').textContent='Ready for your investigation';
      renderChatHistoryOptions();
      $('chatHistoryStatus').textContent='Local history ready ยท this device only';
    }
  }catch(error){
    clearChatStateForSignedOut('Could not read local history');
  }
}
function startNewChatSession(){
  if(state.sending)return;
  state.sessionId=crypto.randomUUID();
  state.messages=[];
  $('messages').innerHTML='<div class="empty-state"><div class="empty-icon">โฆ</div><b>Your research workspace is ready.</b><span>Research output, claims, and verification notes will appear here.</span></div>';
  $('researchTitle').textContent='Ready for your investigation';
  $('researchState').textContent='IDLE';
  $('prompt').value='';
  setStage('define');
  persistChatHistory();
}
function addMessage(role,text,meta=null){
  const message={role,content:text,...(meta?{meta}: {})};
  const node=appendMessageNode(message);
  node.scrollIntoView({behavior:'smooth',block:'end'});
  state.messages.push(message);
  persistChatHistory();
  return node;
}
function setStage(stage){const index=stages.indexOf(stage);document.querySelectorAll('.flow-item[data-stage]').forEach((node,i)=>{node.classList.toggle('active',i===index);node.classList.toggle('complete',i<index);const icon=node.querySelector('i');if(icon)icon.textContent=i<index?'โ“':i===index?'โ—':'โ—';});}
async function request(path,options={},timeoutMs=65000){const controller=new AbortController();const timer=setTimeout(()=>controller.abort(),timeoutMs);try{const response=await fetch(`${API_BASE_URL}${path}`,{headers:{'Content-Type':'application/json'},credentials:'include',signal:controller.signal,...options});let data;try{data=await response.json()}catch(_){throw new Error(`API returned invalid JSON (HTTP ${response.status})`)}if(!response.ok)throw new Error(data.detail||data.error||`HTTP ${response.status}`);return data}catch(error){if(error.name==='AbortError')throw new Error('Research request timed out after 65 seconds');throw error}finally{clearTimeout(timer)}}
function setChatWide(enabled){
  state.chatWide=Boolean(enabled);
  document.body.classList.toggle('chat-wide-mode',state.chatWide);
  const button=$('chatLayoutToggle');
  if(button){
    button.setAttribute('aria-pressed',String(state.chatWide));
    button.textContent=state.chatWide?'โ เธเธฅเธฑเธเธซเธเนเธฒเธเธเธ•เธด':'โ— เนเธเธ—เธเธงเนเธฒเธ';
    button.setAttribute('aria-label',state.chatWide?'Switch to normal chat':'Switch to wide chat');
  }
  try{localStorage.setItem('research-os-chat-layout',state.chatWide?'wide':'normal')}catch(_){}
}
function restoreChatLayout(){
  let wide=false;
  try{wide=localStorage.getItem('research-os-chat-layout')==='wide'}catch(_){}
  setChatWide(wide);
}
function setRunning(value){state.sending=value;const button=$('runButton');button.disabled=value;button.innerHTML=value?'เธเธณเธฅเธฑเธเธเนเธเธเธงเนเธฒโ€ฆ <b>โ—</b>':'Send <b>โ‘</b>';$('prompt').disabled=value;if(value)$('researchState').textContent='RUNNING'}
function roleRank(role){return ({USER:10,PRO:20,OWNER:30})[String(role||'USER').toUpperCase()]||0}
function renderAccount(){const account=state.account||{};const role=String(account.role||'USER').toUpperCase();const email=account.email||'Not signed in';$('accountEmail').textContent=email;$('accountRole').textContent=role;$('accountRole').className=`role-badge role-${role.toLowerCase()}`;$('authButton').textContent=account.email?'Sign out':'Sign in';$('ownerTools').hidden=role!=='OWNER';document.querySelectorAll('[data-min-role]').forEach(node=>{node.hidden=roleRank(role)<roleRank(node.dataset.minRole)});document.querySelectorAll('[data-admin-only]').forEach(node=>{node.hidden=role!=='OWNER'});if(role!=='OWNER'&&!$('adminView').hidden)setPlatformView('home');}
async function refreshAuth(){try{const result=await request('/v1/auth/google/status');state.account=result.account&&result.connected?result.account:null;renderAccount();if(state.account)restoreLocalChatHistory();else clearChatStateForSignedOut();await refreshControlCenter();return result}catch(error){state.account=null;clearChatStateForSignedOut();renderAccount();showControlCenterSignIn();throw error}}
function providerLabel(provider){return provider==='google'?'Google':provider==='microsoft'?'Microsoft':'GitHub'}
async function showLoginOptions(){const panel=$('loginOptions');if(!panel.hidden){panel.hidden=true;return}panel.hidden=false;panel.textContent='Loading login providersโ€ฆ';try{const result=await request('/v1/auth/providers');panel.innerHTML='';for(const provider of result.providers||[]){const button=document.createElement('button');button.type='button';button.className='tool-chip';button.textContent=`Continue with ${providerLabel(provider.id)}${provider.available?'':' (not configured)'}`;button.disabled=!provider.available;button.addEventListener('click',()=>handleProviderLogin(provider.id));panel.appendChild(button)}}catch(error){panel.textContent=`Login providers unavailable: ${error.message}`}}
async function handleProviderLogin(provider){if(state.sending)return;try{const result=await request('/v1/auth/providers/login',{method:'POST',body:JSON.stringify({provider})});if(!result.authorization_url)throw new Error('Authorization URL was not returned');window.location.assign(result.authorization_url)}catch(error){addMessage('system',`${providerLabel(provider)} sign-in unavailable: ${error.message}`)}}
async function handleAuth(){if(state.sending)return;if(state.account&&state.account.email){try{await request('/v1/auth/google/signout',{method:'POST'});state.account=null;clearChatStateForSignedOut();renderAccount();setPlatformView('home');showControlCenterSignIn();addMessage('system','Signed out successfully.')}catch(error){addMessage('system',`Sign out failed: ${error.message}`)}return}await showLoginOptions()}
async function startResearch(prompt){if(state.sending||!prompt)return;if(!state.sessionId)state.sessionId=crypto.randomUUID();if(state.messages.length===0)$('researchTitle').textContent=prompt.length>72?`${prompt.slice(0,72)}โ€ฆ`:prompt;addMessage('user',prompt);setRunning(true);setStage('define');const pending=addMessage('assistant','DEFINE โ€” locking the research question, scope, and goalโ€ฆ');try{const health=await request('/health');$('health').textContent=health.version||'ONLINE';await new Promise(r=>setTimeout(r,180));setStage('plan');pending.textContent='PLAN โ€” coordinating the investigation through Unified Masterโ€ฆ';await new Promise(r=>setTimeout(r,180));setStage('gather');pending.textContent=state.deepMode?'GATHER โ€” running the deep research path through the existing API contractโ€ฆ':'GATHER โ€” requesting research output through the existing API contractโ€ฆ';const result=await request('/v1/ai/generate',{method:'POST',body:JSON.stringify({prompt,session_id:state.sessionId,mode:state.deepMode?'deep':'standard'})});setStage('verify');pending.textContent='VERIFY โ€” validating the returned response and checking the research contractโ€ฆ';await new Promise(r=>setTimeout(r,180));setStage('synthesize');pending.textContent='SYNTHESIZE โ€” preparing the answer and unresolved questionsโ€ฆ';await new Promise(r=>setTimeout(r,180));const answer=(result.text||result.answer||'Research completed without a text response.').toString().trim();pending.remove();state.messages.pop();persistChatHistory();addMessage('assistant',answer||'Research completed without a text response.',{route:result.route,provider:result.provider,model:result.model});setStage('remember');$('researchState').textContent='COMPLETE'}catch(error){pending.remove();state.messages.pop();addMessage('assistant',`Research could not start: ${error.message}`);$('researchState').textContent='ERROR'}finally{setRunning(false)}}
$('researchForm').addEventListener('submit',event=>{event.preventDefault();startResearch($('prompt').value.trim())});
$('newResearch').addEventListener('click',()=>{setPlatformView('chat');startNewChatSession();window.scrollTo({top:0,behavior:'smooth'})});
$('newChatSession').addEventListener('click',startNewChatSession);
$('chatHistory').addEventListener('change',event=>{
  const session=state.chatSessions.find(item=>item.id===event.target.value);
  if(session&&!state.sending)renderChatSession(session);
});
$('startWork').addEventListener('click',()=>{$('prompt').focus();$('prompt').scrollIntoView({behavior:'smooth',block:'center'})});
$('deepMode').addEventListener('click',event=>{state.deepMode=!state.deepMode;const on=event.currentTarget.querySelector('span');on.textContent=state.deepMode?'ON':'OFF';event.currentTarget.classList.toggle('enabled',state.deepMode);event.currentTarget.setAttribute('aria-pressed',String(state.deepMode))});
$('authButton').addEventListener('click',handleAuth);
$('loginOptionsButton').addEventListener('click',showLoginOptions);
refreshAuth().catch(()=>{});


function showControlCenterSignIn(message){
  $('homeStatus').textContent=message||'เธฅเธเธเธทเนเธญเน€เธเนเธฒเนเธเนเน€เธเธทเนเธญเธ”เธนเธเธฒเธ เธญเธธเธเธเธฃเธ“เน เนเธฅเธฐเธซเธฅเธฑเธเธเธฒเธเธเธญเธเธเธธเธ“';
  $('homeAgentCount').textContent='โ€”';$('homeAgentDetail').textContent='Sign in required';
  $('homeJobCount').textContent='โ€”';$('homeJobDetail').textContent='Sign in required';
  $('homeJobs').textContent='Sign in to view your jobs.';
  $('homeAgents').textContent='Sign in to view registered devices.';
  $('homeEvidence').textContent='Sign in to view evidence.';
  $('homeJobSummary').textContent='Not signed in';$('homeAgentSummary').textContent='Not signed in';
}
function homeItem(container,title,meta,status){
  const item=document.createElement('div');item.className='home-list-item';
  const copy=document.createElement('div');copy.className='home-list-copy';
  const heading=document.createElement('strong');heading.textContent=title||'Untitled';
  const detail=document.createElement('small');detail.textContent=meta||'';
  copy.append(heading,detail);item.appendChild(copy);
  if(status){const badge=document.createElement('span');badge.className='home-status-tag status-'+String(status).toLowerCase().replace(/[^a-z0-9_-]/g,'');badge.textContent=status;item.appendChild(badge)}
  container.appendChild(item);
}
function formatHomeTime(value){
  const date=value?new Date(value):null;
  return date&&!Number.isNaN(date.getTime())?date.toLocaleString():'Time unavailable';
}
async function refreshControlCenter(){
  if(!$('homeView')||$('homeView').hidden)return;
  if(!state.account||!state.account.email){showControlCenterSignIn();return}
  $('homeStatus').textContent='เธเธณเธฅเธฑเธเนเธซเธฅเธ”เธเนเธญเธกเธนเธฅเธเธฃเธดเธเธเธฒเธ Research OS APIโ€ฆ';
  $('refreshControlCenter').disabled=true;
  try{
    const health=await request('/health');
    updateConnection(true,health.version);
    $('homeApiStatus').textContent='Online';
    $('homeApiDetail').textContent=health.version||'Research OS API reachable';
    const results=await Promise.all([
      request('/api/v1/jobs?limit=20'),
      request('/api/v1/agents')
    ]);
    const jobs=Array.isArray(results[0].jobs)?results[0].jobs:[];
    const agents=Array.isArray(results[1].agents)?results[1].agents:[];
    const counts=jobs.reduce((acc,job)=>{const key=String(job.status||'UNKNOWN');acc[key]=(acc[key]||0)+1;return acc},{});
    const running=(counts.RUNNING||0)+(counts.ASSIGNED||0)+(counts.CHECKPOINTING||0);
    const waiting=(counts.WAITING_FOR_LOCAL_AGENT||0)+(counts.QUEUED||0)+(counts.RETRY_WAIT||0);
    const connected=agents.filter(agent=>{
      if(agent.lifecycle_state!=='ACTIVE')return false;
      const stamp=Date.parse(agent.last_heartbeat_at||agent.registered_at||'');
      return Number.isFinite(stamp)&&Date.now()-stamp<120000;
    });
    const stale=agents.filter(agent=>agent.lifecycle_state==='ACTIVE'&&!connected.includes(agent));
    $('homeAgentCount').textContent=String(connected.length);
    $('homeAgentDetail').textContent=agents.length+' registered ยท '+stale.length+' without recent heartbeat ยท '+agents.filter(a=>a.lifecycle_state==='REVOKED').length+' revoked';
    $('homeJobCount').textContent=String(jobs.length);
    $('homeJobDetail').textContent=running+' active ยท '+waiting+' queued/waiting ยท '+(counts.COMPLETED||0)+' completed';
    $('homeJobSummary').textContent=running+' active ยท '+waiting+' waiting';
    $('homeAgentSummary').textContent=connected.length+' connected ยท '+stale.length+' stale';
    $('homeJobs').textContent='';
    if(!jobs.length)$('homeJobs').textContent='เธขเธฑเธเนเธกเนเธกเธตเธเธฒเธเนเธเธเธฑเธเธเธตเธเธตเน';
    jobs.slice(0,8).forEach(job=>homeItem($('homeJobs'),job.task_type||job.job_id,job.job_id+' ยท '+formatHomeTime(job.updated_at||job.created_at),job.status));
    $('homeAgents').textContent='';
    if(!agents.length)$('homeAgents').textContent='เธขเธฑเธเนเธกเนเธกเธต Local Agent เธ—เธตเนเธฅเธเธ—เธฐเน€เธเธตเธขเธ';
    agents.slice(0,8).forEach(agent=>{
      const stamp=Date.parse(agent.last_heartbeat_at||agent.registered_at||'');
      const label=agent.lifecycle_state==='REVOKED'?'REVOKED':agent.lifecycle_state==='ACTIVE'&&Number.isFinite(stamp)&&Date.now()-stamp<120000?'CONNECTED':'NO RECENT HEARTBEAT';
      homeItem($('homeAgents'),agent.device_id||agent.agent_id,(agent.os_name||'Unknown OS')+' ยท '+formatHomeTime(agent.last_heartbeat_at),label);
    });
    $('homeEvidence').textContent='';
    const evidenceResults=await Promise.allSettled(jobs.slice(0,5).map(job=>request('/api/v1/jobs/'+encodeURIComponent(job.job_id)+'/evidence')));
    const evidence=evidenceResults.flatMap(result=>result.status==='fulfilled'?(result.value.evidence||[]):[]).sort((a,b)=>Date.parse(b.occurred_at)-Date.parse(a.occurred_at)).slice(0,8);
    if(!evidence.length)$('homeEvidence').textContent='เธขเธฑเธเนเธกเนเธกเธต evidence เธ—เธตเนเธเธฑเธเธ—เธถเธเนเธงเน';
    evidence.forEach(item=>homeItem($('homeEvidence'),item.event_type,item.job_id+' ยท '+formatHomeTime(item.occurred_at),item.result));
    $('homeStatus').textContent='เธเนเธญเธกเธนเธฅเนเธซเธฅเธ”เธเธฒเธ API เธเธฃเธดเธเนเธฅเนเธง ยท เธ•เธฑเธงเน€เธฅเธเนเธชเธ”เธเน€เธเธเธฒเธฐเธเธฒเธเนเธฅเธฐเธญเธธเธเธเธฃเธ“เนเธ—เธตเน API เธชเนเธเธเธฅเธฑเธ';
    $('homeStorageSetupLink').hidden=true;
    $('homeLastUpdated').textContent='Updated '+new Date().toLocaleTimeString();
    $('homeCloudStatus').textContent='Not deployed';
    $('homeCloudDetail').textContent='Cloud worker เธขเธฑเธเนเธกเนเน€เธเธดเธ”เนเธเนเธเธฒเธ ยท เธเธฒเธ CLOUD/AUTO เธเธฐเธเธเธญเธขเธนเนเนเธเธเธดเธง';
  }catch(error){
    const message=String(error.message||error);
    if(message.includes('authentication_required')||message.includes('401')){
      showControlCenterSignIn('Session เนเธกเนเธเธฃเนเธญเธกเนเธเนเธเธฒเธ เธเธฃเธธเธ“เธฒ Sign in เนเธซเธกเนเน€เธเธทเนเธญเนเธซเธฅเธ”เธเนเธญเธกเธนเธฅ');
    }else if(message.includes('cloud_local_storage_not_configured')||message.includes('503')){
      $('homeStatus').textContent='API เธขเธฑเธเธญเธญเธเนเธฅเธเน เนเธ•เน Cloud + Local storage เธขเธฑเธเนเธกเนเธเธฃเนเธญเธก: เธ•เนเธญเธเธ•เธฑเนเธเธเนเธฒ PostgreSQL เธเนเธญเธ เธเธถเธเธเธฐเนเธซเธฅเธ”เธเธฒเธเนเธฅเธฐเธญเธธเธเธเธฃเธ“เนเนเธ”เน';
      $('homeStorageSetupLink').hidden=false;
      $('homeJobs').textContent='Storage not configured โ€” no demo data is shown.';
      $('homeAgents').textContent='Storage not configured โ€” no demo data is shown.';
      $('homeEvidence').textContent='Storage not configured โ€” no demo data is shown.';
      $('homeJobCount').textContent='Unavailable';$('homeAgentCount').textContent='Unavailable';
      $('homeJobDetail').textContent='Waiting for PostgreSQL configuration';
      $('homeAgentDetail').textContent='Waiting for PostgreSQL configuration';
    }else{
      $('homeStatus').textContent='เนเธซเธฅเธ”เธเนเธญเธกเธนเธฅเนเธกเนเธชเธณเน€เธฃเนเธ: '+message;
    }
  }finally{$('refreshControlCenter').disabled=false}
}

function adminItem(container,title,meta){
  const item=document.createElement('div');item.className='admin-list-item';
  const heading=document.createElement('strong');heading.textContent=title||'Unnamed resource';
  const detail=document.createElement('small');detail.textContent=meta||'';
  item.append(heading,detail);container.appendChild(item);return item;
}
const adminCreateFields={
  organizations:[['organization_id','Organization ID'],['name','Name']],
  projects:[['project_id','Project ID'],['organization_id','Organization ID'],['name','Name']],
  applications:[['application_id','Application ID'],['project_id','Project ID'],['name','Name']],
  apis:[['api_id','API ID'],['project_id','Project ID'],['name','Name']]
};
function renderAdminCreateFields(){
  const type=$('adminResourceType').value;
  $('adminCreateFields').textContent='';
  (adminCreateFields[type]||[]).forEach(([name,label])=>{
    const field=document.createElement('label');
    field.className='admin-create-field';
    field.textContent=label;
    const input=document.createElement('input');
    input.name=name;
    input.required=true;
    input.maxLength=160;
    input.autocomplete='off';
    input.placeholder=label;
    field.appendChild(input);
    $('adminCreateFields').appendChild(field);
  });
}
async function createAdminResource(event){
  event.preventDefault();
  if(String(state.account?.role||'').toUpperCase()!=='OWNER'){
    $('adminStatus').textContent='OWNER role required.';
    return;
  }
  const type=$('adminResourceType').value;
  if(!window.confirm('Create this '+type+' resource in the Owner management registry? This action is persisted and audited.'))return;
  const payload={};
  $('adminCreateFields').querySelectorAll('input[name]').forEach(input=>payload[input.name]=input.value.trim());
  if(Object.values(payload).some(value=>!value)){
    $('adminStatus').textContent='เธเธฃเธญเธเธเนเธญเธกเธนเธฅเนเธซเนเธเธฃเธเธ—เธธเธเธเนเธญเธเธเนเธญเธเธชเธฃเนเธฒเธ Resource';
    return;
  }
  $('adminCreateSubmit').disabled=true;
  $('adminStatus').textContent='เธเธณเธฅเธฑเธเธชเธฃเนเธฒเธ '+type+' เธเนเธฒเธ Management APIโ€ฆ';
  try{
    await request('/platform/v1/'+type,{method:'POST',body:JSON.stringify(payload)});
    $('adminCreateForm').reset();
    renderAdminCreateFields();
    $('adminStatus').textContent='เธชเธฃเนเธฒเธ '+type+' เธชเธณเน€เธฃเนเธเนเธฅเธฐเธเธฑเธเธ—เธถเธ Management Audit เนเธฅเนเธง';
    await refreshAdminConsole();
  }catch(error){
    $('adminStatus').textContent='เธชเธฃเนเธฒเธ Resource เนเธกเนเธชเธณเน€เธฃเนเธ: '+String(error.message||error);
  }finally{$('adminCreateSubmit').disabled=false}
}
async function runAdminApiLifecycle(apiId,action){
  if(String(state.account?.role||'').toUpperCase()!=='OWNER')return;
  if(!['publish','disable'].includes(action))return;
  const verb=action==='publish'?'publish':'disable';
  if(!window.confirm('Confirm '+verb+' API '+apiId+'? This changes its persisted management lifecycle and records an audit event.'))return;
  const button=$('adminApis').querySelector('[data-admin-id="'+CSS.escape(apiId)+'"]');
  if(button)button.disabled=true;
  try{
    await request('/platform/v1/apis/'+encodeURIComponent(apiId)+'/'+action,{method:'POST',body:JSON.stringify({})});
    $('adminStatus').textContent='API '+apiId+' lifecycle changed: '+action+' ยท Management Audit recorded';
    await refreshAdminConsole();
  }catch(error){
    $('adminStatus').textContent='API lifecycle action failed: '+String(error.message||error);
    if(button)button.disabled=false;
  }
}
async function refreshAdminConsole(){
  if(!$('adminView')||$('adminView').hidden)return;
  if(String(state.account?.role||'').toUpperCase()!=='OWNER'){
    $('adminStatus').textContent='OWNER role required.';
    setPlatformView('home');return;
  }
  $('adminStatus').textContent='เธเธณเธฅเธฑเธเนเธซเธฅเธ” Management API inventory เนเธฅเธฐ audit logโ€ฆ';
  $('refreshAdminConsole').disabled=true;
  try{
    const values=await Promise.all([
      request('/platform/v1/'),
      request('/platform/v1/organizations'),
      request('/platform/v1/projects'),
      request('/platform/v1/applications'),
      request('/platform/v1/apis'),
      request('/platform/v1/audit')
    ]);
    const groups=[
      {id:'adminOrganizations',count:'adminOrganizationsCount',items:values[1].items||[],key:'organization_id'},
      {id:'adminProjects',count:'adminProjectsCount',items:values[2].items||[],key:'project_id'},
      {id:'adminApplications',count:'adminApplicationsCount',items:values[3].items||[],key:'application_id'},
      {id:'adminApis',count:'adminApisCount',items:values[4].items||[],key:'api_id'}
    ];
    groups.forEach(group=>{
      $(group.count).textContent=String(group.items.length);
      $(group.id).textContent='';
      if(!group.items.length)$(group.id).textContent='No resources registered.';
      group.items.slice(0,20).forEach(item=>{
        const name=item.name||item.title||item[group.key]||item.id||'Unnamed resource';
        const identifier=item[group.key]||item.id||'';
        const stateLabel=item.lifecycle||item.status||'REGISTERED';
        const rendered=adminItem($(group.id),name,identifier+' ยท '+stateLabel);
        if(group.id==='adminApis'&&identifier){
          const action=String(item.lifecycle||'active').toLowerCase()==='active'?'disable':'publish';
          const button=document.createElement('button');
          button.type='button';
          button.className='subtle-button admin-lifecycle-action';
          button.textContent=action==='disable'?'Disable':'Publish';
          button.dataset.adminId=identifier;
          button.addEventListener('click',()=>runAdminApiLifecycle(identifier,action));
          rendered.appendChild(button);
        }
      });
    });
    const audit=values[5].items||[];
    $('adminAudit').textContent='';
    $('adminAuditCount').textContent=audit.length+' records';
    if(!audit.length)$('adminAudit').textContent='No management audit events recorded.';
    audit.slice(-20).reverse().forEach(item=>{
      adminItem($('adminAudit'),(item.action||'event')+' ยท '+(item.resource||'resource'),(item.actor||'unknown actor')+' ยท '+(item.outcome||'unknown outcome')+' ยท '+(item.created_at||item.timestamp||''));
    });
    $('adminStatus').textContent='Management API: '+(values[0].status||'ready')+' ยท inventory is read-only in this release';
    $('adminLastUpdated').textContent='Updated '+new Date().toLocaleTimeString();
  }catch(error){
    const message=String(error.message||error);
    $('adminStatus').textContent=message.includes('owner_required')?'เธชเธดเธ—เธเธดเน OWNER เน€เธ—เนเธฒเธเธฑเนเธเธ—เธตเนเน€เธเนเธฒเธ–เธถเธ Admin Console เนเธ”เน':'เนเธซเธฅเธ” Admin Console เนเธกเนเธชเธณเน€เธฃเนเธ: '+message;
  }finally{$('refreshAdminConsole').disabled=false}
}


function pluginRecord(container,title,detail,status){
  const item=document.createElement('div');
  item.className='plugin-record';
  const copy=document.createElement('div');
  copy.className='plugin-record-copy';
  const heading=document.createElement('strong');
  heading.textContent=title||'Unnamed integration';
  const description=document.createElement('small');
  description.textContent=detail||'';
  copy.append(heading,description);
  item.appendChild(copy);
  if(status){
    const state=document.createElement('span');
    state.className='home-status-tag status-'+String(status).toLowerCase().replace(/[^a-z0-9_-]/g,'');
    state.textContent=status;
    item.appendChild(state);
  }
  container.appendChild(item);
}
async function refreshPluginCenter(){
  if(!$('pluginView')||$('pluginView').hidden)return;
  if(String(state.account?.role||'').toUpperCase()!=='OWNER'){
    $('pluginStatus').textContent='OWNER role required. Integration credentials and service scopes are shared backend resources.';
    return;
  }
  $('pluginStatus').textContent='เธเธณเธฅเธฑเธเธญเนเธฒเธ Integration Catalog เนเธฅเธฐเธชเธ–เธฒเธเธฐเธเธฒเธ API เธเธฃเธดเธโ€ฆ';
  $('pluginRefresh').disabled=true;
  try{
    const results=await Promise.allSettled([
      request('/v1/google-workspace/dashboard'),
      request('/v1/google-workspace/oauth/status'),
      request('/v1/ai/connections'),
      request('/v1/auth/providers'),
      request('/v1/providers')
    ]);
    const dashboard=results[0].status==='fulfilled'?results[0].value:null;
    const oauth=results[1].status==='fulfilled'?results[1].value:null;
    if(!dashboard||!oauth){
      $('pluginGoogleState').textContent='UNAVAILABLE';
      $('pluginGoogleDetail').textContent='Google Workspace API unavailable: '+String(results[0].reason||results[1].reason);
      $('pluginGoogleConnect').disabled=true;
      $('pluginGoogleDisconnect').disabled=true;
      $('pluginGoogleServices').textContent='No service data available.';
    }else{
      const connected=oauth.connected===true;
      $('pluginGoogleState').textContent=connected?'CONNECTED':dashboard.oauth_configured?'READY FOR OAUTH':'NOT CONFIGURED';
      $('pluginGoogleDetail').textContent='Account: '+String(oauth.account?.email||'Not connected')+' ยท token storage: backend only ยท OAuth configured: '+String(Boolean(dashboard.oauth_configured));
      $('pluginGoogleConnect').disabled=connected||!dashboard.oauth_configured;
      $('pluginGoogleDisconnect').disabled=!connected;
      $('pluginGoogleServices').textContent='';
      (dashboard.services||[]).forEach(service=>{
        const label=document.createElement('label');
        label.className='plugin-service';
        const input=document.createElement('input');
        input.type='checkbox';
        input.checked=service.enabled===true;
        input.dataset.service=service.service;
        const copy=document.createElement('span');
        copy.textContent=service.service+' ยท '+String(service.state||'UNKNOWN')+' ยท '+(Array.isArray(service.scopes)?service.scopes.join(', '):'scopes unavailable');
        label.append(input,copy);
        $('pluginGoogleServices').appendChild(label);
      });
      if(!(dashboard.services||[]).length)$('pluginGoogleServices').textContent='No Workspace services returned.';
    }
    $('pluginAIProviders').textContent='';
    if(results[2].status==='fulfilled'){
      const providers=Array.isArray(results[2].value.providers)?results[2].value.providers:[];
      providers.forEach(provider=>pluginRecord(
        $('pluginAIProviders'),
        provider.label||provider.provider,
        'credential configured: '+String(Boolean(provider.credential_configured))+' ยท endpoint configured: '+String(Boolean(provider.endpoint_configured))+' ยท model configured: '+String(Boolean(provider.model_configured)),
        provider.state||'UNKNOWN'
      ));
      if(!providers.length)pluginRecord($('pluginAIProviders'),'No AI providers returned','Configure supported providers on the backend','UNKNOWN');
    }else pluginRecord($('pluginAIProviders'),'AI provider status unavailable',String(results[2].reason),'UNAVAILABLE');
    $('pluginIdentityProviders').textContent='';
    if(results[3].status==='fulfilled'){
      const providers=Array.isArray(results[3].value.providers)?results[3].value.providers:[];
      providers.forEach(provider=>pluginRecord(
        $('pluginIdentityProviders'),
        provider.name||provider.id,
        'enabled: '+String(Boolean(provider.enabled))+' ยท configured: '+String(Boolean(provider.configured))+' ยท scopes: '+(Array.isArray(provider.scopes)?provider.scopes.join(', '):'not reported'),
        provider.available?'AVAILABLE':provider.enabled?'NOT CONFIGURED':'DISABLED'
      ));
      if(!providers.length)pluginRecord($('pluginIdentityProviders'),'No identity providers returned','No provider catalog entries','UNKNOWN');
    }else pluginRecord($('pluginIdentityProviders'),'Identity catalog unavailable',String(results[3].reason),'UNAVAILABLE');
    if(results[4].status==='fulfilled'){
      const value=results[4].value;
      pluginRecord($('pluginAIProviders'),'Active AI route provider',String(value.active||'UNKNOWN')+' ยท available adapters: '+(Array.isArray(value.providers)?value.providers.join(', '):'not reported'),'OBSERVED');
    }
    $('pluginStatus').textContent='เนเธชเธ”เธเธชเธ–เธฒเธเธฐเธเธฃเธดเธเธเธฒเธ Backend ยท Google Workspace lifecycle เนเธเน OAuth เนเธฅเธฐเธเธฒเธฃเธ•เธฑเนเธเธเนเธฒ service เธ—เธตเนเธกเธตเธญเธขเธนเน ยท AI credentials เนเธกเนเธ–เธนเธเธชเนเธเธกเธฒเธขเธฑเธ Browser';
    $('pluginUpdated').textContent='Updated '+new Date().toLocaleTimeString();
  }catch(error){
    $('pluginStatus').textContent='เนเธซเธฅเธ” Plugin Center เนเธกเนเธชเธณเน€เธฃเนเธ: '+String(error.message||error);
  }finally{
    $('pluginRefresh').disabled=false;
  }
}
async function connectGoogleWorkspace(){
  if(String(state.account?.role||'').toUpperCase()!=='OWNER')return;
  $('pluginStatus').textContent='เธเธณเธฅเธฑเธเน€เธฃเธดเนเธก Google OAuth เธเธฒเธ Backendโ€ฆ';
  try{
    const result=await request('/v1/google-workspace/oauth/start',{method:'POST',body:JSON.stringify({})});
    if(!result.authorization_url)throw new Error('Backend did not return an OAuth authorization URL');
    window.location.assign(result.authorization_url);
  }catch(error){$('pluginStatus').textContent='เน€เธฃเธดเนเธก OAuth เนเธกเนเธชเธณเน€เธฃเนเธ: '+String(error.message||error)}
}
async function disconnectGoogleWorkspace(){
  if(String(state.account?.role||'').toUpperCase()!=='OWNER')return;
  if(!window.confirm('Disconnect Google Workspace? This removes the backend OAuth token.'))return;
  $('pluginGoogleDisconnect').disabled=true;
  try{
    await request('/v1/google-workspace/oauth/disconnect',{method:'POST',body:JSON.stringify({})});
    await refreshPluginCenter();
  }catch(error){$('pluginStatus').textContent='Disconnect เนเธกเนเธชเธณเน€เธฃเนเธ: '+String(error.message||error);$('pluginGoogleDisconnect').disabled=false}
}
async function saveGoogleWorkspaceServices(){
  if(String(state.account?.role||'').toUpperCase()!=='OWNER')return;
  const enabled=[...$('pluginGoogleServices').querySelectorAll('input[data-service]:checked')].map(input=>input.dataset.service);
  $('pluginGoogleSave').disabled=true;
  try{
    await request('/v1/google-workspace/services',{method:'POST',body:JSON.stringify({enabled_services:enabled})});
    await refreshPluginCenter();
  }catch(error){$('pluginStatus').textContent='เธเธฑเธเธ—เธถเธ Service settings เนเธกเนเธชเธณเน€เธฃเนเธ: '+String(error.message||error)}
  finally{$('pluginGoogleSave').disabled=false}
}

function workspaceRecord(title, detail, status, action=null) {
  const card=document.createElement('article');
  card.className='workspace-record';
  const heading=document.createElement('strong');
  heading.textContent=title||'Unnamed item';
  const description=document.createElement('small');
  description.textContent=detail||'';
  card.append(heading,description);
  if(status){
    const badge=document.createElement('span');
    badge.className='home-status-tag status-'+String(status).toLowerCase().replace(/[^a-z0-9_-]/g,'');
    badge.textContent=status;
    card.appendChild(badge);
  }
  if(action&&typeof action.onClick==='function'){
    const button=document.createElement('button');
    button.type='button';
    button.className='subtle-button workspace-record-action';
    button.textContent=action.label||'Open';
    button.addEventListener('click',action.onClick);
    card.appendChild(button);
  }
  $('workspaceContent').appendChild(card);
}
function workspaceEmpty(message){
  const empty=document.createElement('div');
  empty.className='home-empty';
  empty.textContent=message;
  $('workspaceContent').appendChild(empty);
}
async function refreshWorkspaceView(moduleName, cursor=null){
  if(!$('workspaceView')||$('workspaceView').hidden)return;
  $('workspaceTitle').textContent=moduleName||'Workspace';
  $('workspaceStatus').textContent='เธเธณเธฅเธฑเธเธญเนเธฒเธเธเนเธญเธกเธนเธฅเธเธฒเธ Research OS APIโ€ฆ';
  $('workspaceContent').textContent='';
  if($('workspaceDetail')){$('workspaceDetail').hidden=true;$('workspaceDetail').textContent='';}
  if($('workspaceKnowledgeSearch'))$('workspaceKnowledgeSearch').hidden=moduleName!=='Projects & Files';
  if($('historyFilters'))$('historyFilters').hidden=moduleName!=='History & Activity';
  if(moduleName!=='Projects & Files'){knowledgeNextCursor=null;if($('workspaceKnowledgeNext'))$('workspaceKnowledgeNext').disabled=true;}
  if(moduleName!=='History & Activity'){historyNextCursor=null;if($('historyNextPage'))$('historyNextPage').disabled=true;}
  if(moduleName==='Projects & Files'&&$('workspaceKnowledgeSelect')){
    $('workspaceKnowledgeSelect').textContent='';
    $('workspaceKnowledgeSelect').disabled=true;
    $('workspaceKnowledgeSubmit').disabled=true;
    $('workspaceKnowledgeStatus').textContent='เธเธณเธฅเธฑเธเนเธซเธฅเธ” Workspace Indexโ€ฆ';
  }
  $('workspaceRefresh').disabled=true;
  if(moduleName==='History & Activity'&&$('historyNextPage'))$('historyNextPage').disabled=true;
  try{
    if(!state.account||!state.account.email){
      if(moduleName==='History & Activity'){historyNextCursor=null;if($('historyNextPage'))$('historyNextPage').disabled=true;}
      if(moduleName==='Projects & Files'){knowledgeNextCursor=null;if($('workspaceKnowledgeNext'))$('workspaceKnowledgeNext').disabled=true;}
      $('workspaceStatus').textContent='เธ•เนเธญเธเธฅเธเธเธทเนเธญเน€เธเนเธฒเนเธเนเธเนเธญเธเธเธถเธเธเธฐเธญเนเธฒเธเธเนเธญเธกเธนเธฅเธเธฑเธเธเธตเนเธ”เน';
      workspaceEmpty('Sign in required. เนเธกเนเธกเธตเธเธฒเธฃเนเธชเธ”เธเธเนเธญเธกเธนเธฅเธ•เธฑเธงเธญเธขเนเธฒเธ');
      return;
    }
    if(moduleName==='Projects & Files'){
      $('workspaceDescription').textContent='ProjectRegistry เนเธฅเธฐ Workspace Index เธ—เธตเนเธกเธตเธญเธขเธนเนเธเธฃเธดเธ ยท เนเธซเธกเธ”เธญเนเธฒเธเธเนเธญเธกเธนเธฅ';
      const results=await Promise.allSettled([request('/v1/projects'),request('/v2/workspaces')]);
      const projectResult=results[0];
      const workspaceResult=results[1];
      if(projectResult.status==='fulfilled'){
        const snapshot=projectResult.value;
        const projects=Array.isArray(snapshot.projects)?snapshot.projects:[];
        workspaceRecord('ProjectRegistry',String(snapshot.configured_count??projects.length)+' configured ยท '+String(snapshot.supported_project_contexts??'โ€”')+' supported contexts ยท release authority '+String(snapshot.release_authority??'UNKNOWN'),'LIVE');
        if(!projects.length)workspaceEmpty('ProjectRegistry เธขเธฑเธเนเธกเนเธกเธต project เธ—เธตเนเธ•เธฑเนเธเธเนเธฒเนเธงเน');
        projects.forEach(project=>workspaceRecord(
          project.display_name||project.project_id,
          String(project.project_id||'unknown')+' ยท v'+String(project.version??'unknown')+' ยท '+(Array.isArray(project.capabilities)?project.capabilities.join(', '):'capabilities not reported'),
          project.status||'REGISTERED'
        ));
      }else{
        workspaceRecord('ProjectRegistry unavailable',String(projectResult.reason),'UNAVAILABLE');
      }
      if(workspaceResult.status==='fulfilled'){
        const workspaces=Array.isArray(workspaceResult.value.workspaces)?workspaceResult.value.workspaces:[];
        const selector=$('workspaceKnowledgeSelect');
        if(selector){
          selector.textContent='';
          workspaces.forEach(workspace=>{
            const id=String(workspace.workspace_id||workspace.id||'').trim();
            if(!id)return;
            const option=document.createElement('option');
            option.value=id;
            option.textContent=String(workspace.name||id);
            selector.appendChild(option);
          });
          selector.disabled=!workspaces.length;
          $('workspaceKnowledgeSubmit').disabled=!workspaces.length;
          $('workspaceKnowledgeStatus').textContent=workspaces.length?'เน€เธฅเธทเธญเธ Workspace เนเธฅเนเธงเธเนเธเธซเธฒเธเธงเธฒเธกเธฃเธนเนเธ—เธตเนเธกเธตเธเธฒเธฃเธเธฑเธ”เธ—เธณเธ”เธฑเธเธเธต':'Workspace Index เธขเธฑเธเนเธกเนเธกเธต workspace เธชเธณเธซเธฃเธฑเธเธเนเธเธซเธฒ';
        }
        workspaceRecord('Workspace Index',String(workspaces.length)+' workspace(s) returned by /v2/workspaces','LIVE');
        workspaces.forEach(workspace=>workspaceRecord(
          workspace.name||workspace.workspace_id||workspace.id,
          String(workspace.workspace_id||workspace.id||'unknown')+' ยท '+String(workspace.description||workspace.kind||'Workspace record'),
          workspace.status||'REGISTERED'
        ));
      }else{
        workspaceRecord('Workspace Index unavailable',String(workspaceResult.reason),'UNAVAILABLE');
      }
      $('workspaceStatus').textContent='เนเธชเธ”เธเน€เธเธเธฒเธฐเธเนเธญเธกเธนเธฅเธเธฃเธดเธเธเธฒเธ ProjectRegistry เนเธฅเธฐ Workspace Index ยท เธซเธเนเธฒเธเธตเนเธขเธฑเธเนเธกเนเธชเธฃเนเธฒเธ/เนเธเนเนเธ/เธฅเธ project เธซเธฃเธทเธญเนเธเธฅเน';
    }else if(moduleName==='History & Activity'){
      $('workspaceDescription').textContent='เธเธฒเธเนเธฅเธฐ Workflow เธ—เธตเนเธญเนเธฒเธเนเธ”เนเธเธฒเธ API เธเธฃเธดเธ เธเธฃเนเธญเธกเธชเธ–เธฒเธเธฐเนเธฅเธฐเน€เธงเธฅเธฒ ยท read-only';
      const results=await Promise.allSettled([
        request('/api/v1/jobs?limit=50'),
        request((()=>{const params=new URLSearchParams({page_size:'20'});const q=$('historyWorkflowQuery')?.value.trim()||'';const status=$('historyWorkflowStatus')?.value||'';if(q)params.set('q',q);if(status)params.set('status',status);if(cursor)params.set('cursor',cursor);return '/v2/orchestrations?'+params.toString();})())
      ]);
      let total=0;
      if(results[0].status==='fulfilled'){
        const jobs=Array.isArray(results[0].value.jobs)?results[0].value.jobs:[];
        workspaceRecord('Execution Jobs',jobs.length+' job(s) returned by /api/v1/jobs','LIVE');
        total+=jobs.length;
        if(!jobs.length)workspaceEmpty('เธขเธฑเธเนเธกเนเธกเธต execution jobs');
        jobs.forEach(job=>workspaceRecord(
          job.task_type||job.job_id,
          String(job.job_id||'unknown')+' ยท '+formatHomeTime(job.updated_at||job.created_at),
          job.status||'UNKNOWN',
          {label:'View evidence',onClick:()=>showWorkspaceDetail('job',String(job.job_id||''))}
        ));
      }else workspaceRecord('Execution Jobs unavailable',String(results[0].reason),'UNAVAILABLE');
      if(results[1].status==='fulfilled'){
        const runs=Array.isArray(results[1].value.items)?results[1].value.items:[];
        historyNextCursor=results[1].value.page?.next_cursor||null;
        if($('historyNextPage'))$('historyNextPage').disabled=!historyNextCursor;
        workspaceRecord('Workflow Runs',runs.length+' run(s) returned by orchestration API','LIVE');
        total+=runs.length;
        if(!runs.length)workspaceEmpty('เธขเธฑเธเนเธกเนเธกเธต workflow runs');
        runs.forEach(run=>workspaceRecord(
          run.objective||run.run_id,
          String(run.run_id||'unknown')+' ยท '+formatHomeTime(run.updated_at||run.created_at),
          run.status||'UNKNOWN',
          {label:'View timeline',onClick:()=>showWorkspaceDetail('workflow',String(run.run_id||''))}
        ));
      }else{historyNextCursor=null;if($('historyNextPage'))$('historyNextPage').disabled=true;workspaceRecord('Workflow Runs unavailable',String(results[1].reason),'UNAVAILABLE');}
      $('workspaceStatus').textContent='เนเธซเธฅเธ” '+total+' เธฃเธฒเธขเธเธฒเธฃเธเธฒเธ Jobs เนเธฅเธฐ Workflow API ยท เธฃเธฒเธขเธฅเธฐเน€เธญเธตเธขเธ”เธซเธฅเธฑเธเธเธฒเธเธเธฐเนเธชเธ”เธเน€เธกเธทเนเธญ API เธ•เนเธเธ—เธฒเธเธชเนเธเธเธฅเธฑเธ';
    }else if(moduleName==='Settings & Account'){
      $('workspaceDescription').textContent='เธเนเธญเธกเธนเธฅเธเธฑเธเธเธต เธเธนเนเนเธซเนเธเธฃเธดเธเธฒเธฃ เนเธฅเธฐเธชเธ–เธฒเธเธฐเธเธฒเธฃเน€เธเธทเนเธญเธกเธ•เนเธญ ยท เนเธกเนเธกเธตเธเธฒเธฃเน€เธเธดเธ”เน€เธเธข Secret';
      const results=await Promise.allSettled([
        request('/v1/auth/status'),
        request('/v1/auth/providers'),
        request('/v1/providers'),
        request('/v1/ai/connections')
      ]);
      const labels=['Authenticated Account','Login Providers','AI Providers','AI Provider Connections'];
      results.forEach((result,index)=>{
        if(result.status!=='fulfilled'){
          workspaceRecord(labels[index]+' unavailable',String(result.reason),'UNAVAILABLE');
          return;
        }
        const value=result.value;
        if(index===0){
          const account=value.account||value.user||value;
          workspaceRecord(labels[index],String(account.email||account.user_id||'Session active')+' ยท role '+String(account.role||value.role||'UNKNOWN'),value.authenticated===false?'UNKNOWN':'AVAILABLE');
        }else if(index===1){
          const providers=Array.isArray(value.providers)?value.providers:[];
          workspaceRecord(labels[index],providers.map(item=>String(item.label||item.id||item.name)+' '+(item.available?'available':'not configured')).join(' ยท ')||'No providers returned','LIVE');
        }else if(index===2){
          workspaceRecord(labels[index],'Active provider: '+String(value.active||'UNKNOWN')+' ยท available: '+(Array.isArray(value.providers)?value.providers.join(', '):'not reported'),'LIVE');
        }else{
          const providers=Array.isArray(value.providers)?value.providers:[];
          workspaceRecord(labels[index],providers.map(item=>String(item.label||item.provider)+' ยท '+String(item.state||'UNKNOWN')+' ยท credential configured: '+String(Boolean(item.credential_configured))+' ยท model configured: '+String(Boolean(item.model_configured))).join(' | ')||'No connection status returned',value.safe===false?'WARNING':'LIVE');
        }
      });
      $('workspaceStatus').textContent='เธเนเธญเธกเธนเธฅเธเธฒเธฃเธ•เธฑเนเธเธเนเธฒเน€เธเนเธ read-only; เนเธกเนเนเธชเธ”เธเธเนเธฒ Secret เนเธฅเธฐเธขเธฑเธเนเธกเนเน€เธเธดเธ”เธเธธเนเธกเน€เธเธฅเธตเนเธขเธเธเนเธฒเธ—เธตเนเนเธกเนเธกเธต API เธฃเธญเธเธฃเธฑเธ';
    }else{
      $('workspaceStatus').textContent='เนเธกเธ”เธนเธฅเธเธตเนเธขเธฑเธเน€เธเนเธ Architecture Directory';
      workspaceEmpty('เธขเธฑเธเนเธกเนเธกเธต API binding เธชเธณเธซเธฃเธฑเธเนเธกเธ”เธนเธฅเธเธตเน เธเธถเธเนเธกเนเนเธชเธ”เธเธชเธ–เธฒเธเธฐ Connected เธซเธฃเธทเธญเธเนเธญเธกเธนเธฅเธเธณเธฅเธญเธ');
    }
    $('workspaceUpdated').textContent='Updated '+new Date().toLocaleTimeString();
  }catch(error){
    if(moduleName==='History & Activity'){historyNextCursor=null;if($('historyNextPage'))$('historyNextPage').disabled=true;}
    $('workspaceStatus').textContent='เนเธซเธฅเธ”เธเนเธญเธกเธนเธฅเนเธกเนเธชเธณเน€เธฃเนเธ: '+String(error.message||error);
    workspaceEmpty('API เนเธกเนเธเธฃเนเธญเธกเนเธเนเธเธฒเธ ยท เนเธกเนเธกเธตเธเธฒเธฃเนเธเนเธเนเธญเธกเธนเธฅเธเธณเธฅเธญเธเนเธ—เธ');
  }finally{
    $('workspaceRefresh').disabled=false;
  }
}


// Live workspace search and evidence drill-down.
async function searchWorkspaceKnowledge(event, cursor=null){
  if(event)event.preventDefault();
  const workspaceId=$('workspaceKnowledgeSelect')?.value||'';
  const query=$('workspaceKnowledgeQuery')?.value.trim()||'';
  if(!workspaceId||!query){knowledgeNextCursor=null;if($('workspaceKnowledgeNext'))$('workspaceKnowledgeNext').disabled=true;$('workspaceKnowledgeStatus').textContent='เน€เธฅเธทเธญเธ Workspace เนเธฅเธฐเธฃเธฐเธเธธเธเธณเธเนเธเธเนเธญเธ';return;}
  $('workspaceKnowledgeSubmit').disabled=true;
  if($('workspaceKnowledgeNext'))$('workspaceKnowledgeNext').disabled=true;
  $('workspaceKnowledgeStatus').textContent='เธเธณเธฅเธฑเธเธเนเธเธซเธฒ Workspace Indexโ€ฆ';
  try{
    const params=new URLSearchParams({q:query,page_size:'20'});if(cursor)params.set('cursor',cursor);
    const result=await request('/v2/workspaces/'+encodeURIComponent(workspaceId)+'/knowledge?'+params.toString());
    knowledgeNextCursor=result.page?.next_cursor||null;
    if($('workspaceKnowledgeNext'))$('workspaceKnowledgeNext').disabled=!knowledgeNextCursor;
    const items=Array.isArray(result.items)?result.items:[];
    $('workspaceContent').textContent='';
    workspaceRecord('Knowledge search',items.length+' result(s) for โ€'+query+'โ€','LIVE');
    if(!items.length)workspaceEmpty('เนเธกเนเธเธเธฃเธฒเธขเธเธฒเธฃเธ—เธตเนเธ•เธฃเธเธเธฑเธเธเธณเธเนเธเนเธ Workspace Index');
    items.forEach(item=>{
      const provenance=item.provenance&&typeof item.provenance==='object'?item.provenance:{};
      workspaceRecord(item.title||item.record_id||'Knowledge record',
        String(item.kind||'record')+' ยท source '+String(provenance.source_type||'unknown')+'/'+String(provenance.source_id||'โ€”')+' ยท score '+String(item.score??'โ€”'),
        item.status||'INDEXED');
    });
    $('workspaceKnowledgeStatus').textContent='เธเนเธเธซเธฒเน€เธชเธฃเนเธเนเธฅเนเธง ยท '+items.length+' เธฃเธฒเธขเธเธฒเธฃ ยท เนเธชเธ”เธเน€เธเธเธฒเธฐเธเนเธญเธกเธนเธฅเธเธฒเธ Workspace Index';
  }catch(error){
    knowledgeNextCursor=null;if($('workspaceKnowledgeNext'))$('workspaceKnowledgeNext').disabled=true;
    $('workspaceKnowledgeStatus').textContent='เธเนเธเธซเธฒเนเธกเนเธชเธณเน€เธฃเนเธ: '+String(error.message||error);
  }finally{$('workspaceKnowledgeSubmit').disabled=false;}
}

async function showWorkspaceDetail(kind,id){
  const panel=$('workspaceDetail');
  if(!panel||!id)return;
  panel.hidden=false;
  panel.textContent='เธเธณเธฅเธฑเธเนเธซเธฅเธ”เธฃเธฒเธขเธฅเธฐเน€เธญเธตเธขเธ”เธเธฒเธ APIโ€ฆ';
  const requests=kind==='job'
    ? [{label:'Job evidence',path:'/api/v1/jobs/'+encodeURIComponent(id)+'/evidence'}]
    : [
        {label:'Workflow run',path:'/v1/agents/orchestrations/'+encodeURIComponent(id)},
        {label:'Workflow timeline',path:'/v1/agents/orchestrations/'+encodeURIComponent(id)+'/timeline'}
      ];
  const results=await Promise.allSettled(requests.map(item=>request(item.path)));
  panel.textContent='';
  const heading=document.createElement('h2');
  heading.textContent=(kind==='job'?'Job evidence ยท ':'Workflow details ยท ')+id;
  panel.appendChild(heading);
  results.forEach((result,index)=>{
    const section=document.createElement('section');
    const title=document.createElement('strong');
    title.textContent=requests[index].label+(result.status==='fulfilled'?' ยท LIVE':' ยท UNAVAILABLE');
    const body=document.createElement('pre');
    body.textContent=result.status==='fulfilled'?JSON.stringify(result.value,null,2):String(result.reason?.message||result.reason);
    section.append(title,body);
    panel.appendChild(section);
  });
}

const registryBindings={
  'Work Graph':[{label:'Knowledge graph',path:'/v1/knowledge/graph'}],
  'Experiments & Observe':[{label:'Execution jobs',path:'/api/v1/jobs?limit=50'},{label:'Orchestration runs',path:'/v1/agents/orchestrations?limit=50'}],
  'Sources & Evidence':[{label:'Knowledge artifacts',path:'/v1/knowledge/artifacts'},{label:'Work checkpoints',path:'/v1/platform/work-checkpoints'}],
  'Validation & Preflight':[{label:'Agent readiness',path:'/v1/agents/readiness'},{label:'Control Center audits',path:'/v1/control-center/audits?limit=20'}],
  'Results & Knowledge':[{label:'Knowledge artifacts',path:'/v1/knowledge/artifacts'},{label:'Knowledge graph',path:'/v1/knowledge/graph'}],
  'Product & World':[{label:'Project Registry',path:'/v1/projects'},{label:'Workspace Index',path:'/v2/workspaces'}],
  'Platforms':[{label:'API health',path:'/health'},{label:'Provider catalog',path:'/v1/providers'},{label:'AI connections',path:'/v1/ai/connections'}],
  'Runtime & Compatibility':[{label:'API health',path:'/health'},{label:'Agent readiness',path:'/v1/agents/readiness'}],
  'Unified Master & Orchestration':[{label:'Agents',path:'/v1/agents'},{label:'Orchestration runs',path:'/v1/agents/orchestrations?limit=50'}],
  'Agents & Workers':[{label:'Agents',path:'/v1/agents'},{label:'Agent readiness',path:'/v1/agents/readiness'}],
  'Providers':[{label:'Provider catalog',path:'/v1/providers'},{label:'AI connections',path:'/v1/ai/connections'}],
  'Audit & Human Gate':[{label:'Control Center audits',path:'/v1/control-center/audits?limit=50'},{label:'Work checkpoints',path:'/v1/platform/work-checkpoints'}]
};
async function refreshRegistryView(moduleName){
  if(!$('registryView')||$('registryView').hidden)return;
  const title=moduleName||'Platform domains';
  $('registryTitle').textContent=title;
  $('registryStatus').textContent='เธเธณเธฅเธฑเธเธญเนเธฒเธเธเนเธญเธกเธนเธฅเธเธฒเธ API เธ—เธตเนเธฃเธญเธเธฃเธฑเธโ€ฆ';
  $('registryContent').textContent='';
  const bindings=registryBindings[title]||[];
  if(!bindings.length){
    $('registryStatus').textContent='NOT CONNECTED ยท เธขเธฑเธเนเธกเนเธกเธต authoritative API เธซเธฃเธทเธญ executor เธชเธณเธซเธฃเธฑเธเนเธกเธ”เธนเธฅเธเธตเน';
    const note=document.createElement('article');note.className='registry-card';
    const heading=document.createElement('h2');heading.textContent='Capability unavailable';
    const detail=document.createElement('p');detail.textContent='เนเธกเธ”เธนเธฅเธเธตเนเธขเธฑเธเนเธกเนเธกเธต API/runtime เธ—เธตเนเธ•เธฃเธงเธเธชเธญเธเนเธ”เน เธเธถเธเธขเธฑเธเนเธกเนเน€เธเธดเธ”เธเธณเธชเธฑเนเธเธซเธฃเธทเธญเนเธชเธ”เธเธเนเธญเธกเธนเธฅเธเธณเธฅเธญเธ';
    note.append(heading,detail);$('registryContent').appendChild(note);return;
  }
  if(!state.account||!state.account.email){
    $('registryStatus').textContent='เธ•เนเธญเธเธฅเธเธเธทเนเธญเน€เธเนเธฒเนเธเนเธเนเธญเธเธญเนเธฒเธเธเนเธญเธกเธนเธฅเธเธญเธเธเธนเนเนเธเน';
    return;
  }
  const results=await Promise.allSettled(bindings.map(item=>request(item.path)));
  let live=0;
  results.forEach((result,index)=>{
    const card=document.createElement('article');card.className='registry-card registry-live-card';
    const label=document.createElement('span');label.textContent=String(index+1).padStart(2,'0')+' / '+(result.status==='fulfilled'?'LIVE':'UNAVAILABLE');
    const heading=document.createElement('h2');heading.textContent=bindings[index].label;
    const detail=document.createElement('pre');detail.textContent=result.status==='fulfilled'?JSON.stringify(result.value,null,2):String(result.reason?.message||result.reason);
    if(result.status==='fulfilled')live+=1;
    card.append(label,heading,detail);$('registryContent').appendChild(card);
  });
  $('registryStatus').textContent=live+'/'+bindings.length+' API source(s) responding ยท no demo data';
}

function agentCard(container,title,detail,status){
  const card=document.createElement('article');card.className='workspace-record';
  const heading=document.createElement('strong');heading.textContent=title||'Unnamed agent';
  const description=document.createElement('small');description.textContent=detail||'';
  card.append(heading,description);
  if(status){const badge=document.createElement('span');badge.className='home-status-tag';badge.textContent=status;card.appendChild(badge);}
  container.appendChild(card);return card;
}
async function refreshAgentCenter(cursor=null){
  if(!$('agentsView')||$('agentsView').hidden)return;
  $('agentsStatus').textContent='เธเธณเธฅเธฑเธเธญเนเธฒเธ Agent Registry เนเธฅเธฐ Orchestration APIโ€ฆ';
  $('agentsInventory').textContent='';$('agentRuns').textContent='';$('agentTimeline').textContent='';
  agentCard($('agentTimeline'),'Select a workflow run','เน€เธฅเธทเธญเธ Timeline เธเธฒเธเธฃเธฒเธขเธเธฒเธฃ Workflow เน€เธเธทเนเธญเธ”เธนเน€เธซเธ•เธธเธเธฒเธฃเธ“เนเธเธฃเธดเธ','READY');
  if(!state.account||!state.account.email){
    agentNextCursor=null;if($('agentRunsNext'))$('agentRunsNext').disabled=true;
    $('agentsStatus').textContent='Sign in required ยท เนเธกเนเธกเธตเธเธฒเธฃเนเธชเธ”เธเธเนเธญเธกเธนเธฅเธ•เธฑเธงเธญเธขเนเธฒเธ';
    agentCard($('agentsInventory'),'Sign in required','เธฅเธเธเธทเนเธญเน€เธเนเธฒเนเธเนเน€เธเธทเนเธญเธ”เธน Agent readiness','LOCKED');
    agentCard($('agentRuns'),'Sign in required','เธฅเธเธเธทเนเธญเน€เธเนเธฒเนเธเนเน€เธเธทเนเธญเธ”เธน Workflow runs','LOCKED');
    return;
  }
  if($('agentRunsNext'))$('agentRunsNext').disabled=true;
  const results=await Promise.allSettled([
    request('/v1/agents'),
    request('/v1/agents/readiness'),
    request((()=>{const params=new URLSearchParams({page_size:'20'});const q=$('agentRunQuery')?.value.trim()||'';const status=$('agentRunStatus')?.value||'';if(q)params.set('q',q);if(status)params.set('status',status);if(cursor)params.set('cursor',cursor);return '/v2/orchestrations?'+params.toString();})())
  ]);
  let agents=[],runs=[],readiness='UNKNOWN';
  if(results[0].status==='fulfilled'){
    agents=Array.isArray(results[0].value.agents)?results[0].value.agents:[];
    if(!agents.length)agentCard($('agentsInventory'),'No agents registered','Agent Registry returned an empty list','EMPTY');
    agents.forEach(item=>agentCard($('agentsInventory'),item.name||item.agent_id||'Agent',String(item.agent_id||item.id||'unknown')+' ยท '+(Array.isArray(item.capabilities)?item.capabilities.join(', '):'capabilities not reported'),item.status||'REGISTERED'));
  }else agentCard($('agentsInventory'),'Agent Registry unavailable',String(results[0].reason?.message||results[0].reason),'UNAVAILABLE');
  if(results[1].status==='fulfilled')readiness=String(results[1].value.status||results[1].value.readiness||'AVAILABLE');
  if(results[2].status==='fulfilled'){
    runs=Array.isArray(results[2].value.items)?results[2].value.items:[];
    agentNextCursor=results[2].value.page?.next_cursor||null;
  }else agentNextCursor=null;
  if($('agentRunsNext'))$('agentRunsNext').disabled=!agentNextCursor;
  agentPermissionGrants=new Map();
  await Promise.all(runs.flatMap(run=>(Array.isArray(run.steps)?run.steps:[])
    .filter(step=>step&&step.permission_grant_id)
    .map(async step=>{
      try{
        const grant=await request('/v1/agents/orchestrations/'+encodeURIComponent(String(run.run_id))+'/permission-grants/'+encodeURIComponent(String(step.permission_grant_id)));
        if(grant.grant)agentPermissionGrants.set(String(step.permission_grant_id),grant.grant);
      }catch(error){
        if(!String(error.message||error).includes('404'))console.warn('Permission grant state unavailable',error);
      }
    })));
  $('agentRunCount').textContent=runs.length+' run(s)';
  if(results[2].status!=='fulfilled')agentCard($('agentRuns'),'Workflow API unavailable',String(results[2].reason?.message||results[2].reason),'UNAVAILABLE');
  else if(!runs.length)agentCard($('agentRuns'),'No workflow runs','Create a plan to begin','EMPTY');
  const owner=String(state.account.role||'').toUpperCase()==='OWNER';
  runs.forEach(run=>{
    const id=String(run.run_id||'');const status=String(run.status||'UNKNOWN');
    const card=agentCard($('agentRuns'),run.objective||id,id+' ยท '+String(run.updated_at||run.created_at||''),status);
    const actions=document.createElement('div');actions.className='agent-actions';
    const addAction=(label,action)=>{const button=document.createElement('button');button.type='button';button.className='subtle-button';button.textContent=label;button.addEventListener('click',()=>runAgentAction(id,action));actions.appendChild(button);};
    const timeline=document.createElement('button');timeline.type='button';timeline.className='subtle-button';timeline.textContent='Timeline';timeline.addEventListener('click',()=>loadAgentTimeline(id));actions.appendChild(timeline);
    let approvedStepAvailable=false;
    const waitingSteps=(Array.isArray(run.steps)?run.steps:[]).filter(step=>step&&step.status==='awaiting_permission');
    waitingSteps.forEach(step=>{
      const stepId=String(step.step_id||'step');
      const grantId=String(step.permission_grant_id||'');
      const grant=grantId?agentPermissionGrants.get(grantId):null;
      const grantState=String(grant?.state||(grantId?'unavailable':'not_requested'));
      const panel=document.createElement('div');panel.className='agent-actions agent-permission-panel';
      const detail=document.createElement('small');
      detail.textContent='Permission ยท '+stepId+' ยท '+String(step.objective||'')+' ยท attempt '+String(Number(step.attempt_count||0)+1)+' ยท '+grantState+
        (grant?.executor_id?' ยท '+grant.executor_id+'/'+String(grant.operation||''):'');
      panel.appendChild(detail);
      const permissionButton=(label,action)=>{
        const button=document.createElement('button');button.type='button';button.className='subtle-button';button.textContent=label;
        button.addEventListener('click',()=>runAgentPermissionAction(id,stepId,grantId,action));panel.appendChild(button);
      };
      if(owner){
        if(!grantId||['denied','expired','revoked','unavailable'].includes(grantState))permissionButton('Request step permission','request');
        if(grantState==='pending'){
          permissionButton('Approve exact step','approve');
          permissionButton('Deny','deny');
          permissionButton('Revoke','revoke');
        }
        if(grantState==='approved'){
          approvedStepAvailable=true;
          permissionButton('Revoke','revoke');
        }
      }
      card.appendChild(panel);
    });
    if(owner){
      if(status==='awaiting_confirmation')addAction('Approve','confirm');
      if(status==='planned')addAction('Execute','execute');
      if(status==='awaiting_permission'&&approvedStepAvailable)addAction('Execute approved step','execute');
      if(status==='failed')addAction('Retry','retry');
      if(!['completed','failed','cancelled'].includes(status))addAction('Cancel','cancel');
    }
    card.appendChild(actions);
  });
  $('agentsStatus').textContent='Agent readiness: '+readiness+' ยท '+agents.length+' agent(s) ยท '+runs.length+' workflow run(s)'+(owner?' ยท OWNER controls enabled':' ยท view-only; OWNER required for execution');
  $('agentsUpdated').textContent='Updated '+new Date().toLocaleTimeString();
}
async function createAgentRun(event){
  event.preventDefault();
  const objective=$('agentObjective').value.trim();
  if(!objective){$('agentsStatus').textContent='Objective is required';return;}
  $('agentCreateButton').disabled=true;
  try{
    await request('/v1/agents/orchestrations',{method:'POST',body:JSON.stringify({objective,steps:[
      {step_id:'understand',objective:'Understand the request and available context.',requested_agent:'auto',max_attempts:2},
      {step_id:'plan',objective:'Plan the smallest evidence-backed implementation path.',requested_agent:'auto',max_attempts:2},
      {step_id:'verify',objective:'Verify the result and record runtime evidence.',requested_agent:'auto',max_attempts:2}
    ]})});
    $('agentObjective').value='';
    $('agentsStatus').textContent='Plan created ยท execution remains separate and requires OWNER authorization';
    await refreshAgentCenter();
  }catch(error){$('agentsStatus').textContent='Create plan failed: '+String(error.message||error);}
  finally{$('agentCreateButton').disabled=false;}
}
async function runAgentPermissionAction(runId,stepId,grantId,action){
  if(String(state.account?.role||'').toUpperCase()!=='OWNER'){
    $('agentsStatus').textContent='OWNER role required for permission decisions';return;
  }
  const prompts={
    request:'Request permission for this exact step and attempt?',
    approve:'Approve this exact immutable step request? Approval does not execute it.',
    deny:'Deny this exact step request?',
    revoke:'Revoke this unconsumed step permission?'
  };
  if(!window.confirm(prompts[action]||'Continue?'))return;
  const root='/v1/agents/orchestrations/'+encodeURIComponent(runId);
  let path=root,body={};
  if(action==='request')path+='/steps/'+encodeURIComponent(stepId)+'/permission-grant';
  else{
    path+='/permission-grants/'+encodeURIComponent(grantId)+'/'+(action==='approve'?'approve':action==='deny'?'deny':'revoke');
    body={reason:'Owner '+action+' exact step grant'};
  }
  $('agentsStatus').textContent='Submitting step permission '+action+'โ€ฆ';
  try{
    await request(path,{method:'POST',body:JSON.stringify(body)});
    await refreshAgentCenter();
    $('agentsStatus').textContent='Step permission '+action+' request completed';
  }catch(error){$('agentsStatus').textContent='Step permission '+action+' failed: '+String(error.message||error);}
}
async function runAgentAction(runId,action){
  if(String(state.account?.role||'').toUpperCase()!=='OWNER'){
    $('agentsStatus').textContent='OWNER role required for workflow control actions';return;
  }
  const prompts={confirm:'Approve this orchestration?',execute:'Execute this workflow now?',retry:'Retry this failed workflow?',cancel:'Cancel this workflow?'};
  if(!window.confirm(prompts[action]||'Continue?'))return;
  const path='/v1/agents/orchestrations/'+encodeURIComponent(runId)+'/'+action;
  const body={};
  $('agentsStatus').textContent='Submitting '+action+' requestโ€ฆ';
  try{await request(path,{method:'POST',body:JSON.stringify(body)});await refreshAgentCenter();$('agentsStatus').textContent='Workflow '+action+' request completed';}
  catch(error){$('agentsStatus').textContent='Workflow '+action+' failed: '+String(error.message||error);}
}
async function loadAgentTimeline(runId){
  $('agentTimeline').textContent='Loading timelineโ€ฆ';
  try{
    const result=await request('/v1/agents/orchestrations/'+encodeURIComponent(runId)+'/timeline');
    const events=Array.isArray(result.events)?result.events:[];
    $('agentTimeline').textContent='';
    if(!events.length)agentCard($('agentTimeline'),'No timeline events','No events returned by the orchestration API','EMPTY');
    events.forEach(item=>agentCard($('agentTimeline'),item.event_type||item.title||'Event',String(item.run_status||item.status||'UNKNOWN')+' ยท '+String(item.step_id||'โ€”')+' ยท '+String(item.created_at||item.occurred_at||''),item.result||item.run_status||'EVENT'));
  }catch(error){agentCard($('agentTimeline'),'Timeline unavailable',String(error.message||error),'UNAVAILABLE');}
}

// Platform workspace navigation and responsive controls.
function setPlatformView(view,moduleName){
  let selected=view||'home';
  if(selected==='admin'&&String(state.account?.role||'').toUpperCase()!=='OWNER')selected='home';
  $('homeView').hidden=selected!=='home';
  $('chatView').hidden=selected!=='chat';
  $('registryView').hidden=selected!=='registry';
  if(selected==='plugins'&&String(state.account?.role||'').toUpperCase()!=='OWNER')selected='home';
  $('workspaceView').hidden=selected!=='workspace';
  $('agentsView').hidden=selected!=='agents';
  $('pluginView').hidden=selected!=='plugins';
  $('adminView').hidden=selected!=='admin';
  document.querySelectorAll('.nav-link').forEach(button=>button.classList.toggle('active',button.dataset.view===selected&&(!['registry','workspace','agents'].includes(selected)||button.dataset.module===moduleName)));
  $('pageTitle').textContent=selected==='home'?'Control Center':selected==='chat'?'Research Chat':selected==='admin'?'Admin Console':selected==='plugins'?'Plugin Center':selected==='agents'?'Agent Center':selected==='workspace'?(moduleName||'Workspace'):(moduleName||'Platform Directory');
  if(selected==='registry')$('registryTitle').textContent=moduleName||'Platform domains';
  document.body.classList.remove('focus-mode');
  if(selected==='chat')setChatWide(state.chatWide);else document.body.classList.remove('chat-wide-mode');
  $('sidebar').classList.remove('open');
  $('sidebarScrim').classList.remove('open');
  if(selected==='home')refreshControlCenter();
  if(selected==='workspace')refreshWorkspaceView(moduleName);
  if(selected==='registry')refreshRegistryView(moduleName);
  if(selected==='agents')refreshAgentCenter();
  if(selected==='plugins')refreshPluginCenter();
  if(selected==='admin')refreshAdminConsole();
}
document.querySelectorAll('.nav-link').forEach(button=>button.addEventListener('click',()=>{
  setPlatformView(button.dataset.view,button.dataset.module);
}));
$('returnChat').addEventListener('click',()=>setPlatformView('chat'));
$('refreshAdminConsole').addEventListener('click',refreshAdminConsole);
$('adminResourceType').addEventListener('change',renderAdminCreateFields);
$('adminCreateForm').addEventListener('submit',createAdminResource);
renderAdminCreateFields();

$('refreshControlCenter').addEventListener('click',refreshControlCenter);
$('workspaceRefresh').addEventListener('click',()=>refreshWorkspaceView($('workspaceTitle').textContent));
$('workspaceKnowledgeForm').addEventListener('submit',searchWorkspaceKnowledge);
$('workspaceKnowledgeNext').addEventListener('click',()=>{if(knowledgeNextCursor)searchWorkspaceKnowledge(null,knowledgeNextCursor)});
$('historyFilterForm').addEventListener('submit',event=>{event.preventDefault();historyNextCursor=null;refreshWorkspaceView('History & Activity')});
$('historyNextPage').addEventListener('click',()=>{if(historyNextCursor)refreshWorkspaceView('History & Activity',historyNextCursor)});
$('registryRefresh').addEventListener('click',()=>refreshRegistryView($('registryTitle').textContent));
$('agentsRefresh').addEventListener('click',()=>{agentNextCursor=null;refreshAgentCenter()});
$('agentRunFilters').addEventListener('submit',event=>{event.preventDefault();agentNextCursor=null;refreshAgentCenter()});
$('agentRunsNext').addEventListener('click',()=>{if(agentNextCursor)refreshAgentCenter(agentNextCursor)});
$('agentCreateForm').addEventListener('submit',createAgentRun);
$('homeStartResearch').addEventListener('click',()=>{setPlatformView('chat');$('prompt').focus()});
$('homeViewDirectory').addEventListener('click',()=>setPlatformView('registry'));
$('openSidebar').addEventListener('click',()=>{$('sidebar').classList.add('open');$('sidebarScrim').classList.add('open')});
$('closeSidebar').addEventListener('click',()=>{$('sidebar').classList.remove('open');$('sidebarScrim').classList.remove('open')});
$('sidebarScrim').addEventListener('click',()=>{$('sidebar').classList.remove('open');$('sidebarScrim').classList.remove('open')});
$('focusMode').addEventListener('click',()=>document.body.classList.toggle('focus-mode'));
$('chatLayoutToggle').addEventListener('click',()=>setChatWide(!state.chatWide));
restoreChatLayout();
$('clearConversation').addEventListener('click',()=>{
  if(state.sending)return;
  state.messages=[];
  $('messages').innerHTML='<div class="empty-state" id="welcomeState"><div class="welcome-mark">R</div><span class="eyebrow">YOUR RESEARCH DESK</span><h2>What are we solving today?</h2><p>เน€เธฃเธดเนเธกเธเธฒเธเธเธณเธ–เธฒเธกเธซเธฃเธทเธญเธเธฑเธเธซเธฒเธ—เธตเนเธ•เนเธญเธเธเธฒเธฃเธเนเธเธเธงเนเธฒ เนเธฅเนเธงเนเธซเน Research OS เธเนเธงเธขเธเธฑเธ”เนเธเธฃเธเธชเธฃเนเธฒเธเธเธฒเธฃเธ•เธฃเธงเธเธชเธญเธ</p></div>';
  $('researchTitle').textContent='เน€เธฃเธดเนเธกเธ•เนเธเธเธฒเธฃเธงเธดเธเธฑเธข';
  $('researchState').textContent='READY';
  persistChatHistory();
});
const promptInput=$('prompt');
promptInput.addEventListener('input',()=>{promptInput.style.height='auto';promptInput.style.height=Math.min(promptInput.scrollHeight,180)+'px'});
promptInput.addEventListener('keydown',event=>{
  if(event.key==='Enter'&&!event.shiftKey){event.preventDefault();$('researchForm').requestSubmit()}
});
document.querySelectorAll('[data-prompt]').forEach(button=>button.addEventListener('click',()=>{
  promptInput.value=button.dataset.prompt;
  promptInput.focus();
  promptInput.dispatchEvent(new Event('input'));
}));
const healthIndicator=$('health');
function updateConnection(ok,version){
  if(healthIndicator)healthIndicator.textContent=ok?(version||'ONLINE'):'OFFLINE';
  if($('homeApiStatus'))$('homeApiStatus').textContent=ok?'Online':'Offline';
  if($('homeApiDetail'))$('homeApiDetail').textContent=ok?(version||'Research OS API reachable'):'API endpoint unavailable';
  $('apiLabel').textContent=ok?'API connected':'API unavailable';
  $('apiDetail').textContent=ok?(version||'Research OS service online'):'Check API endpoint or network';
  $('apiDot').style.background=ok?'var(--good)':'var(--danger)';
  $('connectionText').textContent=ok?'API connected':'API offline';
  $('connectionDot').style.background=ok?'var(--good)':'var(--danger)';
}
request('/health').then(data=>updateConnection(true,data.version)).catch(()=>updateConnection(false));
setPlatformView('home');



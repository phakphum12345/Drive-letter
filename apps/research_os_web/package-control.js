(() => {
  const $ = (id) => document.getElementById(id);
  const state = { packages: [], selected: null, selectedFunction: null };
  const JOB_STATUS_FILTERS = new Set([
    "QUEUED", "ASSIGNED", "RUNNING", "RETRY_WAIT",
    "WAITING_FOR_LOCAL_AGENT", "COMPLETED", "FAILED", "CANCELLED"
  ]);
  const READ_ONLY_EXECUTORS = {
    "metrics.read": () => "/v1/observability/metrics",
    "jobs.list": (_jobId, status) => {
      if (!status) return "/api/v1/jobs?limit=50";
      if (!JOB_STATUS_FILTERS.has(status)) return null;
      return "/api/v1/jobs?limit=50&status=" + encodeURIComponent(status);
    },
    "agents.list": () => "/api/v1/agents?limit=50",
    "evidence.read": (jobId) => jobId ? "/api/v1/jobs/" + encodeURIComponent(jobId) + "/evidence?limit=100" : null,
    "job.lease.recover.preview": (jobId) => jobId ? "/api/v1/jobs/" + encodeURIComponent(jobId) + "/lease/recover/preview" : null,
    "provider.catalog": () => "/v1/providers",
    "provider.status": () => "/v1/ai/connections",
    "session.status": () => "/v1/auth/status",
    "audit.query": () => "/v1/control-center/audits?limit=50",
    "project.read": () => "/v1/projects",
    "workspace.list": () => "/v2/workspaces",
    "knowledge.search": (_jobId, _status, workspaceId, query) => workspaceId
      ? "/v2/workspaces/" + encodeURIComponent(workspaceId) + "/knowledge?q=" + encodeURIComponent(query || "") + "&page_size=25"
      : null,
    "health.read": () => "/health",
    "api.metadata.read": () => "/platform/v1/apis"
  };
  const labels = {
    EXECUTABLE_VERIFIED: "ตรวจสอบ Executor แล้ว",
    PARTIAL: "ทำงานได้บางส่วน",
    OBSERVE_ONLY: "อ่านอย่างเดียว",
    MISSING_EXECUTOR: "ยังไม่มี Executor",
    BLOCKED_EXTERNAL: "รอเงื่อนไขภายนอก",
    UNKNOWN: "ยังไม่มีหลักฐาน"
  };
  const safe = (value) => String(value ?? "");
  function node(tag, className, value) {
    const el = document.createElement(tag);
    if (className) el.className = className;
    if (value !== undefined) el.textContent = safe(value);
    return el;
  }
  function matches(item, query, status) {
    if (status && item.function_status !== status) return false;
    const haystack = [item.id,item.name,item.surface,item.authority,...(item.functions||[]),...(item.gaps||[])].join(" ").toLowerCase();
    return haystack.includes(query);
  }
  function renderList() {
    const query = $("search").value.trim().toLowerCase();
    const status = $("statusFilter").value;
    const filtered = state.packages.filter(item => matches(item, query, status));
    $("packageList").replaceChildren();
    $("summary").textContent = filtered.length + " / " + state.packages.length + " packages · read only";
    if (!filtered.length) {
      $("packageList").append(node("div","empty","ไม่พบ Package ที่ตรงกับเงื่อนไข"));
      return;
    }
    for (const item of filtered) {
      const button = node("button","package-card");
      button.type = "button";
      button.setAttribute("aria-pressed", String(state.selected === item.id));
      button.addEventListener("click", () => {
        state.selected = item.id;
        renderList();
        renderInspector(item);
      });
      const heading = node("div","card-heading");
      heading.append(node("strong","",item.name), node("span","status "+item.function_status.toLowerCase().replaceAll("_","-"),labels[item.function_status] || item.function_status));
      button.append(heading);
      button.append(node("code","package-id",item.id));
      button.append(node("p","card-meta",item.surface+" · "+item.page_status+" · "+item.functions.length+" functions"));
      button.append(node("p","card-gap",item.gaps.length ? item.gaps.length+" open gaps" : "No listed gaps"));
      $("packageList").append(button);
    }
  }
  function renderFunctionInspector(item, functionId) {
    state.selectedFunction = functionId;
    const panel = $("inspector");
    panel.replaceChildren();
    panel.append(node("p","eyebrow","FUNCTION INSPECTOR"));
    panel.append(node("h2","",functionId));
    panel.append(node("code","package-id",item.id));
    panel.append(node("p","muted","Package: "+item.name));
    const binding = (item.function_bindings || []).find(entry => entry.function_id === functionId);
    panel.append(node("div","readonly",functionId === "job.lease.recover"
      ? "MUTATION CONTROL — ต้อง Preview และยืนยันแยกขั้นตอน; stale preview ถูกปฏิเสธ"
      : "READ-ONLY REQUESTS ONLY — อนุญาตเฉพาะ GET ที่ผูก allowlist; mutation ถูกปิด"));
    const fields = binding ? [
      ["Function status",binding.status],
      ["Method / route",(binding.method || "UNKNOWN")+" "+(binding.route || "NOT_REGISTERED")],
      ["Executor",binding.executor || "NOT_REGISTERED"],
      ["Authorization",binding.authorization || "NOT_VERIFIED"],
      ["Input schema",binding.input_schema || "NOT_REGISTERED"],
      ["Output schema",binding.output_schema || "NOT_REGISTERED"],
      ["Approval",binding.approval || "NOT_VERIFIED"],
      ["Timeout / retry / idempotency",binding.timeout_retry || "NOT_REGISTERED"],
      ["Audit / evidence",binding.audit || "NOT_BOUND"]
    ] : [
      ["Function status","UNKNOWN"],
      ["Executor binding","NOT_REGISTERED"],
      ["Authorization / tenant scope","NOT_VERIFIED"],
      ["Input schema / validation","NOT_REGISTERED"],
      ["Output schema","NOT_REGISTERED"],
      ["Human approval / confirmation","NOT_VERIFIED"],
      ["Timeout / retry / idempotency","NOT_REGISTERED"],
      ["Audit / evidence binding","NOT_BOUND"]
    ];
    panel.append(node("h3","","Function contract"));
    for (const [label,value] of fields) {
      const row = node("div","function-contract-row");
      row.append(node("span","",label),node("code","contract-state",value));
      panel.append(row);
    }
    if (binding && binding.tests && binding.tests.length) {
      panel.append(node("h3","","Function-level test evidence"));
      for (const test of binding.tests) panel.append(node("code","test-ref",test));
    }
    if (binding && functionId === "job.lease.recover" && binding.method === "POST") {
      panel.append(node("h3","","PREVIEW → CONFIRM RECOVERY"));
      panel.append(node("p","muted","คำสั่งนี้จะเปลี่ยน Job เป็น FAILED และต้องตรวจ Preview ก่อนยืนยัน ไม่มีการ retry อัตโนมัติ"));
      const jobInput = document.createElement("input");
      jobInput.type = "text";
      jobInput.autocomplete = "off";
      jobInput.maxLength = 128;
      jobInput.placeholder = "Job ID";
      jobInput.setAttribute("aria-label","Job ID for lease recovery");
      panel.append(jobInput);
      const previewButton = node("button","back-package","Preview recovery");
      previewButton.type = "button";
      const confirmButton = node("button","back-package","Confirm recovery — mark FAILED");
      confirmButton.type = "button";
      confirmButton.disabled = true;
      const output = node("pre","function-result","ยังไม่ได้ตรวจสอบ Lease");
      let previewState = null;
      jobInput.addEventListener("input",() => {
        previewState = null;
        confirmButton.disabled = true;
        output.textContent = "Job ID เปลี่ยนแล้ว กรุณา Preview ใหม่ก่อนยืนยัน";
      });
      previewButton.addEventListener("click",() => previewLeaseRecovery(jobInput,previewButton,confirmButton,output,value => { previewState = value; }));
      confirmButton.addEventListener("click",() => confirmLeaseRecovery(previewState,confirmButton,output,() => {
        previewState = null;
        confirmButton.disabled = true;
      }));
      panel.append(previewButton,confirmButton,output);
    }
    if (binding && binding.status === "EXECUTABLE_VERIFIED" &&
        binding.method === "GET" && Object.prototype.hasOwnProperty.call(READ_ONLY_EXECUTORS,functionId)) {
      panel.append(node("h3","","READ-ONLY FUNCTION RUNNER"));
      panel.append(node("p","muted","เรียก API จริงด้วย Session ปัจจุบัน เฉพาะ GET ที่ระบุ allowlist ไม่มีการแก้ไขข้อมูล"));
      let jobInput = null;
      let statusInput = null;
      let workspaceInput = null;
      let queryInput = null;
      if (functionId === "evidence.read" || functionId === "job.lease.recover.preview") {
        jobInput = document.createElement("input");
        jobInput.type = "text";
        jobInput.autocomplete = "off";
        jobInput.maxLength = 128;
        jobInput.placeholder = "Job ID";
        jobInput.setAttribute("aria-label",functionId === "job.lease.recover.preview" ? "Job ID for lease recovery preview" : "Job ID for evidence read");
        panel.append(jobInput);
      }
      if (functionId === "knowledge.search") {
        panel.append(node("label","muted","Workspace ID"));
        workspaceInput = document.createElement("input");
        workspaceInput.type = "text";
        workspaceInput.autocomplete = "off";
        workspaceInput.maxLength = 128;
        workspaceInput.placeholder = "Workspace ID";
        workspaceInput.setAttribute("aria-label","Workspace ID for knowledge search");
        panel.append(workspaceInput);
        panel.append(node("label","muted","Search query (max 256 characters)"));
        queryInput = document.createElement("input");
        queryInput.type = "text";
        queryInput.autocomplete = "off";
        queryInput.maxLength = 256;
        queryInput.placeholder = "Search knowledge";
        queryInput.setAttribute("aria-label","Knowledge search query");
        panel.append(queryInput);
      }
      if (functionId === "jobs.list") {
        panel.append(node("label","muted","Filter by job status"));
        statusInput = document.createElement("select");
        statusInput.className = "function-status-filter";
        statusInput.setAttribute("aria-label","Job status filter");
        const options = [
          ["","All jobs"],["QUEUED","Queued"],["ASSIGNED","Assigned"],
          ["RUNNING","Running"],["RETRY_WAIT","Retry wait"],
          ["WAITING_FOR_LOCAL_AGENT","Waiting for Local Agent"],
          ["COMPLETED","Completed"],["FAILED","Failed / terminal"],["CANCELLED","Cancelled"]
        ];
        for (const [value,label] of options) {
          const option = document.createElement("option");
          option.value = value;
          option.textContent = label;
          statusInput.append(option);
        }
        panel.append(statusInput);
      }
      const run = node("button","back-package","Run read-only request");
      run.type = "button";
      const output = node("pre","function-result","ยังไม่ได้เรียก API");
      run.addEventListener("click",() => runReadOnlyFunction(functionId,jobInput,statusInput,workspaceInput,queryInput,run,output));
      panel.append(run,output);
    }
    panel.append(node("p","muted",binding
      ? (functionId === "job.lease.recover"
          ? "คำสั่งเปลี่ยนสถานะจะทำงานได้ต่อเมื่อ Preview ปัจจุบันผ่านและผู้ใช้ยืนยันในขั้นตอนที่สอง"
          : (binding.method === "GET" && Object.prototype.hasOwnProperty.call(READ_ONLY_EXECUTORS,functionId)
              ? "การเรียกนี้เป็น GET แบบอ่านอย่างเดียว ใช้ Session ปัจจุบัน และไม่เปลี่ยนแปลงข้อมูล"
              : "Executor binding มีหลักฐานจาก source และ tests แต่ไม่มีปุ่ม mutation ใน Inspector นี้"))
      : "สถานะ UNKNOWN หมายถึงยังไม่มีหลักฐานระดับ Function ที่ผูก Executor, สิทธิ์, schema และ evidence ครบถ้วน ไม่ได้แปลว่า API ต้นทางไม่มีอยู่"));
    const back = node("button","back-package","← กลับไปยัง Package");
    back.type = "button";
    back.addEventListener("click",() => {
      state.selectedFunction = null;
      renderInspector(item);
    });
    panel.append(back);
  }
  function renderInspector(item) {
    state.selectedFunction = null;
    const panel = $("inspector");
    panel.replaceChildren();
    panel.append(node("p","eyebrow","PACKAGE INSPECTOR"));
    panel.append(node("h2","",item.name));
    panel.append(node("code","package-id",item.id));
    panel.append(node("p","", "สถานะ: "+(labels[item.function_status] || item.function_status)));
    panel.append(node("p","muted","Authority: "+(item.authority || "ไม่ระบุ")));
    panel.append(node("div","readonly","READ ONLY — ไม่มีคำสั่ง Execute หรือ mutation ในหน้านี้"));
    panel.append(node("h3","","Functions"));
    const functions = item.functions || [];
    if (!functions.length) panel.append(node("p","muted","ยังไม่มี Function ที่ยืนยันได้"));
    for (const fn of functions) {
      const row = node("button","function-row");
      row.type = "button";
      const binding = (item.function_bindings || []).find(entry => entry.function_id === fn);
      row.append(node("code","",fn),node("span","small-status",(binding ? binding.status : "UNKNOWN")+" · inspect"));
      row.addEventListener("click",() => renderFunctionInspector(item,fn));
      panel.append(row);
    }
    panel.append(node("h3","","Open gaps"));
    if (!(item.gaps||[]).length) panel.append(node("p","muted","ไม่มีช่องว่างที่บันทึกไว้"));
    for (const gap of item.gaps || []) panel.append(node("li","gap-item",gap));
    panel.append(node("h3","","Test evidence"));
    if (!(item.tests||[]).length) panel.append(node("p","muted","ยังไม่มี test reference ที่ระบุ"));
    for (const test of item.tests || []) panel.append(node("code","test-ref",test));
    panel.append(node("p","muted","การแสดง Function ในรายการนี้ไม่ได้หมายความว่ามี API Executor พร้อมใช้งาน ต้องผ่าน authorization, schema validation, audit และ exact-SHA tests ก่อน"));
  }
  async function runReadOnlyFunction(functionId,jobInput,statusInput,workspaceInput,queryInput,button,output) {
    const buildPath = READ_ONLY_EXECUTORS[functionId];
    if (typeof buildPath !== "function") return;
    const jobId = jobInput ? jobInput.value.trim() : undefined;
    const workspaceId = workspaceInput ? workspaceInput.value.trim() : undefined;
    const searchQuery = queryInput ? queryInput.value : undefined;
    if (jobInput && !/^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/.test(jobId || "")) {
      output.textContent = "Job ID ต้องเป็นตัวอักษร ตัวเลข จุด ขีดกลาง หรือ underscore เท่านั้น";
      return;
    }
    if (workspaceInput && !/^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/.test(workspaceId || "")) {
      output.textContent = "Workspace ID ไม่ถูกต้อง";
      return;
    }
    if (queryInput && (searchQuery || "").length > 256) {
      output.textContent = "Search query ต้องไม่เกิน 256 ตัวอักษร";
      return;
    }
    const status = statusInput ? statusInput.value : undefined;
    if (status && !JOB_STATUS_FILTERS.has(status)) {
      output.textContent = "Job status อยู่นอก allowlist";
      return;
    }
    const path = buildPath(jobId,status,workspaceId,searchQuery);
    const workspacePath = path === "/v2/workspaces" ||
      /^\/v2\/workspaces\/[A-Za-z0-9%._~:-]{1,384}\/knowledge\?/.test(path || "");
    if (!path || (!/^\/api\/v1\/(jobs|agents)(\/|\?)/.test(path) && path !== "/v1/providers" && path !== "/v1/ai/connections" && path !== "/v1/auth/status" && path !== "/v1/control-center/audits?limit=50" && path !== "/v1/projects" && path !== "/v1/observability/metrics" && path !== "/health" && path !== "/platform/v1/apis" && !workspacePath) || path.includes("..")) {
      output.textContent = "คำขออยู่นอก allowlist";
      return;
    }
    button.disabled = true;
    button.textContent = "กำลังเรียก API…";
    output.textContent = "กำลังอ่านข้อมูลจาก API";
    const controller = typeof AbortController === "function" ? new AbortController() : null;
    const timeout = controller ? setTimeout(() => controller.abort(),15000) : null;
    try {
      const response = await fetch(path,{
        method:"GET",
        credentials:"same-origin",
        cache:"no-store",
        headers:{"Accept":"application/json"},
        ...(controller ? {signal:controller.signal} : {})
      });
      const contentType = response.headers.get("content-type") || "";
      if (!contentType.toLowerCase().includes("application/json")) {
        throw new Error("API did not return JSON (HTTP " + response.status + ")");
      }
      const payload = await response.json();
      const safePayload = JSON.stringify(payload,(key,value) =>
        /token|secret|credential|password|authorization/i.test(key) ? "[REDACTED]" : value,2);
      output.textContent = "HTTP " + response.status + "\n" + safePayload.slice(0,12000);
    } catch (error) {
      output.textContent = "API request failed: " + safe(error && error.name === "AbortError" ? "request timed out after 15 seconds" : error && error.message);
    } finally {
      if (timeout !== null) clearTimeout(timeout);
      button.disabled = false;
      button.textContent = "Run read-only request";
    }
  }
  function safeJson(payload) {
    return JSON.stringify(payload,(key,value) =>
      /token|secret|credential|password|authorization/i.test(key) ? "[REDACTED]" : value,2);
  }
  async function previewLeaseRecovery(input,previewButton,confirmButton,output,setPreview) {
    const jobId = input.value.trim();
    if (!/^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/.test(jobId)) {
      setPreview(null);
      confirmButton.disabled = true;
      output.textContent = "Job ID ไม่ถูกต้อง";
      return;
    }
    const path = "/api/v1/jobs/" + encodeURIComponent(jobId) + "/lease/recover/preview";
    previewButton.disabled = true;
    confirmButton.disabled = true;
    output.textContent = "กำลังตรวจสอบ Lease";
    const controller = typeof AbortController === "function" ? new AbortController() : null;
    const timeout = controller ? setTimeout(() => controller.abort(),15000) : null;
    try {
      const response = await fetch(path,{
        method:"GET",credentials:"same-origin",cache:"no-store",
        headers:{"Accept":"application/json"},
        ...(controller ? {signal:controller.signal} : {})
      });
      const contentType = response.headers.get("content-type") || "";
      if (!contentType.toLowerCase().includes("application/json")) throw new Error("API did not return JSON (HTTP " + response.status + ")");
      const payload = await response.json();
      if (!response.ok) throw new Error("HTTP " + response.status + ": " + safe(payload.error || "preview failed"));
      if (input.value.trim() !== jobId) {
        setPreview(null);
        output.textContent = "Job ID เปลี่ยนระหว่าง Preview กรุณาตรวจสอบรายการใหม่";
        return;
      }
      const preview = payload && payload.preview;
      if (!preview || preview.job_id !== jobId || preview.eligible !== true ||
          !/^[a-f0-9]{64}$/.test(preview.lease_fingerprint || "")) {
        setPreview(null);
        output.textContent = safeJson(preview || payload);
        return;
      }
      setPreview({jobId,leaseFingerprint:preview.lease_fingerprint});
      output.textContent = safeJson(preview) + "\n\nตรวจสอบแล้ว: ต้องกดยืนยันอีกครั้งเพื่อเปลี่ยนสถานะ Job";
      confirmButton.disabled = false;
    } catch (error) {
      setPreview(null);
      output.textContent = "Preview failed: " + safe(error && error.name === "AbortError" ? "request timed out after 15 seconds" : error && error.message);
    } finally {
      if (timeout !== null) clearTimeout(timeout);
      previewButton.disabled = false;
    }
  }
  async function confirmLeaseRecovery(preview,button,output,clearPreview) {
    if (!preview || !preview.jobId || !preview.leaseFingerprint) return;
    if (!window.confirm("ยืนยันเปลี่ยน Job " + preview.jobId + " เป็น FAILED หรือไม่? ระบบจะไม่ retry อัตโนมัติ")) return;
    button.disabled = true;
    output.textContent = "กำลังส่งคำสั่งยืนยันหนึ่งครั้ง";
    const controller = typeof AbortController === "function" ? new AbortController() : null;
    const timeout = controller ? setTimeout(() => controller.abort(),15000) : null;
    try {
      const response = await fetch("/api/v1/jobs/" + encodeURIComponent(preview.jobId) + "/lease/recover",{
        method:"POST",credentials:"same-origin",cache:"no-store",
        headers:{"Accept":"application/json","Content-Type":"application/json"},
        body:JSON.stringify({confirm:true,lease_fingerprint:preview.leaseFingerprint}),
        ...(controller ? {signal:controller.signal} : {})
      });
      const contentType = response.headers.get("content-type") || "";
      if (!contentType.toLowerCase().includes("application/json")) throw new Error("API did not return JSON (HTTP " + response.status + ")");
      const payload = await response.json();
      if (response.status === 409) {
        clearPreview();
        output.textContent = "Preview หมดอายุหรือสถานะเปลี่ยนแล้ว กรุณาโหลดข้อมูลและ Preview ใหม่\n" + safeJson(payload);
        return;
      }
      if (!response.ok) throw new Error("HTTP " + response.status + ": " + safe(payload.error || "recovery failed"));
      clearPreview();
      output.textContent = safeJson(payload) + "\n\nยืนยันสำเร็จ: ตรวจสอบ Audit และ Manual Review ก่อนดำเนินการต่อ";
    } catch (error) {
      clearPreview();
      output.textContent = "ผลการยืนยันยังไม่แน่ชัด: " + safe(error && error.name === "AbortError" ? "request timed out" : error && error.message) + ". กรุณา Refresh Job ก่อนส่งคำสั่งใหม่ ระบบจะไม่ retry ให้อัตโนมัติ";
    } finally {
      if (timeout !== null) clearTimeout(timeout);
      button.disabled = true;
    }
  }
  async function load() {
    try {
      const response = await fetch("/v1/control-center/packages", {headers:{"Accept":"application/json"},credentials:"same-origin"});
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.error || "HTTP "+response.status);
      if (payload.execution_enabled !== false || payload.authority !== "read_only_inventory" || !Array.isArray(payload.packages)) {
        throw new Error("API returned an unsupported inventory contract");
      }
      state.packages = payload.packages;
      renderList();
      if (state.packages.length) {
        const first = state.packages[0];
        state.selected = first.id;
        renderList();
        renderInspector(first);
      }
    } catch (error) {
      $("packageList").replaceChildren(node("div","empty error","โหลด Package Inventory ไม่สำเร็จ: "+error.message));
      $("summary").textContent = "API unavailable";
    }
  }
  $("search").addEventListener("input",renderList);
  $("statusFilter").addEventListener("change",renderList);
  load();
})();

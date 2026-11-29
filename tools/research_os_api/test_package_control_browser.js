"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

class Element {
  constructor(tag) {
    this.tagName = tag.toUpperCase();
    this.children = [];
    this.attributes = {};
    this.listeners = {};
    this.className = "";
    this.textContent = "";
    this.value = "";
    this.disabled = false;
    this.type = "";
  }
  append(...items) { this.children.push(...items); }
  replaceChildren(...items) { this.children = [...items]; }
  addEventListener(name, callback) { this.listeners[name] = callback; }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  dispatch(name) { if (this.listeners[name]) this.listeners[name](); }
  click() { if (!this.disabled && this.listeners.click) this.listeners.click(); }
}
const roots = {
  search: new Element("input"),
  statusFilter: new Element("select"),
  packageList: new Element("div"),
  summary: new Element("div"),
  inspector: new Element("section")
};
function walk(node, predicate, found = []) {
  if (predicate(node)) found.push(node);
  for (const child of node.children || []) walk(child, predicate, found);
  return found;
}
const document = {
  getElementById(id) { return roots[id]; },
  createElement(tag) { return new Element(tag); }
};
const calls = [];
const packagePayload = {
  execution_enabled: false,
  authority: "read_only_inventory",
  packages: [{
    id: "web.control_center",
    name: "Web Control Center",
    surface: "web",
    page_status: "EXISTING_PARTIAL",
    function_status: "PARTIAL",
    authority: "Research OS API",
    functions: ["evidence.read", "job.lease.recover.preview", "job.lease.recover", "chat.generate", "jobs.list"],
    gaps: [],
    tests: [],
    function_bindings: [{
      function_id: "evidence.read",
      status: "EXECUTABLE_VERIFIED",
      method: "GET",
      route: "/api/v1/jobs/{job_id}/evidence?limit={1..250}",
      executor: "test executor",
      authorization: "owner-scoped",
      input_schema: "job id",
      output_schema: "evidence",
      approval: "read only",
      timeout_retry: "bounded",
      audit: "append only",
      tests: ["test_evidence_read"]
    },
    {
      function_id: "jobs.list",
      status: "EXECUTABLE_VERIFIED",
      method: "GET",
      route: "/api/v1/jobs?limit={1..100}&status={optional}",
      executor: "owner-scoped paginated job list",
      authorization: "owner-scoped",
      input_schema: "optional allowlisted job status",
      output_schema: "job page with has_more",
      approval: "read only",
      timeout_retry: "bounded",
      audit: "read only",
      tests: ["test_jobs_list_supports_bounded_pagination_and_status_filter"]
    },
    {
      function_id: "job.lease.recover.preview",
      status: "EXECUTABLE_VERIFIED",
      method: "GET",
      route: "/api/v1/jobs/{job_id}/lease/recover/preview",
      executor: "test preview executor",
      authorization: "owner-scoped",
      input_schema: "job id",
      output_schema: "preview",
      approval: "read only",
      timeout_retry: "bounded",
      audit: "read only",
      tests: ["test_lease_preview"]
    },
    {
      function_id: "job.lease.recover",
      status: "EXECUTABLE_VERIFIED",
      method: "POST",
      route: "/api/v1/jobs/{job_id}/lease/recover",
      executor: "test mutation executor",
      authorization: "owner-scoped",
      input_schema: "explicit confirm and lease fingerprint",
      output_schema: "job FAILED and audit appended",
      approval: "preview then explicit confirmation",
      timeout_retry: "single attempt; no automatic retry",
      audit: "atomic recovery audit",
      tests: ["test_lease_recovery"]
    }]
  }, {
    id: "providers.ai",
    name: "AI Providers",
    surface: "api",
    page_status: "EXISTING_PARTIAL",
    function_status: "PARTIAL",
    authority: "Research OS API",
    functions: ["provider.status"],
    gaps: [],
    tests: [],
    function_bindings: [{
      function_id: "provider.status",
      status: "EXECUTABLE_VERIFIED",
      method: "GET",
      route: "/v1/ai/connections",
      executor: "test provider status executor",
      authorization: "read-only configuration status",
      input_schema: "none",
      output_schema: "secret-safe provider readiness",
      approval: "read only",
      timeout_retry: "bounded",
      audit: "read only",
      tests: ["test_provider_status"]
    }]
  }, {
    id: "observability",
    name: "Logs, Metrics and Diagnostics",
    surface: "api",
    page_status: "EXISTING_PARTIAL",
    function_status: "PARTIAL",
    authority: "Research OS API",
    functions: ["health.read", "metrics.read"],
    gaps: ["traces", "alert delivery", "durable metrics retention"],
    tests: [],
    function_bindings: [{
      function_id: "metrics.read",
      status: "EXECUTABLE_VERIFIED",
      method: "GET",
      route: "/v1/observability/metrics",
      executor: "owner-only process metrics endpoint",
      authorization: "signed owner session required",
      input_schema: "none",
      output_schema: "process-local request counters and uptime",
      approval: "read only",
      timeout_retry: "single bounded request",
      audit: "structured request event",
      tests: ["test_metrics_endpoint_requires_owner_and_exposes_redacted_process_metrics"]
    }]
  }, {
    id: "projects.files",
    name: "Projects and Files",
    surface: "cross_platform",
    page_status: "EXISTING_PARTIAL",
    function_status: "PARTIAL",
    authority: "Workspace and Project APIs",
    functions: ["workspace.list","knowledge.search"],
    gaps: [],
    tests: [],
    function_bindings: [{
      function_id: "workspace.list",
      status: "EXECUTABLE_VERIFIED",
      method: "GET",
      route: "/v2/workspaces",
      executor: "owner-scoped workspace list",
      authorization: "verified session owner scope",
      input_schema: "none",
      output_schema: "workspace catalog",
      approval: "read only",
      timeout_retry: "single bounded request",
      audit: "correlated workspace access event",
      tests: ["test_workspace_access_audit_is_correlated_pseudonymous_and_content_free"]
    }, {
      function_id: "knowledge.search",
      status: "EXECUTABLE_VERIFIED",
      method: "GET",
      route: "/v2/workspaces/{workspace_id}/knowledge",
      executor: "owner-scoped knowledge search",
      authorization: "verified session owner scope",
      input_schema: "workspace id and bounded query",
      output_schema: "knowledge page",
      approval: "read only",
      timeout_retry: "bounded page",
      audit: "correlated workspace access event",
      tests: ["test_workspace_access_audit_is_correlated_pseudonymous_and_content_free"]
    }]
  }]
};
let apiMode = "success";
async function fetchMock(url, options = {}) {
  calls.push({url, options});
  if (url === "/v1/control-center/packages") {
    return {ok:true,status:200,json:async()=>packagePayload};
  }
  if (url === "/v2/workspaces") {
    return {ok:true,status:200,headers:{get:()=>"application/json"},json:async()=>({workspaces:[{workspace_id:"ws-one",name:"Workspace One"}],count:1})};
  }
  if (url.startsWith("/v2/workspaces/") && url.includes("/knowledge?")) {
    return {ok:true,status:200,headers:{get:()=>"application/json"},json:async()=>({workspace_id:"ws-one",items:[{record_id:"record-1",title:"Evidence",content:"safe result"}],page:{page_size:25,returned:1,next_cursor:null}})};
  }
  if (apiMode === "html") {
    return {ok:false,status:401,headers:{get:()=>"text/html"},json:async()=>({})};
  }
  if (url === "/v1/ai/connections") {
    return {
      ok:true,status:200,
      headers:{get:()=>"application/json; charset=utf-8"},
      json:async()=>({providers:[{provider:"gemini",state:"NOT_CONNECTED",api_fallback_available:false,secret_exposed:false}]})
    };
  }
  if (url.includes("/lease/recover/preview")) {
    return {
      ok:true,status:200,
      headers:{get:()=>"application/json; charset=utf-8"},
      json:async()=>({preview:{job_id:"job-123",eligible:true,lease_fingerprint:"f".repeat(64),automatic_retry:false}})
    };
  }
  if (url.endsWith("/lease/recover") && options.method === "POST") {
    return {
      ok:true,status:200,
      headers:{get:()=>"application/json; charset=utf-8"},
      json:async()=>({job:{job_id:"job-123",status:"FAILED"},recovery_audit_appended:true,automatic_retry:false})
    };
  }
  return {
    ok:true,status:200,
    headers:{get:()=>"application/json; charset=utf-8"},
    json:async()=>({
      evidence:[{event_type:"job.completed",["api" + "_token"]:"do-not-show",nested:{["pass" + "word"]:"do-not-show-either"},message:"<img src=x onerror=alert(1)>"}]
    })
  };
}
const source = fs.readFileSync(process.argv[2], "utf8");
const confirmations = [];
vm.runInNewContext(source, {document, fetch:fetchMock, console, window:{confirm:message => { confirmations.push(message); return true; }}, AbortController, setTimeout, clearTimeout, encodeURIComponent, String, Object, Array, JSON, Error});
const tick = () => new Promise(resolve => setImmediate(resolve));
(async () => {
  await tick();
  assert.equal(calls[0].url, "/v1/control-center/packages");
  const packageCard = walk(roots.packageList, el => el.className === "package-card")[0];
  assert.ok(packageCard, "package card rendered");
  packageCard.click();
  const functionRow = walk(roots.inspector, el => el.className === "function-row")[0];
  assert.ok(functionRow, "function row rendered");
  functionRow.click();
  const jobInput = walk(roots.inspector, el => el.tagName === "INPUT")[0];
  const runButton = walk(roots.inspector, el => el.tagName === "BUTTON" && el.textContent === "Run read-only request")[0];
  const output = walk(roots.inspector, el => el.className === "function-result")[0];
  assert.ok(jobInput && runButton && output, "read-only runner rendered");
  const countBeforeInvalid = calls.length;
  jobInput.value = "../foreign";
  runButton.click();
  assert.equal(calls.length, countBeforeInvalid, "invalid job id must not reach fetch");
  assert.match(output.textContent, /Job ID/);
  jobInput.value = "job:one_1";
  runButton.click();
  await tick();
  await tick();
  const request = calls.at(-1);
  assert.equal(request.url, "/api/v1/jobs/job%3Aone_1/evidence?limit=100");
  assert.equal(request.options.method, "GET");
  assert.equal(request.options.credentials, "same-origin");
  assert.equal(request.options.cache, "no-store");
  assert.match(output.textContent, /HTTP 200/);
  assert.match(output.textContent, /\[REDACTED\]/);
  assert.doesNotMatch(output.textContent, /do-not-show/);
  assert.match(output.textContent, /<img src=x onerror=alert\(1\)>/, "untrusted text remains plain text");
  assert.equal(request.options.method, "GET", "runner must never issue a mutation method");

  apiMode = "html";
  runButton.click();
  await tick();
  await tick();
  assert.match(output.textContent, /did not return JSON/);
  assert.equal(calls.at(-1).options.method, "GET");

  apiMode = "success";
  const back = walk(roots.inspector, el => el.tagName === "BUTTON" && el.textContent.includes("กลับไปยัง Package"))[0];
  assert.ok(back, "back to package control");
  back.click();
  const previewRow = walk(roots.inspector, el => el.className === "function-row")
    .find(el => el.children[0] && el.children[0].textContent === "job.lease.recover.preview");
  assert.ok(previewRow, "lease preview function rendered");
  previewRow.click();
  const previewInput = walk(roots.inspector, el => el.tagName === "INPUT")[0];
  const previewRun = walk(roots.inspector, el => el.tagName === "BUTTON" && el.textContent === "Run read-only request")[0];
  previewInput.value = "job-123";
  previewRun.click();
  await tick();
  await tick();
  assert.equal(calls.at(-1).url, "/api/v1/jobs/job-123/lease/recover/preview");
  assert.equal(calls.at(-1).options.method, "GET");
  assert.match(walk(roots.inspector, el => el.className === "function-result")[0].textContent, /lease_fingerprint/);

  const backToPackage = walk(roots.inspector, el => el.tagName === "BUTTON" && el.textContent.includes("กลับไปยัง Package"))[0];
  backToPackage.click();
  const recoverRow = walk(roots.inspector, el => el.className === "function-row")
    .find(el => el.children[0] && el.children[0].textContent === "job.lease.recover");
  assert.ok(recoverRow, "mutation function rendered for preview-first flow");
  recoverRow.click();
  const recoveryInput = walk(roots.inspector, el => el.tagName === "INPUT")[0];
  const previewButton = walk(roots.inspector, el => el.tagName === "BUTTON" && el.textContent === "Preview recovery")[0];
  const confirmButton = walk(roots.inspector, el => el.tagName === "BUTTON" && el.textContent.includes("Confirm recovery"))[0];
  assert.ok(previewButton && confirmButton && confirmButton.disabled);
  recoveryInput.value = "job-123";
  previewButton.click();
  await tick();
  await tick();
  assert.equal(confirmButton.disabled, false, "confirmation is enabled only after eligible preview");
  recoveryInput.value = "job-456";
  recoveryInput.dispatch("input");
  assert.equal(confirmButton.disabled, true, "changing Job ID invalidates the previous preview");
  const beforeStaleConfirm = calls.length;
  confirmButton.click();
  await tick();
  assert.equal(calls.length, beforeStaleConfirm, "stale preview cannot be confirmed after Job ID changes");
  recoveryInput.value = "job-123";
  previewButton.click();
  await tick();
  await tick();
  assert.equal(confirmButton.disabled, false, "a fresh preview re-enables confirmation");
  confirmButton.click();
  await tick();
  await tick();
  const mutation = calls.at(-1);
  assert.equal(mutation.url, "/api/v1/jobs/job-123/lease/recover");
  assert.equal(mutation.options.method, "POST");
  assert.equal(mutation.options.credentials, "same-origin");
  assert.deepEqual(JSON.parse(mutation.options.body), {confirm:true,lease_fingerprint:"f".repeat(64)});
  assert.equal(confirmations.length, 1, "explicit user confirmation dialog shown");
  assert.match(walk(roots.inspector, el => el.className === "function-result")[0].textContent, /ยืนยันสำเร็จ/);

  const returnAfterRecovery = walk(roots.inspector, el => el.tagName === "BUTTON" && el.textContent.includes("กลับไปยัง Package"))[0];
  returnAfterRecovery.click();
  const unknownRow = walk(roots.inspector, el => el.className === "function-row")
    .find(el => el.children[0] && el.children[0].textContent === "chat.generate");
  assert.ok(unknownRow, "unbound function remains visible for inspection");
  unknownRow.click();
  assert.ok(walk(roots.inspector, el => el.className === "contract-state").some(el => el.textContent === "UNKNOWN"));
  assert.equal(walk(roots.inspector, el => el.tagName === "BUTTON" && (el.textContent === "Run read-only request" || el.textContent === "Preview recovery")).length, 0,
    "unknown function must not receive an execution control");


  const backForJobs = walk(roots.inspector, el => el.tagName === "BUTTON" && el.textContent.includes("กลับไปยัง Package"))[0];
  backForJobs.click();
  const jobsRow = walk(roots.inspector, el => el.className === "function-row")
    .find(el => el.children[0] && el.children[0].textContent === "jobs.list");
  assert.ok(jobsRow, "jobs.list function rendered");
  jobsRow.click();
  const jobStatus = walk(roots.inspector, el => el.tagName === "SELECT")[0];
  const jobsRun = walk(roots.inspector, el => el.tagName === "BUTTON" && el.textContent === "Run read-only request")[0];
  const jobsOutput = walk(roots.inspector, el => el.className === "function-result")[0];
  assert.ok(jobStatus && jobsRun && jobsOutput, "job status filter rendered");
  jobStatus.value = "UNTRUSTED";
  const beforeInvalidStatus = calls.length;
  jobsRun.click();
  assert.equal(calls.length, beforeInvalidStatus, "unlisted job status must not reach fetch");
  assert.match(jobsOutput.textContent, /allowlist/);
  jobStatus.value = "FAILED";
  jobsRun.click();
  await tick();
  await tick();
  assert.equal(calls.at(-1).url, "/api/v1/jobs?limit=50&status=FAILED");
  assert.equal(calls.at(-1).options.method, "GET");
  assert.equal(calls.at(-1).options.credentials, "same-origin");
  assert.match(jobsOutput.textContent, /HTTP 200/);

  const backToPackages = walk(roots.inspector, el => el.tagName === "BUTTON" && el.textContent.includes("กลับไปยัง Package"))[0];
  backToPackages.click();
  const providerCard = walk(roots.packageList, el => el.className === "package-card")[1];
  assert.ok(providerCard, "AI Providers package card rendered");
  providerCard.click();
  const providerRow = walk(roots.inspector, el => el.className === "function-row")
    .find(el => el.children[0] && el.children[0].textContent === "provider.status");
  assert.ok(providerRow, "provider status function rendered");
  providerRow.click();
  const providerRun = walk(roots.inspector, el => el.tagName === "BUTTON" && el.textContent === "Run read-only request")[0];
  const providerOutput = walk(roots.inspector, el => el.className === "function-result")[0];
  assert.ok(providerRun && providerOutput, "provider status read-only executor rendered");
  providerRun.click();
  await tick();
  await tick();
  assert.equal(calls.at(-1).url, "/v1/ai/connections");
  assert.equal(calls.at(-1).options.method, "GET");
  assert.equal(calls.at(-1).options.credentials, "same-origin");
  assert.match(providerOutput.textContent, /api_fallback_available/);
  assert.match(providerOutput.textContent, /false/);

  const backFromProvider = walk(roots.inspector, el => el.tagName === "BUTTON" && el.textContent.includes("กลับไปยัง Package"))[0];
  backFromProvider.click();
  const observabilityCard = walk(roots.packageList, el => el.className === "package-card")
    .find(el => el.children.some(child => child.className === "package-id" && child.textContent === "observability"));
  assert.ok(observabilityCard, "Observability package card rendered");
  observabilityCard.click();
  const metricsRow = walk(roots.inspector, el => el.className === "function-row")
    .find(el => el.children[0] && el.children[0].textContent === "metrics.read");
  assert.ok(metricsRow, "metrics.read function rendered");
  metricsRow.click();
  const metricsRun = walk(roots.inspector, el => el.tagName === "BUTTON" && el.textContent === "Run read-only request")[0];
  const metricsOutput = walk(roots.inspector, el => el.className === "function-result")[0];
  assert.ok(metricsRun && metricsOutput, "metrics read-only runner rendered");
  metricsRun.click();
  await tick();
  await tick();
  assert.equal(calls.at(-1).url, "/v1/observability/metrics");
  assert.equal(calls.at(-1).options.method, "GET");
  assert.equal(calls.at(-1).options.credentials, "same-origin");
  assert.match(metricsOutput.textContent, /HTTP 200/);

  const backToProjects = walk(roots.inspector, el => el.tagName === "BUTTON" && el.textContent.includes("กลับไปยัง Package"))[0];
  backToProjects.click();
  const projectsCard = walk(roots.packageList, el => el.className === "package-card")
    .find(el => el.children.some(child => child.className === "package-id" && child.textContent === "projects.files"));
  assert.ok(projectsCard, "Projects and Files package rendered");
  projectsCard.click();
  const workspaceRow = walk(roots.inspector, el => el.className === "function-row")
    .find(el => el.children[0] && el.children[0].textContent === "workspace.list");
  assert.ok(workspaceRow, "workspace.list function rendered");
  workspaceRow.click();
  const workspaceRun = walk(roots.inspector, el => el.tagName === "BUTTON" && el.textContent === "Run read-only request")[0];
  assert.ok(workspaceRun, "workspace catalog read-only runner rendered");
  workspaceRun.click();
  await tick();
  await tick();
  assert.equal(calls.at(-1).url, "/v2/workspaces");
  assert.equal(calls.at(-1).options.method, "GET");

  const backForSearch = walk(roots.inspector, el => el.tagName === "BUTTON" && el.textContent.includes("กลับไปยัง Package"))[0];
  backForSearch.click();
  const searchRow = walk(roots.inspector, el => el.className === "function-row")
    .find(el => el.children[0] && el.children[0].textContent === "knowledge.search");
  assert.ok(searchRow, "knowledge.search function rendered");
  searchRow.click();
  const workspaceIdInput = walk(roots.inspector, el => el.tagName === "INPUT")
    .find(el => el.attributes["aria-label"] === "Workspace ID for knowledge search");
  const knowledgeQueryInput = walk(roots.inspector, el => el.tagName === "INPUT")
    .find(el => el.attributes["aria-label"] === "Knowledge search query");
  const knowledgeRun = walk(roots.inspector, el => el.tagName === "BUTTON" && el.textContent === "Run read-only request")[0];
  const knowledgeOutput = walk(roots.inspector, el => el.className === "function-result")[0];
  assert.ok(workspaceIdInput && knowledgeQueryInput && knowledgeRun && knowledgeOutput);
  workspaceIdInput.value = "../foreign";
  knowledgeQueryInput.value = "sensitive";
  const beforeBadWorkspace = calls.length;
  knowledgeRun.click();
  assert.equal(calls.length, beforeBadWorkspace, "invalid workspace id must not reach fetch");
  assert.match(knowledgeOutput.textContent, /Workspace ID/);
  workspaceIdInput.value = "ws-one";
  knowledgeQueryInput.value = "architecture evidence";
  knowledgeRun.click();
  await tick();
  await tick();
  assert.equal(calls.at(-1).url, "/v2/workspaces/ws-one/knowledge?q=architecture%20evidence&page_size=25");
  assert.equal(calls.at(-1).options.method, "GET");
  assert.equal(calls.at(-1).options.credentials, "same-origin");
  assert.equal(calls.at(-1).options.cache, "no-store");
  assert.match(knowledgeOutput.textContent, /HTTP 200/);
  knowledgeQueryInput.value = "x".repeat(257);
  const beforeLongQuery = calls.length;
  knowledgeRun.click();
  assert.equal(calls.length, beforeLongQuery, "oversized query must not reach fetch");
  assert.match(knowledgeOutput.textContent, /256/);
  process.stdout.write("Package Control Function Runner DOM harness: PASS\n");
})().catch(error => {
  process.stderr.write(String(error.stack || error) + "\n");
  process.exitCode = 1;
});

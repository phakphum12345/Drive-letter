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
  click() { if (this.listeners.click) this.listeners.click(); }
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
    functions: ["evidence.read", "job.lease.recover.preview"],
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
    }]
  }]
};
let apiMode = "success";
async function fetchMock(url, options = {}) {
  calls.push({url, options});
  if (url === "/v1/control-center/packages") {
    return {ok:true,status:200,json:async()=>packagePayload};
  }
  if (apiMode === "html") {
    return {ok:false,status:401,headers:{get:()=>"text/html"},json:async()=>({})};
  }
  if (url.includes("/lease/recover/preview")) {
    return {
      ok:true,status:200,
      headers:{get:()=>"application/json; charset=utf-8"},
      json:async()=>({preview:{eligible:true,lease_fingerprint:"f".repeat(64),automatic_retry:false}})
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
vm.runInNewContext(source, {document, fetch:fetchMock, console, AbortController, setTimeout, clearTimeout, encodeURIComponent, String, Object, Array, JSON, Error});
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
  process.stdout.write("Package Control Function Runner DOM harness: PASS\n");
})().catch(error => {
  process.stderr.write(String(error.stack || error) + "\n");
  process.exitCode = 1;
});

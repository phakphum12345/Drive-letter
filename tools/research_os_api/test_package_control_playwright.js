"use strict";
const assert = require("node:assert/strict");
const {spawn, execFileSync} = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const {chromium} = require("playwright");

const repoRoot = path.resolve(__dirname, "../..");
const apiRoot = path.join(repoRoot, "tools", "research_os_api");
const tempRoot = fs.mkdtempSync(path.join(os.tmpdir(), "research-os-package-browser-"));
const testSigningKey = "isolated-browser-e2e-session-key-not-for-production";
const env = {
  ...process.env,
  RESEARCH_OS_SESSION_SECRET: testSigningKey,
  RESEARCH_OS_DATA_DIR: path.join(tempRoot, "data"),
  RESEARCH_OS_V3_DATA_DIR: path.join(tempRoot, "v3-data"),
  RESEARCH_OS_PROVIDER: "mock",
  RESEARCH_OS_API_HOST: "127.0.0.1",
  PYTHONPATH: apiRoot + path.delimiter + repoRoot
};

let server;
let browser;
let serverStderr = "";
function waitForServer(processHandle) {
  return new Promise((resolve, reject) => {
    let output = "";
    const timeout = setTimeout(() => reject(new Error("Research OS API did not start within 30 seconds\n" + output + serverStderr)), 30000);
    processHandle.stdout.on("data", chunk => {
      output += chunk.toString();
      const match = output.match(/Research OS listening on http:\/\/127\.0\.0\.1:(\d+)/);
      if (match) {
        clearTimeout(timeout);
        resolve("http://127.0.0.1:" + match[1]);
      }
    });
    processHandle.stderr.on("data", chunk => { serverStderr += chunk.toString(); });
    processHandle.on("exit", code => {
      clearTimeout(timeout);
      reject(new Error("Research OS API exited before readiness: " + code + "\n" + output + serverStderr));
    });
  });
}

(async () => {
  try {
    server = spawn("python", [
      path.join(apiRoot, "server.py"),
      "--host", "127.0.0.1",
      "--port", "0"
    ], {cwd:repoRoot, env, stdio:["ignore","pipe","pipe"]});
    const baseUrl = await waitForServer(server);
    const token = execFileSync("python", [
      "-c",
      "from auth_session import issue_session; print(issue_session({'user_id':'browser-user','email':'browser@example.test','role':'USER'}))"
    ], {cwd:apiRoot, env, encoding:"utf8"}).trim();
    const ownerToken = execFileSync("python", [
      "-c",
      "from auth_session import issue_session; print(issue_session({'user_id':'browser-owner','email':'owner@example.test','role':'OWNER'}))"
    ], {cwd:apiRoot, env, encoding:"utf8"}).trim();
    assert.ok(token.includes(".") && ownerToken.includes("."), "synthetic user and owner sessions issued");

    browser = await chromium.launch({headless:true});
    const context = await browser.newContext();
    await context.addCookies([{
      name:"research_os_session",
      value:token,
      url:baseUrl,
      httpOnly:true,
      secure:false,
      sameSite:"Lax"
    }]);
    const page = await context.newPage();
    const pageErrors = [];
    page.on("pageerror", error => pageErrors.push(error.message));

    await page.goto(baseUrl + "/packages", {waitUntil:"networkidle"});
    await page.waitForFunction(() => document.querySelectorAll(".package-card").length > 0);
    assert.match(await page.locator("h1").innerText(), /Package & Function Control/);

    await page.locator("#search").fill("no-such-package-filter-value");
    assert.match(await page.locator("#packageList").innerText(), /ไม่พบ Package/);
    await page.locator("#search").fill("");
    await page.locator("#statusFilter").selectOption("MISSING_EXECUTOR");
    assert.ok(await page.locator(".package-card").count() > 0,"status filter returns missing-executor packages");
    await page.locator("#statusFilter").selectOption("");

    await page.locator("#search").fill("web.control_center");
    await page.locator(".package-card").filter({hasText:"Web Control Center"}).click();
    await page.locator(".function-row").filter({hasText:"jobs.list"}).click();
    await page.getByRole("button", {name:"Run read-only request"}).click();
    await page.waitForFunction(() => {
      const output = document.querySelector(".function-result");
      return output && output.textContent.includes("HTTP 200");
    });
    assert.match(await page.locator(".function-result").innerText(), /jobs/);

    await page.locator("#search").fill("identity.sessions");
    await page.locator(".package-card").filter({hasText:"Identity and Sessions"}).click();
    await page.locator('.function-row:has(code:text-is("session.status"))').click();
    await page.getByRole("button", {name:"Run read-only request"}).click();
    await page.waitForFunction(() => document.querySelector(".function-result")?.textContent.includes("HTTP 200"));
    const signedInStatus = await page.locator(".function-result").innerText();
    assert.match(signedInStatus,/browser-user/);
    assert.match(signedInStatus,/connected/);
    assert.doesNotMatch(signedInStatus,/research_os_session|session_token/i);

    await page.locator("#search").fill("evidence.audit");
    await page.locator(".package-card").filter({hasText:"Evidence and Audit"}).click();
    await page.locator('.function-row:has(code:text-is("audit.query"))').click();
    await page.getByRole("button", {name:"Run read-only request"}).click();
    await page.waitForFunction(() => document.querySelector(".function-result")?.textContent.includes("HTTP 200"));
    const auditResult = await page.locator(".function-result").innerText();
    assert.match(auditResult,/audits/);
    assert.match(auditResult,/persisted/);

    await page.locator("#search").fill("api.management");
    await page.locator(".package-card").filter({hasText:"API Management"}).click();
    await page.locator('.function-row:has(code:text-is("api.metadata.read"))').click();
    await page.getByRole("button", {name:"Run read-only request"}).click();
    await page.waitForFunction(() => document.querySelector(".function-result")?.textContent.includes("HTTP 403"));
    assert.match(await page.locator(".function-result").innerText(),/HTTP 403/);

    const ownerContext = await browser.newContext();
    await ownerContext.addCookies([{
      name:"research_os_session",
      value:ownerToken,
      url:baseUrl,
      httpOnly:true,
      secure:false,
      sameSite:"Lax"
    }]);
    const ownerPage = await ownerContext.newPage();
    ownerPage.on("pageerror", error => pageErrors.push(error.message));
    await ownerPage.goto(baseUrl + "/packages", {waitUntil:"networkidle"});
    await ownerPage.locator("#search").fill("api.management");
    await ownerPage.locator(".package-card").filter({hasText:"API Management"}).click();
    await ownerPage.locator('.function-row:has(code:text-is("api.metadata.read"))').click();
    await ownerPage.getByRole("button", {name:"Run read-only request"}).click();
    await ownerPage.waitForFunction(() => document.querySelector(".function-result")?.textContent.includes("HTTP 200"));
    const apiMetadata = await ownerPage.locator(".function-result").innerText();
    assert.match(apiMetadata,/items/);
    assert.doesNotMatch(apiMetadata,/api_key|secret|credential/i);
    await ownerContext.close();

    const publicContext = await browser.newContext();
    const publicPage = await publicContext.newPage();
    publicPage.on("pageerror", error => pageErrors.push(error.message));
    await publicPage.goto(baseUrl + "/packages", {waitUntil:"networkidle"});
    await publicPage.locator("#search").fill("providers.ai");
    await publicPage.locator(".package-card").filter({hasText:"AI Providers and Routing"}).click();
    await publicPage.locator('.function-row:has(code:text-is("provider.catalog"))').click();
    await publicPage.getByRole("button", {name:"Run read-only request"}).click();
    await publicPage.waitForFunction(() => document.querySelector(".function-result")?.textContent.includes("HTTP 200"));
    const providerCatalog = await publicPage.locator(".function-result").innerText();
    assert.match(providerCatalog,/gemini/);
    assert.doesNotMatch(providerCatalog,/GEMINI_API_KEY|api_key|credential/i);

    await publicPage.locator("#search").fill("projects.files");
    await publicPage.locator(".package-card").filter({hasText:"Projects and Files"}).click();
    await publicPage.locator('.function-row:has(code:text-is("project.read"))').click();
    await publicPage.getByRole("button", {name:"Run read-only request"}).click();
    await publicPage.waitForFunction(() => document.querySelector(".function-result")?.textContent.includes("HTTP 200"));
    const projectCatalog = await publicPage.locator(".function-result").innerText();
    assert.match(projectCatalog,/projects/);
    assert.doesNotMatch(projectCatalog,/api_key|credential|password/i);

    await publicPage.locator("#search").fill("observability");
    await publicPage.locator(".package-card").filter({hasText:"Logs, Metrics and Diagnostics"}).click();
    await publicPage.locator('.function-row:has(code:text-is("health.read"))').click();
    await publicPage.getByRole("button", {name:"Run read-only request"}).click();
    await publicPage.waitForFunction(() => document.querySelector(".function-result")?.textContent.includes("HTTP 200"));
    const healthResult = await publicPage.locator(".function-result").innerText();
    assert.match(healthResult,/research-os-api/);
    assert.match(healthResult,/status/);
    assert.doesNotMatch(healthResult,/api_key|credential|password/i);

    await publicPage.locator("#search").fill("identity.sessions");
    await publicPage.locator(".package-card").filter({hasText:"Identity and Sessions"}).click();
    await publicPage.locator('.function-row:has(code:text-is("session.status"))').click();
    await publicPage.getByRole("button", {name:"Run read-only request"}).click();
    await publicPage.waitForFunction(() => document.querySelector(".function-result")?.textContent.includes("HTTP 200"));
    const signedOutStatus = await publicPage.locator(".function-result").innerText();
    assert.match(signedOutStatus,/connected/);
    assert.match(signedOutStatus,/false/);
    await publicContext.close();

    await page.locator("#search").fill("worker.queue");
    await page.locator(".package-card").filter({hasText:"Worker Queue and Dispatch"}).click();
    await page.locator(".function-row").filter({hasText:"job.lease.recover.preview"}).click();
    await page.getByLabel("Job ID for lease recovery preview").fill("missing-job");
    await page.getByRole("button", {name:"Run read-only request"}).click();
    await page.waitForFunction(() => document.querySelector(".function-result")?.textContent.includes("HTTP 404"));
    assert.match(await page.locator(".function-result").innerText(), /HTTP 404/);

    await page.getByRole("button", {name:/กลับไปยัง Package/}).click();
    await page.locator('.function-row:has(code:text-is("job.lease.recover"))').click();
    await page.getByLabel("Job ID for lease recovery").fill("browser-job");
    const fingerprint = "f".repeat(64);
    let postCount = 0;
    await page.route("**/api/v1/jobs/browser-job/lease/recover/preview", async route => {
      await route.fulfill({
        status:200,
        contentType:"application/json",
        body:JSON.stringify({preview:{
          job_id:"browser-job",
          eligible:true,
          current_status:"RUNNING",
          lease_expires_at:"2026-11-29T00:00:00Z",
          lease_fingerprint:fingerprint,
          proposed_status:"FAILED",
          recovery_state:"MANUAL_REVIEW_REQUIRED",
          automatic_retry:false
        }})
      });
    });
    await page.route("**/api/v1/jobs/browser-job/lease/recover", async route => {
      postCount += 1;
      assert.equal(route.request().method(),"POST");
      const body = route.request().postDataJSON();
      assert.deepEqual(body,{confirm:true,lease_fingerprint:fingerprint});
      await route.fulfill({
        status:200,
        contentType:"application/json",
        body:JSON.stringify({
          job:{job_id:"browser-job",status:"FAILED"},
          recovery_audit_appended:true,
          automatic_retry:false,
          recovery_state:"MANUAL_REVIEW_REQUIRED"
        })
      });
    });
    await page.getByRole("button", {name:"Preview recovery"}).click();
    const confirmButton = page.getByRole("button", {name:"Confirm recovery — mark FAILED"});
    await confirmButton.waitFor({state:"visible"});
    await page.waitForFunction(() => {
      const button = [...document.querySelectorAll("button")].find(item => item.textContent.includes("Confirm recovery"));
      return button && !button.disabled;
    });
    page.once("dialog", dialog => dialog.accept());
    await confirmButton.click();
    await page.waitForFunction(() => document.querySelector(".function-result")?.textContent.includes("ยืนยันสำเร็จ"));
    assert.equal(postCount,1,"one explicit POST only");
    assert.match(await page.locator(".function-result").innerText(),/ยืนยันสำเร็จ/);
    assert.equal(await confirmButton.isDisabled(),true);

    // Exercise the complete recovery flow against the real isolated API and SQLite store.
    // The test seeds a synthetic owner-scoped lease and expires it directly in the
    // disposable test database; no external service or persistent user data is touched.
    const realJobId = execFileSync("python", [
      "-c",
      [
        "import json",
        "from cloud_local_store import CloudLocalStore",
        "owner = 'browser-user'",
        "job_id = 'browser-real-recovery-job'",
        "store = CloudLocalStore()",
        "job = {",
        "  'contract_version': '1.0', 'request_id': 'browser-req', 'correlation_id': 'browser-corr',",
        "  'created_at': '2026-11-29T00:00:00Z',",
        "  'actor': {'principal_type': 'user', 'principal_id': owner},",
        "  'owner_id': owner, 'job_id': job_id, 'execution_mode': 'LOCAL',",
        "  'status': 'WAITING_FOR_LOCAL_AGENT', 'task_type': 'repo.audit',",
        "  'required_capabilities': ['filesystem.read'], 'data_classification': 'LOCAL_ONLY',",
        "  'idempotency_key': 'browser-real-recovery-idempotency', 'input_refs': [], 'output_refs': [],",
        "  'policy_decision_id': 'cloud-local.local-only.v1', 'attempt': 0",
        "}",
        "store.create_job(job)",
        "grant = store.create_enrollment_grant(owner)",
        "agent, _ = store.enroll_agent(grant, owner_id=owner, device_id='browser-recovery-device',",
        "  protocol_versions=['1.0'], capabilities=[{'name':'filesystem.read','version':'1'}],",
        "  os_name='Linux', os_version='CI', agent_version='test')",
        "claimed = store.claim_local_job(owner, agent['agent_id'])",
        "assert claimed and claimed['status'] == 'ASSIGNED'",
        "with store._transaction() as db:",
        "  store._execute(db, 'UPDATE cloud_local_jobs SET lease_expires_at=? WHERE owner_id=? AND job_id=?',",
        "    ('2000-01-01T00:00:00Z', owner, job_id))",
        "store.close()",
        "print(job_id)"
      ].join("\n")
    ], {cwd:apiRoot, env, encoding:"utf8"}).trim();
    assert.equal(realJobId,"browser-real-recovery-job");

    await page.getByRole("button", {name:/กลับไปยัง Package/}).click();
    await page.locator('.function-row:has(code:text-is("job.lease.recover"))').click();
    await page.getByLabel("Job ID for lease recovery").fill(realJobId);
    const initialPreview = await page.evaluate(async id => {
      const response = await fetch("/api/v1/jobs/" + encodeURIComponent(id) + "/lease/recover/preview", {
        credentials:"same-origin", cache:"no-store", headers:{"Accept":"application/json"}
      });
      return {status:response.status, payload:await response.json()};
    }, realJobId);
    assert.equal(initialPreview.status,200);
    assert.equal(initialPreview.payload.preview.eligible,true);
    const realFingerprint = initialPreview.payload.preview.lease_fingerprint;
    assert.match(realFingerprint,/^[a-f0-9]{64}$/);
    await page.getByRole("button", {name:"Preview recovery"}).click();
    const realConfirm = page.getByRole("button", {name:"Confirm recovery — mark FAILED"});
    await page.waitForFunction(() => {
      const button = [...document.querySelectorAll("button")].find(item => item.textContent.includes("Confirm recovery"));
      return button && !button.disabled;
    });
    assert.match(await page.locator(".function-result").innerText(),/MANUAL_REVIEW_REQUIRED/);
    page.once("dialog", dialog => dialog.accept());
    await realConfirm.click();
    await page.waitForFunction(() => {
      const output = document.querySelector(".function-result")?.textContent || "";
      return output.includes("ยืนยันสำเร็จ") && output.includes("recovery_audit_appended");
    });
    const realJob = await page.evaluate(async id => {
      const response = await fetch("/api/v1/jobs/" + encodeURIComponent(id), {
        credentials:"same-origin", cache:"no-store", headers:{"Accept":"application/json"}
      });
      return {status:response.status, payload:await response.json()};
    }, realJobId);
    assert.equal(realJob.status,200);
    assert.equal(realJob.payload.job.status,"FAILED");
    assert.equal(realJob.payload.job.lease_id,null);
    assert.equal(realJob.payload.job.lease_expires_at,null);
    assert.equal(realJob.payload.job.recovery_state,"MANUAL_REVIEW_REQUIRED");
    const replay = await page.evaluate(async ({id,fingerprint}) => {
      const response = await fetch("/api/v1/jobs/" + encodeURIComponent(id) + "/lease/recover", {
        method:"POST", credentials:"same-origin", cache:"no-store",
        headers:{"Accept":"application/json","Content-Type":"application/json"},
        body:JSON.stringify({confirm:true,lease_fingerprint:fingerprint})
      });
      return {status:response.status,payload:await response.json()};
    }, {id:realJobId,fingerprint:realFingerprint});
    assert.equal(replay.status,409,"a replayed browser/API confirmation must be rejected");
    assert.equal(replay.payload.error,"lease_preview_stale_or_job_not_recoverable");

    await page.getByRole("button", {name:/กลับไปยัง Package/}).click();
    await page.locator(".function-row").filter({hasText:"queue.enqueue"}).click();
    assert.equal(await page.getByRole("button", {name:"Run read-only request"}).count(),0);
    assert.equal(await page.getByRole("button", {name:"Preview recovery"}).count(),0);
    assert.match(await page.locator(".inspector").innerText(),/UNKNOWN/);

    await page.route("**/v1/control-center/packages", route => route.fulfill({
      status:503,
      contentType:"application/json",
      body:JSON.stringify({error:"synthetic_inventory_unavailable"})
    }));
    await page.reload({waitUntil:"networkidle"});
    await page.waitForFunction(() => document.querySelector("#summary")?.textContent === "API unavailable");
    assert.match(await page.locator("#packageList").innerText(),/โหลด Package Inventory ไม่สำเร็จ/);
    await page.unroute("**/v1/control-center/packages");
    await page.route("**/v1/control-center/packages", route => route.fulfill({
      status:200,
      contentType:"application/json",
      body:JSON.stringify({authority:"read_only_inventory",execution_enabled:false,packages:[]})
    }));
    await page.reload({waitUntil:"networkidle"});
    await page.waitForFunction(() => document.querySelector("#summary")?.textContent.includes("0 / 0"));
    assert.match(await page.locator("#packageList").innerText(),/ไม่พบ Package/);
    assert.deepEqual(pageErrors,[]);
    process.stdout.write("Package Control Playwright browser E2E: PASS\n");
  } finally {
    if (browser) await browser.close();
    if (server && server.exitCode === null) server.kill("SIGTERM");
    fs.rmSync(tempRoot,{recursive:true,force:true});
  }
})().catch(error => {
  process.stderr.write(String(error.stack || error) + "\n");
  process.exitCode = 1;
});

# Research OS Full E2E Implementation Progress

- Repository: `phakphum12345/Drive-letter`
- Historical implementation branch: `e2e/full-system-implementation` (consolidated PR #129, merged).
- Current publication state: PRs #129 and #131 are merged; this branch is a documentation-only post-PR-132 audit reconciliation.
- Historical pre-consolidation baseline: `47e7792fb58d85bb5e7cbaa4ac417289b7678165` (PR #127).
- PR #128 durable-storage implementation was included as an ancestor of PR #129; its duplicate work was not merged separately.
- PR #124's unique cloud-storage readiness changes were superseded and reconciled by PR #132. PR #114 remains a separate protected workstream and was not modified.

## Completed in this workstream

1. Created a source-backed package/function inventory covering Web and Native Control Center, Identity/Sessions, Projects/Files, Chat, Workflow, Agent Runtime, AI Providers, Plugin Marketplace, API Management, Storage/Backup, Worker Queue, Local/Cloud Runtime, Windows lifecycle, Evidence/Audit, Observability, GitHub integration, and the separate Owner Friend boundary.
2. Added machine-readable `current/PACKAGE_FUNCTION_CONTROL_SURFACE.json` and human-readable `docs/PACKAGE_FUNCTION_CONTROL_SURFACE.md`.
3. Added package inventory contract tests and a read-only loader that projects only allowlisted fields; malformed or duplicate package records fail closed.
4. Added public, read-only API endpoint `GET /v1/control-center/packages`; response explicitly sets `authority=read_only_inventory` and `execution_enabled=false`.
5. Added `/packages` web page with package search, status filter, package detail and a clickable Function Inspector. Function-level executor, authorization, input/output schema, approval, timeout/retry/idempotency and audit fields are shown from source-backed bindings; unbound functions remain `UNKNOWN`. It exposes only allowlisted same-origin GET runners plus the explicitly preview-confirmed expired-lease recovery action; all other mutation functions remain unavailable/UNKNOWN until their canonical executor, authorization and audit contract are proven.
6. Added the Package & Function Control navigation link.
7. Added loopback HTTP integration tests for `/packages`, its JavaScript asset and the read-only inventory endpoint; added inventory allowlist/duplicate/schema tests.
8. Hardened session revocation markers: atomic temp-file write + fsync + replace, strict session ID validation, and fail-closed behavior when revoke-all marker content is corrupt.
9. Added owner-scoped expired-Agent-lease recovery with a read-only preview, explicit second-step confirmation, a SHA-256 fingerprint bound to the current lease (the preview never returns the raw lease ID or token), atomic FAILED transition and recovery audit; automatic retry is withheld to avoid duplicate side effects.
10. Added per-function bindings for `worker.queue/job.lease.recover`, `worker.queue/job.lease.recover.preview` and Control Center `jobs.list`, `agents.list`, `evidence.read`, plus `providers.ai/provider.catalog`, `identity.sessions/session.status`, `evidence.audit/audit.query`, `projects.files/project.read`, and `observability/health.read`, plus Owner-only `api.management/api.metadata.read`; the Function Inspector renders verified method, route, executor, authorization, schemas, approval, pagination/retry policy, audit and test evidence. Unbound functions remain UNKNOWN.
11. Added tests for per-session revocation, revoke-all, corrupt marker handling, path-component rejection, atomic marker cleanup, lease expiry fencing, recovery audit, duplicate recovery rejection, cross-owner denial and bounded Agent/Evidence pagination.
12. Hardened package inventory schema validation: reject malformed/unhashable states, duplicate function IDs, non-string binding metadata and malformed contract structures; only allowlisted control-contract fields (including safety policy) are returned.
13. Added deterministic ordering and bounded `limit/offset` pagination with `has_more` to owner-scoped Agent and Evidence reads.
14. Added a Function Inspector read-only runner for the ten verified GET bindings (`jobs.list`, `agents.list`, `evidence.read`, `job.lease.recover.preview`, `provider.catalog`, `session.status`, `audit.query`, `project.read`, `health.read`, `api.metadata.read`): exact route allowlist, same-origin session credentials, no mutation methods, token/secret redaction and bounded output.
15. Added a Node.js `--check` syntax test for the Package Control JavaScript; the test skips only when Node.js is unavailable.
16. Hardened the read-only runner with strict Job ID character/length validation, a 15-second abort timeout, no-store requests, JSON content-type enforcement, explicit out-of-allowlist rejection and truthful read-only GET runner wording, separate from the preview-confirm mutation panel.
17. Added a dependency-free Node DOM harness that drives the Package/Function Inspector and verifies invalid Job IDs never fetch, same-origin GET/no-store behavior, URL encoding, nested secret redaction, untrusted text rendering, non-JSON response handling, lease preview, disabled-until-preview confirmation, the exact fingerprint-bound POST, and no execution controls for unbound UNKNOWN functions.
18. Bounded pending OAuth login state to 1,024 entries, pruned expired entries on new login, synchronized state mutation with a lock, and added expiry, capacity and concurrent unique-state tests.
19. Added an owner-scoped, read-only worker lease recovery preview. The mutation now requires explicit confirmation and a SHA-256 fingerprint of the current lease, checked inside the same transaction; stale/replayed confirmations fail closed.
20. Registered `job.lease.recover.preview` in the Package/Function inventory and exposed it as a read-only Inspector function; extended the DOM harness and API tests to cover the preview route.
21. Added a dedicated Function Inspector recovery panel for `job.lease.recover`: strict Job ID validation, owner-scoped preview, eligible-state check, separate browser confirmation, one POST with the exact preview fingerprint, stale-preview rejection, and no automatic retry. Network ambiguity clears the preview and tells the user to refresh before any retry.
22. Added tenant identity-context tests proving client-supplied owner/profile/session/role headers are ignored, distinct principals receive distinct stable profile IDs, server-owned Friend owner scope is respected, and invalid user/session/owner scope components fail closed.
23. Marked E2E-021 Package Control UI PASS on SHA `a4566d3`: real Chromium covers page load, search/status filters, empty/API-error states, authenticated owner-scoped `jobs.list` and `audit.query`, signed-in/signed-out `session.status`, public `provider.catalog`, `project.read` and `health.read`, secret-safe projections, preview route error handling and UNKNOWN-function lockout. Read-only redaction/timeout contracts are covered by DOM/API tests.
24. Added E2E-022 and E2E-023 for tenant identity-context isolation and OAuth pending-state expiry/capacity/concurrency. Added E2E-024 for the full Worker Lease Recovery UI-to-real-API journey; it remains UNKNOWN until the browser confirmation reaches the real backend in one integrated test.
25. Added a real Chromium/Playwright browser journey that starts an isolated local API, signs in with a synthetic session, exercises package search/status filters, empty/error states, reads owner-scoped jobs and audit records with a session, verifies signed-in/signed-out session status, reads public provider catalog, Project Registry and health summary without a session, verifies safe projections, signed-in/signed-out session status, owner-scoped audit query and lease preview errors, completes a mocked preview-confirm interaction, and ensures unbound functions expose no controls.
26. Added a dedicated pinned-Playwright CI job to the API/Auth workflow; initial expanded Chromium E2E passed on SHA `ebdb14c`; provider catalog extension passed on SHA `32432f9`; the session/audit/provider journey passed on SHA `96f0516` (run #46249137005, job #141303096126); the expanded Project Registry and health journey passed on SHA `a4566d3` (run #46249637037, job #141304689982). The first attempt exposed Playwright 1.56.1 incompatibility with `ubuntu-latest` resolving to Ubuntu 26.04; pinned to Ubuntu 24.04. A subsequent browser run exposed an ambiguous function-row locator; changed to an exact Function ID locator and reran successfully.
27. Added E2E-025 for Owner-only API metadata inspection; Chromium asserts USER=403, OWNER=200 and secret-safe metadata. The latest API/Auth run is queued behind a prior Flutter job and has not yet supplied evidence for this new journey.
28. Updated the roadmap to record the no-new-PR implementation mode.

## Exact CI evidence observed

| Workflow run | Tested SHA | Observed result |
|---|---|---|
| V3.5 Master Final Gate #46249637004 | `a4566d33545874c7bb020b2b248ae9a00591949f` | PASS — architecture, security boundary, production-readiness evidence, code generation, external tools, source integrity, API/contracts, E2E and release validation |
| API/Auth Python job #141304690266 within run #46249637037 | `a4566d33545874c7bb020b2b248ae9a00591949f` | PASS — 501 Python API/OTP tests, 2 skipped |
| Package Control Chromium E2E #141304689982 within run #46249637037 | `a4566d33545874c7bb020b2b248ae9a00591949f` | PASS — page/filter/empty/error states; authenticated jobs.list, audit.query and session.status; public provider.catalog, project.read and health.read without cookie; safe projections; UNKNOWN-function lockout |
| Windows launcher syntax job #141304690399 within run #46249637037 | `a4566d33545874c7bb020b2b248ae9a00591949f` | PASS |
| Cloud Local API Container #46248349723 | `cd72769f56a1a086ce37c4de8fc1842e76aab15c` | PASS — container build/smoke 44 tests, 2 skipped; disposable PostgreSQL integration 2 tests |
| User Control Center #46247192878 | `d259ca2557dfdc5b3cefc78de70750192e0fe09b` | PASS — Flutter User Control Center plus Ubuntu, Windows and macOS jobs |

The API/Auth workflow #46249637037 was still running the separate Owner Special Flutter analyze/test job at last observation. Python, browser and Windows launcher jobs are individually complete and green; do not claim the overall API/Auth workflow is green until the remaining Flutter job completes.

The Chromium browser test uses a synthetic local session and isolated API. The successful recovery confirmation POST is intercepted by the browser test to verify UI sequencing and payload; the real backend preview/confirm, atomic audit and stale/replay behavior are separately exercised by the Python API tests. E2E-024 remains UNKNOWN until a single browser-to-real-backend mutation journey is executed.

The Cloud Container run used only a temporary PostgreSQL service inside GitHub Actions. No production database or volume was created. Live OAuth, live provider fallback, durable hosted volume restart, Windows VM install/upgrade/rollback and production observability remain separate gates.


## Remaining phases

- PR-B storage: PostgreSQL integration, durable volume restart, approved migration rehearsal, encrypted secret backup/key ownership and measured RPO/RTO remain external gates.
- Identity/Tenant: full owner/non-owner and cross-tenant endpoint matrix, OAuth staging and session refresh/revocation journeys.
- Worker/Agent: dispatch transport, lease fencing under restart, bounded retry/dead-letter and Windows Agent staging transport.
- Providers: real Ollama local run and explicit-consent cloud fallback; live cloud credentials are not available/approved here.
- Windows: disposable VM install, upgrade, rollback, uninstall, data preservation and signature/provenance verification.
- Package UI: browser E2E for loading, filtering, empty/error states and truthful status rendering; executable function controls must only be added with canonical executors and permission/audit contracts.
- Observability: structured logs, metrics, tracing, alert delivery and runbook validation.
- Final audit: run all critical journeys, verify exact SHA, produce final readiness, security, durability, Windows and gap reports.

## Hard safety gates

No production database or volume provisioning, no paid infrastructure, no production OAuth/provider credentials, no Owner Friend data mutation, no destructive restore/migration, and no claiming PASS for external staging evidence that has not been produced.


## Latest continuation — lease recovery preview safety (2026-11-29)

- Reviewed branch head `8cdc4eb6907611e3f96181858ff31f36a69c00ba`; its V3.5 Master Final Gate (#46250196326) and API/Auth CI (#46250196337) both completed successfully.
- Fixed a stale-preview UI hazard in `apps/research_os_web/package-control.js`: editing the Job ID immediately clears the in-memory lease fingerprint and disables confirmation; a preview response is discarded if the Job ID changed while the request was in flight.
- Extended `tools/research_os_api/test_package_control_browser.js` to assert that changing the Job ID invalidates the previous preview and that a stale confirmation cannot issue a POST. The harness now models disabled buttons and input events.
- CI for the exact follow-up commit is running: V3.5 Master Final Gate #46251596386 and API/Auth #46251596392. Do not mark this change PASS until both required workflows and their relevant jobs complete successfully.
- This is a safety hardening of the UI workflow only. E2E-024 remains UNKNOWN until a single Chromium journey confirms the mutation against the real isolated backend; source/API tests and intercepted browser requests are not equivalent to that integrated journey.


## Verified integrated browser recovery and Owner RBAC (2026-11-29)

- API/Auth workflow #46251596392 tested code SHA `efd626c5717a3916b55525e66e8b5dcef67bbbc5`.
- Package Control Chromium job #141310829875 completed successfully; log explicitly reports `Package Control Playwright browser E2E: PASS`.
- The browser journey created a synthetic USER session and an isolated temporary SQLite store, seeded an expired lease for a synthetic job, obtained the owner-scoped preview through the UI, confirmed the exact fingerprint-bound POST once, verified the persisted job is `FAILED` with lease fields cleared and recovery state `MANUAL_REVIEW_REQUIRED`, then replayed the same fingerprint and received HTTP 409.
- The same browser job verified API Management Function Inspector returns HTTP 403 for a synthetic USER and HTTP 200 for a synthetic OWNER, with no API key/secret material in the response.
- E2E-024 and E2E-025 are now PASS for that exact SHA and isolated Chromium environment. This does not establish production/staging behavior.
- Windows dynamic endpoint launcher syntax and Python API/OTP contract tests also passed in run #46251596392. Owner Special Flutter analyze/tests were still in progress at the last poll; the overall workflow must not be labeled green until that job completes.
- V3.5 Master Final Gate run #46251596386 was cancelled after a newer branch update; a fresh final-gate result is still required for the current branch head.


## Tenant-boundary continuation — user mutation matrix

- Added `test_foreign_owner_cannot_mutate_job_checkpoint_evidence_or_agent` to `tools/research_os_api/test_cloud_local_http.py`.
- The synthetic second principal attempts evidence resolution/recovery, checkpoint resume, job cancellation and Agent revocation against another owner's records. Each request must return 404 to avoid resource disclosure; the same requests without a verified session must return 401.
- The test verifies the legitimate owner's Job remains RUNNING, the checkpoint remains present, and the original Agent remains ACTIVE after all foreign attempts.
- The test is committed on the working branch; exact-SHA API/Auth and final-gate evidence is pending. This extends the source-level tenant matrix but does not replace deployed staging tests with two independently provisioned tenants.


## Latest CI and tenant-isolation evidence — SHA `ad764b04417c0c26f742194ca6790d712e4d994f`

| Workflow / job | Run and job | Result |
|---|---|---|
| V3.5 Master Final Gate | #46251863925 | PASS — all eight gate jobs completed successfully |
| Cloud Local API Container build-and-smoke | #46251863929 / #141311665000 | PASS — 45 tests, 2 skipped |
| Cloud Local API Container PostgreSQL integration | #46251863929 / #141311665340 | PASS |
| API/Auth Python API and OTP tests | #46251863947 / #141311728270 | PASS — 502 tests, 2 skipped |
| Package Control Chromium E2E | #46251863947 / #141311728197 | PASS — includes the integrated real-backend lease recovery journey and stale/replay rejection |
| Windows dynamic endpoint launcher syntax | #46251863947 / #141311728023 | PASS |

The tenant mutation matrix test is included in the 45-test Cloud Local API Container suite. It proves synthetic foreign-user and anonymous access behavior for evidence resolution/recovery, checkpoint resume, job cancellation and Agent revocation, and checks the original owner's state remains unchanged. This is local/disposable test evidence, not a deployed multi-tenant staging certification.

API/Auth run #46251863947 completed successfully on SHA `ad764b04417c0c26f742194ca6790d712e4d994f`; Owner Special Flutter analyze and tests job #141311728262 also passed. The complete API/Auth workflow is green for this exact SHA.


## API/Auth workflow closure — exact SHA

- API/Auth run #46251863947 completed with conclusion `success` on `ad764b04417c0c26f742194ca6790d712e4d994f`.
- Owner Special Flutter analyze and tests job #141311728262 completed successfully; Python API/OTP (502 tests, 2 skipped), Chromium E2E and Windows launcher syntax jobs were also successful.
- The exact code SHA `ad764b04417c0c26f742194ca6790d712e4d994f` therefore has green API/Auth, Cloud Local API Container and V3.5 Master Final Gate workflows.
- Documentation-only evidence updates have since advanced the branch head to `946b565b851293fac0d2cafa875aa74e91e736a7`; V3.5 Master Final Gate #46252053559 also passed on that exact current branch head.


## PostgreSQL HTTP dispatch, provider status and exact-SHA evidence

- Cloud Local API Container run #46253090761 on code SHA `16e7570532fe11d01c5062995e7036eb5759fa41` completed successfully:
  - `build-and-smoke`: PASS.
  - `postgres-integration`: PASS, 4 tests.
  - The new PostgreSQL integration exercises concurrent Agent claims (`FOR UPDATE SKIP LOCKED`), single-winner lease fencing, expired-lease recovery/audit, and the `CloudLocalHTTP.dispatch` lifecycle from Job creation through Agent enrollment/claim/transition and owner-scoped Preview/Confirm.
- Fixed PostgreSQL reader connection hygiene: SELECT transactions are rolled back before pooled connections are returned; pool open behavior is explicit.
- API/Auth run #46253090742 on SHA `16e7570532fe11d01c5062995e7036eb5759fa41` passed Python API/OTP (505 tests, 4 skipped), Chromium and Windows launcher; Flutter analyze/tests passed. The run was cancelled before final completion by the subsequent source update; do not treat it as a complete workflow.
- API/Auth run #46253441314 on SHA `71e90f0a03d3700cf3b88d2b7469a68c261cb8e6`: Python API/OTP passed (506 tests, 4 skipped); Flutter analyze/tests passed; Windows launcher syntax passed. Package Control Chromium was still installing at the last poll.
- V3.5 Master Final Gate run #46253441268 completed successfully on SHA `71e90f0a03d3700cf3b88d2b7469a68c261cb8e6`.
- Added read-only `provider.status` to Function Inspector and secret-safe provider readiness tests. The machine inventory covers 18 packages / 75 functions, with 13 verified bindings across 8 packages; all other functions remain unbound until evidence is complete.
- Local provider failure is now explicitly tested to fail closed without silent Gemini/Mock fallback. This does not implement the requested explicit-consent cloud fallback prompt; E2E-007 remains UNKNOWN.


## Provider configuration UX and cross-platform User Control Center closure

- Provider connection state now distinguishes `CONFIGURED` from `CONNECTED`. Presence of server-side credentials/model is configuration readiness only; it is not a live health check.
- `api_fallback_available` is false unless backend credential, endpoint and model configuration are all present. The Flutter Settings page labels this `API fallback configured`, shows `CONFIGURED`, and uses `Refresh status` rather than claiming a Connect/Test action that did not exist.
- The read-only `provider.status` binding is included in the 13 verified Function Inspector bindings. API tests verify missing/configured fallback readiness and confirm no secret value is returned; Chromium Playwright run #46253441314 passed on SHA `71e90f0a03d3700cf3b88d2b7469a68c261cb8e6`.
- The User Control Center workflow was expanded to trigger on `apps/research_os_flutter/**` and `packages/research_os_contracts/**` pushes, so Flutter changes no longer skip their CI.
- User Control Center run #46254548456 completed successfully on exact SHA `d3e3694718f7fb3727065524f477cc7121617e88`: Ubuntu, Windows and macOS validation passed; Flutter analyze and the full Flutter user-surface test suite passed, including provider settings refresh/configuration assertions.
- V3.5 Master Final Gate run #46254548423 passed on the same exact SHA.
- Full signed-in staging UI journey and live provider health check remain unexecuted. Local-to-cloud explicit-consent fallback remains UNKNOWN; no live Gemini credentials were used.


## Explicit-consent Local-to-Cloud fallback implementation — 2026-11-29

- Implemented on branch e2e/full-system-implementation; no new pull request was opened.
- FriendRequest.allow_cloud_fallback defaults to false. The authenticated API accepts only the literal boolean true, forwards it through the loopback Owner Friend boundary, and the orchestrator passes it to ProviderRouter.
- The primary provider remains Ollama in Local Mode. A Gemini secondary is registered only when RESEARCH_OS_CLOUD_FALLBACK_ENABLED=true, Local/Ollama is selected, and a Gemini credential is present. Its endpoint is fixed to Google's HTTPS generativelanguage.googleapis.com API.
- The router never uses any secondary provider without per-request consent. Even with consent, it only permits the Gemini provider; it does not cascade to another configured OpenAI-compatible provider.
- Owner Special Flutter shows a disclosure that the prompt and attached context may be sent to Gemini and may incur charges. Consent is consumed by the next request and reset immediately; default remains Local Mode.
- Automated tests cover provider registration policy, no cloud call without consent, Gemini-only fallback, the authenticated API JSON payload default/opt-in values, and the Flutter confirmation/one-request reset behavior.
- Exact-SHA evidence on 8fe472e4a92f6db6a72806fc34f294b5d9a734eb:
  - API/Auth workflow #46256427373: PASS. Python API/OTP job #141325967735: 508 tests, 4 skipped. Package Control Chromium job #141325967917: PASS. Windows launcher syntax job #141325967915: PASS. Owner Special Flutter job #141325967990: analyze PASS and all tests PASS, including the new HTTP and widget tests.
  - V3.5 Master Final Gate #46256427448: PASS; all nine jobs completed successfully.
  - The User Control Center workflow #46255958797 also completed successfully on SHA 5ac2ddc457a0baeb31bf2243de8cee8976c9676d across Ubuntu, Windows, macOS and Flutter user surfaces.
- E2E-007 remains UNKNOWN, not PASS: no approved staging environment with both a failing live Ollama instance and credential-backed Gemini was used. No live Gemini request or production data transfer was performed.

## Current implementation branch state

- Working branch: e2e/full-system-implementation
- Last fully verified implementation SHA: 8fe472e4a92f6db6a72806fc34f294b5d9a734eb
- main remains separate; no new PR was created. PR #124 and PR #128 remain untouched.
- The full E2E release claim remains blocked by staging-only durability, live provider, deployed worker/Windows Agent, installer lifecycle and production observability evidence. CI PASS is not a substitute for those external acceptance gates.


## Disposable PostgreSQL named-volume restart qualification — 2026-11-29

- Added a dedicated job to .github/workflows/research-os-cloud-local-container.yml. It uses an ephemeral GitHub runner and a disposable Docker named volume only.
- The job creates a PostgreSQL table/row, removes the original container, starts a new PostgreSQL container against the same named volume, and verifies the row survives container replacement.
- Cloud Local API Container run #46256760035 on exact SHA 414d7dbad991565579e520952f8b0ceec67901e9 completed successfully:
  - PostgreSQL integration job #141327004771: PASS.
  - Production container build-and-smoke job #141327005031: PASS.
  - Named-volume recreate job #141327005065: PASS; log contains DISPOSABLE_POSTGRES_NAMED_VOLUME_RECREATE=PASS.
- V3.5 Master Final Gate run #46256760015 also completed successfully on the same SHA.
- This closes the disposable Docker named-volume restart test only. It does not establish a durable Render/Azure staging volume, application-level artifact upload/download checksum, RPO/RTO, or production backup/restore. E2E-009 remains BLOCKED pending approved hosted staging evidence.
- Current working branch head: 414d7dbad991565579e520952f8b0ceec67901e9. No PR was opened; main and existing PRs remain untouched.


## Windows Local Agent lease renewal and stale-work fencing — 2026-11-29

- The Local Agent previously claimed a 120-second lease but did not renew it during long-running work, even though the server already exposed an authenticated lease-renewal route.
- The Windows Agent now renews its lease every 30 seconds while a job is executing. Transient API/network failures are retried after a short delay while the lease remains valid. HTTP 409 is treated as lease loss: local work is cancelled, and the Agent deliberately does not write a stale COMPLETED or FAILED transition. Revoked/unauthorized Agent credentials still stop the service.
- The Cloud Local HTTP integration test now verifies that a stale lease token is rejected with HTTP 409 and the current lease token can renew successfully.
- Exact-SHA evidence:
  - Windows Local Agent run #46257143930 on SHA 25d994e8b603d27d5dbe537f159e2e84a6943beb: source-safety PASS; Windows .NET publish and standalone package assembly PASS.
  - API/Auth run #46257143981 on the same SHA: Python API/OTP job #141328239942 PASS, 508 tests / 4 skipped; Chromium E2E and Windows launcher syntax PASS. Owner Special Flutter validation was still running at the last poll and is not claimed green here.
  - Cloud Local API Container run #46257205772 on SHA d60edc1aa738d03d64994a028552c8a897faa081: PostgreSQL integration, production container build/smoke, and disposable named-volume recreate all PASS.
  - V3.5 Master Final Gate #46257205767 PASS on SHA d60edc1aa738d03d64994a028552c8a897faa081.
- The Windows service has not yet been installed and exercised against a disposable staging API through real enrollment, long-running job renewal, network partition/reconnect, service restart, and checkpoint recovery. E2E-010 remains BLOCKED; CI build success is not a deployed Agent E2E claim.
- Current working branch head at this evidence update: d60edc1aa738d03d64994a028552c8a897faa081. No PR was opened.


## API/Auth and final branch verification after Agent lease work

- API/Auth workflow #46257143981 completed with conclusion SUCCESS on code SHA 25d994e8b603d27d5dbe537f159e2e84a6943beb.
- Python API/OTP job #141328239942: 508 tests, 4 skipped, 0 failures.
- Package Control Chromium E2E job #141328239883: PASS.
- Windows dynamic endpoint launcher syntax job #141328239637: PASS.
- Owner Special Flutter analyze/tests job #141328240036: PASS.
- Windows Local Agent workflow #46257143930 on the same code SHA: source-safety PASS and Windows publish/package build PASS.
- Cloud Local API Container run #46257205772 on SHA d60edc1aa738d03d64994a028552c8a897faa081: PostgreSQL integration, container smoke, and named-volume recreate PASS.
- V3.5 Master Final Gate #46257323182 completed successfully on documentation-updated branch SHA 45088072756141ddd5cc31e6e4cd8d0464080da3.
- Current main SHA remains 47e7792fb58d85bb5e7cbaa4ac417289b7678165. Working branch head is 45088072756141ddd5cc31e6e4cd8d0464080da3. No new PR was opened; PR #124 and #128 remain separate and untouched.
- E2E-010 remains BLOCKED pending deployed Windows Agent enrollment, long-running task, network partition/reconnect, service restart, and recovery rehearsal. CI build and source contract tests do not prove a live Windows service journey.


## Bounded Agent retry and terminal dead-letter behavior — 2026-11-29

- Cloud Local jobs now accept max_attempts from 1–5 (default 3). The Agent explicitly classifies transient timeout/API/I/O errors as retryable and permanent task/configuration failures as terminal.
- Retryable FAILED transitions are atomically converted to RETRY_WAIT while attempts remain. The server schedules bounded exponential backoff (5s, 10s, 20s, capped at 60s), clears the lease and Agent assignment, and promotes due retries to QUEUED during the next Agent claim. A permanent failure or exhausted retry budget ends in FAILED with failure_code and dead_lettered_at. Lease-expiry recovery remains manual review and is never automatically retried.
- Added SQLite HTTP tests for retryable failure, early claim rejection, attempt ceiling, terminal dead-letter, permanent failure, and invalid max_attempts. Added disposable PostgreSQL integration for RETRY_WAIT promotion and terminal dead-letter. The Windows Local Agent sends a retryable flag and bounded failure code; it does not send raw exception messages.
- Exact-SHA evidence:
  - Cloud Local API Container run #46257953190 on SHA 958c3741e72e778af81d74de1850bdfb3fce9a8e: build-and-smoke PASS; PostgreSQL integration PASS (5 tests, including retry-wait/backoff/dead-letter); disposable named-volume restart PASS; API HTTP test log PASS (50 tests, 5 skipped).
  - API/Auth run #46257953184 on the same SHA: Python API/OTP PASS (511 tests, 5 skipped); Chromium E2E PASS; Owner Special Flutter analyze/tests PASS; Windows launcher syntax PASS.
  - Windows Local Agent run #46258005855 on SHA aa5c9d6aa97fda06a308322116c0da3bc082705b: source-safety PASS and Windows .NET publish/package PASS.
  - V3.5 Master Final Gate #46258005873 PASS on SHA aa5c9d6aa97fda06a308322116c0da3bc082705b.
- E2E-012 remains UNKNOWN because no real Windows service or approved staging environment was subjected to API outage, process timeout, network partition/reconnect and recovery. E2E-010 remains BLOCKED pending live Agent enrollment and restart/recovery rehearsal.
- Current working branch head: aa5c9d6aa97fda06a308322116c0da3bc082705b. main remains 47e7792fb58d85bb5e7cbaa4ac417289b7678165. No PR was opened.


## Function Inspector job queue and dead-letter visibility — 2026-11-29

- The owner-scoped jobs.list API now supports limit 1–100, offset 0–1,000,000, deterministic ordering, has_more, and an allowlisted status filter covering QUEUED, ASSIGNED, RUNNING, RETRY_WAIT, WAITING_FOR_LOCAL_AGENT, COMPLETED, FAILED and CANCELLED.
- The Package & Function Control Inspector now offers the same status allowlist as a native selector. The read-only runner rejects any status outside the allowlist before fetch, uses same-origin GET and displays bounded/redacted output. FAILED records expose failure_code and dead_lettered_at; a non-null dead_lettered_at distinguishes dead-lettered jobs from manual expired-lease recovery failures.
- Fixed the maximum-page probe so the store can return 101 rows internally when the public limit is 100; this preserves accurate has_more metadata at the maximum page size.
- Exact-SHA evidence on code SHA fb3b7812be64b2e5e7ca7bfe7bb119af9095aff6:
  - API/Auth run #46259021611: Python API/OTP 514 tests / 5 skipped; Package Control Chromium E2E PASS; Owner Special Flutter analyze/tests PASS; Windows launcher syntax PASS.
  - Cloud Local API Container run #46259021605: 53 tests / 5 skipped; PostgreSQL integration, container smoke and disposable named-volume restart PASS.
  - Windows Local Agent run #46258723785 on parent code SHA c0c0ae8b12a9b8fff2bf039fe1cbbc8b9bd26359: source-safety and Windows publish/package PASS.
  - V3.5 Master Final Gate #46259021616 PASS on code SHA fb3b7812be64b2e5e7ca7bfe7bb119af9095aff6.
- Automatic retries remain limited to the verified idempotent repo.audit task. A FAILED record with dead_lettered_at is terminal/dead-lettered; lease-expiry recovery is separate and never automatically retried.
- Live staging Windows Agent, real provider timeout, hosted durable volume and production observability remain external acceptance gates; no Full E2E PASS is claimed.


## Exact latest-branch E2E verification — 2026-11-29

- Exact working branch head: `0bb92a9937075b29067b0eb53502a5da9fa598b0`; main baseline: `47e7792fb58d85bb5e7cbaa4ac417289b7678165`.
- V3.5 Master Final Gate run #46259382385: SUCCESS on exact head SHA; all nine gate jobs passed.
- API/Auth run #46259382402: SUCCESS on exact head SHA. Python API/OTP contract tests, Owner Special Flutter analyze/tests, Windows launcher syntax, and Package Control Chromium E2E all passed.
- User Control Center run #46259382468: SUCCESS on exact head SHA. Flutter User Control Center validation and Ubuntu, Windows, and macOS checks all passed.
- Cloud Local API Container run #46259021605: SUCCESS on SHA `fb3b7812be64b2e5e7ca7bfe7bb119af9095aff6`; 53 HTTP tests / 5 skipped, PostgreSQL integration and disposable named-volume recreate passed. Comparison of `fb3b781` to the current head shows only Package Control JavaScript, package inventory, and documentation changed after that tested backend SHA; CloudLocalStore/HTTP and PostgreSQL integration code are unchanged.
- Windows Local Agent run #46258723785: SUCCESS on SHA `c0c0ae8b12a9b8fff2bf039fe1cbbc8b9bd26359`; source-safety and Windows publish/package passed. The Agent implementation file has no changes between that SHA and the current head.
- The exact current-head checks prove repository CI and the isolated Chromium UI journey. They do not prove live OAuth, credential-backed Gemini/Ollama failover, hosted durable volume, deployed Windows Agent, installer lifecycle, production metrics/tracing/alerts, or measured RPO/RTO.
- Package inventory remains 18 packages / 75 declared functions; 13 functions have verified executor bindings. Unbound functions remain UNKNOWN/partial and are not presented as executable.
- No PR has been opened in this implementation branch yet. Existing PR #128 is an ancestor of this branch and remains untouched; PR #124 and #114 remain untouched.
- Current release decision: CODE_CI_READY_FOR_REVIEW; NOT_READY_FOR_PRODUCTION while critical external acceptance gates remain BLOCKED/UNKNOWN.

## Consolidated PR #129 exact-head and post-merge reconciliation — 2026-11-29

- PR #129: https://github.com/phakphum12345/Drive-letter/pull/129
- Branch: `e2e/full-system-implementation`; exact PR head at this evidence snapshot: `d1a6a7272f51c6dd73540c5fc20782f98f56e0de`.
- Synthetic Windows merge candidate: `4f56dd42ac9f07523303253410692a9598e9d8d3` (parents: main `47e7792fb58d85bb5e7cbaa4ac417289b7678165` and PR head `d1a6a7272f51c6dd73540c5fc20782f98f56e0de`).
- Inventory: 18 packages, 76 declared functions, 14 verified executor bindings.
- Exact PR-head checks: 103 total; 99 success, 4 skipped, 0 failures, 0 pending.
- V3.5 Final Gate #46262387326, API/Auth #46262387366, User Control Center #46262387332, Cloud Local API Container #46262387367, Windows Local Agent #46262387229, Research OS Final Gate #46262387306 and Unified Final Gate #46262387197 all PASS.
- Unified Windows Distribution #46262387275: PASS; package/manifest, service/API health, desktop launch, install and uninstall/data-preservation E2E passed on a disposable runner. Artifact ID 15310873168. Candidate is unsigned.
- Owner Special Friend Complete #46262387375: PASS; desktop build, clean install, upgrade, uninstall/data preservation and Friend service lifecycle passed. Validation artifact ID 15311351576.
- E2E-021, E2E-024 and E2E-025 have isolated Chromium/API PASS evidence. Windows installer component journeys pass on hosted runners.
- Full production E2E is not claimed. Hosted durable volume, approved legacy migration, live OAuth/two-tenant staging, live Ollama/Gemini fallback, deployed Windows Agent, production telemetry, signed release and full fresh-install-to-export journey remain BLOCKED/UNKNOWN.
- No production database/volume, paid infrastructure, live provider credentials, user data or protected Owner Friend data was changed.
- This section supersedes earlier chronological snapshots in this progress file that state the branch had no PR or cite older branch heads.


## Post-merge verification

- PR #129 is CLOSED / MERGED; merge commit `3faca55e0afd017c7970c576339d0af3b16ae977` is the main branch integration point.
- The 103 PR-head check runs on `d1a6a7272f51c6dd73540c5fc20782f98f56e0de` completed with 99 success, 4 skipped, 0 failures and 0 pending before merge.
- The documentation reconciliation that follows this merge is isolated on `docs/e2e-evidence-reconciliation`; it does not repeat the implementation diff.

## Follow-up audit branch verification — 2026-11-29

- Review PR: https://github.com/phakphum12345/Drive-letter/pull/131
- Follow-up API/Auth run #46266153987 on exact code SHA `793602eb1314f90f8e88339c744d66a0c2326540`: all four jobs completed successfully (Python API/OTP and inventory validator, Package Control Chromium E2E, Owner Special Flutter analyze/tests, Windows launcher syntax).
- The run recorded 519 Python API tests / 5 skipped and 10 inventory consistency tests. Later documentation-only commits are not represented as tested code changes; PR #131 must pass on its exact final head.
- API-key lifecycle remains PARTIAL because credential digest storage and management metadata/audit are separate writes. Workspace routes remain PARTIAL until per-owner scope is enforced.
- Production remains NOT_READY_FOR_PRODUCTION pending approved hosted storage/RPO-RTO, live OAuth/two-tenant tests, deployed Windows Agent, signed installer/rollback, production telemetry and complete user journey.

## Current mainline audit — 2026-11-29 (PR #132)

This current snapshot supersedes older chronological notes in this file that describe PR #128 as open, PR #124 as untouched, or a prior main SHA as current.

- Canonical repository: `phakphum12345/Drive-letter`.
- Current `main` SHA: `3310539822cce3f112088a5082cefb36ea9aa09f`.
- Latest merged change: PR [#132 — Clarify Cloud storage readiness and provider setup](https://github.com/phakphum12345/Drive-letter/pull/132).
- PR #132 head SHA: `1d116b099afe65b0b6e5a430f8b8f7a06c19bd9b`; merge commit: `3310539822cce3f112088a5082cefb36ea9aa09f`.
- PR #132 exact-head checks: 65 total; 61 success, 4 skipped, 0 failed, 0 pending at merge review.
- Post-merge checks on the merge commit: 59 total; 49 success, 10 skipped, 0 failed, 0 pending at the latest completed inventory.
- Open PRs at the time of this audit: none.
- PR #132 reconciled the unique Cloud + Local storage readiness UI, provider-neutral setup guide, and owner-controlled Render environment placeholder. It did not create a database, set a secret, deploy/restart a service, provision paid infrastructure, or change production data.
- The stale PR #124 branch was superseded by PR #132; PR #128's durable-storage implementation is already included in merged PR #129 and was not duplicated.

### Current decision

**CODE_MERGED; NOT_READY_FOR_PRODUCTION.** Repository CI and source-backed component tests are green for the observed main commit. They do not close the external runtime/staging acceptance gates below.

### Remaining external gates (still BLOCKED / UNKNOWN)

1. Owner-approved hosted PostgreSQL and durable file storage, including restart/reconnect, checksums, backup/restore and measured RPO/RTO.
2. Approved legacy-store mapping, disposable migration rehearsal, reconciliation and rollback.
3. Live OAuth with two independently provisioned staging principals and cross-tenant read/write/delete/export tests.
4. Deployed Windows Agent against a disposable staging API, including enrollment, lease renewal, partition/reconnect, restart, checkpoint resume and duplicate suppression.
5. Production observability, distributed tracing, alert delivery and runbook exercise.
6. Complete fresh-install → sign-in → workspace → research → provider → result/evidence/export → sign-out journey on approved staging.
7. Live Ollama/provider timeout and explicit-consent Gemini fallback with approved test credentials; CA-trusted signed release, SBOM and reproducible provenance.
8. Read-only diagnosis of the user's actual Windows Friend service host; GitHub CI cannot establish local service/listener health.

### Audit and safety rules

- Keep this register open until each external gate has exact environment, tested SHA, reproducible evidence, owner/reviewer and residual-risk statement, or is explicitly blocked with the missing owner action.
- Never infer live service health from source tests or GitHub-hosted runners.
- No production credentials, user data, Owner Friend data, paid resources, Render secrets, deployment settings or service restarts were changed by this audit.
- Skipped checks are recorded as skipped, not silently counted as successful; each workflow's skip policy remains authoritative.

## Workspace owner isolation and record-key integrity — 2026-11-29

- Base `main`: `2025cb342ba069ae8f016261c1c65aabe23df002`; implementation branch: `fix/workspace-owner-isolation-record-key`.
- V2 `/v2/workspaces` now derives `owner_id` only from the verified Research OS session's `user_id` and filters the workspace catalog at the engine query boundary.
- V2 `/v2/workspaces/{workspace_id}/knowledge` passes the same verified owner scope into `WorkspaceKnowledgeEngine.search`; foreign-owner and ownerless legacy workspaces return the same `404 workspace_not_found` response.
- Workspace schema is now version 2 with backward-compatible schema-v1 reads/imports. Legacy workspaces without an owner mapping remain intact on disk but are hidden from owner-scoped reads; no automatic ownership assignment or data migration was performed.
- Knowledge record keys are now `(workspace_id, record_id)`, preventing identical record IDs in separate workspaces from overwriting one another. Regression tests verify both records survive engine restart.
- New workspace creation now requires a non-empty owner_id; ownerless records can enter only through backward-compatible legacy import, not the new creation path.
- Exact final tested head: `30f78a2e9684e77bcd3f8340af1d0ce069059fb8`; workflow run [#46278321275](https://github.com/phakphum12345/Drive-letter/actions/runs/46278321275) PASS.
- Evidence: Python compile PASS; 6 WorkspaceKnowledgeEngine tests PASS; 9 V2 HTTP tests PASS; 10 package/function inventory validator tests PASS; full Research OS API suite 520 tests / 5 skipped PASS.
- Workspace list/search now have source-backed verified GET bindings, per-workspace correlated access events and read-only Function Inspector runners. External log retention/central collection, approved legacy owner mapping and local/durable staging acceptance remain open.
- No production database, user data, Owner Friend data, Render setting, secret, paid infrastructure or running service was changed.


## Workspace Function Inspector and access audit — implementation update

- Owner-scoped V2 workspace listing and knowledge search are exposed through allowlisted same-origin GET-only Function Inspector runners. Workspace IDs and search length are validated client-side; the API also enforces a 256-character query limit and bounded kind filters.
- The API emits correlated `workspace.access` events for catalog, per-workspace metadata and knowledge reads, including denied cross-owner/legacy reads. Events use HMAC-derived pseudonymous owner/workspace references and omit search terms, workspace names and record content.
- Inventory: 18 packages / 76 functions / 16 verified bindings / 1 partial binding / 59 unbound. Package remains PARTIAL for project CRUD, file lifecycle/retention, external log retention, approved legacy owner mapping and staging acceptance.
- Exact implementation code SHA: `75fa59ec58e1085301c10733e2a25486893c61e2`; dedicated workflow [#46286965879](https://github.com/phakphum12345/Drive-letter/actions/runs/46286965879) PASS.
- Evidence on that exact code SHA: Python compile PASS; 6 workspace-engine tests PASS; 10 V2 HTTP tests PASS; 10 package/function inventory validator tests PASS; Node syntax check and Function Inspector DOM harness PASS; full Research OS API regression 521 tests / 5 skipped PASS.
- Security review: HMAC-derived pseudonymous owner/workspace references; no search query, workspace name, record content or credential values in workspace access events. Denied reads fail closed if the access event cannot be emitted.


## Orchestration owner isolation — source/API implementation and regression PASS (2026-11-30)

- Branch: `security/orchestration-owner-isolation`; exact tested SHA: `82662ea6a353c8212cffc5ef7166641050cea1bb`.
- Workflow [#46289293473](https://github.com/phakphum12345/Drive-letter/actions/runs/46289293473) PASS; 524 Research OS API tests / 5 skipped, plus focused workspace, orchestration, persistence, V1/V2 HTTP, inventory and authenticated performance gates.
- Added server-derived owner_id to orchestration records and persistence schema v3. V1 and V2 list/get/timeline and lifecycle mutations now enforce owner scope; client body owner_id is ignored.
- Legacy schema-v1/v2 runs without owner mapping remain unowned and hidden. No ownership was inferred, and no live runtime data was migrated.
- Remaining external acceptance: live OAuth with two independent staging principals and the full staging lifecycle; idempotency/recovery and per-step permission mapping remain implementation gaps. Overall remains NOT_READY_FOR_PRODUCTION.

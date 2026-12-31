# Package and Function Control Surface — Research OS

- Repository: `phakphum12345/Drive-letter`
- Implementation branch: `e2e/full-system-implementation` (merged via PR #129)
- Current main merge SHA: `3faca55e0afd017c7970c576339d0af3b16ae977`
- Follow-up audit branch: `e2e/post-merge-audit-reconciliation`
- Status: **IMPLEMENTATION_IN_PROGRESS**
- This is a source-backed baseline inventory, not a claim that every package is complete.
- Canonical rule: a control surface is executable only when its canonical server/runtime executor, authorization, validated input/output, audit evidence, and exact-SHA tests are present.

## Standard package control page

Every package page must expose:

1. **Overview** — package ID, version, owner, status, environment and source revision.
2. **Runtime** — health, readiness, dependencies, last heartbeat and truthful unavailable state.
3. **Configuration** — validated, secret-safe configuration; never reveal credentials.
4. **Functions** — stable function IDs, schemas, executor binding and capability status.
5. **Permissions** — principal/tenant scope, required role, approval and explicit confirmation.
6. **Executions** — status, duration, retry count, correlation ID and evidence links.

## Standard Function Inspector

Each function must declare:

- stable `package_id/function_id` and version;
- input and output schema;
- authoritative API route and executor implementation;
- required permission and approval rule;
- preview/dry-run behavior for mutations;
- timeout, bounded retry, idempotency and cancellation semantics;
- audit/evidence destination and correlation ID;
- unit, integration, UI and exact-SHA CI evidence.

A button is not an executor. Navigation, local simulation toggles, static cards, browser localStorage and read-only API observations must not be labelled as production execution.

Function bindings are recorded per function in `function_bindings` only after the route, executor, authorization scope, input/output contract, retry behavior, audit destination and source tests are identified. For verified GET bindings, the Function Inspector provides an allowlisted same-origin read-only runner, validates dynamic Job IDs, uses a 15-second abort timeout and no-store fetch, requires JSON responses, redacts token/secret-like fields and bounds displayed output; mutation routes remain unavailable in this runner. Expired worker lease recovery now has a separate owner-scoped GET preview that returns a non-secret SHA-256 lease fingerprint; the Function Inspector exposes the POST transition only after a successful preview and a second user confirmation; the server requires explicit `confirm=true` plus that exact fingerprint and rejects stale/replayed previews. Every declared function now has a machine-readable disposition and source reference in `function_bindings`; non-verified functions keep their explicit `PARTIAL`, `OBSERVE_ONLY`, `MISSING_EXECUTOR`, `BLOCKED_EXTERNAL` or `UNKNOWN` status and remain non-executable in the inspector. The `projects.files/workspace.list` and `knowledge.search` V2 routes now derive `owner_id` exclusively from the verified session principal and enforce it in both workspace listing and the knowledge query boundary. New workspaces require a non-empty owner_id; ownerless workspaces are retained only for legacy import compatibility. Cross-owner and ownerless legacy workspaces return the same 404; record keys are now `(workspace_id, record_id)` and survive restart without cross-workspace overwrite. Both V2 reads now have verified allowlisted same-origin GET runners in the Function Inspector. The API emits correlation-linked, content-free `workspace.access` events with HMAC-derived pseudonymous owner/workspace references for allowed and denied reads; search text, workspace names and record content are omitted. External log retention/central collection and approved legacy owner mapping remain open. The package remains PARTIAL because project CRUD, file lifecycle/retention and local/durable staging acceptance remain outstanding. `api.management/api_key.lifecycle` is PARTIAL because credential digest storage and management metadata/audit are separate writes without a coordinated atomic commit; create/rotate/revoke are not exposed as Inspector controls. Verified GET bindings currently include `web.control_center/jobs.list` (owner-scoped pagination and allowlisted status filters, including RETRY_WAIT and FAILED), `agents.list`, `evidence.read`, `worker.queue/job.lease.recover.preview`, `providers.ai/provider.catalog` and `provider.status`, `identity.sessions/session.status`, `evidence.audit/audit.query`, `projects.files/project.read`, `observability/health.read`, and Owner-only `api.management/api.metadata.read`. The Project Registry route is public and returns catalog metadata only, not user workspace files. The public health route returns service/readiness flags only; metrics, traces and alerts are still absent. API metadata inspection requires OWNER role and returns metadata only; non-OWNER callers receive 403. The session status route verifies the signed cookie and returns only the current account summary; without a valid cookie it returns `connected=false` and no account. The audit query route requires a verified session and filters records by the session user ID. The provider catalog, Project Registry and health routes are public read-only projections; the provider catalog returns provider IDs plus active selection only, never key material. The only mutation exposed is `worker.queue/job.lease.recover`, which requires a fresh owner-scoped preview, a second user confirmation and the exact lease fingerprint; it atomically audits the expired lease as `FAILED` and deliberately does not auto-retry. `web.control_center/agents.list` and `web.control_center/evidence.read` now have bounded `limit/offset` pagination, deterministic ordering and `has_more` metadata; retention policy remains a separate gap.

## Package inventory

The machine register currently covers **18 packages and 76 declared functions**. Every declared function has a machine-readable disposition and source reference: sixteen functions across eight packages have verified executor bindings; 47 functions are source-backed PARTIAL bindings (including API-key cross-store atomicity); 8 are OBSERVE_ONLY, 4 are MISSING_EXECUTOR and 1 is BLOCKED_EXTERNAL. All 60 non-verified functions remain disabled/UNKNOWN or PARTIAL until their authoritative route, permission, audit and exact-SHA evidence are complete.

| Package | Current page state | Function state | Priority gaps |
|---|---|---|---|
| Web Control Center | Existing / partial | Partial | Package/Function Inspector and search/filter exist; jobs.list, agents.list and evidence.read are bound to owner-scoped APIs with bounded pagination; jobs.list also filters allowlisted status values and exposes RETRY_WAIT/FAILED queue states; provider.catalog is a secret-safe public read; `session.status` is a signed-cookie status read that returns the current user summary only; expired-lease recovery has preview-confirm controls; other mutation controls and evidence drill-down remain open |
| Native Control Center | Existing / partial | Partial | Remove ambiguity between navigation/simulation and runtime execution |
| Identity and Sessions | Existing / partial | Partial | `session.status` is bound to signed-cookie `/v1/auth/status`; live OAuth, refresh/revocation and tenant authorization remain open |
| Projects and Files | Existing / partial | Partial | `project.read` is bound to the public Project Registry catalog; V2 workspace.list/knowledge.search enforce verified-session owner scope and have exact-SHA cross-owner regression coverage, but Inspector runners, per-workspace access audit, legacy owner mapping, authoritative CRUD and file upload/edit/delete remain open |
| Research Chat | Existing / partial | Partial | Provider/model/agent routing and durable cross-device history |
| Workflow and Orchestration | Existing / partial | Partial | V1/V2 owner-scoped list/get/timeline/execute/confirm/retry/cancel and legacy fail-closed source tests PASS; live two-principal staging, idempotency/recovery and per-step authorization remain open |
| Agent Runtime | Existing / partial | Partial | Durable cloud dispatch, lease recovery and Windows transport |
| AI Providers and Routing | Existing / partial | Partial | `provider.catalog` is bound to public read-only `/v1/providers` and returns provider IDs/active selection only; `provider.status` is bound to secret-safe read-only `/v1/ai/connections`; `CONFIGURED` means backend credentials/model are present, not that a live provider health check succeeded. `api_fallback_available` is true only when backend credentials, endpoint and model are configured; Flutter labels this `API fallback configured` and uses `Refresh status`, not a fake Connect/Test action. Provider selection has no canonical mutation route (MISSING_EXECUTOR); generation and consent-gated fallback are PARTIAL dispositions pending policy/executor and live staging evidence |
| Plugin Marketplace | Missing | MISSING_EXECUTOR | Manifest, install lifecycle, scoped permissions, secret and audit stores |
| API Management | Existing / partial | Partial | `api.metadata.read` is bound to Owner-only `/platform/v1/apis`; API key lifecycle, publish/disable, usage/cost ledger, durable persistence and credential recovery remain separate controlled gaps |
| Storage / Backup / Recovery | Backend only | Partial | PostgreSQL integration, durable volume, encryption policy, measured RPO/RTO |
| Worker Queue / Dispatch | No user page | Partial | Expired-lease recovery remains manual and audited. Bounded retry/backoff is enabled only for the verified idempotent repo.audit task (max_attempts 1–5, default 3); permanent/exhausted failures become FAILED with dead_lettered_at. jobs.list status filtering exposes RETRY_WAIT and FAILED records. Other task types are never auto-retried; cross-runtime dispatch, checkpoint resume and live Agent restart recovery remain open |
| Local Runtime / Cloud Fallback | Partial | Partial | Local-first proof, explicit consent and no-duplicate recovery |
| Windows Installer / Service | Operations only | Partial | Disposable VM install/upgrade/rollback/uninstall and signature evidence |
| Evidence / Audit | Existing / partial | Partial | `audit.query` is bound to verified-session `/v1/control-center/audits` and filters by user ID; unified provenance, atomicity across all audit stores and retention remain open |
| Observability | Existing / partial | Partial | `health.read` is bound to public `/health`; logs, metrics, tracing and alert backend remain unimplemented |
| GitHub Integration | Read-only | OBSERVE_ONLY | Keep read/write authority separate |
| Owner Friend Runtime | Separate protected surface | BLOCKED_EXTERNAL | Separate approved backup/recovery; never merge its data plane into user tenants |

The read-only inventory API validates all package, binding and control-contract values, projects only allowlisted fields (including safety policy), rejects malformed types and never enables execution. The complete machine-readable register is `current/PACKAGE_FUNCTION_CONTROL_SURFACE.json`.

## Status semantics

- `EXECUTABLE_VERIFIED`: canonical executor + authorization + tests + evidence on exact SHA.
- `PARTIAL`: some paths work; missing acceptance criteria remain explicit.
- `OBSERVE_ONLY`: read-only inspection; no mutation authority.
- `MISSING_EXECUTOR`: UI/API executor does not exist or is not verified.
- `BLOCKED_EXTERNAL`: requires an approved external environment, credential, data owner or infrastructure.
- `UNKNOWN`: evidence is absent. Never convert it to PASS by inference.

## Remaining closure sequence

A. Coordinate API-key credential and metadata/audit persistence with a transaction or recoverable outbox; retain PARTIAL status until failure/restart recovery tests pass.
B. Complete the Function Inspector read-only runner and per-workspace access audit for the owner-scoped V2 workspace routes; approve and rehearse legacy owner mapping before exposing legacy workspaces.
C. Complete live identity/session lifecycle and two-tenant authorization evidence.
D. Complete Windows Agent staging lifecycle, network recovery, checkpoint resume and duplicate suppression.
E. Complete hosted durable storage, backup/restore, migration rehearsal and measured RPO/RTO.
F. Complete production telemetry, signed installer/rollback qualification and the full fresh-install-to-export journey.

PR #129 already integrated the durable-storage implementation represented by PR #128. PR #128 remains an open Draft for historical review but must not be merged separately as duplicate work. PR #131 is the post-merge audit-reconciliation review; it does not claim these remaining product or production gates are closed.

## Release rule

A package can be marked complete only when every exposed function has a canonical executor, permission check, validated schema, failure handling, audit evidence and passing tests. The full platform cannot be marked E2E PASS while a critical gate is `BLOCKED` or `UNKNOWN`. Production, Owner Friend and paid infrastructure are out of scope without separate approval.


### Job queue and dead-letter inspection

The Function Inspector's jobs.list runner now offers an allowlisted status selector and owner-scoped limit/offset pagination. RETRY_WAIT exposes work awaiting backoff; FAILED exposes terminal failures. A non-null dead_lettered_at marks a permanent or exhausted retry as dead-lettered; a FAILED record without that marker can represent manual expired-lease recovery. Automatic retries are server-side allowlisted to the read-only idempotent repo.audit task only.

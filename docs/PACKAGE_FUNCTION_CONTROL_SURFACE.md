# Package and Function Control Surface — Research OS

- Repository: `phakphum12345/Drive-letter`
- Branch: `e2e/full-system-implementation`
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

Function bindings are recorded per function in `function_bindings` only after the route, executor, authorization scope, input/output contract, retry behavior, audit destination and source tests are identified. Unbound functions remain `UNKNOWN` in the inspector. The current verified example is `worker.queue/job.lease.recover`: it is owner-scoped, explicitly user-initiated, atomically audits an expired lease as `FAILED`, and deliberately does not auto-retry to avoid duplicate side effects.

## Package inventory

| Package | Current page state | Function state | Priority gaps |
|---|---|---|---|
| Web Control Center | Existing / partial | Partial | Function inspector, search/filter, evidence drill-down |
| Native Control Center | Existing / partial | Partial | Remove ambiguity between navigation/simulation and runtime execution |
| Identity and Sessions | Existing / partial | Partial | Live OAuth, refresh/revocation, tenant authorization |
| Projects and Files | Existing / partial | Partial | Authoritative CRUD/upload/edit/delete and owner isolation |
| Research Chat | Existing / partial | Partial | Provider/model/agent routing and durable cross-device history |
| Workflow and Orchestration | Existing / partial | Partial | Full owner/non-owner lifecycle, recovery and per-step authorization |
| Agent Runtime | Existing / partial | Partial | Durable cloud dispatch, lease recovery and Windows transport |
| AI Providers and Routing | Existing / partial | Partial | Local Ollama proof, consent-gated cloud fallback, live staging |
| Plugin Marketplace | Missing | MISSING_EXECUTOR | Manifest, install lifecycle, scoped permissions, secret and audit stores |
| API Management | Existing / partial | Partial | Runtime usage ledger, durable persistence, credential recovery |
| Storage / Backup / Recovery | Backend only | Partial | PostgreSQL integration, durable volume, encryption policy, measured RPO/RTO |
| Worker Queue / Dispatch | No user page | Partial | Explicit expired-lease failure/audit exists; automatic retry is withheld until idempotency/checkpoint safety is proven; cross-runtime dispatch, DLQ and restart recovery remain open |
| Local Runtime / Cloud Fallback | Partial | Partial | Local-first proof, explicit consent and no-duplicate recovery |
| Windows Installer / Service | Operations only | Partial | Disposable VM install/upgrade/rollback/uninstall and signature evidence |
| Evidence / Audit | Existing / partial | Partial | Unified provenance, atomicity and retention |
| Observability | Documented only | MISSING_EXECUTOR | Logs, metrics, tracing and alert backend |
| GitHub Integration | Read-only | OBSERVE_ONLY | Keep read/write authority separate |
| Owner Friend Runtime | Separate protected surface | BLOCKED_EXTERNAL | Separate approved backup/recovery; never merge its data plane into user tenants |

The complete machine-readable register is `current/PACKAGE_FUNCTION_CONTROL_SURFACE.json`.

## Status semantics

- `EXECUTABLE_VERIFIED`: canonical executor + authorization + tests + evidence on exact SHA.
- `PARTIAL`: some paths work; missing acceptance criteria remain explicit.
- `OBSERVE_ONLY`: read-only inspection; no mutation authority.
- `MISSING_EXECUTOR`: UI/API executor does not exist or is not verified.
- `BLOCKED_EXTERNAL`: requires an approved external environment, credential, data owner or infrastructure.
- `UNKNOWN`: evidence is absent. Never convert it to PASS by inference.

## Implementation sequence (no PR creation in this workstream)

A. Finish durable storage and recovery (existing PR-B remains separately open and untouched).
B. Identity/session lifecycle and tenant isolation.
C. Worker/Agent lifecycle, dispatch, leases, retry and recovery.
D. Local Ollama primary and explicit-consent cloud fallback.
E. Windows installer/service lifecycle in a disposable VM.
F. Package pages and Function Inspector bound to canonical executors.
G. Observability, 20 critical journeys, security and final release audit.

## Release rule

A package can be marked complete only when every exposed function has a canonical executor, permission check, validated schema, failure handling, audit evidence and passing tests. The full platform cannot be marked E2E PASS while a critical gate is `BLOCKED` or `UNKNOWN`. Production, Owner Friend and paid infrastructure are out of scope without separate approval.

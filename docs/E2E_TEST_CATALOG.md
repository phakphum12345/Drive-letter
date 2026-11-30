# Research OS — E2E Test Catalog

- Catalog ID: ROS-E2E-CATALOG-001
- Baseline SHA: `a11eee71c948045cb4c7d7a6120f0024e18958b5`
- Rule: no PASS without exact execution evidence, timestamp, target environment and artifact/log reference.

## Status key
- READY-TO-RUN: test definition and safe test environment are available.
- BLOCKED: a known prerequisite is missing.
- UNKNOWN: execution or prerequisite evidence is absent.
- PASS/FAIL: reserved for executed tests only.

## Required user journeys

| ID | Journey | Preconditions | Action / expected result | Current actual result | Status |
|---|---|---|---|---|---|
| E2E-001 | Install and first run | Supported Windows test VM; signed artifact; disposable profile | Install, launch, health ready, no data overwritten | Unified Windows Distribution #46262387275 passed clean install, service/API readiness, desktop launch and uninstall on a disposable hosted runner using an explicitly unsigned candidate; signed-artifact/customer VM acceptance remains unverified | UNKNOWN |
| E2E-002 | Authentication/session | Staging API, test OAuth app and test identity | Sign in, obtain session, refresh/status, sign out and revoke | Source tests cover per-session and revoke-all behavior, tampered/corrupt marker fail-closed handling; Chromium session.status verifies connected=true for a signed-in session and connected=false without a cookie; live OAuth/session refresh journey not run | UNKNOWN |
| E2E-003 | Workspace onboarding | Authenticated test user and durable store | Create workspace, reload, verify owner isolation | Exact-SHA source/API evidence on `30f78a2e9684e77bcd3f8340af1d0ce069059fb8`: workspace engine and V2 HTTP owner-scoped list/search tests pass, including cross-owner 404, legacy ownerless hiding, and rejection of new workspace creation without an owner. Workspace creation/reload against an approved durable staging store remains unverified | BLOCKED |
| E2E-004 | Research create/execute/result | Test workspace and configured provider | Submit task, track state, retrieve result and evidence | No live journey executed | UNKNOWN |
| E2E-005 | Local Ollama | Isolated Windows/Linux host with Ollama/model | Health, generate, timeout and recovery | Provider config documented; live model call not run | UNKNOWN |
| E2E-006 | Cloud AI provider | Staging secret and approved quota | Generate through configured provider without leaking key | No credential-backed run | BLOCKED |
| E2E-007 | Local-to-cloud fallback | Both providers available; policy configured | Simulate local outage; verify consent/policy, fallback and return | Implemented per-request consent path: Owner Special Flutter confirmation → authenticated /v1/ai/generate → /owner/chat → FriendRequest → ProviderRouter; default is false, consent is one-request-only, and only a registered Gemini secondary may be tried after the primary local provider fails. API/Auth run #46256427373 on SHA 8fe472e4a92f6db6a72806fc34f294b5d9a734eb: Python 508 tests (4 skipped), HTTP consent payload test, Flutter widget consent/reset test, Flutter analyze/tests, Chromium E2E and Windows launcher all PASS. Live Ollama outage + credential-backed Gemini request and return-to-local on approved staging remain unrun | UNKNOWN |
| E2E-008 | API and database | Staging PostgreSQL, migrations, test identity | CRUD, transaction rollback, restart and reconnect | Cloud Local API Container run #46253090761 on SHA `16e7570532fe11d01c5062995e7036eb5759fa41` passes disposable PostgreSQL integration (4 tests): schema/readiness, CRUD/rollback, concurrent `SKIP LOCKED` Agent claims, lease fencing/expiry recovery, and owner-scoped CloudLocalHTTP dispatch. Durable staging database/volume restart and reconnect qualification remain unrun | BLOCKED |
| E2E-009 | File storage durability | Durable staging volume and test files | Upload, restart service, download and checksum match | Cloud Local API Container run #46256760035 on SHA 414d7dbad991565579e520952f8b0ceec67901e9: disposable Docker named-volume job #141327005065 created a PostgreSQL row, removed the database container, recreated it against the same named volume, and verified the row persisted (`DISPOSABLE_POSTGRES_NAMED_VOLUME_RECREATE=PASS`). This proves CI Docker volume semantics only; hosted Render/staging volume restart, artifact upload/download checksums and measured recovery remain unqualified | BLOCKED |
| E2E-010 | Background job/Agent | Worker and enrolled disposable Agent | Enqueue, claim, lease renew, bounded retry, terminal dead-letter, status inspection, checkpoint, complete, duplicate suppression, expired-lease recovery | Cloud Local API Container run #46259021605 on SHA fb3b7812be64b2e5e7ca7bfe7bb119af9095aff6: 53 tests / 5 skipped; SQLite HTTP and PostgreSQL retry/dead-letter tests, maximum-page pagination, status-filtered RETRY_WAIT/FAILED, and named-volume restart PASS. API/Auth run #46259021611: 514 tests / 5 skipped, Owner Special Flutter, Chromium E2E and Windows launcher all PASS. Windows Local Agent run #46258723785 on SHA c0c0ae8b12a9b8fff2bf039fe1cbbc8b9bd26359 passes source-safety and Windows publish. Live Windows Agent enrollment, network partition/restart, checkpoint resume and cross-worker duplicate suppression remain unrun | BLOCKED |
| E2E-011 | Control Center UI | Running staging API and browser | Login, status, workspace, error/empty/loading states | User Control Center run #46254548456 on SHA `d3e3694718f7fb3727065524f477cc7121617e88` passed Linux/Windows/macOS web checks and Flutter analyze/tests; Package Control Playwright run #46253441314 also passed. Full signed-in staging journey across login/workspace/error/empty/loading states remains unrun | UNKNOWN |
| E2E-012 | Error/retry/timeout | Fault-injection staging environment | Provider/API failure, bounded retry, safe terminal state | Cloud Local run #46259021605 on SHA fb3b7812be64b2e5e7ca7bfe7bb119af9095aff6 validates RETRY_WAIT/backoff, early-claim rejection, max_attempts ceiling, permanent/exhausted dead-letter, and PostgreSQL retry promotion. Automatic retry is restricted server-side to idempotent repo.audit; other task types fail terminally even if retryable=true is requested. jobs.list exposes allowlisted RETRY_WAIT/FAILED status filters with bounded pagination. API/Auth run #46259021611: 514 tests / 5 skipped and Chromium E2E PASS. Live Windows service/API partition and credential-backed provider timeout injection remain unrun | UNKNOWN |
| E2E-013 | Offline/online recovery | Disposable local host | Disconnect/reconnect and reconcile without duplicate writes | No integrated device/network run | UNKNOWN |
| E2E-014 | Security boundaries | Two test users, roles and seeded data | Cross-owner reads/writes denied; revoked token rejected | Source-level API tests assert a second principal receives 404 for another user's job, evidence, checkpoints and V2 workspace knowledge; Cloud Container run #46251863929 on SHA `ad764b04417c0c26f742194ca6790d712e4d994f` passed 45 tests including foreign-owner evidence resolution/recovery, checkpoint resume, job cancellation and Agent revocation returning 404, anonymous requests returning 401, and verification that the original owner's Job/Checkpoint/Agent remain unchanged; identity-context tests reject spoofed owner/profile/session/role headers and validate stable distinct profiles; live staging tenant matrix not run | UNKNOWN |
| E2E-015 | Logs/metrics/diagnostics | Staging telemetry target | Correlation across API/worker/provider; alert fires | Production metrics/tracing/alert backend documented as gap | BLOCKED |
| E2E-016 | Backup/restore | Approved disposable DB and volume | Backup, restore to clean target, verify counts/checksums | No restore evidence inspected | BLOCKED |
| E2E-017 | Upgrade/migration/rollback | Prior release and disposable snapshot | Upgrade, migrate, verify compatibility, rollback | No full installer/data migration run | UNKNOWN |
| E2E-018 | Windows service lifecycle | Disposable supported Windows VM | Install/start/stop/restart/uninstall and preserve data | Unified Windows Distribution #46262387275 and Owner Special Friend Complete #46262387375 passed hosted-runner install/service health/upgrade/uninstall/data-preservation component tests; live staging Agent enrollment, full main-service restart matrix and customer VM remain unrun | BLOCKED |
| E2E-019 | Release artifact integrity | Exact CI artifact, signature/provenance | Verify SHA, signature, SBOM and reproducible metadata | Unified Windows Distribution #46262387275 generated and validated package manifest/SHA-256 and source provenance on synthetic merge SHA `4f56dd42ac9f07523303253410692a9598e9d8d3`; PR artifact is explicitly unsigned, so signature, SBOM and reproducible release evidence remain unverified | UNKNOWN |
| E2E-020 | Full user journey | All above dependencies green | Fresh install → sign in → workspace → research → result → export → sign out | Not executed; upstream P0s open | BLOCKED |

| E2E-021 | Package and Function Control inventory UI | API server, Chromium, synthetic authenticated session | Open `/packages`; search/filter packages; verify empty and API-error states; inspect bindings; call owner-scoped `jobs.list` and `audit.query` with a session; call `session.status` signed-in and signed-out; call public `provider.catalog`, `project.read` `health.read` and `project.read` without a session; verify non-OWNER receives 403 for `api.metadata.read` while OWNER receives 200; verify safe projections, Job ID validation, same-origin/no-store GET, redaction, non-JSON handling, and no controls for unbound functions | Chromium E2E PASS on SHA `a4566d3` (run #46249637037, job #141304689982): page load, search/status filter, empty/error states, authenticated jobs.list/audit.query/session.status, public provider.catalog/project.read/health.read without cookie, safe projections, preview 404, UNKNOWN-function lockout; DOM/API tests cover redaction and safety contracts | PASS |
| E2E-022 | Trusted identity context and tenant isolation | Two synthetic principals and mocked verified-session resolver | Ignore spoofed owner/profile/session/role headers; derive scope only from verified session; ensure distinct users map to distinct stable profile IDs and invalid path components fail closed | API/Auth Python job #141311728270 in run #46251863947 on SHA `ad764b04417c0c26f742194ca6790d712e4d994f` passed 502 tests including spoofed owner/profile/session/role headers, stable/distinct profiles, server-owned Friend owner and invalid user/session scope; Cloud Container run #46251863929 passed the foreign-owner mutation matrix; deployed two-tenant E2E not run | UNKNOWN |
| E2E-023 | OAuth pending-state capacity and expiry | Isolated provider configuration and synthetic OAuth states | Expired states pruned, concurrent mutation protected, pending state bounded at 1,024, over-capacity request fails closed, state consumed once | API/Auth CI on SHA `ebdb14c` passed 501 tests including expiry, hard-capacity and 50 concurrent unique state creations; live provider callback not run | UNKNOWN |
| E2E-024 | Worker lease recovery UI-to-API mutation | Synthetic owner, expired lease, browser and disposable API store | Preview owner-scoped lease; show no raw lease token; require second user confirmation; bind POST to exact current fingerprint; atomically fail job and append audit; reject stale/replay; no automatic retry | API/Auth Chromium job #141311728197 in run #46251863947 on SHA `ad764b04417c0c26f742194ca6790d712e4d994f` passed: the browser used a synthetic session and disposable SQLite store, seeded an expired owner-scoped Agent lease, obtained a real preview, confirmed once through the UI, verified FAILED + cleared lease + recovery audit, then replayed the same fingerprint and received HTTP 409; the same test verifies changing Job ID invalidates a stale preview. No production data or service was used | PASS |

| E2E-025 | Owner-only API metadata read | Synthetic USER and OWNER sessions, ManagementHTTP and Chromium | Open API Management Function Inspector; verify USER receives 403, OWNER receives 200; ensure returned API metadata contains no API key/secret material | Chromium in API/Auth run #46251863947, job #141311728197 on SHA `ad764b04417c0c26f742194ca6790d712e4d994f` verified synthetic USER=403 and OWNER=200; response projection contains no API key or secret material | PASS |
| E2E-026 | Workspace owner isolation and record-key integrity | Two signed synthetic principals, disposable workspace index | List only own workspaces; reject cross-owner/legacy search; preserve duplicate record IDs across workspace restart | Research OS Workspace Owner Isolation run #46278321275 on exact SHA `30f78a2e9684e77bcd3f8340af1d0ce069059fb8`: 6 WorkspaceKnowledgeEngine tests, 9 V2 HTTP tests, 10 package inventory validator tests and full API suite 520 tests / 5 skipped all PASS; two principals received only their own workspace and cross-owner/legacy reads returned indistinguishable 404 responses; duplicate record IDs survived restart | PASS |

## Execution record template

For every run, append a record:

| Field | Required value |
|---|---|
| Test ID | E2E-xxx |
| Commit SHA | Exact tested SHA |
| Environment | OS, version, region, runtime mode |
| Preconditions | Identity, database, provider and data fixture identifiers (never secrets) |
| Action | Exact command or UI sequence |
| Expected | Observable acceptance result |
| Actual | Captured result |
| Evidence | Workflow URL, job log, artifact checksum, redacted trace |
| Status | PASS / FAIL / BLOCKED / UNKNOWN |
| Timestamp | UTC |
| Operator | Responsible actor |

## Safety rules
- Use staging and disposable test identities/data.
- Never run destructive tests against the Owner runtime or user data.
- Never print tokens, OAuth secrets, API keys or connection strings.
- Do not provision paid services without explicit approval.
- Do not treat mocked providers as live-provider proof.
- Do not mark a test PASS based only on source inspection or CI unrelated to the journey.


## Exact current branch-head CI evidence — 2026-11-29

Current branch head: `0bb92a9937075b29067b0eb53502a5da9fa598b0`.

| Workflow | Run | Exact SHA | Result |
|---|---:|---|---|
| V3.5 Master Final Gate | #46259382385 | `0bb92a9937075b29067b0eb53502a5da9fa598b0` | PASS — all nine jobs |
| Research OS API Spine and Authentication CI | #46259382402 | `0bb92a9937075b29067b0eb53502a5da9fa598b0` | PASS — Python API/OTP, Owner Special Flutter analyze/tests, Windows launcher syntax, Package Control Chromium E2E |
| Research OS User Control Center | #46259382468 | `0bb92a9937075b29067b0eb53502a5da9fa598b0` | PASS — Flutter user surfaces and Ubuntu/Windows/macOS checks |

Additional component evidence (code unchanged since the tested SHA as verified by GitHub compare):
- Cloud Local API Container #46259021605 on `fb3b7812be64b2e5e7ca7bfe7bb119af9095aff6`: 53 HTTP tests / 5 skipped; PostgreSQL integration and disposable Docker named-volume recreate PASS.
- Windows Local Agent #46258723785 on `c0c0ae8b12a9b8fff2bf039fe1cbbc8b9bd26359`: source-safety and Windows publish/package PASS.

The latest exact-head CI does not close external staging gates. E2E-021, E2E-024 and E2E-025 have isolated Chromium/API PASS evidence; the full user journey E2E-020 remains BLOCKED. Do not interpret this table as production certification.

## PR #129 exact-head E2E verification — 2026-11-29

- PR head: `d1a6a7272f51c6dd73540c5fc20782f98f56e0de`; main baseline: `47e7792fb58d85bb5e7cbaa4ac417289b7678165`; synthetic Windows merge candidate: `4f56dd42ac9f07523303253410692a9598e9d8d3`.
- PR #129 merged to main as `3faca55e0afd017c7970c576339d0af3b16ae977`.
- GitHub check-runs on the PR head: 103 total, 99 success, 4 skipped, 0 failure, 0 pending.
- V3.5 Master Final Gate #46262387326, API/Auth #46262387366, User Control Center #46262387332, Cloud Local API Container #46262387367, Windows Local Agent #46262387229, Research OS Final Gate #46262387306 and Unified Final Gate #46262387197 all PASS.
- Cloud Local API Container #46262387367: 53 HTTP tests / 5 skipped; 5 PostgreSQL integration tests; disposable Docker named-volume recreate PASS.
- Unified Windows Distribution #46262387275 on synthetic merge candidate `4f56dd42ac9f07523303253410692a9598e9d8d3`: PASS; build/package/manifest, service/API health, desktop launch, install/uninstall and data-preservation journey passed. Artifact ID 15310873168. Candidate is unsigned.
- Owner Special Friend Complete #46262387375 on the same merge candidate: PASS; clean install, provenance, in-place upgrade, uninstall/data preservation and Friend service lifecycle. Validation artifact ID 15311351576.
- E2E-021, E2E-024 and E2E-025 have isolated Chromium/API PASS evidence. Windows installer component journeys pass on hosted runners.
- E2E-001 signed artifact acceptance remains UNKNOWN; E2E-018 live staging Agent/customer VM matrix remains BLOCKED; E2E-019 signing/SBOM/reproducible provenance remains UNKNOWN; E2E-020 full user journey remains BLOCKED.
- Hosted durable volume, approved legacy migration, live OAuth/two-tenant staging, live Ollama/Gemini fallback, deployed Windows Agent and production telemetry remain BLOCKED/UNKNOWN.
- No production database/volume, paid infrastructure, live provider credentials, user data or protected Owner Friend data was changed.


## E2E-026 — Workspace Function Inspector and access audit

- Preconditions: two synthetic principals, disposable workspace index and browser DOM harness.
- Expected: owner-scoped catalog/search through GET-only Inspector; foreign-owner and ownerless legacy workspace reads return the same 404; access events include correlation and HMAC-derived pseudonymous references without query/content leakage.
- Exact implementation code SHA: `75fa59ec58e1085301c10733e2a25486893c61e2`; workflow [#46286965879](https://github.com/phakphum12345/Drive-letter/actions/runs/46286965879) PASS.
- Results: 6 workspace-engine tests, 10 V2 HTTP tests, 10 inventory-validator tests, Node syntax and browser DOM harness PASS; full Research OS API suite 521 tests / 5 skipped PASS.
- Status: PASS for source/API/browser CI scope only. Hosted staging, runtime log retention/central collection and approved legacy owner mapping remain BLOCKED/UNKNOWN; this is not full user-journey acceptance.


## E2E-027 — Orchestration owner isolation and lifecycle authorization

- Exact tested branch SHA: `82662ea6a353c8212cffc5ef7166641050cea1bb`.
- Workflow: [Research OS Workspace and Orchestration Owner Isolation #46289293473](https://github.com/phakphum12345/Drive-letter/actions/runs/46289293473) — PASS.
- Tests: workspace engine 6; orchestration unit 5; orchestration persistence/migration 9; V1 agent HTTP 8; V2 HTTP 11; inventory validator 10; full Research OS API regression 524 tests / 5 skipped — PASS. Authenticated V2 orchestration performance quality gate also passed.
- Server derives `owner_id` exclusively from the verified signed session. Client-supplied `owner_id` is ignored. List/get/timeline/execute/confirm/retry/cancel enforce the same owner boundary; foreign and legacy-unowned runs return indistinguishable not-found responses.
- Orchestration persistence schema v3 stores owner_id. Schema-v1/v2 records without an owner remain unowned and hidden; no owner mapping is inferred or migrated.
- V1 and V2 two-principal regression tests verify foreign read and action denial. OpenAPI now describes owner_id as server-derived and nullable for legacy records.
- This is source/API CI acceptance only. Live OAuth with two independently provisioned staging principals, durable production log retention, and the complete staging journey remain BLOCKED/UNKNOWN. Overall status remains **NOT_READY_FOR_PRODUCTION**.


## E2E-028 — Orchestration lifecycle concurrency and fail-closed cancellation

- Scope: WP-01 in PR [#136](https://github.com/phakphum12345/Drive-letter/pull/136), branch `security/orchestration-owner-isolation`.
- Implementation revision at catalog update: `083d2ec6e8a5d6861ec66a3ff0452441045a7571` (subsequent documentation/workflow commits may advance the head; final evidence must bind to the final exact SHA).
- In-process coordination: execute, confirm, retry and cancel are serialized across validation, state changes, persistence and runtime calls.
- Confirmation: in-flight state is persisted before runtime confirmation. Missing task IDs or confirmation exceptions require reconciliation; no replacement submit is attempted.
- Dispatch: state is persisted before submit; submit exceptions become `reconciliation_required`.
- Cancellation: the current runtime has no cancellation acknowledgement interface. An active or task-backed step therefore remains reconciliation-required; the API must not report external cancellation as successful.
- Deterministic tests added: confirm-vs-confirm; retry-vs-retry; retry-vs-execute; cancel-vs-execute; cancel-vs-submit; duplicate confirmation after completion; execute-vs-execute; submit exception and restart recovery; confirmation after restart with missing runtime task.
- V1/V2 HTTP owner-isolation tests now exercise foreign-owner execute, confirm, retry and cancel, in addition to list/get/timeline.
- **Acceptance status: IN PROGRESS.** The stale external completion callback case cannot be established by the current synchronous in-memory runtime contract; it remains an executor protocol acceptance item for WP-03. Cross-process serialization remains WP-02.
- Exact-head CI and full API regression results must be appended only after the final PR head completes.


## E2E-028 — Orchestration lifecycle concurrency and owner isolation

- Scope: existing PR [#136](https://github.com/phakphum12345/Drive-letter/pull/136), branch `security/orchestration-owner-isolation`.
- Exact tested SHA: `78fd95a85b38b4407fd47a072813e34b68ef07a5`.
- Workflow: [#46336139352](https://github.com/phakphum12345/Drive-letter/actions/runs/46336139352) — **SUCCESS**.
- Full API regression: **534 tests passed, 5 skipped, 0 failures**.
- Focused tests: workspace isolation 6; orchestration unit 5; persistence/lifecycle 19; V1 HTTP 8; V2 HTTP 11; package/function inventory 10.
- Lifecycle matrix covered: confirm-vs-confirm; retry-vs-retry; retry-vs-execute; cancel-vs-execute; cancel-vs-submit; duplicate confirmation after completion; restart recovery after ambiguous execute, confirm, retry and cancel; stale completion after cancellation; foreign-owner execute/confirm/retry/cancel on V1 and V2.
- Expected safety behavior: duplicate requests do not dispatch duplicate tasks; unknown outcomes remain reconciliation-required; stale executor results do not overwrite cancellation/reconciliation; external cancellation is not claimed without acknowledgement.
- **Result: PASS for the current single-process runtime and the tested API surfaces.**
- **Limitations:** no cross-process durable claim/fencing; no executor-side idempotency or operation-status lookup; no authoritative per-step grant source; live OAuth staging remains blocked on credentials.

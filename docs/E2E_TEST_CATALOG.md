# Research OS — E2E Test Catalog

- Catalog ID: ROS-E2E-CATALOG-001
- Baseline SHA: `3faca55e0afd017c7970c576339d0af3b16ae977` (PR #129 merge)
- Rule: no PASS without exact execution evidence, timestamp, target environment and artifact/log reference.

## Status key
- READY-TO-RUN: test definition and safe test environment are available.
- BLOCKED: a known prerequisite is missing.
- UNKNOWN: execution or prerequisite evidence is absent.
- PASS/FAIL: reserved for executed tests only.

## Required user journeys

| ID | Journey | Preconditions | Action / expected result | Current actual result | Status |
|---|---|---|---|---|---|
| E2E-001 | Install and first run | Supported Windows test VM; signed artifact; disposable profile | Install, launch, health ready, no data overwritten | Hosted Windows runner installer component E2E passed clean install and startup on SHA `8447c81633c014ed4c5f0f710fb9994ce212cc7d`; signed production artifact and separately administered disposable VM first-run remain unqualified | UNKNOWN |
| E2E-002 | Authentication/session | Staging API, test OAuth app and test identity | Sign in, obtain session, refresh/status, sign out and revoke | Source tests cover per-session and revoke-all behavior, tampered/corrupt marker fail-closed handling; Chromium session.status verifies connected=true for a signed-in session and connected=false without a cookie; live OAuth/session refresh journey not run | UNKNOWN |
| E2E-003 | Workspace onboarding | Authenticated test user and durable store | Create workspace, reload, verify owner isolation | Live persistence not verified | BLOCKED |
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
| E2E-014 | Security boundaries | Two test users, roles and seeded data | Cross-owner reads/writes denied; revoked token rejected | Source-level API tests assert a second principal receives 404 for another user's job, evidence and checkpoints; Cloud Container run #46251863929 on SHA `ad764b04417c0c26f742194ca6790d712e4d994f` passed 45 tests including foreign-owner evidence resolution/recovery, checkpoint resume, job cancellation and Agent revocation returning 404, anonymous requests returning 401, and verification that the original owner's Job/Checkpoint/Agent remain unchanged; identity-context tests reject spoofed owner/profile/session/role headers and validate stable distinct profiles; live staging tenant matrix not run | UNKNOWN |
| E2E-015 | Logs/metrics/diagnostics | Staging telemetry target | Correlation across API/worker/provider; alert fires | Production metrics/tracing/alert backend documented as gap | BLOCKED |
| E2E-016 | Backup/restore | Approved disposable DB and volume | Backup, restore to clean target, verify counts/checksums | No restore evidence inspected | BLOCKED |
| E2E-017 | Upgrade/migration/rollback | Prior release and disposable snapshot | Upgrade, migrate, verify compatibility, rollback | Hosted Windows runner in-place upgrade passed on SHA `8447c81633c014ed4c5f0f710fb9994ce212cc7d`; legacy data migration rehearsal and rollback remain unrun | UNKNOWN |
| E2E-018 | Windows service lifecycle | Disposable supported Windows VM | Install/start/stop/restart/uninstall and preserve data | Hosted runner component tests pass install, service startup, app-to-service, upgrade, uninstall and protected-data preservation; separately administered VM stop/restart/rollback and long-running staging service recovery remain unqualified | BLOCKED |
| E2E-019 | Release artifact integrity | Exact CI artifact, signature/provenance | Verify SHA, signature, SBOM and reproducible metadata | Hosted Windows artifacts have recorded ZIP/EXE SHA-256 values; final production signature, certificate chain, SBOM and reproducible provenance audit remain unqualified | UNKNOWN |
| E2E-020 | Full user journey | All above dependencies green | Fresh install → sign in → workspace → research → result → export → sign out | Not executed; upstream P0s open | BLOCKED |

| E2E-021 | Package and Function Control inventory UI | API server, Chromium, synthetic authenticated session | Open `/packages`; search/filter packages; verify empty and API-error states; inspect bindings; call owner-scoped `jobs.list` and `audit.query` with a session; call `session.status` signed-in and signed-out; call public `provider.catalog`, `project.read` `health.read` and `project.read` without a session; verify non-OWNER receives 403 for `api.metadata.read` while OWNER receives 200; verify safe projections, Job ID validation, same-origin/no-store GET, redaction, non-JSON handling, and no controls for unbound functions | Chromium E2E PASS on exact PR head `d1a6a7272f51c6dd73540c5fc20782f98f56e0de` (API/Auth run #46262387366, job #141344785935): page load, search/status filter, empty/error states, authenticated jobs.list/audit.query/session.status, public provider.catalog/project.read/health.read without cookie, safe projections, preview 404, UNKNOWN-function lockout; DOM/API tests cover redaction and safety contracts | PASS |
| E2E-022 | Trusted identity context and tenant isolation | Two synthetic principals and mocked verified-session resolver | Ignore spoofed owner/profile/session/role headers; derive scope only from verified session; ensure distinct users map to distinct stable profile IDs and invalid path components fail closed | API/Auth Python job #141311728270 in run #46251863947 on SHA `ad764b04417c0c26f742194ca6790d712e4d994f` passed 502 tests including spoofed owner/profile/session/role headers, stable/distinct profiles, server-owned Friend owner and invalid user/session scope; Cloud Container run #46251863929 passed the foreign-owner mutation matrix; deployed two-tenant E2E not run | UNKNOWN |
| E2E-023 | OAuth pending-state capacity and expiry | Isolated provider configuration and synthetic OAuth states | Expired states pruned, concurrent mutation protected, pending state bounded at 1,024, over-capacity request fails closed, state consumed once | API/Auth CI on SHA `ebdb14c` passed 501 tests including expiry, hard-capacity and 50 concurrent unique state creations; live provider callback not run | UNKNOWN |
| E2E-024 | Worker lease recovery UI-to-API mutation | Synthetic owner, expired lease, browser and disposable API store | Preview owner-scoped lease; show no raw lease token; require second user confirmation; bind POST to exact current fingerprint; atomically fail job and append audit; reject stale/replay; no automatic retry | API/Auth Chromium job #141344785935 in run #46262387366 on exact PR head `d1a6a7272f51c6dd73540c5fc20782f98f56e0de` passed: the browser used a synthetic session and disposable SQLite store, seeded an expired owner-scoped Agent lease, obtained a real preview, confirmed once through the UI, verified FAILED + cleared lease + recovery audit, then replayed the same fingerprint and received HTTP 409; the same test verifies changing Job ID invalidates a stale preview. No production data or service was used | PASS |

| E2E-025 | Owner-only API metadata read | Synthetic USER and OWNER sessions, ManagementHTTP and Chromium | Open API Management Function Inspector; verify USER receives 403, OWNER receives 200; ensure returned API metadata contains no API key/secret material | Chromium in API/Auth run #46262387366, job #141344785935 on exact PR head `d1a6a7272f51c6dd73540c5fc20782f98f56e0de` verified synthetic USER=403 and OWNER=200; response projection contains no API key or secret material | PASS |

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

Reviewed PR head: `d1a6a7272f51c6dd73540c5fc20782f98f56e0de`; merged main SHA: `3faca55e0afd017c7970c576339d0af3b16ae977`.

| Workflow | Run | Exact SHA | Result |
|---|---:|---|---|
| V3.5 Master Final Gate | #46262387326 | `d1a6a7272f51c6dd73540c5fc20782f98f56e0de` | PASS — all nine jobs |
| Research OS API Spine and Authentication CI | #46262387366 | `d1a6a7272f51c6dd73540c5fc20782f98f56e0de` | PASS — Python API/OTP, Owner Special Flutter analyze/tests, Windows launcher syntax, Package Control Chromium E2E |
| Research OS User Control Center | #46262387332 | `d1a6a7272f51c6dd73540c5fc20782f98f56e0de` | PASS — Flutter user surfaces and Ubuntu/Windows/macOS checks |

Additional component evidence (code unchanged since the tested SHA as verified by GitHub compare):
- Cloud Local API Container #46259021605 on `fb3b7812be64b2e5e7ca7bfe7bb119af9095aff6`: 53 HTTP tests / 5 skipped; PostgreSQL integration and disposable Docker named-volume recreate PASS.
- Windows Local Agent #46258723785 on `c0c0ae8b12a9b8fff2bf039fe1cbbc8b9bd26359`: source-safety and Windows publish/package PASS.

The latest exact-head CI does not close external staging gates. E2E-021, E2E-024 and E2E-025 have isolated Chromium/API PASS evidence; the full user journey E2E-020 remains BLOCKED. Do not interpret this table as production certification.

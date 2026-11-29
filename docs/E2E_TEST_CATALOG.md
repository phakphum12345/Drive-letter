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
| E2E-001 | Install and first run | Supported Windows test VM; signed artifact; disposable profile | Install, launch, health ready, no data overwritten | Not executed in this assessment | UNKNOWN |
| E2E-002 | Authentication/session | Staging API, test OAuth app and test identity | Sign in, obtain session, refresh/status, sign out and revoke | Source tests cover per-session and revoke-all behavior, tampered/corrupt marker fail-closed handling; Chromium session.status verifies connected=true for a signed-in session and connected=false without a cookie; live OAuth/session refresh journey not run | UNKNOWN |
| E2E-003 | Workspace onboarding | Authenticated test user and durable store | Create workspace, reload, verify owner isolation | Live persistence not verified | BLOCKED |
| E2E-004 | Research create/execute/result | Test workspace and configured provider | Submit task, track state, retrieve result and evidence | No live journey executed | UNKNOWN |
| E2E-005 | Local Ollama | Isolated Windows/Linux host with Ollama/model | Health, generate, timeout and recovery | Provider config documented; live model call not run | UNKNOWN |
| E2E-006 | Cloud AI provider | Staging secret and approved quota | Generate through configured provider without leaking key | No credential-backed run | BLOCKED |
| E2E-007 | Local-to-cloud fallback | Both providers available; policy configured | Simulate local outage; verify consent/policy, fallback and return | Implemented per-request consent path: Owner Special Flutter confirmation → authenticated /v1/ai/generate → /owner/chat → FriendRequest → ProviderRouter; default is false, consent is one-request-only, and only a registered Gemini secondary may be tried after the primary local provider fails. API/Auth run #46256427373 on SHA 8fe472e4a92f6db6a72806fc34f294b5d9a734eb: Python 508 tests (4 skipped), HTTP consent payload test, Flutter widget consent/reset test, Flutter analyze/tests, Chromium E2E and Windows launcher all PASS. Live Ollama outage + credential-backed Gemini request and return-to-local on approved staging remain unrun | UNKNOWN |
| E2E-008 | API and database | Staging PostgreSQL, migrations, test identity | CRUD, transaction rollback, restart and reconnect | Cloud Local API Container run #46253090761 on SHA `16e7570532fe11d01c5062995e7036eb5759fa41` passes disposable PostgreSQL integration (4 tests): schema/readiness, CRUD/rollback, concurrent `SKIP LOCKED` Agent claims, lease fencing/expiry recovery, and owner-scoped CloudLocalHTTP dispatch. Durable staging database/volume restart and reconnect qualification remain unrun | BLOCKED |
| E2E-009 | File storage durability | Durable staging volume and test files | Upload, restart service, download and checksum match | Cloud Local API Container run #46256760035 on SHA 414d7dbad991565579e520952f8b0ceec67901e9: disposable Docker named-volume job #141327005065 created a PostgreSQL row, removed the database container, recreated it against the same named volume, and verified the row persisted (`DISPOSABLE_POSTGRES_NAMED_VOLUME_RECREATE=PASS`). This proves CI Docker volume semantics only; hosted Render/staging volume restart, artifact upload/download checksums and measured recovery remain unqualified | BLOCKED |
| E2E-010 | Background job/Agent | Worker and enrolled disposable Agent | Enqueue, claim, lease renew, bounded retry, terminal dead-letter, checkpoint, complete, duplicate suppression, expired-lease recovery | Cloud Local API Container run #46257953190 on SHA 958c3741e72e778af81d74de1850bdfb3fce9a8e passes SQLite HTTP retry/dead-letter tests and PostgreSQL retry-wait/backoff/terminal dead-letter integration. Windows Local Agent run #46258005855 on SHA aa5c9d6aa97fda06a308322116c0da3bc082705b passes source-safety and Windows publish; Agent classifies transient failures, sends retryable/failure_code, renews 120-second leases every 30 seconds, and stops work on lease loss. API/Auth run #46257953184: 511 tests / 5 skipped, Owner Special Flutter, Chromium E2E and Windows launcher all PASS. Deployed Windows Agent enrollment, real network partition/restart, checkpoint resume and duplicate suppression across live workers remain unrun | BLOCKED |
| E2E-011 | Control Center UI | Running staging API and browser | Login, status, workspace, error/empty/loading states | User Control Center run #46254548456 on SHA `d3e3694718f7fb3727065524f477cc7121617e88` passed Linux/Windows/macOS web checks and Flutter analyze/tests; Package Control Playwright run #46253441314 also passed. Full signed-in staging journey across login/workspace/error/empty/loading states remains unrun | UNKNOWN |
| E2E-012 | Error/retry/timeout | Fault-injection staging environment | Provider/API failure, bounded retry, safe terminal state | Cloud Local API Container run #46257953190 on SHA 958c3741e72e778af81d74de1850bdfb3fce9a8e passes retryable failure → RETRY_WAIT with 5–60s backoff, early-claim rejection, bounded max_attempts, terminal FAILED/dead_lettered_at, permanent failure without retry, and PostgreSQL retry promotion/dead-letter tests. API/Auth run #46257953184 passes 511 tests / 5 skipped. Windows Agent source-safety + publish passes on SHA aa5c9d6aa97fda06a308322116c0da3bc082705b. Live Windows service/network partition and credential-backed provider timeout fault injection remain unrun | UNKNOWN |
| E2E-013 | Offline/online recovery | Disposable local host | Disconnect/reconnect and reconcile without duplicate writes | No integrated device/network run | UNKNOWN |
| E2E-014 | Security boundaries | Two test users, roles and seeded data | Cross-owner reads/writes denied; revoked token rejected | Source-level API tests assert a second principal receives 404 for another user's job, evidence and checkpoints; Cloud Container run #46251863929 on SHA `ad764b04417c0c26f742194ca6790d712e4d994f` passed 45 tests including foreign-owner evidence resolution/recovery, checkpoint resume, job cancellation and Agent revocation returning 404, anonymous requests returning 401, and verification that the original owner's Job/Checkpoint/Agent remain unchanged; identity-context tests reject spoofed owner/profile/session/role headers and validate stable distinct profiles; live staging tenant matrix not run | UNKNOWN |
| E2E-015 | Logs/metrics/diagnostics | Staging telemetry target | Correlation across API/worker/provider; alert fires | Production metrics/tracing/alert backend documented as gap | BLOCKED |
| E2E-016 | Backup/restore | Approved disposable DB and volume | Backup, restore to clean target, verify counts/checksums | No restore evidence inspected | BLOCKED |
| E2E-017 | Upgrade/migration/rollback | Prior release and disposable snapshot | Upgrade, migrate, verify compatibility, rollback | No full installer/data migration run | UNKNOWN |
| E2E-018 | Windows service lifecycle | Disposable supported Windows VM | Install/start/stop/restart/uninstall and preserve data | Windows Agent source exists; service transport and live test open | BLOCKED |
| E2E-019 | Release artifact integrity | Exact CI artifact, signature/provenance | Verify SHA, signature, SBOM and reproducible metadata | Artifact workflows exist; end-user install/signature audit not run | UNKNOWN |
| E2E-020 | Full user journey | All above dependencies green | Fresh install → sign in → workspace → research → result → export → sign out | Not executed; upstream P0s open | BLOCKED |

| E2E-021 | Package and Function Control inventory UI | API server, Chromium, synthetic authenticated session | Open `/packages`; search/filter packages; verify empty and API-error states; inspect bindings; call owner-scoped `jobs.list` and `audit.query` with a session; call `session.status` signed-in and signed-out; call public `provider.catalog`, `project.read` `health.read` and `project.read` without a session; verify non-OWNER receives 403 for `api.metadata.read` while OWNER receives 200; verify safe projections, Job ID validation, same-origin/no-store GET, redaction, non-JSON handling, and no controls for unbound functions | Chromium E2E PASS on SHA `a4566d3` (run #46249637037, job #141304689982): page load, search/status filter, empty/error states, authenticated jobs.list/audit.query/session.status, public provider.catalog/project.read/health.read without cookie, safe projections, preview 404, UNKNOWN-function lockout; DOM/API tests cover redaction and safety contracts | PASS |
| E2E-022 | Trusted identity context and tenant isolation | Two synthetic principals and mocked verified-session resolver | Ignore spoofed owner/profile/session/role headers; derive scope only from verified session; ensure distinct users map to distinct stable profile IDs and invalid path components fail closed | API/Auth Python job #141311728270 in run #46251863947 on SHA `ad764b04417c0c26f742194ca6790d712e4d994f` passed 502 tests including spoofed owner/profile/session/role headers, stable/distinct profiles, server-owned Friend owner and invalid user/session scope; Cloud Container run #46251863929 passed the foreign-owner mutation matrix; deployed two-tenant E2E not run | UNKNOWN |
| E2E-023 | OAuth pending-state capacity and expiry | Isolated provider configuration and synthetic OAuth states | Expired states pruned, concurrent mutation protected, pending state bounded at 1,024, over-capacity request fails closed, state consumed once | API/Auth CI on SHA `ebdb14c` passed 501 tests including expiry, hard-capacity and 50 concurrent unique state creations; live provider callback not run | UNKNOWN |
| E2E-024 | Worker lease recovery UI-to-API mutation | Synthetic owner, expired lease, browser and disposable API store | Preview owner-scoped lease; show no raw lease token; require second user confirmation; bind POST to exact current fingerprint; atomically fail job and append audit; reject stale/replay; no automatic retry | API/Auth Chromium job #141311728197 in run #46251863947 on SHA `ad764b04417c0c26f742194ca6790d712e4d994f` passed: the browser used a synthetic session and disposable SQLite store, seeded an expired owner-scoped Agent lease, obtained a real preview, confirmed once through the UI, verified FAILED + cleared lease + recovery audit, then replayed the same fingerprint and received HTTP 409; the same test verifies changing Job ID invalidates a stale preview. No production data or service was used | PASS |

| E2E-025 | Owner-only API metadata read | Synthetic USER and OWNER sessions, ManagementHTTP and Chromium | Open API Management Function Inspector; verify USER receives 403, OWNER receives 200; ensure returned API metadata contains no API key/secret material | Chromium in API/Auth run #46251863947, job #141311728197 on SHA `ad764b04417c0c26f742194ca6790d712e4d994f` verified synthetic USER=403 and OWNER=200; response projection contains no API key or secret material | PASS |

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

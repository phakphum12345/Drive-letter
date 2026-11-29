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
| E2E-002 | Authentication/session | Staging API, test OAuth app and test identity | Sign in, obtain session, refresh/status, sign out and revoke | Source tests cover per-session and revoke-all behavior, tampered/corrupt marker fail-closed handling; live OAuth/session refresh journey not run | UNKNOWN |
| E2E-003 | Workspace onboarding | Authenticated test user and durable store | Create workspace, reload, verify owner isolation | Live persistence not verified | BLOCKED |
| E2E-004 | Research create/execute/result | Test workspace and configured provider | Submit task, track state, retrieve result and evidence | No live journey executed | UNKNOWN |
| E2E-005 | Local Ollama | Isolated Windows/Linux host with Ollama/model | Health, generate, timeout and recovery | Provider config documented; live model call not run | UNKNOWN |
| E2E-006 | Cloud AI provider | Staging secret and approved quota | Generate through configured provider without leaking key | No credential-backed run | BLOCKED |
| E2E-007 | Local-to-cloud fallback | Both providers available; policy configured | Simulate local outage; verify consent/policy, fallback and return | Policy/runtime E2E not evidenced | UNKNOWN |
| E2E-008 | API and database | Staging PostgreSQL, migrations, test identity | CRUD, transaction rollback, restart and reconnect | Cloud mode requires PostgreSQL; no DB provisioned/tested | BLOCKED |
| E2E-009 | File storage durability | Durable staging volume and test files | Upload, restart service, download and checksum match | Legacy file-backed persistence not qualified | BLOCKED |
| E2E-010 | Background job/Agent | Worker and enrolled disposable Agent | Enqueue, claim, lease renew, checkpoint, complete, duplicate suppression, expired-lease recovery | Source tests cover enrollment/heartbeat/claim/lease/checkpoint/evidence plus owner-scoped lease preview, explicit fingerprint confirmation, stale/replay rejection and atomic recovery audit; automatic replay is withheld; cloud dispatch and Windows Agent transport not run | BLOCKED |
| E2E-011 | Control Center UI | Running staging API and browser | Login, status, workspace, error/empty/loading states | HTML/Flutter surfaces exist; browser journey not run | UNKNOWN |
| E2E-012 | Error/retry/timeout | Fault-injection staging environment | Provider/API failure, bounded retry, safe terminal state | Unit tests exist; integrated failure run not performed | UNKNOWN |
| E2E-013 | Offline/online recovery | Disposable local host | Disconnect/reconnect and reconcile without duplicate writes | No integrated device/network run | UNKNOWN |
| E2E-014 | Security boundaries | Two test users, roles and seeded data | Cross-owner reads/writes denied; revoked token rejected | Source-level API tests assert a second principal receives 404 for another user's job, evidence and checkpoints; identity-context tests verify client-supplied owner/profile/session headers are ignored and distinct principals receive distinct stable profile IDs; live staging tenant matrix not run | UNKNOWN |
| E2E-015 | Logs/metrics/diagnostics | Staging telemetry target | Correlation across API/worker/provider; alert fires | Production metrics/tracing/alert backend documented as gap | BLOCKED |
| E2E-016 | Backup/restore | Approved disposable DB and volume | Backup, restore to clean target, verify counts/checksums | No restore evidence inspected | BLOCKED |
| E2E-017 | Upgrade/migration/rollback | Prior release and disposable snapshot | Upgrade, migrate, verify compatibility, rollback | No full installer/data migration run | UNKNOWN |
| E2E-018 | Windows service lifecycle | Disposable supported Windows VM | Install/start/stop/restart/uninstall and preserve data | Windows Agent source exists; service transport and live test open | BLOCKED |
| E2E-019 | Release artifact integrity | Exact CI artifact, signature/provenance | Verify SHA, signature, SBOM and reproducible metadata | Artifact workflows exist; end-user install/signature audit not run | UNKNOWN |
| E2E-020 | Full user journey | All above dependencies green | Fresh install → sign in → workspace → research → result → export → sign out | Not executed; upstream P0s open | BLOCKED |

| E2E-021 | Package and Function Control inventory | API server, package inventory and authenticated test session | Open `/packages`, load `/v1/control-center/packages`, filter packages, inspect bindings, run only allowlisted same-origin GET functions, verify strict Job ID validation, 15-second timeout, JSON response handling, no-store reads, token/secret redaction and ensure no mutation route is exposed through the read-only runner; verify lease recovery preview is owner-scoped, the Inspector requires a separate user confirmation, POST recovery requires the exact fresh fingerprint, and stale/replayed confirmation is rejected, and unbound UNKNOWN functions never expose execution controls | Source/API tests cover inventory schema, Function Inspector contract, GET allowlist and Node syntax; Chromium/Playwright CI PASS on SHA `3dd7600`: actual page load, search/status filters, empty/error states, authenticated jobs.list, real owner-scoped lease preview, mocked eligible preview + explicit confirmation POST, and UNKNOWN-function lockout. Backend confirmation semantics are separately verified by Python API tests | UNKNOWN |
| E2E-022 | Trusted identity context and tenant isolation | Two synthetic principals and mocked verified-session resolver | Ignore spoofed owner/profile/session/role headers; derive scope only from verified session; ensure distinct users map to distinct stable profile IDs and invalid path components fail closed | Unit tests added for spoofed headers, stable/distinct profiles, server-owned Friend owner and invalid user/session scope; deployed two-tenant E2E not run | UNKNOWN |
| E2E-023 | OAuth pending-state capacity and expiry | Isolated provider configuration and synthetic OAuth states | Expired states pruned, concurrent mutation protected, pending state bounded at 1,024, over-capacity request fails closed, state consumed once | Source tests cover expired-state pruning, hard capacity rejection and 50 concurrent unique login-state creations; live provider callback not run | UNKNOWN |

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

# Research OS — Final E2E Evidence Index

- PR: https://github.com/phakphum12345/Drive-letter/pull/129
- Exact PR head: `d1a6a7272f51c6dd73540c5fc20782f98f56e0de`
- Windows PR merge-candidate: `4f56dd42ac9f07523303253410692a9598e9d8d3`
- Main baseline: `47e7792fb58d85bb5e7cbaa4ac417289b7678165`
- Merged to main: `3faca55e0afd017c7970c576339d0af3b16ae977`
- Date: 2026-11-29

## Exact PR-head CI evidence

| Workflow | Run | Exact PR head | Result |
|---|---:|---|---|
| V3.5 Master Final Gate | #46262387326 | `d1a6a7272f51c6dd73540c5fc20782f98f56e0de` | PASS — all nine jobs |
| API Spine and Authentication CI | #46262387366 | `d1a6a7272f51c6dd73540c5fc20782f98f56e0de` | PASS — Python API/OTP, Flutter, Windows launcher, Chromium |
| User Control Center | #46262387332 | `d1a6a7272f51c6dd73540c5fc20782f98f56e0de` | PASS — Flutter, Ubuntu, Windows, macOS |
| Cloud Local API Container | #46262387367 | `d1a6a7272f51c6dd73540c5fc20782f98f56e0de` | PASS — 53 HTTP tests / 5 skipped; 5 PostgreSQL integration tests; named-volume recreate |
| Windows Local Agent | #46262387229 | `d1a6a7272f51c6dd73540c5fc20782f98f56e0de` | PASS — source safety and Windows publish/package |
| Research OS Final Gate | #46262387306 | `d1a6a7272f51c6dd73540c5fc20782f98f56e0de` | PASS |
| Unified Final Gate | #46262387197 | `d1a6a7272f51c6dd73540c5fc20782f98f56e0de` | PASS |

GitHub returned 103 check runs: 99 success, 4 skipped, 0 failures and 0 pending.

## Windows installer evidence

Windows workflows test synthetic merge candidate `4f56dd42ac9f07523303253410692a9598e9d8d3` (parents: main `47e7792fb58d85bb5e7cbaa4ac417289b7678165` and PR head `d1a6a7272f51c6dd73540c5fc20782f98f56e0de`).

| Workflow | Run | Result | Artifact |
|---|---:|---|---|
| Unified Windows Distribution | #46262387275 | PASS — package/manifest, service/API health, desktop launch, install/uninstall and data preservation | ID 15310873168 |
| Owner Special Friend Complete | #46262387375 | PASS — desktop, clean install, upgrade, uninstall/data preservation and Friend service lifecycle | Validation ID 15311351576; setup ID 15310578492 |

PR artifacts are explicitly unsigned candidates; this is not CA-backed signing or production installer certification.

## Browser and API journeys

- E2E-021 Package/Function Control UI: Chromium PASS in API/Auth #46262387366.
- E2E-024 lease recovery: integrated Chromium verifies owner-scoped preview, explicit confirmation, FAILED transition, cleared lease, audit event and stale/replay HTTP 409; historical integrated run #46251863947, with current API/Auth Chromium suite passing on `d1a6a7272f51c6dd73540c5fc20782f98f56e0de`.
- E2E-025 Owner-only API metadata: synthetic USER=403, OWNER=200, secret-safe projection; current API/Auth #46262387366 PASS.

## Inventory and interpretation

- 18 packages; 76 declared functions; 14 verified executor bindings.
- Unbound functions remain partial/UNKNOWN/MISSING_EXECUTOR and are not presented as executable.
- Disposable PostgreSQL named-volume recreation is not hosted-volume certification. Synthetic sessions are not live OAuth or deployed tenant certification. Unsigned installer E2E is not signed release qualification.
- No production credentials, user records, production database, hosted durable volume or Owner Friend data were used.

## Follow-up audit branch verification — 2026-11-29

- Review PR: https://github.com/phakphum12345/Drive-letter/pull/131
- Follow-up API/Auth run #46266153987 on exact code SHA `793602eb1314f90f8e88339c744d66a0c2326540`: all four jobs completed successfully (Python API/OTP and inventory validator, Package Control Chromium E2E, Owner Special Flutter analyze/tests, Windows launcher syntax).
- The run recorded 519 Python API tests / 5 skipped and 10 inventory consistency tests. Later documentation-only commits are not represented as tested code changes; PR #131 must pass on its exact final head.
- API-key lifecycle remains PARTIAL because credential digest storage and management metadata/audit are separate writes. Workspace routes remain PARTIAL until per-owner scope is enforced.
- Production remains NOT_READY_FOR_PRODUCTION pending approved hosted storage/RPO-RTO, live OAuth/two-tenant tests, deployed Windows Agent, signed installer/rollback, production telemetry and complete user journey.
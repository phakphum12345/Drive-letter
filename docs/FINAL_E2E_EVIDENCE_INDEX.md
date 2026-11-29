# Research OS — Final E2E Evidence Index

- Repository: `phakphum12345/Drive-letter`
- Reviewed implementation SHA: `d1a6a7272f51c6dd73540c5fc20782f98f56e0de`
- Merged main SHA: `3faca55e0afd017c7970c576339d0af3b16ae977`
- PR: https://github.com/phakphum12345/Drive-letter/pull/129
- Date: 2026-11-29

## Merge evidence

| Evidence | Result | Link |
|---|---|---|
| PR #129 | Merged | https://github.com/phakphum12345/Drive-letter/pull/129 |
| Merge commit | `3faca55e0afd017c7970c576339d0af3b16ae977` is verified as `main` | https://github.com/phakphum12345/Drive-letter/commit/3faca55e0afd017c7970c576339d0af3b16ae977 |
| PR-head check runs | 99 success / 4 conditional skips; 0 failed; 0 pending | https://github.com/phakphum12345/Drive-letter/commit/d1a6a7272f51c6dd73540c5fc20782f98f56e0de/checks |

## Exact-head workflow evidence

Every run below tested exact implementation SHA `d1a6a7272f51c6dd73540c5fc20782f98f56e0de`.

| Evidence | Result | Link |
|---|---|---|
| V3.5 Master Final Gate #46262387326 | PASS | https://github.com/phakphum12345/Drive-letter/actions/runs/46262387326 |
| API/Auth #46262387366 | PASS | https://github.com/phakphum12345/Drive-letter/actions/runs/46262387366 |
| User Control Center #46262387332 | PASS | https://github.com/phakphum12345/Drive-letter/actions/runs/46262387332 |
| Cloud Local API Container #46262387367 | PASS | https://github.com/phakphum12345/Drive-letter/actions/runs/46262387367 |
| Windows Local Agent #46262387229 | PASS | https://github.com/phakphum12345/Drive-letter/actions/runs/46262387229 |
| Unified Windows Distribution #46262387275 | PASS | https://github.com/phakphum12345/Drive-letter/actions/runs/46262387275 |
| Unified release decision #46262387197 | PASS | https://github.com/phakphum12345/Drive-letter/actions/runs/46262387197 |
| Research OS Final Gate #46262387306 | PASS | https://github.com/phakphum12345/Drive-letter/actions/runs/46262387306 |
| Research OS CI #46262387452 | PASS | https://github.com/phakphum12345/Drive-letter/actions/runs/46262387452 |

## Component evidence

| Evidence | Tested SHA | Result | Link |
|---|---|---|---|
| Cloud Local API Container #46262387367 | `d1a6a7272f51c6dd73540c5fc20782f98f56e0de` | PASS; disposable PostgreSQL integration and container smoke | https://github.com/phakphum12345/Drive-letter/actions/runs/46262387367 |
| Windows Local Agent #46262387229 | `d1a6a7272f51c6dd73540c5fc20782f98f56e0de` | Source-safety and Windows publish/package PASS | https://github.com/phakphum12345/Drive-letter/actions/runs/46262387229 |
| V3 Windows installer #46260180981 | `8447c81633c014ed4c5f0f710fb9994ce212cc7d` | Clean install, startup, app-to-service, upgrade, uninstall and data-preservation PASS | https://github.com/phakphum12345/Drive-letter/actions/runs/46260180981 |
| Unified Windows Distribution #46260180995 | `8447c81633c014ed4c5f0f710fb9994ce212cc7d` | `WINDOWS_INSTALL_E2E=PASS`; artifact 15310447066; ZIP SHA-256 `89858423fa4260e8d5aaba6542f791ee415af04f39e22105be7339b17096e0ce` | https://github.com/phakphum12345/Drive-letter/actions/runs/46260180995 |
| Owner Special installer #46260180925 | Previous component SHA | Install, provenance, upgrade, uninstall and data-preservation PASS; artifact 15310277593; ZIP SHA-256 `8106088f0e2906789c061f994a167fb119b048f3a1802bb52ac5c67b59ebe2cb` | https://github.com/phakphum12345/Drive-letter/actions/runs/46260180925 |
| Owner Special Build Identity Gate #46260181057 | Previous component SHA | Installer E2E PASS and EXE SHA-256 verified; artifact 15310415961 | https://github.com/phakphum12345/Drive-letter/actions/runs/46260181057 |

## Browser and API journeys

- E2E-021 Package Control UI: PASS on PR head; Chromium covers package search/status filters, owner-scoped reads, safe projections, error states and unbound-function lockout.
- E2E-024 lease recovery: PASS; integrated Chromium preview/confirm/replay journey reaches the disposable API and verifies stale/replay rejection.
- E2E-025 Owner-only API metadata RBAC: PASS; USER receives 403, OWNER receives 200 and secret-safe metadata.
- The package/function inventory contains 18 packages, 76 declared functions, 14 verified executor bindings across 8 packages, 3 source-backed partial bindings and 59 functions with no verified executor binding. Partial workspace routes remain disabled until tenant ownership is enforced; API-key lifecycle remains partial until metadata and credential writes are atomic.

## Evidence interpretation and remaining boundary

A workflow result applies to its exact tested SHA and environment. Disposable Docker named-volume tests are not hosted-volume certification. Chromium with synthetic sessions is not live OAuth or deployed multi-tenant certification. Hosted Windows runner tests are component-level evidence, not production VM qualification or a signed production installer.

P0 external gates remain open: hosted durable volume/RPO-RTO, live OAuth with independently provisioned tenants, deployed Windows Agent, full installer rollback/signature verification, production telemetry/alerts and the full user journey. See `docs/FINAL_REMAINING_GAP_REGISTER.md`.

No secret values, user records, production logs or Owner Friend data are included in this index.

## Post-merge main and follow-up branch verification

| Evidence | Result | Link |
|---|---|---|
| PR #129 merge commit checks | 72 checks: 58 success, 13 skipped, 1 cancelled; 0 failures. The cancelled optional check was canonical installer generation; Unified Windows Distribution and Owner Special build gates passed. | https://github.com/phakphum12345/Drive-letter/commit/3faca55e0afd017c7970c576339d0af3b16ae977/checks |
| Research OS Unified Final Gate #46264437797 | PASS | https://github.com/phakphum12345/Drive-letter/actions/runs/46264437797 |
| Research OS Gate #46264437839 | PASS | https://github.com/phakphum12345/Drive-letter/actions/runs/46264437839 |
| Research OS CI #46264437813 | PASS | https://github.com/phakphum12345/Drive-letter/actions/runs/46264437813 |
| Unified Windows Distribution #46264446372 | PASS | https://github.com/phakphum12345/Drive-letter/actions/runs/46264446372 |
| Owner Special Friend Complete #46264437841 | PASS | https://github.com/phakphum12345/Drive-letter/actions/runs/46264437841 |
| Follow-up audit branch API/Auth #46266153987 on `793602eb1314f90f8e88339c744d66a0c2326540` | PASS; 519 API tests / 5 skipped, 10 inventory consistency tests, Chromium, Flutter analyze/tests and Windows launcher syntax | https://github.com/phakphum12345/Drive-letter/actions/runs/46266153987 |

The follow-up API-key route test proves OWNER-only lifecycle routing, secret-safe list/get, rotation and revocation behavior. It does not close cross-store atomicity; that function remains PARTIAL.

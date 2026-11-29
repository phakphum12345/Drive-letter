# Research OS — Final E2E Evidence Index

- Repository: `phakphum12345/Drive-letter`
- Reviewed SHA: `0bb92a9937075b29067b0eb53502a5da9fa598b0`
- Date: 2026-11-29

## Exact-head CI evidence

| Evidence | SHA | Result | Link |
|---|---|---|---|
| V3.5 Master Final Gate #46259382385 | `0bb92a9937075b29067b0eb53502a5da9fa598b0` | PASS | https://github.com/phakphum12345/Drive-letter/actions/runs/46259382385 |
| API/Auth #46259382402 | `0bb92a9937075b29067b0eb53502a5da9fa598b0` | PASS | https://github.com/phakphum12345/Drive-letter/actions/runs/46259382402 |
| User Control Center #46259382468 | `0bb92a9937075b29067b0eb53502a5da9fa598b0` | PASS | https://github.com/phakphum12345/Drive-letter/actions/runs/46259382468 |

## Component evidence

| Evidence | Tested SHA | Result | Link |
|---|---|---|---|
| Cloud Local API Container #46259021605 | `fb3b7812be64b2e5e7ca7bfe7bb119af9095aff6` | 53 tests / 5 skipped; PostgreSQL integration and disposable named-volume recreate PASS | https://github.com/phakphum12345/Drive-letter/actions/runs/46259021605 |
| Windows Local Agent #46258723785 | `c0c0ae8b12a9b8fff2bf039fe1cbbc8b9bd26359` | Source-safety and Windows publish/package PASS | https://github.com/phakphum12345/Drive-letter/actions/runs/46258723785 |
| API/Auth with 514 Python tests #46259021611 | `fb3b7812be64b2e5e7ca7bfe7bb119af9095aff6` | PASS; Chromium, Flutter and Windows launcher also passed | https://github.com/phakphum12345/Drive-letter/actions/runs/46259021611 |

## Browser and API journeys

- E2E-021 Package Control UI: exact browser evidence on current head is included in API/Auth run #46259382402.
- E2E-024 lease recovery: earlier exact integrated Chromium evidence on SHA `ad764b04417c0c26f742194ca6790d712e4d994f`, run #46251863947; current API/Auth Chromium suite also passed on `0bb92a9937075b29067b0eb53502a5da9fa598b0`.
- E2E-025 Owner-only API metadata RBAC: integrated Chromium USER=403 / OWNER=200 and secret-safe projection on SHA `ad764b04417c0c26f742194ca6790d712e4d994f`; current API/Auth Chromium suite passed on `0bb92a9937075b29067b0eb53502a5da9fa598b0`.

## Evidence interpretation

A workflow result applies to its exact tested SHA and test environment. Component evidence on earlier SHAs is carried forward only where the GitHub compare confirms the relevant implementation files are unchanged. Disposable Docker named-volume tests are not hosted-volume certification. Chromium with synthetic sessions is not live OAuth or deployed multi-tenant certification. Windows publish is not installer lifecycle qualification.

No secret values, user records, production logs or Owner Friend data are included in this index.

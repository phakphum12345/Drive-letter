# Research OS — Final Security Audit

- Reviewed implementation SHA: `d1a6a7272f51c6dd73540c5fc20782f98f56e0de`
- Merged main SHA: `3faca55e0afd017c7970c576339d0af3b16ae977`
- Date: 2026-11-29
- Decision: **SOURCE_AND_CI_CONTROLS_PASS; INDEPENDENT_AND_STAGING_SECURITY_VALIDATION_OPEN**

## Verified controls

- Session revocation markers use strict session ID validation, atomic write/replace and fail-closed handling for corrupt revoke-all markers.
- OAuth pending-state storage is bounded, expiry-pruned and synchronized; tests cover expiry, capacity and concurrent creation.
- Owner identity and tenant scope derive from verified server-side session context; spoofed owner/profile/session/role headers are rejected or ignored.
- Synthetic cross-owner attempts against jobs, evidence, checkpoints and Agents are denied without mutating the legitimate owner's records.
- Expired Agent lease recovery uses an owner-scoped preview, non-secret SHA-256 fingerprint, explicit confirmation, transactional stale/replay rejection and an audit record. It does not automatically retry.
- Package inventory is read-only and projects allowlisted metadata. Function Inspector reads use exact route allowlists, same-origin credentials, no-store, bounded timeout/output and secret-like field redaction.
- Owner-only API metadata read is tested as USER=403 and OWNER=200; returned metadata excludes key/secret values.
- Local-to-cloud fallback defaults off, requires per-request consent, and permits only a configured Gemini secondary after local provider failure. User disclosure explains that prompt/context may leave the device and may incur charges.

## Explicitly withheld controls

- `projects.files/workspace.list` and `knowledge.search` have source-backed routes but remain PARTIAL: a signed session is required, yet per-owner workspace authorization is not enforced at the storage/query boundary. They are not added to the Function Inspector allowlist.
- `api.management/api_key.lifecycle` has OWNER-only routes and digest-only key persistence; list/get omit raw secrets and create/rotate return the secret once. The credential store and management metadata/audit are separate writes, so cross-store atomicity/recovery is not proven. The lifecycle remains PARTIAL and no mutation control is exposed in the Inspector.

## Test evidence

PR #129 was merged as `3faca55e0afd017c7970c576339d0af3b16ae977`. Its exact reviewed head had 43 successful workflow runs and 103 check runs (99 success, 4 conditional skips). This is repository CI evidence, not an independent penetration test or live staging security certification.


- Exact-head API/Auth #46262387366: PASS, including Python API/OTP, Owner Special Flutter, Windows launcher syntax and Chromium Package Control E2E.
- Exact-head V3.5 Final Gate #46262387326: PASS.
- Cloud Local API Container #46262387367: disposable PostgreSQL/HTTP tests PASS.
- Tenant mutation matrix and identity-context tests are documented in `docs/E2E_TEST_CATALOG.md`.

## Residual risks / not verified

- No independent penetration test, SAST/DAST sign-off, threat-model review or deployed staging tenant matrix is evidenced here.
- Live OAuth callback/refresh/revocation against an approved provider app has not been run.
- Production secrets management, rotation, key ownership and encrypted secret backup are not certified.
- Production telemetry/alert routing, audit retention/tamper-evidence and incident response are not validated.
- Plugin marketplace lifecycle and many package mutation functions remain unbound. They must remain disabled/UNKNOWN until canonical executor, permission, schema, audit and tests exist.
- Owner Friend is a separate protected runtime and is excluded from generic tenant storage and restore.

## Audit conclusion

Source-level security controls and repository CI are passing. This is not an independent security certification or production authorization. Keep live OAuth, provider credentials, Owner Friend data, production database and paid infrastructure out of scope until separately approved.

- Follow-up API/Auth #46266153987 on exact SHA `793602eb1314f90f8e88339c744d66a0c2326540`: PASS; includes 519 Python API tests / 5 skipped, 10 inventory consistency tests, Chromium E2E, Flutter analyze/tests and Windows launcher syntax.
- The new API-key lifecycle HTTP test verifies OWNER-only access, safe list/get projections, one-time secret return, rotation and revocation. It does not prove atomicity across the credential and management metadata stores; that operation remains PARTIAL.

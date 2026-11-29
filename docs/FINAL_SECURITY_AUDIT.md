# Research OS — Final Security Audit

- Reviewed PR head: `d1a6a7272f51c6dd73540c5fc20782f98f56e0de`
- Windows merge-candidate: `4f56dd42ac9f07523303253410692a9598e9d8d3`
- Merged to main: `3faca55e0afd017c7970c576339d0af3b16ae977`
- Date: 2026-11-29
- Decision: **SOURCE_AND_CI_CONTROLS_PASS; INDEPENDENT_AND_STAGING_SECURITY_VALIDATION_OPEN**

## Verified controls

- Session revocation markers use strict session ID validation, atomic write/replace and fail-closed handling for corrupt revoke-all markers.
- OAuth pending-state storage is bounded, expiry-pruned and synchronized; tests cover expiry, capacity and concurrent creation.
- Owner identity and tenant scope derive from verified server-side session context; spoofed owner/profile/session/role headers are rejected or ignored.
- Synthetic cross-owner attempts against jobs, evidence, checkpoints and Agents are denied without mutating the legitimate owner's records.
- Expired Agent lease recovery uses owner-scoped preview, non-secret SHA-256 fingerprint, explicit confirmation, transactional stale/replay rejection and audit record. It does not automatically retry.
- Package inventory is read-only and projects allowlisted metadata. Function Inspector reads use exact route allowlists, same-origin credentials, no-store, bounded timeout/output and secret-like field redaction.
- Owner-only API metadata read is tested as USER=403 and OWNER=200; returned metadata excludes key/secret values.
- Local-to-cloud fallback defaults off, requires per-request consent, and permits only a configured Gemini secondary after local provider failure. User disclosure explains that prompt/context may leave the device and may incur charges.
- Windows installer workflows use disposable hosted runners and CI mock providers; uninstall checks preserve runner test data and do not touch protected user data.

## Exact-head evidence

- V3.5 Final Gate #46262387326 — PASS.
- API/Auth #46262387366 — PASS, including Python API/OTP, Flutter analyze/tests, Windows launcher syntax and Chromium Function Inspector E2E.
- Cloud Local API Container #46262387367 — PASS.
- Unified Windows Distribution #46262387275 and Owner Special Friend Complete #46262387375 — PASS on synthetic merge candidate `4f56dd42ac9f07523303253410692a9598e9d8d3`.

## Residual risks / not verified

- No independent penetration test, SAST/DAST sign-off, threat-model review or deployed staging tenant matrix.
- Live OAuth callback/refresh/revocation against an approved provider app has not been run.
- Production secrets management, rotation, key ownership and encrypted secret backup are not certified.
- Production telemetry/alert routing, audit retention/tamper-evidence and incident response are not validated.
- Plugin marketplace lifecycle and many package mutation functions remain unbound; they must remain disabled/UNKNOWN until canonical executor, permission, schema, audit and tests exist.
- Owner Friend is a separate protected runtime and is excluded from generic tenant storage and restore.

## Conclusion

Source-level security controls and repository CI are passing. This is not independent security certification or production authorization. Keep live OAuth, provider credentials, Owner Friend data, production database and paid infrastructure out of scope until separately approved.

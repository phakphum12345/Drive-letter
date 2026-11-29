# Research OS — Final Security Audit

- Reviewed SHA: `0bb92a9937075b29067b0eb53502a5da9fa598b0`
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

## Test evidence

- Exact-head API/Auth #46259382402: PASS, including Python API/OTP, Owner Special Flutter, Windows launcher syntax and Chromium Package Control E2E.
- Exact-head V3.5 Final Gate #46259382385: PASS.
- Cloud Local API Container #46259021605: disposable PostgreSQL/HTTP tests PASS.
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

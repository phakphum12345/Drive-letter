# Research OS — Final Data Durability Report

- Reviewed implementation SHA: `d1a6a7272f51c6dd73540c5fc20782f98f56e0de`
- Merged main SHA: `3faca55e0afd017c7970c576339d0af3b16ae977`
- Date: 2026-11-29
- Decision: **LOCAL_AND_DISPOSABLE_TESTS_PASS; HOSTED_DURABILITY_NOT_QUALIFIED**

## Implemented

- Versioned backup manifest records SHA-256 and size for regular files.
- Backup is built to a temporary archive, verified after creation, then atomically published.
- Restore verifies before applying; dry-run is default. Path traversal, duplicate/unmanifested entries, symlink entries, checksum mismatch and overwrite attempts are rejected.
- PowerShell backup/restore scripts delegate to the verified Python implementation; restore requires explicit `-Apply`.
- CloudLocalStore uses bounded PostgreSQL connection pooling, readiness checks, schema migration version record and graceful pool close.
- Local SQLite mode remains supported. Cloud mode fails closed without PostgreSQL.
- Conversation JSON corruption raises an error rather than silently returning an empty history; writes use temp file, flush/fsync and atomic replace.
- A generic idempotent migration adapter exists, but production legacy-store mappings/rehearsal remain unapproved.

## Merge and evidence

PR #129 merged to `main` as `3faca55e0afd017c7970c576339d0af3b16ae977`. The reviewed PR head had 43 successful workflow runs and 99 successful / 4 conditionally skipped check runs.

## Cross-store lifecycle boundary

API-key digests are persisted in `JsonAPIKeyStore`, while application/key metadata and audit events are persisted in `JsonManagementStore`. Create/rotate/revoke operations span these stores without a coordinated atomic transaction or recovery outbox. API-key lifecycle is therefore source-backed PARTIAL, not a durable atomic credential workflow. Workspace/knowledge routes also remain non-executable until owner-scoped storage access is enforced.

## Evidence

- Cloud Local API Container #46262387367 on SHA `fb3b7812be64b2e5e7ca7bfe7bb119af9095aff6`: 53 HTTP tests / 5 skipped; disposable PostgreSQL integration PASS; named-volume recreation PASS.
- V3.5 Final Gate #46262387326 on reviewed SHA `d1a6a7272f51c6dd73540c5fc20782f98f56e0de`: PASS.
- API/Auth #46262387366 on reviewed SHA `d1a6a7272f51c6dd73540c5fc20782f98f56e0de`: PASS.

## Not established

- No Render/Azure hosted durable volume or database was provisioned or restarted.
- No end-to-end artifact upload → service restart → download/checksum journey on hosted storage.
- No approved production/legacy migration mapping or rollback rehearsal.
- Generic backup does not encrypt OAuth/session/API secrets; those are excluded from the generic guarantee. Encryption/key ownership and secure secret backup are not established.
- No measured RPO/RTO, retention/TTL enforcement audit, or disaster-recovery exercise.
- Owner Friend protected data is excluded; no backup or restore of that data was performed.

## Conclusion

Disposable PostgreSQL and backup integrity tests pass, but hosted durability and recovery objectives remain UNKNOWN/BLOCKED. Do not advertise durable production storage, measured RPO/RTO, or complete disaster recovery.

- Follow-up API/Auth #46266153987 on SHA `793602eb1314f90f8e88339c744d66a0c2326540`: PASS; the API-key lifecycle HTTP integration test covers owner authorization, secret-safe list/get, rotation and revocation. The test does not close the documented cross-store atomicity gap.

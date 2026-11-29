# Research OS — Final Data Durability Report

- Reviewed SHA: `0bb92a9937075b29067b0eb53502a5da9fa598b0`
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

## Evidence

- Cloud Local API Container #46259021605 on SHA `fb3b7812be64b2e5e7ca7bfe7bb119af9095aff6`: 53 HTTP tests / 5 skipped; disposable PostgreSQL integration PASS; named-volume recreation PASS.
- V3.5 Final Gate #46259382385 on current SHA `0bb92a9937075b29067b0eb53502a5da9fa598b0`: PASS.
- API/Auth #46259382402 on current SHA `0bb92a9937075b29067b0eb53502a5da9fa598b0`: PASS.

## Not established

- No Render/Azure hosted durable volume or database was provisioned or restarted.
- No end-to-end artifact upload → service restart → download/checksum journey on hosted storage.
- No approved production/legacy migration mapping or rollback rehearsal.
- Generic backup does not encrypt OAuth/session/API secrets; those are excluded from the generic guarantee. Encryption/key ownership and secure secret backup are not established.
- No measured RPO/RTO, retention/TTL enforcement audit, or disaster-recovery exercise.
- Owner Friend protected data is excluded; no backup or restore of that data was performed.

## Conclusion

Disposable PostgreSQL and backup integrity tests pass, but hosted durability and recovery objectives remain UNKNOWN/BLOCKED. Do not advertise durable production storage, measured RPO/RTO, or complete disaster recovery.

# Research OS — Final Data Durability Report

- Reviewed PR head: `d1a6a7272f51c6dd73540c5fc20782f98f56e0de`
- Merged to main: `3faca55e0afd017c7970c576339d0af3b16ae977`
- Date: 2026-11-29
- Decision: **LOCAL_AND_DISPOSABLE_TESTS_PASS; HOSTED_DURABILITY_NOT_QUALIFIED**

## Implemented

- Versioned backup manifest records SHA-256 and size for regular files.
- Backup is built to a temporary archive, verified after creation, then atomically published.
- Restore verifies before applying; dry-run is default. Path traversal, duplicate/unmanifested entries, symlink entries, checksum mismatch and overwrite attempts are rejected.
- PowerShell backup/restore scripts delegate to the verified Python implementation; restore requires explicit `-Apply`.
- Generic backup excludes secret-bearing OAuth/session files and Owner Friend data, and records each exclusion in the manifest.
- CloudLocalStore uses bounded PostgreSQL connection pooling, readiness checks, schema migration version record and graceful pool close.
- Local SQLite mode remains supported. Cloud mode fails closed without PostgreSQL.
- Conversation JSON corruption raises an error rather than silently returning an empty history; writes use temp file, flush/fsync and atomic replace.
- A generic idempotent migration adapter exists, but production legacy-store mappings/rehearsal remain unapproved.

## Exact PR-head evidence

- Cloud Local API Container #46262387367 on `d1a6a7272f51c6dd73540c5fc20782f98f56e0de`: build-and-smoke PASS (53 tests / 5 skipped); PostgreSQL integration PASS (5 tests); disposable Docker named-volume container recreation PASS (`DISPOSABLE_POSTGRES_NAMED_VOLUME_RECREATE=PASS`).
- V3.5 Final Gate #46262387326 and API/Auth #46262387366 on `d1a6a7272f51c6dd73540c5fc20782f98f56e0de`: PASS.

## Not established

- No Render/Azure hosted durable volume or database was provisioned or restarted.
- No end-to-end artifact upload → hosted service restart → download/checksum journey.
- No approved production/legacy migration mapping or rollback rehearsal.
- Generic backup does not encrypt OAuth/session/API secrets and now omits OAuth/session secret files and Owner Friend data from the archive; manifest exclusions are metadata only. Encryption/key ownership and secure secret backup are not established.
- No measured RPO/RTO, retention/TTL enforcement audit, or disaster-recovery exercise.
- Owner Friend protected data is excluded; no backup or restore of that data was performed.

## Conclusion

Disposable PostgreSQL integration and named-volume recreation pass in CI, but hosted durability and recovery objectives remain UNKNOWN/BLOCKED. Do not advertise durable production storage, measured RPO/RTO, or complete disaster recovery.

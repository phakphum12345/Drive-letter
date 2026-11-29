# Research OS Storage Inventory — PR-B

- Repository: `phakphum12345/Drive-letter`
- Scope: source-level inventory and safe durability primitives
- Status: implementation in progress; live cloud database and production restore are not verified
- Safety: no production data was read, migrated, overwritten, or deleted

## Existing persistence boundaries observed

| Area | Implementation | Current durability boundary | PR-B action |
|---|---|---|---|
| Cloud + Local jobs, agents, grants, evidence, checkpoints | `tools/research_os_api/cloud_local_store.py` | SQLite local; PostgreSQL when `RESEARCH_OS_DATABASE_URL` is configured | Preserve SQLite Local Mode; verify PostgreSQL path and schema behavior |
| V3 worker queue/outbox | `v3/research_os_v3/queue.py` | SQLite database file with lease and outbox tables | Inventory schema and restart/recovery tests |
| V3 user data | `v3/research_os_v3/storage.py` | Filesystem roots, user/profile layout | Keep per-user scope; do not migrate live Owner data |
| Conversations | `tools/research_os_api/conversation_store.py` | JSON file; legacy unscoped collection retained | Record legacy compatibility and corruption behavior |
| Sessions/revocation | `tools/research_os_api/auth_session.py` | Per-user filesystem markers | Preserve hashed identity storage keys and legacy revocation reads |
| API keys | `tools/research_os_api/api_key_store.py` | JSON file or in-memory test adapter | Preserve digest-only records |
| OAuth state/tokens | `tools/research_os_api/google_oauth.py` | Backend JSON files | Secret-bearing; never include in unencrypted general backup without approved encryption/key management |
| Control Center audit | `tools/research_os_api/control_center_audit_store.py` | JSON file | Include in inventory; user-scoped records |
| Owner Friend | Owner-specific data root and runtime stores | Deployment-specific; Render Free filesystem is not proof of persistence | Explicitly excluded from automatic backup/restore or migration |
| Artifacts/evidence | Configurable filesystem paths | Depends on deployment mount | Require checksums and external durable mount for cloud guarantees |

## Database policy

- Local Mode remains usable without PostgreSQL.
- Cloud mode must fail closed when PostgreSQL is absent; it must not silently fall back to ephemeral SQLite.
- PostgreSQL connectivity, pooling, migration versioning, readiness, and live restore remain separate release gates.
- No cloud database or paid storage was provisioned by this PR.

## Backup contract

The PR-B backup format uses a versioned manifest and SHA-256 per regular file. Backup archives are written to a temporary file, verified, and atomically published. Restore verifies the complete archive before writing, is dry-run by default, rejects path traversal and duplicate/unmanifested entries, and refuses to overwrite existing destination files. Source data is never deleted.

OAuth tokens, session secrets, API credentials, and Owner Friend data require separately approved encryption and key-management policies before inclusion in a cloud backup. A checksum detects corruption; it does not encrypt data or establish authenticity against an attacker who can rewrite both data and manifest.

## Evidence still required

- Disposable PostgreSQL integration tests for connection failure, reconnect, pool saturation, migrations, and shutdown.
- Durable-volume restart tests on an approved staging deployment.
- Staging-only legacy migration rehearsal with idempotency, duplicate/conflict handling, checkpoint recovery, and source preservation.
- Measured RPO/RTO from actual backup and restore runs.
- Owner Friend backup/restore requires a separately approved data owner, export, encryption, and recovery plan.


## Legacy migration contract added in PR-B

`tools/research_os_api/legacy_migration.py` defines a deterministic migration record and an adapter protocol. It supports dry-run, stable source identity, payload SHA-256 comparison, per-record idempotency checkpoints, and explicit conflict reporting. Its in-memory sink is test-only. A production PostgreSQL sink must commit the imported row and checkpoint atomically and must be validated against a disposable database before any migration is enabled.

The generic engine is not authorization to migrate any live data. It does not scan the filesystem automatically, infer ownership for unscoped records, move OAuth credentials, or delete legacy sources. Ambiguous owner mapping is a conflict requiring explicit resolution.

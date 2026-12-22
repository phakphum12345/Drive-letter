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

## Expanded ownership, classification, retention, and recovery register

The following entries are based on source inspection. A retention period is marked
`UNDEFINED` where the implementation does not enforce a time-based policy; no
retention guarantee should be inferred from filesystem or SQLite persistence.

| Store / data | Owner and scope | Classification | Retention enforced in code | Backup / recovery status |
|---|---|---|---|---|
| `v3/research_os_v3/queue.py` task queue + outbox | V3 service; task/research identifiers | Operational job payload and execution metadata | No general TTL found in inspected queue contract | SQLite file; lease/outbox recovery exists, but not yet wired into the generic backup runner |
| `v3/research_os_v3/storage.py` user layout | User + profile under `users/<user>/profiles/<profile>`; legacy root remains | User data, artifacts, logs, evidence, sessions | UNDEFINED | Per-user path boundary exists; volume backup/restart evidence still required |
| `tools/research_os_api/local_storage.py` | API deployment data root | Mixed user records and application state | UNDEFINED | Defines paths only; durability depends on configured volume |
| `tools/research_os_api/auth_session.py` revocation markers | Hashed user storage scope; per-session and revoke-all markers | Security-sensitive identity/session metadata | No marker expiry/compaction policy observed | Filesystem-backed; generic backup does not include signing secret; backup/restore lifecycle not yet integrated |
| `tools/research_os_api/api_key_store.py` | Principal-scoped key records | Credential-derived secret material (digest/fingerprint only) | Expiry/revocation fields are enforced by lifecycle; physical record pruning not established | JSON atomic replacement; raw API keys are not stored; corruption fails closed |
| `tools/research_os_api/google_oauth.py` | Backend OAuth broker | HIGH: OAuth state, access/refresh tokens, client-secret dependent flow | OAuth state is checked for 10-minute expiry; persisted token lifecycle/cleanup requires separate review | JSON files; explicitly excluded from generic unencrypted backup; encryption/key management and recovery remain BLOCKED |
| `tools/research_os_api/control_center_audit_store.py` | Authenticated user scope; max 100 snapshots/user | Audit / operational evidence | Bounded to 100 records per user | JSON file; corruption and shape errors fail closed; atomic durability/fsync and backup integration require follow-up |
| `tools/research_os_api/conversation_store.py` | User-scoped sessions plus legacy collection | User content / potentially sensitive conversation data | No general TTL established by inspected store | JSON atomic replace + fsync; corrupt JSON, malformed root/collections, and malformed user buckets fail closed; generic backup primitive can include configured data root, but deployment restore remains unverified |

### Storage-wide unresolved controls

- **Retention:** most file-backed stores have no enforced TTL or compaction. Do not describe persistence as a retention policy.
- **Encryption at rest:** generic ZIP backups are integrity-checked, not encrypted. OAuth tokens, session signing secrets, API secrets, and Owner Friend stores remain outside the generic backup guarantee.
- **Atomicity:** atomic file replacement is implemented in selected stores, not proven uniformly across all JSON writers or across filesystem boundaries.
- **Volume durability:** a local path or container volume declaration is not evidence that a hosted platform retains data across restart/redeploy. Require a staging restart test.
- **Recovery ownership:** each future production backup must name a data owner, approved destination, encryption/key owner, retention policy, and restore approver before enabling scheduled backup or restore.
- **RPO/RTO:** no measured values are available from the current source-only and CI evidence. Record as UNKNOWN until measured on disposable staging infrastructure.

This register intentionally does not modify runtime storage paths or migrate existing user data.


## Disposable named-volume restart evidence (CI only)

Cloud Local API Container workflow run #46256760035 on SHA 414d7dbad991565579e520952f8b0ceec67901e9 includes job #141327005065. The job starts PostgreSQL with a disposable Docker named volume, creates a probe row, removes the container, recreates a new PostgreSQL container against the same volume, and verifies the row is still present. The log reports DISPOSABLE_POSTGRES_NAMED_VOLUME_RECREATE=PASS.

This validates the Docker named-volume lifecycle in an isolated GitHub runner. It does not prove that Render Free, a hosted Render disk, Azure storage, or any production/staging deployment has durable storage configured. The staging restart and artifact checksum journey remains BLOCKED until it is executed on an approved durable deployment.

## Friend owner-store restart matrix — local test evidence

The integration test `owner_special/tests/test_friend_storage_restart_matrix.py` exercises the five persistent Friend stores wired by `FriendRuntime.create_owner_special` using a disposable temporary data root:

| Store | Source-defined path under `owners/<owner>` | Test evidence |
|---|---|---|
| Evidence | `evidence/events.jsonl` | Record survives on disk with owner/profile/session metadata; token-like authorization value is redacted before persistence |
| Learning | `learning/learning.json` | Candidate → validated → reusable lifecycle survives runtime recreation and remains owner-filtered |
| Agent traces | `agent/traces.json` | Lifecycle trace survives runtime recreation and owner-filtered lookup |
| Approvals | `agent/approvals.json` | Pending and approved decisions survive separate runtime recreations |
| Schedule previews | `schedule_previews/<profile>/<session>/<preview>.json` | Preview survives runtime recreation and a different owner scope cannot resolve the same preview ID |

Existing `owner_special/tests/test_friend_persistence.py` continues to cover persistent memory restart and owner separation. These tests use synthetic records and temporary directories only; they do not read or modify real Owner Friend data.

**Evidence boundary:** this matrix demonstrates local filesystem persistence across object/runtime recreation. It does not establish persistence across a hosted instance replacement, Render deploy, or disk loss; it does not qualify encryption/key ownership, backup scheduling, full export/restore, retention/TTL, approved legacy migration, or measured RPO/RTO. Those remain UNKNOWN/BLOCKED until the owner-approved hosted staging and recovery exercises in issue #143 are completed.


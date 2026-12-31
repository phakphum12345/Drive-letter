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



## Additional implementation-level storage audit — 2026-12-22

- Audited source at main SHA `de31acce011f7c28db9f802ce058e6e2f802384a`.
- Method: read-only source and call-site inspection. No mounted production filesystem, Render Environment Group value, database record, token, Owner Friend data, or hosted backup was read.
- This addendum records implementation surfaces that need explicit disposition; it does not claim these stores are configured or active in the hosted service.

| Store / implementation | Source-defined location or backend | Ownership / contents | Retention and recovery disposition |
|---|---|---|---|
| Agent orchestration runs, dispatch claims and WP-04 permission grants | `orchestration_durable_store.py` and `orchestration_permission_store.py` share the existing `CloudLocalStore` connection in database mode; local mode is backed by the same configured SQLite store | Authenticated owner / run / step scope; run payloads, fencing/claim state, permission request and decision records | Not a separate database or backup format. Lease and grant expiry are enforced for authorization decisions, but physical row pruning/retention is not established. Back up and restore with the canonical CloudLocalStore database only. |
| Legacy Agent orchestration JSON | `$RESEARCH_OS_DATA_DIR/agents/orchestrations.json` when `RESEARCH_OS_DATA_DIR` is configured | Orchestration run and step payloads, including owner fields where present | Legacy/local compatibility path only. If no data root is configured, `AgentOrchestrator` has no resolved JSON storage path. Not the cloud database backend; do not treat it as a hosted durability guarantee. |
| Agent shared context | `$RESEARCH_OS_DATA_DIR/agents/shared_context.json`; fallback `~/ResearchOSData/agents/shared_context.json` | Shared per-agent key/value context; the current queue writes task metadata such as last task/objective/correlation/run identifiers | No TTL/compaction or owner partition is enforced by this store. Writes are direct JSON writes rather than the atomic backup contract. Treat as operational/shared metadata, not an owner-isolated private-content store; do not place private prompts, secrets or user data here. |
| Resource file ACL | `GoogleIdentityBroker().root/file_acl.json` | Resource-level owner and shared-email grants; not system-admin role authority | JSON file with atomic replacement, but malformed/unreadable load is currently treated as an empty ACL collection. No TTL/backup integration is established. Preserve an auditable export and recovery plan before depending on it for hosted sharing. |
| Google Identity and Workspace OAuth state | Under the configured Google Workspace data root: `identity_oauth_state.json`, `identity_oauth_token.json`, `oauth_state.json`, `oauth_token.json`, `settings.json`, and `roles.json` | Identity/Workspace account state, authorization tokens, enabled-service settings and role assignments | Secret-bearing token files are excluded from the generic unencrypted backup guarantee. OAuth state has expiry checks; durable token retention/revocation/cleanup, encryption and key ownership are not established. Role/settings files are also sensitive identity configuration and need explicit access/retention policy. |
| Native-client OAuth handoff | `GoogleIdentityBroker().root/oauth_handoffs.json` | One-time handoff code to short-lived Research OS session token mapping | Expiry and consume-once behavior exist in code, but persistence is a JSON file and the write is not an atomic transaction. Do not treat it as a cross-instance session store or include it in a generic unencrypted backup. |
| V3 governed delivery, resource lineage and DLQ | `GovernedWorkflowRuntime(root)` creates `event_delivery.sqlite3`, `resource_lineage.sqlite3` and `dlq.sqlite3` under the caller-supplied root | Delivery/outbox/lease state, resource version/hash/conflict history, and failed-delivery metadata including error text and payload references | The runtime accepts an arbitrary root; no hosted durable-root mapping was found in the source audit. DLQ records are keyed by task ID and the SQLite schema does not establish an owner/tenant partition. No TTL or generic backup integration is established. The standalone `SQLiteDLQStore` defaults to `:memory:`; the governed runtime explicitly supplies a file path. |
| V3 research evidence | `SQLiteEvidenceStore(path)`; end-to-end tests use a temporary `evidence.sqlite` file. `PersistentToolEvidenceSink` adapts tool evidence into this same store and is not a second database. | Claims, source URIs, excerpts, task/artifact identifiers, confidence and metadata | File path is injected; no hosted path or owner partition was established. Content/excerpts may contain user or research data. No retention/TTL or backup mapping is established. |
| V3 research checkpoints | `ResearchCheckpointStore(path)`; end-to-end tests use a temporary `checkpoint.sqlite` file. | Research question, completed/failed task IDs, evidence IDs and metadata | File path is injected; the schema has no owner ID. No hosted root, retention/TTL or backup mapping was established. Keep the current tests' temporary-directory evidence separate from hosted acceptance. |
| NVMe memory-region prototype | `NvmeMemoryRegion(path, size)` in `tools/research_os_api/memory_fabric.py` | Bounded mmap-backed scratch region; source code opens the path with `w+b` and truncates it to the requested size | Code search found no production call site beyond the module and its test. This is not a record/evidence store and must not be added to generic backup or treated as durable user storage. Existing file contents at the supplied path would be truncated on open, so only a dedicated disposable path is appropriate. |
| Friend owner memory path | `owners/<owner>/memory/memory.json` when `FriendRuntime.create_owner_special(..., data_root=...)` receives an explicit data root | Owner/profile/session-scoped memory items | Runtime recreation and owner-scope tests exist, but the path is deployment-configured. No hosted mount/restart, retention/TTL, encryption/key-owner or backup/restore proof is established. |

### Source-audit dispositions

1. The orchestration durable store and permission-grant store reuse the existing CloudLocalStore database; do not introduce a second database for them.
2. The V3 SQLite files, Agent shared-context JSON, legacy orchestration JSON, Google identity/ACL files and Owner Friend files are distinct persistence boundaries. A common environment variable or filesystem root does not prove that the hosting platform retains them across deploy/restart.
3. `identity_storage.storage_key()` is a deterministic identity-to-path helper, not a persistence store by itself. `PersistentToolEvidenceSink` delegates to `SQLiteEvidenceStore`, not a separate store.
4. No retention schedule, encrypted backup destination, key owner, hosted mount identity, restore approver or measured RPO/RTO was inferred from source. These remain `UNKNOWN/BLOCKED` until an owner-approved staging drill produces exact evidence.
5. This source audit does not authorize a Render configuration change, service restart, database/disk creation, production migration, Owner Friend export, backup or restore.


## API Management and Resource Control Plane state audit — 2026-12-24

- Audited source at main SHA `4ca6c082a21a2937b0d2e8f1712371d8ac07e0c1`.
- Method: read-only inspection of the API Management service, API-key store, ResourceControlPlane, quota, budget and policy implementations. No provider credentials, production environment variables, hosted databases, Render services or user records were read.
- This section records source-defined persistence boundaries; it does not claim that the JSON files are mounted on durable hosted storage.

| Store / state | Source-defined location | Owner / contents | Retention and recovery disposition |
|---|---|---|---|
| API Management registry and audit | `RESEARCH_OS_API_MANAGEMENT_DATA_DIR/management.json` (default `research/data/api_management/management.json`); `JsonManagementStore` | Organization, project, application, API/version/endpoint, scope, plan/entitlement, route/webhook/product/portal metadata and management audit events | Metadata mutation and its audit event share one atomic JSON replacement. No general TTL, tenant-partition guarantee, hosted durable mount or backup/restore proof was found. Treat as local JSON persistence only until #143 hosted storage acceptance. |
| API-key credential records | `RESEARCH_OS_API_KEY_STORE` (default sibling `api_keys.json` for ManagementService) | Principal ID, key ID, digest, fingerprint, scopes, expiry and revocation metadata; raw key material is not stored | Separate file from management metadata. The API-key store uses atomic file replacement for rotation, but cross-file metadata/audit consistency must be explicitly recovered. Rotation recovery is being implemented in PR #188; create/revoke cross-file recovery remains open. No hosted mount, encryption/key ownership, retention pruning or restore evidence is established. |
| Resource Control Plane principal registry | Process memory: `ResourceControlPlane._principals` | Principal entitlement and budget-limit registration | Lost on process restart; no durable owner/tenant source or cross-process synchronization is implemented in this facade. Do not treat registered principals as hosted entitlement persistence. |
| Resource Control Plane usage ledger and evidence chain | `DurableResourceControlStore` in `tools/research_os_api/resource_control_durable_store.py`, sharing the existing `CloudLocalStore` SQLite/PostgreSQL database | Measured provider usage/cost records and per-principal hash-linked evidence | Source now provides an atomic reservation/measurement/finalization journal, owner-scoped reads, restart recovery for measured work, and quarantine for unknown provider outcomes after the execution lease expires. Unexpired calls remain fenced. No hosted staging, retention/compaction, encryption/key ownership, backup/restore, or production wiring evidence is implied by this implementation PR. |
| Quota and budget accounting | `DurableResourceControlStore` tables in the shared `CloudLocalStore` database; canonical `ResourceGovernance` / `BudgetLedger` remain the in-process policy/admission facade | Per-principal quota-window counters, budget limits, committed/reserved amounts, active concurrency and idempotent reservation state | Durable SQL reservations and settlement are serialized per principal (PostgreSQL row lock; SQLite immediate transaction). The current PR adds deterministic local concurrency/failure/restart tests; hosted multi-replica acceptance and service-factory wiring remain separate gates. |
| Resource Control policy rules | Existing in-memory `PolicyEngine` | Operation policy rules and principal-type/scope decisions | Still process-local; durable policy loading/versioning remains open under #149. Do not claim all Resource Control policy state is restart durable. |

### Required disposition

1. The API Management JSON registry and API-key JSON file are distinct persistence boundaries; an atomic replace of one file does not make a multi-file lifecycle transaction atomic.
2. ResourceControlPlane usage/evidence and quota/budget/policy state are process-local today. A successful provider call in a disposable unit test is not evidence of durable hosted metering or shared quota enforcement.
3. Do not add a second registry, quota engine, budget ledger, policy engine or evidence store. #149 must define and implement the durable boundary around these existing canonical primitives, using the shared storage design from #143.
4. No provider call, secret, Render configuration, deployment, paid resource, production database, user data or Owner Friend data was changed by this source audit.


## Policy matrix

The per-store source-level ownership, classification, retention, encryption/key ownership, and backup/recovery dispositions are consolidated in [Storage Durability Policy Matrix](STORAGE_DURABILITY_POLICY_MATRIX.md). UNKNOWN/BLOCKED values remain explicit; this document does not certify hosted durability or authorize production migration.


## Resource Control transactional accounting implementation — 2026-12-31

Implementation branch `feat/149-resource-control-durable-accounting` adds a durable transaction journal over the existing CloudLocalStore connection (no second database). Reservation, budget/quota reservation counters, measured result metadata, usage ledger, evidence hash chain and final state are coordinated through database transactions. Principal-scoped keys and reads enforce tenant boundaries. Restart recovery finalizes a durable MEASURED record exactly once, expires work that never started, and quarantines EXECUTION_STARTED work with unknown provider outcome as RECONCILIATION_REQUIRED; such work is never automatically replayed.

The Agent provider executor now rejects execution when a durable Resource Control store or explicit policy rule is absent. This is a fail-closed prerequisite, not proof that the production Agent service factory is wired to the store. Agent readiness remains `execution_ready=false` and live inference remains unverified until the production factory, hosted database, exact-head CI, and approved provider qualification are separately accepted. PolicyEngine rule persistence, hosted staging/restart proof, retention, encryption/key ownership, backup/restore, and measured RPO/RTO remain open.

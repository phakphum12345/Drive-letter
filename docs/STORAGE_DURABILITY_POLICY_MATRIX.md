# Research OS storage durability, retention, encryption and key-ownership matrix

- Parent: #143 — Hosted PostgreSQL, durable files, migration and recovery.
- Work item: #211 — Per-store durability, retention, encryption and key ownership.
- Status: source-level policy inventory; **not a hosted durability certification**.
- Evidence boundary: source and existing CI/local-test reports only. No Render environment values, hosted database records, production files, OAuth tokens, API secrets, or Owner Friend data were accessed.

## Decision rules

1. A configured path, SQLite file, successful unit test, or container volume test does not prove a hosted platform retains data across deploy/restart.
2. UNKNOWN means the control is not established by available source/evidence. It must not be promoted to PASS by assumption.
3. The generic ZIP backup is integrity checked, not encrypted. Secret-bearing data stays excluded until an owner-approved encryption and key-recovery design exists.
4. Local Mode may use documented local persistence. Cloud mode must fail closed when PostgreSQL is absent; it must not silently fall back to ephemeral SQLite.
5. Do not add another queue, credential store, audit store, evidence store, database, or backup engine to solve a missing policy.
6. Owner Friend data remains outside automatic backup, export, migration, and restore unless its data owner approves a separate plan.

## Per-store matrix

| Store / implementation | Canonical owner and scope | Data classification | Retention / deletion | Encryption and key ownership | Backup / recovery disposition |
|---|---|---|---|---|---|
| Cloud + Local transactional store — tools/research_os_api/cloud_local_store.py | Research OS API; owner-scoped jobs, agents, grants, leases, checkpoints and evidence | Operational data; job payloads may contain user content | No global retention/TTL guarantee established | PostgreSQL transport/storage encryption and key owner depend on selected provider/configuration; not evidenced here | SQLite is local mode; PostgreSQL requires RESEARCH_OS_DATABASE_URL. Hosted DB, backup, restore and restart are UNKNOWN pending approved staging evidence |
| V3 task queue and outbox — v3/research_os_v3/queue.py | V3 worker service; task/research identifiers | Operational task payloads, attempts, leases and delivery metadata | No general TTL/compaction policy in inspected contract | SQLite/database encryption and key ownership are deployment responsibilities; not established by source | SQLite file with lease/outbox recovery; not integrated into generic backup runner. Hosted root and restart proof UNKNOWN |
| V3 user/profile storage — v3/research_os_v3/storage.py | User + profile under source-defined user/profile layout | User data, artifacts, logs, evidence and sessions | UNDEFINED unless a specific subsystem enforces expiry | Filesystem/provider encryption and key owner UNKNOWN | Per-user path boundary exists; durable hosted mount, backup, restore and cross-instance behavior UNKNOWN |
| API local data root — tools/research_os_api/local_storage.py | API deployment data root; multiple file-backed subsystems | Mixed application state and user records | No root-wide retention policy established | Host filesystem/provider encryption and key owner UNKNOWN | Path configuration is not durability evidence; require per-store mapping and staging restart/restore proof |
| Conversations — tools/research_os_api/conversation_store.py | Authenticated user buckets plus legacy unscoped collection | User content and potentially sensitive conversation data | No general TTL established; bounded message count is not a retention policy | No application-level encryption/key ownership established in inspected store | JSON writes use fsync and atomic replace; malformed/corrupt data fails closed. Hosted backup and restore remain unverified |
| Session signing and revocation — tools/research_os_api/auth_session.py | User-scoped session markers under hashed identity storage keys; signing secret is separate | Security-sensitive identity/session metadata | Session token TTL is 8 hours by default; revocation marker expiry/compaction not established | HMAC signing depends on RESEARCH_OS_SESSION_SECRET; secret custody/rotation/recovery UNKNOWN | Marker writes are atomic; generic backup does not include signing secret. Restore must coordinate data and secret versions; no hosted recovery proof |
| API key credentials — tools/research_os_api/api_key_store.py and api_keys.py | Principal-scoped key records | Credential-derived secret material; records contain digest/fingerprint, not raw key | Expiry and revocation enforced during verification; physical record pruning not established | Digest pepper depends on RESEARCH_OS_API_KEY_PEPPER; key owner, rotation and recovery custody UNKNOWN | JSON atomic replacement; corruption fails closed. Raw key is returned once at creation. Generic unencrypted backup is not approved for secret-derived records. Rotation recovery tracked in #206 |
| API Management metadata and audit — tools/research_os_api/api_platform/management_service.py | Existing management registry; organization/project/application/API resources and management audit | Administrative metadata and security-relevant audit | No general TTL/compaction established | File/provider encryption and key owner UNKNOWN | Metadata mutation and audit append share one atomic JSON replacement. Local JSON only until #143 hosted durability qualification; do not create a second audit store |
| Control Center audit — tools/research_os_api/control_center_audit_store.py | Authenticated user scope | Audit / operational evidence | Bounded to 100 snapshots per user in inspected inventory | Encryption at rest and key owner UNKNOWN | JSON file; corruption/shape errors fail closed. Backup/restore integration and hosted mount UNKNOWN |
| OAuth state and tokens — tools/research_os_api/google_oauth.py and Google Workspace identity files | Backend OAuth broker / Google identity integration | HIGH: authorization state, access/refresh tokens, client-secret dependent data and identity configuration | OAuth state expiry is checked; persisted token retention, revocation and cleanup need separate review | Secret-bearing; encryption and key owner/recovery are not established | EXCLUDED from generic unencrypted backup. Do not export, copy or restore until separately approved encrypted secret-backup and key-recovery design exists |
| Google OAuth handoff and resource ACL — Google identity broker JSON files | Identity broker; one-time handoffs and resource-level owner/share grants | Sensitive identity and authorization metadata | Handoff expiry/consume-once behavior exists; ACL retention/cleanup UNKNOWN | Encryption/key ownership UNKNOWN | JSON persistence; some writes are not transactional. No generic unencrypted backup or multi-instance guarantee |
| V3 governed delivery, lineage and DLQ — GovernedWorkflowRuntime(root) | Caller-supplied runtime root; current source audit did not establish tenant partition for DLQ | Delivery/outbox/lease state, resource lineage, conflict history and failed payload references | No TTL/compaction established | Filesystem/SQLite encryption and key ownership UNKNOWN | SQLite files under injected root; no hosted durable-root mapping or generic backup integration established |
| V3 evidence and checkpoints — SQLiteEvidenceStore(path), ResearchCheckpointStore(path) | Injected file path; schema-level owner partition not established by inspected evidence/checkpoint schemas | Research claims, excerpts, source URIs, task IDs and metadata; potentially user/research content | No TTL/retention policy established | Encryption/key ownership UNKNOWN | Local SQLite test files exist; hosted root, owner isolation, backup mapping and restore evidence UNKNOWN |
| Resource Control Plane usage ledger and evidence chain — `resource_control_durable_store.py` via shared `CloudLocalStore` DB | Principal-scoped SQL rows in the existing SQLite/PostgreSQL database | Measured provider usage/cost records and hash-linked execution evidence | Atomic transaction and restart recovery source implemented; hosted restart, retention/compaction, multi-replica staging and backup restore remain unverified | Inherits the configured database's at-rest controls; encryption/key ownership not established by this source change | MEASURED results are recoverable exactly once; unknown EXECUTION_STARTED outcomes are quarantined after their execution lease expires and never replayed; unexpired calls remain fenced. Production Agent factory wiring and hosted acceptance remain blocked.
| Agent shared context and legacy orchestration JSON | Configured RESEARCH_OS_DATA_DIR or documented local fallback | Shared operational context and legacy run metadata | No TTL/compaction; shared context has no owner partition in reviewed source audit | No application-level encryption/key owner established | Direct JSON persistence is not a hosted durability guarantee; do not place secrets/private prompts in shared context |
| Owner Friend memory, evidence, learning, traces, approvals and previews | Owner-specific root under owners/<owner>; runtime-configured | HIGH / owner-controlled private data and decisions | Store-specific retention not fully established | Encryption/key owner and protected backup design UNKNOWN | EXCLUDED from generic backup, migration, export and restore. Local restart tests with synthetic data do not authorize touching real Owner Friend data |
| Generated artifacts and file evidence | Configurable filesystem paths / deployment mount | Mixed; may include user content, reports, build outputs and evidence | Artifact-specific expiry/retention not established globally | Depends on destination and artifact classification; UNKNOWN | Checksums detect accidental corruption but do not encrypt or authenticate against an attacker able to rewrite data and manifest. Hosted durable mount and restore journey UNKNOWN |
| NVMe memory-region prototype | Explicit path supplied to NvmeMemoryRegion | Disposable scratch region, not canonical user records | Lifetime is caller-controlled | No encryption/key management established | Not a record/evidence store; excluded from generic backup. Opening supplied path truncates it, so only a dedicated disposable path is acceptable |

## Required policy before any hosted backup or migration

Every store must have all of the following recorded before an automated hosted backup, migration or restore is enabled:

- Named data owner and authoritative tenant/user scope.
- Data classification and explicit inclusion/exclusion decision.
- Retention period, deletion semantics, legal hold and physical compaction behavior.
- Encryption at rest and in transit, key owner, rotation, escrow/recovery and access audit.
- Canonical backup destination, immutable/versioned manifest, integrity/authenticity controls and access policy.
- Restore approver, restore ordering, consistency boundary and tested rollback procedure.
- Measured RPO/RTO from a disposable staging drill, including deploy/restart and artifact checksum verification.

Missing any of these fields is a **BLOCKED** condition, not implied consent to use a default.

## Current verified boundaries

- Existing source inventory documents local SQLite and configured PostgreSQL paths, JSON stores, filesystem roots, and explicit fail-closed cloud behavior.
- Existing disposable PostgreSQL named-volume CI evidence validates that isolated Docker volume recreation test only; it does not validate Render, a hosted persistent disk, or production.
- Existing local Owner Friend restart tests use synthetic data and temporary roots only.
- Existing generic backup verifies manifests/checksums and safe restore behavior, but is not encryption and does not establish key ownership.
- No hosted RPO/RTO, production restore, OAuth secret recovery, Owner Friend backup, or Render Environment Group state is certified by this document.

## Acceptance and follow-up

- Keep this matrix synchronized with source changes and #143.
- Resolve UNKNOWN fields only with source-backed policy or owner-approved staging evidence.
- Add automated retention/encryption/backup checks only after owner and key-management decisions are explicit.
- Run docs consistency validation and exact-head CI for this change.
- No production data, secrets, Render settings, paid resources, deployments, Owner Friend data, or live database was read or changed.


## Resource Control accounting update — 2026-12-31

The Resource Control implementation now persists per-principal reservations, quota/budget counters, usage ledger and evidence in the existing CloudLocalStore database. SQL settlement commits counters, ledger, evidence and FINALIZED state atomically. A provider call that has started but has no durable measurement after a restart becomes RECONCILIATION_REQUIRED; reserved capacity is retained rather than released or replayed. The Agent provider executor fails closed if no durable store is configured.

This source implementation does not qualify hosted persistence, encryption/key ownership, retention, backups, RPO/RTO, or production Agent wiring. PolicyEngine rules remain in memory. A green local/disposable CI run is not a substitute for owner-approved PostgreSQL staging and service restart evidence.

# Orchestration Durable Claims — WP-02 Design and Acceptance Plan

- Repository: `phakphum12345/Drive-letter`
- Base: `main`
- Base SHA: `0fd0874d8036663b8df41f314f111081a8230658` (PR #136 merge)
- Work branch: `security/orchestration-durable-claims-wp02`
- Status: **EXACT-HEAD CI VALIDATED — FINAL REVIEW / ACCEPTANCE PENDING**
- Date: 2026-11-30

## 1. Objective

### Implementation progress (2026-11-30)

- Added `tools/research_os_api/orchestration_durable_store.py`, reusing `CloudLocalStore` transactions and its SQLite/PostgreSQL backend policy.
- Added canonical owner-scoped run rows with record versions, monotonically increasing fencing tokens, hashed opaque claim credentials, database-time lease expiry, conditional save/renew/release, and append-only claim audit.
- Added a database-backed `AgentOrchestrator` mode. Lifecycle mutations acquire a DB claim; run reads/listing use canonical DB records; stale writes fail closed.
- Local database mode is explicitly enabled with `RESEARCH_OS_ORCHESTRATION_BACKEND=database`; JSON remains the local default. Cloud/Render mode requires explicit RESEARCH_OS_ORCHESTRATION_BACKEND=database configuration and PostgreSQL; it fails closed when the flag or database is absent and cannot fall back to JSON or SQLite. Database mode does not import, rewrite, or owner-backfill legacy JSON. No deployment setting has been changed.
- Added SQLite independent-process, process-termination recovery, transaction rollback, stale-fencing, lifecycle integration, owner-isolation, migration-idempotency, and cloud fail-closed tests plus a concurrent disposable PostgreSQL test. A dedicated PostgreSQL service job was added to the API spine CI workflow.
- Exact-head validation for `b7a7fb6d40a71e89d59c4a287ce2f188d63d2926` completed: 58 checks succeeded, 3 were skipped, and none failed or remained in progress. The dedicated PostgreSQL concurrency/fencing job and Owner installer validation also completed successfully.
- This remains a source implementation candidate pending final review and explicit acceptance. CI success does not authorize cloud activation, production migration, deployment, or a production-readiness claim.


Replace the process-local-only orchestration lifecycle lock with a durable, transactional, per-run claim protocol. Two independent API processes sharing the same supported database must never both hold an active claim for the same orchestration run. A worker whose lease/fencing generation is stale must not persist a state transition.

This work is limited to WP-02. It does not claim executor-side idempotency, proof that an external side effect did or did not occur, authoritative per-step permission grants, live OAuth acceptance, or production readiness.

## 2. Current verified baseline

- PR #136 merged as `0fd0874d8036663b8df41f314f111081a8230658`.
- `AgentOrchestrator` currently stores the run collection as one JSON document (`orchestrations.json`) and uses `threading.RLock` plus an in-memory active-run set.
- JSON temp-file replacement protects a single write from partial-file replacement but is not a cross-process transaction or compare-and-set protocol. Separate processes can hold stale in-memory copies and overwrite one another.
- `CloudLocalStore` already provides a transactional SQLite/PostgreSQL connection abstraction, SQLite `BEGIN IMMEDIATE`, PostgreSQL row-locking patterns, and job lease/fencing-related primitives. Its job schema is not the orchestration schema and must not be reused by pretending the records are interchangeable.
- Architecture contract 02 specifies server-authoritative lease expiry, compare-and-swap renewal, fencing on commits, and idempotency as a separate control.

## 3. Storage decision boundary

- Reuse the existing `CloudLocalStore` connection/transaction abstraction where appropriate; add dedicated orchestration tables and methods rather than creating a competing database pool or weakening the existing job contract.
- SQLite is supported for local same-host multi-process tests and local deployments only when the database resides on a supported local durable filesystem. Do not claim multi-host coordination from SQLite or from a network share.
- PostgreSQL is the required backend for cloud/multi-host execution. Cloud mode must require explicit database-backend activation and fail closed without the configured PostgreSQL database, consistent with the existing CloudLocalStore policy.
- Do not provision a database, change Render settings, create secrets, or migrate existing user JSON state as part of this work.
- Existing JSON orchestration records remain preserved and untouched. Database mode does not read or import them; any future migration must be explicit, separately tested, and owner-approved. Never silently import ownerless records or assign ownership.

### Backend activation

- Local opt-in: set `RESEARCH_OS_ORCHESTRATION_BACKEND=database`; keep `RESEARCH_OS_RUNTIME_MODE=local`. The existing CloudLocalStore default local database path is used unless its documented database path configuration is supplied.
- Cloud/Render: explicitly set `RESEARCH_OS_ORCHESTRATION_BACKEND=database` and configure `RESEARCH_OS_DATABASE_URL` to PostgreSQL. Missing flag, missing PostgreSQL URL, or missing PostgreSQL driver fails startup; there is no JSON/SQLite fallback.
- Do not activate this backend against existing JSON state until an owner-approved migration plan exists. The flag changes the canonical store and existing JSON records will not appear in DB mode.
- Rollback is non-destructive at the storage layer: disabling local DB mode leaves the additive DB tables untouched, but switches the app back to JSON, so DB-backed runs become unavailable through that mode until re-enabled or explicitly migrated. Cloud/Render intentionally fails closed if the flag is removed; do not use a JSON fallback as a rollback.

## 4. Required durable model

Introduce a canonical per-run transactional record and claim metadata with at least:

- `run_id` primary key and server-derived `owner_id`.
- Canonical serialized run payload and monotonic `record_version`.
- `claim_owner` (process/worker instance identifier), opaque claim credential stored safely, `lease_expires_at`, and monotonic `fencing_token`.
- Claim creation/update timestamps and an append-only claim/transition audit record.
- A per-run uniqueness constraint so only one current claim can exist.
- A monotonically increasing fencing generation on every successful new claim; never reset it on release or expiry.

Never log raw claim credentials. Persist only a SHA-256 digest of the high-entropy opaque credential; validate the digest in conditional database predicates. Do not claim application-level constant-time comparison because credentials are not compared in application memory.

## 5. Claim protocol

1. Authenticate and authorize the principal before loading or claiming the run. Owner scope always comes from the verified server session.
2. In one database transaction, acquire the run row/claim row using backend-appropriate serialization (SQLite immediate transaction; PostgreSQL row lock or conditional update).
3. Reject a live claim held by another worker. Return a stable conflict result without disclosing another owner's record.
4. When an expired claim is encountered, do not infer that its executor side effect stopped. The recovery decision must inspect the durable run/step state. Ambiguous `queued`, `running`, interrupted or task-unknown work remains `reconciliation_required`; it is not redispatched just because a lease expired.
5. Issue a new opaque claim credential and strictly increasing fencing token only for a state that is safe to continue under the documented transition policy.
6. Every mutation writes the new run payload with a conditional predicate matching `run_id`, owner, claim credential, fencing token, and unexpired lease. A zero-row update is a stale-claim rejection.
7. Release only the exact claim generation held by the caller. A stale worker must not release a newer worker's claim.
8. Bound claim TTL and renew before expiry for long-running control transitions. Renewal is conditional on the exact current claim and fencing token.
9. Keep the current process lock only as an optimization; correctness must come from the durable transaction.

## 6. Fencing semantics

- Fencing tokens are monotonically increasing per run and are compared in the database, not trusted from request bodies.
- Any write from a previous fencing generation is rejected even if the old process resumes after a pause.
- Claim expiry is evaluated using database/server time where supported; worker-provided timestamps are not authoritative.
- A stale worker cannot commit run state, task identifiers, results, audit events, or release a current claim.
- Fencing protects control-plane writes. It does not stop a stale worker from causing an external side effect unless the executor also validates an idempotency/fencing contract. That is WP-03 and remains a separate blocker.

## 7. Migration and compatibility

- Add versioned, idempotent schema migration with explicit rollback behavior.
- Preserve the existing JSON file byte-for-byte during initial rollout; no implicit rewrite, deletion, or owner backfill.
- New transactional-store mode must be explicitly configured and must fail closed if its configured backend is unavailable or incompatible.
- Do not run dual-write without a documented consistency protocol; two competing authorities are prohibited.
- Verify schema-v3 JSON files remain byte-for-byte untouched and legacy ownerless records are not imported into database mode.

## 8. Required tests

### Transaction and process concurrency
- Two independent OS processes, separate Python interpreters, same SQLite file: exactly one claim succeeds while the lease is live.
- PostgreSQL integration (disposable database): exactly one claim succeeds under concurrent acquisition.
- Claim release/expiry and reacquisition increment fencing token monotonically.
- Concurrent renew vs expiry/reclaim has one deterministic winner.
- Stale claim cannot save a run, step, task ID, event or release a newer claim.
- Transaction rollback leaves no partially acquired claim or incremented token.
- Process termination at each claim/persist boundary leaves a recoverable, fail-closed state.

### Authorization and recovery
- Cross-owner claim/read/mutate attempts remain indistinguishable from not-found.
- Client-supplied owner/worker/claim/fencing fields are ignored.
- Expired claim plus ambiguous executor state becomes reconciliation-required and is not automatically replayed.
- A safe planned operation may be reclaimed only under the explicitly tested transition rules.
- Existing V1/V2 owner isolation and lifecycle race matrix remains green.

### Compatibility and operations
- Schema migration is idempotent and tested from an empty DB and prior schema.
- JSON schema-v3 remains readable without implicit migration or mutation.
- SQLite local mode is not advertised as multi-host safe.
- Cloud mode fails closed without PostgreSQL.
- No external infrastructure, secrets, production data, or running services are modified.

## 9. Exit criteria

WP-02 may be marked source-complete only when implementation, exact-head focused/full regression, two-process SQLite tests, disposable PostgreSQL concurrency/fencing tests, migration tests, and adversarial stale-worker tests all pass on the exact PR head.

Production/staging acceptance remains separate. Do not claim production readiness from unit tests or source CI alone.

## 10. Explicit non-goals / remaining work

- WP-03: executor idempotency and delayed callback reconciliation.
- WP-04: authoritative per-step permission grants.
- WP-05: live OAuth with two independently provisioned staging principals.
- Hosted PostgreSQL provisioning, Render changes, secrets, paid infrastructure, deployment, or production data migration.
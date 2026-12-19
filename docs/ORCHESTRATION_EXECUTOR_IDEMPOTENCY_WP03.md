# Orchestration Executor Idempotency and Callback Reconciliation — WP-03

- Repository: `phakphum12345/Drive-letter`
- Base: `main`
- Base commit: `dee889105292aadc5bd83a08ede08a9d68395f66` (WP-02 merged)
- Work branch: `security/orchestration-executor-idempotency-wp03`
- Status: **IMPLEMENTATION IN PROGRESS — NOT ACCEPTED**
- Date: 2026-11-30

## 1. Objective

Close the executor-side gap left deliberately outside WP-02. A durable orchestration claim fences control-plane writes, but it cannot stop a worker from submitting the same external operation twice after a timeout, crash, retry, or delayed response.

WP-03 adds a durable dispatch-intent/idempotency contract and an append-only callback inbox. It must distinguish:
- a duplicate request with the same immutable operation identity;
- a conflicting reuse of an idempotency key;
- a known executor acceptance/result;
- an unknown dispatch outcome;
- a delayed or duplicate callback;
- a stale callback from an earlier attempt/fencing generation.

## 2. Non-negotiable safety rules

1. An idempotency key is deterministic for one logical side effect and stable across retries of that same attempt. It must not be generated anew for a retry.
2. The immutable request fingerprint binds owner, run, step, attempt, executor identity, operation, and canonical request payload. Reusing a key with a different fingerprint is a hard conflict and requires reconciliation.
3. Persist the dispatch intent before crossing the executor boundary.
4. A timeout, connection reset, process crash, or ambiguous submit response MUST NOT cause blind resubmission. Mark the intent `reconciliation_required` unless the executor proves idempotent replay for the same key.
5. A downstream executor/provider must enforce the idempotency key at the actual side-effect boundary. A Research OS database row alone cannot guarantee exactly-once external effects.
6. Callbacks are authenticated, bounded, schema-validated, correlated to the original intent, and stored append-only before they can influence canonical orchestration state.
7. Callback delivery is at-least-once. Exact duplicate callback IDs/payloads are idempotent; conflicting duplicate IDs are quarantined and require reconciliation.
8. A late callback may add evidence to the original attempt, but it must never overwrite a newer attempt, newer fencing generation, cancelled run, or terminal run. Stale callbacks are retained as evidence and marked non-applicable.
9. A successful callback is evidence of executor completion, not permission to retry, approve, release, merge, install, or perform any other authority-bearing action.
10. Never log credentials, raw callback secrets, or provider tokens. Store only hashes/references required for verification.

## 3. Data model (transactional, owner-scoped)

Add versioned tables through `CloudLocalStore` and the WP-02 database migration path:

### Dispatch intent

- `owner_id`, `run_id`, `step_id`, `attempt`
- deterministic `idempotency_key` (unique per logical operation)
- `request_fingerprint` (canonical SHA-256)
- `executor_id`, `operation`, bounded immutable request snapshot
- `status`: `prepared | dispatching | accepted | completed | failed | reconciliation_required`
- `task_id` (nullable until accepted)
- current fencing generation and record/step attempt binding
- created/updated timestamps, terminal result fingerprint and bounded result snapshot

Uniqueness: one dispatch intent per owner/run/step/attempt; idempotency key is globally unique within the repository's configured executor namespace. A key collision with a different request fingerprint is a hard conflict.

### Callback inbox

- executor namespace, callback ID, idempotency key, request fingerprint
- task ID, callback status, payload fingerprint, bounded validated payload
- received timestamp, authentication-verification outcome
- applicability outcome: `applied | duplicate | stale | conflict | rejected`
- original attempt/fencing generation

Uniqueness: executor namespace + callback ID. Callback rows are append-only; reconciliation decisions are separate audit events.

## 4. Protocol

### Dispatch

1. Authenticate/authorize owner and acquire the WP-02 fenced run claim.
2. Validate the step and authoritative permission grant (WP-04 contract).
3. Derive a stable idempotency key from the immutable logical operation identity; do not include transient worker ID or wall-clock time.
4. In one DB transaction, validate the active WP-02 claim/fencing generation and insert-or-read the dispatch intent.
5. If an identical intent is already completed, return the stored result without dispatch.
6. If an identical intent is accepted/dispatching, return the existing task reference or pending status; do not submit again unless the executor explicitly guarantees same-key replay.
7. If the same key has a different fingerprint, quarantine it and require reconciliation.
8. Persist `dispatching` before calling the executor.
9. Pass the exact same idempotency key and request fingerprint to the executor. The executor/provider must durably deduplicate at the side-effect boundary.
10. Persist accepted task ID/result only with matching owner/run/step/attempt/fencing generation. Ambiguous response => reconciliation required, not blind retry.

### Callback intake and reconciliation

1. Authenticate callback source and verify signature/credential without exposing secrets.
2. Enforce size, schema, status, correlation, owner/run/step/attempt and request-fingerprint bounds.
3. Persist the callback inbox record before attempting canonical state application.
4. Exact duplicate callback ID and same payload fingerprint returns duplicate/no-op.
5. Duplicate callback ID with different fingerprint is a security conflict; preserve evidence and require operator reconciliation.
6. A callback for an older attempt/fencing generation is recorded as stale evidence and cannot change the current step/run state.
7. Only a callback matching the active dispatch intent can advance the corresponding attempt.
8. Conflicting terminal outcomes (e.g. completed then failed) are quarantined and require reconciliation; never silently choose the newest timestamp.
9. All accepted/rejected/stale/conflicting callback decisions are auditable and owner-scoped.

## 5. Implementation sequence

- [x] WP03-A: schema migration and durable dispatch-intent / callback-inbox repository methods.
- [x] WP03-B: deterministic key and canonical request fingerprint helpers.
- [x] WP03-C: in-process AgentTaskQueue accepts idempotency key/fingerprint and deduplicates same-key submissions; downstream provider enforcement remains unverified.
- [x] WP03-D: AgentOrchestrator writes intent before dispatch and persists task/result only under matching attempt/fence.
- [x] WP03-E: signed callback ingress, callback inbox, duplicate/conflict handling, and stale callback quarantine.
- [x] WP03-F: owner-authorized reconciliation API/service for terminal callbacks; stale callback application is allowed only when the same step attempt remains reconciliation-required.
- [ ] WP03-G: docs/runbook, observability redaction, exact-head regression, PostgreSQL concurrency, independent security review and post-merge verification.

## 6. Required tests

- Stable key and fingerprint across process restart and same logical retry.
- Different payload under same key is rejected and audited.
- Concurrent same-key dispatch from independent processes yields one executor-side operation.
- Crash before executor call leaves a safe prepared/dispatching intent; restart does not blindly submit.
- Crash after executor side effect but before response persistence does not duplicate the side effect; same-key replay only when executor contract guarantees it.
- Duplicate callbacks are idempotent; conflicting duplicate callback IDs are quarantined.
- Late callback from attempt N cannot mutate attempt N+1 or a newer fencing generation.
- Wrong owner/run/step/task/fingerprint callbacks are rejected without leaking cross-owner data.
- Conflicting terminal callbacks require reconciliation.
- Callback size/schema/signature failures are rejected and leave canonical run state unchanged.
- SQLite multi-process tests and disposable PostgreSQL concurrency tests.
- Existing WP-02 fencing, owner isolation, stale worker, and API auth regressions remain green.

## 7. Explicit limitations

Exactly-once execution of arbitrary external side effects cannot be manufactured by the Research OS database. It requires an executor/provider that durably enforces the supplied idempotency key at the actual side-effect boundary. For executors without that contract, Research OS must use at-most-once submission with fail-closed reconciliation, not automatic retry.

WP-03 does not implement WP-04 per-step authorization policy or WP-05 live two-principal OAuth acceptance. No secrets, staging credentials, hosted infrastructure, production data, or deployments are authorized by this work.

## 8. Exit criteria

WP-03 is source-complete only after all protocol layers, schema migrations, callback security, multi-process and PostgreSQL tests, adversarial replay/stale-callback tests, exact-head CI, independent security review, and post-merge verification pass. A green unit-test suite alone is not acceptance.


## 9. Current implementation snapshot — 2026-11-30

Implemented in the Draft WP-03 branch:

- Migration adds dispatch-intent, callback-inbox and callback-conflict tables.
- `prepare_dispatch` validates the active WP-02 claim and stores an immutable request fingerprint before dispatch.
- Dispatch state transitions require the exact current claim, record version, fencing generation and expected prior status.
- AgentOrchestrator passes the stable key/fingerprint to AgentTaskQueue and marks ambiguous dispatches reconciliation-required rather than resubmitting.
- AgentTaskQueue deduplicates same-key submissions within a process and rejects key/fingerprint conflicts.
- Callback ingress is `POST /v1/agents/orchestrations/callbacks`. It requires `RESEARCH_OS_EXECUTOR_CALLBACK_SECRET` (minimum 32 characters), `X-Research-OS-Callback-Timestamp`, `X-Research-OS-Callback-Signature: sha256=...`, and `X-Research-OS-Executor-ID`. The HMAC covers `timestamp + "." + executor_id + "." + raw_body`; the executor identity header is therefore authenticated, not merely compared after signature verification. Timestamps outside five minutes are rejected. The secret is not created or stored by this PR.
- Callback owner/run/step/attempt identity is resolved from the stored idempotency key, not from callback body fields.
- Owner-authorized `POST /v1/agents/orchestrations/{run_id}/reconcile` can apply a signed terminal callback only under a fresh claim and only when the same step attempt remains current. A stale-generation callback is never auto-applied; explicit reconciliation is permitted only while that exact attempt remains `reconciliation_required`.
- Added focused store, runtime and HTTP callback tests.

Remaining limitations: provider-side idempotency at the actual external side-effect boundary is not yet demonstrated; this repository's built-in AgentTaskQueue is an in-process runtime. PostgreSQL multi-process callback tests, full API integration validation, observability redaction review and independent security review remain required. Green CI will not be treated as exactly-once proof for arbitrary external providers.


Callback trust boundary: the current implementation uses one configured shared callback secret for the trusted executor boundary. The signed executor ID prevents an unsigned header substitution, but it is not a per-executor credential registry. Do not share this secret with mutually untrusted executors; per-executor key rotation/identity registration is required before onboarding multiple independent executor providers.

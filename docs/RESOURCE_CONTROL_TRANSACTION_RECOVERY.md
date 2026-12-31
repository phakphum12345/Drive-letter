# Resource Control transaction and recovery contract

Status: implementation in progress on `feat/149-resource-control-durable-accounting`, part of #149. This contract is a code-level design and test target; it does not authorize hosted deployment, production provider execution, or migration of live accounting records.

## Canonical storage boundary

The implementation adds `DurableResourceControlStore` as a repository adapter over the existing `CloudLocalStore` connection. It does not create a second database, queue, policy engine, or evidence pipeline. Cloud mode continues to require the existing PostgreSQL configuration; SQLite is for local development and isolated tests only.

Each principal is a tenant boundary. Principal configuration, reservations, quota counters, usage ledger, and evidence are keyed by `principal_id`. Every lookup and mutation is scoped to that principal. The usage and evidence hash chains are independently sequenced per principal.

## State machine

```text
RESERVED
  | mark_execution_started (durable, before provider invocation)
  v
EXECUTION_STARTED
  | persist authoritative measured result
  v
MEASURED
  | one database transaction
  | - validate reservation and measurement
  | - settle quota counters
  | - settle budget reservation/commitment
  | - append usage ledger hash-chain entry
  | - append evidence hash-chain entry
  | - mark reservation FINALIZED
  v
FINALIZED
```

Other transitions:

- `RESERVED -> RELEASED`: safe only before provider invocation.
- Expired `RESERVED -> EXPIRED`: safe because execution never began.
- `EXECUTION_STARTED -> RECONCILIATION_REQUIRED`: after its durable execution lease expires, the provider outcome is unknown. Until expiry, keep the active execution fenced; after expiry, keep reserved capacity and prohibit replay.
- `MEASURED -> FINALIZED`: restart recovery retries the same atomic settlement. A failure rolls back counters, ledger, evidence and terminal status together.
- `RECONCILIATION_REQUIRED` is intentionally not auto-released or replayed. A separate owner-authorized reconciliation operation with authoritative provider evidence is required before releasing or settling it.

## Transaction boundaries

1. Admission remains subject to the existing ResourceAdmissionGate and PolicyEngine.
2. The durable reservation transaction locks the principal row in PostgreSQL (SQLite uses the existing `BEGIN IMMEDIATE` transaction), checks entitlement scopes, quota windows, concurrency and budget, then reserves all dimensions together.
3. A second transaction marks the reservation EXECUTION_STARTED before the provider callback is invoked.
4. The authoritative provider measurement is persisted separately as MEASURED. Raw provider payloads and response text are not stored in this journal; only provider/model identity, usage, cost, currency and a result digest are retained.
5. Final settlement is one transaction. A fault at any point before commit rolls back quota/budget counters, usage ledger, evidence and FINALIZED status. The durable MEASURED row remains available for recovery.
6. A provider exception or process crash after EXECUTION_STARTED is treated as an unknown side effect. The reservation is quarantined and cannot be replayed.

## Recovery contract

On store initialization:

- Expired RESERVED rows release their quota/budget/concurrency reservations.
- Unexpired EXECUTION_STARTED rows remain fenced and retain reserved capacity; once their execution lease expires they become RECONCILIATION_REQUIRED and retain that capacity.
- MEASURED rows are finalized transactionally and idempotently.
- FINALIZED rows are read-only on replay; the original ledger/evidence records are returned.
- RECONCILIATION_REQUIRED rows remain held until an explicit reconciliation contract is implemented. No automatic retry of provider work is allowed.

## Test matrix

`tools/research_os_api/test_resource_control_durable_store.py` covers:

- principal/tenant isolation for idempotency, usage ledger and evidence;
- concurrent reservation attempts against a one-request/one-budget/one-concurrency limit;
- same-key replay and conflicting-intent rejection;
- failure injection after counter settlement, ledger insertion, evidence insertion and immediately before transaction commit;
- reservation transaction rollback;
- restart recovery of MEASURED work exactly once;
- restart quarantine of unknown provider outcomes without replay;
- safe release before provider execution.

`tools/research_os_api/test_agent_provider_executor.py` additionally verifies that the Agent provider executor refuses to invoke a provider if durable accounting is absent, and that provider exceptions remain reconciliation-required.

## Explicit non-claims / remaining gates

- The production Agent service factory is not proven wired to this store by this PR; readiness remains `execution_ready=false`.
- PolicyEngine rule persistence/versioning remains separate and unresolved.
- SQLite and disposable PostgreSQL CI tests cover the local transaction and recovery contract; they do not establish hosted staging, multi-replica deployment, production restart durability, or Render volume/database configuration.
- Encryption at rest, key ownership, retention/compaction, backup/restore integration, and measured RPO/RTO remain under #143.
- A real provider outcome that becomes RECONCILIATION_REQUIRED needs an owner-authorized reconciliation path; it must not be cleared by guessing or blind retry. A crash after accounting finalization but before task-result persistence can recover accounting, not the provider's raw output; task-result reconciliation remains a separate Agent/worker lifecycle requirement.
- No production DB, Render environment, paid resource, provider credential, Owner Friend store, or live user data is modified by this implementation.

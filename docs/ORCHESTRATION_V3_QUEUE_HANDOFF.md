# Orchestration to V3 Queue Handoff (Issue #213)

This document defines the single handoff contract between the API
`AgentOrchestrator` / `DurableOrchestrationStore` and the existing V3
`DurableTaskQueue`. The adapter is implemented in
`tools/research_os_api/orchestration_v3_handoff.py` as `V3DispatchHandoff`.
It does not add a queue, scheduler, lease authority, event store, or policy
engine.

## State-transition authority

| Handoff stage | Canonical authority | What it owns |
| --- | --- | --- |
| Run ownership and fencing | `DurableOrchestrationStore` run claim (`claim_owner`, `claim_token_hash`, `fencing_token`, lease expiry) | Only the current owner/fencing generation may deliver, claim, commit, or reconcile. |
| Dispatch intent identity | `DurableOrchestrationStore.research_os_orchestration_dispatch_intents` | `idempotency_key`, request fingerprint, binding to run/step/attempt/executor/operation, fencing token, intent status, linked `task_id`, terminal result. |
| Task delivery and worker lease | `v3.research_os_v3.queue.DurableTaskQueue` (`research_queue`, `queue_outbox`) | Task availability, worker lease ownership/expiry, task status transitions, transactional queue outbox. |
| Result evidence and callback inbox | `DurableOrchestrationStore` callback inbox/conflicts and dispatch intent result | Immutable callback envelope, authenticated executor binding, duplicate/conflict detection, dispatch result. |
| Run/step projection | `DurableOrchestrationStore` run payload | Step status/result/error and overall run status saved under the same active run claim. |
| Event projection | Existing `DurableWorkflowEventStore` + `WorkflowStateProjector` | Queue outbox events remain the input to the existing workflow projector; no second event store is created. |

## Durable correlation and idempotency identity

- One dispatch intent is identified by `idempotency_key`, derived by
  `DurableOrchestrationStore.derive_dispatch_idempotency_key(...)` from
  `owner_id`, `run_id`, `step_id`, `attempt`, `executor_id`, and `operation`.
- The linked V3 task id is deterministic:
  `v3-dispatch-<first 32 hex chars of sha256(idempotency_key)>`.
- The immutable queue payload carries `handoff_schema`,
  `research-os-v3-handoff/v1`, `owner_id`, `run_id`, `step_id`, `attempt`,
  `idempotency_key`, `request_fingerprint`, `executor_id`, `operation`,
  `request_payload`, and the intent `fencing_token`.
- Queue insertion uses `DurableTaskQueue.enqueue_once()`: the same task id and
  payload are idempotent; the same task id with different data is a conflict.

## Handoff state machine

1. `prepared` (intent committed by `prepare_dispatch`):
   - `deliver()` verifies the current run claim and matching fencing token,
     calls `enqueue_once()` for the deterministic task, then transitions the
     intent `prepared -> dispatching` and records `task_id`.
   - `reconcile()` can complete the same transition after a crash if the
     deterministic task already exists.
2. `dispatching` (task is in the V3 queue):
   - `claim_for_worker()` verifies the run claim/fencing token and task payload,
     then claims the named task through `claim_task()` under a V3 worker lease.
   - `commit_result()` requires both a current run claim/fencing generation and
     an active V3 queue lease. It records the callback in the orchestration
     inbox, applies it under the run claim, saves the run/step result, then
     acknowledges or fails the V3 task.
3. `completed` / `failed`:
   - A duplicate `commit_result()` with the same terminal payload is
     idempotent.
   - `acknowledge_existing_result()` finalizes a terminal intent after a crash
     without re-running work, including the case where a new worker reclaims
     the expired V3 lease.
   - A conflicting terminal payload is rejected.
4. `reconciliation_required`:
   - Any ambiguous result (`mark_ambiguous`), missing/mismatched queue task,
     or callback conflict moves the intent to `reconciliation_required`,
     updates the run/step when the current claim permits it, and quarantines
     the V3 task as failed so it cannot be blindly replayed.
   - `commit_result()` refuses to commit while the intent is in this state.

## Crash and fault boundaries

| Fault point | Recovery behavior |
| --- | --- |
| Crash after queue insertion, before intent transition | Retry calls `enqueue_once()` (no duplicate task/outbox) and completes `prepared -> dispatching`; or `reconcile()` converges it. |
| Crash after callback inbox record, before callback apply | Retry records the same callback id as duplicate, applies the existing candidate, saves the run step, and finishes the task. |
| Crash after intent/run commit, before queue ack/fail | Retry sees the terminal intent and calls `acknowledge_existing_result()`; queue is finalized without a new callback or side effect. |
| Duplicate queue outbox delivery | Existing queue outbox event ids and `DurableWorkflowEventStore.append()` remain idempotent; projection remains `WorkflowStateProjector`-owned. |
| Stale V3 worker lease after expiry/reclaim | `commit_result()` rejects the old lease before callback recording; the new lease can commit. |
| Stale run claim/fencing generation | `deliver()`, `claim_for_worker()`, `commit_result()`, and `mark_ambiguous()` reject stale claims; no callback, queue claim, or result commit occurs. |
| Duplicate or conflicting callback replay | Same callback id/payload is idempotent; conflicting payload is rejected or classified conflict by the existing callback inbox. |
| Ambiguous executor outcome | Intent and run/step become `reconciliation_required`; queue task is quarantined and cannot be claimed again. |

## Runtime wiring

`AgentOrchestrator(..., v3_handoff=...)` uses `V3DispatchHandoff.deliver()`
instead of the legacy runtime submit after a dispatch intent is prepared and
any required per-step grant is consumed. When the API runs with
`RESEARCH_OS_ORCHESTRATION_BACKEND=database` and an explicit
`RESEARCH_OS_V3_QUEUE_PATH`, `agent_server._configured_orchestrator()` creates
the V3 queue and injects the handoff. The worker side uses the same adapter's
`claim_for_worker()` and `commit_result()` under the active run claim and V3
lease. If `RESEARCH_OS_V3_QUEUE_PATH` is unset, the existing runtime path is
unchanged.

## Verification

Run the deterministic integration and fault-injection tests from the repository
root:

```bash
/c/Python313/python.exe -m unittest tools.research_os_api.test_orchestration_v3_handoff -q
```

Companion existing suites:

```bash
cd v3
/c/Python313/python.exe -m unittest tests.test_queue_outbox -q
```

Hosted worker deployment remains blocked until #143 and owner-approved staging
resources are available; this change does not deploy workers or create hosted
resources.

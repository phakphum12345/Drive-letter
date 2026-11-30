# Orchestration Lifecycle Concurrency Review

- Repository: `phakphum12345/Drive-letter`
- Active branch: `security/orchestration-owner-isolation`
- Reviewed head: `5b8563c881af3335211200e7b0bcfbdcc861832f`
- Review date: 2026-11-30
- Status: **OPEN — implementation and regression work required**

## Scope

Review the V1/V2 orchestration lifecycle methods for concurrent requests and ambiguous executor outcomes. This is a source review of the active PR branch, not production or staging acceptance.

## Verified safeguards already present

1. `execute` uses a process-local re-entrant lock and active-run set to reject a second in-process execution of the same run.
2. A step is persisted as `running` before calling the runtime submit method.
3. Restart recovery converts ambiguous queued/running/interrupted steps to `reconciliation_required`.
4. `execute` refuses to replay reconciliation-required or otherwise ambiguous in-flight steps.
5. Regression tests cover the persisted pre-dispatch state, restart fail-closed behavior, and duplicate in-process execute calls.

These safeguards are useful but do not provide a cross-process claim, durable lease, executor idempotency, or proof of external side-effect outcome.

## Findings requiring follow-up

### CONC-001 — confirmation fallback dispatch is outside the execute claim

The confirmation path can call `runtime.submit(..., confirmed=True)` when the original task cannot be found. That submission happens before the subsequent call to `execute`, and therefore before the execute active-run guard protects the run. Two concurrent confirmation requests can race through this fallback path.

**Required closure**
- Serialize the complete confirmation transition and fallback dispatch per run.
- Persist a confirmation/dispatch-in-progress state before any fallback submit.
- On ambiguous outcome or process restart, require reconciliation rather than submitting again.
- Add a barrier-based concurrency test proving two simultaneous confirmations cause at most one fallback submission.

### CONC-002 — retry state mutation is outside the execute claim

The retry path changes failed steps back to planned before it calls execute. Concurrent retry/execute requests can observe or mutate intermediate state without one lifecycle-wide claim.

**Required closure**
- Put retry validation, state mutation, persistence, and dispatch under one atomic per-run lifecycle claim.
- Ensure the claim is not released between resetting a step and submitting it.
- Add concurrent retry-vs-retry and retry-vs-execute tests.

### CONC-003 — cancellation can race with an active dispatch

Cancellation mutates step and run state without coordinating with the active execute claim. A cancellation can mark a run cancelled while an executor submission is in flight; the eventual submit result may then overwrite or conflict with cancellation state.

**Required closure**
- Define explicit cancellation semantics for queued, running, awaiting-confirmation, and terminal steps.
- Serialize cancellation with dispatch state transitions.
- Do not claim that an external side effect was cancelled unless the executor confirms cancellation.
- Add deterministic cancel-vs-submit tests, including an ambiguous executor outcome.

### CONC-004 — process-local locking is not a durable multi-process claim

The current lock only coordinates threads in one Python process. It does not coordinate multiple API worker processes or service instances sharing the same persistence file.

**Required closure**
- Introduce a durable atomic claim/lease with owner token, expiry, fencing/version, and transactional compare-and-set semantics.
- Validate behavior under two independent processes sharing the same durable store.
- Reject stale lease holders after a newer fencing token is issued.
- Keep executor-side idempotency/reconciliation as a separate required control; a database lease alone cannot prove whether a side effect occurred.

## Acceptance tests required before closing this review

- Two concurrent confirm requests produce no duplicate fallback dispatch.
- Two concurrent retry requests cannot reset/dispatch the same step twice.
- Cancel racing with dispatch preserves a consistent state and records the executor outcome as known or reconciliation-required.
- Two independent processes cannot both acquire the same run/step dispatch claim.
- A stale lease holder cannot commit a result after a newer fencing token is active.
- Restart after each transition remains fail-closed when the external outcome is ambiguous.

## Security and release decision

Do not infer per-step permissions from agent capability declarations, request-body fields, or the current signed session role. The trusted session currently supplies identity and role; authoritative granular principal grants still require an approved source and policy contract.

Do not mark this review closed based only on unit tests or documentation. Require exact-head CI, deterministic concurrency tests, cross-process tests against the intended durable store, and an approved staging lifecycle with independent principals.

Overall release status remains **NOT_READY_FOR_PRODUCTION**. No production data, credentials, GitHub Secrets, Render settings, paid infrastructure, or running services were changed by this review.


## WP-01 implementation update — 2026-11-30

- Implementation branch: `security/orchestration-owner-isolation`.
- Current implementation head at review update: `c58297f8cfc1eafa227c772fa8b85465493e3010`.
- The complete in-process lifecycle path is now serialized by the orchestrator re-entrant lock: execute, confirm, retry and cancel hold the same critical section across validation, state mutation, persistence and executor interaction.
- Confirmation now persists an in-flight state before calling the runtime. A missing task or confirmation exception transitions to `reconciliation_required`; the former automatic fallback `runtime.submit(..., confirmed=True)` is removed because it could duplicate an unknown external side effect.
- Executor submit exceptions now persist `reconciliation_required` immediately. The operation is not made retryable merely because the API call failed.
- Cancellation of a step with a task identifier or an active/uncertain state is recorded as `reconciliation_required` unless an executor cancellation acknowledgement contract exists. The current runtime has no cancellation API, so the orchestrator does not claim that external cancellation succeeded.
- A late in-process submit completion cannot race with a cancel mutation because both operations are serialized. This is not a cross-process guarantee.
- Deterministic event-based tests added for confirm-vs-confirm, cancel-vs-submit, duplicate confirmation after completion, and restart confirmation with an unavailable runtime task. Existing execute-vs-execute coverage remains.
- Exact-head CI has not yet been confirmed for this revision. The test suite and remaining lifecycle race matrix must pass before WP-01 can be closed.

### Revised finding disposition

- CONC-001: **MITIGATED IN-PROCESS** — duplicate confirmation is serialized; no fallback re-submit occurs when task identity is unavailable. Cross-process protection remains WP-02.
- CONC-002: **MITIGATED IN-PROCESS** — retry reset, persistence and dispatch share one critical section. Cross-process protection remains WP-02.
- CONC-003: **MITIGATED FAIL-CLOSED IN-PROCESS** — cancel serializes with submit and never reports external cancellation without acknowledgement. Active/unknown operations require reconciliation.
- CONC-004: **OPEN** — process-local lock is not a durable claim, lease or fencing mechanism.

### Remaining WP-01 acceptance work

- Add deterministic retry-vs-retry, retry-vs-execute, cancel-vs-execute and stale-completion tests.
- Verify foreign-owner denial for execute, confirm, retry and cancel on both V1 and V2 HTTP surfaces.
- Verify persistence/restart behavior after confirmation, retry and cancellation transitions.
- Run focused and full API regressions, then verify all required checks on the exact final PR head.

Overall release status remains **NOT_READY**.


## WP-01 exact-head acceptance result — 2026-11-30

- Tested implementation SHA: `78fd95a85b38b4407fd47a072813e34b68ef07a5`.
- Workflow: [Research OS Workspace and Orchestration Owner Isolation #46336139352](https://github.com/phakphum12345/Drive-letter/actions/runs/46336139352).
- Result: **SUCCESS**. The focused lifecycle/V1/V2/validator steps passed, and the full API regression suite ran **534 tests, 5 skipped, 0 failures**.
- Focused suite counts: workspace isolation 6; orchestration unit 5; orchestration persistence/lifecycle 19; V1 HTTP 8; V2 HTTP 11; package/function inventory 10.
- Added deterministic coverage for confirm-vs-confirm, retry-vs-retry, retry-vs-execute, cancel-vs-execute, cancel-vs-submit, duplicate confirmation after completion, restart after execute/confirm/retry/cancel ambiguity, and stale submit completion after cancellation.
- V1 and V2 foreign-owner tests exercise execute, confirm, retry and cancel in addition to owner-scoped reads.
- A stale executor result is ignored after a newer reconciliation-required transition; the task identifier is retained for later operator investigation.
- CONC-001, CONC-002, CONC-003: **MITIGATED IN-PROCESS AND TESTED**.
- CONC-004: **OPEN** — the shared lock is process-local and does not prevent two independent processes from dispatching the same step.
- External cancellation is still not acknowledged by the current runtime. Task-backed cancellation remains reconciliation-required.
- WP-01 code/test acceptance is complete for the current in-process runtime; PR merge remains gated on all exact-head repository workflows and repository-required review/approval.
- WP-02 through WP-05 remain open; production readiness remains **NOT READY**.

# Research OS Orchestration Recovery Runbook

**Status:** Operational hold procedure for the current V1/V2 orchestration runtime  
**Applies to:** \`/v1/agents/orchestrations/{run_id}\` and \`/v2/orchestrations/{run_id}\`  
**Related PR:** [#136](https://github.com/phakphum12345/Drive-letter/pull/136)

## 1. Safety rule

An orchestration step in \`reconciliation_required\` has an external outcome that is not proven. Do not infer that the operation failed because an API request timed out, the process restarted, a confirmation task disappeared, or a worker lease expired.

**Do not automatically execute, confirm, or retry an ambiguous step.** The API rejects execute/confirm/retry while reconciliation is required. Do not edit the orchestration JSON file directly to force a state transition.

## 2. Detect and preserve evidence

1. Authenticate as the same principal that owns the run.
2. Read the run and its timeline using the V1 or V2 owner-scoped GET endpoints.
3. Record the \`run_id\`, \`step_id\`, \`task_id\` (if known), attempt count, current step/run status, timestamps, and event IDs.
4. Preserve the API response and relevant service logs using the approved evidence process.
5. Redact session tokens, OAuth codes, provider credentials, API keys, and secret-bearing context before sharing evidence.

A foreign owner must receive the same not-found behavior as for a nonexistent run. Do not ask another principal to probe the resource.

## 3. State handling

| Observed state | Safe action | Prohibited assumption |
|---|---|---|
| \`planned\` with no task ID | May be cancelled before dispatch | Do not imply an external task was cancelled |
| \`queued\`, \`running\`, \`blocked\`, \`interrupted\` after restart | Treat as ambiguous; wait for reconciliation | Do not replay because the API restarted |
| \`awaiting_confirmation\` with task ID | Confirm only while the original runtime task is available and the run is not ambiguous | Do not submit a replacement task if the original task cannot be found |
| \`reconciliation_required\` | Preserve evidence and keep execution on hold | Do not execute, confirm, retry, or manually rewrite status |
| \`completed\` or \`failed\` | Treat as terminal for this run | Do not mutate historical outcome |
| \`cancelled\` | Treat as terminal only for work cancelled before dispatch or after a future executor acknowledgement | Do not infer external cancellation from an API response alone |

## 4. Cancellation behavior

The current \`AgentTaskQueue\` runtime does not expose a cancellation acknowledgement contract or durable operation-status lookup.

- Undispatched steps can be marked cancelled.
- A task-backed or active/uncertain step is moved to \`reconciliation_required\`.
- A cancellation request is not proof that the executor stopped or that no side effect occurred.
- If a late submit/confirmation result arrives after a newer cancellation/reconciliation transition, the orchestrator records the task reference and ignores the stale result rather than overwriting the newer state.

Do not tell users that an external task was cancelled unless the executor supplies a verifiable acknowledgement.

## 5. Restart recovery

On process restart, ambiguous in-flight states are converted to \`reconciliation_required\` and persisted. Recovery does not automatically replay those steps.

If the persisted JSON file is unreadable or truncated:
1. Stop orchestration execution.
2. Preserve the original file and filesystem metadata.
3. Do not replace it with an empty file or reconstruct ownership from client data.
4. Escalate for approved backup/recovery review.

## 6. Current resolution limitation

There is currently no trusted executor operation-status API and no operator reconciliation endpoint that can safely resolve an unknown external side effect. Therefore, the safe terminal action for an ambiguous operation is **HOLD / MANUAL REVIEW REQUIRED**. Keep the run in \`reconciliation_required\` until WP-03 supplies an executor contract, authoritative status lookup, idempotency boundary, evidence model, and an explicitly authorized resolution procedure.

A manual operator must not edit the JSON state or invent a success/failure result.

## 7. Required evidence for future resolution

Before an operation can be resolved, the future executor integration must provide:
- Stable idempotency key and unique dispatch attempt ID.
- Run/step binding and executor operation identifier.
- Authoritative status: accepted, running, completed, rejected, cancelled, or unknown.
- Side-effect result/evidence and a trustworthy timestamp.
- Cancellation acknowledgement where cancellation is supported.
- Fencing/idempotency evidence proving that stale workers cannot commit or repeat the side effect.

## 8. Escalation and release status

Escalate unresolved outcomes to the service owner and security reviewer. Include the exact repository commit SHA and workflow evidence. Never include secrets in incident tickets or PR descriptions.

**Production readiness remains NOT READY** while durable cross-process claims, executor-side idempotency/reconciliation, authoritative per-step grants, and live two-principal staging acceptance remain open.

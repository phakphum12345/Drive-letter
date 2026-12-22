# Orchestration Per-Step Permission Grants — WP-04

- Repository: `phakphum12345/Drive-letter`
- Base: `main`
- Base commit: `301d2d8cc6bd0f4d4771ca7addd194ea5d823851` (WP-03 merged)
- Work branch: `security/orchestration-wp04-mainline`
- Status: **IMPLEMENTATION IN PROGRESS — NOT ACCEPTED**
- Date: 2026-11-30

## 1. Objective

Replace heuristic-only executor confirmation with an authoritative, owner-scoped, per-step permission grant. A run-level confirmation, UI state, router classification, client-supplied flag, or approval from a different step must never authorize a side effect.

## 2. Security invariants

1. Default deny: a side-effecting step cannot dispatch unless an explicit valid grant exists.
2. Classification is server-owned. The executor/capability registry classifies operation risk; clients cannot downgrade a side-effecting operation to read-only.
3. A grant binds the verified owner/principal, authenticated session, orchestration run, step ID, attempt policy, executor identity, operation/capability, and immutable request fingerprint.
4. Grants are narrow, short-lived, revocable, and single-use by default. No wildcard executor, operation, run, or step grants.
5. A grant for step A cannot authorize step B, a modified request, a new attempt, a different owner/session, or a different executor.
6. Missing, expired, revoked, consumed, malformed, mismatched, or unverifiable grants fail closed before the intent can enter `dispatching` or the executor can be invoked. A prepared intent may remain for audit, but it is never an authorization.
7. Approval decisions are persisted transactionally with an append-only audit record. No in-memory-only approval authority.
8. Approval and execution are separate: approval records intent only; the executor must still satisfy WP-03 idempotency and WP-02 fencing.
9. Cancellation, owner/session revocation, or policy revocation invalidates unconsumed grants.
10. Never trust owner IDs, session IDs, scopes, executor capabilities, grant IDs, or approval states supplied by an untrusted request body.

## 3. Grant lifecycle

`requested → pending → approved → consumed`

Terminal alternatives: `denied | expired | revoked | invalidated`.

- Request: authenticated owner asks to authorize one concrete step operation. Persist exact request fingerprint and server-derived risk classification.
- Decide: an authorized approval actor explicitly approves or denies that exact fingerprint. Decision is immutable; changed input requires a new request.
- Consume: atomically bind one approved grant to the active WP-02 claim/fencing generation and WP-03 dispatch idempotency key. Exactly one consumer wins.
- Revoke: owner/session/policy revocation blocks any unconsumed grant. A consumed grant cannot be retroactively erased; record revocation and require executor cancellation/reconciliation if already dispatched.
- Expire: server/database time controls expiry; clients cannot extend it.

## 4. Durable data model

Add versioned tables using `CloudLocalStore`:

### Permission grant

- grant ID, owner ID, principal/session identity
- run ID, step ID, allowed attempt number (default exactly one)
- executor ID, operation/capability, server-derived risk class
- canonical request fingerprint
- state, requested/decided/expiry/consumed timestamps
- approver principal and decision reason
- consumed dispatch idempotency key and fencing token

### Permission audit

Append-only events for requested, approved, denied, consumed, expired, revoked, invalidated and conflict decisions. Store no bearer tokens or secrets.

## 5. Enforcement sequence

1. Authenticate request and derive owner/session/principal from the server session.
2. Resolve executor and operation from a server-side allowlist.
3. Classify side-effect risk server-side; unknown capability is denied.
4. Compute immutable request fingerprint over owner, run, step, attempt, executor, operation and canonical payload.
5. Create or retrieve a pending grant only for the exact same fingerprint.
6. Require an explicit approval decision by the configured approval authority; no implicit allow.
7. Immediately before dispatch, transactionally consume the grant while validating current owner, session, request fingerprint, attempt, dispatch key and WP-02 claim/fencing generation.
8. Only after successful consumption may WP-03 create/advance the dispatch intent and call the executor.
9. On any failure, do not invoke the executor. Persist an audit reason that is safe to expose.

## 6. Required tests

- No grant / pending / denied / expired / revoked / malformed grant => no executor call.
- Approved grant for step A cannot authorize step B.
- Modified payload, executor, operation, attempt, owner or session invalidates the grant.
- Concurrent consumption by independent processes yields exactly one winner.
- Expiry uses DB/server time, not caller-supplied time.
- Revocation racing consumption has one deterministic transactional winner.
- Client-supplied owner/session/approval/capability fields cannot grant authority.
- Approval audit is append-only and owner-scoped.
- WP-02 stale fencing token and WP-03 conflicting idempotency key reject grant consumption.
- No secrets or bearer credentials appear in logs, responses or audit details.
- SQLite and disposable PostgreSQL concurrency tests.
- Existing owner isolation, API authentication, approval and orchestration regression suites remain green.

## 7. Explicit boundaries

This work does not authorize or perform live OAuth provisioning. WP-05 remains blocked on two owner-approved staging principals and credentials. No Render settings, GitHub secrets, external credentials, production data, hosted infrastructure or deployments are changed.

A permission grant is not a general capability token. It cannot approve repository merges, releases, installs, deployments, secret access, or arbitrary tool invocation unless a separate explicit policy contract names and authorizes that exact operation.

## 8. Exit criteria

WP-04 is source-complete only after durable grant lifecycle, dispatch-time enforcement, race/revocation tests, exact-head CI, independent authorization/security review and post-merge verification pass.


## 9. Current implementation snapshot — 2026-11-30

The Draft WP-04 branch now also includes the first authenticated API/dispatch integration:

- Database-mode API startup constructs both `DurableOrchestrationStore` and `OrchestrationPermissionStore` over the same CloudLocalStore.
- The only currently classified operation is `research_os.agent_task_queue / agent_task.submit`, classified server-side as `side_effect`. Unknown risk classes are rejected; the client cannot request `read_only` to bypass a grant.
- Owner-only endpoint `POST /v1/agents/orchestrations/{run_id}/steps/{step_id}/permission-grant` creates a pending grant bound to the verified session and exact next attempt.
- Owner-only approve/deny/revoke endpoints decide the exact persisted grant; owner/principal/session values are derived from the verified session, never accepted from the request body.
- Durable execution pauses at `awaiting_permission` until the exact grant is approved. Immediately before runtime invocation it consumes the one-time grant under the active WP-02 claim, bound to the same canonical request fingerprint and stable dispatch idempotency key.
- Database-mode execution ignores the client `confirmed` flag; the explicit grant is the authority for the exact step operation. The runtime is only told `confirmed=True` after successful grant consumption.
- Session mismatch revokes the old grant and returns the step to `awaiting_permission`; it does not dispatch.
- API regression tests cover create → blocked execute → request grant → owner approve → execute → consumed audit.

Remaining acceptance: the API route suite, PostgreSQL concurrent consumption/revocation tests, cross-process race tests and full exact-head CI must pass. The current operation allowlist is intentionally narrow; no other executor or capability is implicitly authorized.


### Database-mode boundary

WP-04 enforcement is active when the orchestrator is configured with the WP-02 database-backed control plane. The legacy JSON/local path does not have the durable claim/grant transaction boundary and is not an acceptable execution mode for shared, remote or external side effects. This PR does not silently switch local installs into database mode; enabling it remains an explicit operator configuration decision. The UI must surface the configured backend and fail closed when a requested protected operation has no permission store.


## API and session handling

- Owner-only API routes request, inspect, approve, deny and revoke a grant. The read route returns only owner-visible grant metadata.
- The authenticated session ID is persisted server-side with the step and grant so a later request can revalidate the same session. It is removed from public orchestration and grant payloads; dispatch idempotency keys and fencing tokens are also redacted.
- Internal durable serialization and public API serialization are separate functions. Do not redact a binding before persisting it.
- Flutter and web owner journeys are tracked in child issue #173 / stacked PR #174. Approval remains separate from execution.

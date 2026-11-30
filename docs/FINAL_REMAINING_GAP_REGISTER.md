# Research OS — Final Remaining Gap Register

> **Current-status pointer (2026-11-30):** This file preserves a dated historical evidence snapshot. The current repository baseline, open work packages, desktop acceptance status and owner-blocked gates are tracked in [Research OS Completion Ledger](RESEARCH_OS_COMPLETION_LEDGER.md). Preserve the historical SHA and test evidence below; do not interpret it as the latest mainline status when it differs from the ledger.


- Reviewed PR head: `d1a6a7272f51c6dd73540c5fc20782f98f56e0de`
- Main merge commit: `3faca55e0afd017c7970c576339d0af3b16ae977`
- Date: 2026-11-29
- Overall status: **CODE_MERGED; NOT_READY_FOR_PRODUCTION**

## P0 — production release blockers

| Gap | Current evidence | Required closure |
|---|---|---|
| Hosted durable database and volume | Disposable PostgreSQL integration and Docker named-volume recreation pass | Owner-approved non-production hosted DB/volume; restart, reconnect, upload/download checksum, backup/restore and rollback |
| Legacy data migration | Generic idempotent adapter and dry-run contract | Inventory every legacy store, approve mapping/data owner, rehearse on disposable copy, reconcile counts/checksums and rollback |
| Live identity and tenant isolation | Synthetic API/Chromium tests and source authorization checks | Approved OAuth test app and two independently provisioned staging principals; login/refresh/revoke and cross-tenant read/write/delete/export matrix |
| Worker/Windows Agent deployment | Retry/dead-letter, lease fencing, Agent renewal and Windows installer component CI pass | Disposable staging API and Windows VM; enroll Agent, execute long job, partition/reconnect, restart, checkpoint resume and duplicate suppression |
| Production observability | Health summary and bounded owner-only process counters; no production telemetry backend | Structured correlated logs, metrics, traces, alert delivery and runbook test |
| Approved backup/restore target | Backup integrity, disposable PostgreSQL and Docker named-volume tests pass | Owner-approved disposable target, restore/reconcile/rollback rehearsal, encryption/key ownership and measured RPO/RTO |
| Full user journey | Isolated browser/API and installer component journeys pass | Complete fresh install → auth → workspace → research → provider → result/evidence/export → sign-out on approved staging |

## P1 — important product/operational gaps

- Live Ollama request, provider timeout and explicit-consent Gemini fallback using approved test credentials.
- Cross-device durable conversation history and workspace/file CRUD/upload/edit/delete.
- Executor bindings for remaining unbound functions; no mutation UI without canonical server executor, permission, validation, audit and idempotency contract.
- Plugin marketplace signed manifest, install/enable/disable, scoped permissions, secret handling, audit and rollback.
- API key lifecycle, usage/cost ledger and credential recovery.
- Unified evidence provenance, retention/TTL, tamper-evidence and correlation across stores.
- Accessibility, localization, timezone and responsive-device audit.
- Signed artifact, SBOM, provenance and reproducible build verification.

## P2 — governance and product maturity

- Privacy/legal applicability matrix and documented data classification/retention approvals.
- Product outcomes, analytics and experimentation plan with privacy boundaries.
- Business continuity cost envelope and tested RPO/RTO objectives.
- Decommissioning, migration and end-of-life procedure.
- Independent security assessment and operational incident exercises.

## Closure rule

A gap closes only with an exact code/config revision, exact tested SHA, environment, reproducible result, evidence link, responsible reviewer and residual-risk statement. Documentation or source inspection alone cannot close a runtime/staging gate.


## Current mainline audit — 2026-11-29 (PR #132)

- Canonical repository: `phakphum12345/Drive-letter`.
- Current `main` SHA: `3310539822cce3f112088a5082cefb36ea9aa09f`.
- Latest merged change: PR [#132 — Clarify Cloud storage readiness and provider setup](https://github.com/phakphum12345/Drive-letter/pull/132).
- PR #132 head SHA: `1d116b099afe65b0b6e5a430f8b8f7a06c19bd9b`; merge commit: `3310539822cce3f112088a5082cefb36ea9aa09f`.
- PR #132 exact-head checks: 65 total; 61 success, 4 skipped, 0 failed, 0 pending at merge review.
- Post-merge checks on the merge commit: 59 total; 49 success, 10 skipped, 0 failed, 0 pending at the latest completed inventory.
- Open PRs at the time of this audit: none.
- PR #132 reconciled the unique Cloud + Local storage readiness UI, provider-neutral setup guide, and owner-controlled Render environment placeholder. It did not create a database, set a secret, deploy/restart a service, provision paid infrastructure, or change production data.
- The stale PR #124 branch was superseded by PR #132; PR #128's durable-storage implementation is already included in merged PR #129 and was not duplicated.

### Current decision

**CODE_MERGED; NOT_READY_FOR_PRODUCTION.** Repository CI and source-backed component tests are green for the observed main commit. They do not close the external runtime/staging acceptance gates below.

### Remaining external gates (still BLOCKED / UNKNOWN)

1. Owner-approved hosted PostgreSQL and durable file storage, including restart/reconnect, checksums, backup/restore and measured RPO/RTO.
2. Approved legacy-store mapping, disposable migration rehearsal, reconciliation and rollback.
3. Live OAuth with two independently provisioned staging principals and cross-tenant read/write/delete/export tests.
4. Deployed Windows Agent against a disposable staging API, including enrollment, lease renewal, partition/reconnect, restart, checkpoint resume and duplicate suppression.
5. Production observability, distributed tracing, alert delivery and runbook exercise.
6. Complete fresh-install → sign-in → workspace → research → provider → result/evidence/export → sign-out journey on approved staging.
7. Live Ollama/provider timeout and explicit-consent Gemini fallback with approved test credentials; CA-trusted signed release, SBOM and reproducible provenance.
8. Read-only diagnosis of the user's actual Windows Friend service host; GitHub CI cannot establish local service/listener health.

### Audit and safety rules

- Keep this register open until each external gate has exact environment, tested SHA, reproducible evidence, owner/reviewer and residual-risk statement, or is explicitly blocked with the missing owner action.
- Never infer live service health from source tests or GitHub-hosted runners.
- No production credentials, user data, Owner Friend data, paid resources, Render secrets, deployment settings or service restarts were changed by this audit.
- Skipped checks are recorded as skipped, not silently counted as successful; each workflow's skip policy remains authoritative.

## Workspace owner isolation — source implementation verified, runtime/UI gates remain open (2026-11-29)

- Exact final tested head: `30f78a2e9684e77bcd3f8340af1d0ce069059fb8`; workflow run [#46278321275](https://github.com/phakphum12345/Drive-letter/actions/runs/46278321275) PASS.
- V2 workspace listing and knowledge search derive owner scope from the verified session principal; cross-owner and ownerless legacy access is denied with the same 404 response.
- Workspace index schema v2 remains backward-compatible with schema-v1 reads/imports. No legacy workspace ownership was inferred, migrated or rewritten; ownerless legacy data stays hidden until the data owner approves a mapping.
- New workspace creation requires a non-empty owner_id; legacy ownerless workspaces remain hidden and are not automatically assigned. Record IDs are scoped by workspace and survive restart without cross-workspace overwrite.
- Workspace list/search now have verified allowlisted read-only Function Inspector runners. V2 emits correlated `workspace.access` events for allowed/denied reads using HMAC-derived pseudonymous owner/workspace references; query text, workspace names and record content are not logged. External log retention/central collection remains UNKNOWN.
- Remaining workspace gaps: approved legacy owner mapping and durable/local runtime acceptance. The live two-principal OAuth staging matrix remains a separate P0 external gate.
- This does not close E2E-003 or the full user journey. Durable staging create/reload and cross-device acceptance are still BLOCKED; overall status remains **NOT_READY_FOR_PRODUCTION**.


### Workspace Inspector/access-audit CI evidence — 2026-11-29

- Implementation code SHA: `75fa59ec58e1085301c10733e2a25486893c61e2`; workflow [#46286965879](https://github.com/phakphum12345/Drive-letter/actions/runs/46286965879) PASS.
- Source/API/browser tests: 6 workspace-engine, 10 V2 HTTP, 10 inventory validator, JavaScript syntax and DOM harness PASS; full API suite 521 tests / 5 skipped PASS.
- HMAC-derived owner/workspace references protect audit pseudonyms. Runtime log retention/central collection and legacy owner mapping remain UNKNOWN; durable staging acceptance remains BLOCKED.


## Orchestration owner isolation — source/API CI PASS; staging gate remains open (2026-11-30)

- Exact tested SHA: `82662ea6a353c8212cffc5ef7166641050cea1bb`; workflow [#46289293473](https://github.com/phakphum12345/Drive-letter/actions/runs/46289293473) PASS.
- V1 and V2 orchestration endpoints derive owner scope only from the verified session and enforce it for list, get, timeline, execute, confirm, retry and cancel. Client-supplied owner_id is not trusted.
- Persistence schema v3 records owner_id. Legacy records without owner_id remain hidden; no owner assignment/migration is performed.
- Source/API regression: 524 tests / 5 skipped; focused owner-isolation, persistence migration, inventory and authenticated performance checks PASS.
- Still BLOCKED: live OAuth with two independent staging principals; staging lifecycle and cross-tenant matrix; authoritative per-step permission grants. Recovery now persists a `running` step before dispatch, moves ambiguous queued/running/interrupted steps to `reconciliation_required` after restart, and refuses automatic replay. A per-process active-run guard prevents duplicate concurrent dispatch in one API process. This is a fail-closed safety mitigation, not durable idempotency: cross-process atomic claims/leases, executor-side idempotency or reconciliation protocol, crash-window fault-injection against a real side-effecting executor, and authoritative principal permission grants remain unimplemented/unverified. The signed session currently carries identity and role only; do not infer granular grants from client fields or agent declarations. Overall status remains **NOT_READY_FOR_PRODUCTION**.


## Orchestration lifecycle concurrency — WP-01 in progress (2026-11-30)

- Existing PR: [#136](https://github.com/phakphum12345/Drive-letter/pull/136); branch: `security/orchestration-owner-isolation`.
- Latest implementation SHA at this update: `c58297f8cfc1eafa227c772fa8b85465493e3010`.
- Execute, confirm, retry and cancel now share a process-local re-entrant lifecycle lock held across state validation, persistence and runtime calls.
- Confirmation persists its in-flight state before runtime confirmation. If the task is unavailable or confirmation fails, the step becomes `reconciliation_required`; automatic fallback submission is removed to avoid duplicate side effects.
- Submit exceptions now persist `reconciliation_required`. The orchestrator does not automatically replay the operation.
- Cancellation does not claim success for an external task without executor acknowledgement. Since the current runtime exposes no cancellation acknowledgement contract, tasks with a task ID or ambiguous active state remain `reconciliation_required`.
- Added deterministic tests for confirm-vs-confirm, cancel-vs-submit and duplicate confirm after completion. Existing execute-vs-execute and restart ambiguity tests remain.
- **WP-01 remains OPEN** pending retry/cancel race matrix, foreign-owner action coverage, restart-transition coverage, full regression and exact-head required CI.
- **WP-02 remains OPEN:** the current lock is process-local. Existing orchestration state is JSON-file persistence and is not an atomic cross-process claim store. No distributed lease/fencing guarantee is claimed.
- **WP-03 remains OPEN:** no executor-side idempotency key, side-effect-boundary deduplication or authoritative operation lookup contract is verified.
- **WP-04 remains OPEN:** current signed session provides identity/role only; no approved authoritative per-step grant source has been established.
- **WP-05 remains BLOCKED:** live two-principal OAuth staging requires approved independent staging identities and credentials.
- Production readiness remains **NOT READY**. No production data, credentials, GitHub Secrets, Render configuration, paid infrastructure or live services were changed.


## WP-01 lifecycle concurrency — exact-head acceptance passed (2026-11-30)

- PR: [#136](https://github.com/phakphum12345/Drive-letter/pull/136)
- Tested SHA: `78fd95a85b38b4407fd47a072813e34b68ef07a5`
- Workflow: [#46336139352](https://github.com/phakphum12345/Drive-letter/actions/runs/46336139352) — **SUCCESS**
- Full API regression: **534 passed, 5 skipped, 0 failures**.
- Focused suite counts: workspace isolation 6; orchestration unit 5; persistence/lifecycle 19; V1 HTTP 8; V2 HTTP 11; package/function inventory 10.
- Execute/confirm/retry/cancel now serialize across the complete in-process lifecycle. Submit and confirmation state is persisted before runtime interaction. Ambiguous results are reconciliation-required and are never automatically replayed.
- Stale executor completion after cancellation/reconciliation is ignored; the task identifier is retained for later operator reconciliation.
- Foreign-owner V1/V2 lifecycle actions execute/confirm/retry/cancel are covered by regression tests.
- **WP-01 implementation/test acceptance: COMPLETE for the current single-process runtime. PR merge remains pending exact-head repository-wide workflows and required review/approval.**
- **WP-02 OPEN:** the lock remains process-local. The existing `CloudLocalStore` is the canonical transactional persistence boundary (SQLite local/test; PostgreSQL cloud), but orchestration-specific claims, monotonic fencing, independent-process tests and deployment acceptance are not yet implemented.
- **WP-03 OPEN:** `AgentTaskQueue` remains in-memory/synchronous and does not expose executor-side idempotency, authoritative operation lookup, or cancellation acknowledgement. Do not treat it as a production side-effect executor.
- **WP-04 OPEN/BLOCKED ON AUTHORITY:** `OwnerPolicy` is owner/tool-boundary policy, not a principal/resource/action/capability grant source with expiry/revocation/version. Production per-step execution remains deny-by-default until an authoritative source is approved.
- **WP-05 BLOCKED:** live two-principal OAuth staging requires approved independent identities and credentials; local synthetic tests do not substitute for staging acceptance.
- Production readiness remains **NOT READY**.

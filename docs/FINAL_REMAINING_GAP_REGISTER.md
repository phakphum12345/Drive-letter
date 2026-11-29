# Research OS — Final Remaining Gap Register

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

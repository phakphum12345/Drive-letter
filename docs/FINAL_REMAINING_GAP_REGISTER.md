# Research OS — Final Remaining Gap Register

- Reviewed SHA: `0bb92a9937075b29067b0eb53502a5da9fa598b0`
- Date: 2026-11-29
- Overall status: **NOT_READY_FOR_PRODUCTION**

## P0 — release blockers

| Gap | Current evidence | Required closure |
|---|---|---|
| Hosted durable database and volume | Disposable PostgreSQL integration and Docker named-volume restart pass | Owner-approved non-production hosted DB/volume; restart, reconnect, upload/download checksum, backup/restore and rollback |
| Legacy data migration | Generic idempotent adapter and dry-run contract | Inventory every legacy store, approve mapping/data owner, rehearse on disposable copy, reconcile counts/checksums and rollback |
| Live identity and tenant isolation | Synthetic API/Chromium tests and source authorization checks | Approved OAuth test app and two independently provisioned staging principals; login/refresh/revoke and cross-tenant read/write/delete/export matrix |
| Worker/Windows Agent deployment | Retry/dead-letter, lease fencing, Agent lease renewal and Windows package CI | Disposable staging API and Windows VM; enroll Agent, execute long job, partition/reconnect, restart, checkpoint resume and duplicate suppression |
| Installer lifecycle | Windows publish/package CI | Disposable Windows VM; install/upgrade/rollback/uninstall; preserve user data; signature/provenance verification |
| Production observability | Health summary only; no production telemetry backend | Structured correlated logs, metrics, traces, alert delivery and runbook test |
| Full user journey | Isolated component/browser journeys | Complete fresh install → auth → workspace → research → provider → result/evidence/export → sign-out on approved staging |

## P1 — important product/operational gaps

- Live Ollama request, provider timeout and explicit-consent Gemini fallback using approved test credentials.
- Cross-device durable conversation history and workspace/file CRUD/upload/edit/delete.
- Package/function executor bindings for the remaining unbound functions; no mutation UI without canonical server executor, permission, validation, audit and idempotency contract.
- Plugin marketplace signed manifest, install/enable/disable, scoped permissions, secret handling, audit and rollback.
- API key lifecycle, usage/cost ledger and credential recovery.
- Unified evidence provenance, retention/TTL, tamper-evidence and correlation across stores.
- Accessibility, localization, timezone and responsive-device audit.
- Artifact signature, SBOM, provenance and reproducible build verification.

## P2 — governance and product maturity

- Privacy/legal applicability matrix and documented data classification/retention approvals.
- Product outcomes, analytics and experimentation plan with privacy boundaries.
- Business continuity cost envelope and tested RPO/RTO objectives.
- Decommissioning, migration and end-of-life procedure.
- Independent security assessment and operational incident exercises.

## Closure rule

A gap closes only with an exact code/config revision, exact tested SHA, environment, reproducible result, evidence link, responsible reviewer and residual-risk statement. Documentation or source inspection alone cannot close a runtime/staging gate.

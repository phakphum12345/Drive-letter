# Research OS — E2E Implementation Roadmap

- Roadmap ID: ROS-E2E-ROADMAP-001
- Baseline: `a11eee71c948045cb4c7d7a6120f0024e18958b5`
- Approach: dependency-first, risk-first, separate pull requests
- No paid infrastructure or production mutation is authorized by this roadmap.

## Phase 0 — Establish safe test foundation
**Priority:** P0  
**Deliverables:** staging topology, disposable test identities, synthetic datasets, redacted evidence store, exact-SHA test runner.
**Dependencies:** owner approval of staging boundary and available non-production credentials.
**Acceptance:** tests cannot access Owner production data; secrets are injected at runtime; all runs record SHA and environment.
**Tests:** preflight and negative access tests.

## Phase 1 — Durable data and recovery
**Priority:** P0  
**Scope:** PostgreSQL configuration/migrations, durable volume, legacy JSON store inventory, backup/restore and rollback.
**Reuse:** `cloud_local_store.py`, existing Cloud + Local schema/contracts and current storage abstractions.
**Do not:** create a second persistence authority or migrate/delete legacy data without an approved plan.
**Acceptance:** restart, backup, restore, integrity comparison and migration rollback all pass on disposable staging.
**Tests:** E2E-008, E2E-009, E2E-016, E2E-017.

## Phase 2 — Identity and authorization
**Priority:** P0  
**Scope:** provider handoff, session issuance/expiry/revocation, roles, owner scope and cross-client authorization.
**Acceptance:** two independent principals cannot access each other's resources; revoked credentials fail closed; UI and API agree on identity.
**Tests:** E2E-002, E2E-014.

## Phase 3 — Cloud + Local execution path
**Priority:** P0  
**Scope:** authoritative worker dispatch, Agent enrollment/service transport, lease fencing, checkpoint resume, retry/DLQ and recovery.
**Architecture rule:** preserve one source of truth for job ownership and state; reconcile queue and event-store boundaries rather than adding a competing queue.
**Acceptance:** job executes under authorized mode, stale lease cannot commit, restart recovers eligible work, duplicates are suppressed.
**Tests:** E2E-010, E2E-012, E2E-013.

## Phase 4 — Provider and integration resilience
**Priority:** P1  
**Scope:** Ollama and approved cloud provider live requests, timeout/circuit behavior, policy-controlled fallback, Google OAuth/Workspace and GitHub integration.
**Acceptance:** no silent mock fallback; user data classification respected; secrets never appear in logs/client bundle.
**Tests:** E2E-005, E2E-006, E2E-007.

## Phase 5 — User experience and platform qualification
**Priority:** P1  
**Scope:** browser Control Center, Flutter surfaces, Windows service and installer lifecycle, localization, accessibility and responsive behavior.
**Acceptance:** critical journeys work on supported target platforms; empty/error/offline states recover clearly; user data preserved.
**Tests:** E2E-001, E2E-011, E2E-017, E2E-018.

## Phase 6 — Observability and release qualification
**Priority:** P0/P1  
**Scope:** metrics backend, trace propagation, alert thresholds, diagnostics, signed artifact/provenance and runbooks.
**Acceptance:** operational failures are detectable and traceable; release artifact is verified against exact source SHA.
**Tests:** E2E-015, E2E-019, E2E-020.

## Consolidated implementation and review mode

The dependency-ordered implementation has been consolidated on `e2e/full-system-implementation` and published for review in PR #129: https://github.com/phakphum12345/Drive-letter/pull/129. Do not open duplicate PRs for the same change set. PR #129 includes the durable-storage work represented by PR #128 as an ancestor; do not merge duplicate storage changes separately. PR #124 and PR #114 remain untouched.

The current code is CI-ready for merge review only when every required check passes on the exact current PR head. This does not waive security, data-owner, staging, signature, or production release gates. Merge does not equal production certification.

## PR slicing plan
1. PR-A: staging E2E harness and evidence contract (no production config).
2. PR-B: durable storage and migration/restore readiness.
3. PR-C: identity and tenant-isolation E2E.
4. PR-D: worker dispatch and Local Agent transport/recovery.
5. PR-E: provider failover and integration E2E.
6. PR-F: Windows install/upgrade/signing qualification.
7. PR-G: production observability and release readiness.

Do not open all implementation PRs simultaneously. Complete dependency and acceptance review before starting each slice. PR #124 and PR #114 remain untouched and separate.

## Gate policy
- A phase cannot be called complete if required tests are skipped or blocked.
- P0 failures block production release.
- Every PR must use READ → ANALYZE → MODIFY → TEST → AUDIT → MERGE → VERIFY → FOLLOW-UP.
- Merge only exact tested head SHA with all required checks successful.

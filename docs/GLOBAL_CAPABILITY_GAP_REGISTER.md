# Global Application Capability Gap Register

- Register ID: ROS-GAP-001
- Baseline SHA: `a11eee71c948045cb4c7d7a6120f0024e18958b5`
- Scope: 29 domains in `GLOBAL_APPLICATION_DEVELOPMENT_INDEX.md`
- This register is evidence-based; UNKNOWN is not equivalent to complete.

## Priority scale
- P0: production safety, data integrity, identity, security or critical journey blocker.
- P1: essential product/release capability or reliability gap.
- P2: important quality, usability, governance or operational maturity.
- P3: optimization or non-critical improvement.

## Domain register

| # | Domain | Status | Priority | Evidence / gap |
|---|---|---|---|---|
| 1 | Product Strategy & Opportunity | UNKNOWN | P2 | Validated outcomes and current product strategy evidence not inspected |
| 2 | Requirements & Product Management | PARTIAL | P1 | Need full requirements-to-journey traceability |
| 3 | User Research & Human Factors | UNKNOWN | P2 | Research evidence absent from inspected scope |
| 4 | UX, UI & Design System | PARTIAL | P1 | Source and widget tests exist; usability/accessibility run absent |
| 5 | System Architecture & Technical Design | PARTIAL | P1 | Multiple layers exist; deployed topology and trust-boundary E2E incomplete |
| 6 | Application Engineering & Code Quality | PARTIAL | P1 | Source/test breadth exists; exact-SHA validation not executed here |
| 7 | Data Architecture & Information Governance | PARTIAL | P0 | PostgreSQL, legacy-store migration, durable volume and restore need qualification |
| 8 | API, Backend & Service Engineering | PARTIAL | P0 | Contract and API tests exist; deployed API E2E absent |
| 9 | Identity, Authentication & Authorization | PARTIAL | P0 | Provider callback/session contract tests and per-session/revoke-all fail-closed tests exist; pending OAuth state is now bounded and concurrency-protected; live provider lifecycle and two-principal deployed tenant isolation E2E remain absent |
| 10 | Integrations & Interoperability | PARTIAL | P1 | Live OAuth/provider and failure-path tests absent |
| 11 | Security Engineering | PARTIAL | P0 | Source controls exist; independent live security validation absent |
| 12 | Privacy, Legal, Safety & Compliance | UNKNOWN | P1 | Formal applicability and operational privacy evidence not inspected |
| 13 | AI, ML & Intelligent Features | PARTIAL | P1 | Real provider/model behavior and policy-controlled fallback unverified |
| 14 | Platform, Runtime & Device Engineering | PARTIAL | P0 | Real Windows install/service and client platform parity unverified |
| 15 | Reliability, Performance & Resilience | PARTIAL | P0 | Worker dispatch, automatic recovery and capacity E2E remain open |
| 16 | Quality Engineering & Testing | PARTIAL | P0 | Need consolidated end-to-end suite and evidence ledger |
| 17 | DevOps, CI/CD & Software Supply Chain | PARTIAL | P1 | Need exact artifact signature/provenance/reproducibility verification |
| 18 | Observability, Support & Operations | PARTIAL | P0 | Production metrics backend, trace export, alerting/dashboard not evidenced |
| 19 | Governance, Risk & Human Control | PARTIAL | P1 | Need prove approval boundaries on real operational actions |
| 20 | Localization, Globalization & Regional Readiness | PARTIAL | P2 | Need Thai/English, locale, timezone and accessibility E2E |
| 21 | Documentation, Developer Experience & Knowledge | EXISTING | P2 | Strong documentation baseline; maintain source-to-doc accuracy |
| 22 | Analytics, Experimentation & Product Learning | UNKNOWN | P2 | Production analytics and experimentation evidence absent |
| 23 | Business Continuity, Cost & Sustainability | PARTIAL | P1 | Need tested restore, continuity objectives and cost envelope |
| 24 | Retirement, Migration & End-of-Life | UNKNOWN | P2 | No complete deprecation/migration/retirement plan inspected |
| 25 | Capability Gap Assessment | PARTIAL | P1 | This register establishes baseline; owners and closure evidence remain |
| 26 | Universal Definition of Done | PARTIAL | P1 | Protocol exists; real user journey acceptance still open |
| 27 | Project Documentation Map | EXISTING | P2 | Docs hierarchy exists |
| 28 | Standards & Reference Frameworks | PARTIAL | P2 | Need applicability mapping; no conformance claim made |
| 29 | Maintenance & Change Control | PARTIAL | P1 | PR/CI controls exist; production change/incident evidence not consolidated |

## Actionable gap backlog

| ID | Domain | Problem | Remediation | Priority | Acceptance criteria | Test strategy |
|---|---|---|---|---|---|---|
| GAP-001 | Data / Continuity | Cloud durable data path not qualified | Stage PostgreSQL + durable volume; inventory legacy stores; migration/backup/restore plan | P0 | Restart and restore preserve all approved records; checksums/counts reconcile | E2E-008/009/016 |
| GAP-002 | Execution | Cloud dispatch and worker lifecycle incomplete | Define and implement one authoritative worker dispatch/lease/recovery path | P0 | Queued jobs execute once; stale leases recover; duplicate effects suppressed | E2E-010/012 |
| GAP-003 | Windows Agent | Agent service transport and enrollment E2E open | Complete service transport, enrollment, heartbeat, revocation and upgrade | P0 | Disposable Agent can enroll, execute authorized local work and revoke safely | E2E-010/018 |
| GAP-004 | Identity | Production cross-surface auth not verified | Staging test identities; verify login, session lifecycle, role checks and tenant isolation | P0 | User A cannot read/write User B data; revoked sessions fail closed | E2E-002/014 |
| GAP-005 | Operations | Production metrics/traces/alerts absent | Select vendor-neutral metrics/trace interfaces and operational alert policy | P0 | Queue/API/provider alerts demonstrably fire with correlation | E2E-015 |
| GAP-006 | Release | Installer/upgrade/rollback not qualified | Build isolated Windows release matrix with signed artifact checks | P0 | Install/upgrade/rollback succeeds without overwriting user data | E2E-001/017/019 |
| GAP-007 | Provider | Live cloud/local provider failover unverified | Use approved test credentials and explicit fallback policy | P1 | Provider health, timeout and fallback are observable and policy-compliant | E2E-005/006/007 |
| GAP-008 | UX | Accessibility and localization audit not run | Browser/device audit of primary flows and locale/timezone behavior | P1 | Critical flows pass defined accessibility and localization criteria | E2E-011/020 |
| GAP-009 | Product | Outcomes and analytics evidence unknown | Define activation/task-success/retention metrics with privacy boundaries | P2 | Metrics definitions and data minimization approved | Product/analytics review |
| GAP-010 | Governance | Compliance applicability unknown | Build jurisdiction/product-specific obligations matrix | P2 | Applicable obligations have owner, control and evidence | Governance audit |

## Closure policy
A gap may close only with: exact code/config reference, exact tested SHA, test result, durable evidence link, reviewer and residual-risk statement. A documentation-only change does not close a runtime gap.

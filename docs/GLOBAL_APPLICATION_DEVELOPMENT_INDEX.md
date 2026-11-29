# Global Application Development Index
## สารบัญมาตรฐานการสร้าง พัฒนา ตรวจสอบ ส่งมอบ และดูแลแอปพลิเคชันระดับสากล

**Document ID:** GADI-001  
**Version:** 1.0.0  
**Status:** Initial baseline / living index  
**Scope:** Web, mobile, desktop, backend/API, cloud, embedded, data, AI-enabled, enterprise and cross-platform applications  
**Language:** English section identifiers with Thai explanations  
**Related protocol:** [Research OS Application Development Protocol](RESEARCH_OS_APPLICATION_DEVELOPMENT_PROTOCOL.md)

---

## 0. วิธีใช้เอกสารนี้

เอกสารนี้เป็น “แผนที่ความสามารถและสารบัญกลาง” สำหรับสำรวจว่าแอปหนึ่ง ๆ ต้องมีองค์ประกอบอะไรบ้าง ตั้งแต่แนวคิดจนถึงการเลิกใช้งาน ไม่ใช่ข้อกำหนดว่าทุกแอปต้องสร้างทุกระบบเหมือนกัน

### 0.1 หลักการประเมิน
กำหนดสถานะของแต่ละหัวข้อเป็นหนึ่งในรายการต่อไปนี้:

- **Required** — จำเป็นต่อผลิตภัณฑ์หรือความเสี่ยงของระบบ
- **Conditional** — ต้องใช้เมื่อมีเงื่อนไขที่เกี่ยวข้อง พร้อมบันทึกเหตุผล
- **Not applicable** — ไม่เกี่ยวข้อง พร้อมเหตุผล
- **Existing** — มีอยู่แล้วและผ่านการตรวจสอบ
- **Gap** — ยังไม่มีหรือยังไม่ผ่านเกณฑ์
- **Blocked** — มีสิ่งกีดขวางที่ต้องแก้ก่อน
- **Unknown** — ยังไม่มีหลักฐานเพียงพอ ห้ามนับว่าเสร็จ

ห้ามถือว่าเอกสารมีอยู่เท่ากับระบบทำงานจริง และห้ามถือว่า CI ผ่านเท่ากับผ่านการทดสอบบนอุปกรณ์จริงหรือ Production

### 0.2 ลำดับการทำงานมาตรฐาน
1. อ่านระบบเดิม เอกสาร สัญญา API โค้ด ทดสอบ และพฤติกรรมจริง
2. ทำแผนที่ความสามารถและระบุช่องว่าง
3. จัดลำดับตามความเสี่ยง ผลกระทบ และ dependency
4. ออกแบบและกำหนดเกณฑ์ยอมรับก่อนแก้ไข
5. พัฒนาเป็นการเปลี่ยนแปลงขนาดเล็ก ตรวจสอบย้อนกลับได้
6. ทดสอบ ตรวจสอบความปลอดภัย และตรวจหลักฐาน
7. ส่งมอบเมื่อ gate ที่จำเป็นผ่านครบ
8. เฝ้าระวัง ดูแล ปรับปรุง และทบทวนวงจรชีวิต

สำหรับงานใน Repository ให้ใช้ลำดับควบคุม:
**READ → ANALYZE → MODIFY → TEST → AUDIT → MERGE → VERIFY → FOLLOW-UP**

วงจรโครงการ:
**DISCOVER → DEFINE → DESIGN → PLAN → IMPLEMENT → VERIFY → RELEASE → OPERATE → IMPROVE**

### 0.3 วิธีอ่านสารบัญ
- ส่วน 1–4: เหตุผล ผลิตภัณฑ์ ผู้ใช้ และประสบการณ์
- ส่วน 5–10: สถาปัตยกรรม โค้ด ข้อมูล API และการเชื่อมต่อ
- ส่วน 11–15: ความปลอดภัย ความเชื่อถือได้ AI และแพลตฟอร์ม
- ส่วน 16–20: คุณภาพ การส่งมอบ การปฏิบัติการ ธรรมาภิบาล และการปรับปรุง
- ส่วน 21–25: เอกสาร หลักฐาน ตัวชี้วัด แผนเติมช่องว่าง และเกณฑ์เสร็จสิ้น

---

## 1. Product Strategy & Opportunity — กลยุทธ์ผลิตภัณฑ์

### 1.1 Problem discovery
- ปัญหาหลักที่ต้องแก้และหลักฐานว่าปัญหานั้นมีอยู่จริง
- กลุ่มผู้ใช้ ผู้มีส่วนได้ส่วนเสีย และผู้ได้รับผลกระทบ
- งานที่ผู้ใช้ต้องการทำ (Jobs to Be Done)
- วิธีแก้ปัจจุบัน คู่แข่ง และทางเลือกที่ไม่ต้องสร้างซอฟต์แวร์
- ข้อจำกัดด้านเวลา งบประมาณ กฎหมาย เทคโนโลยี และทรัพยากร

### 1.2 Product direction
- วิสัยทัศน์ พันธกิจ และคุณค่าหลัก
- Product principles และ design principles
- กลยุทธ์ตลาดและตำแหน่งผลิตภัณฑ์
- ขอบเขต MVP, รุ่นถัดไป และ non-goals
- สมมติฐานที่ต้องพิสูจน์และความเสี่ยงเชิงธุรกิจ

### 1.3 Outcomes and economics
- ผลลัพธ์ที่ผู้ใช้ได้รับ
- Adoption, activation, retention และ task success
- ต้นทุนพัฒนา โครงสร้างพื้นฐาน และการสนับสนุน
- รูปแบบรายได้ ใบอนุญาต ราคา และ unit economics เมื่อเกี่ยวข้อง
- ผลกระทบต่อผู้ใช้ สังคม และสิ่งแวดล้อม

**Deliverables:** Product brief, opportunity assessment, stakeholder map, product roadmap, assumptions and risk register.

## 2. Requirements & Product Management — ข้อกำหนดและการจัดการงาน

### 2.1 Functional requirements
- User stories, use cases และ business workflows
- Roles, permissions และ actor scenarios
- Business rules, calculations และ state transitions
- Import/export, search, filtering และ reporting
- Notifications, scheduling และ automation
- Acceptance criteria ที่ทดสอบได้

### 2.2 Quality attributes / non-functional requirements
- Security, privacy และ safety
- Availability, reliability และ recoverability
- Performance, latency และ throughput
- Scalability และ capacity
- Accessibility และ usability
- Compatibility, portability และ interoperability
- Maintainability, testability และ observability
- Localization, internationalization และ time-zone correctness

### 2.3 Requirements governance
- Requirement IDs และ traceability
- Priority, dependency, owner และ target release
- Change control และ impact analysis
- Scope boundaries และ deferred requirements
- Definition of Ready / Definition of Done

**Deliverables:** Requirements specification, user-story map, acceptance matrix, prioritized backlog, traceability matrix.

## 3. User Research & Human Factors — วิจัยผู้ใช้และปัจจัยมนุษย์

- สัมภาษณ์ สังเกตการณ์ แบบสำรวจ และ usability testing
- Persona ที่อิงข้อมูล ไม่สร้างภาพแทนผู้ใช้โดยไม่มีหลักฐาน
- User journey, service blueprint และ contextual inquiry
- ความสามารถ ข้อจำกัด สภาพแวดล้อม และอุปกรณ์ของผู้ใช้
- Cognitive load, error prevention และ recovery
- ผู้ใช้ใหม่ ผู้ใช้ประจำ ผู้ดูแลระบบ และผู้ใช้ที่มีความต้องการเฉพาะ
- Consent, research ethics และการคุ้มครองข้อมูลผู้เข้าร่วม

**Deliverables:** Research plan, findings, journey maps, usability issues, validated user needs.

## 4. UX, UI & Design System — ประสบการณ์และระบบออกแบบ

### 4.1 Information architecture
- Navigation model, sitemap และ content hierarchy
- Search, discoverability และ contextual navigation
- Naming, terminology และ information scent

### 4.2 Interaction design
- User flows, task flows และ screen transitions
- Forms, validation, confirmation และ undo
- Loading, empty, success, warning, error, offline และ permission states
- Keyboard, pointer, touch, voice และ assistive interaction

### 4.3 Visual and design system
- Tokens: color, typography, spacing, elevation, motion
- Components, variants, states และ composition rules
- Responsive layout และ adaptive behavior
- Charts, tables, data density และ visualization
- Brand consistency และ theming

### 4.4 Accessibility and inclusive design
- WCAG-aligned accessibility criteria ตามระดับที่กำหนด
- Semantic structure, screen reader, focus order และ keyboard support
- Contrast, text scaling, captions และ reduced motion
- Localization, right-to-left layout และ content expansion

**Deliverables:** UX flows, wireframes, prototypes, screen inventory, design tokens, component library, accessibility review.

## 5. System Architecture & Technical Design — สถาปัตยกรรมระบบ

- System context, boundaries, trust zones และ external actors
- Modular monolith, services, event-driven หรือ architecture style ที่เหมาะสม
- Component responsibilities และ dependency direction
- Domain model, bounded contexts และ business invariants
- Synchronous/asynchronous communication
- State management, caching, queues และ scheduling
- Multi-tenancy, isolation และ data ownership
- Architecture Decision Records พร้อมทางเลือกและ trade-offs
- Capacity, failure modes, disaster recovery และ evolution strategy

**Deliverables:** Context/container/component diagrams, sequence diagrams, ADRs, architecture review, dependency map.

## 6. Application Engineering & Code Quality — การพัฒนาและคุณภาพโค้ด

- Language, framework, SDK และ supported-version policy
- Repository structure, modularity และ package boundaries
- Coding standards, formatting, linting และ type safety
- Error handling, validation และ defensive programming
- State management และ lifecycle management
- Concurrency, parallelism และ race-condition prevention
- Resource ownership, disposal และ memory management
- Logging discipline และ sensitive-data redaction
- Refactoring, technical debt และ code review
- Dependency pinning, reproducible builds และ software bill of materials

**Deliverables:** Source code, module contracts, code review records, dependency inventory, technical-debt register.

## 7. Data Architecture & Information Governance — ข้อมูลและการกำกับดูแล

- Data inventory, classification และ ownership
- Relational, document, graph, time-series, object และ file storage
- Schema design, normalization และ integrity constraints
- Transactions, consistency, concurrency และ idempotency
- Data lifecycle: collect, validate, store, use, share, archive, delete
- Data lineage, provenance และ metadata
- Encryption, masking, tokenization และ key management
- Retention, deletion, export และ data-subject requests
- Backup, restore, replication และ disaster recovery
- Migration, rollback, compatibility และ data quality
- Offline data, synchronization และ conflict resolution

**Deliverables:** Data dictionary, ERD/schema, classification matrix, migration plan, retention schedule, backup/restore evidence.

## 8. API, Backend & Service Engineering — API และบริการเบื้องหลัง

- API style and contracts: REST, GraphQL, RPC, events
- OpenAPI/schema, versioning และ compatibility
- Authentication, authorization และ scopes
- Validation, pagination, filtering และ sorting
- Error taxonomy, status codes และ problem details
- Rate limits, quotas, throttling และ abuse protection
- Idempotency keys, retries และ duplicate prevention
- Webhooks, callbacks, event delivery และ replay
- Service discovery, configuration และ secret boundaries
- API lifecycle, deprecation และ consumer compatibility

**Deliverables:** API specification, contract tests, service-level design, versioning/deprecation policy.

## 9. Identity, Authentication & Authorization — ตัวตนและสิทธิ์

- Identity proofing and account lifecycle
- Registration, login, logout, recovery และ account linking
- OAuth 2.0, OpenID Connect, SAML, passkeys และ MFA ตามบริบท
- Session, token, refresh, expiry, revocation และ device trust
- RBAC, ABAC, relationship-based authorization
- Tenant, organization, workspace, project และ personal scope
- Least privilege, deny-by-default และ privilege escalation controls
- Service identities, workload identity และ machine-to-machine auth
- Consent, delegated access และ auditability
- Account deletion, transfer, suspension และ recovery

**Deliverables:** Identity architecture, permission matrix, session policy, access tests, account lifecycle specification.

## 10. Integrations & Interoperability — การเชื่อมต่อระบบ

- External providers, SDKs และ partner systems
- OAuth consent, scopes, redirect URI และ token storage
- Webhooks, queues, event buses และ message contracts
- File formats, import/export และ schema mapping
- Data synchronization, reconciliation และ conflict policy
- Provider abstraction, fallback และ portability
- Timeouts, retries, circuit breakers และ provider outages
- Sandbox/test accounts และ integration contract tests
- Vendor lock-in, exit plan และ portability assessment

**Deliverables:** Integration catalog, provider contracts, data mapping, failure matrix, integration tests.

## 11. Security Engineering — วิศวกรรมความปลอดภัย

- Threat modeling, attack surface และ trust boundaries
- Secure SDLC และ security requirements
- Secure coding และ input/output validation
- Injection, XSS, CSRF, SSRF, path traversal และ deserialization risks
- Secrets management, key rotation และ credential isolation
- Encryption in transit/at rest และ cryptographic lifecycle
- Dependency, container, infrastructure และ supply-chain security
- SAST, DAST, SCA, secret scanning และ penetration testing
- Security logging, incident response และ vulnerability disclosure
- Backup protection, ransomware resilience และ recovery testing
- Security review for third-party SDKs, AI providers และ plugins

**Deliverables:** Threat model, security architecture, vulnerability register, security test evidence, incident response plan.

## 12. Privacy, Legal, Safety & Compliance — ความเป็นส่วนตัว กฎหมาย และความปลอดภัย

- Privacy by design and default
- Data minimization, purpose limitation และ consent
- Data processing roles, processors และ cross-border transfer
- Applicable laws and standards based on users, market and data
- Terms, privacy notice, licenses และ intellectual property
- Consumer protection, accessibility obligations และ age-appropriate design
- Safety risks, misuse scenarios และ human oversight
- Record retention, audit trail และ regulatory evidence
- AI transparency, content provenance และ user disclosure where required

**Deliverables:** Data protection assessment, privacy notice, compliance applicability matrix, safety case, legal review record.

## 13. AI, Machine Learning & Intelligent Features — ระบบ AI

ใช้เมื่อแอปมี AI/ML หรือการตัดสินใจอัตโนมัติ:

- Use-case suitability and non-AI alternatives
- Model/provider selection, routing และ fallback
- Data provenance, consent, quality และ licensing
- Prompt, context, retrieval และ tool boundaries
- Prompt injection, data exfiltration และ unsafe tool-use defenses
- Evaluation datasets, golden tests และ regression tests
- Accuracy, robustness, bias, fairness และ uncertainty
- Human review, appeal, override และ escalation
- Hallucination containment และ output validation
- Model/version tracking, drift และ reproducibility
- Latency, token/cost budgets และ provider outage behavior
- Explainability, transparency และ user controls

**Deliverables:** AI system card, model/provider registry, evaluation report, risk assessment, human oversight plan.

## 14. Platform, Runtime & Device Engineering — แพลตฟอร์มและอุปกรณ์

### 14.1 Web
- Browser support, responsive behavior และ progressive enhancement
- CSP, CORS, cookie/session security และ caching
- SEO/metadata เมื่อเหมาะสม
- CDN, static assets และ web performance

### 14.2 Mobile
- iOS/Android support matrix
- App lifecycle, background execution และ push notifications
- Permissions, secure storage และ deep links
- App signing, store review และ staged rollout
- Real-device, emulator และ OS-upgrade tests

### 14.3 Desktop
- Windows/macOS/Linux support matrix
- Installer, updater, uninstaller และ repair
- Code signing, notarization และ publisher identity
- Filesystem, registry, OS services และ privilege boundaries
- Crash reporting, clean install, upgrade/downgrade และ rollback

### 14.4 Cloud, edge and embedded
- Runtime topology, regions, networking และ isolation
- Containers, orchestration และ infrastructure as code
- Edge/offline execution และ constrained environments
- Hardware interfaces, drivers, firmware และ safety constraints

**Deliverables:** Platform matrix, runtime architecture, packaging specification, device test plan, compatibility policy.

## 15. Reliability, Performance & Resilience — ความทนทานและสมรรถนะ

- SLI, SLO, SLA และ error budgets ตามความเหมาะสม
- Availability, failover และ graceful degradation
- Timeouts, bounded retries, jitter และ circuit breakers
- Queue durability, dead-letter queues และ replay
- Concurrency, locking, race detection และ backpressure
- Offline-first, reconnect และ synchronization recovery
- Performance budgets: startup, latency, memory, CPU, battery, bandwidth
- Load, stress, spike, soak และ capacity testing
- Chaos/fault injection ตามความเสี่ยงและสภาพแวดล้อม
- Disaster recovery: RTO, RPO, backup restore drills
- Data integrity under partial failure

**Deliverables:** Reliability model, SLO dashboard, performance baseline, failure-mode matrix, recovery test report.

## 16. Quality Engineering & Testing — การทดสอบและประกันคุณภาพ

- Static analysis, lint, format และ type checks
- Unit tests และ property-based tests
- Component/widget/UI tests
- Integration tests: database, identity, filesystem, network
- API/schema/contract tests
- End-to-end tests for critical user journeys
- Cross-browser, cross-device และ OS compatibility
- Accessibility, localization และ usability tests
- Security, privacy และ abuse-case tests
- Performance, load, soak และ resilience tests
- Migration, backup/restore และ upgrade tests
- Exploratory, regression และ acceptance testing
- Test data management, isolation, determinism และ cleanup
- Flaky-test detection และ test-suite health

**Deliverables:** Test strategy, test matrix, automation suite, test reports, defect triage and release-blocker list.

## 17. DevOps, CI/CD & Software Supply Chain — สายงานสร้างและส่งมอบ

- Source control, branching และ code review policy
- CI validation, required checks และ protected branches
- Reproducible builds และ pinned toolchains
- Artifact repository, versioning และ immutable artifacts
- SBOM, provenance, attestations และ dependency verification
- Secret-free build logs และ secure CI permissions
- Environment promotion: development → test → staging → production
- Infrastructure as code และ configuration drift checks
- Deployment strategies: rolling, blue/green, canary
- Feature flags, kill switches และ rollback
- Release approval, change records และ release notes

**Deliverables:** CI/CD workflows, build manifest, SBOM, provenance, deployment plan, rollback plan.

## 18. Observability, Support & Operations — การเฝ้าระวังและปฏิบัติการ

- Health vs readiness vs liveness semantics
- Structured logs, metrics, traces และ correlation IDs
- Dashboards, alerts, thresholds และ alert ownership
- Error budgets, incident severity และ escalation
- Runbooks, on-call, support workflows และ service ownership
- Incident response, postmortem และ corrective actions
- Capacity, cost, quota และ resource monitoring
- Backup verification, restore drills และ disaster recovery
- Maintenance windows, patching และ dependency updates
- Customer support, status communication และ known issues

**Deliverables:** Observability plan, dashboards, alert catalog, operations runbooks, incident records, support model.

## 19. Governance, Risk & Human Control — ธรรมาภิบาลและการควบคุมโดยมนุษย์

- Decision ownership, RACI และ approval authority
- Risk register, impact assessment และ risk acceptance
- Policy as code และ enforcement points
- Audit trail, evidence integrity และ provenance
- Separation of duties และ privileged-access review
- Human approval for destructive, financial, external or production-changing actions
- Change management, exception handling และ expiry of exceptions
- Vendor, open-source and license governance
- Data residency, tenant isolation และ access reviews
- Decommissioning and end-of-life governance

**Deliverables:** Governance model, RACI, risk register, approval matrix, audit policy, exception register.

## 20. Localization, Globalization & Regional Readiness — ความพร้อมระดับโลก

- Translation workflow, locale fallback และ terminology glossary
- Unicode, font coverage และ text shaping
- Date/time, calendar, time zone และ daylight-saving rules
- Number, decimal, currency, unit และ address formats
- Right-to-left and bidirectional text
- Regional privacy, consumer, tax and accessibility requirements
- Regional hosting, data residency และ cross-border transfer
- Local payment methods, identity methods และ support hours
- Cultural adaptation without stereotyping
- Language quality assurance and pseudo-localization

**Deliverables:** Locale matrix, translation glossary, regional compliance matrix, localization test evidence.

## 21. Documentation, Developer Experience & Knowledge — เอกสารและความรู้

- Product overview and user guide
- Installation, onboarding and troubleshooting guide
- Architecture, module boundaries and ADRs
- API, schema, event and integration documentation
- Developer setup, local environment and contribution guide
- Test strategy, test data and reproducible commands
- Deployment, release, rollback and operations runbooks
- Security, privacy and incident response procedures
- Changelog, migration guide and deprecation notices
- Documentation ownership, versioning and freshness checks

**Deliverables:** Documentation index, user/developer guides, API docs, runbooks, changelog.

## 22. Analytics, Experimentation & Product Learning — การวัดผลและเรียนรู้

- Product metrics and north-star outcome
- Event taxonomy, consent and data minimization
- Funnel, retention, cohort and task-success analysis
- A/B testing and experiment guardrails
- Instrumentation quality and event validation
- Qualitative feedback and support-ticket themes
- Experiment ethics and statistical validity
- Cost, reliability and user-experience guardrails
- Decision logs and evidence-based prioritization

**Deliverables:** Metric dictionary, instrumentation plan, experiment plan, product review, decision log.

## 23. Business Continuity, Cost & Sustainability — ความต่อเนื่อง ต้นทุน และความยั่งยืน

- Total cost of ownership and cloud cost allocation
- Cost budgets, quotas, alerts and anomaly detection
- Capacity planning and demand forecasts
- Vendor exit strategy and service portability
- Business continuity and disaster recovery
- Operational resilience and key-person risk
- Energy/resource efficiency where measurable
- Long-term support, maintenance funding and lifecycle planning

**Deliverables:** Cost model, capacity plan, continuity plan, vendor exit plan, sustainability considerations.

## 24. Retirement, Migration & End-of-Life — การย้ายและเลิกใช้งาน

- End-of-life criteria and communication timeline
- User/data export and portability
- Data retention, deletion and legal hold
- Credential/token revocation and integration shutdown
- API/version deprecation and consumer migration
- Infrastructure teardown and cost closure
- Evidence retention and audit closure
- Replacement, archival and rollback window
- Final ownership transfer and lessons learned

**Deliverables:** Decommission plan, migration guide, data disposition evidence, closure report.

## 25. Capability Gap Assessment — วิธีค้นหาส่วนที่ขาดและเติมให้ครบ

### 25.1 Gap discovery procedure
1. Inventory all existing screens, routes, modules, APIs, services, data stores, integrations, workflows and deployment targets.
2. Map every existing capability to sections 1–24.
3. Inspect source code, tests, CI, configuration, runtime behavior and operational evidence.
4. Assign status: Existing, Gap, Blocked, Unknown, Conditional or Not applicable.
5. For each Gap/Unknown, record user impact, security impact, likelihood, severity and dependencies.
6. Identify the smallest safe change that closes the gap without duplicating existing capabilities.
7. Define acceptance criteria and evidence before implementation.
8. Implement in dependency order, test, audit and verify against the exact candidate version.
9. Reassess neighboring capabilities to detect regressions.
10. Update this index and the project's own documentation.

### 25.2 Prioritization
Use a risk-first order, not simply the order of headings:

- **P0 — Critical:** data loss, unauthorized access, credential exposure, unsafe/destructive action, unrecoverable production failure.
- **P1 — High:** core user journey broken, missing required identity/data boundary, no reliable backup/recovery, release integrity failure.
- **P2 — Medium:** degraded usability, accessibility, performance, compatibility, observability or maintainability.
- **P3 — Improvement:** optimization, convenience, additional platforms, non-critical automation or polish.

Do not use a numeric score to hide a critical security or safety blocker. Critical blockers override aggregate scores.

### 25.3 Gap register template
| Field | Required content |
|---|---|
| Gap ID | Stable identifier |
| Capability | Section and subsection |
| Current state | Evidence-based description |
| Status | Gap / Unknown / Blocked / Existing |
| User impact | Who is affected and how |
| Risk | Security, privacy, safety, reliability, business |
| Priority | P0–P3 with rationale |
| Dependency | Prerequisite work |
| Proposed change | Smallest safe implementation |
| Acceptance criteria | Observable and testable |
| Verification | Test type, command, environment |
| Evidence | CI run, report, artifact or runtime proof |
| Owner | Responsible role |
| Disposition | Open / In progress / Verified / Accepted risk |

### 25.4 Implementation safeguards
- Do not build a feature merely because it appears in this index.
- Do not create duplicate services, identity systems, databases or design systems without an architecture decision.
- Preserve existing user data and compatible workflows.
- Do not replace a working provider or runtime without migration and rollback plans.
- Do not store secrets in source code, client bundles, screenshots or logs.
- Do not treat a mock, stub, demo record or health endpoint as production readiness.
- Do not merge while required checks are failing, pending or missing.
- Record skipped and blocked tests explicitly.
- Require explicit authorization for paid services, production changes, destructive operations and external publication.

## 26. Universal Definition of Done — เกณฑ์เสร็จสมบูรณ์

A feature, application or release is complete only when all applicable conditions are evidenced:

- [ ] Problem, target users, scope and non-goals are defined.
- [ ] Functional and non-functional requirements are testable.
- [ ] User journeys and failure states are designed.
- [ ] Architecture, trust boundaries and data ownership are documented.
- [ ] Identity and authorization are enforced at protected boundaries.
- [ ] Privacy, security and safety risks are assessed and treated.
- [ ] Data lifecycle, backup, restore and migration are addressed.
- [ ] API and integration contracts are versioned and tested.
- [ ] Accessibility, localization and platform compatibility are checked.
- [ ] Implementation is reviewed and maintainable.
- [ ] Required automated and manual tests pass.
- [ ] No unresolved release-blocking defects remain.
- [ ] Artifact, source SHA, version and provenance are traceable.
- [ ] Deployment, rollback and support ownership are ready.
- [ ] Observability and incident response are operational.
- [ ] Documentation, known limitations and follow-up work are current.
- [ ] Release status is verified from the authoritative system.

## 27. Recommended Project Documentation Map

Use existing files where available. Do not duplicate an existing source of truth.

| Document | Purpose |
|---|---|
| README.md | Project overview, quick start and primary links |
| docs/PRODUCT_BRIEF.md | Problem, users, value, scope and outcomes |
| docs/REQUIREMENTS.md | Functional/non-functional requirements |
| docs/USER_FLOWS.md | Journeys, navigation and screen states |
| docs/ARCHITECTURE.md | System context, components and decisions |
| docs/SECURITY_THREAT_MODEL.md | Threats, trust boundaries and controls |
| docs/DATA_GOVERNANCE.md | Data model, lifecycle, retention and recovery |
| docs/API_CONTRACTS.md | API schemas, versions and compatibility |
| docs/TEST_STRATEGY.md | Test layers, coverage and evidence |
| docs/RELEASE_RUNBOOK.md | Build, release, rollout and rollback |
| docs/OPERATIONS_RUNBOOK.md | Health, alerts, incidents and support |
| docs/GAP_REGISTER.md | Missing capabilities and remediation plan |
| docs/CHANGELOG.md | User-visible and technical changes |

## 28. Standards and Reference Frameworks

Select the applicable editions and legal requirements during project discovery; this list is a starting point, not a claim of certification:

- ISO/IEC/IEEE 12207 — software life-cycle processes
- ISO/IEC 25010 — product quality model
- ISO/IEC 27001 and 27002 — information security management and controls
- ISO/IEC 27701 — privacy information management
- ISO 22301 — business continuity
- ISO/IEC 42001 — AI management systems
- NIST Cybersecurity Framework and Secure Software Development Framework
- OWASP ASVS, MASVS, API Security Top 10 and Web Security Testing Guide
- WCAG — web accessibility
- OpenAPI — API description
- SLSA and SPDX/CycloneDX — software supply-chain provenance and SBOM
- Applicable regional privacy, consumer, accessibility, safety and sector-specific laws

Do not claim compliance or certification solely because a project references a standard. Compliance requires scope, controls, implementation and independent or otherwise appropriate evidence.

## 29. Maintenance and Change Control

- Document owner maintains this index and its revision history.
- Review when architecture, law, platform requirements or threat landscape changes.
- Every new capability must define its owner, applicability and verification evidence.
- Changes to lifecycle gates or security baselines require review and rationale.
- Project-specific exceptions must record scope, approver, compensating controls and expiry.
- Keep this global index technology-neutral; place implementation-specific instructions in the relevant project protocol.

### Revision history

| Version | Change |
|---|---|
| 1.0.0 | Initial global application capability index, lifecycle map, gap-assessment method and universal completion criteria |

---

**Governing note:** This index is a discovery and completeness framework. The project-specific protocol, architecture, applicable law, security policy and authorized decision-makers remain authoritative for implementation and release decisions.

# Research OS Governance Lifecycle Register

- Register ID: `research-os-governance-lifecycle-register-v1`
- Version: `1`
- Status: `ACTIVE`
- Reviewed at: `2026-12-28`
- Next review due: `2027-03-31`
- Review cycle: `QUARTERLY`

Source-grounded governance/design register for Research OS. Operational measurements, legal applicability determinations and completed drills are marked UNKNOWN, DESIGN_ONLY or NOT_RUN where repository evidence does not exist. This register creates no approval, execution or release authority and makes no legal or certification claim.

## Authority

- Mode: `DESCRIPTIVE_VALIDATING`
- Release authority: `FINAL_GATE`
- May execute/authorize/approve/merge/release: `False` / `False` / `False` / `False` / `False`
- Legal or certification claim: `False`

Source references:
- `docs/GLOBAL_CAPABILITY_GAP_REGISTER.md`
- `docs/E2E_STORAGE_INVENTORY.md`
- `docs/FINAL_DATA_DURABILITY_REPORT.md`
- `docs/DELETE_RETIRE_CANDIDATES.md`
- `docs/V1_V2_COMPATIBILITY_MAP.md`
- `v3/DATA_OWNERSHIP.md`
- `docs/RESEARCH_OS_CONSTITUTION.md`
- `docs/ENGINEERING_CONSTITUTION.md`
- `docs/RESEARCH_OS_CONTINUITY_INSTITUTIONAL_MEMORY_ARCHITECTURE.md`
- `current/RESEARCH_OS_PLATFORM_CHANGE_IMPACT_CONTRACT.json`

## Domain Ownership, Risk and Controls

| Domain | Status | Risk | Accountable owner | Control | Evidence status | Review date | Evidence |
|---|---|---|---|---|---|---|---|
| 1. Product Strategy & Opportunity | UNKNOWN | MEDIUM | Product Owner | Quarterly outcome review; every product outcome must name a metric and evidence status; no validated opportunity claim is made without user evidence. | UNKNOWN | 2027-03-31 | `docs/GLOBAL_CAPABILITY_GAP_REGISTER.md` |
| 3. User Research & Human Factors | UNKNOWN | MEDIUM | Product Owner | Research is unknown until a privacy-reviewed study exists; no participant identifiers, recordings or personal data may be stored in this repository. | UNKNOWN | 2027-03-31 | `docs/GLOBAL_CAPABILITY_GAP_REGISTER.md` |
| 12. Privacy, Legal, Safety & Compliance | UNKNOWN | HIGH | Security & Privacy Owner | Privacy-by-design collection gate, data classification/retention matrix, jurisdiction applicability register and prohibited analytics fields; legal review is not provided. | DESIGN_ONLY | 2027-03-31 | `docs/GLOBAL_CAPABILITY_GAP_REGISTER.md`, `docs/E2E_STORAGE_INVENTORY.md`, `docs/FINAL_SECURITY_AUDIT.md` |
| 22. Analytics, Experimentation & Product Learning | UNKNOWN | MEDIUM | Product Owner | Minimized event allowlist, aggregation threshold, explicit raw prompt/output prohibition and experiments not authorized without owner approval and privacy review. | DESIGN_ONLY | 2027-03-31 | `docs/GLOBAL_CAPABILITY_GAP_REGISTER.md` |
| 23. Business Continuity, Cost & Sustainability | PARTIAL | HIGH | Operations Owner | Backup/restore primitives and continuity register exist; measured RPO/RTO, cost envelope and incident exercise remain UNKNOWN or NOT_RUN until real drills produce evidence. | PARTIAL | 2027-03-31 | `docs/FINAL_DATA_DURABILITY_REPORT.md`, `docs/E2E_STORAGE_INVENTORY.md` |
| 24. Retirement, Migration & End-of-Life | PARTIAL | MEDIUM | Engineering Owner | Versioned retirement procedure requires owner approval, export before deletion, preserved user data and rollback evidence; no approved deletions exist today. | DESIGN_ONLY | 2027-03-31 | `docs/DELETE_RETIRE_CANDIDATES.md`, `docs/V1_V2_COMPATIBILITY_MAP.md`, `v3/DATA_OWNERSHIP.md` |
| 28. Standards & Reference Frameworks | PARTIAL | LOW | Security & Privacy Owner | Applicability mapping with explicit non-applicability rationale and no certification claim; re-evaluate on scope or deployment change. | DESIGN_ONLY | 2027-03-31 | `docs/GLOBAL_CAPABILITY_GAP_REGISTER.md`, `docs/ENGINEERING_CONSTITUTION.md` |
| 29. Maintenance & Change Control | PARTIAL | MEDIUM | Engineering Owner | Change-impact contract and incident/change rules govern production-affecting work; release remains with FINAL_GATE and no production incident evidence is claimed. | PARTIAL | 2027-03-31 | `current/RESEARCH_OS_PLATFORM_CHANGE_IMPACT_CONTRACT.json`, `docs/ENGINEERING_CONSTITUTION.md` |

## Product Outcomes and User Research

- Outcome validation status: `UNKNOWN`
- Accountable owner: Product Owner

| Outcome | Statement | Metric IDs | Evidence status | Evidence |
|---|---|---|---|---|
| OUT-001 | Owner can open a local workspace and complete an evidence-backed research task. | activation, task_success | UNKNOWN | None recorded |
| OUT-002 | Owner can return to a saved workspace and continue work across sessions. | retention | UNKNOWN | None recorded |
| OUT-003 | Owner can verify a task result and its provenance without exposing raw prompts or secrets to analytics. | task_success, activation | UNKNOWN | None recorded |

- User research status: `UNKNOWN`
- Accountable owner: Product Owner
- Privacy rule: No participant identifiers, recordings, consent records or personal data are stored in this repository. Any study requires separate privacy review, purpose limitation and a minimization plan before collection.

## Privacy-by-Design and Data Classification / Retention Matrix

- Status: `DESIGN_ONLY`
- Default collection: `DENY`
- Collection rule: Collect only data with a documented purpose, accountable owner and retention rule. Do not collect personal or sensitive content beyond that purpose. Secrets, raw credentials, prompts and outputs are excluded from analytics and generic unencrypted backups.

| Store | Owner | Classification | Purpose | Retention | Encryption at rest | Generic backup | Export | Deletion | Evidence status | Source refs |
|---|---|---|---|---|---|---|---|---|---|---|
| `sessions_revocation` | Identity Owner | RESTRICTED | Session revocation markers and signing-secret separation; no plaintext session token is stored. | UNDEFINED: No marker expiry or compaction policy is defined in the inspected store. | Filesystem/volume protection required; signing secret is kept separate and excluded from generic backup. | EXCLUDED | Owner export review required; revocation metadata is not user content. | Approved owner administrative deletion after revocation; no automated deletion tool is qualified. | PARTIAL | `tools/research_os_api/auth_session.py` |
| `oauth_state_tokens` | Security & Privacy Owner | RESTRICTED | OAuth broker state, access/refresh tokens and client-secret dependent flow. | UNDEFINED: OAuth state is checked for 10-minute expiry; persisted token lifecycle and cleanup require separate review. | REQUIRED: separate approved encryption and key-management policy before any backup or hosted persistence. | EXCLUDED | Blocked without explicit owner approval and encryption/key-management plan; never exported in generic backup. | Revoke and delete through the OAuth broker under an approved owner procedure; automatic cleanup is not established. | PARTIAL | `tools/research_os_api/google_oauth.py` |
| `conversations` | Data Owner | CONFIDENTIAL | User-scoped conversations and session history. | UNDEFINED: No general TTL or compaction is established in the inspected store. | Deployment-volume dependent; the JSON store itself does not encrypt data. | UNKNOWN | User-scoped read/export requires an approved owner export procedure; no live export is claimed here. | Owner-scoped deletion requires an approved procedure; generic filesystem deletion is not a qualified user-deletion path. | PARTIAL | `tools/research_os_api/conversation_store.py` |
| `workspaces_files` | Data Owner | CONFIDENTIAL | Owner workspace files and per-user profile artifacts under the local filesystem authority. | UNDEFINED: No enforced TTL is defined in the inspected storage layout. | Local/volume dependent; local-only filesystem authority remains with the owner host. | UNKNOWN | Owner-approved per-user path export; preserve source and verify checksums. | Owner-scoped deletion on the host under an approved procedure; secure erasure is not yet qualified. | PARTIAL | `v3/research_os_v3/storage.py` |
| `checkpoints_jobs_leases_outbox` | Engineering Owner | INTERNAL | Job payloads, leases, outbox, checkpoints, callbacks and orchestration state. | UNDEFINED: No general TTL or compaction contract is established in the inspected queue and orchestration stores. | Deployment-volume dependent for SQLite/PostgreSQL storage. | UNKNOWN | Operational export requires an approved operator procedure and owner scope review. | Lease/outbox pruning and job deletion require an approved operator procedure. | PARTIAL | `tools/research_os_api/cloud_local_store.py`, `v3/research_os_v3/queue.py` |
| `friend_memory_evidence_learning_approvals_traces` | Owner Friend Data Owner | LOCAL_ONLY | Owner-specific Friend memory, evidence, learning, approvals and agent traces; never included in automatic generic backup or migration. | UNDEFINED: Owner-specific retention is not defined and requires explicit owner decision before any migration or deletion. | REQUIRED: separate owner-approved encryption and key-ownership policy before backup or migration. | EXCLUDED | Owner-approved Friend export only; never automatic generic backup or migration. | Owner-approved deletion and retirement plan; export and user-data preservation are required before deletion. | PARTIAL | `owner_special/research_os_friend`, `docs/E2E_STORAGE_INVENTORY.md` |
| `api_keys` | Security & Privacy Owner | RESTRICTED | Digest/fingerprint-only API key records; raw key material is returned once and never stored. | UNDEFINED: Expiry and revocation are enforced by lifecycle; physical record pruning is not established. | Digest-only records; filesystem/volume protection required; raw key material is never logged. | EXCLUDED | Secret-derived records are excluded from generic export; approved metadata review only. | Revoke, then delete the record under an approved owner procedure; raw keys cannot be recovered. | PARTIAL | `tools/research_os_api/api_key_store.py` |
| `control_center_audit` | Operations Owner | CONFIDENTIAL | User-scoped control center audit snapshots. | DEFINED: Bounded to 100 snapshots per user; no time-based TTL is defined. | JSON at rest on the deployment volume; atomic replacement and fsync are used by the store. | UNKNOWN | Owner-scoped audit snapshot export requires approval. | Bounded overwrite or owner support procedure; automated deletion is not qualified. | PARTIAL | `tools/research_os_api/control_center_audit_store.py` |
| `generated_artifacts_evidence` | Engineering Owner | INTERNAL | Generated artifacts and provenance/evidence records with checksum linkage. | UNDEFINED: Retention requires owner approval and alignment with the provenance evidence ledger. | Depends on the approved artifact store; checksums detect corruption but do not encrypt. | UNKNOWN | Export through an approved provenance/evidence procedure with checksums. | Retention and deletion require an approved owner decision; immutable evidence is preserved where required. | PARTIAL | `docs/E2E_STORAGE_INVENTORY.md`, `docs/PROVENANCE_EVIDENCE_LEDGER.md` |
| `analytics_events` | Product Owner | INTERNAL | Proposed minimized activation, task-success and retention metrics; not currently collected. | UNDEFINED: Not collected; retention must be minimized and approved before any collection is enabled. | Not applicable until approved; any future store requires encryption and aggregation. | UNKNOWN | Aggregated metrics export only after privacy review and approval. | No collection before approval; future deletion requires an approved event TTL. | DESIGN_ONLY | `docs/GLOBAL_CAPABILITY_GAP_REGISTER.md` |

## Jurisdiction and Legal Obligations

This is an applicability register only. It is not legal advice and makes no certification claim. Legal applicability remains `NOT_PROVIDED` until the accountable owner records a reviewed decision.

| ID | Jurisdiction | Obligations | Applicability | Owner | Controls | Legal review | Certification claim | Evidence |
|---|---|---|---|---|---|---|---|---|
| JUR-EU-GDPR | EU/EEA (GDPR) | Lawful basis, transparency, data-subject rights, processor terms, breach notification and transfer safeguards. | UNKNOWN | Security & Privacy Owner | Data classification/retention matrix, export and deletion procedures, incident change rules and prohibited analytics fields. | NOT_PROVIDED | NONE | `docs/E2E_STORAGE_INVENTORY.md`, `docs/RESEARCH_OS_CONSTITUTION.md`, `docs/GLOBAL_CAPABILITY_GAP_REGISTER.md` |
| JUR-TH-PDPA | Thailand (PDPA) | Lawful basis, data-subject rights, security safeguards, breach notification and cross-border transfer rules. | UNKNOWN | Security & Privacy Owner | Privacy-by-design collection gate, data classification/retention matrix, export/deletion procedures and incident exercise register. | NOT_PROVIDED | NONE | `docs/E2E_STORAGE_INVENTORY.md`, `docs/GLOBAL_CAPABILITY_GAP_REGISTER.md` |
| JUR-US-STATE-PRIVACY | United States state privacy laws (for example CCPA/CPRA and similar) | Notice, access, deletion, opt-out and processor/transfer obligations where applicable. | UNKNOWN | Security & Privacy Owner | Owner-scoped export/deletion procedures, minimized analytics allowlist and data classification/retention matrix. | NOT_PROVIDED | NONE | `docs/E2E_STORAGE_INVENTORY.md`, `docs/RESEARCH_OS_CONSTITUTION.md` |
| JUR-CROSS-BORDER | Cross-border transfer and data residency constraints | Identify hosting regions, transfer mechanisms, subprocessors and owner-approved storage locations before hosted activation. | UNKNOWN | Security & Privacy Owner | Local-only filesystem authority, explicit owner approval for hosted persistence, no Render/Render configuration changes without approval. | NOT_PROVIDED | NONE | `docs/E2E_STORAGE_INVENTORY.md`, `docs/FINAL_DATA_DURABILITY_REPORT.md` |

## Analytics and Experimentation Boundaries

- Status: `DESIGN_ONLY`
- Allowed event fields: `event_name`, `coarse_day_utc`, `tenant_hash`, `outcome`, `agent_id`
- Prohibited fields: `raw_prompt`, `raw_output`, `secrets`, `personal_data`, `email`, `ip_address`, `precise_location`, `file_contents`, `session_token`
- Raw prompt or output allowed: `False`
- Aggregation threshold: `5`
- No re-identification: `True`

| Metric | Definition | Purpose | Owner | Allowed fields | Evidence status |
|---|---|---|---|---|---|
| `activation` | Count of owners who create a first workspace or task on a UTC day, reported only as an aggregate above the threshold. | Measure first useful product value with minimized event fields. | Product Owner | `event_name`, `coarse_day_utc`, `tenant_hash`, `outcome` | DESIGN_ONLY |
| `task_success` | Aggregate count of task outcomes by coarse UTC day and bounded outcome category, without prompts, outputs or file content. | Measure whether owners complete research tasks without collecting content. | Product Owner | `event_name`, `coarse_day_utc`, `tenant_hash`, `outcome`, `agent_id` | DESIGN_ONLY |
| `retention` | Aggregate count of tenant hashes active on a later coarse UTC day, grouped above the minimum cohort threshold. | Measure repeat use without identifying individuals or storing personal data. | Product Owner | `event_name`, `coarse_day_utc`, `tenant_hash` | DESIGN_ONLY |

- Experiment status: `NOT_AUTHORIZED`
- Experiment owner: Product Owner
- Rule: No live experiment may collect raw prompts, raw outputs, secrets or personal data.
- Rule: Any experiment requires explicit owner approval, a privacy review and a documented purpose and retention limit.
- Rule: Experiments use aggregate, minimized metrics and must preserve no-reidentification and opt-out behavior.

## Continuity, Cost, Ownership, Support and Incident Exercise

- RPO status: `UNKNOWN`; RTO status: `UNKNOWN`; measured: `False`
- Measurement rule: Record measured RPO/RTO only after a real backup and restore drill on approved disposable staging infrastructure with artifacts and timestamps.
- Cost envelope status: `UNKNOWN`; measured: `False`; currency: `None`; monthly ceiling: `None`
- Cost owner: Operations Owner. No cost envelope is measured or approved. Provisioning hosted resources requires separate owner approval.
- Business continuity: owner Operations Owner; status `UNKNOWN`; review date `2027-03-31`
- Ownership and support: owner Operations Owner; status `DESIGN_ONLY`; review date `2027-03-31`
- Incident exercise: status `NOT_RUN`; owner Operations Owner; last exercise `None`; next due `2027-03-31`
- Incident runbooks: `docs/RESEARCH_OS_CONTINUITY_INSTITUTIONAL_MEMORY_ARCHITECTURE.md`

## Migration, Deprecation, Export, Deletion, Retirement and End-of-Life

- Status: `DESIGN_ONLY`
- Preserve user data: `True`
- Export before delete: `True`
- Approved deletions: `0`
- Secure decommissioning: Export owner data and evidence with checksums before deletion and confirm owner receipt.
- Secure decommissioning: Revoke credentials and tokens, rotate or destroy keys per the approved key-ownership policy.
- Secure decommissioning: Preserve required audit and provenance evidence for the approved retention period.
- Secure decommissioning: Decommission storage, network endpoints and schedules only after owner sign-off and rollback window closure.

| Phase | Owner | Status | Steps | Rollback | Evidence status | Review date | Evidence |
|---|---|---|---|---|---|---|---|
| `migration` | Engineering Owner | DESIGN_ONLY | Inventory source records, owner scope, store path and classification.; Map deterministic source identity and conflict handling in a dry run.; Preserve source read-only, verify payload checksums and record per-record checkpoints.; Require approved backup/restore evidence before enabling any live migration. | Keep the original source unchanged and do not enable migration until dry-run and restore evidence exist; discard replayed records by idempotency key on abort. | DESIGN_ONLY | 2027-03-31 | `docs/E2E_STORAGE_INVENTORY.md`, `docs/FINAL_DATA_DURABILITY_REPORT.md` |
| `deprecation` | Engineering Owner | DESIGN_ONLY | Record a versioned decision with owner, replacement, affected contracts and migration window.; Freeze the old path and publish compatibility and rollback conditions.; Verify replacement evidence and owner approval before disabling the old path. | Retain the old path, contract and versioned decision until replacement acceptance evidence exists; restore the previous version on regression. | DESIGN_ONLY | 2027-03-31 | `docs/V1_V2_COMPATIBILITY_MAP.md`, `docs/DELETE_RETIRE_CANDIDATES.md` |
| `data_export` | Data Owner | DESIGN_ONLY | Scope export to the verified owner and include user data, artifacts and required evidence.; Generate checksums and a manifest; exclude secrets unless separately approved and encrypted.; Confirm export receipt before any deletion or retirement step. | Export is read-only; if export fails, retain the source and stop the retirement workflow before deletion. | DESIGN_ONLY | 2027-03-31 | `docs/E2E_STORAGE_INVENTORY.md` |
| `deletion` | Operations Owner | DESIGN_ONLY | Confirm approved owner request, export receipt, retention policy and backup coverage.; Delete the approved scope only; record audit evidence and preserve required legal/evidence holds.; Use secure deletion or verified cryptographic erasure where supported. | No deletion without validated export and backup; restore from the approved backup if accidental deletion is detected and record the incident. | DESIGN_ONLY | 2027-03-31 | `docs/DELETE_RETIRE_CANDIDATES.md` |
| `retirement` | Engineering Owner | DESIGN_ONLY | Disable new writes and dispatch, revoke credentials and preserve the final export.; Archive the versioned decision and evidence with owner and review date.; Remove runtime paths only after the approved rollback window closes. | Keep a restorable backup and versioned decision; re-enable the previous path if a rollback condition is observed before final removal. | DESIGN_ONLY | 2027-03-31 | `docs/DELETE_RETIRE_CANDIDATES.md`, `docs/V1_V2_COMPATIBILITY_MAP.md` |
| `end_of_life` | Operations Owner | DESIGN_ONLY | Complete final deletion or retention hold for the approved data scope.; Destroy or retire keys, revoke remaining credentials and decommission storage/network endpoints.; Record owner sign-off, audit evidence and any retained legal-hold exception. | End-of-life is irreversible after the retention window; preserve required audit evidence and execute only after owner sign-off. | DESIGN_ONLY | 2027-03-31 | `docs/DELETE_RETIRE_CANDIDATES.md` |

## Standards and Reference Frameworks Mapping

No conformance or certification claim is made. `NOT_APPLICABLE` entries include an explicit rationale.

| ID | Standard | Applicability | Owner | Rationale | Controls | Evidence | Conformance claim | Non-applicability rationale |
|---|---|---|---|---|---|---|---|---|
| STD-ISO27001 | ISO/IEC 27001:2022 | PARTIAL | Security & Privacy Owner | Governance controls and evidence registers exist; no independent certification audit evidence exists and no certification is claimed. | Change-impact control, risk register, incident rules, access/session controls and evidence lineage. | `docs/GLOBAL_CAPABILITY_GAP_REGISTER.md`, `current/RESEARCH_OS_PLATFORM_CHANGE_IMPACT_CONTRACT.json` | NONE | N/A |
| STD-ISO27701 | ISO/IEC 27701:2019 | UNKNOWN | Security & Privacy Owner | Privacy management applicability and scope require owner/legal decision; this register records controls only. | Privacy-by-design gate, data classification/retention matrix, export/deletion procedures and analytics minimization. | `docs/E2E_STORAGE_INVENTORY.md`, `docs/GLOBAL_CAPABILITY_GAP_REGISTER.md` | NONE | N/A |
| STD-NIST-PF | NIST Privacy Framework 1.0 | PARTIAL | Security & Privacy Owner | Minimization and data-protection controls map to parts of the framework; no assessment or certification is claimed. | Data inventory, collection deny-by-default, analytics allowlist and incident exercise register. | `docs/E2E_STORAGE_INVENTORY.md`, `docs/GLOBAL_CAPABILITY_GAP_REGISTER.md` | NONE | N/A |
| STD-OWASP-ASVS | OWASP ASVS 4.0.3 | PARTIAL | Security & Privacy Owner | Authentication, session and secret-handling controls are represented in source and tests; no full assessment is claimed. | Session revocation, API-key digest storage, OAuth state expiry and secret redaction controls. | `docs/FINAL_SECURITY_AUDIT.md`, `docs/GLOBAL_CAPABILITY_GAP_REGISTER.md` | NONE | N/A |
| STD-SLSA | SLSA v1.0 | PARTIAL | Engineering Owner | Provenance and artifact controls exist in part; reproducible build and independent attestation evidence remain incomplete. | Provenance evidence ledger, artifact checksums and release authority separation. | `docs/FINAL_DATA_DURABILITY_REPORT.md`, `docs/GLOBAL_CAPABILITY_GAP_REGISTER.md` | NONE | N/A |
| STD-PCI-DSS | PCI DSS v4.0 | NOT_APPLICABLE | Security & Privacy Owner | Research OS does not process, store or transmit payment card data in the inspected scope. | No cardholder-data path; secret handling and prohibited analytics fields remain enforced. | `docs/GLOBAL_CAPABILITY_GAP_REGISTER.md`, `docs/FINAL_SECURITY_AUDIT.md` | NONE | No cardholder data environment exists in the repository or deployment contract; re-evaluate if payments are added. |
| STD-HIPAA | HIPAA Security and Privacy Rules | NOT_APPLICABLE | Security & Privacy Owner | No protected health information workflow exists in the inspected scope. | Data classification and prohibited analytics fields; no PHI-specific workflow is implemented. | `docs/GLOBAL_CAPABILITY_GAP_REGISTER.md` | NONE | No PHI collection or covered-entity relationship exists in the inspected product scope; re-evaluate if health data is added. |
| STD-EU-AI-ACT | EU AI Act | UNKNOWN | Security & Privacy Owner | Product role, risk class and jurisdiction applicability require owner/legal determination; no compliance claim is made. | Human approval boundaries, evidence lineage and provider policy controls are recorded but not assessed here. | `docs/RESEARCH_OS_CONSTITUTION.md`, `docs/GLOBAL_CAPABILITY_GAP_REGISTER.md` | NONE | N/A |

## Maintenance and Change Control

- Accountable owner: Engineering Owner
- Review date: `2027-03-31`
- Change control reference: `current/RESEARCH_OS_PLATFORM_CHANGE_IMPACT_CONTRACT.json`
- Rule: Production-affecting changes require exact-SHA evidence, owner approval where required and FINAL_GATE release authority.
- Rule: Security or data incidents follow fail-closed handling, preserve audit evidence and record an incident note with owner and follow-up actions.
- Rule: Emergency changes are documented after stabilization and cannot bypass required evidence or approval boundaries.
- Rule: Changes to analytics, data collection, retention or retirement require a register update and privacy review.
- Evidence: `docs/ENGINEERING_CONSTITUTION.md`, `docs/RESEARCH_OS_CONSTITUTION.md`, `docs/RESEARCH_OS_PLATFORM_GOVERNANCE.md`

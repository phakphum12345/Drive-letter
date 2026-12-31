# Research OS Shared Resources and Platform Boundaries

- Status: Proposed; complete source-backed registry with app-shell, capability-matrix and migration-plan reconciliation; independent architecture review remains required before acceptance.
- Source baseline: `65e20a7c639a431dcfaad1305817d87d62e5fb27` (observed 2026-12-28).
- Parent: #86.
- Work package: #155.

## 1. Decision context

The repository contains a mature but multi-layered application: Python API/control-plane services, an Owner Friend runtime, a canonical Flutter client, a separate browser client, Cloud/Local orchestration contracts, provider integrations, API management, MCP experiments and Windows distribution. The global capability register marks data durability, API deployment, identity, security, platform/Agent, resilience, E2E and observability as partial or blocked.

This ADR prevents new work from creating duplicate databases, queues, schedulers, permission stores, provider registries, audit pipelines or UI shells. It distinguishes the V3 execution-delivery queue from the API orchestration dispatch-intent ledger: they are complementary authorities, not competing queue implementations.

## 2. Proposed target architecture

Adopt a **Shared Control Plane with separate Cloud and Local Execution Planes**:

- **Shared Control Plane:** verified identity/session and revocation, owner/tenant scope, policy and grants, API catalog, durable workflow metadata, audit/evidence, provider metadata and capability discovery.
- **Cloud Execution Plane:** separately deployed workers that claim only approved Cloud-eligible jobs using durable leases/fencing and stable idempotency keys.
- **Local Execution Plane:** a Windows Local Agent that retains authority over local files and installed tools and connects outbound to the Control Plane.
- **Owner Friend:** remains private/local behind the Local Agent; no public loopback endpoint and no direct Cloud-worker connection to Friend.
- **Clients:** `apps/research_os_flutter` is the canonical Flutter application. `apps/research_os_web` is a separate browser client surface. Existing Owner-specific applications remain scoped until a reviewed migration proves equivalence; do not delete or merge them by appearance alone.


## 2A. External Agent Platform consumers

- DCP consumes Research OS Agent capabilities through a versioned, authenticated service API. It does not access Research OS domain databases, provider credentials or local Friend resources directly.
- Research OS owns model/provider selection, provider credentials, Agent Registry/Router/Runtime/Orchestrator, inference usage/cost and Research OS execution grants.
- DCP owns its project work graph, GitHub Issues/PRs/checks, source-SHA verification and GitHub mutations. Agent output is a proposal and never establishes that a test, security gate or acceptance criterion passed.
- The existing `APIKeyManager`, API Management service-account/Application/Entitlement records and `ResourceControlPlane` are the canonical starting points for machine-client identity and admission. The current `/v1/agents` routes still require a Research OS user session; they are not yet a qualified machine-client API.
- Initial service-client scope is read-only analysis/planning. Protected execution and any future side-effecting tools require explicit operation scopes, current grants, idempotency/fencing, budget admission, audit and separate acceptance.
- Research OS API contract work is issue #165; the DCP Work Playlist adapter is DCP issue #529. These issues define the cross-repository boundary and must not create a second Agent Runtime, queue, scheduler, provider registry, credential store or permission engine.

## 3. Canonical shared-resource ownership

| Capability | Canonical authority to reuse | Current maturity / boundary |
|---|---|---|
| Identity/session/tenant | Python Research OS API verified principal and session context | Source and contract exist; live two-principal staging is open |
| Policy/capability/grants | Server-side policy and WP-04 per-step grant/audit contract | WP-04 PR #141 remains Draft and must pass exact-head review |
| Run lifecycle/claims/fencing | Existing AgentOrchestrator + DurableOrchestrationStore | WP-01/WP-02 merged; WP-03 PR #140 and WP-04 PR #141 remain open |
| Dispatch/callback idempotency | WP-03 durable dispatch intent + callback inbox | Do not create another scheduler or retry queue |
| Cloud data persistence | CloudLocalStore/PostgreSQL contract plus an approved object/file-storage adapter | Hosted DB/storage not currently qualified |
| Local Friend data | Owner Friend runtime and owner/profile/session-scoped stores | Keep local until classification, consent, export and restore are proven |
| Audit/evidence | Existing append-only audit, Friend evidence and trace stores | Correlation and production durability remain open |
| Provider selection | Existing Friend provider registry/settings and explicit fallback consent | Live provider health remains unverified |
| API management | Existing API management service and package/function inventory | Key atomicity, quotas and complete UI remain open |
| Client shell/navigation | Canonical Flutter app, separate Web client, shared capability/API contracts | Architecture reconciliation and unbound function inventory remain open |
| MCP | Read-only STDIO prototype | No writes, shell execution, public listener or release authority |
| Observability | Existing structured events/correlation IDs with OpenTelemetry-compatible export | Production backend, alerting and retention remain open |
| Release/provenance | Existing release authority and Authenticode gates (PRs #114/#117), Windows distribution CI (#138) | Reconcile missing SBOM/provenance/signing evidence; do not create a parallel pipeline |
| Execution queue/delivery | Existing V3 SQLite queue, bounded worker pool, lease ownership, retries/DLQ and durable outbox | Distinct from API run/step/dispatch-intent ledger; distributed Cloud topology and handoff remain open |
| External Agent Platform API | Existing Agent Registry/Router/Runtime/Orchestrator plus API Management service account, APIKeyManager and ResourceControlPlane | Current `/v1/agents` routes are user-session protected; machine-client authentication is not yet wired. Versioned DCP consumer contract is tracked by Research OS #165 and DCP #529; read-only first. |
| Plugin Marketplace | Proposed signed catalog and scoped lifecycle reusing API management, policy/grants, audit and release provenance (#157) | Not implemented or security-qualified; no parallel key/permission authority or unrestricted plugin execution |

The machine-readable companion is `current/RESEARCH_OS_SHARED_RESOURCE_REGISTRY.json`. Its maturity values and capability-matrix statuses are source-level evidence labels, not runtime, staging or production acceptance claims. Validate it with `python tools/validate_shared_resource_registry.py` and `python -m unittest tests.test_shared_resource_registry -v`.

## 4. Data and execution boundaries

- The V3 queue/worker pool owns delivery leases, retry/DLQ and outbox publication. The API orchestration store owns run/step state, dispatch intent, executor idempotency identity and callback reconciliation. Handoff must be transactional or recoverable and must never create a second scheduler.
- The Plugin Marketplace (#157) is a proposed capability only. It must reuse API management, policy/grants, audit and release provenance; install/update/revoke operations require verified owner scope, signature/provenance checks and sandboxed capability allowlists.

1. Classify every store as LOCAL_ONLY, CLOUD_ELIGIBLE_METADATA, APPROVED_ARTIFACT or SECRET before migration.
2. Never infer an owner for legacy ownerless data. Preserve source data and require owner-approved mapping.
3. Cloud multi-instance execution requires a transactional shared database; local SQLite/JSON and ephemeral container files are not Cloud production substitutes.
4. Object/file storage must have explicit owner scope, encryption, retention, export, checksum, backup and restore semantics.
5. Every protected side effect binds verified principal/session, owner, run, step, attempt, executor, operation, request fingerprint, grant and idempotency key.
6. Unknown executor outcomes remain reconciliation-required; do not blindly replay.
7. Local Agent owns local filesystem access. Cloud workers receive only approved metadata/artifacts and cannot reach Friend loopback.
8. Audit/telemetry must be redacted, bounded, owner-scoped and correlated without recording secrets, prompts or private content.

## 5. Platform constraints and external baselines

- Render Free web services have ephemeral filesystems and cannot attach persistent disks; Free Postgres instances expire after 30 days. See [Render Free plan](https://render.com/docs/free) and [Persistent Disks](https://render.com/docs/disks). A durable production topology therefore requires a separately approved plan (for example external object storage and a durable database, or an approved paid service).
- OAuth implementation review follows [IETF RFC 9700](https://datatracker.ietf.org/doc/html/rfc9700).
- Telemetry naming follows [OpenTelemetry Semantic Conventions](https://opentelemetry.io/docs/concepts/semantic-conventions/).
- MCP transport boundaries follow the [MCP Authorization specification](https://github.com/modelcontextprotocol/modelcontextprotocol/blob/main/docs/specification/2025-11-25/basic/authorization.mdx).
- Artifact provenance/signing references [SLSA Build Provenance](https://github.com/slsa-framework/slsa/blob/main/spec/build-provenance.md) and [Sigstore Cosign](https://docs.sigstore.dev/quickstart/quickstart-cosign/).

## 6. Decisions still requiring owner or architecture approval

- Hosted PostgreSQL, object/file storage provider, service plan and cost envelope.
- Data migration/retention, backup cadence, restore objectives and owner export approval.
- Local Agent enrollment and transport protocol.
- Final shell boundary for Owner-specific surfaces and browser parity.
- Production telemetry backend and retention.
- Signing trust root and signer identity.

## 7. Acceptance gates

- Review the JSON registry against the full source tree and all active work packages.
- Every shared capability has one canonical owner or a documented reason for separation.
- No existing user data, historical evidence, service, branch or shell is deleted or overwritten.
- Contract and architecture tests pass on the exact PR head.
- Independent architecture/security review resolves all blocking findings.
- Run `python tools/validate_shared_resource_registry.py` and `python -m unittest tests.test_shared_resource_registry -v` on the exact PR head.
- Update the completion ledger only after merge and exact-main verification.

## 8. Non-goals and safety

This ADR does not provision infrastructure, migrate data, change Render configuration, alter secrets, deploy, restart services, expose Friend ports, sign or publish releases, or authorize access to owner-local data. Each requires its own approved plan and acceptance evidence.

## 9. App-shell and deployment-mode reconciliation

The competing shell documents are reconciled against `current/ARCHITECTURE_COMPLETENESS_CONTRACT.json` and `current/RESEARCH_OS_FLUTTER_CONVERGENCE_MAP.json`:

| App or shell | Role | Supported deployment profiles | Route and capability contract |
|---|---|---|---|
| `owner_special/flutter_app` | Canonical Owner Special Control Center shell and Windows identity/installer boundary | local, hybrid | `lib/main.dart`, `lib/src/contracts/control_center_capabilities.dart` |
| `apps/research_os_flutter` | Canonical shared product UI across Windows, Web and iOS | local, cloud, hybrid | `lib/main.dart`, `packages/research_os_contracts/lib/research_os_contracts.dart` |
| `v3/flutter_app` | Compatibility surface; no new feature authority | local | `lib/main.dart`, `lib/src/contracts/v3_compatibility_adapter.dart` |
| `apps/research_os_web` | Separate browser client consuming shared API contracts | cloud, hybrid | `index.html`, `tools/research_os_api/api_platform/API_PLATFORM_CONTRACT.yaml` |
| `apps/research_os_developer` | Separate developer application boundary | cloud | `index.html`, `README.md` separation contract |
| `apps/research_os_laravel` | Platform adapter application, not a replacement platform | cloud | `routes/web.php`, `tools/research_os_api/api_platform/API_PLATFORM_CONTRACT.yaml` |
| `apps/research_os_code_signing` | Local build/signing utility outside runtime | local | `scripts/Sign-WindowsArtifact.ps1`, `docs/WINDOWS_CODE_SIGNING.md` |

The two canonical UI surfaces are distinct authorities: `owner_special/flutter_app` owns the Owner Special Control Center shell and Windows identity/installer boundary; `apps/research_os_flutter` owns the shared cross-platform product UI. Neither replaces or deletes the other. Shared capabilities, tokens and contracts converge through `packages/research_os_contracts`. `v3/flutter_app` remains protected until parity and all V3-required gates pass. The browser, Developer and Laravel surfaces consume canonical APIs through adapters and do not create another identity, policy, queue, scheduler or storage authority.

## 10. Local-vs-Cloud capability matrix

The registry records one explicit disposition per resource for Local and Cloud modes, using only `supported`, `disabled`, `inspection_only` or `blocked`. `supported` means the source-level capability exists; it does not claim hosted or live acceptance. Closed boundaries are explicit:

- `owner_friend_runtime` is Local-only; Cloud is `disabled` until classification, consent, export and restore are approved.
- `mcp_read_only` is Local STDIO-only; Cloud is `disabled` and no public listener or write path is allowed.
- `plugin_marketplace` is `disabled` for both modes on main until implemented and security-qualified.
- Hosted persistence, Cloud worker deployment, production observability, release signing and distributed queue authority remain `blocked` pending the separate acceptance issues recorded in the registry.

## 11. Migration and reconciliation plan

The machine-readable `migration_plan` in the registry defines six non-destructive reconciliation tracks: Flutter shell boundaries, browser/developer/adapter applications, execution-queue/orchestration handoff, read-only MCP boundary, API Management reuse, and the local Owner Friend boundary. Each entry records current variants, canonical target, action, preserved data/history, rollback and dependency evidence. No shell, store, historical branch or local data is deleted, moved or rewritten by this architecture work. New feature work must cite a canonical owner from the registry; adding duplicate infrastructure requires an approved ADR update.

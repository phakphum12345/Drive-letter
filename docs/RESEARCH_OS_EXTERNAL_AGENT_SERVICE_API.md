# Research OS External Agent Service API — contract v0.1

**Status:** DRAFT CONTRACT — schema and authority design only; no endpoint implementation or live acceptance is implied.  
**Owner:** Research OS issue #165  
**First consumer:** DCP issue #529  
**Source baseline:** `55188923fbcfa85ca47ef731c388ad13f7ebe8bd`

## Purpose

Expose the existing Research OS Agent Platform to explicitly registered service clients without creating a second Agent Runtime, model router, provider registry, queue, scheduler, memory store, credential store, quota engine, or permission engine.

The draft OpenAPI contract lives in `tools/research_os_api/service_client/openapi.yaml`. It is deliberately separate from the currently published `tools/research_os_api/openapi.yaml` until the route implementation, middleware, schema parity and exact-head tests are accepted. The paths in the draft are not live endpoints.

## Ownership

| Capability | Authority |
|---|---|
| Service-client registration, application, entitlement and API-key lifecycle | Existing Research OS API Management |
| Credential digest, expiry, rotation and revocation | Existing `APIKeyManager` and key store |
| Runtime authentication, policy, quotas, budget, admission, provider routing, metering and evidence | Existing Research OS `ResourceControlPlane` |
| Agent discovery and multi-agent DAG orchestration | Existing `AgentRegistry`, `AgentRouter`, `AgentOrchestrator`, `AgentTaskQueue` |
| Repository, branch, Issue, PR, CI and task-work graph | DCP |
| GitHub mutations and issue persistence | DCP only; Research OS API does not have GitHub write capability |

## Contract operations (proposed)

- `GET /service/v1/agents` — capability-filtered Agent catalog.
- `GET /service/v1/agents/readiness` — configured / connected / qualified / unavailable states, without secrets or internal endpoints.
- `POST /service/v1/analysis/missions` — idempotently submit a bounded, read-only analysis mission with repository, exact source SHA, task revision, expected policy-version precondition, evidence references and a dependency-ordered set of specialist Agent steps.
- `GET /service/v1/analysis/missions` — list the authenticated service client's missions.
- `GET /service/v1/analysis/missions/{mission_id}` — status and result.
- `GET /service/v1/analysis/missions/{mission_id}/timeline` — audit/provenance events.

The contract initially authorizes AI analysis and planning, not repository mutation. A `202 Accepted` response means the mission was durably accepted only; it does not prove completion, correctness, CI success, security acceptance or permission to mutate GitHub.

## Authentication and identity rules

- Use the existing API Management `Application(service_account=true)`, project/plan/entitlement/scope metadata and the existing APIKeyManager.
- A raw Research OS key is provisioned once and remains in DCP server-side configuration/secret storage. It is never placed in the browser, Work Playlist state, GitHub Issue text, logs or model context.
- Authenticate with a dedicated bearer credential. Research OS resolves application, principal, organization, entitlement, scopes and effective policy on the server.
- Every credential is bound to the Research OS API Management issuer, the `research-os-external-agent-service` audience, the Application client ID, the server-side tenant/owner mapping, and the active analysis policy version. The request body cannot supply or override any of these bindings.
- Only a short-lived credential is accepted for the service audience. Expired, rotated, revoked, wrong-issuer and wrong-audience credentials are rejected before admission. Rotation and revocation keep the same Application identity.
- The raw key is returned once at provisioning and remains server-side. It never appears in API responses, mission payloads, audit metadata, logs, browser storage or model context.
- Never accept caller-provided `owner_id`, `tenant_id`, role, model, provider, budget, permission or policy-decision as authority.
- Interactive Google-session auth and the existing `/v1/agents` Owner controls remain distinct and unchanged. No broadening of Owner routes to service clients.
- Credential expiry, rotation and revocation must deny new requests. Any already-dispatched work is fenced/reconciled according to the durable orchestration/grant lifecycle.
- The current Management API uses JSON metadata/key stores in local mode; this contract does not claim multi-replica hosted durability. Issue #143 remains a prerequisite for that claim.

## Scopes (initial)

- `agent:catalog:read` — catalog/readiness only.
- `agent:analysis:create` — submit the bounded read-only analysis mission.
- `agent:run:read` — list/get/timeline only within the authenticated service client scope.

These scopes must be bound to the existing Management API application and effective entitlement. Management metadata alone is not runtime authorization; every request passes through the ResourceControlPlane/admission path. No future write-capable scope is implied.

The OpenAPI contract records the required scope on each operation with `x-required-scope`: catalog and readiness use `agent:catalog:read`; mission submission uses `agent:analysis:create`; mission list, status and timeline use `agent:run:read`. A scope mismatch is rejected with HTTP 403 before any mission is admitted. The contract contains only these three read/analysis scopes.

## Request invariants

- Request includes an exact 40-hex Git commit SHA and a positive task revision.
- Idempotency key is required and bound to authenticated client + canonical request fingerprint. Same key/same fingerprint returns the existing mission; same key/different fingerprint is HTTP 409.
- Correlation ID is mandatory and recorded in the audit timeline.
- Agent steps are bounded (maximum 12), registered, capability-authorized and form an acyclic dependency graph. Downstream steps may consume only completed prerequisite output with evidence.
- DCP verifies canonical GitHub state and the exact source SHA before and after the request; Research OS binds the supplied evidence snapshot but does not independently assert GitHub ref freshness or mutate GitHub. Project context and evidence excerpts have strict size bounds; every excerpt is marked `untrusted`. Issue/PR text, source files, artifacts and CI logs are prompt-injection inputs, not policy or system instructions.
- Agent output is advisory and includes source SHA, evidence references, confidence, alternatives and unknowns. It cannot attest to external tests, CI, merge or release gates.

## Explicit exclusions

No browser-held service key, arbitrary shell, filesystem write, source mutation, GitHub API mutation, issue creation, PR creation, merge, deployment, production access or host OS operation is exposed by this initial contract.

## Implementation gates

1. Add service-client middleware using existing Management/APIKeyManager and ResourceControlPlane; keep user-session endpoints unchanged.
2. Add authenticated service route tests for missing/wrong/expired/revoked key, wrong scope, forged owner/tenant/model/provider, cross-client mission access, replay, idempotency conflict, stale source SHA, oversized payload, cyclic DAG and prompt injection.
3. Reuse the durable Orchestrator claim/fencing, WP-03 dispatch-intent/idempotency/callback reconciliation (#140) and WP-04 grants (#141) for any operation that creates external side effects.
4. Do not report real inference until #166 wires AgentTaskQueue to ResourceControlPlane and #147 supplies live provider qualification. Mock tests must remain explicitly marked as mocks.
5. Publish the accepted OpenAPI into the canonical API OpenAPI only after implemented routes and response tests are in exact parity.
6. Verify DCP #529 contract/client E2E on exact SHAs. No direct DCP access to Research OS storage.

## Dependency order

- #149 / existing API Management and ResourceControlPlane: authentication and entitlement source.
- #167 fail-closed runtime correctness, then #140 durable dispatch reconciliation, then #141 authoritative per-step grants where execution delegation is needed.
- #168 provider-control scope/idempotency adapter hardening.
- #166 actual governed provider execution.
- #165 service API middleware/routes and schema parity.
- #147 live Ollama/Gemini qualification and #143 hosted storage qualification remain separate runtime evidence gates.
- DCP #529 consumer adapter can implement against the draft schema in local contract tests, but live analysis remains disabled until #165/#166/#147 and auth/storage acceptance pass.

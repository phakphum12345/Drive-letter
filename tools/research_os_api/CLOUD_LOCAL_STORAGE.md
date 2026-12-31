# Cloud + Local runtime storage

`cloud_local_store.py` is the transactional persistence boundary for Cloud + Local jobs, Local Agents, one-time enrollment grants, leases and append-only evidence.

- Local development and tests use SQLite.
- Cloud deployments must set `RESEARCH_OS_DATABASE_URL` to a PostgreSQL URL and install `cloud-local-requirements.txt`.
- PostgreSQL claims use row-level `FOR UPDATE SKIP LOCKED`; Local Agents can claim only `LOCAL` and `HYBRID` jobs owned by the same principal.
- Enrollment grants and Agent bearer tokens are stored only as SHA-256 fingerprints. The Agent token is returned once at enrollment.
- Agent bearer credentials are short-lived (`token_expires_at`, default 3600s). The Agent can rotate its own token at `POST /api/v1/agents/token/rotate`; the owner can rotate at `POST /api/v1/agents/{agent_id}/rotate-token`. Rotation returns the new token once and immediately invalidates the old token.
- Stale heartbeats (older than `RESEARCH_OS_LOCAL_AGENT_OFFLINE_AFTER_SECONDS`, default 90s) mark the Agent `OFFLINE` and block claims until a valid heartbeat returns it to `ACTIVE`. Revoked and expired credentials stay blocked.
- Enrollment, heartbeat and claim enforce protocol negotiation against `RESEARCH_OS_LOCAL_AGENT_SUPPORTED_PROTOCOLS` (default `1.0`) and a minimum Agent version from `RESEARCH_OS_LOCAL_AGENT_MIN_VERSION` (default `1.0.0`). Incompatible Agents are rejected or marked `DEGRADED` with an explicit error; they cannot claim work.
- Job idempotency is scoped by owner. All reads, claims and mutations carry owner scope.
- The primary API now exposes authenticated `/api/v1` routes for jobs, Agent enrollment/heartbeat/claim/revocation, lease renewal/transitions, append-only checkpoints and evidence. User identity and owner scope are derived from the verified session; Agent routes require a bearer token.
- Job and Agent payloads are validated against the v1 JSON Schemas. LOCAL_ONLY data is denied from CLOUD/AUTO; INTERNAL and CONFIDENTIAL data are denied from Cloud/Hybrid/Auto until an explicit upload-consent policy exists.
- Cloud mode fails closed without PostgreSQL. Existing Render runtime will return 503 for these new routes until `RESEARCH_OS_DATABASE_URL` is configured; no ephemeral SQLite fallback is permitted in cloud mode.
- Cloud worker dispatch, automatic checkpoint recovery, lease recovery, Windows Agent service transport, and end-to-end deployment remain follow-up work. Checkpoint records are stored in the same database, are fenced by the active Agent lease, and resume requests are read-only preflights that keep DEFERRED/BLOCKED/superseded/terminal work on HOLD. This layer does not authorize arbitrary side effects or release actions.
- No existing JSON stores are migrated or deleted.

Run local tests with `python -m unittest tools.research_os_api.test_cloud_local_store -v`.

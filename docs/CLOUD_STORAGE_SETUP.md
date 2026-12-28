# Cloud Storage Provider Selection and Setup

## Purpose and current state

The Render API can be healthy while Cloud + Local job storage is unavailable. The API deliberately fails closed unless both `RESEARCH_OS_ORCHESTRATION_BACKEND=database` and a valid `RESEARCH_OS_DATABASE_URL` are configured in the effective Cloud environment; it does not silently use JSON or SQLite on Render's ephemeral filesystem.

Research OS uses a provider-neutral PostgreSQL connection URL. Choose the provider that matches the required cost, ownership, and availability; the application does not require Render PostgreSQL specifically.

This configures the Cloud + Local transactional store only. It does **not** make every filesystem-backed Research OS subsystem durable. V2 workspace files, OAuth/session files, Research artifacts, and Owner Friend memory/evidence still require a separately reviewed durable data-root and backup/restore plan.

## Choose a provider

| Choice | Cost posture | Best fit | Notes |
|---|---|---|---|
| **Neon PostgreSQL** | Has a Free tier; verify current limits | Low-cost evaluation and small workloads | Compute may scale to zero and quota limits can interrupt service. Not an availability guarantee |
| **Supabase PostgreSQL** | Has a Free tier; verify current limits | PostgreSQL plus a broader managed backend | Review project pausing, database size, connection limits, and backup terms |
| **Render PostgreSQL** | Paid resource | Keeping API and database in one provider | Do not create unless the owner explicitly approves recurring cost |
| **Self-hosted PostgreSQL** | Infrastructure/maintenance cost | Owner-controlled server or existing VM | Owner is responsible for TLS, patching, backups, monitoring, and recovery |
| **Another managed PostgreSQL provider** | Depends on provider | Existing organizational database account | Must support PostgreSQL connections from Render and meet data residency/security requirements |

Provider selection is intentionally independent of the application build. No provider is created automatically and no provider is silently preferred. Check each provider's current plan, quotas, region, data processing terms, backup/restore, and egress/connection restrictions before choosing.

Provider links:
- [Neon](https://neon.com/)
- [Supabase](https://supabase.com/)
- [Render PostgreSQL](https://render.com/docs/postgresql)
- [PostgreSQL self-hosting documentation](https://www.postgresql.org/docs/current/)

## Configure the existing Render service

After choosing and creating a PostgreSQL database with the provider:

1. Create a database and a dedicated application role with only the privileges required by the Research OS Cloud + Local store.
2. Obtain the provider's PostgreSQL connection URL. Use its documented pooled URL only if supported by the provider's pooler and the application's driver.
3. Open the existing Render service `research-os-api-phakphoum` → **Environment**.
4. Add `RESEARCH_OS_DATABASE_URL` and paste the connection URL as its secret value.
5. Set the non-secret `RESEARCH_OS_ORCHESTRATION_BACKEND` value to exactly `database`; this explicit selector is required in Cloud/Render mode and is not inferred from `RENDER=true` or from the presence of a database URL.
6. If using a linked Render Environment Group, verify that both keys are linked to the existing service and that the effective values are correct. Service-level variable listings do not include inherited group variables. Do not paste secret values into issues, chat, or screenshots.
7. Save the environment change and wait for the existing service's deployment/restart to complete.
8. Sign in to Research OS and refresh Control Center. Cloud + Local jobs, Local Agents, and evidence routes should stop returning `cloud_local_storage_not_configured` if the database is reachable and permits the required schema operations.
9. Verify with a real authenticated create/read test using a non-sensitive test job, then verify that the record remains after a service restart. Do not use real LOCAL_ONLY data for this cloud test.

Changing provider means replacing the secret with the new provider's connection URL, then running the same verification. Before switching a populated database, plan and test a data migration; do not simply point production at an empty database.

## Secret handling and safety

- Put the URL only in the Render Environment secret field.
- Never commit the URL to Git, a workflow file, issue, chat, screenshot, or build artifact.
- Do not print environment values in logs. Share only whether the variable is present and whether a connection test passed.
- The application creates Cloud + Local tables when the store initializes; the database role must have the required schema/table privileges.
- Do not set a placeholder or fake URL. A missing or invalid database must remain visibly unavailable.
- No Render plan, disk, database, secret, or billing resource is created by this repository change.

## Scope and remaining work

Configuring both the explicit backend selector and PostgreSQL URL enables the PostgreSQL-backed Cloud + Local jobs, agent enrollment, leases, checkpoints, and evidence store. It does not deploy a Cloud worker, enroll a Windows Local Agent, or enable Cloud/AUTO execution by itself.

The existing Render Free service still has an ephemeral filesystem. Render documents that local file changes are lost on deploy/restart/spin-down and persistent disks require a paid service. PostgreSQL configuration therefore does not certify durable storage for V2 workspace files, OAuth/session state, Research artifacts, or Owner Friend stores. Those require a separate owner-approved storage migration and restore drill.

## Provider policy

- Keep provider selection owner-controlled.
- Default to **not configured** until the owner chooses a provider and supplies a valid secret.
- Do not auto-create paid resources or migrate data without explicit approval.
- Keep LOCAL_ONLY data out of Cloud storage unless the applicable consent and policy gate explicitly permits it.

# Cloud Storage Setup (Render)

## Purpose

The Render API can be healthy while Cloud + Local job storage is unavailable. The API deliberately fails closed when `RESEARCH_OS_DATABASE_URL` is missing; it does not silently use SQLite on Render's ephemeral filesystem.

This guide configures the existing Cloud + Local transactional store. It does **not** make every filesystem-backed Research OS subsystem durable. In particular, V2 workspace files, OAuth/session files, Research artifacts, and Owner Friend memory/evidence require a separately reviewed durable data-root and backup/restore plan.

## Lowest-cost supported PostgreSQL option

The repository accepts a PostgreSQL connection URL. One option is an external Neon PostgreSQL Free project, rather than a Render-managed PostgreSQL database.

Neon's published Free plan currently lists 1 GB storage per project and 100 compute-hours per project per month. Compute scales to zero after inactivity; when quotas are exhausted, compute or network access can be suspended until the next billing window. Treat this as a development/small-workload option, not a production availability guarantee. Re-check the provider's current limits before relying on it.

## Configure the existing Render service

1. Create a PostgreSQL project/database with the provider. Do not create a Render Postgres resource for this procedure.
2. Copy its PostgreSQL connection URL. Prefer the provider's pooled connection URL when offered and supported by the provider's instructions.
3. Open the existing Render service `research-os-api-phakphoum` → **Environment**.
4. Add `RESEARCH_OS_DATABASE_URL` and paste the connection URL as its secret value.
5. Save the environment change and wait for the existing service's deployment/restart to complete.
6. Sign in to Research OS and refresh Control Center. The Cloud + Local jobs, Local Agents, and evidence routes should stop returning `cloud_local_storage_not_configured` if the database is reachable and permits schema creation.
7. Verify with a real authenticated create/read test using a non-sensitive test job, then verify that the record remains after a service restart. Do not use real LOCAL_ONLY data for this cloud test.

## Secret handling

- Put the URL only in the Render Environment secret field.
- Never commit the URL to Git, a workflow file, issue, chat, screenshot, or build artifact.
- Do not print environment values in logs. Share only whether the variable is present and whether a connection test passed.
- The application creates the Cloud + Local tables when the store initializes; the database role therefore needs the required schema/table privileges.
- Do not set a placeholder or fake URL. A missing or invalid database must remain visibly unavailable.

## Scope and remaining work

Configuring this variable enables the PostgreSQL-backed Cloud + Local jobs, agent enrollment, leases, checkpoints, and evidence store. It does not deploy a Cloud worker, enroll a Windows Local Agent, or enable Cloud/AUTO execution by itself.

The existing Render Free service still has an ephemeral filesystem. Render documents that local file changes are lost on deploy/restart/spin-down and that persistent disks require a paid service. Therefore this step does not certify durable storage for the V2 file workspace, OAuth/session state, Research artifacts, or Owner Friend stores. Those require a separate owner-approved storage migration and restore drill. No Render plan, disk, database, secret, or billing resource is created by this repository change.

## Official references

- [Neon Free plan limits](https://neon.com/docs/introduction/pro-plan)
- [Render Free service limitations](https://render.com/docs/free)
- [Render persistent disks](https://render.com/docs/disks)

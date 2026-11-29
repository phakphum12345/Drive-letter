# Research OS Staging E2E Harness — PR-A

This first-stage harness establishes a fail-closed staging boundary. It does **not**
run application journeys, call the target API, provision infrastructure, or modify
production configuration. It creates one non-overwriting preflight evidence file
only after the operator explicitly identifies a staging target.

## Required environment

Set these variables only for a disposable staging environment:

- \`RESEARCH_OS_E2E_TARGET_ENV=staging\`
- \`RESEARCH_OS_E2E_BASE_URL=https://<staging-host>\`
- \`RESEARCH_OS_E2E_ALLOWED_HOSTS=<exact-staging-host>[,<another-host>]\`
- \`RESEARCH_OS_E2E_SOURCE_SHA=<full-40-or-64-character-commit-sha>\`
- \`RESEARCH_OS_E2E_RUN_ID=<safe-unique-run-id>\`

The host allow-list is mandatory and exact. Production hosts, arbitrary hosts,
non-HTTPS URLs, non-default ports, URL credentials, private/loopback/reserved IP
addresses, paths, query strings, and fragments are rejected. Do not add production
hosts to the allow-list.

## Run

From the repository root:

\`\`\`bash
python -m unittest tools.e2e.tests.test_staging_preflight -v
python tools/e2e/staging_preflight.py --evidence-dir /tmp/research-os-e2e/<unique-run-id>
\`\`\`

PowerShell equivalent for a disposable evidence path:

\`\`\`powershell
$env:RESEARCH_OS_E2E_TARGET_ENV = "staging"
$env:RESEARCH_OS_E2E_BASE_URL = "https://<staging-host>"
$env:RESEARCH_OS_E2E_ALLOWED_HOSTS = "<exact-staging-host>"
$env:RESEARCH_OS_E2E_SOURCE_SHA = (git rev-parse HEAD)
$env:RESEARCH_OS_E2E_RUN_ID = "manual-$([guid]::NewGuid().ToString('N'))"
python -m unittest tools.e2e.tests.test_staging_preflight -v
python tools/e2e/staging_preflight.py --evidence-dir "$env:TEMP\\research-os-e2e\\$env:RESEARCH_OS_E2E_RUN_ID"
\`\`\`

The output directory must not already exist. The harness refuses to overwrite
existing evidence and refuses output under protected Owner application data
directories. It records no environment dump, credentials, tokens, or request
payloads.

## Evidence semantics

A \`PASS\` means only that the local preflight validated the explicit staging
boundary and wrote its evidence record. It does **not** mean the API, database,
authentication, worker, provider, browser, Windows Agent, or full product E2E
journey passed. Those remain separate test phases and require their own evidence.

No staging URL or credentials are committed to the repository.

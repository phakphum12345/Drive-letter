# Research OS — Final Windows Release Audit

- Reviewed SHA: `0bb92a9937075b29067b0eb53502a5da9fa598b0`
- Date: 2026-11-29
- Decision: **AGENT_SOURCE_AND_PACKAGE_CI_PASS; INSTALLER_LIFECYCLE_NOT_QUALIFIED**

## Verified implementation

- Windows Local Agent renews active job leases every 30 seconds against a 120-second lease.
- Transient API/network errors are retried only while the lease remains valid.
- HTTP 409 lease loss cancels local work and prevents stale COMPLETED/FAILED writes.
- Unauthorized/revoked Agent credentials stop the service.
- Agent sends bounded failure codes and retryable classification rather than raw exception messages.
- Windows Agent source-safety and .NET publish/standalone package CI passed on SHA `c0c0ae8b12a9b8fff2bf039fe1cbbc8b9bd26359`; Agent implementation file is unchanged through reviewed SHA `0bb92a9937075b29067b0eb53502a5da9fa598b0`.
- Exact-head API/Auth and V3.5 final gate passed on `0bb92a9937075b29067b0eb53502a5da9fa598b0`.

## Not run

- No disposable Windows VM install/first-run journey.
- No signed installer verification, certificate chain, SBOM or provenance audit.
- No install → upgrade → rollback → uninstall matrix.
- No user-data preservation test across upgrade/rollback/uninstall.
- No live Agent enrollment against a staging API, long-running task, network partition/reconnect, service restart and checkpoint resume.
- No measured Windows service recovery or support/runbook exercise.

## Conclusion

CI proves source safety and packaging, not a complete Windows product release. E2E-001, E2E-010, E2E-017, E2E-018 and E2E-019 remain UNKNOWN/BLOCKED as listed in the test catalog. Do not publish as a qualified installer or claim lifecycle readiness.

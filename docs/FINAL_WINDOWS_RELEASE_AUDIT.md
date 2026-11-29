# Research OS — Final Windows Release Audit

- Reviewed PR head: `d1a6a7272f51c6dd73540c5fc20782f98f56e0de`
- Windows PR merge-candidate: `4f56dd42ac9f07523303253410692a9598e9d8d3`
- Merged to main: `3faca55e0afd017c7970c576339d0af3b16ae977`
- Date: 2026-11-29
- Decision: **HOSTED_RUNNER_INSTALLER_E2E_PASS; SIGNED_PRODUCTION_RELEASE_NOT_QUALIFIED**

## Verified implementation

- Windows Local Agent renews active job leases every 30 seconds against a 120-second lease. Transient API/network errors are retried only while the lease remains valid. HTTP 409 lease loss cancels local work and prevents stale COMPLETED/FAILED writes. Revoked/unauthorized Agent credentials stop the service.
- Windows Agent source-safety and .NET publish/package CI passed on run #46262387229 on PR head `d1a6a7272f51c6dd73540c5fc20782f98f56e0de`.
- Unified Windows Distribution #46262387275 passed on synthetic merge candidate `4f56dd42ac9f07523303253410692a9598e9d8d3`: build, service packaging, bundled API import, manifest/hash validation, unsigned-candidate declaration, canonical ZIP/Owner Special setup creation, install, service health, desktop launch, uninstall and data preservation. Artifact ID 15310873168.
- Owner Special Friend Complete #46262387375 passed: Flutter desktop analyze/tests/build, clean install, installed provenance, in-place upgrade, uninstall/data preservation, Friend service-only lifecycle and bundle verification. Validation artifact 15311351576; setup artifact 15310578492.
- These workflows use disposable GitHub-hosted Windows runners and CI mock providers. Test data is isolated to the runner.

## Not qualified

- PR artifacts are explicitly unsigned candidates; CA-backed Authenticode signing and certificate-chain verification were not performed.
- No customer-supported Windows VM/device matrix or end-user acceptance run.
- No live Agent enrollment against a staging API, long-running task, network partition/reconnect, service restart and checkpoint resume.
- No signed SBOM/provenance, reproducible release build or independent artifact attestation.
- No measured service recovery, support/runbook exercise or production deployment.

## Conclusion

Hosted-runner installer component E2E passes for clean install, upgrade, app/service startup, uninstall and data preservation. This is not signed production release certification. Keep the installer marked as an unsigned candidate and do not publish it as a qualified production installer.

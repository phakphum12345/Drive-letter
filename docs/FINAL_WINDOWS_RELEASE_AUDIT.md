# Research OS — Final Windows Release Audit

- Reviewed implementation SHA: `d1a6a7272f51c6dd73540c5fc20782f98f56e0de`
- Merged main SHA: `3faca55e0afd017c7970c576339d0af3b16ae977`
- PR: [#129 — merged](https://github.com/phakphum12345/Drive-letter/pull/129)
- Date: 2026-11-29
- Decision: **WINDOWS_COMPONENT_E2E_PASS; COMPLETE_RELEASE_LIFECYCLE_NOT_QUALIFIED**

## Verified implementation and exact-head CI

- Windows Local Agent renews active job leases every 30 seconds against a 120-second lease.
- Transient API/network errors are retried only while the lease remains valid.
- HTTP 409 lease loss cancels local work and prevents stale COMPLETED/FAILED writes.
- Unauthorized/revoked Agent credentials stop the service.
- Agent sends bounded failure codes and retryable classification rather than raw exception messages.
- Windows Local Agent workflow #46262387229 passed source-safety and Windows publish/package validation on exact reviewed SHA `d1a6a7272f51c6dd73540c5fc20782f98f56e0de`.
- Unified Windows Distribution workflow #46262387275 passed on the same exact reviewed SHA.
- PR #129 merged as `3faca55e0afd017c7970c576339d0af3b16ae977`; all 43 PR-head workflow runs succeeded and the check-run summary was 99 success / 4 conditional skips.

## Hosted-runner installer component evidence

- V3 Windows installer run #46260180981 on SHA `8447c81633c014ed4c5f0f710fb9994ce212cc7d`: clean install, startup, app-to-service, in-place upgrade, uninstall and data-preservation checks PASS.
- Unified Windows Distribution run #46260180995 on the same SHA: `WINDOWS_INSTALL_E2E=PASS`; artifact ID 15310447066; ZIP SHA-256 `89858423fa4260e8d5aaba6542f791ee415af04f39e22105be7339b17096e0ce`.
- Owner Special installer run #46260180925: clean install, installed provenance verification, in-place upgrade, post-upgrade provenance verification, uninstall and data-preservation PASS; artifact ID 15310277593; ZIP SHA-256 `8106088f0e2906789c061f994a167fb119b048f3a1802bb52ac5c67b59ebe2cb`.
- Owner Special Build Identity Gate #46260181057: installer E2E PASS and EXE SHA-256 verified; artifact ID 15310415961.

These are isolated GitHub-hosted runner results using CI test configuration. They are component-level evidence and do not certify a signed production installer or a separately administered Windows VM.

## Not yet qualified

- Complete install → upgrade → rollback → uninstall matrix on a disposable Windows VM.
- Signature and certificate-chain verification for the final production release package; SBOM and provenance audit.
- Long-running Windows service recovery against an approved staging API, including network partition/reconnect, service restart, checkpoint resume and duplicate suppression.
- Live Local Ollama and consent-gated Gemini fallback under approved test credentials.
- Production deployment and post-install operational monitoring.

## Safety boundary

No production service, paid infrastructure, production OAuth/provider credential, user data or protected Owner Friend data was changed. Installer and Agent evidence must not be described as production deployment approval. The remaining lifecycle gates stay open until exact artifact hashes, environment, reproducible VM results, reviewer and residual risk are recorded.

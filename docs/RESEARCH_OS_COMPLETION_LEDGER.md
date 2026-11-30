# Research OS — Completion Ledger

**Ledger ID:** ROS-COMPLETION-2026-11-30  
**Repository:** `phakphum12345/Drive-letter`  
**Baseline branch:** `main`  
**Baseline SHA:** `0fd0874d8036663b8df41f314f111081a8230658`  
**Reviewed:** 2026-11-30  
**Disposition:** `IMPLEMENTATION IN PROGRESS — DESKTOP APP NOT ACCEPTED — NOT READY FOR PRODUCTION`

This ledger is the current status index. It supersedes older status statements only where it explicitly records newer evidence. It does not convert skipped checks, source inspection, synthetic tests, or CI smoke tests into runtime acceptance.

## 1. Authoritative repository state

| Item | Observed state | Evidence / consequence |
|---|---|---|
| Default branch | `main` | Baseline SHA above |
| PR #136 — orchestration owner isolation / WP-01 | Merged | Main commit message records merge of PR #136 |
| PR #137 — durable orchestration claims / WP-02 | Open, Draft | Current head `49c5a0f45469d43629c3ebf54cd4ef9fa10305a6`; not merged |
| PR #138 — dedicated Research OS Flutter Windows app build | Open, Draft | Current head `8ed15d48ad9a888a969ff598ac112d1b8a3e9754`; previous attempt passed analyze + 106 tests but failed Windows build because no Windows runner was configured; isolated bootstrap + five-second launch smoke fix is pending exact-head CI |
| PR #137 exact-head workflow runs | 15 of 21 completed successfully; 6 pending/in progress; 0 failed at latest refresh | API Spine, including PostgreSQL concurrency/fencing, is green; full workflow set and review are still pending |
| Main branch protection | Disabled | GitHub branch metadata reports `protected=false`, enforcement off, no required contexts |
| Production readiness | Not ready | External staging, data, identity, operational and release gates remain open |

**Governance consequence:** do not merge PR #137 based on green CI alone. Required review/approval and an enforced required-check policy have not been evidenced. Do not push directly to `main`. Repository owner action is required to enable the intended branch protection/ruleset; this ledger does not change repository settings.

## 2. Work-package status

| Work package | Status | What is evidenced | Remaining acceptance |
|---|---|---|---|
| WP-01 lifecycle concurrency and owner isolation | `MERGED + POST-MERGE TREE VERIFIED` | PR #136 head `efcd1559fb70f2ac6f2a8ce2c846c6e34d24e23f` passed 22/22 exact-head workflows; main merge commit `0fd0874d8036663b8df41f314f111081a8230658` has the identical tree SHA `e628f2feb818a600cb95e062e15222e0349e42a8` | Continue regression monitoring; no WP-01 acceptance gap remains on the verified tree |
| WP-02 durable claims and fencing | `IMPLEMENTED IN OPEN DRAFT PR — CI PARTIAL` | PR #137 head `49c5a0f...` contains transactional owner-scoped claims, monotonic fencing, hashed claim credentials, fail-closed partial-claim recovery, append-only claim audit, SQLite process tests and PostgreSQL concurrency tests; API Spine + PostgreSQL job passed | Remaining exact-head workflows, independent source/security audit, review/approval, required-check enforcement, merge authorization and post-merge verification |
| WP-03 executor idempotency and external-operation reconciliation | `OPEN` | Existing runtime must not be treated as a production side-effect executor; recovery runbook requires HOLD/manual review for ambiguous outcomes | Stable idempotency key at the side-effect boundary, authoritative operation lookup, duplicate suppression, cancellation acknowledgement semantics, crash-window fault injection and stale callback tests against a contract-compliant executor |
| WP-04 authoritative per-step grants | `OPEN / AUTHORITY BLOCKED` | Signed session currently supplies identity/role; owner/tool policy is not a principal-resource-action-capability grant authority | Approved server-side grant source with scope, expiry, revocation and version; deny-by-default enforcement and negative/positive tests. Do not infer grants from client fields or agent declarations |
| WP-05 live two-principal OAuth staging | `BLOCKED ON OWNER-PROVIDED STAGING` | Synthetic/local tests do not establish live identity or cross-tenant acceptance | Owner-approved OAuth test application and two independent staging principals; login/refresh/revoke and cross-tenant read/write/delete/export matrix |
| Product function inventory | `PARTIAL` | Current `current/PACKAGE_FUNCTION_CONTROL_SURFACE.json` on main (blob `9b35dc7cf9a1a6aa3ce1dc2cc5f6a85f9053e2c7`) declares 18 packages / 76 functions, with 16 verified bindings, 1 partial binding and 59 unbound | Implement only functions with approved server executor, authorization, validation, audit and idempotency contracts; keep unbound actions locked |
| Data durability / migration | `EXTERNAL GATE OPEN` | Disposable PostgreSQL and volume tests are recorded in prior release evidence | Owner-approved non-production database/volume, restart/reconnect, checksums, backup/restore, legacy mapping rehearsal and rollback |
| Agent / worker deployment | `EXTERNAL GATE OPEN` | Component CI exists | Disposable staging API and Windows VM; enrollment, long-running execution, lease renewal, partition/reconnect, restart, checkpoint resume and duplicate suppression |
| Observability / operations | `EXTERNAL GATE OPEN` | Source health summaries and bounded local counters exist | Correlated logs, metrics, traces, alert delivery, retention, ownership and tested runbooks |
| Signing / supply chain | `OPEN` | Windows artifact workflow creates a SHA-256 checksum and build-info file | Internal-only release policy, authorized signing decision, signature trust validation where signing is approved, SBOM and reproducible provenance. Do not create self-signed public-distribution trust or change secrets without approval |

## 3. Desktop application acceptance — currently NOT ACCEPTED

### Existing source and tests

- Main Flutter source: `apps/research_os_flutter`.
- Entry point: `lib/main.dart` → `ResearchOSApp`.
- The app loads a configured API endpoint, checks authentication status, then presents Login or the Research OS shell.
- The shared shell has a navigation registry and desktop/narrow-layout widget coverage.
- The standalone `research-os-windows-artifact.yml` workflow runs Flutter dependency resolution, analyze, tests, desktop-shell tests, isolated Windows bootstrap, branding and a release build. It packages the Flutter release directory only; this is a component artifact, not the canonical installer.
- The canonical Phase-E unified distribution workflow stages `app/research_os_flutter.exe`, Owner Special compatibility components, Friend runtime, API source, bundled Python, both ServiceHosts, scripts, manifests and the unified installer.
- Phase-E installer E2E installs that package, starts both services, checks Friend and API health (including `ui=true`), verifies Friend memory survives service reinstall, checks API process/health stability, launches the Research OS EXE for five seconds, then uninstalls and verifies services/ports are removed.

### Remaining desktop acceptance gaps verified from source

1. **Standalone component artifact:** the Flutter-only artifact does not contain the scripts/runtime required for local API management. It must not be presented as the complete installable Research OS product; use the Phase-E unified installer for the full local runtime.
2. **Installed app startup contract:** the unified package includes `scripts/start-research-os-local.ps1`, so `local_api_manager_io.dart` can locate it from the installed app directory. The app-only component artifact cannot satisfy that lookup. Keep these two artifact types distinct in release instructions.
3. **Endpoint profile:** the canonical Phase-E build compiles the installed app with `RESEARCH_OS_API_BASE_URL=http://127.0.0.1:8787`; the standalone Flutter artifact uses the configured default (Tailscale unless overridden). Endpoint selection and health state must remain explicit and testable.
4. **Local fallback behavior:** `start-research-os-local.ps1` requests Administrator elevation and configures Tailscale Serve. The installed Windows Service is the recommended runtime path; the script is a development/network-access fallback and must not silently expose a network endpoint for desktop-only use.
5. **UI journey acceptance:** Phase-E proves service/API/Friend readiness and that the EXE remains alive for five seconds, while Flutter widget tests cover navigation destinations. The installed executable has not yet been shown to complete a real authenticated login, interactive navigation, API-backed primary actions, provider operation, or clean user-session recovery on a clean machine.

### Required desktop completion gates

- Decide and document one canonical UI root and reconcile the conflicting platform/convergence documents before retiring or duplicating any shell.
- Define separate, explicit modes: (a) standalone desktop client connecting to an existing API, and (b) local all-in-one runtime with API + Friend dependencies. Do not silently start network exposure when the user only wants a desktop client.
- Keep the Flutter-only component artifact clearly separate from the canonical Phase-E unified installer; the latter must continue to carry the API, Friend, Python runtime, ServiceHosts and scripts at the paths expected by the app and services.
- Make endpoint selection and connection state clear; verify health/auth before presenting a connected state.
- Add installed-app UI automation for first launch, login/session, shell navigation, primary API-backed actions, offline/API-down/Friend-down states, restart and shutdown.
- Extend clean-machine Windows E2E beyond process-alive smoke to verify rendered/interactive UI and a real authenticated user journey using approved test identities.
- Keep browser, iPhone and VS Code access supported through their explicit clients/API boundary; do not disable browser access to solve desktop packaging.

## 4. Documentation reconciliation required

The following documents currently disagree or contain older baselines and must be reconciled against current source and exact evidence:

- `docs/RESEARCH_OS_SYSTEM_PLATFORM_MATRIX.md` — currently calls `owner_special/flutter_app` the target canonical UI and `apps/research_os_flutter` a feature source to incorporate.
- `docs/RESEARCH_OS_OWNER_EXPERIENCE_PLATFORM.md` — describes `apps/research_os_flutter/lib/src/ui/enterprise_navigation.dart` as the single canonical navigation registry and Owner Special shell as a compatibility surface.
- `docs/FINAL_REMAINING_GAP_REGISTER.md` — older baseline and older WP-02/WP-01 statements need a dated reconciliation; do not erase historical evidence.
- `docs/FINAL_E2E_RELEASE_READINESS_REPORT.md` — describes the prior PR #129 candidate and must remain historical, with a clear link to this current ledger.
- `current/RESEARCH_OS_AUTH_QR_DEVICE_UI_AUDIT.md` — historical 2026-10-19 snapshot says 18 navigation destinations; current main registry has 19 (indices 0–18), so the historical count is explicitly annotated rather than silently rewritten.
- Desktop setup/API README and release contract — must distinguish standalone app, local API/Friend runtime, Owner ServiceHost and the actual Windows install entrypoint.

Historical reports should be append-only or clearly marked historical; do not rewrite old test evidence to imply it was run against the current SHA.

## 5. External owner actions — not authorized by this implementation task

These are blockers, not tasks that can be fabricated by code or CI:

- Provision and approve disposable staging identities/OAuth test configuration.
- Approve a non-production hosted database and file-storage target.
- Approve staging Windows VM/Agent enrollment and runtime testing.
- Decide whether any artifact signing is required for this internal-only workflow and provide an approved trust/signing process if needed.
- Enable main-branch required checks/reviews through repository settings.
- Approve any deployment, production data migration, service restart, secrets change, paid infrastructure or external publication.

No credentials, secrets, production data, hosted services, paid infrastructure or deployment settings were changed as part of this ledger.

## 6. Definition of complete

The repository must not be marked complete until each applicable item has a status of PASS, explicitly BLOCKED with its owner action, or NOT APPLICABLE with a reason:

- [ ] Canonical UI/runtime/install architecture reconciled.
- [ ] WP-01 post-merge verification complete.
- [ ] WP-02 reviewed, approved, merged under enforced required checks, and post-merge verified.
- [ ] WP-03 implemented and adversarially tested against a defined executor contract.
- [ ] WP-04 authoritative grant model approved, implemented and tested.
- [ ] WP-05 staging acceptance completed, or explicitly remains blocked by owner-provided identities.
- [ ] Package/function inventory reconciled and unsafe/unbound mutations remain locked.
- [ ] Desktop artifact includes or cleanly connects to every required runtime dependency.
- [ ] Clean-machine Windows install, launch, API/Friend readiness, login, primary journey and shutdown pass.
- [ ] Browser/iPhone/VS Code client contracts remain intact and tested.
- [ ] Data migration, backup/restore, Agent deployment and observability gates have evidence or explicit owner-blocked disposition.
- [ ] Security audit, SBOM/provenance, release notes, user guide, developer guide and operations/recovery runbooks are current.
- [ ] Exact candidate SHA, environment, commands, outcomes, skipped tests, evidence links, reviewers and residual risks are recorded.
- [ ] No required check is missing, pending or failing; merge/release authority is verified independently.

**Current final decision:** `NOT READY`. A green CI result, a merged PR, a generated ZIP/EXE, or a successful five-second process launch is not sufficient to close the desktop product or production-readiness gates.


## 7. Follow-up source audit on WP-02 branch — pending CI

During independent review of PR #137, two additional fail-closed issues were found and patched on the existing PR branch (not on `main`):

- Partial durable-claim metadata (for example, a claim owner without a credential hash or lease expiry) was previously treated as if no active claim existed. The branch now classifies incomplete claim tuples as corrupt, marks the run and nonterminal steps `reconciliation_required`, clears the incomplete tuple, and appends an audit event. A regression test covers this case.
- The orchestration-create HTTP route previously filtered non-object step entries, created a run from the remaining entries, and only then returned HTTP 400. The branch now validates every step before persistence; a regression test verifies malformed requests create no run.

Latest observed PR #137 head after these changes: `49c5a0f45469d43629c3ebf54cd4ef9fa10305a6`. The new exact-head workflow runs had not yet appeared in the GitHub Actions query at the time of this ledger update. These changes are therefore **PATCHED — CI NOT YET VERIFIED**, not accepted or merged. Re-run the full required suite and PostgreSQL concurrency/fencing job on this exact head before review or merge.


## 8. Additional runtime capability finding

The current `tools/research_os_api/agent_runtime.py` implementation is a local orchestration/demo runtime, not a production tool executor:

- `AgentTaskQueue.submit` creates an in-memory task record, routes it to an agent definition, and calls its own synchronous `execute` method.
- `execute` assembles a context/result object with `execution: "runtime_ready"`; it does not dispatch to a real provider/tool side-effect executor or persist the task record in a durable task store.
- The only persistent side effect shown in this implementation is updating the local shared-context JSON file.
- The task dictionary and event bus are process-memory state and are lost on process restart.

Therefore WP-03 cannot be closed by adding a deduplication key to this placeholder queue. A real executor interface and operation-status contract must be defined first; until then, orchestration responses must not be represented as completed external research, code changes, provider calls, or other real-world side effects. The UI must label runtime/demo capability truthfully and keep unbound actions disabled.


## 9. Canonical unified installer clarification

The separate `research-os-windows-artifact.yml` workflow produces a Flutter-only component artifact; it is not the canonical install package. The canonical Phase-E distribution workflow stages the Research OS Flutter EXE, Owner Special compatibility EXE, Friend runtime, API source, bundled Python, both ServiceHosts, local service scripts, manifests and the Owner Special Platform Setup installer. The installer launches the main `app/research_os_flutter.exe` after installation.

The Phase-E Windows installer E2E is stronger than the five-second standalone artifact smoke test: it validates package hashes/provenance, installs the package, starts both Windows services, verifies Friend and API health (including `ui=true`), checks Friend memory persistence across service reinstall, verifies API PID/health stability, launches the Research OS EXE for five seconds, and uninstalls while checking services and ports are removed.

**Still not proven by that E2E:** an authenticated user login, real UI rendering/interaction on a clean machine, all navigation destinations in the installed EXE, API-backed product actions, live provider operation, iPhone/browser/VS Code journeys, or local service health on the user's own PC. The installed-app acceptance gate therefore remains open, but the unified installer does package the runtime dependencies required by its documented architecture.


### CI refresh — 2026-11-30

The follow-up WP-02 changes are now exercised by the exact-head API Spine workflow on `49c5a0f45469d43629c3ebf54cd4ef9fa10305a6`:

- Full Python API and OTP contract tests: PASS.
- Package Control Chromium E2E: PASS.
- Owner Special Flutter analyze/tests: PASS.
- Windows dynamic endpoint launcher syntax: PASS.
- Dedicated durable orchestration SQLite + PostgreSQL concurrency/fencing tests: PASS.

At the latest status refresh, 15 of 21 PR workflows had completed successfully, 0 had failed, and 6 remained pending/in progress. WP-02 therefore remains **CI PARTIALLY COMPLETE — FULL REQUIRED CHECK SET PENDING**. The source-audit fixes are not yet merged or accepted.


### WP-01 post-merge verification — 2026-11-30

PR #136 is merged. Its exact PR head `efcd1559fb70f2ac6f2a8ce2c846c6e34d24e23f` completed 22/22 workflows successfully (0 failed, 0 skipped, 0 pending). The main merge commit `0fd0874d8036663b8df41f314f111081a8230658` has the identical Git tree SHA `e628f2feb818a600cb95e062e15222e0349e42a8`, confirming the tested source tree is exactly what landed on main. WP-01 is therefore marked merged and post-merge tree-verified.


### Final Windows package E2E refresh — 2026-11-30

On PR #137 head `49c5a0f45469d43629c3ebf54cd4ef9fa10305a6`, the unified Windows distribution job has completed all substantive build and acceptance steps successfully:

- Research OS Flutter Windows build and Owner Special build — PASS.
- ServiceHosts and bundled runtime staging, API import smoke, manifest/package validation and canonical Platform ZIP — PASS.
- Owner Special Platform Setup.exe build — PASS.
- Installer clean install, Research OS API health (`status=ok`, `ui=true`), Friend health/provider, memory persistence across Friend service reinstall, API process/health stability, Research OS desktop process launch, clean uninstall and port/service cleanup — PASS.
- Authenticode signing — SKIPPED because this run was not explicitly authorized for signing; candidate remains unsigned and is not a signed release.
- Exact-head workflow status at refresh: 20/21 completed successfully, 0 failed, 1 workflow still running only the artifact-upload/finalization step.

This establishes the Windows installer E2E on the disposable CI runner. It does not establish a real authenticated user login or interactive UI journey on the user's PC. PR #137 remains Draft pending the final workflow terminal state, review, branch protection and merge authorization.


### Final exact-head CI result — 2026-11-30

PR #137 head `49c5a0f45469d43629c3ebf54cd4ef9fa10305a6` now has **21/21 workflow runs completed successfully, 0 failures, 0 pending**. The Windows unified distribution run completed its artifact upload/finalization after the installer E2E passed. This closes the exact-head CI gate for the current PR candidate; it does not replace independent review, enforced branch protection, merge authorization or post-merge verification.


## 10. Dedicated Flutter Windows component build — PR #138

PR #138 (`fix/research-os-flutter-windows-launch-acceptance`) adds a Windows-only workflow for `apps/research_os_flutter`. Its first exact-head attempt `518a379a14bd548b0e3e124b064ace8d5bc19950` passed dependency resolution, Flutter analyze and all 106 widget/regression tests, but failed at `flutter build windows` with `No Windows desktop project configured`. The workflow had attempted to build the repository checkout without a committed Windows runner.

The fix on head `8ed15d48ad9a888a969ff598ac112d1b8a3e9754` now prepares local path dependencies in an isolated workspace, bootstraps the Windows runner only in that workspace, applies/verifies Research OS product identity, enforces the lockfile, reruns analysis/tests/build, launches the EXE for a five-second process smoke test, stages the complete Release directory and uploads it. This PR is still Draft and the new exact-head CI result is pending; do not claim it passes until the Windows build, launch smoke and artifact upload are green.

This component artifact is distinct from the canonical Phase-E unified installer. PR #137's unified installer E2E has already passed 21/21 workflow runs, but neither PR establishes an interactive authenticated journey on the user's own PC.

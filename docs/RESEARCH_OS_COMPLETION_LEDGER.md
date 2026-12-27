# Research OS — Completion Ledger

**Ledger ID:** ROS-COMPLETION-2026-11-30  
**Repository:** `phakphum12345/Drive-letter`  
**Baseline branch:** `main`  
**Baseline SHA:** `287ae51172d23e196a0ca73b945481e26f089dd5`  
**Reviewed:** 2026-12-27  
**Disposition:** `IMPLEMENTATION IN PROGRESS — WINDOWS INSTALLER E2E PASSED — WP-04 MERGED - USER-PC INTERACTIVE ACCEPTANCE OPEN — NOT PRODUCTION READY`

This is the current status source of truth. Historical reports retain their original evidence and are not current acceptance records. A green workflow, generated EXE, service health response, or five-second process launch does not prove a complete authenticated user journey.

## 1. Mainline and merged work

| Item | State | Evidence |
|---|---|---|
| WP-01 owner isolation / lifecycle concurrency | **MERGED + POST-MERGE TREE VERIFIED** | PR #136 exact head passed 22/22 workflows; main merge tree matched tested tree |
| WP-02 durable orchestration claims and fencing | **MERGED + EXACT-HEAD CI VERIFIED** | PR #137 merged at `dee889105292aadc5bd83a08ede08a9d68395f66`; exact PR head `49c5a0f45469d43629c3ebf54cd4ef9fa10305a6` passed 21/21 workflows |
| Research OS Windows desktop component workflow | **MERGED + EXACT-HEAD CI VERIFIED** | PR #138 merged at `6ec0feed19f5ebe89ccab3a206aece3099faffa2`; exact head `8ed15d48ad9a888a969ff598ac112d1b8a3e9754` passed 25/25 workflows, including isolated Windows runner bootstrap, release build, five-second EXE launch smoke and artifact upload |
| Documentation reconciliation | In progress | This ledger supersedes the older stale snapshot in PR #139; PR #139 is being replaced because its base predates the two merges above |

## 2. Open work packages

| Work package | Current PR | State | Remaining acceptance |
|---|---|---|---|
| WP-03 executor idempotency and delayed callback reconciliation | [PR #171](https://github.com/phakphum12345/Drive-letter/pull/171) | Merged to main at `301d2d8cc6bd0f4d4771ca7addd194ea5d823851`; all 20 post-merge workflows passed | Downstream provider must enforce the same idempotency key for external exactly-once side effects; otherwise at-most-once plus reconciliation remains the guarantee |
| WP-04 authoritative per-step permission grants | [PR #172](https://github.com/phakphum12345/Drive-letter/pull/172) | Merged to main; exact-head CI passed 59 successful / 0 failing; owner UI verified present in main (permission-symbol parity with PR #174 head `5a7da96` across Flutter client, Agent Center page/test, web app.js/index.html and web contract test) | None for WP-04. PR #174 was closed unmerged because its content had already landed in main; cherry-pick replay of its 16 commits produced only empty/conflict-with-newer-HEAD results |
| WP-05 live two-principal OAuth staging | No implementation PR | Blocked on owner-provided staging | Approved OAuth test application and two independent staging principals; login/refresh/revoke and cross-tenant access matrix |

### WP-03 implementation snapshot

PR #171 is merged and now includes:
- Durable dispatch-intent, callback-inbox and callback-conflict tables.
- Stable owner/run/step/attempt/executor/operation idempotency key and immutable request fingerprint.
- Claim/fencing-validated `prepared → dispatching → accepted/completed/failed/reconciliation_required` transitions.
- AgentOrchestrator writes dispatch intent before invoking AgentTaskQueue and does not blindly retry an ambiguous dispatch.
- AgentTaskQueue rejects same-key/different-fingerprint submissions and deduplicates same-key submissions within one process.
- Signed callback ingress at `POST /v1/agents/orchestrations/callbacks`, using timestamped HMAC-SHA256, five-minute timestamp window, executor identity bound to the stored dispatch, and owner/run identity derived from the stored key rather than the callback body.
- Owner-authorized `POST /v1/agents/orchestrations/{run_id}/reconcile` applies only verified terminal callback evidence under a fresh claim and only while the exact same step attempt remains reconciliation-required.
- Focused tests cover dispatch state, duplicate key conflicts, stale claims, callback duplicates/conflicts/stale generations, forged owner fields and invalid signatures.

**WP-03 limitation:** the built-in AgentTaskQueue is an in-process runtime. Its in-memory dedupe map is not proof of cross-process or provider-side exactly-once execution. The durable intent prevents blind resubmission after restart; arbitrary external side effects still require the downstream executor/provider to enforce the same idempotency key at the actual side-effect boundary. Otherwise the safe behavior is at-most-once submission plus manual reconciliation.

Callback ingress is disabled unless `RESEARCH_OS_EXECUTOR_CALLBACK_SECRET` is configured with at least 32 characters. This PR does not create or write that secret.

### WP-04 implementation snapshot

PR #172 currently includes:
- Durable owner-scoped grant and append-only permission-audit tables.
- Immutable fingerprint binding owner, principal, session, run, step, attempt, executor, operation and canonical request payload.
- Pending/approved/denied/consumed lifecycle, bounded expiry, revocation and atomic one-time consumption.
- Consumption validates the active WP-02 claim and fencing generation and binds the grant to a WP-03 dispatch idempotency key.
- Focused tests cover default-deny, exact binding, one-time consumption, revocation, stale fencing, concurrency race and audit.

**WP-04 acceptance completed:** backend grant enforcement is wired to authenticated owner/session context and consumed before the WP-03 dispatch intent enters `dispatching`. Exact-head CI passed and the PR is merged. Public run/grant responses redact session IDs, dispatch keys and fencing tokens. Flutter/web owner UI is present in main.

## 3. Windows app and install acceptance

### Passed on disposable Windows CI

- Canonical Phase-E unified installer E2E on PR #137 passed the build/package/install/service/API/Friend/desktop-process/uninstall sequence.
- Research OS API health reported `status=ok` and `ui=true`; Friend health/provider and memory persistence across service reinstall passed.
- API process/health stability, desktop EXE process launch and service/port cleanup after uninstall passed.
- Dedicated Flutter Windows component workflow PR #138 passed 25/25 workflows. It bootstraps the Windows runner only in an isolated workspace, verifies Research OS product identity, builds Release, starts the EXE for five seconds, then uploads the component artifact.

### Still open on the user's actual PC

1. Real authenticated login and session restoration.
2. Interactive navigation and rendered UI verification in the installed app.
3. API-backed primary actions and real provider operation.
4. API-down, Friend-down, offline/reconnect, restart and clean shutdown behavior.
5. Browser, iPhone and VS Code journeys through the supported API boundary.

The Flutter-only component artifact is not the complete install package. The canonical Phase-E unified installer carries the API source, Friend runtime, bundled Python, ServiceHosts, scripts, manifests and installer. Keep these artifact types distinct.

The installed app has not been interactively verified on the user's PC. Do not claim the app is ready solely from CI process smoke tests.

## 4. Architecture and capability boundaries

- The canonical Flutter app source is `apps/research_os_flutter`; its navigation registry currently contains 19 destinations (indices 0–18).
- Keep standalone desktop-client mode separate from local all-in-one API + Friend runtime mode.
- Do not silently start network exposure when the user only wants a desktop client.
- Keep browser/iPhone/VS Code access supported; do not disable browser access to solve desktop packaging.
- The current AgentTaskQueue must be described as an in-process runtime until real provider/tool executor contracts and evidence exist.
- The current machine-function inventory baseline records 18 packages / 76 functions, 16 verified bindings, 1 partial binding and 59 unbound. Keep unbound mutations disabled until authorization, validation, audit, idempotency and executor contracts are implemented.

## 5. Historical documentation reconciliation

The following files now link readers to this ledger while preserving their original evidence:
- `docs/FINAL_REMAINING_GAP_REGISTER.md`
- `docs/FINAL_E2E_RELEASE_READINESS_REPORT.md`
- `current/RESEARCH_OS_AUTH_QR_DEVICE_UI_AUDIT.md`

The QR/device/UI audit remains dated 2026-10-19. Its historical count of 18 destinations is not silently rewritten; the current main navigation registry has 19. Historical PR #129 and earlier readiness reports are snapshots, not current mainline status.

The competing platform/UI architecture documents still need a formal decision and reconciliation before removing or duplicating a shell.

## 6. External owner actions — not performed

- Provision/approve two staging OAuth principals and test application for WP-05.
- Decide whether signing is required for this internal-only workflow and provide an approved trust/signing process if needed.
- Approve any hosted database, file storage, paid infrastructure, deployment, production data migration, service restart or secrets change.
- Verify/enable main-branch required-check and review enforcement in repository settings.

No production service, secret, OAuth credential, hosted database, deployment or production data was changed by the work recorded here.

## 7. Branch protection and merge governance

The GitHub rulesets listing returned an empty array. The branch-protection endpoint was not readable through the connected integration (HTTP 403), so branch-protection enforcement cannot be certified from this audit. Do not describe protection as enabled or disabled without an owner-side settings check. Do not bypass any protection or push directly to `main`.

## 8. Definition of complete

- [x] WP-01 merged and post-merge tree verified.
- [x] WP-02 merged; exact-head CI 21/21 passed.
- [x] Canonical Windows installer E2E passed on CI.
- [x] Dedicated Flutter Windows component build and five-second launch smoke passed on CI.
- [x] WP-03 merge and post-merge CI verified; downstream provider idempotency evidence remains a separate limitation.
- [x] WP-04 exact-head CI, merge, post-merge verification and owner UI accepted in main.
- [ ] WP-05 staging acceptance completed, or explicitly remains blocked by owner-provided identities.
- [ ] Canonical UI/runtime/install architecture reconciled.
- [ ] Installed-app authenticated interactive journey passes on a clean Windows PC.
- [ ] Browser/iPhone/VS Code client contracts and real API-backed actions verified.
- [ ] Data durability, backup/restore, worker deployment, observability, recovery and release evidence have explicit PASS/BLOCKED dispositions.
- [ ] Adversarial authorization tests, exact-head CI, provenance, runbooks and post-merge verification complete.

**Current decision:** `NOT READY FOR PRODUCTION OR USER-PC ACCEPTANCE`. WP-03 and WP-04 (backend and owner UI) are merged and verified in main. User-PC interactive acceptance and WP-05 staging remain open.


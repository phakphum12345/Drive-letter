# External Repository Assurance Adapter v1

- Contract: `REPOSITORY_ASSURANCE_BRIDGE_V1`.
- Implementation: `tools/aeos_external_repository_assurance.py`.
- Tests: `owner_special/tests/test_aeos_external_repository_assurance.py`.
- Status: deterministic, read-only evidence normalization; not a collector or certifier.

## Boundary

`normalize_github_actions_snapshot(...)` accepts an authorized caller-supplied GitHub Actions workflow-runs snapshot, an explicit repository identity, the expected full commit SHA, the policy-defined required workflow names, and a boolean indicating whether pagination is complete.

It performs no network calls, subprocess execution, local repository checkout, token lookup, filesystem writes, job creation, PR mutation or merge. The caller is responsible for fetching every API page through an authorized read-only GitHub connection and binding the response to the requested repository.

## Fail-closed semantics

- The repository must be `owner/name`; the expected and per-run commit IDs must be full 40-character SHAs.
- Each required workflow is pinned by both stable GitHub `workflow_id` and display name; matching by name alone is not sufficient. Each required workflow is pinned by stable GitHub `workflow_id` plus display name; matching by name alone is not sufficient. The latest run per required workflow and the explicitly requested GitHub event is selected by `run_number`, `run_attempt` and `run_id`. Runs from other events cannot satisfy or mask the requested event.
- A latest run on a different SHA is STALE; an older PASS cannot mask it.
- Missing required workflows or incomplete pagination produce INSUFFICIENT_EVIDENCE.
- Completed success is PASS; failure/cancelled/timed_out/action_required is FAIL; queued/running is PENDING; skipped is SKIPPED; stale is STALE; neutral or missing conclusion is non-PASS.
- Duplicate run IDs, malformed records, invalid repository names and invalid SHA values raise `ExternalAssuranceError`.
- The output digest is SHA-256 over the canonical envelope before the digest field is added. It is a deterministic content identifier, not a signature or proof of source authenticity.

## Example

```python
from tools.aeos_external_repository_assurance import normalize_github_actions_snapshot

evidence = normalize_github_actions_snapshot(
    repository_full_name="phakphum12345/phakphum-calendar",
    expected_sha="<full-40-character-commit-sha>",
    expected_event="pull_request",
    workflow_runs=all_pages["workflow_runs"],
    required_workflows=[\n        {"workflow_id": 123, "name": "Build Web"},\n        {"workflow_id": 456, "name": "Flutter Tests"},\n    ],
    complete_snapshot=all_pages["pagination_complete"],
)
if evidence["status"] != "PASS":
    raise RuntimeError(f"assurance_not_passed:{evidence['status']}")
```

The example workflow names are illustrative policy inputs; callers must use the actual required-workflow policy for the repository and event being evaluated.

## Ownership

Drive-letter owns assurance interpretation and normalized evidence. DCP JobStore remains the sole execution lifecycle authority. The external repository remains the source of truth for its code, PRs, reviews and CI. This adapter does not schedule or execute work and does not grant authority.

This is one concrete GitHub Actions evidence adapter. It does not imply that arbitrary external repository scanners, runtime observers, Laravel runners or independent certification are implemented.

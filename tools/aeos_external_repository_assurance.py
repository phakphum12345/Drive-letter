"""Read-only adapter for exact-SHA GitHub Actions evidence from external repositories."""
from __future__ import annotations
import hashlib
import json
import re
from typing import Any

SCHEMA = "REPOSITORY_ASSURANCE_BRIDGE_V1"
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
REPOSITORY_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
VALID_RUN_STATUSES = {"requested", "waiting", "pending", "queued", "in_progress", "completed"}
VALID_CONCLUSIONS = {"success", "failure", "cancelled", "skipped", "timed_out", "action_required", "neutral", "stale"}
TERMINAL_MAP = {
    "success": "PASS", "failure": "FAIL", "cancelled": "FAIL",
    "timed_out": "FAIL", "action_required": "FAIL", "skipped": "SKIPPED",
    "stale": "STALE", "neutral": "INSUFFICIENT_EVIDENCE",
}


class ExternalAssuranceError(ValueError):
    """The external repository evidence envelope is malformed or unsafe."""


def _required_text(value: Any, field: str, max_length: int = 200) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > max_length:
        raise ExternalAssuranceError(f"invalid_{field}")
    return value.strip()


def _positive_int(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ExternalAssuranceError(f"invalid_{field}")
    return value


def _normalize_run(run: Any, expected_sha: str) -> dict[str, Any]:
    if not isinstance(run, dict):
        raise ExternalAssuranceError("workflow_run_must_be_object")
    run_id = _positive_int(run.get("id"), "run_id")
    workflow_id = _positive_int(run.get("workflow_id"), "workflow_id")
    name = _required_text(run.get("name"), "workflow_name")
    head_sha = run.get("head_sha")
    if not isinstance(head_sha, str) or not SHA_RE.fullmatch(head_sha):
        raise ExternalAssuranceError("invalid_workflow_head_sha")
    status = _required_text(run.get("status"), "workflow_status", 32).lower()
    if status not in VALID_RUN_STATUSES:
        raise ExternalAssuranceError("unknown_workflow_status")
    conclusion = run.get("conclusion")
    if conclusion is not None:
        if not isinstance(conclusion, str) or conclusion.lower() not in VALID_CONCLUSIONS:
            raise ExternalAssuranceError("unknown_workflow_conclusion")
        conclusion = conclusion.lower()
    if status == "completed" and conclusion is None:
        result = "UNKNOWN"
    elif status != "completed":
        result = "PENDING"
    else:
        result = TERMINAL_MAP.get(conclusion, "UNKNOWN")
    run_number = _positive_int(run.get("run_number"), "run_number")
    run_attempt = run.get("run_attempt", 1)
    if isinstance(run_attempt, bool) or not isinstance(run_attempt, int) or run_attempt < 1:
        raise ExternalAssuranceError("invalid_run_attempt")
    event = _required_text(run.get("event"), "workflow_event", 64)
    if head_sha != expected_sha:
        result = "STALE"
    return {
        "workflow_id": workflow_id, "name": name, "run_id": run_id,
        "run_number": run_number, "run_attempt": run_attempt, "event": event,
        "head_sha": head_sha, "status": status, "conclusion": conclusion, "result": result,
    }


def normalize_github_actions_snapshot(
    *, repository_full_name: str, expected_sha: str, expected_event: str,
    workflow_runs: list[dict[str, Any]], required_workflows: list[dict[str, Any]],
    complete_snapshot: bool,
) -> dict[str, Any]:
    """Normalize fully paginated workflow evidence; partial or missing evidence never passes."""
    repository = _required_text(repository_full_name, "repository")
    if not REPOSITORY_RE.fullmatch(repository) or any(part in {".", ".."} for part in repository.split("/")):
        raise ExternalAssuranceError("invalid_repository")
    sha = expected_sha.lower() if isinstance(expected_sha, str) else ""
    if not SHA_RE.fullmatch(sha):
        raise ExternalAssuranceError("invalid_expected_sha")
    event_filter = _required_text(expected_event, "expected_event", 64)
    if not isinstance(workflow_runs, list):
        raise ExternalAssuranceError("workflow_runs_must_be_array")
    if not isinstance(required_workflows, list) or not required_workflows:
        raise ExternalAssuranceError("required_workflows_must_be_nonempty")
    required = []
    for policy in required_workflows:
        if not isinstance(policy, dict):
            raise ExternalAssuranceError("required_workflow_must_be_object")
        required.append({
            "workflow_id": _positive_int(policy.get("workflow_id"), "required_workflow_id"),
            "name": _required_text(policy.get("name"), "required_workflow_name"),
        })
    required_ids = [item["workflow_id"] for item in required]
    if len(set(required_ids)) != len(required_ids):
        raise ExternalAssuranceError("duplicate_required_workflow_id")
    required_by_id = {item["workflow_id"]: item for item in required}
    if not isinstance(complete_snapshot, bool):
        raise ExternalAssuranceError("complete_snapshot_must_be_boolean")

    normalized = [_normalize_run(item, sha) for item in workflow_runs]
    run_ids = [item["run_id"] for item in normalized]
    if len(set(run_ids)) != len(run_ids):
        raise ExternalAssuranceError("duplicate_workflow_run_id")

    latest: dict[int, dict[str, Any]] = {}
    for item in normalized:
        policy = required_by_id.get(item["workflow_id"])
        if item["event"] != event_filter or policy is None or item["name"] != policy["name"]:
            continue
        previous = latest.get(item["workflow_id"])
        order = (item["run_number"], item["run_attempt"], item["run_id"])
        if previous is None or order > (previous["run_number"], previous["run_attempt"], previous["run_id"]):
            latest[item["workflow_id"]] = item

    missing = [item for item in required if item["workflow_id"] not in latest]
    selected = [latest[item["workflow_id"]] for item in required if item["workflow_id"] in latest]
    results = [item["result"] for item in selected]
    if not complete_snapshot or missing:
        overall = "INSUFFICIENT_EVIDENCE"
    elif "FAIL" in results:
        overall = "FAIL"
    elif "STALE" in results:
        overall = "STALE"
    elif "PENDING" in results:
        overall = "PENDING"
    elif "UNKNOWN" in results:
        overall = "UNKNOWN"
    elif "SKIPPED" in results:
        overall = "SKIPPED"
    elif results and all(value == "PASS" for value in results):
        overall = "PASS"
    else:
        overall = "INSUFFICIENT_EVIDENCE"

    payload = {
        "schema": SCHEMA, "repository_full_name": repository, "source_sha": sha,
        "event": event_filter, "complete_snapshot": complete_snapshot, "required_workflows": sorted(required, key=lambda item: item["workflow_id"]),
        "missing_required_workflows": missing, "workflow_results": selected, "status": overall,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    payload["evidence_id"] = hashlib.sha256(canonical).hexdigest()
    return payload

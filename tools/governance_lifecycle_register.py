#!/usr/bin/env python3
"""Validate and render the Research OS governance lifecycle register.

The register is a descriptive governance/design artifact. It records ownership,
controls, evidence status, privacy boundaries and retirement procedures without
claiming legal certification, measured continuity values or completed drills.
"""
from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
REGISTER_PATH = "current/RESEARCH_OS_GOVERNANCE_LIFECYCLE_REGISTER.json"
DOC_PATH = "docs/RESEARCH_OS_GOVERNANCE_LIFECYCLE_REGISTER.md"

REQUIRED_DOMAINS = {
    1: "Product Strategy & Opportunity",
    3: "User Research & Human Factors",
    12: "Privacy, Legal, Safety & Compliance",
    22: "Analytics, Experimentation & Product Learning",
    23: "Business Continuity, Cost & Sustainability",
    24: "Retirement, Migration & End-of-Life",
    28: "Standards & Reference Frameworks",
    29: "Maintenance & Change Control",
}
RISK_CLASSES = {"LOW", "MEDIUM", "HIGH", "CRITICAL"}
EVIDENCE_STATUSES = {"IMPLEMENTED", "PARTIAL", "UNKNOWN", "BLOCKED", "DESIGN_ONLY"}
CLASSIFICATIONS = {"PUBLIC", "INTERNAL", "CONFIDENTIAL", "RESTRICTED", "LOCAL_ONLY", "UNKNOWN"}
RETENTION_STATUSES = {"DEFINED", "UNDEFINED", "UNKNOWN"}
BACKUP_INCLUSION = {"INCLUDED", "EXCLUDED", "UNKNOWN"}
APPLICABILITY = {"APPLICABLE", "PARTIAL", "NOT_APPLICABLE", "UNKNOWN"}
PROCEDURE_STATUSES = {"DESIGN_ONLY", "PARTIAL", "ACTIVE", "BLOCKED"}

REQUIRED_STORES = {
    "sessions_revocation",
    "oauth_state_tokens",
    "conversations",
    "workspaces_files",
    "checkpoints_jobs_leases_outbox",
    "friend_memory_evidence_learning_approvals_traces",
    "api_keys",
    "control_center_audit",
    "generated_artifacts_evidence",
    "analytics_events",
}
SECRET_STORES = {
    "sessions_revocation",
    "oauth_state_tokens",
    "friend_memory_evidence_learning_approvals_traces",
    "api_keys",
}
REQUIRED_RETIREMENT_PHASES = [
    "migration",
    "deprecation",
    "data_export",
    "deletion",
    "retirement",
    "end_of_life",
]
REQUIRED_METRICS = {"activation", "task_success", "retention"}
REQUIRED_PROHIBITED_FIELDS = {
    "raw_prompt",
    "raw_output",
    "secrets",
    "personal_data",
}


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _is_date(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _nonempty(value: Any) -> bool:
    if isinstance(value, str):
        return bool(value.strip()) and value.strip().upper() not in {"TBD", "TODO", "UNKNOWN"}
    if isinstance(value, list):
        return bool(value)
    return value is not None


def _refs_exist(root: Path, refs: Any, label: str, failures: list[str]) -> None:
    if not isinstance(refs, list) or not refs:
        failures.append(f"{label}:missing_refs")
        return
    for ref in refs:
        if not isinstance(ref, str) or not ref.strip():
            failures.append(f"{label}:invalid_ref")
        elif not (root / ref).exists():
            failures.append(f"{label}:missing_ref:{ref}")


def validate_register(data: Any, root: Path = ROOT) -> list[str]:
    failures: list[str] = []
    if not isinstance(data, dict):
        return ["register:not_an_object"]
    if data.get("register_id") != "research-os-governance-lifecycle-register-v1":
        failures.append("register_id")
    if data.get("status") != "ACTIVE":
        failures.append("status_not_active")
    reviewed_at = data.get("reviewed_at")
    if not _is_date(reviewed_at):
        failures.append("reviewed_at_invalid")
    next_review = data.get("next_review_due")
    if not _is_date(next_review):
        failures.append("next_review_due_invalid")
    elif _is_date(reviewed_at) and date.fromisoformat(str(next_review)) < date.fromisoformat(str(reviewed_at)):
        failures.append("next_review_before_reviewed_at")

    authority = data.get("authority", {})
    if not isinstance(authority, dict):
        failures.append("authority_missing")
    else:
        for key in ("may_execute", "may_authorize", "may_approve", "may_merge", "may_release"):
            if authority.get(key) is not False:
                failures.append(f"authority:{key}")
        if authority.get("legal_or_certification_claim") is not False:
            failures.append("authority:legal_or_certification_claim")
        if authority.get("release_authority") != "FINAL_GATE":
            failures.append("authority:release_authority")
    _refs_exist(root, data.get("source_refs"), "source_refs", failures)

    domains = data.get("domains", [])
    if not isinstance(domains, list):
        failures.append("domains_not_a_list")
        domains = []
    seen_domains: set[int] = set()
    for item in domains:
        if not isinstance(item, dict):
            failures.append("domain_not_an_object")
            continue
        did = item.get("domain_id")
        prefix = f"domain:{did}"
        if did not in REQUIRED_DOMAINS:
            failures.append(f"{prefix}:unexpected_domain")
            continue
        seen_domains.add(did)
        if item.get("name") != REQUIRED_DOMAINS[did]:
            failures.append(f"{prefix}:name_mismatch")
        if item.get("status") not in {"EXISTING", "PARTIAL", "UNKNOWN", "BLOCKED", "DESIGN_ONLY"}:
            failures.append(f"{prefix}:invalid_status")
        if item.get("risk") not in RISK_CLASSES:
            failures.append(f"{prefix}:invalid_risk")
        if not _nonempty(item.get("owner")):
            failures.append(f"{prefix}:missing_owner")
        if not _nonempty(item.get("control")):
            failures.append(f"{prefix}:missing_control")
        review = item.get("review_date")
        if not _is_date(review):
            failures.append(f"{prefix}:invalid_review_date")
        elif _is_date(reviewed_at) and date.fromisoformat(str(review)) < date.fromisoformat(str(reviewed_at)):
            failures.append(f"{prefix}:review_date_before_reviewed_at")
        _refs_exist(root, item.get("evidence"), f"{prefix}:evidence", failures)
        if item.get("evidence_status") not in EVIDENCE_STATUSES:
            failures.append(f"{prefix}:invalid_evidence_status")
    missing_domains = sorted(set(REQUIRED_DOMAINS) - seen_domains)
    if missing_domains:
        failures.append("domains_missing:" + ",".join(str(x) for x in missing_domains))

    outcomes = data.get("product_outcomes", {})
    if not isinstance(outcomes, dict):
        failures.append("product_outcomes_missing")
    else:
        if outcomes.get("validation_status") not in {"UNKNOWN", "PARTIAL", "VALIDATED"}:
            failures.append("product_outcomes:invalid_validation_status")
        if not _nonempty(outcomes.get("owner")):
            failures.append("product_outcomes:missing_owner")
        outcome_items = outcomes.get("outcomes", [])
        if not isinstance(outcome_items, list) or not outcome_items:
            failures.append("product_outcomes:no_outcomes")
        else:
            for outcome in outcome_items:
                oid = outcome.get("id", "?") if isinstance(outcome, dict) else "?"
                if not isinstance(outcome, dict):
                    failures.append("product_outcomes:invalid_outcome")
                    continue
                if not _nonempty(outcome.get("statement")):
                    failures.append(f"product_outcomes:{oid}:missing_statement")
                if not _nonempty(outcome.get("metric_ids")):
                    failures.append(f"product_outcomes:{oid}:missing_metric_ids")
                if outcome.get("evidence_status") not in EVIDENCE_STATUSES:
                    failures.append(f"product_outcomes:{oid}:invalid_evidence_status")
                if outcome.get("evidence_status") == "IMPLEMENTED" and not outcome.get("evidence"):
                    failures.append(f"product_outcomes:{oid}:implemented_without_evidence")
    research = data.get("user_research", {})
    if not isinstance(research, dict):
        failures.append("user_research_missing")
    else:
        if research.get("status") not in {"UNKNOWN", "PARTIAL", "COMPLETED"}:
            failures.append("user_research:invalid_status")
        if not _nonempty(research.get("owner")):
            failures.append("user_research:missing_owner")
        if not _nonempty(research.get("privacy_rule")):
            failures.append("user_research:missing_privacy_rule")
        if research.get("status") == "COMPLETED" and not research.get("evidence"):
            failures.append("user_research:completed_without_evidence")

    privacy = data.get("privacy_by_design", {})
    if not isinstance(privacy, dict):
        failures.append("privacy_by_design_missing")
    else:
        if privacy.get("status") not in {"DESIGN_ONLY", "PARTIAL", "ACTIVE"}:
            failures.append("privacy_by_design:invalid_status")
        if privacy.get("default_collection") not in {"DENY", "MINIMIZE"}:
            failures.append("privacy_by_design:default_collection")
        matrix = privacy.get("data_classification_retention_matrix", [])
        if not isinstance(matrix, list):
            failures.append("privacy_by_design:matrix_not_list")
            matrix = []
        seen_stores: set[str] = set()
        for store in matrix:
            if not isinstance(store, dict):
                failures.append("privacy_by_design:store_not_object")
                continue
            sid = store.get("store_id")
            prefix = f"store:{sid}"
            if not isinstance(sid, str) or not sid:
                failures.append("store:missing_id")
                continue
            seen_stores.add(sid)
            if not _nonempty(store.get("owner")):
                failures.append(f"{prefix}:missing_owner")
            if store.get("classification") not in CLASSIFICATIONS:
                failures.append(f"{prefix}:invalid_classification")
            if not _nonempty(store.get("purpose")):
                failures.append(f"{prefix}:missing_purpose")
            if store.get("retention_status") not in RETENTION_STATUSES:
                failures.append(f"{prefix}:invalid_retention_status")
            if not _nonempty(store.get("retention_policy")):
                failures.append(f"{prefix}:missing_retention_policy")
            if not _nonempty(store.get("encryption_at_rest")):
                failures.append(f"{prefix}:missing_encryption_at_rest")
            if store.get("backup_inclusion") not in BACKUP_INCLUSION:
                failures.append(f"{prefix}:invalid_backup_inclusion")
            if not _nonempty(store.get("export_path")):
                failures.append(f"{prefix}:missing_export_path")
            if not _nonempty(store.get("deletion_path")):
                failures.append(f"{prefix}:missing_deletion_path")
            if store.get("evidence_status") not in EVIDENCE_STATUSES:
                failures.append(f"{prefix}:invalid_evidence_status")
            _refs_exist(root, store.get("source_refs"), f"{prefix}:source_refs", failures)
            if sid in SECRET_STORES:
                if store.get("backup_inclusion") != "EXCLUDED":
                    failures.append(f"{prefix}:secret_not_excluded_from_generic_backup")
                if store.get("exclude_from_generic_unencrypted_backup") is not True:
                    failures.append(f"{prefix}:missing_backup_exclusion_flag")
        missing_stores = sorted(REQUIRED_STORES - seen_stores)
        if missing_stores:
            failures.append("stores_missing:" + ",".join(missing_stores))

    jurisdictions = data.get("jurisdiction_obligations", [])
    if not isinstance(jurisdictions, list) or not jurisdictions:
        failures.append("jurisdiction_obligations_missing")
        jurisdictions = []
    for item in jurisdictions:
        if not isinstance(item, dict):
            failures.append("jurisdiction:not_an_object")
            continue
        jid = item.get("id", "?")
        prefix = f"jurisdiction:{jid}"
        if not _nonempty(item.get("jurisdiction")):
            failures.append(f"{prefix}:missing_jurisdiction")
        if not _nonempty(item.get("obligations")):
            failures.append(f"{prefix}:missing_obligations")
        if item.get("applicability") not in APPLICABILITY:
            failures.append(f"{prefix}:invalid_applicability")
        if not _nonempty(item.get("owner")):
            failures.append(f"{prefix}:missing_owner")
        if not _nonempty(item.get("controls")):
            failures.append(f"{prefix}:missing_controls")
        if item.get("certification_claim") != "NONE":
            failures.append(f"{prefix}:certification_claim")
        if item.get("legal_review") != "NOT_PROVIDED":
            failures.append(f"{prefix}:unsupported_legal_review")
        if item.get("applicability") == "NOT_APPLICABLE" and not _nonempty(item.get("non_applicability_rationale")):
            failures.append(f"{prefix}:missing_non_applicability_rationale")
        _refs_exist(root, item.get("evidence"), f"{prefix}:evidence", failures)

    analytics = data.get("analytics", {})
    if not isinstance(analytics, dict):
        failures.append("analytics_missing")
    else:
        if analytics.get("status") not in {"DESIGN_ONLY", "PARTIAL", "ACTIVE"}:
            failures.append("analytics:invalid_status")
        minimization = analytics.get("data_minimization", {})
        if not isinstance(minimization, dict):
            failures.append("analytics:data_minimization_missing")
        else:
            if not _nonempty(minimization.get("allowed_event_fields")):
                failures.append("analytics:missing_allowed_fields")
            prohibited = set(minimization.get("prohibited_fields", []))
            missing_prohibited = sorted(REQUIRED_PROHIBITED_FIELDS - prohibited)
            if missing_prohibited:
                failures.append("analytics:prohibited_fields_missing:" + ",".join(missing_prohibited))
            if minimization.get("raw_prompt_or_output_allowed") is not False:
                failures.append("analytics:raw_prompt_or_output_allowed")
            threshold = minimization.get("aggregation_threshold")
            if not isinstance(threshold, int) or threshold < 5:
                failures.append("analytics:aggregation_threshold")
            if minimization.get("no_reidentification") is not True:
                failures.append("analytics:no_reidentification")
        metrics = analytics.get("metrics", [])
        if not isinstance(metrics, list):
            failures.append("analytics:metrics_not_list")
            metrics = []
        seen_metrics: set[str] = set()
        prohibited = set((minimization or {}).get("prohibited_fields", []))
        allowed_event_fields = set((minimization or {}).get("allowed_event_fields", []))
        for metric in metrics:
            if not isinstance(metric, dict):
                failures.append("analytics:metric_not_object")
                continue
            mid = metric.get("id", "?")
            seen_metrics.add(str(mid))
            prefix = f"metric:{mid}"
            if not _nonempty(metric.get("definition")):
                failures.append(f"{prefix}:missing_definition")
            if not _nonempty(metric.get("purpose")):
                failures.append(f"{prefix}:missing_purpose")
            if not _nonempty(metric.get("owner")):
                failures.append(f"{prefix}:missing_owner")
            if metric.get("evidence_status") not in EVIDENCE_STATUSES:
                failures.append(f"{prefix}:invalid_evidence_status")
            fields = metric.get("allowed_fields", [])
            if not isinstance(fields, list) or not fields:
                failures.append(f"{prefix}:missing_allowed_fields")
            else:
                if any(field in prohibited for field in fields):
                    failures.append(f"{prefix}:prohibited_field_used")
                if any(field not in allowed_event_fields for field in fields):
                    failures.append(f"{prefix}:field_not_in_allowlist")
        missing_metrics = sorted(REQUIRED_METRICS - seen_metrics)
        if missing_metrics:
            failures.append("analytics:metrics_missing:" + ",".join(missing_metrics))
        experiments = analytics.get("experiments", {})
        if not isinstance(experiments, dict):
            failures.append("analytics:experiments_missing")
        else:
            if experiments.get("status") not in {"NOT_AUTHORIZED", "DESIGN_ONLY"}:
                failures.append("analytics:experiments_not_fail_closed")
            rules = experiments.get("rules", [])
            if not isinstance(rules, list) or not rules:
                failures.append("analytics:experiment_rules_missing")
            else:
                joined = " ".join(str(rule).lower() for rule in rules)
                for needle in ("prompt", "secret", "personal", "approval"):
                    if needle not in joined:
                        failures.append(f"analytics:experiment_rule_missing:{needle}")
            if not _nonempty(experiments.get("owner")):
                failures.append("analytics:experiments_missing_owner")

    continuity = data.get("continuity", {})
    if not isinstance(continuity, dict):
        failures.append("continuity_missing")
    else:
        objectives = continuity.get("objectives", {})
        if not isinstance(objectives, dict):
            failures.append("continuity:objectives_missing")
        else:
            measured = objectives.get("measured")
            if not isinstance(measured, bool):
                failures.append("continuity:measured_not_boolean")
            statuses = {objectives.get("rpo_status"), objectives.get("rto_status")}
            if measured is True:
                if not objectives.get("evidence"):
                    failures.append("continuity:measured_without_evidence")
                if "UNKNOWN" in statuses:
                    failures.append("continuity:measured_but_unknown_status")
            else:
                if not statuses <= {"UNKNOWN", "BLOCKED", "NOT_MEASURED"}:
                    failures.append("continuity:unmeasured_status_claim")
                if objectives.get("values") not in ({}, None):
                    failures.append("continuity:unmeasured_values_present")
        cost = continuity.get("cost_envelope", {})
        if not isinstance(cost, dict):
            failures.append("continuity:cost_envelope_missing")
        else:
            if not _nonempty(cost.get("owner")):
                failures.append("continuity:cost_missing_owner")
            if cost.get("measured") is not False:
                failures.append("continuity:cost_claimed_measured")
            if cost.get("monthly_ceiling") is not None:
                failures.append("continuity:unmeasured_cost_ceiling")
            if cost.get("status") not in {"UNKNOWN", "BLOCKED", "NOT_MEASURED"}:
                failures.append("continuity:cost_status_claim")
        for key in ("business_continuity", "ownership_support"):
            block = continuity.get(key, {})
            if not isinstance(block, dict):
                failures.append(f"continuity:{key}_missing")
                continue
            if not _nonempty(block.get("owner")):
                failures.append(f"continuity:{key}_missing_owner")
            if not _is_date(block.get("review_date")):
                failures.append(f"continuity:{key}_invalid_review_date")
            if block.get("evidence_status") not in EVIDENCE_STATUSES:
                failures.append(f"continuity:{key}_invalid_evidence_status")
        incident = continuity.get("incident_exercise", {})
        if not isinstance(incident, dict):
            failures.append("continuity:incident_exercise_missing")
        else:
            if not _nonempty(incident.get("owner")):
                failures.append("continuity:incident_missing_owner")
            if incident.get("status") not in {"NOT_RUN", "SCHEDULED", "COMPLETED"}:
                failures.append("continuity:incident_invalid_status")
            if not _is_date(incident.get("next_exercise_due")):
                failures.append("continuity:incident_invalid_next_date")
            if incident.get("status") == "COMPLETED":
                if not _is_date(incident.get("last_exercise")):
                    failures.append("continuity:incident_completed_without_date")
                if not incident.get("evidence"):
                    failures.append("continuity:incident_completed_without_evidence")
            _refs_exist(root, incident.get("runbook_refs"), "continuity:incident:runbook_refs", failures)

    retirement = data.get("retirement", {})
    if not isinstance(retirement, dict):
        failures.append("retirement_missing")
    else:
        if retirement.get("status") not in {"DESIGN_ONLY", "PARTIAL", "ACTIVE", "BLOCKED"}:
            failures.append("retirement:invalid_status")
        if retirement.get("preserve_user_data") is not True:
            failures.append("retirement:preserve_user_data")
        if retirement.get("export_before_delete") is not True:
            failures.append("retirement:export_before_delete")
        if not _nonempty(retirement.get("secure_decommissioning")):
            failures.append("retirement:missing_secure_decommissioning")
        approved = retirement.get("approved_deletions")
        if not isinstance(approved, int) or approved < 0:
            failures.append("retirement:invalid_approved_deletions")
        elif approved > 0 and not retirement.get("approved_deletion_evidence"):
            failures.append("retirement:approved_deletions_without_evidence")
        _refs_exist(root, retirement.get("candidate_source_refs"), "retirement:candidate_source_refs", failures)
        procedures = retirement.get("procedures", [])
        if not isinstance(procedures, list):
            failures.append("retirement:procedures_not_list")
            procedures = []
        seen_phases: set[str] = set()
        for procedure in procedures:
            if not isinstance(procedure, dict):
                failures.append("retirement:procedure_not_object")
                continue
            phase = procedure.get("phase")
            seen_phases.add(str(phase))
            prefix = f"retirement:{phase}"
            if phase not in REQUIRED_RETIREMENT_PHASES:
                failures.append(f"{prefix}:unexpected_phase")
                continue
            if not _nonempty(procedure.get("owner")):
                failures.append(f"{prefix}:missing_owner")
            if procedure.get("status") not in PROCEDURE_STATUSES:
                failures.append(f"{prefix}:invalid_status")
            if not _nonempty(procedure.get("steps")):
                failures.append(f"{prefix}:missing_steps")
            if not _nonempty(procedure.get("rollback")):
                failures.append(f"{prefix}:missing_rollback")
            if not _is_date(procedure.get("review_date")):
                failures.append(f"{prefix}:invalid_review_date")
            if procedure.get("evidence_status") not in EVIDENCE_STATUSES:
                failures.append(f"{prefix}:invalid_evidence_status")
            if procedure.get("evidence_status") == "IMPLEMENTED" and not procedure.get("evidence"):
                failures.append(f"{prefix}:implemented_without_evidence")
            if procedure.get("evidence"):
                _refs_exist(root, procedure.get("evidence"), f"{prefix}:evidence", failures)
        missing_phases = [p for p in REQUIRED_RETIREMENT_PHASES if p not in seen_phases]
        if missing_phases:
            failures.append("retirement:phases_missing:" + ",".join(missing_phases))

    standards = data.get("standards_mapping", [])
    if not isinstance(standards, list) or len(standards) < 5:
        failures.append("standards_mapping_too_small")
        standards = standards if isinstance(standards, list) else []
    not_applicable_count = 0
    for item in standards:
        if not isinstance(item, dict):
            failures.append("standards:not_an_object")
            continue
        sid = item.get("id", "?")
        prefix = f"standard:{sid}"
        if not _nonempty(item.get("standard")):
            failures.append(f"{prefix}:missing_standard")
        if item.get("applicability") not in APPLICABILITY:
            failures.append(f"{prefix}:invalid_applicability")
        if not _nonempty(item.get("owner")):
            failures.append(f"{prefix}:missing_owner")
        if not _nonempty(item.get("rationale")):
            failures.append(f"{prefix}:missing_rationale")
        if not _nonempty(item.get("controls")):
            failures.append(f"{prefix}:missing_controls")
        if item.get("conformance_claim") != "NONE":
            failures.append(f"{prefix}:conformance_claim")
        if item.get("applicability") == "NOT_APPLICABLE":
            not_applicable_count += 1
            if not _nonempty(item.get("non_applicability_rationale")):
                failures.append(f"{prefix}:missing_non_applicability_rationale")
        _refs_exist(root, item.get("evidence"), f"{prefix}:evidence", failures)
    if not_applicable_count == 0:
        failures.append("standards:no_explicit_non_applicability")

    maintenance = data.get("maintenance_change_control", {})
    if not isinstance(maintenance, dict):
        failures.append("maintenance_change_control_missing")
    else:
        if not _nonempty(maintenance.get("owner")):
            failures.append("maintenance:missing_owner")
        if not _is_date(maintenance.get("review_date")):
            failures.append("maintenance:invalid_review_date")
        if not _nonempty(maintenance.get("incident_change_rules")):
            failures.append("maintenance:missing_incident_change_rules")
        change_ref = maintenance.get("change_control_ref")
        if not isinstance(change_ref, str) or not (root / change_ref).is_file():
            failures.append("maintenance:missing_change_control_ref")
        _refs_exist(root, maintenance.get("evidence"), "maintenance:evidence", failures)

    return failures


def render_markdown(data: dict[str, Any]) -> str:
    lines: list[str] = []
    ap = lines.append
    ap("# Research OS Governance Lifecycle Register")
    ap("")
    ap(f"- Register ID: `{data['register_id']}`")
    ap(f"- Version: `{data['version']}`")
    ap(f"- Status: `{data['status']}`")
    ap(f"- Reviewed at: `{data['reviewed_at']}`")
    ap(f"- Next review due: `{data['next_review_due']}`")
    ap(f"- Review cycle: `{data['review_cycle']}`")
    ap("")
    ap(data.get("baseline_note", ""))
    ap("")
    ap("## Authority")
    ap("")
    authority = data.get("authority", {})
    ap(f"- Mode: `{authority.get('mode', '')}`")
    ap(f"- Release authority: `{authority.get('release_authority', '')}`")
    ap(f"- May execute/authorize/approve/merge/release: `{authority.get('may_execute')}` / `{authority.get('may_authorize')}` / `{authority.get('may_approve')}` / `{authority.get('may_merge')}` / `{authority.get('may_release')}`")
    ap(f"- Legal or certification claim: `{authority.get('legal_or_certification_claim')}`")
    ap("")
    ap("Source references:")
    for ref in data.get("source_refs", []):
        ap(f"- `{ref}`")
    ap("")
    ap("## Domain Ownership, Risk and Controls")
    ap("")
    ap("| Domain | Status | Risk | Accountable owner | Control | Evidence status | Review date | Evidence |")
    ap("|---|---|---|---|---|---|---|---|")
    for item in data.get("domains", []):
        evidence = ", ".join(f"`{ref}`" for ref in item.get("evidence", []))
        ap(f"| {item['domain_id']}. {item['name']} | {item['status']} | {item['risk']} | {item['owner']} | {item['control']} | {item['evidence_status']} | {item['review_date']} | {evidence} |")
    ap("")
    ap("## Product Outcomes and User Research")
    ap("")
    outcomes = data.get("product_outcomes", {})
    ap(f"- Outcome validation status: `{outcomes.get('validation_status')}`")
    ap(f"- Accountable owner: {outcomes.get('owner')}")
    ap("")
    ap("| Outcome | Statement | Metric IDs | Evidence status | Evidence |")
    ap("|---|---|---|---|---|")
    for outcome in outcomes.get("outcomes", []):
        evidence = ", ".join(f"`{ref}`" for ref in outcome.get("evidence", [])) or "None recorded"
        ap(f"| {outcome['id']} | {outcome['statement']} | {', '.join(outcome.get('metric_ids', []))} | {outcome['evidence_status']} | {evidence} |")
    ap("")
    research = data.get("user_research", {})
    ap(f"- User research status: `{research.get('status')}`")
    ap(f"- Accountable owner: {research.get('owner')}")
    ap(f"- Privacy rule: {research.get('privacy_rule')}")
    ap("")
    ap("## Privacy-by-Design and Data Classification / Retention Matrix")
    ap("")
    privacy = data.get("privacy_by_design", {})
    ap(f"- Status: `{privacy.get('status')}`")
    ap(f"- Default collection: `{privacy.get('default_collection')}`")
    ap(f"- Collection rule: {privacy.get('collection_rule')}")
    ap("")
    ap("| Store | Owner | Classification | Purpose | Retention | Encryption at rest | Generic backup | Export | Deletion | Evidence status | Source refs |")
    ap("|---|---|---|---|---|---|---|---|---|---|---|")
    for store in privacy.get("data_classification_retention_matrix", []):
        refs = ", ".join(f"`{ref}`" for ref in store.get("source_refs", []))
        ap(f"| `{store['store_id']}` | {store['owner']} | {store['classification']} | {store['purpose']} | {store['retention_status']}: {store['retention_policy']} | {store['encryption_at_rest']} | {store['backup_inclusion']} | {store['export_path']} | {store['deletion_path']} | {store['evidence_status']} | {refs} |")
    ap("")
    ap("## Jurisdiction and Legal Obligations")
    ap("")
    ap("This is an applicability register only. It is not legal advice and makes no certification claim. Legal applicability remains `NOT_PROVIDED` until the accountable owner records a reviewed decision.")
    ap("")
    ap("| ID | Jurisdiction | Obligations | Applicability | Owner | Controls | Legal review | Certification claim | Evidence |")
    ap("|---|---|---|---|---|---|---|---|---|")
    for item in data.get("jurisdiction_obligations", []):
        evidence = ", ".join(f"`{ref}`" for ref in item.get("evidence", []))
        ap(f"| {item['id']} | {item['jurisdiction']} | {item['obligations']} | {item['applicability']} | {item['owner']} | {item['controls']} | {item['legal_review']} | {item['certification_claim']} | {evidence} |")
    ap("")
    ap("## Analytics and Experimentation Boundaries")
    ap("")
    analytics = data.get("analytics", {})
    ap(f"- Status: `{analytics.get('status')}`")
    minimization = analytics.get("data_minimization", {})
    ap(f"- Allowed event fields: {', '.join(f'`{x}`' for x in minimization.get('allowed_event_fields', []))}")
    ap(f"- Prohibited fields: {', '.join(f'`{x}`' for x in minimization.get('prohibited_fields', []))}")
    ap(f"- Raw prompt or output allowed: `{minimization.get('raw_prompt_or_output_allowed')}`")
    ap(f"- Aggregation threshold: `{minimization.get('aggregation_threshold')}`")
    ap(f"- No re-identification: `{minimization.get('no_reidentification')}`")
    ap("")
    ap("| Metric | Definition | Purpose | Owner | Allowed fields | Evidence status |")
    ap("|---|---|---|---|---|---|")
    for metric in analytics.get("metrics", []):
        ap(f"| `{metric['id']}` | {metric['definition']} | {metric['purpose']} | {metric['owner']} | {', '.join(f'`{x}`' for x in metric.get('allowed_fields', []))} | {metric['evidence_status']} |")
    ap("")
    experiments = analytics.get("experiments", {})
    ap(f"- Experiment status: `{experiments.get('status')}`")
    ap(f"- Experiment owner: {experiments.get('owner')}")
    for rule in experiments.get("rules", []):
        ap(f"- Rule: {rule}")
    ap("")
    ap("## Continuity, Cost, Ownership, Support and Incident Exercise")
    ap("")
    continuity = data.get("continuity", {})
    objectives = continuity.get("objectives", {})
    ap(f"- RPO status: `{objectives.get('rpo_status')}`; RTO status: `{objectives.get('rto_status')}`; measured: `{objectives.get('measured')}`")
    ap(f"- Measurement rule: {objectives.get('measurement_rule')}")
    cost = continuity.get("cost_envelope", {})
    ap(f"- Cost envelope status: `{cost.get('status')}`; measured: `{cost.get('measured')}`; currency: `{cost.get('currency')}`; monthly ceiling: `{cost.get('monthly_ceiling')}`")
    ap(f"- Cost owner: {cost.get('owner')}. {cost.get('notes', '')}")
    for key, label in (("business_continuity", "Business continuity"), ("ownership_support", "Ownership and support")):
        block = continuity.get(key, {})
        ap(f"- {label}: owner {block.get('owner')}; status `{block.get('evidence_status')}`; review date `{block.get('review_date')}`")
    incident = continuity.get("incident_exercise", {})
    ap(f"- Incident exercise: status `{incident.get('status')}`; owner {incident.get('owner')}; last exercise `{incident.get('last_exercise')}`; next due `{incident.get('next_exercise_due')}`")
    ap(f"- Incident runbooks: {', '.join(f'`{x}`' for x in incident.get('runbook_refs', []))}")
    ap("")
    ap("## Migration, Deprecation, Export, Deletion, Retirement and End-of-Life")
    ap("")
    retirement = data.get("retirement", {})
    ap(f"- Status: `{retirement.get('status')}`")
    ap(f"- Preserve user data: `{retirement.get('preserve_user_data')}`")
    ap(f"- Export before delete: `{retirement.get('export_before_delete')}`")
    ap(f"- Approved deletions: `{retirement.get('approved_deletions')}`")
    for step in retirement.get("secure_decommissioning", []):
        ap(f"- Secure decommissioning: {step}")
    ap("")
    ap("| Phase | Owner | Status | Steps | Rollback | Evidence status | Review date | Evidence |")
    ap("|---|---|---|---|---|---|---|---|")
    for procedure in retirement.get("procedures", []):
        steps = "; ".join(procedure.get("steps", []))
        evidence = ", ".join(f"`{ref}`" for ref in procedure.get("evidence", [])) or "None recorded"
        ap(f"| `{procedure['phase']}` | {procedure['owner']} | {procedure['status']} | {steps} | {procedure['rollback']} | {procedure['evidence_status']} | {procedure['review_date']} | {evidence} |")
    ap("")
    ap("## Standards and Reference Frameworks Mapping")
    ap("")
    ap("No conformance or certification claim is made. `NOT_APPLICABLE` entries include an explicit rationale.")
    ap("")
    ap("| ID | Standard | Applicability | Owner | Rationale | Controls | Evidence | Conformance claim | Non-applicability rationale |")
    ap("|---|---|---|---|---|---|---|---|---|")
    for item in data.get("standards_mapping", []):
        evidence = ", ".join(f"`{ref}`" for ref in item.get("evidence", []))
        ap(f"| {item['id']} | {item['standard']} | {item['applicability']} | {item['owner']} | {item['rationale']} | {item['controls']} | {evidence} | {item['conformance_claim']} | {item.get('non_applicability_rationale') or 'N/A'} |")
    ap("")
    ap("## Maintenance and Change Control")
    ap("")
    maintenance = data.get("maintenance_change_control", {})
    ap(f"- Accountable owner: {maintenance.get('owner')}")
    ap(f"- Review date: `{maintenance.get('review_date')}`")
    ap(f"- Change control reference: `{maintenance.get('change_control_ref')}`")
    for rule in maintenance.get("incident_change_rules", []):
        ap(f"- Rule: {rule}")
    ap(f"- Evidence: {', '.join(f'`{ref}`' for ref in maintenance.get('evidence', []))}")
    ap("")
    return "\n".join(lines).rstrip() + "\n"


def load_register(root: Path = ROOT) -> dict[str, Any]:
    return _load_json(root / REGISTER_PATH)


def validate_governance_lifecycle(root: Path = ROOT) -> list[str]:
    failures: list[str] = []
    register_file = root / REGISTER_PATH
    if not register_file.is_file():
        return ["governance_lifecycle:missing_register"]
    try:
        data = _load_json(register_file)
    except Exception as exc:
        return [f"governance_lifecycle:invalid_json:{exc}"]
    failures.extend(f"governance_lifecycle:{item}" for item in validate_register(data, root))
    doc_file = root / DOC_PATH
    if not doc_file.is_file():
        failures.append("governance_lifecycle:missing_document")
    else:
        expected = render_markdown(data)
        actual = doc_file.read_text(encoding="utf-8").replace("\r\n", "\n")
        if actual != expected:
            failures.append("governance_lifecycle:document_out_of_sync")
    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write-doc", action="store_true", help="Regenerate the Markdown register from JSON.")
    parser.add_argument("--json", action="store_true", help="Print validation result as JSON.")
    parser.add_argument("--validate", action="store_true", help="Validate the register and document.")
    args = parser.parse_args()
    root = ROOT
    if args.write_doc:
        data = load_register(root)
        (root / DOC_PATH).write_text(render_markdown(data), encoding="utf-8", newline="\n")
    failures = validate_governance_lifecycle(root)
    if args.json:
        print(json.dumps({"ok": not failures, "failures": failures}, indent=2, sort_keys=True))
    else:
        if failures:
            print("GOVERNANCE_LIFECYCLE_REGISTER=FAIL")
            for item in failures:
                print(item)
        else:
            print("GOVERNANCE_LIFECYCLE_REGISTER=PASS")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())

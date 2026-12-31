#!/usr/bin/env python3
"""Read-only validator for the Research OS shared-resource registry.

Checks ownership fields, source paths, app-shell boundaries, Local/Cloud
capability dispositions and the migration/reconciliation plan. It never
mutates files, data, branches or authority.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
REGISTRY_PATH = "current/RESEARCH_OS_SHARED_RESOURCE_REGISTRY.json"
SCHEMA = "research-os.shared-resource-registry.v1"
REQUIRED_RESOURCE_IDS = {
    "identity_session_tenant",
    "policy_permission_grants",
    "durable_orchestration",
    "cloud_persistence",
    "worker_local_agent",
    "owner_friend_runtime",
    "provider_registry",
    "audit_evidence",
    "api_management",
    "canonical_clients_design",
    "mcp_read_only",
    "observability",
    "release_provenance",
    "execution_queue",
    "plugin_marketplace",
    "external_agent_api",
}
REQUIRED_TEXT_FIELDS = (
    "id",
    "name",
    "owner",
    "authority",
    "canonical_interface",
    "data_authority",
    "maturity",
    "lifecycle",
    "auth_policy",
    "audit",
    "idempotency",
    "observability",
)
REQUIRED_LIST_FIELDS = (
    "source_of_truth_paths",
    "shared_across",
    "must_not_duplicate",
    "gaps",
    "deployment_profiles",
)
LIFECYCLES = {"ACTIVE", "PARTIAL", "PROPOSED", "BLOCKED", "DEPRECATED", "RETIRED"}
CAPABILITY_STATUSES = {"supported", "disabled", "inspection_only", "blocked"}
SHELL_ROLES = {
    "canonical_product_surface",
    "canonical_owner_shell",
    "compatibility_surface",
    "separate_browser_client",
    "separate_developer_surface",
    "platform_adapter_application",
    "build_utility",
}
REQUIRED_SHELL_ROLES = {
    "apps/research_os_flutter": "canonical_product_surface",
    "owner_special/flutter_app": "canonical_owner_shell",
    "v3/flutter_app": "compatibility_surface",
    "apps/research_os_web": "separate_browser_client",
}
REQUIRED_SHELL_PATHS = set(REQUIRED_SHELL_ROLES) | {
    "apps/research_os_developer",
    "apps/research_os_laravel",
    "apps/research_os_code_signing",
}
PLAN_STATUSES = {"planned", "in_progress", "complete"}
REQUIRED_CONTRACTS = {
    "architecture_completeness",
    "flutter_convergence_map",
    "architecture_decision_record",
    "validator",
}


def load_registry(root: Path) -> dict[str, Any]:
    path = root / REGISTRY_PATH
    return json.loads(path.read_text(encoding="utf-8"))


def _exists(root: Path, relative: str) -> bool:
    return isinstance(relative, str) and bool(relative) and (root / relative).exists()


def _nonempty_string(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _nonempty_string_list(value: Any) -> bool:
    return (
        isinstance(value, list)
        and bool(value)
        and all(_nonempty_string(item) for item in value)
    )


def validate_registry_data(data: dict[str, Any], root: Path) -> dict[str, Any]:
    errors: list[str] = []
    if not isinstance(data, dict):
        return {"status": "FAIL", "errors": ["registry root must be an object"]}

    if data.get("schema") != SCHEMA:
        errors.append(f"schema must be {SCHEMA}")
    if not _nonempty_string(data.get("decision_status")):
        errors.append("decision_status is required")

    modes = data.get("modes")
    mode_names = set(modes) if isinstance(modes, dict) else set()
    if mode_names != {"local", "cloud", "hybrid"}:
        errors.append("modes must declare local, cloud and hybrid")

    contracts = data.get("canonical_contracts")
    if not isinstance(contracts, dict):
        errors.append("canonical_contracts must be an object")
        contracts = {}
    for key in sorted(REQUIRED_CONTRACTS):
        relative = contracts.get(key)
        if not _exists(root, relative):
            errors.append(f"canonical_contracts.{key} path missing: {relative!r}")

    resources = data.get("resources")
    if not isinstance(resources, list) or not resources:
        errors.append("resources must be a non-empty list")
        resources = []
    ids: list[str] = []
    for index, resource in enumerate(resources):
        if not isinstance(resource, dict):
            errors.append(f"resources[{index}] must be an object")
            continue
        rid = resource.get("id")
        if not _nonempty_string(rid):
            errors.append(f"resources[{index}].id is required")
            continue
        ids.append(rid)
        for field in REQUIRED_TEXT_FIELDS:
            if not _nonempty_string(resource.get(field)):
                errors.append(f"{rid}.{field} must be a non-empty string")
        for field in REQUIRED_LIST_FIELDS:
            if not _nonempty_string_list(resource.get(field)):
                errors.append(f"{rid}.{field} must be a non-empty string list")
        dependencies = resource.get("dependencies")
        if not isinstance(dependencies, list) or not all(_nonempty_string(dep) for dep in dependencies):
            errors.append(f"{rid}.dependencies must be a string list")
        if resource.get("lifecycle") not in LIFECYCLES:
            errors.append(f"{rid}.lifecycle is invalid")
        for relative in resource.get("source_of_truth_paths", []) or []:
            if not _exists(root, relative):
                errors.append(f"{rid}.source_of_truth_paths missing: {relative}")
        profiles = resource.get("deployment_profiles", []) or []
        if not set(profiles) <= mode_names:
            errors.append(f"{rid}.deployment_profiles contains unknown mode")
    if len(ids) != len(set(ids)):
        errors.append("duplicate resource ids")
    id_set = set(ids)
    missing_ids = sorted(REQUIRED_RESOURCE_IDS - id_set)
    if missing_ids:
        errors.append(f"missing required resources: {missing_ids}")
    for resource in resources:
        if not isinstance(resource, dict) or not _nonempty_string(resource.get("id")):
            continue
        rid = resource["id"]
        for dep in resource.get("dependencies", []) or []:
            if dep == rid:
                errors.append(f"{rid} depends on itself")
            elif dep not in id_set:
                errors.append(f"{rid} has unknown dependency: {dep}")

    # App-shell reconciliation must not contradict the architecture contract.
    contract_path = contracts.get("architecture_completeness") or "current/ARCHITECTURE_COMPLETENESS_CONTRACT.json"
    contract: dict[str, Any] = {}
    if _exists(root, contract_path):
        try:
            contract = json.loads((root / contract_path).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            errors.append(f"architecture contract unreadable: {exc}")
    shells = data.get("app_shells")
    if not isinstance(shells, list) or not shells:
        errors.append("app_shells must be a non-empty list")
        shells = []
    shell_paths: list[str] = []
    for index, shell in enumerate(shells):
        if not isinstance(shell, dict):
            errors.append(f"app_shells[{index}] must be an object")
            continue
        path = shell.get("path")
        if not _nonempty_string(path):
            errors.append(f"app_shells[{index}].path is required")
            continue
        shell_paths.append(path)
        if not (root / path).is_dir():
            errors.append(f"app_shell path missing: {path}")
        role = shell.get("role")
        if role not in SHELL_ROLES:
            errors.append(f"{path}.role is invalid: {role!r}")
        profiles = shell.get("deployment_profiles")
        if not _nonempty_string_list(profiles) or not set(profiles) <= mode_names:
            errors.append(f"{path}.deployment_profiles must be non-empty known modes")
        for field in ("route_contract", "capability_contract"):
            if not _exists(root, shell.get(field)):
                errors.append(f"{path}.{field} path missing: {shell.get(field)!r}")
        if not _nonempty_string(shell.get("relationship")):
            errors.append(f"{path}.relationship is required")
        expected_role = REQUIRED_SHELL_ROLES.get(path)
        if expected_role and role != expected_role:
            errors.append(f"{path}.role must be {expected_role}")
    if len(shell_paths) != len(set(shell_paths)):
        errors.append("duplicate app_shells paths")
    missing_shells = sorted(REQUIRED_SHELL_PATHS - set(shell_paths))
    if missing_shells:
        errors.append(f"missing required app shells: {missing_shells}")
    if contract:
        if contract.get("canonical_product_surface") != "apps/research_os_flutter":
            errors.append("architecture contract canonical_product_surface drifted")
        if contract.get("canonical_shell") != "owner_special/flutter_app":
            errors.append("architecture contract canonical_shell drifted")
        if contract.get("compatibility_surface") != "v3/flutter_app":
            errors.append("architecture contract compatibility_surface drifted")
        if contract.get("canonical_product_surface") not in shell_paths:
            errors.append("registry app_shells must include architecture contract canonical_product_surface")
        if contract.get("canonical_shell") not in shell_paths:
            errors.append("registry app_shells must include architecture contract canonical_shell")
        if contract.get("compatibility_surface") not in shell_paths:
            errors.append("registry app_shells must include architecture contract compatibility_surface")

    matrix = data.get("capability_matrix")
    if not isinstance(matrix, list) or not matrix:
        errors.append("capability_matrix must be a non-empty list")
        matrix = []
    matrix_ids: list[str] = []
    for index, entry in enumerate(matrix):
        if not isinstance(entry, dict):
            errors.append(f"capability_matrix[{index}] must be an object")
            continue
        rid = entry.get("resource_id")
        if not _nonempty_string(rid):
            errors.append(f"capability_matrix[{index}].resource_id is required")
            continue
        matrix_ids.append(rid)
        for mode in ("local", "cloud"):
            cell = entry.get(mode)
            if not isinstance(cell, dict):
                errors.append(f"{rid}.{mode} must be an object")
                continue
            if cell.get("status") not in CAPABILITY_STATUSES:
                errors.append(f"{rid}.{mode}.status is invalid: {cell.get('status')!r}")
            if not _nonempty_string(cell.get("reason")):
                errors.append(f"{rid}.{mode}.reason is required")
    if len(matrix_ids) != len(set(matrix_ids)):
        errors.append("duplicate capability_matrix resource_id")
    if set(matrix_ids) != id_set:
        errors.append(
            "capability_matrix must cover every resource exactly once: "
            f"missing={sorted(id_set - set(matrix_ids))}, unexpected={sorted(set(matrix_ids) - id_set)}"
        )
    by_id = {entry.get("resource_id"): entry for entry in matrix if isinstance(entry, dict)}
    expected_cells = {
        ("owner_friend_runtime", "cloud"): "disabled",
        ("mcp_read_only", "cloud"): "disabled",
        ("plugin_marketplace", "local"): "disabled",
        ("plugin_marketplace", "cloud"): "disabled",
    }
    for (rid, mode), expected in expected_cells.items():
        actual = ((by_id.get(rid) or {}).get(mode) or {}).get("status")
        if actual != expected:
            errors.append(f"{rid}.{mode} must be {expected}, got {actual!r}")

    plan = data.get("migration_plan")
    if not isinstance(plan, list) or not plan:
        errors.append("migration_plan must be a non-empty list")
        plan = []
    plan_ids: list[str] = []
    represented_variants: set[str] = set()
    for index, item in enumerate(plan):
        if not isinstance(item, dict):
            errors.append(f"migration_plan[{index}] must be an object")
            continue
        pid = item.get("id")
        if not _nonempty_string(pid):
            errors.append(f"migration_plan[{index}].id is required")
            continue
        plan_ids.append(pid)
        variants = item.get("current_variants")
        if not _nonempty_string_list(variants):
            errors.append(f"{pid}.current_variants must be a non-empty string list")
            variants = []
        for relative in variants:
            represented_variants.add(relative)
            if not _exists(root, relative):
                errors.append(f"{pid}.current_variants missing: {relative}")
        target = item.get("canonical_target")
        if target not in id_set and target not in shell_paths:
            errors.append(f"{pid}.canonical_target must name a resource id or app shell path")
        for field in ("action", "details", "rollback"):
            if not _nonempty_string(item.get(field)):
                errors.append(f"{pid}.{field} must be a non-empty string")
        if item.get("preserves_existing_data") is not True:
            errors.append(f"{pid}.preserves_existing_data must be true")
        if item.get("preserves_history") is not True:
            errors.append(f"{pid}.preserves_history must be true")
        if item.get("deletes_history") is not False:
            errors.append(f"{pid}.deletes_history must be false")
        if item.get("status") not in PLAN_STATUSES:
            errors.append(f"{pid}.status is invalid")
        deps = item.get("dependencies")
        if not _nonempty_string_list(deps):
            errors.append(f"{pid}.dependencies must be a non-empty string list")
        else:
            for relative in deps:
                if not _exists(root, relative):
                    errors.append(f"{pid}.dependencies missing: {relative}")
    if len(plan_ids) != len(set(plan_ids)):
        errors.append("duplicate migration_plan ids")
    missing_variants = sorted(REQUIRED_SHELL_PATHS - represented_variants)
    if missing_variants:
        errors.append(f"migration_plan must reference all app shells: {missing_variants}")

    adr = contracts.get("architecture_decision_record")
    if _exists(root, adr):
        text = (root / adr).read_text(encoding="utf-8")
        for marker in (
            REGISTRY_PATH,
            "App-shell and deployment-mode reconciliation",
            "Local-vs-Cloud capability matrix",
            "Migration and reconciliation plan",
            "validate_shared_resource_registry.py",
        ):
            if marker not in text:
                errors.append(f"ADR missing marker: {marker}")

    return {
        "status": "PASS" if not errors else "FAIL",
        "errors": errors,
        "resource_count": len(resources),
        "app_shell_count": len(shells),
        "capability_count": len(matrix),
        "migration_count": len(plan),
    }


def validate_registry(root: Path = ROOT) -> dict[str, Any]:
    try:
        data = load_registry(root)
    except (OSError, ValueError) as exc:
        return {"status": "FAIL", "errors": [f"registry unreadable: {exc}"]}
    return validate_registry_data(data, root)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    result = validate_registry(args.root.resolve())
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())

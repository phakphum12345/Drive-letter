"""Read-only, secret-safe package/function inventory for the Control Center."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_INVENTORY = ROOT / "current" / "PACKAGE_FUNCTION_CONTROL_SURFACE.json"
ALLOWED_FUNCTION_STATES = {
    "EXECUTABLE_VERIFIED", "PARTIAL", "OBSERVE_ONLY",
    "MISSING_EXECUTOR", "BLOCKED_EXTERNAL", "UNKNOWN",
}
ALLOWED_PACKAGE_FIELDS = {
    "id", "name", "surface", "page_status", "function_status",
    "authority", "functions", "gaps", "tests", "risk", "function_bindings",
}
ALLOWED_BINDING_FIELDS = {
    "function_id", "status", "method", "route", "executor", "authorization",
    "input_schema", "output_schema", "approval", "timeout_retry", "audit", "tests",
}
BINDING_TEXT_FIELDS = ALLOWED_BINDING_FIELDS - {"tests"}
ALLOWED_CONTROL_CONTRACT_FIELDS = {
    "package_page", "function_inspector", "execution_policy", "evidence_policy", "safety",
}


def _string_list(value: Any, *, limit: int = 240) -> bool:
    return isinstance(value, list) and all(
        isinstance(item, str) and item.strip() and len(item) <= limit
        for item in value
    )


def load_package_inventory(path: str | Path | None = None) -> dict[str, Any]:
    """Load and project the inventory; never expose arbitrary source fields."""
    source = Path(path) if path is not None else DEFAULT_INVENTORY
    try:
        raw = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError("package control inventory is unavailable or invalid") from exc
    if not isinstance(raw, dict) or raw.get("schema_version") != "1.0":
        raise RuntimeError("package control inventory schema is unsupported")

    packages = raw.get("packages")
    if not isinstance(packages, list):
        raise RuntimeError("package control inventory packages are invalid")
    root_status = raw.get("status", "UNKNOWN")
    root_rule = raw.get("rule", "")
    if not isinstance(root_status, str) or not isinstance(root_rule, str):
        raise RuntimeError("package control inventory metadata is invalid")

    contract = raw.get("control_contract", {})
    if not isinstance(contract, dict):
        raise RuntimeError("package control inventory control_contract is invalid")
    safe_contract: dict[str, list[str]] = {}
    for key, values in contract.items():
        if key not in ALLOWED_CONTROL_CONTRACT_FIELDS:
            continue
        if not _string_list(values):
            raise RuntimeError(f"package control inventory contract {key} is invalid")
        safe_contract[key] = values

    projected = []
    seen: set[str] = set()
    for item in packages:
        if not isinstance(item, dict):
            raise RuntimeError("package control inventory contains an invalid package")
        package_id = item.get("id")
        if not isinstance(package_id, str) or not package_id or package_id in seen:
            raise RuntimeError("package control inventory contains a duplicate or invalid id")
        seen.add(package_id)

        state = item.get("function_status")
        if not isinstance(state, str) or state not in ALLOWED_FUNCTION_STATES:
            raise RuntimeError(f"package {package_id} has an unsupported function status")
        for field in ("name", "surface", "page_status", "authority", "risk"):
            if field in item and not isinstance(item[field], str):
                raise RuntimeError(f"package {package_id} has an invalid {field}")
        for field in ("functions", "gaps", "tests"):
            if not _string_list(item.get(field)):
                raise RuntimeError(f"package {package_id} has an invalid {field} list")
        if len(set(item["functions"])) != len(item["functions"]):
            raise RuntimeError(f"package {package_id} has duplicate function ids")

        bindings = item.get("function_bindings", [])
        if not isinstance(bindings, list):
            raise RuntimeError(f"package {package_id} has invalid function_bindings")
        binding_ids: set[str] = set()
        safe_bindings = []
        for binding in bindings:
            if not isinstance(binding, dict):
                raise RuntimeError(f"package {package_id} has an invalid function binding")
            function_id = binding.get("function_id")
            if (
                not isinstance(function_id, str)
                or function_id not in item["functions"]
                or function_id in binding_ids
            ):
                raise RuntimeError(f"package {package_id} has a duplicate or unknown function binding")
            binding_state = binding.get("status")
            if not isinstance(binding_state, str) or binding_state not in ALLOWED_FUNCTION_STATES:
                raise RuntimeError(f"package {package_id} function {function_id} has an unsupported status")
            for field in BINDING_TEXT_FIELDS:
                if field in binding and (
                    not isinstance(binding[field], str) or len(binding[field]) > 2000
                ):
                    raise RuntimeError(f"package {package_id} function {function_id} has invalid {field}")
            binding_tests = binding.get("tests", [])
            if not _string_list(binding_tests):
                raise RuntimeError(f"package {package_id} function {function_id} has invalid tests")
            binding_ids.add(function_id)
            safe_bindings.append({
                key: value for key, value in binding.items()
                if key in ALLOWED_BINDING_FIELDS
            })

        projected_item = {
            key: item[key] for key in ALLOWED_PACKAGE_FIELDS
            if key in item and key != "function_bindings"
        }
        if safe_bindings:
            projected_item["function_bindings"] = safe_bindings
        projected.append(projected_item)

    return {
        "schema_version": raw["schema_version"],
        "status": root_status,
        "rule": root_rule,
        "control_contract": safe_contract,
        "packages": projected,
        "count": len(projected),
        "authority": "read_only_inventory",
        "execution_enabled": False,
    }

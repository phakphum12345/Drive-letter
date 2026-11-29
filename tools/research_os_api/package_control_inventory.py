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
        if state not in ALLOWED_FUNCTION_STATES:
            raise RuntimeError(f"package {package_id} has an unsupported function status")
        for field in ("functions", "gaps", "tests"):
            if not isinstance(item.get(field), list) or not all(isinstance(value, str) for value in item[field]):
                raise RuntimeError(f"package {package_id} has an invalid {field} list")
        bindings = item.get("function_bindings", [])
        if not isinstance(bindings, list):
            raise RuntimeError(f"package {package_id} has invalid function_bindings")
        binding_ids: set[str] = set()
        safe_bindings = []
        for binding in bindings:
            if not isinstance(binding, dict):
                raise RuntimeError(f"package {package_id} has an invalid function binding")
            function_id = binding.get("function_id")
            if not isinstance(function_id, str) or function_id not in item["functions"] or function_id in binding_ids:
                raise RuntimeError(f"package {package_id} has a duplicate or unknown function binding")
            if binding.get("status") not in ALLOWED_FUNCTION_STATES:
                raise RuntimeError(f"package {package_id} function {function_id} has an unsupported status")
            if not isinstance(binding.get("tests", []), list) or not all(isinstance(value, str) for value in binding.get("tests", [])):
                raise RuntimeError(f"package {package_id} function {function_id} has invalid tests")
            binding_ids.add(function_id)
            safe_bindings.append({key: value for key, value in binding.items() if key in ALLOWED_BINDING_FIELDS})
        projected_item = {key: item[key] for key in ALLOWED_PACKAGE_FIELDS if key in item and key != "function_bindings"}
        if safe_bindings:
            projected_item["function_bindings"] = safe_bindings
        projected.append(projected_item)
    return {
        "schema_version": raw["schema_version"],
        "status": str(raw.get("status", "UNKNOWN")),
        "rule": str(raw.get("rule", "")),
        "control_contract": raw.get("control_contract", {}),
        "packages": projected,
        "count": len(projected),
        "authority": "read_only_inventory",
        "execution_enabled": False,
    }

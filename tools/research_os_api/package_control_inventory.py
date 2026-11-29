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
    "authority", "functions", "gaps", "tests", "risk",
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
        projected.append({key: item[key] for key in ALLOWED_PACKAGE_FIELDS if key in item})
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

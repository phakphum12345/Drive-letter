"""Minimal tool emulator: exposes owner tools to AI/plugins."""
from __future__ import annotations
from typing import Any

TOOLS = [{
    "name": "schedule.generate",
    "description": "Generate a staff schedule preview from employees, shift types and coverage requirements.",
    "input_schema": {"type": "object", "required": ["operation", "month", "employees", "shift_types", "coverage_requirements"]},
    "output": "tool_results + preview (pending, confirm to persist)",
}]

def list_tools() -> dict[str, Any]:
    return {"tools": TOOLS}

def to_owner_chat(body: dict[str, Any]) -> dict[str, Any] | None:
    tool = str(body.get("tool") or "").strip()
    if tool not in {t["name"] for t in TOOLS}:
        return None
    import json
    return {"text": json.dumps(body.get("input") or {}, ensure_ascii=False),
            "requested_tools": [tool]}

#!/usr/bin/env python3
"""V2 observability primitives built on existing Research OS runtime owners."""

from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from collections import Counter
from pathlib import Path
from typing import Any

from agent_platform import REGISTRY
from agent_runtime import RUNTIME
from provider_readiness import inspect_all

_SECRET_MARKERS = ("key", "token", "secret", "password", "authorization", "credential")


_SAFE_CORRELATION_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_TRACEPARENT = re.compile(r"^00-([0-9a-f]{32})-([0-9a-f]{16})-([0-9a-f]{2})$")


def correlation_id(value: str | None = None) -> str:
    candidate = (value or "").strip()
    return candidate if _SAFE_CORRELATION_ID.fullmatch(candidate) else uuid.uuid4().hex


def parse_traceparent(value: str | None) -> dict[str, str] | None:
    """Parse a W3C traceparent header and reject invalid or all-zero identifiers."""
    candidate = str(value or "").strip().lower()
    match = _TRACEPARENT.fullmatch(candidate)
    if not match:
        return None
    trace_id, span_id, flags = match.groups()
    if trace_id == "0" * 32 or span_id == "0" * 16:
        return None
    return {
        "traceparent": candidate,
        "trace_id": trace_id,
        "span_id": span_id,
        "trace_flags": flags,
    }


def trace_context(value: str | None = None) -> dict[str, str]:
    """Keep a valid inbound W3C trace context or create a sampled local one."""
    parsed = parse_traceparent(value)
    if parsed is not None:
        return parsed
    trace_id = uuid.uuid4().hex
    span_id = uuid.uuid4().hex[:16]
    return {
        "traceparent": f"00-{trace_id}-{span_id}-01",
        "trace_id": trace_id,
        "span_id": span_id,
        "trace_flags": "01",
    }


def normalize_route(path: str) -> str:
    """Normalize request paths to bounded-cardinality route labels."""
    route = str(path or "/").split("?", 1)[0]
    if route.startswith("/api/v1/jobs/"):
        return "/api/v1/jobs/:job_id"
    if route.startswith("/api/v1/agents/"):
        return "/api/v1/agents/:agent_id"
    if route.startswith("/api/v1/"):
        return "/api/v1/*"
    if route.startswith("/v1/auth/"):
        return "/v1/auth/*"
    if route.startswith("/v1/"):
        return "/v1/*"
    if route.startswith("/owner/"):
        return "/owner/*"
    if route in {"/", "/index.html", "/packages", "/health"}:
        return route
    return "/other"


class RequestMetrics:
    """Thread-safe, process-local HTTP counters with bounded route cardinality."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        with self._lock:
            self._requests_total = 0
            self._status_counts: Counter[str] = Counter()
            self._route_counts: Counter[str] = Counter()
            self._duration_total_ms = 0.0
            self._duration_max_ms = 0.0

    def observe(self, method: str, path: str, status: int, duration_ms: float) -> None:
        route_key = f"{str(method or 'UNKNOWN').upper()} {normalize_route(path)}"
        status_key = str(int(status))
        duration = max(0.0, float(duration_ms))
        with self._lock:
            self._requests_total += 1
            self._status_counts[status_key] += 1
            self._route_counts[route_key] += 1
            self._duration_total_ms += duration
            self._duration_max_ms = max(self._duration_max_ms, duration)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            total = self._requests_total
            duration_total = self._duration_total_ms
            return {
                "requests_total": total,
                "responses_by_status": dict(sorted(self._status_counts.items())),
                "requests_by_route": dict(sorted(self._route_counts.items())),
                "duration_ms": {
                    "total": round(duration_total, 3),
                    "average": round(duration_total / total, 3) if total else 0.0,
                    "max": round(self._duration_max_ms, 3),
                },
            }


_REQUEST_METRICS = RequestMetrics()


def record_request(method: str, path: str, status: int, duration_ms: float) -> None:
    _REQUEST_METRICS.observe(method, path, status, duration_ms)


def request_metrics_snapshot() -> dict[str, Any]:
    return _REQUEST_METRICS.snapshot()


def reset_request_metrics() -> None:
    _REQUEST_METRICS.reset()


def redact(value: Any) -> Any:
    """Recursively remove likely secret values while keeping diagnostic shape."""
    if isinstance(value, dict):
        result: dict[str, Any] = {}
        for key, item in value.items():
            normalized = str(key).casefold()
            result[str(key)] = "[REDACTED]" if any(marker in normalized for marker in _SECRET_MARKERS) else redact(item)
        return result
    if isinstance(value, list):
        return [redact(item) for item in value]
    if isinstance(value, tuple):
        return [redact(item) for item in value]
    return value


def storage_readiness(data_dir: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    root = Path(data_dir or os.environ.get("RESEARCH_OS_DATA_DIR") or Path.home() / "ResearchOSData")
    try:
        root.mkdir(parents=True, exist_ok=True)
        probe = root / ".v2-readiness-probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return {"ready": True, "path": str(root), "writable": True}
    except OSError as exc:
        return {"ready": False, "path": str(root), "writable": False, "error": type(exc).__name__}


def readiness_snapshot(data_dir: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    agents = REGISTRY.readiness()
    providers = inspect_all()
    active = str(providers["active"]).lower()
    active_provider = next(
        (item for item in providers["providers"] if item["provider"] == active),
        {"provider": active, "ready": False, "missing": ["unsupported_active_provider"]},
    )
    storage = storage_readiness(data_dir)
    runtime = RUNTIME.dashboard()
    overall = bool(agents["ready"] and active_provider["ready"] and storage["ready"])
    return redact(
        {
            "version": "2.0",
            "ready": overall,
            "runtime": {
                "task_queue": runtime["task_queue"],
                "event_bus": runtime["event_bus"],
                "shared_context": runtime["shared_context"],
                "task_count": runtime["task_count"],
            },
            "agents": agents,
            "provider": active_provider,
            "storage": storage,
            "checked_at": time.time(),
        }
    )


def structured_event(
    event_type: str,
    *,
    correlation: str | None = None,
    run_id: str | None = None,
    task_id: str | None = None,
    detail: dict[str, Any] | None = None,
    traceparent: str | None = None,
) -> dict[str, Any]:
    event: dict[str, Any] = {
        "timestamp": time.time(),
        "event_type": event_type,
        "correlation_id": correlation_id(correlation),
        "run_id": run_id,
        "task_id": task_id,
        "detail": detail or {},
    }
    if traceparent:
        parsed = parse_traceparent(traceparent)
        if parsed is not None:
            event.update(parsed)
    return redact(event)


def diagnostics_bundle(data_dir: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """Return a local, secret-redacted support bundle without exporting raw secrets."""
    return {
        "schema_version": 1,
        "generated_at": time.time(),
        "readiness": readiness_snapshot(data_dir),
        "environment": redact(
            {
                key: value
                for key, value in os.environ.items()
                if key.startswith("RESEARCH_OS_")
            }
        ),
        "recent_runtime_events": redact(RUNTIME.events.list(limit=50)),
    }


def write_diagnostics_bundle(
    target: str | os.PathLike[str],
    data_dir: str | os.PathLike[str] | None = None,
) -> Path:
    path = Path(target)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(diagnostics_bundle(data_dir), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


__all__ = [
    "correlation_id",
    "parse_traceparent",
    "trace_context",
    "normalize_route",
    "record_request",
    "request_metrics_snapshot",
    "reset_request_metrics",
    "diagnostics_bundle",
    "readiness_snapshot",
    "redact",
    "storage_readiness",
    "structured_event",
    "write_diagnostics_bundle",
]

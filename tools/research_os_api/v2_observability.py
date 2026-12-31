#!/usr/bin/env python3
"""V2 observability primitives built on existing Research OS runtime owners."""

from __future__ import annotations

import json
import math
import os
import re
import shutil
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


def correlation_id(value: str | None = None) -> str:
    candidate = (value or "").strip()
    return candidate if _SAFE_CORRELATION_ID.fullmatch(candidate) else uuid.uuid4().hex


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
) -> dict[str, Any]:
    return redact(
        {
            "timestamp": time.time(),
            "event_type": event_type,
            "correlation_id": correlation_id(correlation),
            "run_id": run_id,
            "task_id": task_id,
            "detail": detail or {},
        }
    )


ALERT_THRESHOLDS = {
    "api_5xx_count": 5,
    "storage_free_ratio_min": 0.10,
    "queue_age_seconds": 300.0,
    "expired_leases": 1,
    "disconnected_agents": 1,
    "failed_deliveries": 1,
}

ALERT_RULES = (
    {
        "rule_id": "api_5xx_errors", "severity": "critical", "signal": "request_metrics.responses_by_status",
        "threshold": "5xx responses >= 5 in this process sample",
        "summary": "API is returning server errors.", "runbook": "docs/PRODUCTION_OBSERVABILITY_RUNBOOK.md#recommended-alerts",
    },
    {
        "rule_id": "storage_not_writable", "severity": "critical", "signal": "readiness.storage",
        "threshold": "storage ready or writable is false",
        "summary": "Research OS data storage is not writable.", "runbook": "docs/PRODUCTION_OBSERVABILITY_RUNBOOK.md#recommended-alerts",
    },
    {
        "rule_id": "storage_capacity_low", "severity": "warning", "signal": "storage_capacity.free_ratio",
        "threshold": "free disk ratio < 0.10",
        "summary": "Data storage volume is low on free space.", "runbook": "docs/PRODUCTION_OBSERVABILITY_RUNBOOK.md#recommended-alerts",
    },
    {
        "rule_id": "provider_not_ready", "severity": "critical", "signal": "readiness.provider",
        "threshold": "active provider ready is false",
        "summary": "Active AI provider is not ready.", "runbook": "docs/PRODUCTION_OBSERVABILITY_RUNBOOK.md#recommended-alerts",
    },
    {
        "rule_id": "runtime_components", "severity": "warning", "signal": "readiness.runtime",
        "threshold": "task_queue or event_bus is not active",
        "summary": "Agent runtime component is not active.", "runbook": "docs/PRODUCTION_OBSERVABILITY_RUNBOOK.md#recommended-alerts",
    },
    {
        "rule_id": "queue_age_high", "severity": "warning", "signal": "telemetry.queue_age_seconds",
        "threshold": "oldest queued work age > 300 seconds",
        "summary": "Queued work is waiting too long.", "runbook": "docs/PRODUCTION_OBSERVABILITY_RUNBOOK.md#recommended-alerts",
    },
    {
        "rule_id": "expired_leases_present", "severity": "warning", "signal": "telemetry.expired_leases",
        "threshold": "expired lease count >= 1",
        "summary": "Expired work leases need recovery.", "runbook": "docs/PRODUCTION_OBSERVABILITY_RUNBOOK.md#recommended-alerts",
    },
    {
        "rule_id": "agent_disconnected", "severity": "warning", "signal": "telemetry.disconnected_agents",
        "threshold": "disconnected agent count >= 1",
        "summary": "One or more Local Agents are disconnected.", "runbook": "docs/PRODUCTION_OBSERVABILITY_RUNBOOK.md#recommended-alerts",
    },
    {
        "rule_id": "failed_event_deliveries", "severity": "warning", "signal": "durable.delivery_failed",
        "threshold": "failed durable event deliveries >= 1",
        "summary": "Durable workflow event delivery has failures.", "runbook": "docs/PRODUCTION_OBSERVABILITY_RUNBOOK.md#recommended-alerts",
    },
)


def storage_capacity(data_dir: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """Return bounded disk capacity facts for the data root."""
    root = Path(data_dir or os.environ.get("RESEARCH_OS_DATA_DIR") or Path.home() / "ResearchOSData")
    probe = root if root.exists() else root.parent
    try:
        usage = shutil.disk_usage(probe)
    except OSError as exc:
        return {"available": False, "total_bytes": None, "free_bytes": None, "free_ratio": None,
                "error": type(exc).__name__}
    ratio = round(usage.free / usage.total, 6) if usage.total else 0.0
    return {"available": True, "total_bytes": int(usage.total), "free_bytes": int(usage.free),
            "free_ratio": ratio}


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def evaluate_alerts(
    *,
    metrics: dict[str, Any] | None = None,
    readiness: dict[str, Any] | None = None,
    storage: dict[str, Any] | None = None,
    runtime: dict[str, Any] | None = None,
    telemetry: dict[str, Any] | None = None,
    durable: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Evaluate fixed, documented alert rules over existing signals.

    A signal that is not supplied is reported as UNKNOWN, never as OK.
    """
    readiness = readiness if isinstance(readiness, dict) else {}
    runtime = runtime if isinstance(runtime, dict) else (readiness.get("runtime") if isinstance(readiness.get("runtime"), dict) else {})
    telemetry = telemetry if isinstance(telemetry, dict) else {}
    durable = durable if isinstance(durable, dict) else {}
    storage = storage if isinstance(storage, dict) else {}

    results: dict[str, tuple[str, Any, bool]] = {}

    status_counts = metrics.get("responses_by_status") if isinstance(metrics, dict) else None
    values = status_counts if isinstance(status_counts, dict) else None
    if values is not None and all(str(k).isdigit() and _number(v) is not None for k, v in values.items()):
        five_xx = sum(int(v) for k, v in values.items() if str(k).startswith("5"))
        results["api_5xx_errors"] = ("firing" if five_xx >= ALERT_THRESHOLDS["api_5xx_count"] else "ok", five_xx, True)
    else:
        results["api_5xx_errors"] = ("unknown", None, False)

    storage_info = readiness.get("storage") if isinstance(readiness.get("storage"), dict) else None
    if storage_info is not None and isinstance(storage_info.get("ready"), bool) and isinstance(storage_info.get("writable"), bool):
        writable = bool(storage_info["ready"] and storage_info["writable"])
        results["storage_not_writable"] = ("ok" if writable else "firing", writable, True)
    else:
        results["storage_not_writable"] = ("unknown", None, False)

    free_ratio = _number(storage.get("free_ratio")) if storage.get("available") is True else None
    if free_ratio is not None:
        results["storage_capacity_low"] = (
            "firing" if free_ratio < ALERT_THRESHOLDS["storage_free_ratio_min"] else "ok", free_ratio, True,
        )
    else:
        results["storage_capacity_low"] = ("unknown", None, False)

    provider = readiness.get("provider") if isinstance(readiness.get("provider"), dict) else None
    if provider is not None and isinstance(provider.get("ready"), bool):
        results["provider_not_ready"] = ("ok" if provider["ready"] else "firing", provider["ready"], True)
    else:
        results["provider_not_ready"] = ("unknown", None, False)

    if runtime.get("task_queue") is not None and runtime.get("event_bus") is not None:
        active = runtime.get("task_queue") == "active" and runtime.get("event_bus") == "active"
        results["runtime_components"] = ("ok" if active else "firing", active, True)
    else:
        results["runtime_components"] = ("unknown", None, False)

    queue_age = _number(telemetry.get("queue_age_seconds"))
    if queue_age is None:
        results["queue_age_high"] = ("unknown", None, False)
    else:
        results["queue_age_high"] = (
            "firing" if queue_age > ALERT_THRESHOLDS["queue_age_seconds"] else "ok", round(queue_age, 3), True,
        )

    for rule_id, key, threshold_key in (
        ("expired_leases_present", "expired_leases", "expired_leases"),
        ("agent_disconnected", "disconnected_agents", "disconnected_agents"),
    ):
        count = _number(telemetry.get(key))
        if count is None:
            results[rule_id] = ("unknown", None, False)
        else:
            results[rule_id] = (
                "firing" if count >= ALERT_THRESHOLDS[threshold_key] else "ok", int(count), True,
            )

    failed = _number(durable.get("delivery_failed"))
    if failed is None:
        results["failed_event_deliveries"] = ("unknown", None, False)
    else:
        results["failed_event_deliveries"] = (
            "firing" if failed >= ALERT_THRESHOLDS["failed_deliveries"] else "ok", int(failed), True,
        )

    rules = []
    for definition in ALERT_RULES:
        status, observed, evaluated = results[definition["rule_id"]]
        rules.append(
            {
                "rule_id": definition["rule_id"],
                "severity": definition["severity"],
                "signal": definition["signal"],
                "status": status,
                "observed": observed,
                "evaluated": evaluated,
                "threshold": definition["threshold"],
                "summary": definition["summary"],
                "runbook": definition["runbook"],
            }
        )
    counts = {
        "ok": sum(1 for rule in rules if rule["status"] == "ok"),
        "firing": sum(1 for rule in rules if rule["status"] == "firing"),
        "unknown": sum(1 for rule in rules if rule["status"] == "unknown"),
    }
    overall = "firing" if counts["firing"] else ("unknown" if counts["unknown"] else "ok")
    return redact(
        {
            "schema_version": 1,
            "evaluated_at": time.time(),
            "status": overall,
            "counts": counts,
            "rules": rules,
            "delivery": {
                "configured": False,
                "status": "UNKNOWN",
                "note": "Alert routing and delivery require deployment configuration and staging evidence.",
            },
        }
    )


def diagnostics_bundle(data_dir: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """Return a local, secret-redacted support bundle without exporting raw secrets."""
    readiness = readiness_snapshot(data_dir)
    return {
        "schema_version": 1,
        "generated_at": time.time(),
        "readiness": readiness,
        "alerts": evaluate_alerts(
            metrics=request_metrics_snapshot(),
            readiness=readiness,
            storage=storage_capacity(data_dir),
        ),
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
    "ALERT_RULES",
    "ALERT_THRESHOLDS",
    "correlation_id",
    "diagnostics_bundle",
    "evaluate_alerts",
    "normalize_route",
    "record_request",
    "request_metrics_snapshot",
    "reset_request_metrics",
    "readiness_snapshot",
    "redact",
    "storage_capacity",
    "storage_readiness",
    "structured_event",
    "write_diagnostics_bundle",
]

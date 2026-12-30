from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import re
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field, is_dataclass
from datetime import date, datetime
from enum import Enum
from pathlib import Path
from decimal import Decimal, InvalidOperation
from typing import Any

from agent_platform import ROUTER, AgentRouter
from v2_completion_crew import register_completion_crew


class AgentExecutionDenied(PermissionError):
    """A trusted execution precondition failed before provider dispatch."""


_SENSITIVE_CONTEXT_MARKERS = (
    "secret", "password", "api_key", "access_token", "refresh_token",
    "authorization", "credential", "private_key", "cookie",
)
_SECRET_VALUE_PATTERN = re.compile(
    r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]+|\b(?:ghp_|github_pat_|sk-proj-|sk-|xoxb-|xoxp-)[A-Za-z0-9_-]+"
)
_MAX_TASK_CONTEXT_CHARS = 64_000
MAX_TASK_CONTEXT_CHARS = _MAX_TASK_CONTEXT_CHARS


@dataclass
class AgentEvent:
    event_id: str
    event_type: str
    task_id: str
    agent_id: str | None
    timestamp: float
    correlation_id: str | None = None
    run_id: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass
class RuntimeTask:
    task_id: str
    objective: str
    requested_agent: str | None
    context: dict[str, Any]
    status: str
    selected_agent: str | None = None
    route_reason: str | None = None
    requires_confirmation: bool = False
    confirmed: bool = False
    correlation_id: str | None = None
    run_id: str | None = None
    result: dict[str, Any] | None = None
    error: str | None = None
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)


class AgentEventBus:
    def __init__(self, max_events: int = 500) -> None:
        self._max_events = max_events
        self._events: list[AgentEvent] = []
        self._lock = threading.RLock()

    def publish(
        self,
        event_type: str,
        task_id: str,
        agent_id: str | None = None,
        *,
        correlation_id: str | None = None,
        run_id: str | None = None,
        **payload: Any,
    ) -> AgentEvent:
        event = AgentEvent(
            str(uuid.uuid4()),
            event_type,
            task_id,
            agent_id,
            time.time(),
            correlation_id,
            run_id,
            payload,
        )
        with self._lock:
            self._events.append(event)
            if len(self._events) > self._max_events:
                self._events = self._events[-self._max_events:]
        return event

    def list(self, task_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            items = self._events
            if task_id:
                items = [item for item in items if item.task_id == task_id]
            return [asdict(item) for item in items[-max(1, min(limit, 500)):]]


class SharedContextStore:
    def __init__(self, data_dir: str | os.PathLike[str] | None = None) -> None:
        root = Path(data_dir or os.environ.get("RESEARCH_OS_DATA_DIR") or Path.home() / "ResearchOSData")
        self.root = root / "agents"
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / "shared_context.json"
        self._lock = threading.RLock()

    def _read(self) -> dict[str, Any]:
        if not self.path.exists():
            return {}
        try:
            value = json.loads(self.path.read_text(encoding="utf-8"))
            return value if isinstance(value, dict) else {}
        except (OSError, ValueError, TypeError):
            return {}

    def get(self, scope: str) -> dict[str, Any]:
        with self._lock:
            value = self._read().get(scope, {})
            return value if isinstance(value, dict) else {}

    def merge(self, scope: str, values: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            payload = self._read()
            current = payload.get(scope, {})
            if not isinstance(current, dict):
                current = {}
            current.update(values)
            payload[scope] = current
            self.path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            return current


class AgentTaskQueue:
    def __init__(
        self,
        router: AgentRouter | None = None,
        event_bus: AgentEventBus | None = None,
        context_store: SharedContextStore | None = None,
        executor: Any | None = None,
    ) -> None:
        self.router = router or ROUTER
        self.events = event_bus or AgentEventBus()
        self.context_store = context_store or SharedContextStore()
        # A router/registry selection is not an executor. Production execution
        # must inject the canonical governed adapter; absent one, fail closed.
        self.executor = executor
        self._tasks: dict[str, RuntimeTask] = {}
        # Trusted principals are kept out of RuntimeTask/context/API payloads.
        # The server orchestration layer supplies them separately from request data.
        self._trusted_execution_principals: dict[str, str] = {}
        # Process-local fast-path dedupe; durable cross-process protection lives in the orchestration store.
        self._idempotency_index: dict[tuple[str, str], tuple[str, str, str]] = {}
        self._lock = threading.RLock()

    def submit(
        self,
        objective: str,
        requested_agent: str | None = None,
        context: dict[str, Any] | None = None,
        confirmed: bool = False,
        *,
        trusted_principal_id: str | None = None,
    ) -> dict[str, Any]:
        """Submit work; trusted_principal_id is an internal server-only input.

        It is deliberately not copied into RuntimeTask, task context, events,
        or API payloads. Interactive HTTP request bodies cannot set this value.
        """
        objective = objective.strip()
        if not objective:
            raise ValueError("objective is required")
        task_context = dict(context or {})
        trusted_principal = self._text(trusted_principal_id)
        if trusted_principal_id is not None and not trusted_principal:
            raise ValueError("trusted_principal_id cannot be blank")
        if trusted_principal:
            expected_scope = hashlib.sha256(trusted_principal.encode("utf-8")).hexdigest()
            supplied_scope = self._text(task_context.get("orchestration_principal_scope"))
            if supplied_scope and not hmac.compare_digest(supplied_scope, expected_scope):
                raise AgentExecutionDenied("trusted_principal_scope_mismatch")
            principal_scope = expected_scope
        else:
            # Never trust a caller-provided principal scope as execution identity.
            principal_scope = "local"
        idempotency_key = self._text(task_context.get("idempotency_key"))
        request_fingerprint = self._text(task_context.get("request_fingerprint"))
        if bool(idempotency_key) != bool(request_fingerprint):
            raise ValueError("idempotency key and request fingerprint must be supplied together")
        if idempotency_key and (
            len(idempotency_key) > 255
            or len(request_fingerprint) != 64
            or any(char not in "0123456789abcdef" for char in request_fingerprint.lower())
        ):
            raise ValueError("invalid executor idempotency identity")
        # The supplied request fingerprint is an upstream durable-dispatch
        # identity, not proof that the actual submission body is unchanged.
        # Independently fingerprint the objective, requested capability,
        # confirmation state, and all effective context (excluding the two
        # idempotency envelope fields).
        effective_context = {
            key: value for key, value in task_context.items()
            if key not in {"idempotency_key", "request_fingerprint"}
        }
        submission_fingerprint = self._submission_fingerprint(
            objective, requested_agent, effective_context, confirmed
        )
        # Provider credentials must never enter the stored task, executor
        # context, or returned result. Bound the context before accepting it.
        task_context = self._sanitize_context(task_context)
        idempotency_scope = (principal_scope, idempotency_key) if idempotency_key else None
        if idempotency_scope is not None:
            with self._lock:
                existing = self._idempotency_index.get(idempotency_scope)
                if existing is not None:
                    if (
                        existing[0] != request_fingerprint
                        or existing[1] != submission_fingerprint
                    ):
                        raise ValueError("executor idempotency key reused with different request")
                    prior = self._tasks.get(existing[2])
                    if prior is None:
                        raise RuntimeError("executor idempotency record is incomplete")
                    return self._task_payload(prior)
        route = self.router.route(objective, requested_agent=requested_agent)
        agent = route["agent"]
        task_id = str(uuid.uuid4())
        run_id = self._text(task_context.get("orchestration_run_id"))
        correlation = self._text(task_context.get("correlation_id")) or run_id or task_id
        task = RuntimeTask(
            task_id=task_id,
            objective=objective,
            requested_agent=requested_agent,
            context=task_context,
            status="queued",
            selected_agent=str(agent["agent_id"]),
            route_reason=str(route["reason"]),
            requires_confirmation=bool(route["requires_confirmation_for_writes"]),
            confirmed=confirmed,
            correlation_id=correlation,
            run_id=run_id,
        )
        with self._lock:
            if idempotency_scope is not None:
                existing = self._idempotency_index.get(idempotency_scope)
                if existing is not None:
                    if (
                        existing[0] != request_fingerprint
                        or existing[1] != submission_fingerprint
                    ):
                        raise ValueError("executor idempotency key reused with different request")
                    prior = self._tasks.get(existing[2])
                    if prior is None:
                        raise RuntimeError("executor idempotency record is incomplete")
                    return self._task_payload(prior)
            self._tasks[task.task_id] = task
            if trusted_principal:
                self._trusted_execution_principals[task.task_id] = trusted_principal
            if idempotency_scope is not None:
                self._idempotency_index[idempotency_scope] = (
                    request_fingerprint, submission_fingerprint, task.task_id
                )
        self._publish(task, "task.queued", objective=objective)
        return self.execute(task.task_id)

    def confirm(self, task_id: str) -> dict[str, Any]:
        with self._lock:
            task = self._require(task_id)
            if task.status == "cancelled":
                raise ValueError("task is cancelled")
            if task.status != "awaiting_confirmation":
                if task.status == "completed":
                    return self._task_payload(task)
                raise ValueError("task is not awaiting confirmation")
            task.confirmed = True
            task.updated_at = time.time()
        self._publish(task, "task.confirmed")
        return self.execute(task_id)

    def execute(self, task_id: str) -> dict[str, Any]:
        with self._lock:
            task = self._require(task_id)
            # Claim dispatch by transitioning queued/confirmed work to running
            # while holding the queue lock. A second caller must never invoke
            # the executor for running or terminal tasks (including ambiguous
            # reconciliation_required outcomes).
            if task.status in {"running", "completed", "failed", "reconciliation_required", "cancelled"}:
                return self._task_payload(task)
            if task.requires_confirmation and not task.confirmed:
                task.status = "awaiting_confirmation"
                task.updated_at = time.time()
                waiting = True
            else:
                task.status = "running"
                task.updated_at = time.time()
                waiting = False
            payload = self._task_payload(task)
            trusted_principal = self._trusted_execution_principals.get(task_id)
        if waiting:
            self._publish(task, "task.awaiting_confirmation")
            return payload

        self._publish(task, "task.started")
        try:
            shared = self.context_store.get(f"shared:{task.selected_agent}")
            merged_context = self._sanitize_context({**shared, **task.context})
            if self.executor is None:
                raise RuntimeError("provider_execution_unconfigured")
        except Exception as exc:
            safe_error = self._safe_execution_error(exc)
            task.status = "failed"
            task.error = safe_error
            task.updated_at = time.time()
            self._publish(task, "task.failed", error=safe_error)
            self._clear_trusted_execution_principal(task_id)
            return self._task_payload(task)

        # From this point onward the provider/resource executor may have
        # accepted a billable or otherwise externally visible operation. A
        # timeout, malformed response, evidence failure or local persistence
        # exception is therefore ambiguous: do not present it as retryable.
        try:
            executor_method = getattr(self.executor, "execute", None)
            if callable(executor_method):
                execution_result = executor_method(
                    task,
                    merged_context,
                    trusted_principal_id=trusted_principal,
                )
            else:
                execution_result = self.executor(task, merged_context)
            if is_dataclass(execution_result):
                execution_result = asdict(execution_result)
            execution_result = self._json_primitive(execution_result)
            if not isinstance(execution_result, dict) or not execution_result:
                raise TypeError("agent_executor_must_return_non_empty_result")
            if execution_result.get("execution") == "runtime_ready":
                raise ValueError("placeholder_execution_cannot_complete")
            # ResourceControlPlane returns an explicit AdmissionRecord when
            # policy/quota/budget denies execution. No provider call occurred,
            # so this is deterministic and safely retryable after conditions
            # change; it must not be confused with an ambiguous provider result.
            admission = execution_result.get("admission")
            if isinstance(admission, dict) and admission.get("decision") in {"deny", "throttle"}:
                task.status = "failed"
                task.error = "resource_admission_denied"
                task.result = None
                task.updated_at = time.time()
                self._publish(
                    task,
                    "task.failed",
                    error=task.error,
                    admission_decision=admission.get("decision"),
                )
                self._clear_trusted_execution_principal(task_id)
                return self._task_payload(task)
            execution_result = self._validate_governed_result(execution_result)
            task.result = {
                **execution_result,
                "agent_id": task.selected_agent,
                "objective": task.objective,
                "context": self._json_primitive(merged_context),
                "correlation_id": task.correlation_id,
                "run_id": task.run_id,
            }
            self.context_store.merge(
                f"shared:{task.selected_agent}",
                {
                    "last_task_id": task.task_id,
                    "last_objective": task.objective,
                    "last_correlation_id": task.correlation_id,
                    "last_run_id": task.run_id,
                },
            )
            task.status = "completed"
            task.error = None
            task.updated_at = time.time()
            self._publish(task, "task.completed")
            self._clear_trusted_execution_principal(task_id)
        except AgentExecutionDenied as exc:
            safe_error = self._safe_execution_error(exc)
            task.status = "failed"
            task.error = safe_error
            task.updated_at = time.time()
            self._publish(task, "task.failed", error=safe_error)
            self._clear_trusted_execution_principal(task_id)
        except Exception as exc:
            safe_error = self._safe_execution_error(exc)
            task.status = "reconciliation_required"
            task.error = safe_error
            task.updated_at = time.time()
            self._publish(
                task,
                "task.reconciliation_required",
                error=safe_error,
                automatic_retry=False,
            )
            self._clear_trusted_execution_principal(task_id)
        return self._task_payload(task)

    def _clear_trusted_execution_principal(self, task_id: str) -> None:
        with self._lock:
            self._trusted_execution_principals.pop(task_id, None)

    @classmethod
    def _sanitize_context(cls, value: Any) -> Any:
        if isinstance(value, dict):
            sanitized: dict[str, Any] = {}
            for key, item in value.items():
                normalized = str(key).strip().casefold().replace("-", "_")
                if any(marker in normalized for marker in _SENSITIVE_CONTEXT_MARKERS):
                    sanitized[str(key)] = "[REDACTED]"
                else:
                    sanitized[str(key)] = cls._sanitize_context(item)
            encoded = json.dumps(
                sanitized, sort_keys=True, ensure_ascii=False, default=str
            )
            if len(encoded) > _MAX_TASK_CONTEXT_CHARS:
                raise ValueError("task_context_exceeds_size_bound")
            return sanitized
        if isinstance(value, (list, tuple)):
            return [cls._sanitize_context(item) for item in value]
        if isinstance(value, str):
            return _SECRET_VALUE_PATTERN.sub(
                lambda match: (match.group(1) + "[REDACTED]")
                if match.group(1) else "[REDACTED]",
                value,
            )
        return value

    @staticmethod
    def _json_primitive(value: Any) -> Any:
        """Convert provider/ledger data to deterministic JSON primitives.

        ResourceControlPlane results can contain dataclasses, Decimal values,
        datetime objects, enums and immutable collections. Orchestration
        persistence is JSON-backed; no provider success may be lost merely
        because a nested measurement object was not serialized first.
        """
        if is_dataclass(value):
            value = asdict(value)
        if isinstance(value, Enum):
            return AgentTaskQueue._json_primitive(value.value)
        if isinstance(value, Decimal):
            if not value.is_finite():
                raise ValueError("agent_executor_result_contains_non_finite_decimal")
            return str(value)
        if isinstance(value, (datetime, date)):
            return value.isoformat()
        if value is None or isinstance(value, (str, int, bool)):
            return value
        if isinstance(value, float):
            if not math.isfinite(value):
                raise ValueError("agent_executor_result_contains_non_finite_number")
            return value
        if isinstance(value, dict):
            normalized: dict[str, Any] = {}
            for key, item in value.items():
                if not isinstance(key, str):
                    raise ValueError("agent_executor_result_contains_non_string_key")
                normalized[key] = AgentTaskQueue._json_primitive(item)
            return normalized
        if isinstance(value, (list, tuple)):
            return [AgentTaskQueue._json_primitive(item) for item in value]
        if isinstance(value, (set, frozenset)):
            items = [AgentTaskQueue._json_primitive(item) for item in value]
            return sorted(
                items,
                key=lambda item: json.dumps(item, sort_keys=True, separators=(",", ":")),
            )
        raise ValueError("agent_executor_result_contains_unsupported_value")

    @classmethod
    def _submission_fingerprint(
        cls,
        objective: str,
        requested_agent: str | None,
        context: dict[str, Any],
        confirmed: bool,
    ) -> str:
        payload = cls._json_primitive({
            "objective": objective,
            "requested_agent": requested_agent,
            "context": context,
            "confirmed": bool(confirmed),
        })
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @staticmethod
    def _safe_execution_error(exc: Exception) -> str:
        """Return a stable error code; never serialize provider exception text.

        Provider and transport exceptions may embed prompts, headers, credentials,
        or remote request fragments. Those values are not safe task/event fields.
        """
        if isinstance(exc, AgentExecutionDenied):
            candidate = exc.args[0] if exc.args else None
            return candidate if isinstance(candidate, str) and candidate in {
                "trusted_execution_principal_required",
                "trusted_principal_scope_mismatch",
                "provider_request_resolver_invalid",
                "provider_request_identity_mismatch",
                "provider_request_agent_mismatch",
                "provider_request_idempotency_mismatch",
                "provider_prompt_unconfigured",
                "provider_prompt_invalid",
            } else "execution_denied"
        if isinstance(exc, TimeoutError):
            return "provider_execution_timeout"
        if isinstance(exc, PermissionError):
            return "execution_denied"

        candidate = exc.args[0] if exc.args else None
        safe_codes = {
            "provider_execution_unconfigured",
            "agent_executor_must_return_non_empty_result",
            "placeholder_execution_cannot_complete",
            "agent_executor_result_missing_provider_metadata",
            "agent_executor_result_missing_usage_measurement",
            "agent_executor_result_invalid_usage_measurement",
            "agent_executor_result_missing_cost_measurement",
            "agent_executor_result_invalid_cost_measurement",
            "agent_executor_result_invalid_currency",
            "agent_executor_result_missing_ledger_entry",
            "agent_executor_result_invalid_ledger_entry",
            "agent_executor_result_missing_evidence",
            "agent_executor_result_invalid_linked_evidence",
        }
        if isinstance(candidate, str) and candidate in safe_codes:
            return candidate
        return "agent_execution_failed"

    @staticmethod
    def _is_sha256(value: Any) -> bool:
        return (
            isinstance(value, str)
            and re.fullmatch(r"[0-9a-f]{64}", value) is not None
        )

    @staticmethod
    def _normalize_usage(value: Any) -> dict[str, int]:
        if is_dataclass(value):
            value = asdict(value)
        if not isinstance(value, dict):
            raise ValueError("agent_executor_result_invalid_usage_measurement")

        dimensions = (
            "requests",
            "tokens",
            "compute_units",
            "concurrent_jobs",
            "workers",
            "storage_bytes",
            "bandwidth_bytes",
        )
        if set(value) != set(dimensions):
            raise ValueError("agent_executor_result_invalid_usage_measurement")

        normalized: dict[str, int] = {}
        for dimension in dimensions:
            count = value.get(dimension)
            if not isinstance(count, int) or isinstance(count, bool) or count < 0:
                raise ValueError("agent_executor_result_invalid_usage_measurement")
            normalized[dimension] = count
        if normalized["requests"] < 1:
            raise ValueError("agent_executor_result_invalid_usage_measurement")
        return normalized

    @classmethod
    def _validate_governed_result(cls, value: dict[str, Any]) -> dict[str, Any]:
        """Accept only the canonical measured ResourceControlPlane result envelope.

        A provider/model label or arbitrary non-empty usage/evidence dictionaries
        are not proof of execution. The adapter must return the canonical usage
        dimensions, a committed hash-linked ledger entry, and evidence bound to
        that exact ledger entry. This validates the envelope structure; it does
        not replace the authoritative ResourceControlPlane that creates it.
        """
        value = cls._json_primitive(value)
        if not isinstance(value, dict):
            raise ValueError("agent_executor_result_invalid_envelope")

        required_text = ("provider", "model", "text", "currency")
        if any(not isinstance(value.get(key), str) or not value[key].strip() for key in required_text):
            raise ValueError("agent_executor_result_missing_provider_metadata")

        if value.get("usage") is None:
            raise ValueError("agent_executor_result_missing_usage_measurement")
        usage = cls._normalize_usage(value.get("usage"))
        try:
            cost = Decimal(str(value.get("cost")))
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise ValueError("agent_executor_result_missing_cost_measurement") from exc
        if not cost.is_finite() or cost < 0:
            raise ValueError("agent_executor_result_invalid_cost_measurement")

        currency = value["currency"].strip().upper()
        if len(currency) != 3 or not currency.isalpha():
            raise ValueError("agent_executor_result_invalid_currency")

        ledger_entry = value.get("ledger_entry")
        if is_dataclass(ledger_entry):
            ledger_entry = asdict(ledger_entry)
        if not isinstance(ledger_entry, dict):
            raise ValueError("agent_executor_result_missing_ledger_entry")

        ledger_usage = cls._normalize_usage(ledger_entry.get("usage"))
        ledger_cost = ledger_entry.get("cost")
        try:
            ledger_cost = Decimal(str(ledger_cost))
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise ValueError("agent_executor_result_invalid_ledger_entry") from exc

        ledger_request_id = ledger_entry.get("request_id")
        ledger_provider = ledger_entry.get("provider")
        ledger_model = ledger_entry.get("model")
        ledger_currency = str(ledger_entry.get("currency") or "").strip().upper()
        ledger_status = ledger_entry.get("status")
        ledger_sequence = ledger_entry.get("sequence")
        ledger_hash = ledger_entry.get("entry_hash")
        ledger_previous_hash = ledger_entry.get("previous_hash")
        ledger_admission_id = ledger_entry.get("admission_id")
        ledger_principal_id = ledger_entry.get("principal_id")
        ledger_recorded_at = ledger_entry.get("recorded_at")
        if isinstance(ledger_recorded_at, datetime):
            ledger_recorded_at = ledger_recorded_at.isoformat()

        ledger_fields = {
            "sequence", "request_id", "principal_id", "admission_id",
            "provider", "model", "usage", "cost", "currency", "status",
            "recorded_at", "previous_hash", "entry_hash",
        }
        if (
            set(ledger_entry) != ledger_fields
            or not isinstance(ledger_request_id, str) or not ledger_request_id.strip()
            or not isinstance(ledger_provider, str) or ledger_provider != value["provider"]
            or not isinstance(ledger_model, str) or ledger_model != value["model"]
            or ledger_usage != usage
            or ledger_cost != cost
            or ledger_currency != currency
            or ledger_status != "committed"
            or not isinstance(ledger_sequence, int) or isinstance(ledger_sequence, bool) or ledger_sequence < 1
            or not cls._is_sha256(ledger_hash)
            or not cls._is_sha256(ledger_previous_hash)
            or not isinstance(ledger_admission_id, str) or not ledger_admission_id.strip()
            or not isinstance(ledger_principal_id, str) or not ledger_principal_id.strip()
            or not isinstance(ledger_recorded_at, str) or not ledger_recorded_at.strip()
        ):
            raise ValueError("agent_executor_result_invalid_ledger_entry")

        try:
            datetime.fromisoformat(ledger_recorded_at.replace("Z", "+00:00"))
            ledger_payload = {
                "sequence": ledger_sequence,
                "request_id": ledger_request_id,
                "principal_id": ledger_principal_id,
                "admission_id": ledger_admission_id,
                "provider": ledger_provider,
                "model": ledger_model,
                "usage": ledger_usage,
                "cost": str(ledger_cost),
                "currency": ledger_currency,
                "status": ledger_status,
                "recorded_at": ledger_recorded_at,
                "previous_hash": ledger_previous_hash,
            }
            expected_ledger_hash = hashlib.sha256(
                json.dumps(ledger_payload, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest()
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("agent_executor_result_invalid_ledger_entry") from exc
        if not hmac.compare_digest(str(ledger_hash), expected_ledger_hash):
            raise ValueError("agent_executor_result_invalid_ledger_entry")

        evidence = value.get("evidence")
        if is_dataclass(evidence):
            evidence = asdict(evidence)
        if not isinstance(evidence, dict):
            raise ValueError("agent_executor_result_missing_evidence")

        evidence_usage = cls._normalize_usage(evidence.get("usage"))
        evidence_cost = evidence.get("cost")
        try:
            evidence_cost = Decimal(str(evidence_cost))
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise ValueError("agent_executor_result_invalid_linked_evidence") from exc

        evidence_hash = evidence.get("evidence_hash")
        evidence_sequence = evidence.get("sequence")
        evidence_previous_hash = evidence.get("previous_hash")
        evidence_recorded_at = evidence.get("recorded_at")
        if (
            set(evidence) != {
                "request_id", "principal_id", "admission_id", "provider", "model",
                "usage", "cost", "currency", "ledger_hash", "sequence",
                "previous_hash", "recorded_at", "evidence_hash",
            }
            or evidence.get("request_id") != ledger_request_id
            or evidence.get("principal_id") != ledger_principal_id
            or evidence.get("admission_id") != ledger_admission_id
            or evidence.get("provider") != value["provider"]
            or evidence.get("model") != value["model"]
            or evidence_usage != usage
            or evidence_cost != cost
            or str(evidence.get("currency") or "").strip().upper() != currency
            or evidence.get("ledger_hash") != ledger_hash
            or not isinstance(evidence_sequence, int) or isinstance(evidence_sequence, bool) or evidence_sequence < 1
            or not cls._is_sha256(evidence_previous_hash)
            or not isinstance(evidence_recorded_at, str) or not evidence_recorded_at.strip()
            or not cls._is_sha256(evidence_hash)
        ):
            raise ValueError("agent_executor_result_invalid_linked_evidence")

        try:
            datetime.fromisoformat(evidence_recorded_at.replace("Z", "+00:00"))
            evidence_payload = {
                "request_id": ledger_request_id,
                "principal_id": ledger_principal_id,
                "admission_id": ledger_admission_id,
                "provider": value["provider"],
                "model": value["model"],
                "usage": evidence_usage,
                "cost": str(evidence_cost),
                "currency": currency,
                "ledger_hash": ledger_hash,
                "sequence": evidence_sequence,
                "previous_hash": evidence_previous_hash,
                "recorded_at": evidence_recorded_at,
            }
            expected_evidence_hash = hashlib.sha256(
                json.dumps(evidence_payload, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest()
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("agent_executor_result_invalid_linked_evidence") from exc
        if not hmac.compare_digest(str(evidence_hash), expected_evidence_hash):
            raise ValueError("agent_executor_result_invalid_linked_evidence")

        ledger_entry["recorded_at"] = ledger_recorded_at
        ledger_entry["usage"] = ledger_usage
        ledger_entry["cost"] = str(ledger_cost)
        ledger_entry["currency"] = ledger_currency
        evidence["recorded_at"] = evidence_recorded_at
        evidence["usage"] = evidence_usage
        evidence["cost"] = str(evidence_cost)
        evidence["currency"] = currency

        return {
            **value,
            "usage": usage,
            "cost": str(cost),
            "currency": currency,
            "ledger_entry": ledger_entry,
            "evidence": evidence,
        }

    def cancel(self, task_id: str) -> dict[str, Any]:
        """Return an explicit cancellation acknowledgement for a task.

        This runtime can acknowledge cancellation only before execution starts.
        Running or terminal work is never reported as cancelled by inference.
        """
        with self._lock:
            task = self._require(task_id)
            if task.status == "cancelled":
                acknowledged = True
                reason = "already_cancelled"
            elif task.status in {"queued", "awaiting_confirmation"}:
                task.status = "cancelled"
                task.error = "cancelled before execution"
                task.updated_at = time.time()
                acknowledged = True
                reason = "cancelled_before_execution"
            else:
                acknowledged = False
                reason = "execution_already_started_or_terminal"
            if acknowledged:
                self._trusted_execution_principals.pop(task_id, None)
            payload = self._task_payload(task)
        self._publish(
            task,
            "task.cancelled" if acknowledged else "task.cancellation_unconfirmed",
            cancellation_acknowledged=acknowledged,
            reason=reason,
        )
        return {
            "task_id": task_id,
            "acknowledged": acknowledged,
            "status": payload["status"],
            "reason": reason,
            "task": payload,
        }

    def get(self, task_id: str) -> dict[str, Any]:
        return self._task_payload(self._require(task_id))

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            return [self._task_payload(task) for task in sorted(self._tasks.values(), key=lambda item: item.created_at, reverse=True)]

    def dashboard(self) -> dict[str, Any]:
        tasks = self.list()
        readiness = self.router.registry.readiness()
        return {
            "runtime": "agent_runtime_2.0",
            "task_count": len(tasks),
            "queued": sum(1 for task in tasks if task["status"] == "queued"),
            "awaiting_confirmation": sum(1 for task in tasks if task["status"] == "awaiting_confirmation"),
            "running": sum(1 for task in tasks if task["status"] == "running"),
            "completed": sum(1 for task in tasks if task["status"] == "completed"),
            "failed": sum(1 for task in tasks if task["status"] == "failed"),
            "event_bus": "active",
            "task_queue": "active",
            "shared_context": "local_persistent",
            # Keep the legacy field for response compatibility; the new
            # explicit name prevents catalog readiness being confused with
            # real provider/executor readiness by newer consumers.
            "agent_readiness": readiness,
            "agent_catalog_readiness": readiness,
            "execution_readiness": {
                "ready": self.executor is not None,
                "status": "configured" if self.executor is not None else "provider_execution_unconfigured",
            },
            "events": self.events.list(limit=20),
        }

    def _require(self, task_id: str) -> RuntimeTask:
        with self._lock:
            try:
                return self._tasks[task_id]
            except KeyError as exc:
                raise ValueError(f"unknown task: {task_id}") from exc

    def _publish(self, task: RuntimeTask, event_type: str, **payload: Any) -> AgentEvent:
        return self.events.publish(
            event_type,
            task.task_id,
            task.selected_agent,
            correlation_id=task.correlation_id,
            run_id=task.run_id,
            **payload,
        )

    @staticmethod
    def _text(value: Any) -> str | None:
        if value is None:
            return None
        text = str(value).strip()
        return text or None

    @staticmethod
    def _task_payload(task: RuntimeTask) -> dict[str, Any]:
        return asdict(task)


# Register a fresh, isolated V2 completion crew before the shared runtime starts.
register_completion_crew(ROUTER.registry)
RUNTIME = AgentTaskQueue()

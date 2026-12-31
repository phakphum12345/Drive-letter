from __future__ import annotations

import hashlib
import json
import os
import time
import threading
import uuid
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from agent_platform import AgentRouter
from agent_runtime import AgentTaskQueue


_FINAL_STEP_STATES = {"completed", "failed", "cancelled"}
_WAITING_STEP_STATES = {"awaiting_confirmation"}
_RECOVERABLE_STEP_STATES = {"planned", "queued", "running", "blocked", "interrupted"}
_RECONCILIATION_STEP_STATES = {"reconciliation_required"}
_TERMINAL_RUN_STATES = {"completed", "failed", "cancelled"}
_MAX_HISTORY_LIMIT = 200
_DEFAULT_MAX_ATTEMPTS = 3
_MAX_ALLOWED_ATTEMPTS = 5
_SENSITIVE_FIELD_MARKERS = (
    "secret", "password", "api_key", "access_token", "refresh_token",
    "authorization", "credential", "private_key", "cookie",
)


def _contains_sensitive_fields(value: Any) -> bool:
    if isinstance(value, dict):
        for key, item in value.items():
            normalized = str(key).strip().casefold().replace("-", "_")
            if any(marker in normalized for marker in _SENSITIVE_FIELD_MARKERS):
                return True
            if _contains_sensitive_fields(item):
                return True
    elif isinstance(value, (list, tuple)):
        return any(_contains_sensitive_fields(item) for item in value)
    elif isinstance(value, str):
        lowered = value.casefold()
        return any(marker in lowered for marker in (
            "bearer ", "-----begin", "ghp_", "github_pat_", "sk-proj-",
            "sk-", "xoxb-", "xoxp-", "akia",
        ))
    return False


@dataclass
class DelegatedStep:
    step_id: str
    objective: str
    requested_agent: str | None = None
    depends_on: tuple[str, ...] = ()
    context: dict[str, Any] = field(default_factory=dict)
    status: str = "planned"
    task_id: str | None = None
    result: dict[str, Any] | None = None
    error: str | None = None
    attempt_count: int = 0
    max_attempts: int = _DEFAULT_MAX_ATTEMPTS
    permission_grant_id: str | None = None
    permission_session_id: str | None = None


@dataclass
class AuditEvent:
    event_id: str
    event_type: str
    timestamp: float
    run_status: str
    step_id: str | None = None
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass
class OrchestrationRun:
    run_id: str
    objective: str
    steps: list[DelegatedStep]
    owner_id: str | None = None
    status: str = "planned"
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    events: list[AuditEvent] = field(default_factory=list)


class AgentOrchestrator:
    """Coordinates Research OS agents and persists durable orchestration state."""

    def __init__(
        self,
        runtime: AgentTaskQueue | None = None,
        router: AgentRouter | None = None,
        storage_path: str | Path | None = None,
        durable_store: Any | None = None,
        permission_store: Any | None = None,
        v3_handoff: Any | None = None,
        require_permission_grants: bool | None = None,
        claimant_id: str | None = None,
        load_existing: bool = True,
    ) -> None:
        self.runtime = runtime or AgentTaskQueue()
        self.router = router or self.runtime.router
        self._runs: dict[str, OrchestrationRun] = {}
        self._execution_lock = threading.RLock()
        self._active_runs: set[str] = set()
        self.durable_store = durable_store
        self.permission_store = permission_store
        if v3_handoff is not None and durable_store is None:
            raise ValueError("V3 handoff requires durable database orchestration")
        self.v3_handoff = v3_handoff
        self.require_permission_grants = (
            durable_store is not None
            if require_permission_grants is None
            else bool(require_permission_grants)
        )
        if self.permission_store is not None and self.durable_store is None:
            raise ValueError("permission grants require durable database orchestration")
        if self.require_permission_grants and (
            self.durable_store is None or self.permission_store is None
        ):
            raise ValueError("database-backed orchestration requires the durable permission store")
        self._claimant_id = claimant_id or f"pid-{os.getpid()}-{uuid.uuid4().hex}"
        self._claim_context = threading.local()
        self.storage_path = self._resolve_storage_path(storage_path)
        if load_existing:
            self._load_runs()

    @staticmethod
    def _resolve_storage_path(storage_path: str | Path | None) -> Path | None:
        if storage_path is not None:
            return Path(storage_path)
        data_dir = os.environ.get("RESEARCH_OS_DATA_DIR", "").strip()
        if not data_dir:
            return None
        return Path(data_dir) / "agents" / "orchestrations.json"

    def create_run(
        self,
        objective: str,
        steps: list[dict[str, Any]],
        *,
        owner_id: str | None = None,
    ) -> dict[str, Any]:
        normalized_owner = str(owner_id or "").strip() or None
        if self.durable_store is not None and not normalized_owner:
            raise ValueError("authenticated owner is required for durable orchestration")
        objective = objective.strip()
        if not objective:
            raise ValueError("objective is required")
        if _contains_sensitive_fields(objective):
            raise ValueError("objective contains credential-like values")
        if not steps:
            raise ValueError("at least one delegated step is required")

        delegated: list[DelegatedStep] = []
        known_ids: set[str] = set()
        for index, item in enumerate(steps, start=1):
            step_id = str(item.get("step_id") or f"step-{index}")
            if step_id in known_ids:
                raise ValueError(f"duplicate step_id: {step_id}")
            known_ids.add(step_id)
            max_attempts = int(item.get("max_attempts", _DEFAULT_MAX_ATTEMPTS))
            if max_attempts < 1 or max_attempts > _MAX_ALLOWED_ATTEMPTS:
                raise ValueError(
                    f"max_attempts for {step_id} must be between 1 and {_MAX_ALLOWED_ATTEMPTS}"
                )
            raw_context = item.get("context") or {}
            if not isinstance(raw_context, dict):
                raise ValueError(f"context for {step_id} must be an object")
            if _contains_sensitive_fields(raw_context):
                raise ValueError(f"context for {step_id} contains secret-like fields")
            step_objective = str(item.get("objective") or "").strip()
            if _contains_sensitive_fields(step_objective):
                raise ValueError(f"objective for {step_id} contains credential-like values")
            delegated.append(
                DelegatedStep(
                    step_id=step_id,
                    objective=step_objective,
                    requested_agent=item.get("requested_agent"),
                    depends_on=tuple(item.get("depends_on") or ()),
                    context=dict(raw_context),
                    max_attempts=max_attempts,
                )
            )

        for step in delegated:
            if not step.objective:
                raise ValueError(f"objective is required for {step.step_id}")
            missing = [dep for dep in step.depends_on if dep not in known_ids]
            if missing:
                raise ValueError(f"unknown dependencies for {step.step_id}: {', '.join(missing)}")

        run = OrchestrationRun(
            str(uuid.uuid4()), objective, delegated, owner_id=normalized_owner
        )
        self._runs[run.run_id] = run
        self._record_event(
            run,
            "run.created",
            detail={"step_count": len(delegated)},
        )
        if self.durable_store is not None:
            self.durable_store.create_run(normalized_owner, self._payload(run))
        else:
            self._persist()
        return self._public_payload(run)

    @staticmethod
    def _dispatch_idempotency_key(
        *, owner_id: str, run_id: str, step_id: str, attempt: int,
        executor_id: str, operation: str,
    ) -> str:
        identity = {
            "schema": "research-os-dispatch-identity/v1",
            "owner_id": str(owner_id),
            "run_id": str(run_id),
            "step_id": str(step_id),
            "attempt": int(attempt),
            "executor_id": str(executor_id),
            "operation": str(operation),
        }
        canonical = json.dumps(identity, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return "ros-dispatch-v1-" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @staticmethod
    def _permission_request_payload(
        run: OrchestrationRun, step: DelegatedStep, attempt: int
    ) -> dict[str, Any]:
        dependencies = [AgentOrchestrator._step(run, dep) for dep in step.depends_on]
        inherited = {
            dep.step_id: dep.result for dep in dependencies if dep.result is not None
        }
        context = {
            **step.context,
            "orchestration_run_id": run.run_id,
            "orchestration_step_id": step.step_id,
            # Server-derived from the authenticated owner; never accept a client scope.
            "orchestration_principal_scope": hashlib.sha256(
                (run.owner_id or "local").encode("utf-8")
            ).hexdigest(),
            "dependency_results": inherited,
            "attempt": attempt,
            "max_attempts": step.max_attempts,
        }
        return {
            "objective": step.objective,
            "requested_agent": step.requested_agent,
            "context": context,
            # The grant authorizes this exact canonical request, not a client flag.
            "confirmed": True,
        }

    @staticmethod
    def _public_permission_grant(grant: dict[str, Any]) -> dict[str, Any]:
        """Return owner-facing grant metadata without session or dispatch credentials."""
        hidden = {"session_id", "dispatch_idempotency_key", "fencing_token"}
        return {key: value for key, value in grant.items() if key not in hidden} | {
            "session_bound": bool(grant.get("session_id"))
        }

    def request_step_permission_grant(
        self, run_id: str, step_id: str, *, owner_id: str,
        principal_id: str, session_id: str,
    ) -> dict[str, Any]:
        if not self.require_permission_grants or self.permission_store is None:
            raise ValueError("durable per-step permission grants are unavailable")
        owner = str(owner_id or "").strip()
        principal = str(principal_id or "").strip()
        session = str(session_id or "").strip()
        if not owner or principal != owner or not session:
            raise PermissionError("permission grant requires the current owner session")
        with self._execution_lock:
            with self._claim_run(run_id, owner):
                run = self._require(run_id, owner_id=owner)
                if run.status in _TERMINAL_RUN_STATES | {"running", "reconciliation_required"} or any(
                    item.status in {"running", "queued", "blocked", "interrupted"}
                    or item.status in _RECONCILIATION_STEP_STATES
                    for item in run.steps
                ):
                    raise ValueError("permission grant cannot be requested during active or unreconciled execution")
                step = self._step(run, step_id)
                if step.status in _FINAL_STEP_STATES or step.status in {"running", "queued"}:
                    raise ValueError("permission grant cannot be requested for this step state")
                dependencies = [self._step(run, dep) for dep in step.depends_on]
                if any(dep.status != "completed" for dep in dependencies):
                    raise ValueError("step dependencies must complete before requesting permission")
                attempt = step.attempt_count + 1
                if attempt > step.max_attempts:
                    raise ValueError("step retry limit exhausted")
                request_payload = self._permission_request_payload(run, step, attempt)
                grant = self.permission_store.request_grant(
                    owner_id=owner,
                    principal_id=principal,
                    session_id=session,
                    run_id=run.run_id,
                    step_id=step.step_id,
                    attempt=attempt,
                    executor_id="research_os.agent_task_queue",
                    operation="agent_task.submit",
                    risk_class="side_effect",
                    request_payload=request_payload,
                )
                step.permission_grant_id = grant["grant_id"]
                step.permission_session_id = session
                step.status = "awaiting_permission"
                step.error = None
                self._record_event(
                    run, "step.permission_grant_requested", step_id=step.step_id,
                    detail={"grant_id": grant["grant_id"], "attempt": attempt,
                            "request_fingerprint": grant["request_fingerprint"]},
                )
                self._refresh_run_status(run)
                self._persist()
                return self._public_permission_grant(grant)

    def get_step_permission_grant(
        self, run_id: str, grant_id: str, *, owner_id: str,
    ) -> dict[str, Any]:
        if not self.require_permission_grants or self.permission_store is None:
            raise ValueError("durable per-step permission grants are unavailable")
        owner = str(owner_id or "").strip()
        if not owner:
            raise PermissionError("permission grant requires the current owner")
        with self._execution_lock:
            run = self._require(run_id, owner_id=owner)
            grant = self.permission_store.get_grant(owner_id=owner, grant_id=grant_id)
            if grant is None or grant["run_id"] != run.run_id:
                raise ValueError("permission grant not found")
            return self._public_permission_grant(grant)

    def decide_step_permission_grant(
        self, run_id: str, grant_id: str, *, owner_id: str,
        approver_id: str, approved: bool, reason: str = "",
    ) -> dict[str, Any]:
        if not self.require_permission_grants or self.permission_store is None:
            raise ValueError("durable per-step permission grants are unavailable")
        owner = str(owner_id or "").strip()
        approver = str(approver_id or "").strip()
        if not owner or approver != owner:
            raise PermissionError("only the current owner may decide this permission grant")
        with self._execution_lock:
            with self._claim_run(run_id, owner):
                run = self._require(run_id, owner_id=owner)
                if run.status in _TERMINAL_RUN_STATES | {"running", "reconciliation_required"} or any(
                    item.status in {"running", "queued", "blocked", "interrupted"}
                    or item.status in _RECONCILIATION_STEP_STATES
                    for item in run.steps
                ):
                    raise ValueError("permission grant cannot be decided during active or unreconciled execution")
                grant = self.permission_store.get_grant(owner_id=owner, grant_id=grant_id)
                if grant is None or grant["run_id"] != run.run_id:
                    raise ValueError("permission grant not found")
                decided = self.permission_store.decide_grant(
                    owner_id=owner, grant_id=grant_id, approver_id=approver,
                    approved=approved, reason=reason,
                )
                return self._public_permission_grant(decided)

    def revoke_step_permission_grant(
        self, run_id: str, grant_id: str, *, owner_id: str, actor_id: str,
        reason: str = "",
    ) -> bool:
        if self.permission_store is None:
            raise ValueError("durable per-step permission grants are unavailable")
        owner = str(owner_id or "").strip()
        if not owner or str(actor_id or "").strip() != owner:
            raise PermissionError("only the current owner may revoke this permission grant")
        with self._execution_lock:
            with self._claim_run(run_id, owner):
                run = self._require(run_id, owner_id=owner)
                grant = self.permission_store.get_grant(owner_id=owner, grant_id=grant_id)
                if grant is None or grant["run_id"] != run.run_id:
                    raise ValueError("permission grant not found")
                return self.permission_store.revoke_grant(
                    owner_id=owner, grant_id=grant_id, actor_id=owner, reason=reason
                )

    def execute(
        self,
        run_id: str,
        confirmed: bool = False,
        *,
        owner_id: str | None = None,
        session_id: str | None = None,
    ) -> dict[str, Any]:
        # The process-local lock is an optimization. When database mode is
        # enabled, the transactional claim below is the cross-process authority.
        with self._execution_lock:
            with self._claim_run(run_id, owner_id):
                if run_id in self._active_runs:
                    raise ValueError("orchestration run is already executing")
                self._active_runs.add(run_id)
                try:
                    return self._execute_claimed(
                        run_id, confirmed=confirmed, owner_id=owner_id,
                        session_id=session_id,
                    )
                finally:
                    self._active_runs.discard(run_id)

    def _execute_claimed(
        self,
        run_id: str,
        confirmed: bool = False,
        *,
        owner_id: str | None = None,
        session_id: str | None = None,
    ) -> dict[str, Any]:
        run = self._require(run_id, owner_id=owner_id)
        if run.status == "cancelled":
            raise ValueError("orchestration run is cancelled")
        if run.status == "reconciliation_required" or any(
            step.status in (
                _RECONCILIATION_STEP_STATES
                | {"interrupted", "running", "queued", "blocked"}
            )
            for step in run.steps
        ):
            raise ValueError(
                "orchestration requires operator reconciliation before execution; "
                "an interrupted step may have completed an external side effect"
            )

        previous_status = run.status
        run.status = "running"
        run.updated_at = time.time()
        self._record_event(
            run,
            "run.execution_started",
            detail={"confirmed": confirmed, "previous_status": previous_status},
        )
        self._persist()

        while True:
            progressed = False
            for step in run.steps:
                if step.status in _FINAL_STEP_STATES | _WAITING_STEP_STATES:
                    continue
                dependencies = [self._step(run, dep) for dep in step.depends_on]
                if any(dep.status in {"failed", "cancelled"} for dep in dependencies):
                    step.status = "failed"
                    step.error = "dependency failed or cancelled"
                    progressed = True
                    self._record_event(
                        run,
                        "step.failed",
                        step_id=step.step_id,
                        detail={"error": step.error},
                    )
                    self._persist()
                    continue
                if not all(dep.status == "completed" for dep in dependencies):
                    continue

                if step.attempt_count >= step.max_attempts:
                    step.status = "failed"
                    step.error = "retry limit exhausted"
                    self._record_event(
                        run,
                        "step.retry_exhausted",
                        step_id=step.step_id,
                        detail={
                            "attempt_count": step.attempt_count,
                            "max_attempts": step.max_attempts,
                        },
                    )
                    self._persist()
                    continue

                if self.require_permission_grants:
                    if not step.permission_grant_id:
                        step.status = "awaiting_permission"
                        step.error = "an explicit per-step permission grant is required"
                        self._record_event(
                            run, "step.awaiting_permission", step_id=step.step_id,
                            detail={"attempt": step.attempt_count + 1},
                        )
                        self._refresh_run_status(run)
                        self._persist()
                        return self._public_payload(run)
                    grant = self.permission_store.get_grant(
                        owner_id=run.owner_id, grant_id=step.permission_grant_id
                    )
                    if grant is None or grant["state"] != "approved":
                        step.status = "awaiting_permission"
                        continue
                    if not session_id or session_id != step.permission_session_id:
                        self.permission_store.revoke_grant(
                            owner_id=run.owner_id,
                            grant_id=step.permission_grant_id,
                            actor_id=run.owner_id,
                            reason="session binding changed before dispatch",
                        )
                        step.permission_grant_id = None
                        step.permission_session_id = None
                        step.status = "awaiting_permission"
                        step.error = "permission grant is bound to a different session; request a new grant"
                        self._record_event(
                            run, "step.permission_grant_session_mismatch", step_id=step.step_id,
                            detail={"attempt": step.attempt_count + 1},
                        )
                        self._refresh_run_status(run)
                        self._persist()
                        return self._public_payload(run)

                attempt_number = step.attempt_count + 1
                permission_payload = self._permission_request_payload(run, step, attempt_number)
                context = dict(permission_payload["context"])
                dispatch_confirmed = True if self.require_permission_grants else bool(confirmed)
                step.attempt_count += 1
                step.status = "running"
                step.error = None
                run.updated_at = time.time()
                self._record_event(
                    run,
                    "step.attempt_started",
                    step_id=step.step_id,
                    detail={
                        "attempt": step.attempt_count,
                        "max_attempts": step.max_attempts,
                    },
                )
                # Persist the ambiguous in-flight state before crossing the
                # executor boundary. An exception must never make it retryable.
                self._persist()
                dispatch_key = None
                dispatch_replayed = False
                if self.durable_store is not None:
                    claim = self._claim_context.claims.get(run.run_id)
                    if claim is None:
                        raise ValueError("durable dispatch requires an active run claim")
                    executor_id = "research_os.agent_task_queue"
                    operation = "agent_task.submit"
                    request_payload = {
                        **permission_payload,
                        "confirmed": dispatch_confirmed,
                    }
                    dispatch_key = self.durable_store.derive_dispatch_idempotency_key(
                        owner_id=run.owner_id,
                        run_id=run.run_id,
                        step_id=step.step_id,
                        attempt=step.attempt_count,
                        executor_id=executor_id,
                        operation=operation,
                    )
                    intent = self.durable_store.prepare_dispatch(
                        claim,
                        step_id=step.step_id,
                        attempt=step.attempt_count,
                        idempotency_key=dispatch_key,
                        executor_id=executor_id,
                        operation=operation,
                        request_payload=request_payload,
                    )
                    if intent["status"] in {"accepted", "completed", "failed"}:
                        task = intent.get("result")
                        if not isinstance(task, dict) or not task.get("task_id"):
                            step.status = "reconciliation_required"
                            step.error = "persisted executor intent has no verifiable task result"
                            run.status = "reconciliation_required"
                            self._record_event(
                                run, "step.reconciliation_required", step_id=step.step_id,
                                detail={"attempt": step.attempt_count, "reason": "stored_dispatch_result_missing"},
                            )
                            self._persist()
                            return self._public_payload(run)
                        dispatch_replayed = True
                    elif intent["status"] == "prepared":
                        if self.require_permission_grants:
                            grant = self.permission_store.get_grant(
                                owner_id=run.owner_id, grant_id=step.permission_grant_id
                            ) if step.permission_grant_id else None
                            try:
                                if grant is None or grant["state"] != "approved":
                                    raise PermissionError("permission_grant_not_usable")
                                if not session_id or session_id != step.permission_session_id:
                                    raise PermissionError("permission_grant_session_mismatch")
                                consumed = self.permission_store.consume_grant(
                                    claim=claim,
                                    grant_id=step.permission_grant_id,
                                    principal_id=run.owner_id,
                                    session_id=session_id,
                                    step_id=step.step_id,
                                    attempt=step.attempt_count,
                                    executor_id=executor_id,
                                    operation=operation,
                                    request_payload=request_payload,
                                    dispatch_idempotency_key=dispatch_key,
                                )
                                if consumed is None:
                                    raise PermissionError("permission_grant_not_usable")
                            except (PermissionError, ValueError):
                                step.status = "awaiting_permission"
                                step.permission_grant_id = None
                                step.permission_session_id = None
                                step.error = "permission grant is no longer usable; request a new grant"
                                self._record_event(
                                    run, "step.permission_grant_rejected", step_id=step.step_id,
                                    detail={"attempt": step.attempt_count},
                                )
                                self._refresh_run_status(run)
                                self._persist()
                                return self._public_payload(run)
                        if self.v3_handoff is not None:
                            # V3DispatchHandoff owns the prepared -> dispatching
                            # transition and the idempotent V3 queue delivery.
                            context["idempotency_key"] = dispatch_key
                            context["request_fingerprint"] = intent["request_fingerprint"]
                        else:
                            started = self.durable_store.transition_dispatch(
                                claim, dispatch_key,
                                expected_status="prepared", status="dispatching",
                            )
                            if started is None:
                                step.status = "reconciliation_required"
                                step.error = "dispatch intent could not enter the executor boundary safely"
                                run.status = "reconciliation_required"
                                self._record_event(
                                    run, "step.reconciliation_required", step_id=step.step_id,
                                    detail={"attempt": step.attempt_count, "reason": "dispatch_start_conflict"},
                                )
                                self._persist()
                                return self._public_payload(run)
                            context["idempotency_key"] = dispatch_key
                            context["request_fingerprint"] = intent["request_fingerprint"]
                    else:
                        # A dispatching intent may already have crossed the
                        # external boundary. Never blindly submit it again.
                        step.status = "reconciliation_required"
                        step.error = "executor dispatch outcome is ambiguous; reconciliation required"
                        run.status = "reconciliation_required"
                        self._record_event(
                            run, "step.reconciliation_required", step_id=step.step_id,
                            detail={"attempt": step.attempt_count, "reason": "dispatch_intent_already_in_flight"},
                        )
                        self._persist()
                        return self._public_payload(run)
                try:
                    if not dispatch_replayed:
                        if self.v3_handoff is not None:
                            delivered = self.v3_handoff.deliver(claim, dispatch_key)
                            delivery_status = str(delivered.get("status") or "")
                            if delivery_status not in {
                                "dispatching", "accepted", "completed", "failed",
                            }:
                                raise ValueError("v3_handoff_reconciliation_required")
                            task = {
                                "task_id": delivered.get("task_id"),
                                "status": "queued",
                                "result": None,
                                "error": None,
                            }
                        else:
                            submit_kwargs = {
                                "requested_agent": step.requested_agent,
                                "context": context,
                                "confirmed": dispatch_confirmed,
                            }
                            # Runtime execution identity comes only from the
                            # authenticated owner stored on the orchestration run.
                            # It is passed out-of-band and never copied into the
                            # user-controlled step context or task response.
                            if isinstance(self.runtime, AgentTaskQueue):
                                submit_kwargs["trusted_principal_id"] = run.owner_id
                            task = self.runtime.submit(step.objective, **submit_kwargs)
                except Exception as exc:
                    if self.durable_store is not None and dispatch_key:
                        claim = self._claim_context.claims.get(run.run_id)
                        if claim is not None:
                            self.durable_store.transition_dispatch(
                                claim, dispatch_key,
                                expected_status="dispatching",
                                status="reconciliation_required",
                            )
                    step.status = "reconciliation_required"
                    step.error = "executor outcome is unknown; reconciliation required"
                    run.status = "reconciliation_required"
                    run.updated_at = time.time()
                    self._record_event(
                        run,
                        "step.reconciliation_required",
                        step_id=step.step_id,
                        detail={"attempt": step.attempt_count, "reason": "submit_exception"},
                    )
                    self._persist()
                    raise RuntimeError(
                        "executor submission outcome is ambiguous; operator reconciliation required"
                    ) from exc

                if self.durable_store is not None and dispatch_key and not dispatch_replayed:
                    claim = self._claim_context.claims.get(run.run_id)
                    executor_status = str(task.get("status") or "")
                    intent_status = {
                        "completed": "completed",
                        "failed": "failed",
                        "awaiting_confirmation": "accepted",
                        "queued": "accepted",
                        "running": "accepted",
                    }.get(executor_status, "reconciliation_required")
                    dispatch_snapshot = {
                        "task_id": task.get("task_id"),
                        "status": executor_status,
                        "result": task.get("result"),
                        "error": task.get("error"),
                    }
                    try:
                        updated_intent = self.durable_store.transition_dispatch(
                            claim,
                            dispatch_key,
                            expected_status="dispatching",
                            status=intent_status,
                            task_id=task.get("task_id"),
                            result=dispatch_snapshot if intent_status != "reconciliation_required" else None,
                        ) if claim is not None else None
                    except ValueError as exc:
                        if claim is not None:
                            self.durable_store.transition_dispatch(
                                claim, dispatch_key,
                                expected_status="dispatching",
                                status="reconciliation_required",
                            )
                        # Store validation errors are fixed internal reason codes;
                        # retain only an allowlisted code for operator diagnostics.
                        safe_store_error = str(exc)
                        if safe_store_error not in {
                            "dispatch_transition_invalid",
                            "dispatch_result_must_be_object",
                            "dispatch_result_contains_secret_like_field",
                            "dispatch_result_too_large",
                        }:
                            safe_store_error = "dispatch_result_rejected"
                        step.status = "reconciliation_required"
                        step.error = "executor result failed safe persistence validation; operator reconciliation required"
                        run.status = "reconciliation_required"
                        self._record_event(
                            run, "step.reconciliation_required", step_id=step.step_id,
                            detail={
                                "attempt": context["attempt"],
                                "reason": "executor_result_persistence_rejected",
                                "storage_error_code": safe_store_error,
                            },
                        )
                        self._persist()
                        return self._public_payload(run)
                    if updated_intent is None:
                        step.status = "reconciliation_required"
                        step.error = "executor result could not be bound to the active dispatch generation"
                        run.status = "reconciliation_required"
                        self._record_event(
                            run, "step.reconciliation_required", step_id=step.step_id,
                            detail={"attempt": context["attempt"], "reason": "dispatch_result_fence_mismatch"},
                        )
                        self._persist()
                        return self._public_payload(run)
                    if intent_status == "reconciliation_required":
                        step.status = "reconciliation_required"
                        step.error = "executor returned an unsupported status; reconciliation required"
                        run.status = "reconciliation_required"
                        self._record_event(
                            run, "step.reconciliation_required", step_id=step.step_id,
                            detail={"attempt": context["attempt"], "reason": "unsupported_executor_status"},
                        )
                        self._persist()
                        return self._public_payload(run)

                if (
                    step.status != "running"
                    or step.attempt_count != context["attempt"]
                    or run.status == "reconciliation_required"
                    or run.status in _TERMINAL_RUN_STATES
                ):
                    # A re-entrant cancellation or newer lifecycle transition
                    # won while the executor call was in flight. Preserve that
                    # state and retain only the returned task reference for
                    # operator reconciliation; never apply a stale completion.
                    step.task_id = task.get("task_id") or step.task_id
                    self._record_event(
                        run,
                        "step.stale_executor_result_ignored",
                        step_id=step.step_id,
                        detail={
                            "attempt": context["attempt"],
                            "executor_status": task.get("status"),
                            "task_id": step.task_id,
                        },
                    )
                    self._persist()
                    return self._public_payload(run)

                if (
                    step.status != "running"
                    or run.status == "reconciliation_required"
                    or run.status in _TERMINAL_RUN_STATES
                ):
                    step.task_id = task.get("task_id") or step.task_id
                    self._record_event(
                        run,
                        "step.stale_confirmation_result_ignored",
                        step_id=step.step_id,
                        detail={"task_id": step.task_id, "executor_status": task.get("status")},
                    )
                    self._persist()
                    return self._public_payload(run)

                executor_result = task.get("result")
                if executor_result is not None and (
                    not isinstance(executor_result, dict)
                    or _contains_sensitive_fields(executor_result)
                ):
                    step.task_id = task.get("task_id") or step.task_id
                    step.status = "reconciliation_required"
                    step.error = "executor result failed safe persistence validation"
                    run.status = "reconciliation_required"
                    self._record_event(
                        run, "step.reconciliation_required", step_id=step.step_id,
                        detail={"attempt": step.attempt_count, "reason": "unsafe_executor_result"},
                    )
                    self._persist()
                    return self._public_payload(run)
                executor_error = task.get("error")
                if executor_error is not None and _contains_sensitive_fields(str(executor_error)):
                    step.task_id = task.get("task_id") or step.task_id
                    step.status = "reconciliation_required"
                    step.error = "executor error omitted because it contained credential-like values"
                    run.status = "reconciliation_required"
                    self._record_event(
                        run, "step.reconciliation_required", step_id=step.step_id,
                        detail={"attempt": step.attempt_count, "reason": "unsafe_executor_error"},
                    )
                    self._persist()
                    return self._public_payload(run)
                step.task_id = task["task_id"]
                step.status = task["status"]
                step.result = executor_result
                step.error = executor_error
                run.updated_at = time.time()
                progressed = True
                self._record_event(
                    run,
                    f"step.{step.status}",
                    step_id=step.step_id,
                    detail={
                        "task_id": step.task_id,
                        "requested_agent": step.requested_agent,
                        "error": step.error,
                        "attempt": step.attempt_count,
                        "max_attempts": step.max_attempts,
                    },
                )
                self._persist()
                if step.status not in (_FINAL_STEP_STATES | _WAITING_STEP_STATES):
                    if step.status not in {
                        "queued", "running", "blocked", "interrupted",
                        "reconciliation_required",
                    }:
                        step.status = "reconciliation_required"
                        step.error = "executor returned an unknown lifecycle state"
                        self._record_event(
                            run,
                            "step.reconciliation_required",
                            step_id=step.step_id,
                            detail={"reason": "unknown_executor_state"},
                        )
                    self._refresh_run_status(run)
                    self._persist()
                    return self._public_payload(run)

            if not progressed:
                break
            if all(
                step.status in _FINAL_STEP_STATES | _WAITING_STEP_STATES
                for step in run.steps
            ):
                break

        self._refresh_run_status(run)
        self._persist()
        return self._public_payload(run)

    def reconcile_executor_callback(
        self, run_id: str, callback_id: str, *, owner_id: str | None = None
    ) -> dict[str, Any]:
        """Apply a verified terminal callback only under a fresh durable claim."""
        if self.durable_store is None:
            raise ValueError("executor callback reconciliation requires database orchestration")
        with self._execution_lock:
            with self._claim_run(run_id, owner_id):
                run = self._require(run_id, owner_id=owner_id)
                claim = self._claim_context.claims.get(run_id)
                if claim is None:
                    raise ValueError("executor callback reconciliation requires an active claim")
                callback = self.durable_store.get_executor_callback(
                    run.owner_id or "", run_id, callback_id
                )
                if callback is None or callback.get("authentication_status") != "verified":
                    raise ValueError("verified executor callback was not found")
                validated_result = None
                if callback.get("status") == "completed":
                    callback_payload = callback.get("payload")
                    raw_result = (
                        callback_payload.get("result")
                        if isinstance(callback_payload, dict) else None
                    )
                    if not isinstance(raw_result, dict):
                        raise ValueError("executor_callback_result_missing_measured_evidence")
                    # A signed callback proves the executor identity, not that
                    # its claimed completion contains canonical measured usage,
                    # a committed ledger entry and hash-linked evidence.
                    # Reuse the same validator as AgentTaskQueue before allowing
                    # this alternate completion path to mutate orchestration.
                    validated_result = AgentTaskQueue._validate_governed_result(raw_result)
                reconciled = self.durable_store.apply_executor_callback(
                    claim, callback_id, allow_stale=True
                )
                if reconciled is None:
                    raise ValueError("verified executor callback was not found")
                step = self._step(run, reconciled["step_id"])
                if step.attempt_count != reconciled["attempt"]:
                    raise ValueError("executor callback attempt no longer matches the step")
                step.task_id = reconciled.get("task_id") or step.task_id
                step.status = reconciled["step_status"]
                step.result = validated_result if step.status == "completed" else None
                # Do not project arbitrary executor exception text into the
                # owner-visible orchestration result or event stream.
                step.error = "executor_callback_failed" if step.status == "failed" else None
                self._record_event(
                    run,
                    "step.executor_callback_reconciled",
                    step_id=step.step_id,
                    detail={
                        "callback_id": callback_id,
                        "attempt": reconciled["attempt"],
                        "task_id": step.task_id,
                        "status": reconciled["status"],
                    },
                )
                self._refresh_run_status(run)
                self._persist()
                return self._public_payload(run)

    def confirm(
        self, run_id: str, *, owner_id: str | None = None,
        session_id: str | None = None,
    ) -> dict[str, Any]:
        # Keep validation, confirmation, persistence and any subsequent dispatch
        # in the same lifecycle critical section. Duplicate requests serialize.
        with self._execution_lock:
            with self._claim_run(run_id, owner_id):
                run = self._require(run_id, owner_id=owner_id)
                if run.status == "cancelled":
                    raise ValueError("orchestration run is cancelled")
                if run.status == "reconciliation_required":
                    raise ValueError(
                        "orchestration requires operator reconciliation before confirmation"
                    )
                waiting = [step for step in run.steps if step.status == "awaiting_confirmation"]
                if self.require_permission_grants:
                    for step in waiting:
                        grant = (
                            self.permission_store.get_grant(
                                owner_id=run.owner_id, grant_id=step.permission_grant_id
                            )
                            if step.permission_grant_id else None
                        )
                        if (
                            grant is None
                            or grant["state"] != "consumed"
                            or not session_id
                            or session_id != step.permission_session_id
                        ):
                            raise PermissionError(
                                "confirmation requires the consumed grant and original owner session"
                            )
                if not waiting:
                    if run.status == "completed":
                        return self._public_payload(run)
                    raise ValueError("orchestration has no pending confirmation")

                self._record_event(run, "run.confirmation_received")
                for step in waiting:
                    # Claim the transition durably before asking the runtime to
                    # confirm. If the task is missing, do not submit a replacement:
                    # its external outcome is unknown and replay could duplicate it.
                    step.status = "running"
                    run.status = "running"
                    run.updated_at = time.time()
                    self._record_event(
                        run, "step.confirmation_started", step_id=step.step_id,
                        detail={"task_id": step.task_id},
                    )
                    self._persist()
                    dispatch_key = None
                    dispatch_claim = None
                    if self.durable_store is not None:
                        dispatch_claim = self._claim_context.claims.get(run.run_id)
                        if dispatch_claim is None or not run.owner_id:
                            step.status = "reconciliation_required"
                            step.error = "confirmation has no active durable dispatch claim"
                            run.status = "reconciliation_required"
                            self._persist()
                            raise ValueError("confirmation requires an active durable dispatch claim")
                        dispatch_key = self.durable_store.derive_dispatch_idempotency_key(
                            owner_id=run.owner_id,
                            run_id=run.run_id,
                            step_id=step.step_id,
                            attempt=step.attempt_count,
                            executor_id="research_os.agent_task_queue",
                            operation="agent_task.submit",
                        )
                        intent = self.durable_store.get_dispatch_intent(
                            run.owner_id, run.run_id, dispatch_key
                        )
                        if intent is None or intent.get("status") != "accepted":
                            step.status = "reconciliation_required"
                            step.error = "confirmed task has no accepted durable dispatch intent"
                            run.status = "reconciliation_required"
                            self._persist()
                            raise ValueError("confirmation dispatch intent is not in an accepted state")
                    try:
                        if not step.task_id:
                            raise ValueError("confirmation task identifier is unavailable")
                        task = self.runtime.confirm(step.task_id)
                    except Exception as exc:
                        if self.durable_store is not None and dispatch_key and dispatch_claim is not None:
                            self.durable_store.transition_dispatch(
                                dispatch_claim, dispatch_key,
                                expected_status="accepted",
                                status="reconciliation_required",
                            )
                        step.status = "reconciliation_required"
                        step.error = "confirmation outcome is unknown; reconciliation required"
                        run.status = "reconciliation_required"
                        run.updated_at = time.time()
                        self._record_event(
                            run, "step.reconciliation_required", step_id=step.step_id,
                            detail={"reason": "confirmation_outcome_unknown"},
                        )
                        self._persist()
                        raise ValueError(
                            "confirmation outcome is ambiguous; operator reconciliation required"
                        ) from exc

                    task_status = str(task.get("status") or "")
                    if self.durable_store is not None and dispatch_key and dispatch_claim is not None:
                        durable_status = {
                            "completed": "completed",
                            "failed": "failed",
                            "reconciliation_required": "reconciliation_required",
                        }.get(task_status)
                        if durable_status is None and task_status not in {
                            "queued", "running", "awaiting_confirmation"
                        }:
                            durable_status = "reconciliation_required"
                        if durable_status is not None:
                            snapshot = {
                                "task_id": task.get("task_id"),
                                "status": task_status,
                                "result": task.get("result"),
                                "error": task.get("error"),
                            }
                            try:
                                updated_intent = self.durable_store.transition_dispatch(
                                    dispatch_claim, dispatch_key,
                                    expected_status="accepted",
                                    status=durable_status,
                                    task_id=task.get("task_id"),
                                    result=snapshot if durable_status in {"completed", "failed"} else None,
                                )
                            except Exception as exc:
                                updated_intent = None
                            if updated_intent is None:
                                step.status = "reconciliation_required"
                                step.error = "confirmed executor result could not be durably recorded"
                                run.status = "reconciliation_required"
                                run.updated_at = time.time()
                                self._record_event(
                                    run, "step.reconciliation_required", step_id=step.step_id,
                                    detail={"reason": "confirmation_result_persistence_failed"},
                                )
                                self._persist()
                                raise ValueError(
                                    "confirmation result could not be durably recorded; reconciliation required"
                                )
                    step.task_id = task.get("task_id") or step.task_id
                    step.status = task_status if task_status in {
                        "completed", "failed", "reconciliation_required",
                        "queued", "running", "awaiting_confirmation",
                    } else "reconciliation_required"
                    step.result = task.get("result") if step.status == "completed" else None
                    step.error = task.get("error") if step.status == "failed" else (
                        "confirmation outcome is unknown; reconciliation required"
                        if step.status == "reconciliation_required" else None
                    )
                    run.updated_at = time.time()
                    self._record_event(
                        run,
                        f"step.{step.status}",
                        step_id=step.step_id,
                        detail={
                            "task_id": step.task_id,
                            "confirmation_recovered": False,
                            "error": step.error,
                            "attempt": step.attempt_count,
                            "max_attempts": step.max_attempts,
                        },
                    )
                    self._persist()
                    if step.status in {"reconciliation_required", "queued", "running", "awaiting_confirmation"}:
                        self._refresh_run_status(run)
                        self._persist()
                        return self._public_payload(run)
                return self.execute(
                    run_id, confirmed=True, owner_id=owner_id, session_id=session_id
                )

    def retry(
        self,
        run_id: str,
        step_id: str | None = None,
        *,
        owner_id: str | None = None,
        session_id: str | None = None,
    ) -> dict[str, Any]:
        # Retry eligibility and reset are part of the same serialized lifecycle
        # transition as the following dispatch.
        with self._execution_lock:
            with self._claim_run(run_id, owner_id):
                run = self._require(run_id, owner_id=owner_id)
                if run.status == "cancelled":
                    raise ValueError("orchestration run is cancelled")
                if run.status == "reconciliation_required" or any(
                    step.status in (
                        _RECONCILIATION_STEP_STATES
                        | {"running", "queued", "blocked", "interrupted"}
                    )
                    for step in run.steps
                ):
                    raise ValueError(
                        "orchestration requires operator reconciliation before retry"
                    )
                candidates = [self._step(run, step_id)] if step_id else list(run.steps)
                retried = 0
                for step in candidates:
                    if step.status != "failed":
                        continue
                    if step.attempt_count >= step.max_attempts:
                        self._record_event(
                            run,
                            "step.retry_rejected",
                            step_id=step.step_id,
                            detail={
                                "reason": "retry limit exhausted",
                                "attempt_count": step.attempt_count,
                                "max_attempts": step.max_attempts,
                            },
                        )
                        continue
                    if step.error and step.error.startswith("dependency failed"):
                        dependencies = [self._step(run, dep) for dep in step.depends_on]
                        if not all(dep.status == "completed" for dep in dependencies):
                            continue
                    step.status = "planned"
                    step.task_id = None
                    step.result = None
                    step.error = None
                    step.permission_grant_id = None
                    step.permission_session_id = None
                    retried += 1
                    self._record_event(
                        run,
                        "step.retry_requested",
                        step_id=step.step_id,
                        detail={
                            "next_attempt": step.attempt_count + 1,
                            "max_attempts": step.max_attempts,
                        },
                    )

                if retried == 0:
                    self._persist()
                    raise ValueError("no retryable failed steps")

                run.status = "planned"
                run.updated_at = time.time()
                self._persist()
                return self.execute(run_id, owner_id=owner_id, session_id=session_id)

    def cancel(self, run_id: str, *, owner_id: str | None = None) -> dict[str, Any]:
        # Cancellation is successful only when the executor returns an explicit,
        # task-bound acknowledgement. Unknown or unsupported outcomes remain
        # reconciliation-required; they are never inferred from a timeout.
        with self._execution_lock:
            with self._claim_run(run_id, owner_id):
                run = self._require(run_id, owner_id=owner_id)
                if run.status == "cancelled":
                    return self._public_payload(run)
                if run.status in {"completed", "failed"}:
                    raise ValueError(f"cannot cancel terminal orchestration run: {run.status}")

                previous_status = run.status
                unresolved = False
                acknowledgement_required = False
                for step in run.steps:
                    if step.status in _FINAL_STEP_STATES:
                        continue

                    acknowledgement = None
                    cancel_task = getattr(self.runtime, "cancel", None)
                    if step.task_id or step.status in {
                        "awaiting_confirmation", "queued", "running", "blocked",
                        "interrupted", "reconciliation_required",
                    }:
                        acknowledgement_required = True
                    if step.task_id and callable(cancel_task):
                        try:
                            acknowledgement = cancel_task(step.task_id)
                        except Exception:
                            acknowledgement = None

                    acknowledged = (
                        isinstance(acknowledgement, dict)
                        and acknowledgement.get("task_id") == step.task_id
                        and acknowledgement.get("acknowledged") is True
                        and acknowledgement.get("status") == "cancelled"
                    )
                    if acknowledged:
                        step.status = "cancelled"
                        step.error = None
                        self._record_event(
                            run,
                            "step.cancelled",
                            step_id=step.step_id,
                            detail={
                                "task_id": step.task_id,
                                "executor_acknowledged": True,
                                "acknowledgement_reason": acknowledgement.get("reason"),
                            },
                        )
                    elif step.status in {
                        "awaiting_confirmation", "queued", "running", "blocked",
                        "interrupted", "reconciliation_required",
                    } or step.task_id:
                        step.status = "reconciliation_required"
                        step.error = (
                            "cancellation requested: executor acknowledgement is unavailable or no matching executor acknowledgement was received"
                        )
                        unresolved = True
                        self._record_event(
                            run,
                            "step.cancellation_unconfirmed",
                            step_id=step.step_id,
                            detail={
                                "task_id": step.task_id,
                                "executor_acknowledged": False,
                            },
                        )
                    else:
                        step.status = "cancelled"
                        step.error = "cancelled before dispatch"
                        self._record_event(
                            run, "step.cancelled", step_id=step.step_id,
                            detail={"task_id": None, "executor_acknowledged": False},
                        )

                run.status = "reconciliation_required" if unresolved else "cancelled"
                run.updated_at = time.time()
                self._record_event(
                    run,
                    "run.cancellation_requested" if unresolved else "run.cancelled",
                    detail={
                        "from": previous_status,
                        "executor_acknowledged": acknowledgement_required and not unresolved,
                    },
                )
                self._persist()
                return self._public_payload(run)

    def get(self, run_id: str, *, owner_id: str | None = None) -> dict[str, Any]:
        return self._payload(self._require(run_id, owner_id=owner_id))

    def timeline(self, run_id: str, *, owner_id: str | None = None) -> list[dict[str, Any]]:
        run = self._require(run_id, owner_id=owner_id)
        return [asdict(event) for event in sorted(run.events, key=lambda item: item.timestamp)]

    def list(
        self,
        *,
        status: str | None = None,
        query: str | None = None,
        agent: str | None = None,
        limit: int | None = None,
        owner_id: str | None = None,
    ) -> list[dict[str, Any]]:
        if limit is not None and (limit < 1 or limit > _MAX_HISTORY_LIMIT):
            raise ValueError(f"limit must be between 1 and {_MAX_HISTORY_LIMIT}")

        normalized_status = status.strip().casefold() if status else None
        normalized_query = query.strip().casefold() if query else None
        normalized_agent = agent.strip().casefold() if agent else None

        if self.durable_store is not None:
            normalized_owner = str(owner_id or "").strip()
            if not normalized_owner:
                return []
            stored = self.durable_store.list_runs(
                normalized_owner, limit=limit or _MAX_HISTORY_LIMIT
            )
            runs = [self._from_payload(item) for item in stored]
            # Database reads are request-local snapshots; never replace a
            # mutating lifecycle's in-memory object from a concurrent GET.
        else:
            runs = sorted(
                self._runs.values(), key=lambda item: item.created_at, reverse=True
            )
        filtered: list[OrchestrationRun] = []
        normalized_owner = str(owner_id or "").strip() if owner_id is not None else None
        for run in runs:
            if normalized_owner is not None and run.owner_id != normalized_owner:
                continue
            if normalized_status and run.status.casefold() != normalized_status:
                continue
            if normalized_agent and not any(
                (step.requested_agent or "").casefold() == normalized_agent
                for step in run.steps
            ):
                continue
            if normalized_query:
                searchable = [run.run_id, run.objective]
                searchable.extend(step.step_id for step in run.steps)
                searchable.extend(step.objective for step in run.steps)
                if not any(normalized_query in value.casefold() for value in searchable):
                    continue
            filtered.append(run)
            if limit is not None and len(filtered) >= limit:
                break

        return [self._public_payload(run) for run in filtered]

    def _refresh_run_status(self, run: OrchestrationRun) -> None:
        previous_status = run.status
        statuses = {step.status for step in run.steps}
        if statuses & _RECONCILIATION_STEP_STATES:
            run.status = "reconciliation_required"
        elif "cancelled" in statuses and statuses <= {"completed", "cancelled"}:
            run.status = "cancelled"
        elif "failed" in statuses:
            run.status = "failed"
        elif "awaiting_confirmation" in statuses:
            run.status = "awaiting_confirmation"
        elif "awaiting_permission" in statuses:
            run.status = "awaiting_permission"
        elif statuses == {"completed"}:
            run.status = "completed"
        elif "interrupted" in statuses:
            run.status = "interrupted"
        else:
            run.status = "blocked"
        run.updated_at = time.time()
        if run.status != previous_status:
            self._record_event(
                run,
                "run.status_changed",
                detail={"from": previous_status, "to": run.status},
            )

    def _load_runs(self) -> None:
        if self.durable_store is not None:
            # Database mode is explicit. Legacy JSON remains untouched and is
            # not imported or owner-backfilled implicitly.
            return
        if self.storage_path is None or not self.storage_path.exists():
            return
        try:
            payload = json.loads(self.storage_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError(
                f"failed to load orchestration state: {self.storage_path}"
            ) from exc

        raw_runs = payload.get("runs", []) if isinstance(payload, dict) else []
        recovered_any = False
        for item in raw_runs:
            steps = []
            for raw_step in item.get("steps", []):
                status = str(raw_step.get("status") or "planned")
                if status in _RECOVERABLE_STEP_STATES and status != "planned":
                    # A queued/running task may already have performed an external
                    # side effect. Never replay it automatically after a restart.
                    status = "reconciliation_required"
                    recovered_any = True
                max_attempts = int(raw_step.get("max_attempts", _DEFAULT_MAX_ATTEMPTS))
                max_attempts = max(1, min(max_attempts, _MAX_ALLOWED_ATTEMPTS))
                steps.append(
                    DelegatedStep(
                        step_id=str(raw_step.get("step_id") or ""),
                        objective=str(raw_step.get("objective") or ""),
                        requested_agent=raw_step.get("requested_agent"),
                        depends_on=tuple(raw_step.get("depends_on") or ()),
                        context=dict(raw_step.get("context") or {}),
                        status=status,
                        task_id=raw_step.get("task_id"),
                        result=raw_step.get("result"),
                        error=raw_step.get("error"),
                        attempt_count=max(0, int(raw_step.get("attempt_count", 0))),
                        max_attempts=max_attempts,
                    )
                )
            events = [
                AuditEvent(
                    event_id=str(raw_event.get("event_id") or uuid.uuid4()),
                    event_type=str(raw_event.get("event_type") or "run.legacy_event"),
                    timestamp=float(raw_event.get("timestamp") or time.time()),
                    run_status=str(raw_event.get("run_status") or item.get("status") or "planned"),
                    step_id=raw_event.get("step_id"),
                    detail=dict(raw_event.get("detail") or {}),
                )
                for raw_event in item.get("events", [])
                if isinstance(raw_event, dict)
            ]
            run = OrchestrationRun(
                run_id=str(item.get("run_id") or ""),
                objective=str(item.get("objective") or ""),
                steps=steps,
                owner_id=str(item.get("owner_id") or "").strip() or None,
                status=str(item.get("status") or "planned"),
                created_at=float(item.get("created_at") or time.time()),
                updated_at=float(item.get("updated_at") or time.time()),
                events=events,
            )
            if run.status not in _TERMINAL_RUN_STATES and (
                run.status in {"running", "blocked"}
                or any(step.status in _RECONCILIATION_STEP_STATES for step in run.steps)
            ):
                previous_status = run.status
                run.status = "reconciliation_required"
                recovered_any = True
                self._record_event(
                    run,
                    "run.recovered_after_restart",
                    detail={
                        "from": previous_status,
                        "to": "reconciliation_required",
                        "reason": "execution outcome is ambiguous; automatic replay is disabled",
                    },
                )
            if run.run_id:
                self._runs[run.run_id] = run

        if recovered_any or raw_runs:
            self._persist()

    def _persist(self) -> None:
        if self.durable_store is not None:
            claims = getattr(self._claim_context, "claims", {})
            active_runs = getattr(self._claim_context, "runs", {})
            for run_id, claim in list(claims.items()):
                run = active_runs.get(run_id)
                if run is None:
                    continue
                renewed = self.durable_store.renew_claim(claim, ttl_seconds=300)
                if renewed is None:
                    raise ValueError(
                        "durable orchestration claim expired; operator reconciliation required"
                    )
                claim.update(renewed)
                if self.durable_store.save_run(claim, self._payload(run)) is None:
                    raise ValueError(
                        "durable orchestration claim was lost; operator reconciliation required"
                    )
            return
        if self.storage_path is None:
            return
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": 3,
            "updated_at": time.time(),
            "runs": [
                self._payload(run)
                for run in sorted(self._runs.values(), key=lambda item: item.created_at)
            ],
        }
        temporary = self.storage_path.with_suffix(self.storage_path.suffix + ".tmp")
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        temporary.replace(self.storage_path)

    def _record_event(
        self,
        run: OrchestrationRun,
        event_type: str,
        *,
        step_id: str | None = None,
        detail: dict[str, Any] | None = None,
    ) -> None:
        run.events.append(
            AuditEvent(
                event_id=str(uuid.uuid4()),
                event_type=event_type,
                timestamp=time.time(),
                run_status=run.status,
                step_id=step_id,
                detail=dict(detail or {}),
            )
        )
        run.updated_at = time.time()

    def _require(
        self,
        run_id: str,
        *,
        owner_id: str | None = None,
    ) -> OrchestrationRun:
        if self.durable_store is not None:
            normalized_owner = str(owner_id or "").strip()
            if not normalized_owner:
                raise ValueError(f"unknown orchestration run: {run_id}")
            payload = self.durable_store.get_run(normalized_owner, run_id)
            if payload is None or payload.get("owner_id") != normalized_owner:
                raise ValueError(f"unknown orchestration run: {run_id}")
            run = self._from_payload(payload)
            claims = getattr(self._claim_context, "claims", {})
            if run_id in claims:
                active_runs = getattr(self._claim_context, "runs", None)
                if active_runs is None:
                    active_runs = {}
                    self._claim_context.runs = active_runs
                active_runs[run_id] = run
            return run
        try:
            run = self._runs[run_id]
        except KeyError as exc:
            raise ValueError(f"unknown orchestration run: {run_id}") from exc
        normalized_owner = str(owner_id or "").strip() if owner_id is not None else None
        if normalized_owner is not None and run.owner_id != normalized_owner:
            # Do not disclose whether another principal owns this run.
            raise ValueError(f"unknown orchestration run: {run_id}")
        return run

    @staticmethod
    def _validated_context(value: Any) -> dict[str, Any]:
        if not isinstance(value, dict) or _contains_sensitive_fields(value):
            raise ValueError("persisted orchestration context contains invalid or secret-like fields")
        return dict(value)

    @staticmethod
    def _validated_result(value: Any) -> dict[str, Any] | None:
        if value is None:
            return None
        if not isinstance(value, dict) or _contains_sensitive_fields(value):
            raise ValueError("persisted orchestration result contains invalid or secret-like fields")
        return dict(value)

    @staticmethod
    def _from_payload(payload: dict[str, Any]) -> OrchestrationRun:
        steps = [
            DelegatedStep(
                step_id=str(item.get("step_id") or ""),
                objective=str(item.get("objective") or ""),
                requested_agent=item.get("requested_agent"),
                depends_on=tuple(item.get("depends_on") or ()),
                context=AgentOrchestrator._validated_context(item.get("context") or {}),
                status=str(item.get("status") or "planned"),
                task_id=item.get("task_id"),
                result=AgentOrchestrator._validated_result(item.get("result")),
                error=item.get("error"),
                attempt_count=int(item.get("attempt_count", 0)),
                max_attempts=int(item.get("max_attempts", _DEFAULT_MAX_ATTEMPTS)),
                permission_grant_id=item.get("permission_grant_id"),
                permission_session_id=item.get("permission_session_id"),
            )
            for item in payload.get("steps", [])
        ]
        events = [
            AuditEvent(
                event_id=str(item.get("event_id") or uuid.uuid4()),
                event_type=str(item.get("event_type") or "run.legacy_event"),
                timestamp=float(item.get("timestamp") or time.time()),
                run_status=str(item.get("run_status") or payload.get("status") or "planned"),
                step_id=item.get("step_id"),
                detail=dict(item.get("detail") or {}),
            )
            for item in payload.get("events", [])
        ]
        return OrchestrationRun(
            run_id=str(payload["run_id"]),
            objective=str(payload.get("objective") or ""),
            steps=steps,
            owner_id=payload.get("owner_id"),
            status=str(payload.get("status") or "planned"),
            created_at=float(payload.get("created_at") or time.time()),
            updated_at=float(payload.get("updated_at") or time.time()),
            events=events,
        )

    @contextmanager
    def _claim_run(self, run_id: str, owner_id: str | None):
        if self.durable_store is None:
            yield
            return
        owner = str(owner_id or "").strip()
        if not owner:
            raise ValueError("authenticated owner is required for durable orchestration")
        claims = getattr(self._claim_context, "claims", None)
        if claims is None:
            claims = {}
            self._claim_context.claims = claims
        active_runs = getattr(self._claim_context, "runs", None)
        if active_runs is None:
            active_runs = {}
            self._claim_context.runs = active_runs
        if run_id in claims:
            if claims[run_id].get("owner_id") != owner:
                raise ValueError(f"unknown orchestration run: {run_id}")
            yield
            return
        claim = self.durable_store.acquire_claim(
            owner, run_id, self._claimant_id, ttl_seconds=300
        )
        if claim is None:
            current = self.durable_store.get_run(owner, run_id)
            if current is None:
                raise ValueError(f"unknown orchestration run: {run_id}")
            if current.get("status") == "reconciliation_required":
                raise ValueError(
                    "orchestration requires operator reconciliation after claim expiry"
                )
            raise ValueError("orchestration run is already claimed by another worker")
        claims[run_id] = claim
        try:
            # Refresh after obtaining the DB claim; never mutate a stale cache.
            self._require(run_id, owner_id=owner)
            yield
        finally:
            claims.pop(run_id, None)
            active_runs.pop(run_id, None)
            self.durable_store.release_claim(claim)

    @staticmethod
    def _step(run: OrchestrationRun, step_id: str) -> DelegatedStep:
        for step in run.steps:
            if step.step_id == step_id:
                return step
        raise ValueError(f"unknown step: {step_id}")

    @staticmethod
    def _payload(run: OrchestrationRun) -> dict[str, Any]:
        # Internal persistence must retain the session binding so a subsequent
        # request can revalidate the same authenticated session before dispatch.
        return asdict(run)

    @staticmethod
    def _public_payload(run: OrchestrationRun) -> dict[str, Any]:
        payload = AgentOrchestrator._payload(run)
        # The session binding is server-side authorization state, not an API
        # field. Never serialize it back to a client or timeline consumer.
        for step in payload.get("steps", []):
            step.pop("permission_session_id", None)
        return payload

    def close(self) -> None:
        if self.durable_store is not None:
            self.durable_store.close()


def _legacy_json_loading_allowed() -> bool:
    backend = os.getenv("RESEARCH_OS_ORCHESTRATION_BACKEND", "").strip().casefold()
    cloud_mode = (
        os.getenv("RENDER", "").strip().casefold() == "true"
        or os.getenv("RESEARCH_OS_RUNTIME_MODE", "").strip().casefold() == "cloud"
    )
    return backend not in {"database"} and not cloud_mode


# Avoid even reading legacy JSON when database mode is selected or cloud mode
# requires an explicit backend. agent_server constructs the authoritative store.
ORCHESTRATOR = AgentOrchestrator(load_existing=_legacy_json_loading_allowed())

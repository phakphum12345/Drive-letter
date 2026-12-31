"""Narrow handoff between durable orchestration dispatch intents and the V3 queue.

State-transition authority:
- ``DurableOrchestrationStore`` owns run claims, fencing tokens, dispatch
  intent identity/status, callback inbox and terminal result evidence.
- ``DurableTaskQueue`` owns task availability, worker leases and task outbox.

The adapter does not create a queue, lease authority, event store or scheduler.
It maps one committed dispatch intent to one deterministic V3 task id, retries
delivery idempotently, and commits callbacks only under the current run claim
and active V3 lease. Ambiguous outcomes move to ``reconciliation_required`` and
quarantine the V3 task so it cannot be blindly replayed.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from v3.research_os_v3.queue import DurableTaskQueue, QueueTask

try:
    from .orchestration_durable_store import DurableOrchestrationStore
except ImportError:  # pragma: no cover - direct tool-directory imports
    from orchestration_durable_store import DurableOrchestrationStore


TERMINAL_DISPATCH_STATUSES = {"completed", "failed"}
TERMINAL_RUN_STATUSES = {"completed", "failed", "cancelled"}


class DispatchHandoffError(RuntimeError):
    """Base error for a rejected or invalid dispatch handoff operation."""


class DispatchHandoffStale(DispatchHandoffError):
    """The run claim/fencing token or V3 queue lease is no longer current."""


class DispatchHandoffConflict(DispatchHandoffError):
    """A duplicate delivery or callback carries conflicting immutable data."""


def task_id_for_dispatch(idempotency_key: str) -> str:
    """Return the deterministic V3 task id for one dispatch idempotency key."""
    key = str(idempotency_key or "").strip()
    if not key:
        raise ValueError("idempotency_key is required")
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
    return "v3-dispatch-" + digest[:32]


def build_queue_task(intent: dict[str, Any]) -> QueueTask:
    """Build the immutable queue payload bound to one dispatch intent."""
    task_id = task_id_for_dispatch(str(intent["idempotency_key"]))
    payload = {
        "handoff_schema": "research-os-v3-handoff/v1",
        "owner_id": intent["owner_id"],
        "run_id": intent["run_id"],
        "step_id": intent["step_id"],
        "attempt": int(intent["attempt"]),
        "idempotency_key": intent["idempotency_key"],
        "request_fingerprint": intent["request_fingerprint"],
        "executor_id": intent["executor_id"],
        "operation": intent["operation"],
        "request_payload": intent["request_payload"],
        "fencing_token": int(intent["fencing_token"]),
    }
    return QueueTask(
        task_id=task_id,
        research_id=f"{intent['owner_id']}:{intent['run_id']}",
        payload=payload,
    )


class V3DispatchHandoff:
    """Deliver, execute and reconcile orchestration dispatch intents on V3."""

    def __init__(self, durable_store: DurableOrchestrationStore, queue: DurableTaskQueue) -> None:
        self.durable = durable_store
        self.queue = queue

    # ------------------------------------------------------------------
    # Internal authority helpers
    # ------------------------------------------------------------------
    def _intent(self, claim: dict[str, Any], idempotency_key: str) -> dict[str, Any]:
        intent = self.durable.get_dispatch_intent(
            claim["owner_id"], claim["run_id"], idempotency_key
        )
        if intent is None:
            raise DispatchHandoffError("dispatch_intent_missing")
        return intent

    def _claim_matches(self, claim: dict[str, Any], intent: dict[str, Any]) -> bool:
        if (
            claim.get("owner_id") != intent.get("owner_id")
            or claim.get("run_id") != intent.get("run_id")
        ):
            return False
        if int(intent.get("fencing_token", -1)) != int(claim.get("fencing_token", -2)):
            return False
        return bool(self.durable.claim_is_current(claim))

    def _result(
        self,
        *,
        status: str,
        action: str,
        task_id: str | None,
        intent: dict[str, Any],
        delivered: bool = False,
        deduplicated: bool = False,
        reconciled: bool = False,
        **extra: Any,
    ) -> dict[str, Any]:
        return {
            "status": status,
            "action": action,
            "task_id": task_id,
            "intent": intent,
            "delivered": delivered,
            "deduplicated": deduplicated,
            "reconciled": reconciled,
            **extra,
        }

    def _mark_dispatch_reconciliation(
        self, claim: dict[str, Any], idempotency_key: str, expected_status: str, reason: str
    ) -> dict[str, Any]:
        if not self.durable.claim_is_current(claim):
            raise DispatchHandoffStale("handoff_claim_stale")
        updated = self.durable.transition_dispatch(
            claim,
            idempotency_key,
            expected_status=expected_status,
            status="reconciliation_required",
        )
        if updated is None:
            fresh = self._intent(claim, idempotency_key)
            if fresh["status"] != "reconciliation_required":
                raise DispatchHandoffStale("handoff_claim_stale")
            updated = fresh
        self.queue.quarantine_task(
            updated.get("task_id") or task_id_for_dispatch(idempotency_key),
            reason=reason,
        )
        return updated

    def _refresh_run_status(self, run: dict[str, Any]) -> None:
        statuses = {str(step.get("status") or "") for step in run.get("steps", [])}
        if "reconciliation_required" in statuses:
            run["status"] = "reconciliation_required"
        elif "cancelled" in statuses and statuses <= {"completed", "cancelled"}:
            run["status"] = "cancelled"
        elif "failed" in statuses:
            run["status"] = "failed"
        elif "awaiting_confirmation" in statuses:
            run["status"] = "awaiting_confirmation"
        elif "awaiting_permission" in statuses:
            run["status"] = "awaiting_permission"
        elif statuses == {"completed"}:
            run["status"] = "completed"
        elif "interrupted" in statuses:
            run["status"] = "interrupted"
        else:
            run["status"] = "blocked"

    def _persist_run_step(self, claim: dict[str, Any], applied: dict[str, Any]) -> None:
        run = self.durable.get_run(claim["owner_id"], claim["run_id"])
        if run is None:
            raise DispatchHandoffError("orchestration_run_missing")
        steps = run.get("steps", [])
        step = next(
            (item for item in steps if item.get("step_id") == applied["step_id"]), None
        )
        if step is None:
            raise DispatchHandoffError("orchestration_step_missing")
        step["task_id"] = applied.get("task_id") or step.get("task_id")
        step["status"] = applied["step_status"]
        if applied["status"] == "completed":
            payload = applied.get("payload")
            raw_result = payload.get("result") if isinstance(payload, dict) else None
            step["result"] = raw_result
            step["error"] = None
        else:
            step["result"] = None
            step["error"] = "executor_callback_failed"
        self._refresh_run_status(run)
        if self.durable.save_run(claim, run) is None:
            raise DispatchHandoffStale("handoff_run_commit_stale")

    def _ensure_run_step_committed(
        self, claim: dict[str, Any], intent: dict[str, Any]
    ) -> None:
        run = self.durable.get_run(claim["owner_id"], claim["run_id"])
        if run is None:
            raise DispatchHandoffError("orchestration_run_missing")
        step = next(
            (item for item in run.get("steps", []) if item.get("step_id") == intent["step_id"]),
            None,
        )
        payload = intent.get("result") or {}
        raw_result = payload.get("result") if isinstance(payload, dict) else None
        if (
            step is not None
            and step.get("status") == intent["status"]
            and (intent["status"] != "completed" or step.get("result") == raw_result)
        ):
            return
        applied = {
            "callback_id": "recovered-terminal-intent",
            "step_id": intent["step_id"],
            "attempt": int(intent["attempt"]),
            "task_id": intent.get("task_id"),
            "status": intent["status"],
            "payload": payload,
            "step_status": intent["status"],
        }
        self._persist_run_step(claim, applied)

    def _finish_queue_task(
        self, task_id: str, lease_id: str, terminal_status: str
    ) -> None:
        state = self.queue.task_status(task_id)
        if state in TERMINAL_DISPATCH_STATUSES:
            return
        if state != "running":
            if state is None:
                raise DispatchHandoffError("handoff_queue_task_missing")
            raise DispatchHandoffStale("handoff_queue_lease_stale")
        if not self.queue.validate_lease(task_id, lease_id):
            raise DispatchHandoffStale("handoff_queue_lease_stale")
        if terminal_status == "completed":
            self.queue.ack(task_id, lease_id)
        else:
            self.queue.fail(task_id, lease_id)

    def _ensure_reconciliation_state(
        self, claim: dict[str, Any], intent: dict[str, Any], reason: str
    ) -> None:
        task_id = intent.get("task_id") or task_id_for_dispatch(intent["idempotency_key"])
        self.queue.quarantine_task(task_id, reason=reason)
        if not self.durable.claim_is_current(claim):
            return
        run = self.durable.get_run(claim["owner_id"], claim["run_id"])
        if run is None:
            return
        steps = run.get("steps", [])
        step = next(
            (item for item in steps if item.get("step_id") == intent["step_id"]), None
        )
        if step is not None and step.get("status") not in TERMINAL_RUN_STATUSES:
            step["status"] = "reconciliation_required"
            step["error"] = reason
            self._refresh_run_status(run)
            self.durable.save_run(claim, run)

    # ------------------------------------------------------------------
    # Public handoff operations
    # ------------------------------------------------------------------
    def deliver(
        self, claim: dict[str, Any], idempotency_key: str
    ) -> dict[str, Any]:
        """Deliver one committed dispatch intent to the V3 queue once."""
        intent = self._intent(claim, idempotency_key)
        status = intent["status"]
        if status == "reconciliation_required":
            return self._result(
                status=status,
                action="reconciliation_required",
                task_id=intent.get("task_id"),
                intent=intent,
            )
        if status in {"dispatching", "accepted"} | TERMINAL_DISPATCH_STATUSES:
            task_id = intent.get("task_id") or task_id_for_dispatch(idempotency_key)
            task = self.queue.get_task(task_id)
            if task is None:
                if status in {"dispatching", "accepted"}:
                    if not self._claim_matches(claim, intent):
                        raise DispatchHandoffStale("handoff_claim_stale")
                    updated = self._mark_dispatch_reconciliation(
                        claim, idempotency_key, status, "queue_task_missing"
                    )
                    return self._result(
                        status="reconciliation_required",
                        action="reconciliation_required",
                        task_id=task_id,
                        intent=updated,
                        reason="queue_task_missing",
                    )
                raise DispatchHandoffError("handoff_queue_task_missing")
            expected_payload = dict(build_queue_task(intent).payload)
            if task.task_id != task_id or dict(task.payload) != expected_payload:
                if status in {"dispatching", "accepted"}:
                    if not self._claim_matches(claim, intent):
                        raise DispatchHandoffStale("handoff_claim_stale")
                    updated = self._mark_dispatch_reconciliation(
                        claim, idempotency_key, status, "queue_task_payload_mismatch"
                    )
                    return self._result(
                        status="reconciliation_required",
                        action="reconciliation_required",
                        task_id=task_id,
                        intent=updated,
                        reason="queue_task_payload_mismatch",
                    )
                raise DispatchHandoffConflict("queue_task_payload_mismatch")
            return self._result(
                status=status,
                action="already_" + status,
                task_id=task_id,
                intent=intent,
                deduplicated=True,
            )
        if status != "prepared":
            raise DispatchHandoffError("dispatch_status_unhandoffable")
        if not self._claim_matches(claim, intent):
            raise DispatchHandoffStale("handoff_claim_stale")

        task = build_queue_task(intent)
        try:
            created = self.queue.enqueue_once(task)
        except ValueError as exc:
            if str(exc) != "queue_task_conflict":
                raise
            updated = self._mark_dispatch_reconciliation(
                claim, idempotency_key, "prepared", "queue_task_conflict"
            )
            return self._result(
                status="reconciliation_required",
                action="reconciliation_required",
                task_id=task.task_id,
                intent=updated,
                reason="queue_task_conflict",
            )

        updated = self.durable.transition_dispatch(
            claim,
            idempotency_key,
            expected_status="prepared",
            status="dispatching",
            task_id=task.task_id,
        )
        if updated is None:
            fresh = self._intent(claim, idempotency_key)
            if fresh["status"] == "dispatching" and fresh.get("task_id") == task.task_id:
                return self._result(
                    status="dispatching",
                    action="deduplicated",
                    task_id=task.task_id,
                    intent=fresh,
                    deduplicated=True,
                )
            if fresh["status"] == "reconciliation_required":
                return self._result(
                    status="reconciliation_required",
                    action="reconciliation_required",
                    task_id=task.task_id,
                    intent=fresh,
                    reason="transition_reconciliation",
                )
            if not self._claim_matches(claim, intent):
                raise DispatchHandoffStale("handoff_claim_stale_after_enqueue")
            updated = self._mark_dispatch_reconciliation(
                claim, idempotency_key, "prepared", "transition_conflict"
            )
            return self._result(
                status="reconciliation_required",
                action="reconciliation_required",
                task_id=task.task_id,
                intent=updated,
                reason="transition_conflict",
            )
        return self._result(
            status="dispatching",
            action="delivered" if created else "deduplicated",
            task_id=task.task_id,
            intent=updated,
            delivered=created,
            deduplicated=not created,
        )

    def reconcile(
        self, claim: dict[str, Any], idempotency_key: str
    ) -> dict[str, Any]:
        """Converge one intent's durable state with the V3 queue after restart."""
        intent = self._intent(claim, idempotency_key)
        status = intent["status"]
        task_id = intent.get("task_id") or task_id_for_dispatch(idempotency_key)
        task = self.queue.get_task(task_id)
        if status == "prepared":
            if task is None:
                return self._result(
                    status="prepared",
                    action="not_delivered",
                    task_id=None,
                    intent=intent,
                )
            expected = dict(build_queue_task(intent).payload)
            if task.task_id != task_id or dict(task.payload) != expected:
                if not self._claim_matches(claim, intent):
                    raise DispatchHandoffStale("handoff_claim_stale")
                updated = self._mark_dispatch_reconciliation(
                    claim, idempotency_key, "prepared", "queue_task_payload_mismatch"
                )
                return self._result(
                    status="reconciliation_required",
                    action="reconciliation_required",
                    task_id=task_id,
                    intent=updated,
                    reconciled=True,
                )
            if not self._claim_matches(claim, intent):
                raise DispatchHandoffStale("handoff_claim_stale")
            updated = self.durable.transition_dispatch(
                claim,
                idempotency_key,
                expected_status="prepared",
                status="dispatching",
                task_id=task_id,
            )
            if updated is None:
                fresh = self._intent(claim, idempotency_key)
                if fresh["status"] == "dispatching" and fresh.get("task_id") == task_id:
                    updated = fresh
                else:
                    raise DispatchHandoffStale("handoff_claim_stale")
            return self._result(
                status="dispatching",
                action="reconciled_delivery",
                task_id=task_id,
                intent=updated,
                reconciled=True,
            )
        if status in {"dispatching", "accepted"}:
            if task is None or task.task_id != task_id or dict(task.payload) != dict(
                build_queue_task(intent).payload
            ):
                if not self._claim_matches(claim, intent):
                    raise DispatchHandoffStale("handoff_claim_stale")
                reason = "queue_task_missing" if task is None else "queue_task_payload_mismatch"
                updated = self._mark_dispatch_reconciliation(
                    claim, idempotency_key, status, reason
                )
                return self._result(
                    status="reconciliation_required",
                    action="reconciliation_required",
                    task_id=task_id,
                    intent=updated,
                    reconciled=True,
                    reason=reason,
                )
            return self._result(
                status=status,
                action="delivery_confirmed",
                task_id=task_id,
                intent=intent,
                reconciled=True,
            )
        if status == "reconciliation_required":
            quarantined = self.queue.quarantine_task(
                task_id, reason="dispatch_reconciliation_required"
            )
            if self.durable.claim_is_current(claim):
                self._ensure_reconciliation_state(
                    claim, intent, "dispatch_reconciliation_required"
                )
            return self._result(
                status=status,
                action="reconciliation_required",
                task_id=task_id,
                intent=intent,
                reconciled=True,
                task_quarantined=quarantined,
            )
        return self._result(
            status=status,
            action="terminal",
            task_id=task_id,
            intent=intent,
        )

    def claim_for_worker(
        self,
        claim: dict[str, Any],
        idempotency_key: str,
        *,
        worker_id: str | None = None,
        lease_seconds: int | None = None,
    ) -> QueueTask:
        """Claim the V3 task bound to an intent under the current run fence."""
        intent = self._intent(claim, idempotency_key)
        if intent["status"] not in ({"dispatching", "accepted"} | TERMINAL_DISPATCH_STATUSES):
            raise DispatchHandoffError("dispatch_not_delivered")
        if not self._claim_matches(claim, intent):
            raise DispatchHandoffStale("handoff_claim_stale")
        task_id = intent.get("task_id") or task_id_for_dispatch(idempotency_key)
        task = self.queue.get_task(task_id)
        if task is None:
            raise DispatchHandoffError("handoff_queue_task_missing")
        if task.task_id != task_id or dict(task.payload) != dict(
            build_queue_task(intent).payload
        ):
            raise DispatchHandoffConflict("handoff_queue_payload_mismatch")
        claimed = self.queue.claim_task(
            task_id, worker_id=worker_id, lease_seconds=lease_seconds
        )
        if claimed is None:
            raise DispatchHandoffError("handoff_task_not_claimable")
        return claimed

    @staticmethod
    def _validate_completed_result(raw_result: Any) -> dict[str, Any]:
        if not isinstance(raw_result, dict):
            raise DispatchHandoffError("completed_result_missing")
        try:
            from .agent_runtime import AgentTaskQueue
        except ImportError:  # pragma: no cover - direct tool-directory imports
            from agent_runtime import AgentTaskQueue
        try:
            return AgentTaskQueue._validate_governed_result(raw_result)
        except Exception as exc:
            raise DispatchHandoffError("completed_result_invalid: " + str(exc)) from exc

    def commit_result(
        self,
        claim: dict[str, Any],
        idempotency_key: str,
        *,
        lease_id: str,
        callback_id: str,
        status: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        """Commit one current worker result into orchestration and V3 queue."""
        if status not in TERMINAL_DISPATCH_STATUSES:
            raise ValueError("callback status must be completed or failed")
        if not isinstance(payload, dict):
            raise ValueError("callback payload must be an object")
        if not str(callback_id or "").strip():
            raise ValueError("callback_id is required")
        intent = self._intent(claim, idempotency_key)
        if intent["status"] == "reconciliation_required":
            raise DispatchHandoffError("dispatch_reconciliation_required")
        task_id = intent.get("task_id") or task_id_for_dispatch(idempotency_key)
        if intent["status"] in TERMINAL_DISPATCH_STATUSES:
            if intent["status"] != status or intent.get("result") != payload:
                raise DispatchHandoffConflict("handoff_terminal_result_conflict")
            replayed = self.acknowledge_existing_result(
                claim, idempotency_key, lease_id=lease_id
            )
            replayed["duplicate"] = True
            return replayed
        if intent["status"] not in {"dispatching", "accepted"}:
            raise DispatchHandoffError("dispatch_not_delivered")
        if not self._claim_matches(claim, intent):
            raise DispatchHandoffStale("handoff_claim_stale")
        if not self.queue.validate_lease(task_id, lease_id):
            raise DispatchHandoffStale("handoff_queue_lease_stale")
        if status == "completed":
            self._validate_completed_result(payload.get("result"))

        callback = self.durable.record_executor_callback(
            executor_id=intent["executor_id"],
            callback_id=callback_id,
            owner_id=intent["owner_id"],
            run_id=intent["run_id"],
            step_id=intent["step_id"],
            attempt=intent["attempt"],
            idempotency_key=idempotency_key,
            request_fingerprint=intent["request_fingerprint"],
            task_id=task_id,
            status=status,
            payload=payload,
            authenticated=True,
        )
        if callback["applicability"] == "conflict":
            fresh = self._intent(claim, idempotency_key)
            return self._result(
                status=fresh["status"],
                action="callback_conflict",
                task_id=task_id,
                intent=fresh,
                callback_id=callback_id,
                callback_applicability=callback["applicability"],
                reason="callback_conflict",
            )
        if callback["applicability"] == "rejected":
            raise DispatchHandoffError("callback_rejected")

        applied = self.durable.apply_executor_callback(claim, callback_id)
        if applied is None:
            fresh = self._intent(claim, idempotency_key)
            if (
                fresh["status"] == status
                and fresh.get("result") == payload
            ):
                applied = {
                    "callback_id": callback_id,
                    "step_id": fresh["step_id"],
                    "attempt": int(fresh["attempt"]),
                    "task_id": fresh.get("task_id"),
                    "status": status,
                    "payload": payload,
                    "step_status": status,
                }
            else:
                raise DispatchHandoffError("callback_apply_failed")

        self._persist_run_step(claim, applied)
        self._finish_queue_task(task_id, lease_id, status)
        return self._result(
            status=status,
            action="completed" if status == "completed" else "failed",
            task_id=task_id,
            intent=self._intent(claim, idempotency_key),
            callback_id=callback_id,
            callback_applicability=callback["applicability"],
        )

    def acknowledge_existing_result(
        self,
        claim: dict[str, Any],
        idempotency_key: str,
        *,
        lease_id: str,
    ) -> dict[str, Any]:
        """Finalize a terminal intent after a crash without re-running work."""
        intent = self._intent(claim, idempotency_key)
        if intent["status"] not in TERMINAL_DISPATCH_STATUSES:
            raise DispatchHandoffError("dispatch_not_terminal")
        if not self._claim_matches(claim, intent):
            raise DispatchHandoffStale("handoff_claim_stale")
        task_id = intent.get("task_id") or task_id_for_dispatch(idempotency_key)
        self._ensure_run_step_committed(claim, intent)
        self._finish_queue_task(task_id, lease_id, intent["status"])
        return self._result(
            status=intent["status"],
            action="acknowledged_terminal_intent",
            task_id=task_id,
            intent=intent,
        )

    def mark_ambiguous(
        self,
        claim: dict[str, Any],
        idempotency_key: str,
        *,
        reason: str = "executor_outcome_unknown",
    ) -> dict[str, Any]:
        """Persist an unknown outcome as reconciliation-required and stop replay."""
        if not str(reason or "").strip():
            raise ValueError("reason is required")
        intent = self._intent(claim, idempotency_key)
        if intent["status"] in TERMINAL_DISPATCH_STATUSES:
            return self._result(
                status=intent["status"],
                action="terminal",
                task_id=intent.get("task_id"),
                intent=intent,
            )
        if intent["status"] == "reconciliation_required":
            self._ensure_reconciliation_state(claim, intent, reason)
            return self._result(
                status="reconciliation_required",
                action="reconciliation_required",
                task_id=intent.get("task_id") or task_id_for_dispatch(idempotency_key),
                intent=intent,
            )
        if not self._claim_matches(claim, intent):
            raise DispatchHandoffStale("handoff_claim_stale")
        updated = self.durable.transition_dispatch(
            claim,
            idempotency_key,
            expected_status=intent["status"],
            status="reconciliation_required",
        )
        if updated is None:
            fresh = self._intent(claim, idempotency_key)
            if fresh["status"] != "reconciliation_required":
                raise DispatchHandoffStale("handoff_claim_stale")
            updated = fresh
        self._ensure_reconciliation_state(claim, updated, reason)
        return self._result(
            status="reconciliation_required",
            action="reconciliation_required",
            task_id=updated.get("task_id") or task_id_for_dispatch(idempotency_key),
            intent=updated,
            reason=reason,
        )

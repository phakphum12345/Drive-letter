from __future__ import annotations

import json
import hashlib
import tempfile
import threading
import unittest
import uuid
from pathlib import Path

from agent_orchestrator import AgentOrchestrator
from agent_platform import AgentRouter
from agent_runtime import AgentTaskQueue, RuntimeTask, SharedContextStore


def _test_executor(task, context):
    usage = {
        "requests": 1,
        "tokens": 1,
        "compute_units": 0,
        "concurrent_jobs": 0,
        "workers": 0,
        "storage_bytes": 0,
        "bandwidth_bytes": 0,
    }
    request_id = "test-request"
    principal_id = "test-principal"
    admission_id = "test-admission"
    recorded_at = "2026-12-20T00:00:00+00:00"
    ledger_payload = {
        "sequence": 1,
        "request_id": request_id,
        "principal_id": principal_id,
        "admission_id": admission_id,
        "provider": "test-provider",
        "model": "test-model",
        "usage": usage,
        "cost": "0",
        "currency": "USD",
        "status": "committed",
        "recorded_at": recorded_at,
        "previous_hash": "0" * 64,
    }
    ledger_hash = hashlib.sha256(
        json.dumps(ledger_payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    evidence_payload = {
        "request_id": request_id,
        "principal_id": principal_id,
        "admission_id": admission_id,
        "provider": "test-provider",
        "model": "test-model",
        "usage": usage,
        "cost": "0",
        "currency": "USD",
        "ledger_hash": ledger_hash,
        "sequence": 1,
        "previous_hash": "0" * 64,
        "recorded_at": recorded_at,
    }
    evidence_hash = hashlib.sha256(
        json.dumps(evidence_payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return {
        "execution": "test_executor",
        "context": context,
        "provider": "test-provider",
        "model": "test-model",
        "text": task.objective,
        "usage": usage,
        "cost": "0",
        "currency": "USD",
        "ledger_entry": {**ledger_payload, "entry_hash": ledger_hash},
        "evidence": {**evidence_payload, "evidence_hash": evidence_hash},
    }

class ControlledRuntime:
    def __init__(self, failures_before_success: int) -> None:
        self.router = AgentRouter()
        self.failures_before_success = failures_before_success
        self.calls = 0

    def submit(self, objective, requested_agent=None, context=None, confirmed=False):
        self.calls += 1
        failed = self.calls <= self.failures_before_success
        return {
            "task_id": str(uuid.uuid4()),
            "status": "failed" if failed else "completed",
            "result": None if failed else {"objective": objective, "context": dict(context or {})},
            "error": "transient test failure" if failed else None,
        }


class DurableOrchestrationTests(unittest.TestCase):
    def _orchestrator(self, root: Path) -> AgentOrchestrator:
        runtime = AgentTaskQueue(context_store=SharedContextStore(root), executor=_test_executor)
        return AgentOrchestrator(
            runtime=runtime,
            storage_path=root / "agents" / "orchestrations.json",
        )

    def test_run_survives_runtime_restart(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = self._orchestrator(root)
            created = first.create_run(
                "research durable orchestration",
                [
                    {
                        "step_id": "research",
                        "objective": "research architecture",
                        "requested_agent": "research",
                    }
                ],
            )

            restarted = self._orchestrator(root)
            restored = restarted.get(created["run_id"])

            self.assertEqual(restored["run_id"], created["run_id"])
            self.assertEqual(restored["objective"], "research durable orchestration")
            self.assertEqual(restored["status"], "planned")
            self.assertEqual(len(restarted.list()), 1)
            self.assertEqual(restored["events"][0]["event_type"], "run.created")

            payload = json.loads(
                (root / "agents" / "orchestrations.json").read_text(encoding="utf-8")
            )
            self.assertEqual(payload["schema_version"], 3)

    def test_audit_timeline_survives_restart_and_history_is_filterable(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = self._orchestrator(root)
            created = first.create_run(
                "research audit history",
                [
                    {
                        "step_id": "research",
                        "objective": "inspect durable audit state",
                        "requested_agent": "research",
                    }
                ],
            )
            completed = first.execute(created["run_id"])
            self.assertEqual(completed["status"], "completed")

            restarted = self._orchestrator(root)
            filtered = restarted.list(
                status="completed",
                query="audit",
                agent="research",
                limit=10,
            )
            self.assertEqual(len(filtered), 1)
            self.assertEqual(filtered[0]["run_id"], created["run_id"])

            timeline = restarted.timeline(created["run_id"])
            event_types = [event["event_type"] for event in timeline]
            self.assertIn("run.created", event_types)
            self.assertIn("run.execution_started", event_types)
            self.assertIn("step.completed", event_types)
            self.assertIn("run.status_changed", event_types)

    def test_ambiguous_interrupted_step_requires_reconciliation_and_is_not_replayed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = self._orchestrator(root)
            created = first.create_run(
                "resume after restart",
                [
                    {
                        "step_id": "research",
                        "objective": "research repository state",
                        "requested_agent": "research",
                    }
                ],
            )
            state_path = root / "agents" / "orchestrations.json"
            payload = json.loads(state_path.read_text(encoding="utf-8"))
            payload["runs"][0]["status"] = "running"
            payload["runs"][0]["steps"][0]["status"] = "running"
            state_path.write_text(json.dumps(payload), encoding="utf-8")

            restarted = self._orchestrator(root)
            restored = restarted.get(created["run_id"])
            self.assertEqual(restored["status"], "reconciliation_required")
            self.assertEqual(restored["steps"][0]["status"], "reconciliation_required")
            self.assertIn(
                "run.recovered_after_restart",
                [event["event_type"] for event in restarted.timeline(created["run_id"])],
            )

            with self.assertRaisesRegex(ValueError, "operator reconciliation"):
                restarted.execute(created["run_id"])
            unchanged = restarted.get(created["run_id"])
            self.assertEqual(unchanged["status"], "reconciliation_required")
            self.assertEqual(unchanged["steps"][0]["status"], "reconciliation_required")

    def test_duplicate_in_process_execute_is_serialized_without_duplicate_dispatch(self) -> None:
        class BlockingRuntime:
            def __init__(self) -> None:
                self.router = AgentRouter()
                self.entered = threading.Event()
                self.release = threading.Event()
                self.calls = 0

            def submit(self, objective, requested_agent=None, context=None, confirmed=False):
                self.calls += 1
                self.entered.set()
                if not self.release.wait(timeout=5):
                    raise RuntimeError("test dispatch timed out")
                return {
                    "task_id": "single-dispatch",
                    "status": "completed",
                    "result": {"objective": objective},
                    "error": None,
                }

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime = BlockingRuntime()
            orchestrator = AgentOrchestrator(
                runtime=runtime,
                storage_path=root / "agents" / "orchestrations.json",
            )
            created = orchestrator.create_run(
                "serialize duplicate dispatch",
                [{"step_id": "research", "objective": "inspect safely", "requested_agent": "research"}],
            )
            results: list[dict] = []
            errors: list[BaseException] = []

            def execute_once() -> None:
                try:
                    results.append(orchestrator.execute(created["run_id"]))
                except BaseException as exc:
                    errors.append(exc)

            first = threading.Thread(target=execute_once)
            second = threading.Thread(target=execute_once)
            first.start()
            self.assertTrue(runtime.entered.wait(timeout=5))
            second.start()
            runtime.release.set()
            first.join(timeout=5)
            second.join(timeout=5)

            self.assertFalse(first.is_alive())
            self.assertFalse(second.is_alive())
            self.assertEqual(errors, [])
            self.assertEqual(len(results), 2)
            self.assertTrue(all(item["status"] == "completed" for item in results))
            self.assertEqual(runtime.calls, 1)

    def test_dispatch_crash_window_is_persisted_before_runtime_submit(self) -> None:
        class AmbiguousRuntime:
            def __init__(self) -> None:
                self.router = AgentRouter()
                self.calls = 0

            def submit(self, objective, requested_agent=None, context=None, confirmed=False):
                self.calls += 1
                raise RuntimeError("simulated ambiguous executor outcome")

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime = AmbiguousRuntime()
            state_path = root / "agents" / "orchestrations.json"
            first = AgentOrchestrator(runtime=runtime, storage_path=state_path)
            created = first.create_run(
                "crash during dispatch",
                [{"step_id": "write", "objective": "perform external write", "requested_agent": "developer"}],
            )

            with self.assertRaisesRegex(RuntimeError, "operator reconciliation"):
                first.execute(created["run_id"], confirmed=True)

            persisted = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(persisted["runs"][0]["steps"][0]["status"], "reconciliation_required")
            self.assertEqual(persisted["runs"][0]["steps"][0]["attempt_count"], 1)
            self.assertEqual(runtime.calls, 1)

            restarted_runtime = AmbiguousRuntime()
            restarted = AgentOrchestrator(runtime=restarted_runtime, storage_path=state_path)
            restored = restarted.get(created["run_id"])
            self.assertEqual(restored["status"], "reconciliation_required")
            self.assertEqual(restored["steps"][0]["status"], "reconciliation_required")
            with self.assertRaisesRegex(ValueError, "operator reconciliation"):
                restarted.execute(created["run_id"], confirmed=True)
            self.assertEqual(restarted_runtime.calls, 0)

    def test_confirmation_after_restart_fails_closed_when_runtime_task_is_missing(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = self._orchestrator(root)
            created = first.create_run(
                "sync shift calendar",
                [
                    {
                        "step_id": "shift",
                        "objective": "analyze shift roster and calendar_sync",
                        "requested_agent": "shift",
                    }
                ],
            )
            waiting = first.execute(created["run_id"])
            self.assertEqual(waiting["status"], "awaiting_confirmation")

            restarted = self._orchestrator(root)
            restored = restarted.get(created["run_id"])
            self.assertEqual(restored["status"], "awaiting_confirmation")

            with self.assertRaisesRegex(ValueError, "operator reconciliation"):
                restarted.confirm(created["run_id"])
            restored_after = restarted.get(created["run_id"])
            self.assertEqual(restored_after["status"], "reconciliation_required")
            self.assertEqual(
                restored_after["steps"][0]["status"], "reconciliation_required"
            )

    def test_bounded_retry_succeeds_before_limit(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime = ControlledRuntime(failures_before_success=1)
            orchestrator = AgentOrchestrator(
                runtime=runtime,
                storage_path=root / "agents" / "orchestrations.json",
            )
            created = orchestrator.create_run(
                "retry transient failure",
                [{"step_id": "research", "objective": "retry me", "max_attempts": 2}],
            )

            first = orchestrator.execute(created["run_id"])
            self.assertEqual(first["status"], "failed")
            self.assertEqual(first["steps"][0]["attempt_count"], 1)

            retried = orchestrator.retry(created["run_id"], "research")
            self.assertEqual(retried["status"], "completed")
            self.assertEqual(retried["steps"][0]["attempt_count"], 2)
            event_types = [event["event_type"] for event in orchestrator.timeline(created["run_id"])]
            self.assertIn("step.retry_requested", event_types)

    def test_retry_limit_is_enforced(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime = ControlledRuntime(failures_before_success=10)
            orchestrator = AgentOrchestrator(
                runtime=runtime,
                storage_path=root / "agents" / "orchestrations.json",
            )
            created = orchestrator.create_run(
                "bounded retry failure",
                [{"step_id": "research", "objective": "always fail", "max_attempts": 2}],
            )
            orchestrator.execute(created["run_id"])
            second = orchestrator.retry(created["run_id"], "research")
            self.assertEqual(second["status"], "failed")
            self.assertEqual(second["steps"][0]["attempt_count"], 2)
            with self.assertRaisesRegex(ValueError, "no retryable failed steps"):
                orchestrator.retry(created["run_id"], "research")

    def test_cancel_is_persistent_and_blocks_execution(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = self._orchestrator(root)
            created = first.create_run(
                "cancel durable run",
                [{"step_id": "research", "objective": "do not execute"}],
            )
            cancelled = first.cancel(created["run_id"])
            self.assertEqual(cancelled["status"], "cancelled")
            self.assertEqual(cancelled["steps"][0]["status"], "cancelled")

            restarted = self._orchestrator(root)
            restored = restarted.get(created["run_id"])
            self.assertEqual(restored["status"], "cancelled")
            with self.assertRaisesRegex(ValueError, "orchestration run is cancelled"):
                restarted.execute(created["run_id"])
            self.assertIn(
                "run.cancelled",
                [event["event_type"] for event in restarted.timeline(created["run_id"])],
            )

    def test_schema_v1_state_migrates_without_data_loss(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state_path = root / "agents" / "orchestrations.json"
            state_path.parent.mkdir(parents=True, exist_ok=True)
            state_path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "updated_at": 1.0,
                        "runs": [
                            {
                                "run_id": "legacy-run",
                                "objective": "preserve v1 durable state",
                                "status": "completed",
                                "created_at": 1.0,
                                "updated_at": 2.0,
                                "steps": [
                                    {
                                        "step_id": "research",
                                        "objective": "legacy research step",
                                        "requested_agent": "research",
                                        "depends_on": [],
                                        "context": {"legacy": True},
                                        "status": "completed",
                                        "task_id": "legacy-task",
                                        "result": {"ok": True},
                                        "error": None,
                                    }
                                ],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )

            orchestrator = AgentOrchestrator(storage_path=state_path)
            migrated = orchestrator.get("legacy-run")
            self.assertEqual(migrated["run_id"], "legacy-run")
            self.assertEqual(migrated["status"], "completed")
            self.assertEqual(migrated["steps"][0]["result"], {"ok": True})
            self.assertEqual(migrated["steps"][0]["attempt_count"], 0)
            self.assertEqual(migrated["steps"][0]["max_attempts"], 3)

            persisted = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(persisted["schema_version"], 3)
            self.assertEqual(persisted["runs"][0]["run_id"], "legacy-run")
            self.assertEqual(persisted["runs"][0]["steps"][0]["step_id"], "research")

    def test_openapi_preserves_v1_routes_and_declares_phase1_extensions(self) -> None:
        contract = Path(__file__).with_name("openapi.yaml").read_text(encoding="utf-8")
        required_paths = [
            "/v1/agents/orchestrations:",
            "/v1/agents/orchestrations/{run_id}:",
            "/v1/agents/orchestrations/{run_id}/execute:",
            "/v1/agents/orchestrations/{run_id}/confirm:",
            "/v1/agents/orchestrations/{run_id}/timeline:",
            "/v1/agents/orchestrations/{run_id}/retry:",
            "/v1/agents/orchestrations/{run_id}/cancel:",
        ]
        for path in required_paths:
            self.assertIn(path, contract)
        self.assertIn("max_attempts:", contract)
        self.assertIn("maximum: 5", contract)
        self.assertIn("maximum: 200", contract)


    def test_confirm_vs_confirm_serializes_confirmation_and_prevents_duplicate_submit(self) -> None:
        class ConfirmationRuntime:
            def __init__(self) -> None:
                self.router = AgentRouter()
                self.confirm_entered = threading.Event()
                self.release_confirm = threading.Event()
                self.confirm_calls = 0

            def submit(self, objective, requested_agent=None, context=None, confirmed=False):
                return {
                    "task_id": "confirmation-task",
                    "status": "awaiting_confirmation",
                    "result": None,
                    "error": None,
                }

            def confirm(self, task_id):
                self.confirm_calls += 1
                self.confirm_entered.set()
                if not self.release_confirm.wait(timeout=5):
                    raise RuntimeError("confirmation test timed out")
                return {
                    "task_id": task_id,
                    "status": "completed",
                    "result": {"ok": True},
                    "error": None,
                }

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime = ConfirmationRuntime()
            orchestrator = AgentOrchestrator(
                runtime=runtime, storage_path=root / "agents" / "orchestrations.json"
            )
            created = orchestrator.create_run(
                "confirm concurrently",
                [{"step_id": "confirm", "objective": "wait for approval"}],
            )
            self.assertEqual(
                orchestrator.execute(created["run_id"])["status"],
                "awaiting_confirmation",
            )
            outcomes: list[dict] = []
            errors: list[BaseException] = []

            def confirm_once() -> None:
                try:
                    outcomes.append(orchestrator.confirm(created["run_id"]))
                except BaseException as exc:
                    errors.append(exc)

            first = threading.Thread(target=confirm_once)
            second = threading.Thread(target=confirm_once)
            first.start()
            self.assertTrue(runtime.confirm_entered.wait(timeout=5))
            second.start()
            runtime.release_confirm.set()
            first.join(timeout=5)
            second.join(timeout=5)

            self.assertFalse(first.is_alive())
            self.assertFalse(second.is_alive())
            self.assertEqual(runtime.confirm_calls, 1)
            self.assertEqual(len(outcomes), 2)
            self.assertEqual(errors, [])
            self.assertEqual(orchestrator.get(created["run_id"])["status"], "completed")

    def test_cancel_during_pending_submit_does_not_claim_executor_cancellation(self) -> None:
        class PendingRuntime:
            def __init__(self) -> None:
                self.router = AgentRouter()
                self.entered = threading.Event()
                self.release = threading.Event()
                self.calls = 0

            def submit(self, objective, requested_agent=None, context=None, confirmed=False):
                self.calls += 1
                self.entered.set()
                if not self.release.wait(timeout=5):
                    raise RuntimeError("submit test timed out")
                return {
                    "task_id": "pending-task",
                    "status": "queued",
                    "result": None,
                    "error": None,
                }

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime = PendingRuntime()
            orchestrator = AgentOrchestrator(
                runtime=runtime, storage_path=root / "agents" / "orchestrations.json"
            )
            created = orchestrator.create_run(
                "cancel pending submit",
                [{"step_id": "dispatch", "objective": "dispatch safely"}],
            )
            execution_result: list[dict] = []
            cancel_result: list[dict] = []

            worker = threading.Thread(
                target=lambda: execution_result.append(orchestrator.execute(created["run_id"]))
            )
            worker.start()
            self.assertTrue(runtime.entered.wait(timeout=5))
            canceller = threading.Thread(
                target=lambda: cancel_result.append(orchestrator.cancel(created["run_id"]))
            )
            canceller.start()
            runtime.release.set()
            worker.join(timeout=5)
            canceller.join(timeout=5)

            self.assertFalse(worker.is_alive())
            self.assertFalse(canceller.is_alive())
            self.assertEqual(runtime.calls, 1)
            self.assertEqual(cancel_result[0]["status"], "reconciliation_required")
            self.assertEqual(cancel_result[0]["steps"][0]["status"], "reconciliation_required")
            self.assertIn(
                "executor acknowledgement is unavailable",
                cancel_result[0]["steps"][0]["error"],
            )
            cancellation_event = next(
                event for event in cancel_result[0]["events"]
                if event["event_type"] == "run.cancellation_requested"
            )
            self.assertFalse(cancellation_event["detail"]["executor_acknowledged"])
            restarted = AgentOrchestrator(
                runtime=AgentTaskQueue(context_store=SharedContextStore(root)),
                storage_path=root / "agents" / "orchestrations.json",
            )
            recovered = restarted.get(created["run_id"])
            self.assertEqual(recovered["status"], "reconciliation_required")
            self.assertEqual(
                recovered["steps"][0]["status"], "reconciliation_required"
            )
            with self.assertRaisesRegex(ValueError, "operator reconciliation"):
                restarted.execute(created["run_id"])

    def test_duplicate_confirm_after_completion_is_idempotent(self) -> None:
        class ImmediateConfirmationRuntime:
            def __init__(self) -> None:
                self.router = AgentRouter()
                self.confirm_calls = 0

            def submit(self, objective, requested_agent=None, context=None, confirmed=False):
                return {
                    "task_id": "completed-confirmation-task",
                    "status": "awaiting_confirmation",
                    "result": None,
                    "error": None,
                }

            def confirm(self, task_id):
                self.confirm_calls += 1
                return {
                    "task_id": task_id,
                    "status": "completed",
                    "result": {"ok": True},
                    "error": None,
                }

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime = ImmediateConfirmationRuntime()
            orchestrator = AgentOrchestrator(
                runtime=runtime, storage_path=root / "agents" / "orchestrations.json"
            )
            created = orchestrator.create_run(
                "duplicate confirmation",
                [{"step_id": "confirm", "objective": "complete once"}],
            )
            orchestrator.execute(created["run_id"])
            first = orchestrator.confirm(created["run_id"])
            second = orchestrator.confirm(created["run_id"])
            self.assertEqual(first["status"], "completed")
            self.assertEqual(second["status"], "completed")
            self.assertEqual(runtime.confirm_calls, 1)


    def test_retry_vs_retry_dispatches_only_one_retry_attempt(self) -> None:
        class BlockingRetryRuntime:
            def __init__(self) -> None:
                self.router = AgentRouter()
                self.calls = 0
                self.retry_entered = threading.Event()
                self.release_retry = threading.Event()

            def submit(self, objective, requested_agent=None, context=None, confirmed=False):
                self.calls += 1
                if self.calls == 1:
                    return {
                        "task_id": "first-failure",
                        "status": "failed",
                        "result": None,
                        "error": "known failure",
                    }
                self.retry_entered.set()
                if not self.release_retry.wait(timeout=5):
                    raise RuntimeError("retry test timed out")
                return {
                    "task_id": "single-retry",
                    "status": "completed",
                    "result": {"ok": True},
                    "error": None,
                }

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime = BlockingRetryRuntime()
            orchestrator = AgentOrchestrator(
                runtime=runtime, storage_path=root / "agents" / "orchestrations.json"
            )
            created = orchestrator.create_run(
                "serialize retry requests",
                [{"step_id": "retry", "objective": "retry once", "max_attempts": 3}],
            )
            orchestrator.execute(created["run_id"])
            results: list[dict] = []
            errors: list[BaseException] = []

            def retry_once() -> None:
                try:
                    results.append(orchestrator.retry(created["run_id"], "retry"))
                except BaseException as exc:
                    errors.append(exc)

            first = threading.Thread(target=retry_once)
            second = threading.Thread(target=retry_once)
            first.start()
            self.assertTrue(runtime.retry_entered.wait(timeout=5))
            second.start()
            runtime.release_retry.set()
            first.join(timeout=5)
            second.join(timeout=5)

            self.assertFalse(first.is_alive())
            self.assertFalse(second.is_alive())
            self.assertEqual(runtime.calls, 2)
            self.assertEqual(len(results), 1)
            self.assertEqual(len(errors), 1)
            self.assertIsInstance(errors[0], ValueError)
            self.assertEqual(orchestrator.get(created["run_id"])["status"], "completed")

    def test_retry_vs_execute_keeps_retry_reset_and_dispatch_atomic(self) -> None:
        class BlockingRetryRuntime:
            def __init__(self) -> None:
                self.router = AgentRouter()
                self.calls = 0
                self.retry_entered = threading.Event()
                self.release_retry = threading.Event()

            def submit(self, objective, requested_agent=None, context=None, confirmed=False):
                self.calls += 1
                if self.calls == 1:
                    return {
                        "task_id": "first-failure",
                        "status": "failed",
                        "result": None,
                        "error": "known failure",
                    }
                self.retry_entered.set()
                if not self.release_retry.wait(timeout=5):
                    raise RuntimeError("retry-vs-execute test timed out")
                return {
                    "task_id": "retry-success",
                    "status": "completed",
                    "result": {"ok": True},
                    "error": None,
                }

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime = BlockingRetryRuntime()
            orchestrator = AgentOrchestrator(
                runtime=runtime, storage_path=root / "agents" / "orchestrations.json"
            )
            created = orchestrator.create_run(
                "serialize retry and execute",
                [{"step_id": "retry", "objective": "retry then execute", "max_attempts": 3}],
            )
            orchestrator.execute(created["run_id"])
            retry_results: list[dict] = []
            execute_results: list[dict] = []
            errors: list[BaseException] = []

            def retry_once() -> None:
                try:
                    retry_results.append(orchestrator.retry(created["run_id"], "retry"))
                except BaseException as exc:
                    errors.append(exc)

            def execute_once() -> None:
                try:
                    execute_results.append(orchestrator.execute(created["run_id"]))
                except BaseException as exc:
                    errors.append(exc)

            retry_worker = threading.Thread(target=retry_once)
            retry_worker.start()
            self.assertTrue(runtime.retry_entered.wait(timeout=5))
            execute_worker = threading.Thread(target=execute_once)
            execute_worker.start()
            runtime.release_retry.set()
            retry_worker.join(timeout=5)
            execute_worker.join(timeout=5)

            self.assertFalse(retry_worker.is_alive())
            self.assertFalse(execute_worker.is_alive())
            self.assertEqual(errors, [])
            self.assertEqual(runtime.calls, 2)
            self.assertEqual(retry_results[0]["status"], "completed")
            self.assertEqual(execute_results[0]["status"], "completed")

    def test_cancel_vs_execute_waits_for_known_submit_outcome(self) -> None:
        class BlockingCompletionRuntime:
            def __init__(self) -> None:
                self.router = AgentRouter()
                self.entered = threading.Event()
                self.release = threading.Event()
                self.calls = 0

            def submit(self, objective, requested_agent=None, context=None, confirmed=False):
                self.calls += 1
                self.entered.set()
                if not self.release.wait(timeout=5):
                    raise RuntimeError("cancel-vs-execute test timed out")
                return {
                    "task_id": "completed-before-cancel",
                    "status": "completed",
                    "result": {"ok": True},
                    "error": None,
                }

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime = BlockingCompletionRuntime()
            orchestrator = AgentOrchestrator(
                runtime=runtime, storage_path=root / "agents" / "orchestrations.json"
            )
            created = orchestrator.create_run(
                "serialize cancel and execute",
                [{"step_id": "work", "objective": "finish before cancel"}],
            )
            execution: list[dict] = []
            cancel_errors: list[BaseException] = []

            executor = threading.Thread(
                target=lambda: execution.append(orchestrator.execute(created["run_id"]))
            )
            executor.start()
            self.assertTrue(runtime.entered.wait(timeout=5))

            def cancel_once() -> None:
                try:
                    orchestrator.cancel(created["run_id"])
                except BaseException as exc:
                    cancel_errors.append(exc)

            canceller = threading.Thread(target=cancel_once)
            canceller.start()
            runtime.release.set()
            executor.join(timeout=5)
            canceller.join(timeout=5)

            self.assertFalse(executor.is_alive())
            self.assertFalse(canceller.is_alive())
            self.assertEqual(runtime.calls, 1)
            self.assertEqual(execution[0]["status"], "completed")
            self.assertEqual(len(cancel_errors), 1)
            self.assertIsInstance(cancel_errors[0], ValueError)
            self.assertEqual(orchestrator.get(created["run_id"])["status"], "completed")


    def test_restart_after_retry_dispatch_exception_requires_reconciliation(self) -> None:
        class RetryCrashRuntime:
            def __init__(self) -> None:
                self.router = AgentRouter()
                self.calls = 0

            def submit(self, objective, requested_agent=None, context=None, confirmed=False):
                self.calls += 1
                if self.calls == 1:
                    return {
                        "task_id": "known-failure",
                        "status": "failed",
                        "result": None,
                        "error": "known failure before retry",
                    }
                raise RuntimeError("ambiguous retry dispatch outcome")

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state_path = root / "agents" / "orchestrations.json"
            runtime = RetryCrashRuntime()
            orchestrator = AgentOrchestrator(runtime=runtime, storage_path=state_path)
            created = orchestrator.create_run(
                "recover retry crash safely",
                [{"step_id": "retry", "objective": "never duplicate retry", "max_attempts": 3}],
            )
            first = orchestrator.execute(created["run_id"])
            self.assertEqual(first["status"], "failed")

            with self.assertRaisesRegex(RuntimeError, "operator reconciliation"):
                orchestrator.retry(created["run_id"], "retry")
            self.assertEqual(runtime.calls, 2)
            persisted = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(
                persisted["runs"][0]["steps"][0]["status"], "reconciliation_required"
            )

            restarted_runtime = RetryCrashRuntime()
            restarted = AgentOrchestrator(
                runtime=restarted_runtime, storage_path=state_path
            )
            recovered = restarted.get(created["run_id"])
            self.assertEqual(recovered["status"], "reconciliation_required")
            self.assertEqual(
                recovered["steps"][0]["status"], "reconciliation_required"
            )
            with self.assertRaisesRegex(ValueError, "operator reconciliation"):
                restarted.retry(created["run_id"], "retry")
            self.assertEqual(restarted_runtime.calls, 0)


    def test_stale_submit_completion_cannot_overwrite_cancellation_reconciliation(self) -> None:
        class ReentrantCancellationRuntime:
            def __init__(self) -> None:
                self.router = AgentRouter()
                self.orchestrator = None
                self.cancel_result = None
                self.calls = 0

            def submit(self, objective, requested_agent=None, context=None, confirmed=False):
                self.calls += 1
                self.cancel_result = self.orchestrator.cancel(
                    context["orchestration_run_id"]
                )
                return {
                    "task_id": "late-completion-task",
                    "status": "completed",
                    "result": {"side_effect": "may-have-completed"},
                    "error": None,
                }

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime = ReentrantCancellationRuntime()
            orchestrator = AgentOrchestrator(
                runtime=runtime, storage_path=root / "agents" / "orchestrations.json"
            )
            runtime.orchestrator = orchestrator
            created = orchestrator.create_run(
                "late completion after cancellation",
                [{"step_id": "dispatch", "objective": "complete after cancel request"}],
            )

            result = orchestrator.execute(created["run_id"])

            self.assertEqual(runtime.calls, 1)
            self.assertEqual(runtime.cancel_result["status"], "reconciliation_required")
            self.assertEqual(result["status"], "reconciliation_required")
            self.assertEqual(result["steps"][0]["status"], "reconciliation_required")
            self.assertEqual(result["steps"][0]["task_id"], "late-completion-task")
            self.assertIsNone(result["steps"][0]["result"])
            event_types = [event["event_type"] for event in result["events"]]
            self.assertIn("step.cancellation_unconfirmed", event_types)
            self.assertIn("step.stale_executor_result_ignored", event_types)


    def test_executor_cancellation_acknowledgement_is_task_bound(self) -> None:
        class AcknowledgingRuntime:
            def __init__(self) -> None:
                self.router = AgentRouter()
                self.cancelled: list[str] = []

            def submit(self, objective, requested_agent=None, context=None, confirmed=False):
                return {
                    "task_id": "awaiting-confirmation-task",
                    "status": "awaiting_confirmation",
                    "result": None,
                    "error": None,
                }

            def cancel(self, task_id):
                self.cancelled.append(task_id)
                return {
                    "task_id": task_id,
                    "acknowledged": True,
                    "status": "cancelled",
                    "reason": "cancelled_before_execution",
                }

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime = AcknowledgingRuntime()
            orchestrator = AgentOrchestrator(
                runtime=runtime, storage_path=root / "agents" / "orchestrations.json"
            )
            created = orchestrator.create_run(
                "cancel pending confirmation",
                [{"step_id": "pending", "objective": "await confirmation"}],
            )
            waiting = orchestrator.execute(created["run_id"])
            self.assertEqual(waiting["steps"][0]["status"], "awaiting_confirmation")

            cancelled = orchestrator.cancel(created["run_id"])
            self.assertEqual(runtime.cancelled, ["awaiting-confirmation-task"])
            self.assertEqual(cancelled["status"], "cancelled")
            self.assertEqual(cancelled["steps"][0]["status"], "cancelled")
            self.assertIsNone(cancelled["steps"][0]["error"])
            event = next(
                item for item in cancelled["events"]
                if item["event_type"] == "step.cancelled"
            )
            self.assertTrue(event["detail"]["executor_acknowledged"])

    def test_mismatched_executor_cancellation_ack_requires_reconciliation(self) -> None:
        class MismatchedAcknowledgementRuntime:
            def __init__(self) -> None:
                self.router = AgentRouter()

            def submit(self, objective, requested_agent=None, context=None, confirmed=False):
                return {
                    "task_id": "expected-task",
                    "status": "awaiting_confirmation",
                    "result": None,
                    "error": None,
                }

            def cancel(self, task_id):
                return {
                    "task_id": "different-task",
                    "acknowledged": True,
                    "status": "cancelled",
                    "reason": "untrusted_ack",
                }

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            orchestrator = AgentOrchestrator(
                runtime=MismatchedAcknowledgementRuntime(),
                storage_path=root / "agents" / "orchestrations.json",
            )
            created = orchestrator.create_run(
                "reject mismatched cancellation acknowledgement",
                [{"step_id": "pending", "objective": "await confirmation"}],
            )
            orchestrator.execute(created["run_id"])
            result = orchestrator.cancel(created["run_id"])
            self.assertEqual(result["status"], "reconciliation_required")
            self.assertEqual(result["steps"][0]["status"], "reconciliation_required")
            self.assertIn("no matching executor acknowledgement", result["steps"][0]["error"])

    def test_runtime_cancel_acknowledges_only_pre_execution_tasks(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            runtime = AgentTaskQueue(context_store=SharedContextStore(directory))
            pending = RuntimeTask(
                task_id="pending-runtime-task",
                objective="pending",
                requested_agent=None,
                context={},
                status="awaiting_confirmation",
            )
            running = RuntimeTask(
                task_id="running-runtime-task",
                objective="running",
                requested_agent=None,
                context={},
                status="running",
            )
            runtime._tasks[pending.task_id] = pending
            runtime._tasks[running.task_id] = running

            acknowledged = runtime.cancel(pending.task_id)
            rejected = runtime.cancel(running.task_id)
            self.assertTrue(acknowledged["acknowledged"])
            self.assertEqual(acknowledged["status"], "cancelled")
            self.assertFalse(rejected["acknowledged"])
            self.assertEqual(rejected["status"], "running")


    def test_execute_vs_confirm_serializes_submit_before_confirmation(self) -> None:
        class BlockingSubmitRuntime:
            def __init__(self) -> None:
                self.router = AgentRouter()
                self.submit_entered = threading.Event()
                self.release_submit = threading.Event()
                self.submit_calls = 0
                self.confirm_calls = 0

            def submit(self, objective, requested_agent=None, context=None, confirmed=False):
                self.submit_calls += 1
                self.submit_entered.set()
                if not self.release_submit.wait(timeout=5):
                    raise RuntimeError("execute-vs-confirm submit timed out")
                return {
                    "task_id": "execute-confirm-task",
                    "status": "awaiting_confirmation",
                    "result": None,
                    "error": None,
                }

            def confirm(self, task_id):
                self.confirm_calls += 1
                return {
                    "task_id": task_id,
                    "status": "completed",
                    "result": {"confirmed": True},
                    "error": None,
                }

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime = BlockingSubmitRuntime()
            orchestrator = AgentOrchestrator(
                runtime=runtime, storage_path=root / "agents" / "orchestrations.json"
            )
            created = orchestrator.create_run(
                "execute races confirmation",
                [{"step_id": "work", "objective": "await confirmation"}],
            )
            outcomes: list[dict] = []
            errors: list[BaseException] = []

            def execute_once() -> None:
                try:
                    outcomes.append(orchestrator.execute(created["run_id"]))
                except BaseException as exc:
                    errors.append(exc)

            def confirm_once() -> None:
                try:
                    outcomes.append(orchestrator.confirm(created["run_id"]))
                except BaseException as exc:
                    errors.append(exc)

            executor = threading.Thread(target=execute_once)
            executor.start()
            self.assertTrue(runtime.submit_entered.wait(timeout=5))
            confirmer = threading.Thread(target=confirm_once)
            confirmer.start()
            runtime.release_submit.set()
            executor.join(timeout=5)
            confirmer.join(timeout=5)

            self.assertFalse(executor.is_alive())
            self.assertFalse(confirmer.is_alive())
            self.assertEqual(errors, [])
            self.assertEqual(runtime.submit_calls, 1)
            self.assertEqual(runtime.confirm_calls, 1)
            self.assertEqual(orchestrator.get(created["run_id"])["status"], "completed")

    def test_confirm_vs_cancel_preserves_confirmed_terminal_result(self) -> None:
        class BlockingConfirmRuntime:
            def __init__(self) -> None:
                self.router = AgentRouter()
                self.confirm_entered = threading.Event()
                self.release_confirm = threading.Event()
                self.cancel_calls = 0

            def submit(self, objective, requested_agent=None, context=None, confirmed=False):
                return {
                    "task_id": "confirm-cancel-task",
                    "status": "awaiting_confirmation",
                    "result": None,
                    "error": None,
                }

            def confirm(self, task_id):
                self.confirm_entered.set()
                if not self.release_confirm.wait(timeout=5):
                    raise RuntimeError("confirm-vs-cancel timed out")
                return {
                    "task_id": task_id,
                    "status": "completed",
                    "result": {"completed": True},
                    "error": None,
                }

            def cancel(self, task_id):
                self.cancel_calls += 1
                return {
                    "task_id": task_id,
                    "acknowledged": True,
                    "status": "cancelled",
                    "reason": "cancelled_before_execution",
                }

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime = BlockingConfirmRuntime()
            orchestrator = AgentOrchestrator(
                runtime=runtime, storage_path=root / "agents" / "orchestrations.json"
            )
            created = orchestrator.create_run(
                "confirmation races cancellation",
                [{"step_id": "work", "objective": "await confirmation"}],
            )
            orchestrator.execute(created["run_id"])
            confirm_results: list[dict] = []
            cancel_errors: list[BaseException] = []

            confirmer = threading.Thread(
                target=lambda: confirm_results.append(orchestrator.confirm(created["run_id"]))
            )
            confirmer.start()
            self.assertTrue(runtime.confirm_entered.wait(timeout=5))

            def cancel_once() -> None:
                try:
                    orchestrator.cancel(created["run_id"])
                except BaseException as exc:
                    cancel_errors.append(exc)

            canceller = threading.Thread(target=cancel_once)
            canceller.start()
            runtime.release_confirm.set()
            confirmer.join(timeout=5)
            canceller.join(timeout=5)

            self.assertFalse(confirmer.is_alive())
            self.assertFalse(canceller.is_alive())
            self.assertEqual(runtime.cancel_calls, 0)
            self.assertEqual(len(confirm_results), 1)
            self.assertEqual(confirm_results[0]["status"], "completed")
            self.assertEqual(len(cancel_errors), 1)
            self.assertIsInstance(cancel_errors[0], ValueError)
            self.assertEqual(orchestrator.get(created["run_id"])["status"], "completed")

    def test_retry_vs_cancel_preserves_retry_terminal_result(self) -> None:
        class BlockingRetryRuntime:
            def __init__(self) -> None:
                self.router = AgentRouter()
                self.calls = 0
                self.retry_entered = threading.Event()
                self.release_retry = threading.Event()

            def submit(self, objective, requested_agent=None, context=None, confirmed=False):
                self.calls += 1
                if self.calls == 1:
                    return {
                        "task_id": "first-failed-attempt",
                        "status": "failed",
                        "result": None,
                        "error": "retryable test failure",
                    }
                self.retry_entered.set()
                if not self.release_retry.wait(timeout=5):
                    raise RuntimeError("retry-vs-cancel timed out")
                return {
                    "task_id": "retry-completed-task",
                    "status": "completed",
                    "result": {"retried": True},
                    "error": None,
                }

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime = BlockingRetryRuntime()
            orchestrator = AgentOrchestrator(
                runtime=runtime, storage_path=root / "agents" / "orchestrations.json"
            )
            created = orchestrator.create_run(
                "retry races cancellation",
                [{"step_id": "work", "objective": "retry once", "max_attempts": 2}],
            )
            self.assertEqual(orchestrator.execute(created["run_id"])["status"], "failed")
            retry_results: list[dict] = []
            cancel_errors: list[BaseException] = []

            retrier = threading.Thread(
                target=lambda: retry_results.append(
                    orchestrator.retry(created["run_id"], "work")
                )
            )
            retrier.start()
            self.assertTrue(runtime.retry_entered.wait(timeout=5))

            def cancel_once() -> None:
                try:
                    orchestrator.cancel(created["run_id"])
                except BaseException as exc:
                    cancel_errors.append(exc)

            canceller = threading.Thread(target=cancel_once)
            canceller.start()
            runtime.release_retry.set()
            retrier.join(timeout=5)
            canceller.join(timeout=5)

            self.assertFalse(retrier.is_alive())
            self.assertFalse(canceller.is_alive())
            self.assertEqual(runtime.calls, 2)
            self.assertEqual(len(retry_results), 1)
            self.assertEqual(retry_results[0]["status"], "completed")
            self.assertEqual(len(cancel_errors), 1)
            self.assertIsInstance(cancel_errors[0], ValueError)
            self.assertEqual(orchestrator.get(created["run_id"])["status"], "completed")

    def test_cancel_vs_cancel_is_idempotent_and_acknowledges_once(self) -> None:
        class AcknowledgingRuntime:
            def __init__(self) -> None:
                self.router = AgentRouter()
                self.cancel_calls = 0

            def submit(self, objective, requested_agent=None, context=None, confirmed=False):
                return {
                    "task_id": "cancel-twice-task",
                    "status": "awaiting_confirmation",
                    "result": None,
                    "error": None,
                }

            def cancel(self, task_id):
                self.cancel_calls += 1
                return {
                    "task_id": task_id,
                    "acknowledged": True,
                    "status": "cancelled",
                    "reason": "cancelled_before_execution",
                }

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime = AcknowledgingRuntime()
            orchestrator = AgentOrchestrator(
                runtime=runtime, storage_path=root / "agents" / "orchestrations.json"
            )
            created = orchestrator.create_run(
                "cancel the same run twice",
                [{"step_id": "work", "objective": "await confirmation"}],
            )
            orchestrator.execute(created["run_id"])
            results: list[dict] = []
            barrier = threading.Barrier(2)

            def cancel_once() -> None:
                barrier.wait(timeout=5)
                results.append(orchestrator.cancel(created["run_id"]))

            first = threading.Thread(target=cancel_once)
            second = threading.Thread(target=cancel_once)
            first.start()
            second.start()
            first.join(timeout=5)
            second.join(timeout=5)

            self.assertFalse(first.is_alive())
            self.assertFalse(second.is_alive())
            self.assertEqual(runtime.cancel_calls, 1)
            self.assertEqual(len(results), 2)
            self.assertEqual([item["status"] for item in results], ["cancelled", "cancelled"])


if __name__ == "__main__":
    unittest.main()

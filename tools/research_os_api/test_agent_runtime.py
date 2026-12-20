import json
import hashlib
import os
from datetime import datetime, timezone
from decimal import Decimal
import tempfile
import unittest
from dataclasses import dataclass
from unittest.mock import patch

from agent_platform import AgentRegistry, AgentRouter
from agent_runtime import AgentEventBus, AgentTaskQueue, SharedContextStore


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

class AgentRuntimeTest(unittest.TestCase):
    def _runtime(self, tmp: str, router: AgentRouter | None = None) -> AgentTaskQueue:
        return AgentTaskQueue(
            router=router,
            event_bus=AgentEventBus(),
            context_store=SharedContextStore(tmp),
            executor=_test_executor,
        )

    def test_read_only_task_routes_and_completes(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"RESEARCH_OS_DATA_DIR": tmp}, clear=False):
            runtime = self._runtime(tmp)
            task = runtime.submit("review github repository workflow")
            self.assertEqual(task["selected_agent"], "github")
            self.assertEqual(task["status"], "completed")
            self.assertEqual(task["result"]["execution"], "test_executor")
            events = runtime.events.list(task_id=task["task_id"])
            self.assertEqual([event["event_type"] for event in events], ["task.queued", "task.started", "task.completed"])

    def test_unconfigured_runtime_fails_closed_without_completion_event(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = AgentTaskQueue(context_store=SharedContextStore(tmp))
            task = runtime.submit("review repository without configured executor")
            self.assertEqual(task["status"], "failed")
            self.assertEqual(task["error"], "provider_execution_unconfigured")
            self.assertIsNone(task["result"])
            event_types = [
                event["event_type"]
                for event in runtime.events.list(task_id=task["task_id"])
            ]
            self.assertEqual(
                event_types,
                ["task.queued", "task.started", "task.failed"],
            )
            self.assertNotIn("task.completed", event_types)
            dashboard = runtime.dashboard()
            self.assertTrue(dashboard["agent_catalog_readiness"]["ready"])
            self.assertFalse(dashboard["execution_readiness"]["ready"])
            self.assertEqual(
                dashboard["execution_readiness"]["status"],
                "provider_execution_unconfigured",
            )

    def test_placeholder_executor_result_cannot_complete_task(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = AgentTaskQueue(
                context_store=SharedContextStore(tmp),
                executor=lambda task, context: {"execution": "runtime_ready"},
            )
            task = runtime.submit("reject placeholder completion")
            self.assertEqual(task["status"], "reconciliation_required")
            self.assertEqual(
                task["error"],
                "placeholder_execution_cannot_complete",
            )
            self.assertIsNone(task["result"])

    def test_executor_without_measured_evidence_cannot_complete_task(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = AgentTaskQueue(
                context_store=SharedContextStore(tmp),
                executor=lambda task, context: {
                    "execution": "test_executor",
                    "provider": "test-provider",
                    "model": "test-model",
                    "text": "unmeasured output",
                    "currency": "USD",
                },
            )
            task = runtime.submit("reject unmeasured executor output")
            self.assertEqual(task["status"], "reconciliation_required")
            self.assertEqual(task["error"], "agent_executor_result_missing_usage_measurement")
            self.assertIsNone(task["result"])

    def test_executor_result_is_json_safe_before_orchestration_persistence(self):
        with tempfile.TemporaryDirectory() as tmp:
            @dataclass
            class ProviderExecutionEnvelope:
                execution: str
                context: dict
                provider: str
                model: str
                text: str
                usage: dict
                cost: str
                currency: str
                ledger_entry: dict
                evidence: dict
                admission_snapshot: dict

            def dataclass_executor(task, context):
                result = _test_executor(task, context)
                return ProviderExecutionEnvelope(
                    **result,
                    admission_snapshot={
                        "reserved_cost": Decimal("1.250"),
                        "created_at": datetime(2026, 12, 20, tzinfo=timezone.utc),
                        "scopes": frozenset({"agent:execute", "agent:read"}),
                    },
                )

            runtime = AgentTaskQueue(
                context_store=SharedContextStore(tmp),
                executor=dataclass_executor,
            )
            task = runtime.submit("summarize project metadata")
            self.assertEqual(task["status"], "completed")
            self.assertIn("admission_snapshot", task["result"])
            serialized = json.dumps(task, sort_keys=True)
            self.assertIn('"reserved_cost": "1.250"', serialized)
            self.assertIn("2026-12-20T00:00:00+00:00", serialized)
            self.assertIn('"scopes": ["agent:execute", "agent:read"]', serialized)

    def test_unconfigured_executor_fails_without_reconciliation(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = AgentTaskQueue(
                context_store=SharedContextStore(tmp),
                executor=None,
            )
            task = runtime.submit("summarize project metadata")
            self.assertEqual(task["status"], "failed")
            self.assertEqual(task["error"], "provider_execution_unconfigured")
            self.assertFalse(
                any(
                    event["event_type"] == "task.reconciliation_required"
                    for event in runtime.events.list(task_id=task["task_id"])
                )
            )
    def test_malformed_usage_measurement_cannot_complete_task(self):
        with tempfile.TemporaryDirectory() as tmp:
            def malformed_executor(task, context):
                result = _test_executor(task, context)
                result["usage"]["tokens"] = True
                result["ledger_entry"]["usage"]["tokens"] = True
                result["evidence"]["usage"]["tokens"] = True
                return result

            runtime = AgentTaskQueue(
                context_store=SharedContextStore(tmp),
                executor=malformed_executor,
            )
            task = runtime.submit("reject malformed usage")
            self.assertEqual(task["status"], "reconciliation_required")
            self.assertEqual(
                task["error"],
                "agent_executor_result_invalid_usage_measurement",
            )
            self.assertIsNone(task["result"])

    def test_evidence_must_link_to_the_committed_ledger_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            def unlinked_executor(task, context):
                result = _test_executor(task, context)
                result["evidence"]["ledger_hash"] = "c" * 64
                return result

            runtime = AgentTaskQueue(
                context_store=SharedContextStore(tmp),
                executor=unlinked_executor,
            )
            task = runtime.submit("reject unlinked evidence")
            self.assertEqual(task["status"], "reconciliation_required")
            self.assertEqual(
                task["error"],
                "agent_executor_result_invalid_linked_evidence",
            )
            self.assertIsNone(task["result"])

    def test_tampered_usage_ledger_hash_cannot_complete_task(self):
        with tempfile.TemporaryDirectory() as tmp:
            def tampered_executor(task, context):
                result = _test_executor(task, context)
                result["ledger_entry"]["recorded_at"] = "2026-12-20T00:00:01+00:00"
                return result

            runtime = AgentTaskQueue(
                context_store=SharedContextStore(tmp),
                executor=tampered_executor,
            )
            task = runtime.submit("reject tampered usage ledger")
            self.assertEqual(task["status"], "reconciliation_required")
            self.assertEqual(
                task["error"],
                "agent_executor_result_invalid_ledger_entry",
            )
            self.assertIsNone(task["result"])

    def test_tampered_evidence_hash_cannot_complete_task(self):
        with tempfile.TemporaryDirectory() as tmp:
            def tampered_executor(task, context):
                result = _test_executor(task, context)
                result["evidence"]["recorded_at"] = "2026-12-20T00:00:01+00:00"
                return result

            runtime = AgentTaskQueue(
                context_store=SharedContextStore(tmp),
                executor=tampered_executor,
            )
            task = runtime.submit("reject tampered execution evidence")
            self.assertEqual(task["status"], "reconciliation_required")
            self.assertEqual(
                task["error"],
                "agent_executor_result_invalid_linked_evidence",
            )
            self.assertIsNone(task["result"])

    def test_provider_exception_text_is_not_exposed_in_task_or_events(self):
        with tempfile.TemporaryDirectory() as tmp:
            secret = "Bear" + "er " + "test-" + "secret-that-must-not-escape"

            def leaking_executor(task, context):
                raise RuntimeError(
                    "provider request failed; Authorization: " + secret
                )

            runtime = AgentTaskQueue(
                context_store=SharedContextStore(tmp),
                executor=leaking_executor,
            )
            task = runtime.submit("summarize project metadata")
            events = runtime.events.list(task_id=task["task_id"])
            serialized = json.dumps({"task": task, "events": events})

            self.assertEqual(task["status"], "reconciliation_required")
            self.assertEqual(task["error"], "agent_execution_failed")
            self.assertNotIn(secret, serialized)
            self.assertNotIn("Authorization", serialized)

    def test_runtime_events_preserve_correlation_and_orchestration_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = self._runtime(tmp)
            task = runtime.submit(
                "research runtime observability",
                requested_agent="research",
                context={
                    "orchestration_run_id": "run-observe-1",
                    "correlation_id": "corr-observe-1",
                },
            )
            self.assertEqual(task["run_id"], "run-observe-1")
            self.assertEqual(task["correlation_id"], "corr-observe-1")
            self.assertEqual(task["result"]["run_id"], "run-observe-1")
            events = runtime.events.list(task_id=task["task_id"])
            self.assertTrue(events)
            self.assertEqual({event["run_id"] for event in events}, {"run-observe-1"})
            self.assertEqual(
                {event["correlation_id"] for event in events},
                {"corr-observe-1"},
            )

    def test_developer_task_uses_developer_agent(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = self._runtime(tmp, AgentRouter(AgentRegistry()))
            task = runtime.submit("debug code api build", confirmed=True)
            self.assertEqual(task["selected_agent"], "developer")
            self.assertEqual(task["status"], "completed")

    def test_explicit_resource_admission_denial_is_deterministic_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = AgentTaskQueue(
                context_store=SharedContextStore(tmp),
                executor=lambda task, context: {
                    "request_id": "denied-request",
                    "admission": {
                        "decision": "deny",
                        "reason": "policy_denied",
                        "reservation_id": None,
                    },
                    "route": None,
                },
            )
            task = runtime.submit("summarize project metadata")
            self.assertEqual(task["status"], "failed")
            self.assertEqual(task["error"], "resource_admission_denied")
            self.assertIsNone(task["result"])
            events = runtime.events.list(task_id=task["task_id"])
            self.assertEqual(events[-1]["event_type"], "task.failed")
            self.assertEqual(events[-1]["payload"]["admission_decision"], "deny")

    def test_concurrent_confirmation_dispatches_executor_only_once(self):
        import threading
        from concurrent.futures import ThreadPoolExecutor

        with tempfile.TemporaryDirectory() as tmp:
            entered = threading.Event()
            release = threading.Event()
            calls = {"count": 0}
            calls_lock = threading.Lock()

            def blocking_executor(task, context):
                with calls_lock:
                    calls["count"] += 1
                entered.set()
                if not release.wait(timeout=5):
                    raise TimeoutError("test executor release timed out")
                return _test_executor(task, context)

            runtime = AgentTaskQueue(
                context_store=SharedContextStore(tmp),
                executor=blocking_executor,
            )
            pending = runtime.submit("analyze shift roster and calendar_sync")
            self.assertEqual(pending["status"], "awaiting_confirmation")

            with ThreadPoolExecutor(max_workers=2) as pool:
                first = pool.submit(runtime.confirm, pending["task_id"])
                self.assertTrue(entered.wait(timeout=5))
                second = pool.submit(runtime.execute, pending["task_id"])
                duplicate = second.result(timeout=5)
                release.set()
                completed = first.result(timeout=5)

            self.assertEqual(completed["status"], "completed")
            self.assertEqual(duplicate["status"], "running")
            self.assertEqual(calls["count"], 1)
            events = runtime.events.list(task_id=pending["task_id"])
            self.assertEqual(
                sum(event["event_type"] == "task.started" for event in events),
                1,
            )

    def test_write_capable_task_waits_for_confirmation(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = self._runtime(tmp)
            task = runtime.submit("analyze shift roster and calendar_sync")
            self.assertEqual(task["selected_agent"], "shift")
            self.assertTrue(task["requires_confirmation"])
            self.assertEqual(task["status"], "awaiting_confirmation")

            confirmed = runtime.confirm(task["task_id"])
            self.assertTrue(confirmed["confirmed"])
            self.assertEqual(confirmed["status"], "completed")

    def test_shared_context_is_persisted_locally(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = SharedContextStore(tmp)
            store.merge("shared:research", {"project": "Research OS"})
            reloaded = SharedContextStore(tmp)
            self.assertEqual(reloaded.get("shared:research")["project"], "Research OS")

    def test_runtime_dashboard_reports_active_components(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = self._runtime(tmp, AgentRouter(AgentRegistry()))
            dashboard = runtime.dashboard()
            self.assertEqual(dashboard["runtime"], "agent_runtime_2.0")
            self.assertEqual(dashboard["event_bus"], "active")
            self.assertEqual(dashboard["task_queue"], "active")
            self.assertEqual(dashboard["shared_context"], "local_persistent")
            self.assertTrue(dashboard["agent_readiness"]["ready"])
            self.assertEqual(dashboard["agent_readiness"]["ready_count"], 6)
            self.assertTrue(dashboard["agent_catalog_readiness"]["ready"])
            self.assertTrue(dashboard["execution_readiness"]["ready"])
            self.assertEqual(dashboard["execution_readiness"]["status"], "configured")


if __name__ == "__main__":
    unittest.main()

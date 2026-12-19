from __future__ import annotations

import tempfile
import json
import hashlib
import unittest

from agent_orchestrator import AgentOrchestrator
from agent_platform import AgentRouter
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

class AgentOrchestratorTests(unittest.TestCase):
    def _orchestrator(self) -> AgentOrchestrator:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        runtime = AgentTaskQueue(
            event_bus=AgentEventBus(),
            context_store=SharedContextStore(self.temp.name),
            executor=_test_executor,
        )
        return AgentOrchestrator(runtime=runtime)

    def test_server_owner_scope_overrides_untrusted_step_context(self) -> None:
        orchestrator = self._orchestrator()
        run = orchestrator.create_run(
            "Owner-bound execution",
            [{
                "step_id": "inspect",
                "objective": "summarize repository metadata",
                "requested_agent": "research",
                "context": {
                    "orchestration_principal_scope": "attacker-controlled-scope",
                    "orchestration_run_id": "forged-run",
                    "orchestration_step_id": "forged-step",
                },
            }],
            owner_id="verified-owner-123",
        )
        result = orchestrator.execute(run["run_id"], owner_id="verified-owner-123")
        context = result["steps"][0]["result"]["context"]
        self.assertEqual(context["orchestration_run_id"], run["run_id"])
        self.assertEqual(context["orchestration_step_id"], "inspect")
        self.assertEqual(
            context["orchestration_principal_scope"],
            hashlib.sha256(b"verified-owner-123").hexdigest(),
        )
        self.assertNotEqual(
            context["orchestration_principal_scope"],
            "attacker-controlled-scope",
        )
    def test_dependency_chain_passes_previous_result_to_next_step(self) -> None:
        orchestrator = self._orchestrator()
        run = orchestrator.create_run(
            "Research a repository and review its workflow",
            [
                {
                    "step_id": "research",
                    "objective": "research architecture evidence",
                    "requested_agent": "research",
                },
                {
                    "step_id": "github",
                    "objective": "review github repository workflow",
                    "requested_agent": "github",
                    "depends_on": ["research"],
                },
            ],
        )

        result = orchestrator.execute(run["run_id"])

        self.assertEqual(result["status"], "completed")
        self.assertEqual([step["status"] for step in result["steps"]], ["completed", "completed"])
        dependency_results = result["steps"][1]["result"]["context"]["dependency_results"]
        self.assertIn("research", dependency_results)
        self.assertEqual(dependency_results["research"]["agent_id"], "research")

    def test_write_capable_step_waits_for_confirmation_then_completes(self) -> None:
        orchestrator = self._orchestrator()
        run = orchestrator.create_run(
            "Analyze roster and prepare calendar synchronization",
            [
                {
                    "step_id": "shift-write",
                    "objective": "analyze shift roster and calendar_sync",
                    "requested_agent": "shift",
                }
            ],
        )

        waiting = orchestrator.execute(run["run_id"])
        self.assertEqual(waiting["status"], "awaiting_confirmation")
        self.assertEqual(waiting["steps"][0]["status"], "awaiting_confirmation")

        confirmed = orchestrator.confirm(run["run_id"])
        self.assertEqual(confirmed["status"], "completed")
        self.assertEqual(confirmed["steps"][0]["status"], "completed")

    def test_ambiguous_provider_timeout_requires_reconciliation_before_retry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            runtime = AgentTaskQueue(
                event_bus=AgentEventBus(),
                context_store=SharedContextStore(tmp),
                executor=lambda _task, _context: (_ for _ in ()).throw(
                    TimeoutError("provider response timed out after submission")
                ),
            )
            orchestrator = AgentOrchestrator(runtime=runtime)
            run = orchestrator.create_run(
                "Ambiguous provider request",
                [{
                    "step_id": "analysis",
                    "objective": "summarize project metadata",
                    "requested_agent": "research",
                }],
            )

            result = orchestrator.execute(run["run_id"])
            self.assertEqual(result["status"], "reconciliation_required")
            self.assertEqual(
                result["steps"][0]["status"], "reconciliation_required"
            )
            self.assertEqual(
                result["steps"][0]["error"], "provider_execution_timeout"
            )
            with self.assertRaisesRegex(ValueError, "operator reconciliation before retry"):
                orchestrator.retry(run["run_id"])
            self.assertEqual(runtime.list()[0]["status"], "reconciliation_required")
    def test_failed_dependency_prevents_dependent_execution(self) -> None:
        class FailingRuntime:
            def __init__(self) -> None:
                self.router = AgentRouter()
                self.calls: list[str] = []

            def submit(self, objective, requested_agent=None, context=None, confirmed=False):
                self.calls.append(objective)
                if objective == "fail first":
                    return {
                        "task_id": "failed-task",
                        "status": "failed",
                        "result": None,
                        "error": "simulated failure",
                    }
                return {
                    "task_id": "unexpected-task",
                    "status": "completed",
                    "result": {"agent_id": requested_agent},
                    "error": None,
                }

            def confirm(self, task_id):
                raise AssertionError("confirm should not be called")

        runtime = FailingRuntime()
        orchestrator = AgentOrchestrator(runtime=runtime, router=runtime.router)
        run = orchestrator.create_run(
            "Failure propagation",
            [
                {
                    "step_id": "first",
                    "objective": "fail first",
                    "requested_agent": "research",
                },
                {
                    "step_id": "second",
                    "objective": "must not execute",
                    "requested_agent": "github",
                    "depends_on": ["first"],
                },
            ],
        )

        result = orchestrator.execute(run["run_id"])

        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["steps"][0]["error"], "simulated failure")
        self.assertEqual(result["steps"][1]["error"], "dependency failed or cancelled")
        self.assertEqual(runtime.calls, ["fail first"])

    def test_owner_scope_and_legacy_unowned_runs_fail_closed(self) -> None:
        import json
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            storage = Path(tmp) / "orchestrations.json"
            storage.parent.mkdir(parents=True, exist_ok=True)
            storage.write_text(
                json.dumps({
                    "schema_version": 2,
                    "runs": [{
                        "run_id": "legacy-unowned",
                        "objective": "legacy private workflow",
                        "steps": [],
                        "status": "completed",
                    }],
                }),
                encoding="utf-8",
            )
            runtime = AgentTaskQueue(
                event_bus=AgentEventBus(),
                context_store=SharedContextStore(tmp),
            )
            orchestrator = AgentOrchestrator(runtime=runtime, storage_path=storage)
            first = orchestrator.create_run(
                "owner one workflow",
                [{"step_id": "one", "objective": "private one"}],
                owner_id="owner-one",
            )
            second = orchestrator.create_run(
                "owner two workflow",
                [{"step_id": "two", "objective": "private two"}],
                owner_id="owner-two",
            )

            self.assertEqual(
                [item["run_id"] for item in orchestrator.list(owner_id="owner-one")],
                [first["run_id"]],
            )
            self.assertEqual(
                [item["run_id"] for item in orchestrator.list(owner_id="owner-two")],
                [second["run_id"]],
            )
            for run_id in (second["run_id"], "legacy-unowned"):
                with self.assertRaisesRegex(ValueError, "unknown orchestration run"):
                    orchestrator.get(run_id, owner_id="owner-one")
            self.assertEqual(orchestrator.get(first["run_id"], owner_id="owner-one")["owner_id"], "owner-one")

            reloaded = AgentOrchestrator(runtime=runtime, storage_path=storage)
            self.assertEqual(len(reloaded.list(owner_id="owner-one")), 1)
            self.assertEqual(len(reloaded.list(owner_id="owner-two")), 1)
            with self.assertRaisesRegex(ValueError, "unknown orchestration run"):
                reloaded.get("legacy-unowned", owner_id="owner-one")

    def test_rejects_duplicate_and_missing_dependencies(self) -> None:
        orchestrator = self._orchestrator()
        with self.assertRaises(ValueError):
            orchestrator.create_run(
                "duplicate",
                [
                    {"step_id": "same", "objective": "one"},
                    {"step_id": "same", "objective": "two"},
                ],
            )
        with self.assertRaises(ValueError):
            orchestrator.create_run(
                "missing dependency",
                [
                    {
                        "step_id": "one",
                        "objective": "one",
                        "depends_on": ["does-not-exist"],
                    }
                ],
            )


if __name__ == "__main__":
    unittest.main()

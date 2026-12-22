from __future__ import annotations

import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import agent_orchestrator
from agent_orchestrator import AgentOrchestrator
from agent_platform import AgentRouter
from cloud_local_store import CloudLocalStore
from orchestration_durable_store import DurableOrchestrationStore


class BlockingRuntime:
    def __init__(self):
        self.router = AgentRouter()
        self.entered = threading.Event()
        self.release = threading.Event()
        self.calls = 0

    def submit(self, objective, requested_agent=None, context=None, confirmed=False):
        self.calls += 1
        self.entered.set()
        if not self.release.wait(timeout=10):
            raise RuntimeError("durable orchestration test timed out")
        return {
            "task_id": "durable-single-dispatch",
            "status": "completed",
            "result": {"objective": objective},
            "error": None,
        }


class CountingRuntime:
    def __init__(self):
        self.router = AgentRouter()
        self.calls = 0

    def submit(self, objective, requested_agent=None, context=None, confirmed=False):
        self.calls += 1
        return {
            "task_id": "must-not-dispatch",
            "status": "completed",
            "result": {},
            "error": None,
        }


class DurableAgentOrchestratorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {
            "RESEARCH_OS_RUNTIME_MODE": "local",
            "RESEARCH_OS_DATABASE_URL": "",
            "RENDER": "",
        }, clear=False)
        self.env.start()
        self.db_path = Path(self.temp.name) / "orchestration.sqlite3"
        self.store_one = CloudLocalStore(sqlite_path=self.db_path)
        self.store_two = CloudLocalStore(sqlite_path=self.db_path)
        self.durable_one = DurableOrchestrationStore(self.store_one)
        self.durable_two = DurableOrchestrationStore(self.store_two)

    def tearDown(self):
        self.store_one.close()
        self.store_two.close()
        self.env.stop()
        self.temp.cleanup()

    def test_legacy_json_loader_is_disabled_for_database_and_cloud_modes(self):
        with patch.dict(os.environ, {
            "RENDER": "",
            "RESEARCH_OS_RUNTIME_MODE": "local",
            "RESEARCH_OS_ORCHESTRATION_BACKEND": "database",
        }, clear=False):
            self.assertFalse(agent_orchestrator._legacy_json_loading_allowed())

        with patch.dict(os.environ, {
            "RENDER": "true",
            "RESEARCH_OS_RUNTIME_MODE": "local",
            "RESEARCH_OS_ORCHESTRATION_BACKEND": "",
        }, clear=False):
            self.assertFalse(agent_orchestrator._legacy_json_loading_allowed())

        with patch.dict(os.environ, {
            "RENDER": "",
            "RESEARCH_OS_RUNTIME_MODE": "local",
            "RESEARCH_OS_ORCHESTRATION_BACKEND": "json",
        }, clear=False):
            self.assertTrue(agent_orchestrator._legacy_json_loading_allowed())

    def test_lifecycle_uses_database_as_canonical_state_across_instances(self):
        first_runtime = BlockingRuntime()
        second_runtime = CountingRuntime()
        first = AgentOrchestrator(runtime=first_runtime, durable_store=self.durable_one, require_permission_grants=False)
        second = AgentOrchestrator(runtime=second_runtime, durable_store=self.durable_two, require_permission_grants=False)
        created = first.create_run(
            "serialize cross-process orchestration",
            [{"step_id": "work", "objective": "perform one durable dispatch"}],
            owner_id="owner-a",
        )

        results = []
        errors = []

        def execute_first():
            try:
                results.append(first.execute(created["run_id"], owner_id="owner-a"))
            except BaseException as exc:
                errors.append(exc)

        worker = threading.Thread(target=execute_first)
        worker.start()
        self.assertTrue(first_runtime.entered.wait(timeout=5))
        # A concurrent read on the same orchestrator must not replace the
        # lifecycle thread's mutable snapshot with an older DB snapshot.
        observed = first.get(created["run_id"], owner_id="owner-a")
        self.assertEqual("running", observed["status"])
        with self.assertRaisesRegex(ValueError, "already claimed"):
            second.execute(created["run_id"], owner_id="owner-a")
        first_runtime.release.set()
        worker.join(timeout=10)

        self.assertFalse(worker.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(first_runtime.calls, 1)
        self.assertEqual(second_runtime.calls, 0)
        self.assertEqual(results[0]["status"], "completed")
        self.assertEqual(
            second.get(created["run_id"], owner_id="owner-a")["status"],
            "completed",
        )
        self.assertEqual(len(second.list(owner_id="owner-a")), 1)

    def test_database_mode_requires_owner_scope_and_does_not_import_legacy_json(self):
        legacy_path = Path(self.temp.name) / "agents" / "orchestrations.json"
        legacy_path.parent.mkdir(parents=True, exist_ok=True)
        legacy_bytes = b'{"schema_version":3,"runs":[{"run_id":"legacy","owner_id":null,"status":"completed","steps":[],"events":[]}]}'
        legacy_path.write_bytes(legacy_bytes)
        orchestrator = AgentOrchestrator(
            storage_path=legacy_path, durable_store=self.durable_one,
            require_permission_grants=False,
        )
        with self.assertRaisesRegex(ValueError, "authenticated owner"):
            orchestrator.create_run("missing owner", [{"objective": "step"}])
        with self.assertRaisesRegex(ValueError, "unknown orchestration run"):
            orchestrator.get("legacy", owner_id="owner-a")
        self.assertEqual(legacy_bytes, legacy_path.read_bytes())

    def test_owner_isolation_applies_to_database_reads_and_lists(self):
        orchestrator = AgentOrchestrator(durable_store=self.durable_one, require_permission_grants=False)
        created = orchestrator.create_run(
            "owner scoped durable run",
            [{"step_id": "one", "objective": "private"}],
            owner_id="owner-a",
        )
        with self.assertRaisesRegex(ValueError, "unknown orchestration run"):
            orchestrator.get(created["run_id"], owner_id="owner-b")
        self.assertEqual([], orchestrator.list(owner_id="owner-b"))
        self.assertEqual(1, len(orchestrator.list(owner_id="owner-a")))


if __name__ == "__main__":
    unittest.main()

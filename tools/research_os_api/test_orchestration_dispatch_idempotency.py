from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cloud_local_store import CloudLocalStore
from orchestration_durable_store import DurableOrchestrationStore


class DurableDispatchIntentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {
            "RESEARCH_OS_RUNTIME_MODE": "local",
            "RESEARCH_OS_DATABASE_URL": "",
            "RENDER": "",
        }, clear=False)
        self.env.start()
        self.db_path = Path(self.temp.name) / "dispatch.sqlite3"
        self.store = CloudLocalStore(sqlite_path=self.db_path)
        self.durable = DurableOrchestrationStore(self.store)
        self.durable.create_run("owner-a", {
            "run_id": "run-a",
            "owner_id": "owner-a",
            "status": "planned",
            "steps": [{"step_id": "step-a", "status": "planned"}],
            "events": [],
        })
        self.claim = self.durable.acquire_claim("owner-a", "run-a", "worker-a")

    def tearDown(self):
        self.store.close()
        self.env.stop()
        self.temp.cleanup()

    def _prepare(self, *, key="idem-a", request=None):
        return self.durable.prepare_dispatch(
            self.claim,
            step_id="step-a",
            attempt=1,
            idempotency_key=key,
            executor_id="research-os-test-executor",
            operation="agent_task.submit",
            request_payload=request or {"objective": "perform one operation"},
        )

    def test_schema_v2_and_identical_intent_are_idempotent(self):
        self.assertEqual(2, self.durable.schema_version())
        first = self._prepare()
        repeated = self._prepare()
        self.assertEqual(first["idempotency_key"], repeated["idempotency_key"])
        self.assertEqual(first["request_fingerprint"], repeated["request_fingerprint"])
        self.assertEqual("prepared", repeated["status"])

    def test_same_attempt_with_changed_request_is_a_hard_conflict(self):
        self._prepare()
        with self.assertRaisesRegex(ValueError, "dispatch_idempotency_conflict"):
            self._prepare(request={"objective": "different side effect"})

    def test_same_key_cannot_be_reused_for_another_attempt(self):
        self._prepare()
        with self.assertRaisesRegex(ValueError, "dispatch_idempotency_conflict"):
            self.durable.prepare_dispatch(
                self.claim,
                step_id="step-a",
                attempt=2,
                idempotency_key="idem-a",
                executor_id="research-os-test-executor",
                operation="agent_task.submit",
                request_payload={"objective": "perform one operation"},
            )

    def test_dispatch_state_machine_requires_explicit_expected_state(self):
        intent = self._prepare()
        started = self.durable.transition_dispatch(
            self.claim, intent["idempotency_key"],
            expected_status="prepared", status="dispatching",
        )
        self.assertEqual("dispatching", started["status"])
        completed = self.durable.transition_dispatch(
            self.claim, intent["idempotency_key"],
            expected_status="dispatching", status="completed",
            task_id="task-a", result={"status": "completed", "value": 7},
        )
        self.assertEqual("completed", completed["status"])
        self.assertEqual("task-a", completed["task_id"])
        self.assertEqual({"status": "completed", "value": 7}, completed["result"])
        self.assertIsNone(self.durable.transition_dispatch(
            self.claim, intent["idempotency_key"],
            expected_status="dispatching", status="completed",
        ))

    def test_stale_claim_cannot_create_or_advance_dispatch_intent(self):
        old_claim = dict(self.claim)
        self.assertTrue(self.durable.release_claim(self.claim))
        new_claim = self.durable.acquire_claim("owner-a", "run-a", "worker-b")
        with self.assertRaisesRegex(ValueError, "dispatch_claim_stale"):
            self.durable.prepare_dispatch(
                old_claim,
                step_id="step-a",
                attempt=1,
                idempotency_key="stale-idem",
                executor_id="research-os-test-executor",
                operation="agent_task.submit",
                request_payload={"objective": "must not dispatch"},
            )
        self.assertIsNone(self.durable.get_dispatch_intent("owner-a", "run-a", "stale-idem"))
        self.assertEqual(2, new_claim["fencing_token"])


if __name__ == "__main__":
    unittest.main()

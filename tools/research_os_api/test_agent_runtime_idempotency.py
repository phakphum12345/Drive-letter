from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from agent_platform import AgentRouter
from agent_runtime import AgentTaskQueue, SharedContextStore


def _measured_test_executor(task, context):
    usage = {
        "requests": 1,
        "tokens": 1,
        "compute_units": 0,
        "concurrent_jobs": 0,
        "workers": 0,
        "storage_bytes": 0,
        "bandwidth_bytes": 0,
    }
    ledger_hash = "a" * 64
    return {
        "provider": "test-provider",
        "model": "test-model",
        "text": task.objective,
        "usage": usage,
        "cost": "0",
        "currency": "USD",
        "ledger_entry": {
            "sequence": 1,
            "request_id": "idempotency-test-request",
            "principal_id": "idempotency-test-principal",
            "admission_id": "idempotency-test-admission",
            "provider": "test-provider",
            "model": "test-model",
            "usage": usage,
            "cost": "0",
            "currency": "USD",
            "status": "committed",
            "previous_hash": "0" * 64,
            "entry_hash": ledger_hash,
        },
        "evidence": {
            "request_id": "idempotency-test-request",
            "principal_id": "idempotency-test-principal",
            "admission_id": "idempotency-test-admission",
            "provider": "test-provider",
            "model": "test-model",
            "usage": usage,
            "cost": "0",
            "currency": "USD",
            "ledger_hash": ledger_hash,
            "sequence": 1,
            "previous_hash": "0" * 64,
            "evidence_hash": "b" * 64,
        },
    }


class AgentRuntimeIdempotencyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.runtime = AgentTaskQueue(
            router=AgentRouter(),
            context_store=SharedContextStore(Path(self.temp.name)),
            executor=_measured_test_executor,
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_same_key_and_fingerprint_return_the_original_task(self):
        context = {
            "idempotency_key": "ros-dispatch-v1-stable",
            "request_fingerprint": "a" * 64,
            "orchestration_run_id": "run-1",
        }
        first = self.runtime.submit("perform deterministic work", context=context)
        second = self.runtime.submit("perform deterministic work", context=context)
        self.assertEqual(first["task_id"], second["task_id"])
        self.assertEqual("completed", second["status"])
        self.assertEqual(1, len(self.runtime._tasks))

    def test_same_key_with_different_fingerprint_is_rejected(self):
        self.runtime.submit(
            "perform deterministic work",
            context={"idempotency_key": "ros-dispatch-v1-conflict",
                     "request_fingerprint": "a" * 64},
        )
        with self.assertRaisesRegex(ValueError, "reused with different request"):
            self.runtime.submit(
                "perform different work",
                context={"idempotency_key": "ros-dispatch-v1-conflict",
                         "request_fingerprint": "b" * 64},
            )

    def test_partial_idempotency_identity_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "must be supplied together"):
            self.runtime.submit(
                "perform work",
                context={"idempotency_key": "ros-dispatch-v1-partial"},
            )

    def test_invalid_fingerprint_is_rejected_before_task_creation(self):
        with self.assertRaisesRegex(ValueError, "invalid executor idempotency identity"):
            self.runtime.submit(
                "perform work",
                context={
                    "idempotency_key": "ros-dispatch-v1-invalid",
                    "request_fingerprint": "not-a-sha256",
                },
            )
        self.assertEqual(self.runtime.list(), [])


if __name__ == "__main__":
    unittest.main()

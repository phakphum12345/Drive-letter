from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from agent_platform import AgentRouter
from agent_runtime import AgentTaskQueue, SharedContextStore


class AgentRuntimeIdempotencyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.runtime = AgentTaskQueue(
            router=AgentRouter(),
            context_store=SharedContextStore(Path(self.temp.name)),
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


if __name__ == "__main__":
    unittest.main()

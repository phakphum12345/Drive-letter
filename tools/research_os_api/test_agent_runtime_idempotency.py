from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock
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

    def test_same_claimed_fingerprint_cannot_hide_different_objective(self):
        context = {
            "idempotency_key": "ros-dispatch-v1-body-check",
            "request_fingerprint": "a" * 64,
            "orchestration_run_id": "run-body-check",
            "orchestration_principal_scope": "owner-scope-one",
        }
        self.runtime.submit("summarize project metadata", context=context)
        with self.assertRaisesRegex(ValueError, "reused with different request"):
            self.runtime.submit("delete all project data", context=context)
        self.assertEqual(len(self.runtime._tasks), 1)

    def test_idempotency_key_is_scoped_to_authenticated_principal(self):
        first = {
            "idempotency_key": "ros-dispatch-v1-owner-scope",
            "request_fingerprint": "b" * 64,
            "orchestration_run_id": "run-owner-one",
            "orchestration_principal_scope": hashlib.sha256(b"owner-one").hexdigest(),
        }
        second = {
            **first,
            "orchestration_run_id": "run-owner-two",
            "orchestration_principal_scope": hashlib.sha256(b"owner-two").hexdigest(),
        }
        one = self.runtime.submit(
            "summarize project metadata",
            context=first,
            trusted_principal_id="owner-one",
        )
        two = self.runtime.submit(
            "summarize project metadata",
            context=second,
            trusted_principal_id="owner-two",
        )
        self.assertNotEqual(one["task_id"], two["task_id"])
        self.assertEqual(len(self.runtime._tasks), 2)
    def test_concurrent_same_key_submission_executes_only_one_task(self):
        entered = Event()
        release = Event()
        count_lock = Lock()
        calls = {"count": 0}

        def blocking_executor(task, context):
            with count_lock:
                calls["count"] += 1
            entered.set()
            if not release.wait(timeout=5):
                raise TimeoutError("test executor release timed out")
            return _measured_test_executor(task, context)

        runtime = AgentTaskQueue(
            router=AgentRouter(),
            context_store=SharedContextStore(Path(self.temp.name) / "concurrent"),
            executor=blocking_executor,
        )
        context = {
            "idempotency_key": "ros-dispatch-v1-concurrent",
            "request_fingerprint": "c" * 64,
            "orchestration_run_id": "run-concurrent",
        }
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(
                runtime.submit, "perform concurrent deterministic work", None, context
            )
            self.assertTrue(entered.wait(timeout=5))
            second = pool.submit(
                runtime.submit, "perform concurrent deterministic work", None, context
            )
            duplicate = second.result(timeout=5)
            release.set()
            original = first.result(timeout=5)

        self.assertEqual(original["task_id"], duplicate["task_id"])
        self.assertEqual(original["status"], "completed")
        self.assertEqual(1, calls["count"])
        self.assertEqual(1, len(runtime._tasks))
        queued = [
            event for event in runtime.events.list()
            if event["event_type"] == "task.queued"
        ]
        self.assertEqual(1, len(queued))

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

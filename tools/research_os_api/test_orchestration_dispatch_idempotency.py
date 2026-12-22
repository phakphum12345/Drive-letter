from __future__ import annotations

import concurrent.futures
import hashlib
import json
import multiprocessing
import os
import uuid
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from cloud_local_store import CloudLocalStore
from orchestration_durable_store import DurableOrchestrationStore


def _measured_callback_result():
    usage = {
        "requests": 1,
        "tokens": 1,
        "compute_units": 0,
        "concurrent_jobs": 0,
        "workers": 0,
        "storage_bytes": 0,
        "bandwidth_bytes": 0,
    }
    recorded_at = "2026-12-20T00:00:00+00:00"
    ledger_payload = {
        "sequence": 1,
        "request_id": "callback-request",
        "principal_id": "owner-a",
        "admission_id": "callback-admission",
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
        "request_id": ledger_payload["request_id"],
        "principal_id": ledger_payload["principal_id"],
        "admission_id": ledger_payload["admission_id"],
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
        "provider": "test-provider",
        "model": "test-model",
        "text": "measured callback result",
        "usage": usage,
        "cost": "0",
        "currency": "USD",
        "ledger_entry": {**ledger_payload, "entry_hash": ledger_hash},
        "evidence": {**evidence_payload, "evidence_hash": evidence_hash},
    }


def _prepare_dispatch_in_process(db_path, claim, key, barrier, result_queue):
    store = CloudLocalStore(sqlite_path=Path(db_path))
    try:
        durable = DurableOrchestrationStore(store)
        barrier.wait(timeout=10)
        intent = durable.prepare_dispatch(
            claim,
            step_id="step-a",
            attempt=1,
            idempotency_key=key,
            executor_id="research-os-test-executor",
            operation="agent_task.submit",
            request_payload={"objective": "perform one operation"},
        )
        result_queue.put((intent["idempotency_key"], intent["request_fingerprint"], intent["status"]))
    except Exception as exc:
        result_queue.put(("error", type(exc).__name__, str(exc)))
        raise
    finally:
        store.close()


class CountingRuntime:
    def __init__(self):
        from agent_platform import AgentRouter
        self.router = AgentRouter()
        self.calls = 0
        self.last_context = None

    def submit(self, objective, requested_agent=None, context=None, confirmed=False):
        self.calls += 1
        self.last_context = dict(context or {})
        return {
            "task_id": "durable-task-1",
            "status": "completed",
            "result": {"objective": objective},
            "error": None,
        }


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

    def _prepare(self, *, key=None, request=None):
        expected_key = self.durable.derive_dispatch_idempotency_key(
            owner_id="owner-a", run_id="run-a", step_id="step-a", attempt=1,
            executor_id="research-os-test-executor", operation="agent_task.submit",
        )
        return self.durable.prepare_dispatch(
            self.claim,
            step_id="step-a",
            attempt=1,
            idempotency_key=key or expected_key,
            executor_id="research-os-test-executor",
            operation="agent_task.submit",
            request_payload=request or {"objective": "perform one operation"},
        )

    def test_durable_orchestrator_persists_intent_before_single_executor_dispatch(self):
        from agent_orchestrator import AgentOrchestrator

        runtime = CountingRuntime()
        orchestrator = AgentOrchestrator(runtime=runtime, durable_store=self.durable, require_permission_grants=False)
        created = orchestrator.create_run(
            "dispatch once",
            [{"step_id": "step-a", "objective": "perform one operation"}],
            owner_id="owner-a",
        )
        completed = orchestrator.execute(created["run_id"], owner_id="owner-a")
        key = self.durable.derive_dispatch_idempotency_key(
            owner_id="owner-a",
            run_id=created["run_id"],
            step_id="step-a",
            attempt=1,
            executor_id="research_os.agent_task_queue",
            operation="agent_task.submit",
        )
        intent = self.durable.get_dispatch_intent("owner-a", created["run_id"], key)
        self.assertEqual("completed", completed["status"], f"run={completed!r}; intent={intent!r}")
        self.assertEqual(1, runtime.calls)
        self.assertEqual(key, runtime.last_context["idempotency_key"])
        self.assertEqual("completed", intent["status"])
        self.assertEqual("durable-task-1", intent["task_id"])

    def test_confirmation_persists_terminal_result_to_dispatch_intent(self):
        from agent_orchestrator import AgentOrchestrator
        from agent_platform import AgentRouter

        class ConfirmingRuntime:
            def __init__(self):
                self.router = AgentRouter()

            def submit(self, objective, requested_agent=None, context=None, confirmed=False):
                return {
                    "task_id": "confirmation-task",
                    "status": "awaiting_confirmation",
                    "result": None,
                    "error": None,
                }

            def confirm(self, task_id):
                return {
                    "task_id": task_id,
                    "status": "completed",
                    "result": _measured_callback_result(),
                    "error": None,
                }

        orchestrator = AgentOrchestrator(
            runtime=ConfirmingRuntime(),
            durable_store=self.durable,
            require_permission_grants=False,
            storage_path=Path(self.temp.name) / "confirmation-orchestrations.json",
        )
        created = orchestrator.create_run(
            "confirm a protected task",
            [{"step_id": "step-a", "objective": "perform one operation"}],
            owner_id="owner-a",
        )
        waiting = orchestrator.execute(created["run_id"], owner_id="owner-a")
        self.assertEqual("awaiting_confirmation", waiting["status"])
        key = self.durable.derive_dispatch_idempotency_key(
            owner_id="owner-a",
            run_id=created["run_id"],
            step_id="step-a",
            attempt=1,
            executor_id="research_os.agent_task_queue",
            operation="agent_task.submit",
        )
        accepted = self.durable.get_dispatch_intent("owner-a", created["run_id"], key)
        self.assertEqual("accepted", accepted["status"])

        completed = orchestrator.confirm(created["run_id"], owner_id="owner-a")
        self.assertEqual("completed", completed["status"])
        persisted = self.durable.get_dispatch_intent("owner-a", created["run_id"], key)
        self.assertEqual("completed", persisted["status"])
        self.assertEqual("completed", persisted["result"]["status"])
        self.assertEqual("test-provider", persisted["result"]["result"]["provider"])

    def test_ambiguous_confirmation_moves_accepted_intent_to_reconciliation(self):
        from agent_orchestrator import AgentOrchestrator
        from agent_platform import AgentRouter

        class TimeoutRuntime:
            def __init__(self):
                self.router = AgentRouter()

            def submit(self, objective, requested_agent=None, context=None, confirmed=False):
                return {
                    "task_id": "confirmation-timeout-task",
                    "status": "awaiting_confirmation",
                    "result": None,
                    "error": None,
                }

            def confirm(self, task_id):
                raise TimeoutError("synthetic timeout after confirmation dispatch")

        orchestrator = AgentOrchestrator(
            runtime=TimeoutRuntime(),
            durable_store=self.durable,
            require_permission_grants=False,
            storage_path=Path(self.temp.name) / "confirmation-timeout-orchestrations.json",
        )
        created = orchestrator.create_run(
            "confirm an uncertain task",
            [{"step_id": "step-a", "objective": "perform one operation"}],
            owner_id="owner-a",
        )
        orchestrator.execute(created["run_id"], owner_id="owner-a")
        key = self.durable.derive_dispatch_idempotency_key(
            owner_id="owner-a",
            run_id=created["run_id"],
            step_id="step-a",
            attempt=1,
            executor_id="research_os.agent_task_queue",
            operation="agent_task.submit",
        )

        with self.assertRaisesRegex(ValueError, "confirmation outcome is ambiguous"):
            orchestrator.confirm(created["run_id"], owner_id="owner-a")

        intent = self.durable.get_dispatch_intent("owner-a", created["run_id"], key)
        self.assertEqual("reconciliation_required", intent["status"])
        self.assertEqual(
            "reconciliation_required",
            orchestrator._require(created["run_id"], owner_id="owner-a").status,
        )

    def test_unmeasured_completed_callback_cannot_complete_a_run(self):
        from agent_orchestrator import AgentOrchestrator
        from agent_platform import AgentRouter

        class AmbiguousRuntime:
            def __init__(self):
                self.router = AgentRouter()

            def submit(self, objective, requested_agent=None, context=None, confirmed=False):
                return {
                    "task_id": "ambiguous-task",
                    "status": "reconciliation_required",
                    "result": None,
                    "error": "provider_outcome_unknown",
                }

        orchestrator = AgentOrchestrator(
            runtime=AmbiguousRuntime(),
            durable_store=self.durable,
            require_permission_grants=False,
            storage_path=Path(self.temp.name) / "callback-orchestrations.json",
        )
        created = orchestrator.create_run(
            "reconcile provider result",
            [{"step_id": "step-a", "objective": "perform one operation"}],
            owner_id="owner-a",
        )
        pending = orchestrator.execute(created["run_id"], owner_id="owner-a")
        self.assertEqual("reconciliation_required", pending["status"])

        key = self.durable.derive_dispatch_idempotency_key(
            owner_id="owner-a",
            run_id=created["run_id"],
            step_id="step-a",
            attempt=1,
            executor_id="research_os.agent_task_queue",
            operation="agent_task.submit",
        )
        intent = self.durable.get_dispatch_intent("owner-a", created["run_id"], key)
        self.assertEqual("reconciliation_required", intent["status"])
        self.durable.record_executor_callback(
            executor_id=intent["executor_id"],
            callback_id="unmeasured-completion",
            owner_id="owner-a",
            run_id=created["run_id"],
            step_id="step-a",
            attempt=1,
            idempotency_key=key,
            request_fingerprint=intent["request_fingerprint"],
            task_id="ambiguous-task",
            status="completed",
            payload={"result": {"ok": True}},
            authenticated=True,
        )

        with self.assertRaisesRegex(ValueError, "agent_executor_result_missing_provider_metadata"):
            orchestrator.reconcile_executor_callback(
                created["run_id"], "unmeasured-completion", owner_id="owner-a"
            )

        unchanged = self.durable.get_dispatch_intent("owner-a", created["run_id"], key)
        self.assertEqual("reconciliation_required", unchanged["status"])
        self.assertEqual(
            "reconciliation_required",
            orchestrator._require(created["run_id"], owner_id="owner-a").status,
        )

        self.durable.record_executor_callback(
            executor_id=intent["executor_id"],
            callback_id="measured-completion",
            owner_id="owner-a",
            run_id=created["run_id"],
            step_id="step-a",
            attempt=1,
            idempotency_key=key,
            request_fingerprint=intent["request_fingerprint"],
            task_id="ambiguous-task",
            status="completed",
            payload={"result": _measured_callback_result()},
            authenticated=True,
        )
        completed = orchestrator.reconcile_executor_callback(
            created["run_id"], "measured-completion", owner_id="owner-a"
        )
        self.assertEqual("completed", completed["status"])
        self.assertEqual(
            "test-provider",
            completed["steps"][0]["result"]["provider"],
        )

    def test_schema_v2_and_identical_intent_are_idempotent(self):
        self.assertEqual(2, self.durable.schema_version())
        first = self._prepare()
        repeated = self._prepare()
        self.assertEqual(first["idempotency_key"], repeated["idempotency_key"])
        self.assertEqual(first["request_fingerprint"], repeated["request_fingerprint"])
        self.assertEqual("prepared", repeated["status"])

    def test_dispatch_request_and_result_reject_secret_like_fields(self):
        with self.assertRaisesRegex(ValueError, "secret_like_field"):
            self._prepare(request={"objective": "work", "context": {"api_key": "must-not-persist"}})
        with self.assertRaisesRegex(ValueError, "secret_like_field"):
            self._prepare(request={"objective": "Bearer do-not-persist"})
        intent = self._prepare()
        self.durable.transition_dispatch(
            self.claim, intent["idempotency_key"],
            expected_status="prepared", status="dispatching",
        )
        with self.assertRaisesRegex(ValueError, "secret_like_field"):
            self.durable.transition_dispatch(
                self.claim, intent["idempotency_key"],
                expected_status="dispatching", status="completed",
                task_id="task-a", result={"access_token": "must-not-persist"},
            )

    def test_independent_processes_reserve_one_dispatch_intent(self):
        context = multiprocessing.get_context("spawn")
        barrier = context.Barrier(2)
        result_queue = context.Queue()
        key = self.durable.derive_dispatch_idempotency_key(
            owner_id="owner-a", run_id="run-a", step_id="step-a", attempt=1,
            executor_id="research-os-test-executor", operation="agent_task.submit",
        )
        workers = [
            context.Process(
                target=_prepare_dispatch_in_process,
                args=(str(self.db_path), dict(self.claim), key, barrier, result_queue),
            )
            for _ in range(2)
        ]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(timeout=30)
        self.assertTrue(all(worker.exitcode == 0 for worker in workers))
        results = [result_queue.get(timeout=5) for _ in workers]
        self.assertEqual(1, len({item[0] for item in results}))
        self.assertEqual(1, len({item[1] for item in results}))
        self.assertTrue(all(item[2] == "prepared" for item in results))
        intent = self.durable.get_dispatch_intent("owner-a", "run-a", key)
        self.assertEqual("prepared", intent["status"])

    def test_same_attempt_with_changed_request_is_a_hard_conflict(self):
        self._prepare()
        with self.assertRaisesRegex(ValueError, "dispatch_idempotency_conflict"):
            self._prepare(request={"objective": "different side effect"})

    def test_same_key_cannot_be_reused_for_another_attempt(self):
        self._prepare()
        with self.assertRaisesRegex(ValueError, "dispatch_idempotency_key_mismatch"):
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

    def _start_dispatch(self):
        intent = self._prepare()
        started = self.durable.transition_dispatch(
            self.claim, intent["idempotency_key"],
            expected_status="prepared", status="dispatching",
        )
        self.assertEqual("dispatching", started["status"])
        return started

    def _callback(self, intent, *, callback_id="callback-a", payload=None, authenticated=True, task_id="task-a"):
        return self.durable.record_executor_callback(
            executor_id=intent["executor_id"],
            callback_id=callback_id,
            owner_id="owner-a",
            run_id="run-a",
            step_id="step-a",
            attempt=1,
            idempotency_key=intent["idempotency_key"],
            request_fingerprint=intent["request_fingerprint"],
            task_id=task_id,
            status="completed",
            payload=payload or {"status": "completed", "result": {"value": 1}},
            authenticated=authenticated,
        )

    def test_callback_is_persisted_as_candidate_and_exact_duplicate_is_noop(self):
        intent = self._start_dispatch()
        first = self._callback(intent)
        duplicate = self._callback(intent)
        self.assertEqual("candidate", first["applicability"])
        self.assertEqual("duplicate", duplicate["applicability"])
        callbacks = self.durable.list_executor_callbacks("owner-a", "run-a")
        self.assertEqual(1, len(callbacks))
        self.assertEqual("verified", callbacks[0]["authentication_status"])

    def test_concurrent_duplicate_callback_delivery_has_one_candidate(self):
        intent = self._start_dispatch()
        barrier = threading.Barrier(2)
        outcomes = []

        def deliver():
            barrier.wait(timeout=5)
            outcomes.append(self._callback(intent)["applicability"])

        workers = [threading.Thread(target=deliver) for _ in range(2)]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(timeout=10)
        self.assertEqual(["candidate", "duplicate"], sorted(outcomes))

    def test_conflicting_reuse_of_callback_id_is_quarantined(self):
        intent = self._start_dispatch()
        self.assertEqual("candidate", self._callback(intent)["applicability"])
        conflict = self._callback(
            intent, payload={"status": "completed", "result": {"value": 2}}
        )
        self.assertEqual("conflict", conflict["applicability"])
        stored = self.durable.get_dispatch_intent("owner-a", "run-a", intent["idempotency_key"])
        self.assertEqual("reconciliation_required", stored["status"])

    def test_callback_id_reuse_with_same_payload_but_different_task_is_conflict(self):
        intent = self._start_dispatch()
        payload = {"status": "completed", "result": {"value": 1}}
        self.assertEqual("candidate", self._callback(intent, payload=payload)["applicability"])
        conflict = self._callback(intent, payload=payload, task_id="different-task")
        self.assertEqual("conflict", conflict["applicability"])
        stored = self.durable.get_dispatch_intent("owner-a", "run-a", intent["idempotency_key"])
        self.assertEqual("reconciliation_required", stored["status"])

    def test_stale_fencing_generation_callback_is_retained_but_not_applied(self):
        intent = self._start_dispatch()
        old_claim = dict(self.claim)
        self.assertTrue(self.durable.release_claim(self.claim))
        self.claim = self.durable.acquire_claim("owner-a", "run-a", "worker-b")
        result = self._callback(intent)
        self.assertEqual("stale", result["applicability"])
        callbacks = self.durable.list_executor_callbacks("owner-a", "run-a")
        self.assertEqual("stale", callbacks[0]["applicability"])
        self.assertNotEqual(old_claim["fencing_token"], self.claim["fencing_token"])

    def test_stale_callback_requires_explicit_reconciliation_and_same_attempt(self):
        run = self.durable.get_run("owner-a", "run-a")
        run["status"] = "reconciliation_required"
        run["steps"][0]["status"] = "reconciliation_required"
        run["steps"][0]["attempt_count"] = 1
        self.durable.save_run(self.claim, run)
        intent = self._start_dispatch()
        old_claim = dict(self.claim)
        self.assertTrue(self.durable.release_claim(self.claim))
        new_claim = self.durable.acquire_claim("owner-a", "run-a", "operator-worker")
        callback = self._callback(intent)
        self.assertEqual("stale", callback["applicability"])
        with self.assertRaisesRegex(ValueError, "not_a_reconciliation_candidate"):
            self.durable.apply_executor_callback(new_claim, "callback-a")
        applied = self.durable.apply_executor_callback(
            new_claim, "callback-a", allow_stale=True
        )
        self.assertEqual("completed", applied["step_status"])
        self.assertNotEqual(old_claim["fencing_token"], new_claim["fencing_token"])

    def test_unverified_callback_is_rejected(self):
        intent = self._start_dispatch()
        result = self._callback(intent, authenticated=False)
        self.assertEqual("rejected", result["applicability"])
        callbacks = self.durable.list_executor_callbacks("owner-a", "run-a")
        self.assertEqual("rejected", callbacks[0]["applicability"])

    def test_stale_claim_cannot_create_or_advance_dispatch_intent(self):
        old_claim = dict(self.claim)
        stale_key = self.durable.derive_dispatch_idempotency_key(
            owner_id="owner-a", run_id="run-a", step_id="step-a", attempt=1,
            executor_id="research-os-test-executor", operation="agent_task.submit",
        )
        self.assertTrue(self.durable.release_claim(self.claim))
        new_claim = self.durable.acquire_claim("owner-a", "run-a", "worker-b")
        with self.assertRaisesRegex(ValueError, "dispatch_claim_stale"):
            self.durable.prepare_dispatch(
                old_claim,
                step_id="step-a",
                attempt=1,
                idempotency_key=stale_key,
                executor_id="research-os-test-executor",
                operation="agent_task.submit",
                request_payload={"objective": "must not dispatch"},
            )
        self.assertIsNone(self.durable.get_dispatch_intent("owner-a", "run-a", stale_key))
        self.assertEqual(2, new_claim["fencing_token"])


@unittest.skipUnless(
    os.getenv("RESEARCH_OS_TEST_POSTGRES_URL"),
    "disposable PostgreSQL integration database is not configured",
)
class PostgresDurableDispatchTests(unittest.TestCase):
    def setUp(self):
        self.database_url = os.environ["RESEARCH_OS_TEST_POSTGRES_URL"]
        self.store = CloudLocalStore(database_url=self.database_url)
        self.durable = DurableOrchestrationStore(self.store)
        self.owner_id = "wp03-pg-owner-" + uuid.uuid4().hex
        self.run_id = "wp03-pg-run-" + uuid.uuid4().hex
        self.durable.create_run(self.owner_id, {
            "run_id": self.run_id,
            "owner_id": self.owner_id,
            "status": "running",
            "steps": [{"step_id": "step-a", "status": "running", "attempt_count": 1}],
            "events": [],
        })
        self.claim = self.durable.acquire_claim(self.owner_id, self.run_id, "pg-worker")
        self.key = self.durable.derive_dispatch_idempotency_key(
            owner_id=self.owner_id, run_id=self.run_id, step_id="step-a",
            attempt=1, executor_id="research-os-pg-executor",
            operation="agent_task.submit",
        )
        self.request_payload = {"objective": "postgres dispatch concurrency"}

    def tearDown(self):
        self.store.close()

    def test_postgres_independent_connections_deduplicate_dispatch_and_callback(self):
        barrier = threading.Barrier(2)

        def reserve():
            connection = CloudLocalStore(database_url=self.database_url)
            try:
                durable = DurableOrchestrationStore(connection)
                barrier.wait(timeout=10)
                return durable.prepare_dispatch(
                    self.claim, step_id="step-a", attempt=1,
                    idempotency_key=self.key,
                    executor_id="research-os-pg-executor",
                    operation="agent_task.submit",
                    request_payload=self.request_payload,
                )
            finally:
                connection.close()

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            intents = list(pool.map(lambda _: reserve(), range(2)))
        self.assertEqual(1, len({item["idempotency_key"] for item in intents}))
        self.assertEqual(1, len({item["request_fingerprint"] for item in intents}))

        started = self.durable.transition_dispatch(
            self.claim, self.key, expected_status="prepared", status="dispatching"
        )
        self.assertEqual("dispatching", started["status"])
        callback_payload = {"result": {"completed": True}}

        def receive():
            connection = CloudLocalStore(database_url=self.database_url)
            try:
                durable = DurableOrchestrationStore(connection)
                return durable.record_executor_callback(
                    executor_id="research-os-pg-executor",
                    callback_id="pg-callback-1",
                    owner_id=self.owner_id,
                    run_id=self.run_id,
                    step_id="step-a",
                    attempt=1,
                    idempotency_key=self.key,
                    request_fingerprint=started["request_fingerprint"],
                    task_id="pg-task-1",
                    status="completed",
                    payload=callback_payload,
                    authenticated=True,
                )
            finally:
                connection.close()

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            callbacks = list(pool.map(lambda _: receive(), range(2)))
        self.assertEqual(["candidate", "duplicate"], sorted(x["applicability"] for x in callbacks))


if __name__ == "__main__":
    unittest.main()

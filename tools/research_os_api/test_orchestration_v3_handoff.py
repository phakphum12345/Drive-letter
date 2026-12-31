from __future__ import annotations

import hashlib
import json
import multiprocessing
import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

_API_ROOT = Path(__file__).resolve().parent
_REPO_ROOT = Path(__file__).resolve().parents[2]
for _path in (str(_API_ROOT), str(_REPO_ROOT)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from cloud_local_store import CloudLocalStore
from orchestration_durable_store import DurableOrchestrationStore
from orchestration_v3_handoff import (
    DispatchHandoffConflict,
    DispatchHandoffError,
    DispatchHandoffStale,
    V3DispatchHandoff,
    build_queue_task,
    task_id_for_dispatch,
)
from v3.research_os_v3.durable_events import DurableWorkflowEventStore
from v3.research_os_v3.queue import DurableTaskQueue, QueueTask
from v3.research_os_v3.workflow_projection import WorkflowStateProjector

OWNER = "owner-a"
RUN = "run-a"
EXECUTOR = "research_os.v3_queue"
OPERATION = "agent_task.submit"


def _measured_result() -> dict:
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
        "request_id": "handoff-request",
        "principal_id": OWNER,
        "admission_id": "handoff-admission",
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
        "text": "measured handoff result",
        "usage": usage,
        "cost": "0",
        "currency": "USD",
        "ledger_entry": {**ledger_payload, "entry_hash": ledger_hash},
        "evidence": {**evidence_payload, "evidence_hash": evidence_hash},
    }


def _deliver_in_process(db_path, queue_path, claim, key, barrier, out):
    store = CloudLocalStore(sqlite_path=Path(db_path))
    try:
        durable = DurableOrchestrationStore(store)
        queue = DurableTaskQueue(Path(queue_path))
        handoff = V3DispatchHandoff(durable, queue)
        barrier.wait(timeout=15)
        try:
            result = handoff.deliver(claim, key)
            out.put((result["status"], result["action"], result["task_id"], None))
        except Exception as exc:
            out.put(("error", type(exc).__name__, None, str(exc)))
    finally:
        store.close()


class V3DispatchHandoffTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.env = patch.dict(
            os.environ,
            {
                "RESEARCH_OS_RUNTIME_MODE": "local",
                "RESEARCH_OS_DATABASE_URL": "",
                "RENDER": "",
            },
            clear=False,
        )
        self.env.start()
        self.db_path = Path(self.temp.name) / "orchestration.sqlite3"
        self.queue_path = Path(self.temp.name) / "queue.db"
        self.store = CloudLocalStore(sqlite_path=self.db_path)
        self.durable = DurableOrchestrationStore(self.store)
        self.queue = DurableTaskQueue(self.queue_path, default_lease_seconds=30)
        self.handoff = V3DispatchHandoff(self.durable, self.queue)
        self.durable.create_run(
            OWNER,
            {
                "run_id": RUN,
                "owner_id": OWNER,
                "status": "planned",
                "steps": [
                    {
                        "step_id": "step-a",
                        "status": "planned",
                        "attempt_count": 0,
                        "max_attempts": 3,
                    }
                ],
                "events": [],
            },
        )
        self.claim = self.durable.acquire_claim(OWNER, RUN, "worker-a", ttl_seconds=120)
        assert self.claim is not None
        self.key = self.durable.derive_dispatch_idempotency_key(
            owner_id=OWNER,
            run_id=RUN,
            step_id="step-a",
            attempt=1,
            executor_id=EXECUTOR,
            operation=OPERATION,
        )

    def tearDown(self):
        self.store.close()
        self.env.stop()
        self.temp.cleanup()

    def _queue_sql(self, sql: str, params: tuple = ()) -> None:
        with closing(sqlite3.connect(self.queue_path)) as db:
            with db:
                db.execute(sql, params)

    def _prepare(self) -> dict:
        return self.durable.prepare_dispatch(
            self.claim,
            step_id="step-a",
            attempt=1,
            idempotency_key=self.key,
            executor_id=EXECUTOR,
            operation=OPERATION,
            request_payload={"objective": "perform one queued operation"},
        )

    def _mark_step_running(self) -> None:
        run = self.durable.get_run(OWNER, RUN)
        assert run is not None
        step = run["steps"][0]
        step["status"] = "running"
        step["attempt_count"] = 1
        run["status"] = "running"
        self.assertIsNotNone(self.durable.save_run(self.claim, run))

    def _deliver_and_claim(self):
        self._prepare()
        self._mark_step_running()
        delivered = self.handoff.deliver(self.claim, self.key)
        task = self.handoff.claim_for_worker(
            self.claim, self.key, worker_id="worker-a", lease_seconds=30
        )
        return delivered, task

    def _callback_payload(self) -> dict:
        return {"result": _measured_result()}

    def test_deliver_enqueues_once_and_duplicate_delivery_is_idempotent(self):
        self._prepare()
        first = self.handoff.deliver(self.claim, self.key)
        self.assertEqual("dispatching", first["status"])
        self.assertTrue(first["delivered"])
        self.assertEqual(1, len(self.queue.outbox_events()))
        second = self.handoff.deliver(self.claim, self.key)
        self.assertEqual("dispatching", second["status"])
        self.assertFalse(second["delivered"])
        self.assertTrue(second["deduplicated"])
        self.assertEqual(first["task_id"], second["task_id"])
        self.assertEqual(1, len(self.queue.outbox_events()))
        self.assertEqual(
            ["task.queued"],
            [event.event_type for event in self.queue.outbox_events()],
        )
        intent = self.durable.get_dispatch_intent(OWNER, RUN, self.key)
        self.assertEqual("dispatching", intent["status"])
        self.assertEqual(first["task_id"], intent["task_id"])
        self.assertEqual(1, intent["fencing_token"])
        task = self.queue.get_task(first["task_id"])
        self.assertIsNotNone(task)
        self.assertEqual(first["task_id"], task_id_for_dispatch(self.key))
        self.assertEqual(self.key, task.payload["idempotency_key"])
        self.assertEqual(intent["request_fingerprint"], task.payload["request_fingerprint"])

    def test_stale_claim_cannot_deliver_or_commit(self):
        self._prepare()
        old_claim = dict(self.claim)
        self.assertTrue(self.durable.release_claim(self.claim))
        new_claim = self.durable.acquire_claim(OWNER, RUN, "worker-b", ttl_seconds=120)
        assert new_claim is not None
        self.assertGreater(new_claim["fencing_token"], old_claim["fencing_token"])
        with self.assertRaises(DispatchHandoffStale):
            self.handoff.deliver(old_claim, self.key)
        self.assertEqual([], self.queue.outbox_events())
        self.assertIsNone(self.queue.get_task(task_id_for_dispatch(self.key)))

    def test_stale_queue_lease_cannot_commit_after_worker_reclaim(self):
        self._prepare()
        self._mark_step_running()
        delivered = self.handoff.deliver(self.claim, self.key)
        task_a = self.handoff.claim_for_worker(
            self.claim, self.key, worker_id="worker-a", lease_seconds=30
        )
        self._queue_sql(
            "UPDATE research_queue SET lease_until=? WHERE task_id=?",
            ("2000-01-01T00:00:00+00:00", delivered["task_id"]),
        )
        self.assertEqual(1, self.queue.recover_expired_leases())
        task_b = self.handoff.claim_for_worker(
            self.claim, self.key, worker_id="worker-b", lease_seconds=30
        )
        self.assertNotEqual(task_a.lease_id, task_b.lease_id)
        with self.assertRaises(DispatchHandoffStale):
            self.handoff.commit_result(
                self.claim,
                self.key,
                lease_id=task_a.lease_id,
                callback_id="callback-worker-a",
                status="completed",
                payload=self._callback_payload(),
            )
        self.assertEqual(
            "dispatching",
            self.durable.get_dispatch_intent(OWNER, RUN, self.key)["status"],
        )
        self.assertEqual([], self.durable.list_executor_callbacks(OWNER, RUN))
        committed = self.handoff.commit_result(
            self.claim,
            self.key,
            lease_id=task_b.lease_id,
            callback_id="callback-worker-b",
            status="completed",
            payload=self._callback_payload(),
        )
        self.assertEqual("completed", committed["status"])
        self.assertEqual("completed", self.queue.task_status(delivered["task_id"]))
        intent = self.durable.get_dispatch_intent(OWNER, RUN, self.key)
        self.assertEqual("completed", intent["status"])

    def test_stale_fencing_generation_cannot_commit(self):
        self._prepare()
        self._mark_step_running()
        self.handoff.deliver(self.claim, self.key)
        task = self.handoff.claim_for_worker(
            self.claim, self.key, worker_id="worker-a", lease_seconds=30
        )
        old_claim = dict(self.claim)
        self.assertTrue(self.durable.release_claim(self.claim))
        new_claim = self.durable.acquire_claim(OWNER, RUN, "worker-b", ttl_seconds=120)
        assert new_claim is not None
        with self.assertRaises(DispatchHandoffStale):
            self.handoff.commit_result(
                old_claim,
                self.key,
                lease_id=task.lease_id,
                callback_id="callback-old-fence",
                status="completed",
                payload=self._callback_payload(),
            )
        self.assertEqual([], self.durable.list_executor_callbacks(OWNER, RUN))
        self.assertEqual("dispatching", self.durable.get_dispatch_intent(OWNER, RUN, self.key)["status"])

    def test_crash_after_enqueue_before_transition_converges_without_duplicate(self):
        self._prepare()
        task_id = task_id_for_dispatch(self.key)
        with patch.object(
            self.durable, "transition_dispatch", side_effect=RuntimeError("crash boundary")
        ):
            with self.assertRaisesRegex(RuntimeError, "crash boundary"):
                self.handoff.deliver(self.claim, self.key)
        self.assertEqual("prepared", self.durable.get_dispatch_intent(OWNER, RUN, self.key)["status"])
        self.assertIsNotNone(self.queue.get_task(task_id))
        restarted = V3DispatchHandoff(self.durable, self.queue)
        result = restarted.deliver(self.claim, self.key)
        self.assertEqual("dispatching", result["status"])
        self.assertEqual(task_id, result["task_id"])
        self.assertEqual(1, len([e for e in self.queue.outbox_events() if e.event_type == "task.queued"]))
        self.assertEqual("dispatching", self.durable.get_dispatch_intent(OWNER, RUN, self.key)["status"])

    def test_crash_after_callback_record_before_apply_converges(self):
        self._deliver_and_claim()
        payload = self._callback_payload()
        with patch.object(
            self.durable, "apply_executor_callback", side_effect=RuntimeError("crash boundary")
        ):
            with self.assertRaisesRegex(RuntimeError, "crash boundary"):
                self.handoff.commit_result(
                    self.claim,
                    self.key,
                    lease_id=self.queue.get_task(task_id_for_dispatch(self.key)).lease_id,
                    callback_id="callback-1",
                    status="completed",
                    payload=payload,
                )
        task = self.queue.get_task(task_id_for_dispatch(self.key))
        self.assertEqual("running", self.queue.task_status(task.task_id))
        self.assertEqual(1, len(self.durable.list_executor_callbacks(OWNER, RUN)))
        committed = V3DispatchHandoff(self.durable, self.queue).commit_result(
            self.claim,
            self.key,
            lease_id=task.lease_id,
            callback_id="callback-1",
            status="completed",
            payload=payload,
        )
        self.assertEqual("completed", committed["status"])
        self.assertEqual("completed", self.queue.task_status(task.task_id))
        self.assertEqual("completed", self.durable.get_dispatch_intent(OWNER, RUN, self.key)["status"])

    def test_crash_after_commit_before_queue_ack_is_idempotent(self):
        self._deliver_and_claim()
        task = self.queue.get_task(task_id_for_dispatch(self.key))
        payload = self._callback_payload()
        original_ack = self.queue.ack
        calls = {"count": 0}

        def flaky_ack(task_id, lease_id):
            calls["count"] += 1
            if calls["count"] == 1:
                raise RuntimeError("crash before ack")
            return original_ack(task_id, lease_id)

        with patch.object(self.queue, "ack", side_effect=flaky_ack):
            with self.assertRaisesRegex(RuntimeError, "crash before ack"):
                self.handoff.commit_result(
                    self.claim,
                    self.key,
                    lease_id=task.lease_id,
                    callback_id="callback-1",
                    status="completed",
                    payload=payload,
                )
        self.assertEqual("completed", self.durable.get_dispatch_intent(OWNER, RUN, self.key)["status"])
        self.assertEqual("running", self.queue.task_status(task.task_id))
        replayed = self.handoff.commit_result(
            self.claim,
            self.key,
            lease_id=task.lease_id,
            callback_id="callback-1",
            status="completed",
            payload=payload,
        )
        self.assertTrue(replayed["duplicate"])
        self.assertEqual("completed", self.queue.task_status(task.task_id))
        self.assertEqual(1, len(self.durable.list_executor_callbacks(OWNER, RUN)))
        run = self.durable.get_run(OWNER, RUN)
        self.assertEqual("completed", run["status"])
        self.assertEqual("completed", run["steps"][0]["status"])

    def test_worker_restart_can_ack_terminal_intent_without_rerun(self):
        self._deliver_and_claim()
        task = self.queue.get_task(task_id_for_dispatch(self.key))
        payload = self._callback_payload()
        with patch.object(self.queue, "ack", side_effect=RuntimeError("worker died")):
            with self.assertRaisesRegex(RuntimeError, "worker died"):
                self.handoff.commit_result(
                    self.claim,
                    self.key,
                    lease_id=task.lease_id,
                    callback_id="callback-1",
                    status="completed",
                    payload=payload,
                )
        self._queue_sql(
            "UPDATE research_queue SET lease_until=? WHERE task_id=?",
            ("2000-01-01T00:00:00+00:00", task.task_id),
        )
        self.assertEqual(1, self.queue.recover_expired_leases())
        new_task = self.handoff.claim_for_worker(
            self.claim, self.key, worker_id="worker-b", lease_seconds=30
        )
        restarted = V3DispatchHandoff(self.durable, self.queue)
        result = restarted.acknowledge_existing_result(
            self.claim, self.key, lease_id=new_task.lease_id
        )
        self.assertEqual("completed", result["status"])
        self.assertEqual("completed", self.queue.task_status(task.task_id))
        self.assertEqual(1, len(self.durable.list_executor_callbacks(OWNER, RUN)))
        self.assertEqual("completed", self.durable.get_run(OWNER, RUN)["steps"][0]["status"])

    def test_ambiguous_result_persists_reconciliation_and_quarantines_queue(self):
        self._deliver_and_claim()
        task = self.queue.get_task(task_id_for_dispatch(self.key))
        result = self.handoff.mark_ambiguous(
            self.claim, self.key, reason="executor_outcome_unknown"
        )
        self.assertEqual("reconciliation_required", result["status"])
        self.assertEqual("failed", self.queue.task_status(task.task_id))
        intent = self.durable.get_dispatch_intent(OWNER, RUN, self.key)
        self.assertEqual("reconciliation_required", intent["status"])
        run = self.durable.get_run(OWNER, RUN)
        self.assertEqual("reconciliation_required", run["status"])
        self.assertEqual("reconciliation_required", run["steps"][0]["status"])
        self.assertIn(
            "task.reconciliation_required",
            [event.event_type for event in self.queue.outbox_events()],
        )
        self.assertEqual(0, self.queue.recover_expired_leases())
        self.assertIsNone(self.queue.claim(worker_id="worker-c"))
        self.assertIsNone(self.queue.claim_task(task.task_id, worker_id="worker-c"))
        with self.assertRaises(DispatchHandoffError):
            self.handoff.commit_result(
                self.claim,
                self.key,
                lease_id=task.lease_id,
                callback_id="callback-too-late",
                status="completed",
                payload=self._callback_payload(),
            )
        self.assertEqual([], self.durable.list_executor_callbacks(OWNER, RUN))
        repeated = self.handoff.mark_ambiguous(
            self.claim, self.key, reason="executor_outcome_unknown"
        )
        self.assertEqual("reconciliation_required", repeated["status"])

    def test_conflicting_queue_task_payload_is_quarantined_as_reconciliation(self):
        self._prepare()
        task_id = task_id_for_dispatch(self.key)
        self.queue.enqueue(
            QueueTask(task_id, f"{OWNER}:{RUN}", {"tampered": True})
        )
        result = self.handoff.deliver(self.claim, self.key)
        self.assertEqual("reconciliation_required", result["status"])
        self.assertEqual("queue_task_conflict", result["reason"])
        intent = self.durable.get_dispatch_intent(OWNER, RUN, self.key)
        self.assertEqual("reconciliation_required", intent["status"])
        stored = self.queue.get_task(task_id)
        self.assertEqual({"tampered": True}, dict(stored.payload))
        self.assertEqual("failed", self.queue.task_status(task_id))

    def test_callback_replay_is_idempotent_and_conflicting_replay_rejected(self):
        self._deliver_and_claim()
        task = self.queue.get_task(task_id_for_dispatch(self.key))
        payload = self._callback_payload()
        first = self.handoff.commit_result(
            self.claim,
            self.key,
            lease_id=task.lease_id,
            callback_id="callback-1",
            status="completed",
            payload=payload,
        )
        self.assertEqual("completed", first["status"])
        replay = self.handoff.commit_result(
            self.claim,
            self.key,
            lease_id=task.lease_id,
            callback_id="callback-1",
            status="completed",
            payload=payload,
        )
        self.assertTrue(replay["duplicate"])
        self.assertEqual("completed", self.queue.task_status(task.task_id))
        self.assertEqual(1, len(self.durable.list_executor_callbacks(OWNER, RUN)))
        with self.assertRaises(DispatchHandoffConflict):
            self.handoff.commit_result(
                self.claim,
                self.key,
                lease_id=task.lease_id,
                callback_id="callback-1",
                status="completed",
                payload={"result": {**_measured_result(), "text": "tampered"}},
            )
        self.assertEqual(1, len(self.durable.list_executor_callbacks(OWNER, RUN)))

    def test_failed_result_marks_dispatch_and_run_failed(self):
        self._deliver_and_claim()
        task = self.queue.get_task(task_id_for_dispatch(self.key))
        result = self.handoff.commit_result(
            self.claim,
            self.key,
            lease_id=task.lease_id,
            callback_id="callback-failed",
            status="failed",
            payload={"error": "worker_failed"},
        )
        self.assertEqual("failed", result["status"])
        self.assertEqual("failed", self.queue.task_status(task.task_id))
        self.assertEqual("failed", self.durable.get_dispatch_intent(OWNER, RUN, self.key)["status"])
        run = self.durable.get_run(OWNER, RUN)
        self.assertEqual("failed", run["status"])
        self.assertIsNone(run["steps"][0]["result"])

    def test_reconcile_converges_pending_delivery_and_detects_missing_task(self):
        self._prepare()
        task_id = task_id_for_dispatch(self.key)
        with patch.object(
            self.durable, "transition_dispatch", side_effect=RuntimeError("crash boundary")
        ):
            with self.assertRaises(RuntimeError):
                self.handoff.deliver(self.claim, self.key)
        reconciled = self.handoff.reconcile(self.claim, self.key)
        self.assertEqual("dispatching", reconciled["status"])
        self.assertTrue(reconciled["reconciled"])
        self._queue_sql("DELETE FROM research_queue WHERE task_id=?", (task_id,))
        missing = self.handoff.reconcile(self.claim, self.key)
        self.assertEqual("reconciliation_required", missing["status"])
        self.assertEqual("queue_task_missing", missing["reason"])
        self.assertEqual(
            "reconciliation_required",
            self.durable.get_dispatch_intent(OWNER, RUN, self.key)["status"],
        )

    def test_queue_outbox_projects_completed_handoff_into_workflow_state(self):
        self._deliver_and_claim()
        task = self.queue.get_task(task_id_for_dispatch(self.key))
        self.handoff.commit_result(
            self.claim,
            self.key,
            lease_id=task.lease_id,
            callback_id="callback-1",
            status="completed",
            payload=self._callback_payload(),
        )
        event_store = DurableWorkflowEventStore(Path(self.temp.name) / "events.db")
        projection = WorkflowStateProjector(Path(self.temp.name) / "projection.db")
        published = self.queue.drain_outbox(
            event_store, workflow_id=RUN, correlation_id=RUN
        )
        self.assertEqual({"published": 3, "failed": 0}, published)
        for event in event_store.list_events(RUN, task.task_id):
            projection.apply(event)
        projected = projection.get(RUN, task.task_id)
        self.assertIsNotNone(projected)
        self.assertEqual("SUCCEEDED", projected.state)

    def test_independent_processes_deliver_exactly_one_queue_task(self):
        self._prepare()
        context = multiprocessing.get_context("spawn")
        barrier = context.Barrier(2)
        out = context.Queue()
        workers = [
            context.Process(
                target=_deliver_in_process,
                args=(str(self.db_path), str(self.queue_path), dict(self.claim), self.key, barrier, out),
            )
            for _ in range(2)
        ]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(timeout=45)
        self.assertTrue(all(worker.exitcode == 0 for worker in workers))
        results = [out.get(timeout=5) for _ in workers]
        self.assertTrue(all(item[0] == "dispatching" for item in results), results)
        self.assertEqual(1, len({item[2] for item in results}))
        with closing(sqlite3.connect(self.queue_path)) as db:
            task_count = db.execute("SELECT COUNT(*) FROM research_queue").fetchone()[0]
            queued_outbox = db.execute(
                "SELECT COUNT(*) FROM queue_outbox WHERE event_type='task.queued'"
            ).fetchone()[0]
        self.assertEqual(1, task_count)
        self.assertEqual(1, queued_outbox)
        self.assertEqual(
            "dispatching",
            self.durable.get_dispatch_intent(OWNER, RUN, self.key)["status"],
        )


    def test_agent_orchestrator_dispatches_through_v3_handoff(self):
        from agent_orchestrator import AgentOrchestrator
        from agent_platform import AgentRouter

        class CountingRuntime:
            def __init__(self):
                self.router = AgentRouter()
                self.calls = 0

            def submit(self, objective, requested_agent=None, context=None, confirmed=False):
                self.calls += 1
                raise AssertionError("legacy runtime.submit must not be used with V3 handoff")

        runtime = CountingRuntime()
        orchestrator = AgentOrchestrator(
            runtime=runtime,
            durable_store=self.durable,
            require_permission_grants=False,
            v3_handoff=self.handoff,
            load_existing=False,
        )
        created = orchestrator.create_run(
            "route dispatch through V3 handoff",
            [{"step_id": "work", "objective": "do durable work"}],
            owner_id=OWNER,
        )
        run_id = created["run_id"]
        result = orchestrator.execute(run_id, owner_id=OWNER, confirmed=True)
        self.assertEqual(runtime.calls, 0)
        step = result["steps"][0]
        key = self.durable.derive_dispatch_idempotency_key(
            owner_id=OWNER,
            run_id=run_id,
            step_id="work",
            attempt=1,
            executor_id="research_os.agent_task_queue",
            operation="agent_task.submit",
        )
        task_id = task_id_for_dispatch(key)
        self.assertEqual(step["task_id"], task_id)
        self.assertEqual(step["status"], "queued")
        task = self.queue.get_task(task_id)
        self.assertIsNotNone(task)
        self.assertEqual(task.task_id, task_id)
        intent = self.durable.get_dispatch_intent(OWNER, run_id, key)
        self.assertIsNotNone(intent)
        self.assertEqual(intent["task_id"], task_id)
        self.assertIn(intent["status"], {"accepted", "dispatching"})

    def test_configured_database_orchestrator_wires_v3_queue_handoff(self):
        import agent_server

        with patch.dict(
            os.environ,
            {
                "RENDER": "",
                "RESEARCH_OS_RUNTIME_MODE": "local",
                "RESEARCH_OS_ORCHESTRATION_BACKEND": "database",
                "RESEARCH_OS_DATABASE_URL": "",
                "RESEARCH_OS_DATA_DIR": self.temp.name,
                "RESEARCH_OS_V3_QUEUE_PATH": str(self.queue_path),
            },
            clear=False,
        ):
            orchestrator = agent_server._configured_orchestrator()
            try:
                self.assertIsInstance(orchestrator.v3_handoff, V3DispatchHandoff)
                self.assertEqual(orchestrator.v3_handoff.queue.path, self.queue_path)
            finally:
                orchestrator.close()


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import multiprocessing
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    from .cloud_local_store import CloudLocalStore
    from .orchestration_durable_store import DurableOrchestrationStore
except ImportError:  # pragma: no cover - direct unittest discovery
    from cloud_local_store import CloudLocalStore
    from orchestration_durable_store import DurableOrchestrationStore


def _claim_in_process(database_path: str, gate, release_gate, results) -> None:
    with patch.dict(os.environ, {
        "RESEARCH_OS_RUNTIME_MODE": "local",
        "RESEARCH_OS_DATABASE_URL": "",
        "RENDER": "",
    }, clear=False):
        store = CloudLocalStore(sqlite_path=database_path)
        durable = DurableOrchestrationStore(store)
        gate.wait(timeout=15)
        claim = durable.acquire_claim("owner-a", "run-a", claimant=f"worker-{os.getpid()}")
        results.put(bool(claim))
        release_gate.wait(timeout=15)
        if claim:
            durable.release_claim(claim)
        store.close()


def _crash_after_persisting_running_state(database_path: str) -> None:
    with patch.dict(os.environ, {
        "RESEARCH_OS_RUNTIME_MODE": "local",
        "RESEARCH_OS_DATABASE_URL": "",
        "RENDER": "",
    }, clear=False):
        store = CloudLocalStore(sqlite_path=database_path)
        durable = DurableOrchestrationStore(store)
        claim = durable.acquire_claim("owner-a", "run-a", "crashing-worker")
        payload = durable.get_run("owner-a", "run-a")
        payload["status"] = "running"
        payload["steps"][0]["status"] = "running"
        durable.save_run(claim, payload)
        os._exit(0)


class DurableOrchestrationStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {
            "RESEARCH_OS_RUNTIME_MODE": "local",
            "RESEARCH_OS_DATABASE_URL": "",
            "RENDER": "",
        }, clear=False)
        self.env.start()
        self.db_path = Path(self.temp.name) / "orchestration.sqlite3"
        self.store = CloudLocalStore(sqlite_path=self.db_path)
        self.durable = DurableOrchestrationStore(self.store)
        self.assertEqual(2, self.durable.schema_version())
        DurableOrchestrationStore(self.store)  # idempotent schema initialization
        self.assertEqual(2, self.durable.schema_version())
        self.durable.create_run("owner-a", {
            "run_id": "run-a", "owner_id": "owner-a", "status": "planned",
            "steps": [{"step_id": "one", "status": "planned"}], "events": [],
        })

    def tearDown(self):
        self.store.close()
        self.env.stop()
        self.temp.cleanup()

    def test_two_independent_processes_obtain_exactly_one_live_claim(self):
        ctx = multiprocessing.get_context("spawn")
        gate = ctx.Event()
        release_gate = ctx.Event()
        results = ctx.Queue()
        workers = [
            ctx.Process(target=_claim_in_process, args=(str(self.db_path), gate, release_gate, results))
            for _ in range(2)
        ]
        for worker in workers:
            worker.start()
        gate.set()
        outcomes = [results.get(timeout=20) for _ in workers]
        release_gate.set()
        for worker in workers:
            worker.join(timeout=20)
            self.assertEqual(worker.exitcode, 0)
        self.assertEqual(sum(outcomes), 1)

    def test_fencing_is_monotonic_and_stale_claim_cannot_save_or_release(self):
        first = self.durable.acquire_claim("owner-a", "run-a", "worker-one", ttl_seconds=30)
        self.assertIsNotNone(first)
        with self.store._transaction() as db:
            self.store._execute(
                db,
                "UPDATE research_os_orchestration_runs SET lease_expires_at_ms=0 WHERE owner_id=? AND run_id=?",
                ("owner-a", "run-a"),
            )
        second = self.durable.acquire_claim("owner-a", "run-a", "worker-two", ttl_seconds=30)
        self.assertIsNotNone(second)
        self.assertGreater(second["fencing_token"], first["fencing_token"])
        payload = self.durable.get_run("owner-a", "run-a")
        payload["status"] = "completed"
        self.assertIsNone(self.durable.save_run(first, payload))
        self.assertFalse(self.durable.release_claim(first))
        self.assertEqual(2, self.durable.save_run(second, payload))
        self.assertTrue(self.durable.release_claim(second))
        self.assertEqual("completed", self.durable.get_run("owner-a", "run-a")["status"])
        audit = self.durable.list_claim_audit("owner-a", "run-a")
        self.assertCountEqual(
            ["claim.acquired", "claim.expired_reclaimed", "claim.acquired", "claim.released"],
            [item["event_type"] for item in audit],
        )
        self.assertNotIn(first["claim_token"], str(audit))
        self.assertNotIn(second["claim_token"], str(audit))

    def test_record_version_compare_and_swap_rejects_stale_snapshot(self):
        claim = self.durable.acquire_claim("owner-a", "run-a", "worker-one")
        stale_snapshot = dict(claim)
        first_payload = self.durable.get_run("owner-a", "run-a")
        first_payload["status"] = "blocked"
        self.assertEqual(2, self.durable.save_run(claim, first_payload))

        stale_payload = self.durable.get_run("owner-a", "run-a")
        stale_payload["status"] = "completed"
        self.assertIsNone(self.durable.save_run(stale_snapshot, stale_payload))
        self.assertEqual(
            "blocked", self.durable.get_run("owner-a", "run-a")["status"]
        )
        self.assertTrue(self.durable.release_claim(claim))

    def test_partial_claim_metadata_fails_closed_and_is_audited(self):
        with self.store._transaction() as db:
            self.store._execute(
                db,
                """UPDATE research_os_orchestration_runs
                   SET claim_owner=?,claim_token_hash=NULL,lease_expires_at_ms=NULL
                   WHERE owner_id=? AND run_id=?""",
                ("orphaned-worker", "owner-a", "run-a"),
            )

        self.assertIsNone(
            self.durable.acquire_claim("owner-a", "run-a", "replacement-worker")
        )
        recovered = self.durable.get_run("owner-a", "run-a")
        self.assertEqual("reconciliation_required", recovered["status"])
        self.assertEqual(
            "reconciliation_required", recovered["steps"][0]["status"]
        )
        self.assertIn(
            "run.claim_corrupt_reconciliation_required",
            [event["event_type"] for event in recovered["events"]],
        )
        with self.store._reader() as db:
            row = self.store._execute(
                db,
                """SELECT claim_owner,claim_token_hash,lease_expires_at_ms
                   FROM research_os_orchestration_runs
                   WHERE owner_id=? AND run_id=?""",
                ("owner-a", "run-a"),
            ).fetchone()
        self.assertIsNone(row["claim_owner"])
        self.assertIsNone(row["claim_token_hash"])
        self.assertIsNone(row["lease_expires_at_ms"])
        audit = self.durable.list_claim_audit("owner-a", "run-a")
        self.assertIn(
            "claim.corrupt_reconciliation_required",
            [item["event_type"] for item in audit],
        )

    def test_claim_credential_is_not_persisted_and_owner_scope_is_enforced(self):
        claim = self.durable.acquire_claim("owner-a", "run-a", "worker-one")
        self.assertIsNotNone(claim)
        with self.store._reader() as db:
            row = self.store._execute(
                db,
                "SELECT claim_token_hash FROM research_os_orchestration_runs WHERE owner_id=? AND run_id=?",
                ("owner-a", "run-a"),
            ).fetchone()
        self.assertNotEqual(claim["claim_token"], row["claim_token_hash"])
        self.assertIsNone(self.durable.get_run("owner-b", "run-a"))
        with self.assertRaisesRegex(ValueError, "scope_mismatch"):
            self.durable.save_run(claim, {
                "run_id": "run-a", "owner_id": "owner-b", "status": "completed",
            })

    def test_expired_claim_with_running_work_fails_closed_to_reconciliation(self):
        claim = self.durable.acquire_claim("owner-a", "run-a", "worker-one")
        self.assertIsNotNone(claim)
        payload = self.durable.get_run("owner-a", "run-a")
        payload["status"] = "running"
        payload["steps"][0]["status"] = "running"
        next_version = self.durable.save_run(claim, payload)
        self.assertEqual(2, next_version)
        claim["record_version"] = next_version
        with self.store._transaction() as db:
            self.store._execute(
                db,
                "UPDATE research_os_orchestration_runs SET lease_expires_at_ms=0 WHERE owner_id=? AND run_id=?",
                ("owner-a", "run-a"),
            )
        self.assertIsNone(self.durable.acquire_claim("owner-a", "run-a", "worker-two"))
        recovered = self.durable.get_run("owner-a", "run-a")
        self.assertEqual("reconciliation_required", recovered["status"])
        self.assertEqual("reconciliation_required", recovered["steps"][0]["status"])
        self.assertIn(
            "run.claim_expired_reconciliation_required",
            [event["event_type"] for event in recovered["events"]],
        )
        audit = self.durable.list_claim_audit("owner-a", "run-a")
        self.assertIn(
            "claim.expired_ambiguous",
            [item["event_type"] for item in audit],
        )

    def test_process_termination_after_running_persist_fails_closed(self):
        ctx = multiprocessing.get_context("spawn")
        worker = ctx.Process(
            target=_crash_after_persisting_running_state,
            args=(str(self.db_path),),
        )
        worker.start()
        worker.join(timeout=20)
        self.assertFalse(worker.is_alive())
        self.assertEqual(0, worker.exitcode)

        with self.store._transaction() as db:
            self.store._execute(
                db,
                "UPDATE research_os_orchestration_runs SET lease_expires_at_ms=0 WHERE owner_id=? AND run_id=?",
                ("owner-a", "run-a"),
            )
        self.assertIsNone(
            self.durable.acquire_claim("owner-a", "run-a", "recovery-worker")
        )
        recovered = self.durable.get_run("owner-a", "run-a")
        self.assertEqual("reconciliation_required", recovered["status"])
        self.assertEqual(
            "reconciliation_required", recovered["steps"][0]["status"]
        )

    def test_claim_acquisition_rolls_back_if_audit_append_fails(self):
        original = self.durable._audit_claim

        def fail_audit(*args, **kwargs):
            raise RuntimeError("simulated audit storage failure")

        self.durable._audit_claim = fail_audit
        try:
            with self.assertRaisesRegex(RuntimeError, "audit storage failure"):
                self.durable.acquire_claim("owner-a", "run-a", "worker-one")
        finally:
            self.durable._audit_claim = original

        with self.store._reader() as db:
            row = self.store._execute(
                db,
                """SELECT fencing_token,claim_owner,claim_token_hash
                   FROM research_os_orchestration_runs WHERE owner_id=? AND run_id=?""",
                ("owner-a", "run-a"),
            ).fetchone()
        self.assertEqual(0, row["fencing_token"])
        self.assertIsNone(row["claim_owner"])
        self.assertIsNone(row["claim_token_hash"])
        self.assertEqual([], self.durable.list_claim_audit("owner-a", "run-a"))

    def test_claim_with_missing_expiry_fails_closed(self):
        claim = self.durable.acquire_claim("owner-a", "run-a", "worker-one")
        self.assertIsNotNone(claim)
        with self.store._transaction() as db:
            self.store._execute(
                db,
                """UPDATE research_os_orchestration_runs SET lease_expires_at_ms=NULL
                   WHERE owner_id=? AND run_id=?""",
                ("owner-a", "run-a"),
            )
        self.assertIsNone(self.durable.acquire_claim("owner-a", "run-a", "worker-two"))
        self.assertEqual(
            "reconciliation_required",
            self.durable.get_run("owner-a", "run-a")["status"],
        )

    def test_renewal_and_save_require_current_unexpired_claim(self):
        claim = self.durable.acquire_claim("owner-a", "run-a", "worker-one")
        renewed = self.durable.renew_claim(claim, ttl_seconds=45)
        self.assertIsNotNone(renewed)
        self.assertGreater(renewed["lease_expires_at_ms"], claim["lease_expires_at_ms"])
        with self.store._transaction() as db:
            self.store._execute(
                db,
                "UPDATE research_os_orchestration_runs SET lease_expires_at_ms=0 WHERE owner_id=? AND run_id=?",
                ("owner-a", "run-a"),
            )
        self.assertIsNone(self.durable.renew_claim(renewed))
        self.assertIsNone(self.durable.save_run(renewed, self.durable.get_run("owner-a", "run-a")))


@unittest.skipUnless(os.getenv("RESEARCH_OS_TEST_POSTGRES_URL"), "disposable PostgreSQL URL not configured")
class DurableOrchestrationPostgresTests(unittest.TestCase):
    def test_postgres_backend_initializes_and_serializes_claims(self):
        import threading

        database_url = os.environ["RESEARCH_OS_TEST_POSTGRES_URL"]
        setup = CloudLocalStore(database_url=database_url)
        run_id = "postgres-test-" + os.urandom(8).hex()
        try:
            durable = DurableOrchestrationStore(setup)
            durable.create_run("wp02-test-owner", {
                "run_id": run_id, "owner_id": "wp02-test-owner",
                "status": "planned", "steps": [], "events": [],
            })
        finally:
            setup.close()

        barrier = threading.Barrier(2)
        release_gate = threading.Event()
        outcomes_ready = threading.Event()
        outcomes = []
        failures = []

        def attempt_claim(index):
            store = CloudLocalStore(database_url=database_url)
            try:
                durable = DurableOrchestrationStore(store)
                barrier.wait(timeout=15)
                claim = durable.acquire_claim(
                    "wp02-test-owner", run_id, f"postgres-worker-{index}"
                )
                outcomes.append(claim)
                if len(outcomes) == 2:
                    outcomes_ready.set()
                release_gate.wait(timeout=15)
                if claim:
                    durable.release_claim(claim)
            except BaseException as exc:
                failures.append(exc)
            finally:
                store.close()

        workers = [
            threading.Thread(target=attempt_claim, args=(index,))
            for index in range(2)
        ]
        for worker in workers:
            worker.start()
        self.assertTrue(outcomes_ready.wait(timeout=20))
        release_gate.set()
        for worker in workers:
            worker.join(timeout=10)
        self.assertTrue(all(not worker.is_alive() for worker in workers))
        self.assertEqual([], failures)
        self.assertEqual(1, sum(item is not None for item in outcomes))

        cleanup = CloudLocalStore(database_url=database_url)
        try:
            with cleanup._transaction() as db:
                cleanup._execute(
                    db,
                    "DELETE FROM research_os_orchestration_claim_audit WHERE owner_id=? AND run_id=?",
                    ("wp02-test-owner", run_id),
                )
                cleanup._execute(
                    db,
                    "DELETE FROM research_os_orchestration_runs WHERE owner_id=? AND run_id=?",
                    ("wp02-test-owner", run_id),
                )
        finally:
            cleanup.close()



if __name__ == "__main__":
    unittest.main()

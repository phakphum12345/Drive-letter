from __future__ import annotations

import concurrent.futures
import os
import tempfile
import uuid
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from cloud_local_store import CloudLocalStore
from orchestration_durable_store import DurableOrchestrationStore
from orchestration_permission_store import OrchestrationPermissionStore


class CountingRuntime:
    def __init__(self):
        from agent_platform import AgentRouter
        self.router = AgentRouter()
        self.calls = 0

    def submit(self, objective, requested_agent=None, context=None, confirmed=False):
        self.calls += 1
        return {
            "task_id": "permission-task-1",
            "status": "completed",
            "result": {"objective": objective, "confirmed": confirmed},
            "error": None,
        }


class OrchestrationPermissionStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {
            "RESEARCH_OS_RUNTIME_MODE": "local",
            "RESEARCH_OS_DATABASE_URL": "",
            "RENDER": "",
        }, clear=False)
        self.env.start()
        self.db_path = Path(self.temp.name) / "permissions.sqlite3"
        self.store = CloudLocalStore(sqlite_path=self.db_path)
        self.durable = DurableOrchestrationStore(self.store)
        self.permissions = OrchestrationPermissionStore(self.store)
        self.durable.create_run("owner-a", {
            "run_id": "run-a", "owner_id": "owner-a", "status": "planned",
            "steps": [{"step_id": "step-a", "status": "planned"}], "events": [],
        })
        self.claim = self.durable.acquire_claim("owner-a", "run-a", "worker-a")

    def tearDown(self):
        self.store.close()
        self.env.stop()
        self.temp.cleanup()

    def _request(self, *, step_id="step-a", attempt=1, payload=None):
        return self.permissions.request_grant(
            owner_id="owner-a",
            principal_id="principal-a",
            session_id="session-a",
            run_id="run-a",
            step_id=step_id,
            attempt=attempt,
            executor_id="research_os.agent_task_queue",
            operation="agent_task.submit",
            risk_class="side_effect",
            request_payload=payload or {"objective": "write data"},
        )

    def _approve(self, grant):
        return self.permissions.decide_grant(
            owner_id="owner-a",
            grant_id=grant["grant_id"],
            approver_id="approver-a",
            approved=True,
            reason="explicit user approval",
        )

    def _consume(self, grant, *, step_id="step-a", attempt=1, payload=None):
        return self.permissions.consume_grant(
            claim=self.claim,
            grant_id=grant["grant_id"],
            principal_id="principal-a",
            session_id="session-a",
            step_id=step_id,
            attempt=attempt,
            executor_id="research_os.agent_task_queue",
            operation="agent_task.submit",
            request_payload=payload or {"objective": "write data"},
            dispatch_idempotency_key="ros-dispatch-v1-test",
        )

    def test_database_orchestrator_fails_closed_without_permission_store(self):
        from agent_orchestrator import AgentOrchestrator

        with self.assertRaisesRegex(ValueError, "requires the durable permission store"):
            AgentOrchestrator(durable_store=self.durable)

    def test_durable_orchestrator_does_not_dispatch_until_exact_step_grant_is_approved(self):
        from agent_orchestrator import AgentOrchestrator

        runtime = CountingRuntime()
        orchestrator = AgentOrchestrator(
            runtime=runtime, durable_store=self.durable,
            permission_store=self.permissions,
        )
        created = orchestrator.create_run(
            "owner authorized dispatch",
            [{"step_id": "step-a", "objective": "write data"}],
            owner_id="owner-a",
        )
        waiting = orchestrator.execute(
            created["run_id"], owner_id="owner-a", session_id="session-a"
        )
        self.assertEqual("awaiting_permission", waiting["status"])
        self.assertEqual(0, runtime.calls)

        grant = orchestrator.request_step_permission_grant(
            created["run_id"], "step-a", owner_id="owner-a",
            principal_id="owner-a", session_id="session-a",
        )
        self.assertEqual("pending", grant["state"])
        still_waiting = orchestrator.execute(
            created["run_id"], owner_id="owner-a", session_id="session-a"
        )
        self.assertEqual("awaiting_permission", still_waiting["status"])
        self.assertEqual(0, runtime.calls)

        decided = orchestrator.decide_step_permission_grant(
            created["run_id"], grant["grant_id"], owner_id="owner-a",
            approver_id="owner-a", approved=True, reason="owner approved exact step",
        )
        self.assertEqual("approved", decided["state"])
        completed = orchestrator.execute(
            created["run_id"], confirmed=True, owner_id="owner-a", session_id="session-a"
        )
        self.assertEqual("completed", completed["status"])
        self.assertEqual(1, runtime.calls)
        self.assertTrue(completed["steps"][0]["result"]["confirmed"])
        events = self.permissions.list_audit(
            owner_id="owner-a", grant_id=grant["grant_id"]
        )
        self.assertEqual(
            ["grant.requested", "grant.approved", "grant.consumed"],
            [event["event_type"] for event in events],
        )

    def test_session_mismatch_never_dispatches_and_requires_a_new_grant(self):
        from agent_orchestrator import AgentOrchestrator

        runtime = CountingRuntime()
        orchestrator = AgentOrchestrator(
            runtime=runtime, durable_store=self.durable,
            permission_store=self.permissions,
        )
        created = orchestrator.create_run(
            "session bound dispatch",
            [{"step_id": "step-a", "objective": "write data"}],
            owner_id="owner-a",
        )
        orchestrator.execute(created["run_id"], owner_id="owner-a", session_id="session-a")
        grant = orchestrator.request_step_permission_grant(
            created["run_id"], "step-a", owner_id="owner-a",
            principal_id="owner-a", session_id="session-a",
        )
        orchestrator.decide_step_permission_grant(
            created["run_id"], grant["grant_id"], owner_id="owner-a",
            approver_id="owner-a", approved=True,
        )
        waiting = orchestrator.execute(
            created["run_id"], owner_id="owner-a", session_id="different-session"
        )
        self.assertEqual("awaiting_permission", waiting["status"])
        self.assertEqual(0, runtime.calls)
        revoked = self.permissions.get_grant(owner_id="owner-a", grant_id=grant["grant_id"])
        self.assertEqual("revoked", revoked["state"])

    def test_permission_grant_never_persists_secret_like_request_fields(self):
        with self.assertRaisesRegex(ValueError, "secret_like_field"):
            self.permissions.request_grant(
                owner_id="owner-a", principal_id="principal-a", session_id="session-a",
                run_id="run-a", step_id="step-a", attempt=1,
                executor_id="research_os.agent_task_queue", operation="agent_task.submit",
                risk_class="side_effect",
                request_payload={"objective": "write", "context": {"api_key": "do-not-store"}},
            )
        with self.assertRaisesRegex(ValueError, "secret_like_field"):
            self.permissions.request_grant(
                owner_id="owner-a", principal_id="principal-a", session_id="session-a",
                run_id="run-a", step_id="step-a", attempt=1,
                executor_id="research_os.agent_task_queue", operation="agent_task.submit",
                risk_class="side_effect", request_payload={"objective": "Bearer do-not-store"},
            )

    def test_concurrent_identical_grant_requests_return_one_pending_grant(self):
        barrier = threading.Barrier(2)
        grants = []

        def request():
            barrier.wait(timeout=5)
            grants.append(self._request())

        workers = [threading.Thread(target=request) for _ in range(2)]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(timeout=10)
        self.assertEqual(2, len(grants))
        self.assertEqual(1, len({grant["grant_id"] for grant in grants}))
        self.assertTrue(all(grant["state"] == "pending" for grant in grants))

    def test_pending_grant_is_not_authority_and_approval_is_required(self):
        grant = self._request()
        self.assertEqual("pending", grant["state"])
        with self.assertRaisesRegex(PermissionError, "not_usable"):
            self._consume(grant)

    def test_approved_grant_is_bound_and_single_use(self):
        grant = self._approve(self._request())
        consumed = self._consume(grant)
        self.assertEqual("consumed", consumed["state"])
        self.assertEqual("ros-dispatch-v1-test", consumed["dispatch_idempotency_key"])
        with self.assertRaisesRegex(PermissionError, "not_usable"):
            self._consume(grant)

    def test_changed_step_or_request_cannot_reuse_grant(self):
        grant = self._approve(self._request())
        with self.assertRaisesRegex(PermissionError, "binding_mismatch"):
            self._consume(grant, step_id="step-b")
        with self.assertRaisesRegex(PermissionError, "binding_mismatch"):
            self._consume(grant, payload={"objective": "different write"})

    def test_database_time_expiry_marks_pending_grant_expired(self):
        grant = self._request()
        with self.store._transaction() as db:
            self.store._execute(
                db,
                """UPDATE research_os_orchestration_permission_grants
                   SET expires_at_ms=0 WHERE owner_id=? AND grant_id=?""",
                ("owner-a", grant["grant_id"]),
            )
        decided = self.permissions.decide_grant(
            owner_id="owner-a", grant_id=grant["grant_id"],
            approver_id="approver-a", approved=True,
        )
        self.assertIsNone(decided)
        expired = self.permissions.get_grant(owner_id="owner-a", grant_id=grant["grant_id"])
        self.assertEqual("expired", expired["state"])

    def test_expired_grant_can_be_replaced_with_a_new_pending_grant(self):
        first = self._request()
        with self.store._transaction() as db:
            self.store._execute(
                db,
                """UPDATE research_os_orchestration_permission_grants
                   SET expires_at_ms=0 WHERE owner_id=? AND grant_id=?""",
                ("owner-a", first["grant_id"]),
            )
        self.assertIsNone(self.permissions.decide_grant(
            owner_id="owner-a", grant_id=first["grant_id"],
            approver_id="approver-a", approved=True,
        ))
        second = self._request()
        self.assertNotEqual(first["grant_id"], second["grant_id"])
        self.assertEqual("pending", second["state"])

    def test_approved_grant_expiring_before_dispatch_is_audited_and_denied(self):
        grant = self._approve(self._request())
        with self.store._transaction() as db:
            self.store._execute(
                db,
                """UPDATE research_os_orchestration_permission_grants
                   SET expires_at_ms=0 WHERE owner_id=? AND grant_id=?""",
                ("owner-a", grant["grant_id"]),
            )
        with self.assertRaisesRegex(PermissionError, "not_usable"):
            self._consume(grant)
        expired = self.permissions.get_grant(owner_id="owner-a", grant_id=grant["grant_id"])
        self.assertEqual("expired", expired["state"])
        events = [item["event_type"] for item in self.permissions.list_audit(
            owner_id="owner-a", grant_id=grant["grant_id"]
        )]
        self.assertIn("grant.expired", events)

    def test_revoked_grant_cannot_be_consumed(self):
        grant = self._approve(self._request())
        self.assertTrue(self.permissions.revoke_grant(
            owner_id="owner-a", grant_id=grant["grant_id"],
            actor_id="owner-a", reason="owner revoked",
        ))
        with self.assertRaisesRegex(PermissionError, "not_usable"):
            self._consume(grant)

    def test_stale_fencing_claim_cannot_consume_grant(self):
        grant = self._approve(self._request())
        old_claim = dict(self.claim)
        self.assertTrue(self.durable.release_claim(self.claim))
        self.claim = self.durable.acquire_claim("owner-a", "run-a", "worker-b")
        self.assertNotEqual(old_claim["fencing_token"], self.claim["fencing_token"])
        with self.assertRaisesRegex(PermissionError, "claim_stale"):
            self.permissions.consume_grant(
                claim=old_claim, grant_id=grant["grant_id"],
                principal_id="principal-a", session_id="session-a",
                step_id="step-a", attempt=1,
                executor_id="research_os.agent_task_queue",
                operation="agent_task.submit", request_payload={"objective": "write data"},
                dispatch_idempotency_key="ros-dispatch-v1-test",
            )

    def test_concurrent_consumption_has_one_winner(self):
        grant = self._approve(self._request())
        outcomes = []
        barrier = threading.Barrier(2)

        def consume():
            barrier.wait(timeout=5)
            try:
                outcomes.append(self._consume(grant)["state"])
            except PermissionError:
                outcomes.append("rejected")

        workers = [threading.Thread(target=consume) for _ in range(2)]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(timeout=10)
        self.assertEqual(["consumed", "rejected"], sorted(outcomes))

    def test_non_side_effect_risk_cannot_create_a_grant(self):
        with self.assertRaisesRegex(PermissionError, "risk_class_not_authorized"):
            self.permissions.request_grant(
                owner_id="owner-a", principal_id="principal-a", session_id="session-a",
                run_id="run-a", step_id="step-a", attempt=1,
                executor_id="research_os.agent_task_queue", operation="agent_task.submit",
                risk_class="read_only", request_payload={"objective": "read"},
            )

    def test_audit_is_append_only_for_request_approval_and_consumption(self):
        grant = self._approve(self._request())
        self._consume(grant)
        events = [item["event_type"] for item in self.permissions.list_audit(
            owner_id="owner-a", grant_id=grant["grant_id"]
        )]
        self.assertEqual(["grant.requested", "grant.approved", "grant.consumed"], events)


@unittest.skipUnless(
    os.getenv("RESEARCH_OS_TEST_POSTGRES_URL"),
    "disposable PostgreSQL integration database is not configured",
)
class PostgresPermissionGrantConcurrencyTests(unittest.TestCase):
    def setUp(self):
        self.database_url = os.environ["RESEARCH_OS_TEST_POSTGRES_URL"]
        self.store = CloudLocalStore(database_url=self.database_url)
        self.durable = DurableOrchestrationStore(self.store)
        self.permissions = OrchestrationPermissionStore(self.store)
        self.owner_id = "wp04-pg-owner-" + uuid.uuid4().hex
        self.run_id = "wp04-pg-run-" + uuid.uuid4().hex
        self.durable.create_run(self.owner_id, {
            "run_id": self.run_id, "owner_id": self.owner_id, "status": "planned",
            "steps": [{"step_id": "step-a", "status": "planned"}], "events": [],
        })
        self.claim = self.durable.acquire_claim(self.owner_id, self.run_id, "pg-owner")
        self.request_payload = {"objective": "postgres grant race"}
        self.grant = self.permissions.request_grant(
            owner_id=self.owner_id,
            principal_id=self.owner_id,
            session_id="pg-session",
            run_id=self.run_id,
            step_id="step-a",
            attempt=1,
            executor_id="research_os.agent_task_queue",
            operation="agent_task.submit",
            risk_class="side_effect",
            request_payload=self.request_payload,
        )
        self.permissions.decide_grant(
            owner_id=self.owner_id, grant_id=self.grant["grant_id"],
            approver_id=self.owner_id, approved=True,
        )

    def tearDown(self):
        self.store.close()

    def test_postgres_revoke_racing_consumption_has_one_authority_winner(self):
        barrier = threading.Barrier(2)

        def consume():
            connection = CloudLocalStore(database_url=self.database_url)
            try:
                permissions = OrchestrationPermissionStore(connection)
                barrier.wait(timeout=10)
                try:
                    permissions.consume_grant(
                        claim=self.claim,
                        grant_id=self.grant["grant_id"],
                        principal_id=self.owner_id,
                        session_id="pg-session",
                        step_id="step-a",
                        attempt=1,
                        executor_id="research_os.agent_task_queue",
                        operation="agent_task.submit",
                        request_payload=self.request_payload,
                        dispatch_idempotency_key="ros-dispatch-v1-postgres-revoke-race",
                    )
                    return "consumed"
                except PermissionError:
                    return "rejected"
            finally:
                connection.close()

        def revoke():
            connection = CloudLocalStore(database_url=self.database_url)
            try:
                permissions = OrchestrationPermissionStore(connection)
                barrier.wait(timeout=10)
                return "revoked" if permissions.revoke_grant(
                    owner_id=self.owner_id, grant_id=self.grant["grant_id"],
                    actor_id=self.owner_id, reason="postgres race",
                ) else "rejected"
            finally:
                connection.close()

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda fn: fn(), (consume, revoke)))
        self.assertEqual(1, outcomes.count("consumed") + outcomes.count("revoked"))
        self.assertFalse("consumed" in outcomes and "revoked" in outcomes)
        self.assertEqual(1, outcomes.count("rejected"))

    def test_postgres_concurrent_consumption_has_exactly_one_winner(self):
        barrier = threading.Barrier(2)

        def consume():
            connection = CloudLocalStore(database_url=self.database_url)
            try:
                permissions = OrchestrationPermissionStore(connection)
                barrier.wait(timeout=10)
                try:
                    result = permissions.consume_grant(
                        claim=self.claim,
                        grant_id=self.grant["grant_id"],
                        principal_id=self.owner_id,
                        session_id="pg-session",
                        step_id="step-a",
                        attempt=1,
                        executor_id="research_os.agent_task_queue",
                        operation="agent_task.submit",
                        request_payload=self.request_payload,
                        dispatch_idempotency_key="ros-dispatch-v1-postgres-race",
                    )
                    return "consumed" if result and result["state"] == "consumed" else "unexpected"
                except PermissionError:
                    return "rejected"
            finally:
                connection.close()

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda _: consume(), range(2)))
        self.assertEqual(["consumed", "rejected"], sorted(outcomes))


if __name__ == "__main__":
    unittest.main()

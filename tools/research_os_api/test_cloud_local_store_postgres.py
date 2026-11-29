from __future__ import annotations

import json
import os
import threading
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

try:
    from .cloud_local_http import CloudLocalHTTP
    from .cloud_local_store import CloudLocalStore
    from . import cloud_local_store as cloud_local_store_module
except ImportError:  # pragma: no cover
    from cloud_local_http import CloudLocalHTTP
    from cloud_local_store import CloudLocalStore
    import cloud_local_store as cloud_local_store_module


def job(owner_id: str, job_id: str, idempotency_key: str) -> dict:
    return {
        "contract_version": "1.0",
        "request_id": "postgres-integration",
        "correlation_id": "postgres-integration",
        "created_at": "2026-11-29T00:00:00Z",
        "actor": {"principal_type": "user", "principal_id": owner_id},
        "owner_id": owner_id,
        "job_id": job_id,
        "execution_mode": "LOCAL",
        "status": "WAITING_FOR_LOCAL_AGENT",
        "task_type": "repo.audit",
        "required_capabilities": ["filesystem.read"],
        "data_classification": "LOCAL_ONLY",
        "idempotency_key": idempotency_key,
        "input_refs": [],
        "output_refs": [],
        "policy_decision_id": "cloud-local.local-only.v1",
        "attempt": 0,
    }


@unittest.skipUnless(
    os.getenv("RESEARCH_OS_POSTGRES_INTEGRATION") == "1"
    and os.getenv("RESEARCH_OS_DATABASE_URL", "").startswith(("postgres://", "postgresql://")),
    "requires the disposable PostgreSQL integration service",
)
class CloudLocalStorePostgresIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.store = CloudLocalStore()
        cls.owner = "pg-test-" + uuid.uuid4().hex

    @classmethod
    def tearDownClass(cls):
        cls.store.close()

    def test_postgres_schema_migration_readiness_and_owner_scoped_job_crud(self):
        self.assertEqual("postgres", self.store.backend)
        self.assertEqual(1, self.store.schema_version())
        self.assertTrue(self.store.check_ready())

        payload = job(self.owner, "job-1", "idem-1")
        saved, replay = self.store.create_job(payload)
        self.assertFalse(replay)
        self.assertEqual("job-1", saved["job_id"])
        self.assertEqual("job-1", self.store.get_job(self.owner, "job-1")["job_id"])
        self.assertIsNone(self.store.get_job(self.owner + "-other", "job-1"))

        replayed, was_replay = self.store.create_job(job(self.owner, "job-duplicate", "idem-1"))
        self.assertTrue(was_replay)
        self.assertEqual("job-1", replayed["job_id"])
        self.assertEqual(1, len(self.store.list_jobs(self.owner)))

    def test_postgres_concurrent_agent_claims_are_fenced_and_expired_recovery_is_atomic(self):
        owner = "pg-claim-" + uuid.uuid4().hex
        job_id = "job-" + uuid.uuid4().hex
        payload = job(owner, job_id, "idem-" + uuid.uuid4().hex)
        self.store.create_job(payload)

        capabilities = [{"name": "filesystem.read", "version": "1"}]
        agents = []
        for index in range(2):
            grant = self.store.create_enrollment_grant(owner)
            agent, _token = self.store.enroll_agent(
                grant,
                owner_id=owner,
                device_id=f"pg-agent-{uuid.uuid4().hex}",
                protocol_versions=["1.0"],
                capabilities=capabilities,
                os_name="linux",
                os_version="ci",
                agent_version="1.0.0",
            )
            agents.append(agent)

        barrier = threading.Barrier(2)

        def claim(agent):
            barrier.wait(timeout=5)
            return self.store.claim_local_job(owner, agent["agent_id"], lease_seconds=60)

        with ThreadPoolExecutor(max_workers=2) as pool:
            claims = list(pool.map(claim, agents))

        winners = [claim for claim in claims if claim is not None]
        self.assertEqual(1, len(winners), "PostgreSQL SKIP LOCKED must assign a job to one Agent only")
        assigned = winners[0]
        winner_id = str(assigned["assigned_worker_id"])
        loser_id = next(agent["agent_id"] for agent in agents if agent["agent_id"] != winner_id)
        lease_token = str(assigned["lease_token"])
        self.assertTrue(lease_token)

        self.assertIsNone(
            self.store.transition_job(
                owner, loser_id, job_id, lease_token, "RUNNING"
            ),
            "a different Agent cannot use the winner's lease",
        )
        running = self.store.transition_job(
            owner, winner_id, job_id, lease_token, "RUNNING"
        )
        self.assertEqual("RUNNING", running["status"])

        # Expire the persisted lease directly so the integration test stays fast and deterministic.
        with self.store._transaction() as db:
            self.store._execute(
                db,
                "UPDATE cloud_local_jobs SET lease_expires_at=? WHERE owner_id=? AND job_id=?",
                ("2000-01-01T00:00:00Z", owner, job_id),
            )
        preview = self.store.preview_expired_lease_recovery(owner, job_id)
        self.assertTrue(preview["eligible"])
        recovered = self.store.recover_expired_lease(
            owner, job_id, preview["lease_fingerprint"]
        )
        self.assertEqual("FAILED", recovered["status"])
        self.assertIsNone(recovered["lease_id"])
        self.assertEqual("MANUAL_REVIEW_REQUIRED", recovered["recovery_state"])
        self.assertIn("automatic retry was withheld", recovered["failure_reason"])
        self.assertIsNone(
            self.store.recover_expired_lease(
                owner, job_id, preview["lease_fingerprint"]
            ),
            "the same expired lease cannot be recovered twice",
        )

        with self.store._reader() as db:
            audits = self.store._execute(
                db,
                "SELECT payload FROM cloud_local_recovery_audit WHERE owner_id=? AND job_id=?",
                (owner, job_id),
            ).fetchall()
        self.assertEqual(1, len(audits))
        audit = json.loads(audits[0]["payload"])
        self.assertEqual("MANUAL_REVIEW_REQUIRED", audit["decision"])
        self.assertFalse(audit["automatic_retry"])

    def test_postgres_http_dispatch_runs_owner_scoped_agent_recovery(self):
        owner = "pg-http-" + uuid.uuid4().hex
        user_headers = {"X-Test-User": owner}
        api = CloudLocalHTTP(
            store=self.store,
            session_resolver=lambda headers: (
                {"user_id": str(headers.get("X-Test-User"))}
                if headers.get("X-Test-User") else {}
            ),
        )
        status, created = api.dispatch(
            "POST", "/api/v1/jobs", user_headers,
            {
                "execution_mode": "LOCAL",
                "data_classification": "LOCAL_ONLY",
                "task_type": "analysis",
                "source_sha": "a" * 40,
                "required_capabilities": ["filesystem.read"],
                "idempotency_key": "http-" + uuid.uuid4().hex,
            },
        )
        self.assertEqual(201, status, created)
        job_id = created["job"]["job_id"]

        status, grant = api.dispatch(
            "POST", "/api/v1/agents/enrollment-grants", user_headers, {}
        )
        self.assertEqual(201, status, grant)
        status, enrolled = api.dispatch(
            "POST", "/api/v1/agents/enroll", {},
            {
                "enrollment_token": grant["enrollment_token"],
                "device_id": "pg-http-agent-" + uuid.uuid4().hex,
                "protocol_versions": ["1.0"],
                "capabilities": [{"name": "filesystem.read", "version": "1"}],
                "os_name": "linux",
                "os_version": "ci",
                "agent_version": "1.0.0",
            },
        )
        self.assertEqual(201, status, enrolled)
        agent_headers = {"Authorization": "Bearer " + enrolled["agent_token"]}
        status, claimed = api.dispatch(
            "POST", "/api/v1/agents/claim", agent_headers, {}
        )
        self.assertEqual(200, status, claimed)
        lease_token = claimed["job"]["lease_token"]
        status, running = api.dispatch(
            "POST", f"/api/v1/jobs/{job_id}/transition", agent_headers,
            {"lease_token": lease_token, "status": "RUNNING", "stage_id": "pg-http"},
        )
        self.assertEqual(200, status, running)

        with self.store._transaction() as db:
            self.store._execute(
                db,
                "UPDATE cloud_local_jobs SET lease_expires_at=? WHERE owner_id=? AND job_id=?",
                ("2000-01-01T00:00:00Z", owner, job_id),
            )
        status, preview = api.dispatch(
            "GET", f"/api/v1/jobs/{job_id}/lease/recover/preview", user_headers
        )
        self.assertEqual(200, status, preview)
        self.assertTrue(preview["preview"]["eligible"])
        status, recovered = api.dispatch(
            "POST", f"/api/v1/jobs/{job_id}/lease/recover", user_headers,
            {"confirm": True, "lease_fingerprint": preview["preview"]["lease_fingerprint"]},
        )
        self.assertEqual(200, status, recovered)
        self.assertTrue(recovered["recovery_audit_appended"])
        self.assertFalse(recovered["automatic_retry"])

        status, visible = api.dispatch("GET", f"/api/v1/jobs/{job_id}", user_headers)
        self.assertEqual(200, status, visible)
        self.assertEqual("FAILED", visible["job"]["status"])
        self.assertEqual(404, api.dispatch(
            "GET", f"/api/v1/jobs/{job_id}", {"X-Test-User": owner + "-other"}
        )[0])
        self.assertEqual(401, api.dispatch("GET", f"/api/v1/jobs/{job_id}", {})[0])


    def test_postgres_retry_wait_backoff_and_terminal_dead_letter(self):
        owner = "pg-retry-" + uuid.uuid4().hex
        job_id = "job-" + uuid.uuid4().hex
        payload = job(owner, job_id, "idem-" + uuid.uuid4().hex)
        payload["max_attempts"] = 2
        self.store.create_job(payload)

        grant = self.store.create_enrollment_grant(owner)
        agent, _token = self.store.enroll_agent(
            grant,
            owner_id=owner,
            device_id="pg-retry-agent-" + uuid.uuid4().hex,
            protocol_versions=["1.0"],
            capabilities=[{"name": "filesystem.read", "version": "1"}],
            os_name="linux",
            os_version="ci",
            agent_version="1.0.0",
        )

        first = self.store.claim_local_job(owner, agent["agent_id"], lease_seconds=120)
        self.assertEqual(1, first["attempt"])
        running = self.store.transition_job(
            owner, agent["agent_id"], job_id, first["lease_token"], "RUNNING"
        )
        self.assertEqual("RUNNING", running["status"])
        retry = self.store.transition_job(
            owner, agent["agent_id"], job_id, first["lease_token"], "FAILED",
            retryable=True, failure_code="agent_io_transient",
        )
        self.assertEqual("RETRY_WAIT", retry["status"])
        self.assertTrue(retry["retry_after"])
        self.assertIsNone(retry["dead_lettered_at"])
        self.assertIsNone(self.store.claim_local_job(owner, agent["agent_id"], lease_seconds=120))

        future = datetime.now(timezone.utc) + timedelta(seconds=30)
        with patch.object(cloud_local_store_module, "_now", return_value=future):
            second = self.store.claim_local_job(owner, agent["agent_id"], lease_seconds=120)
        self.assertEqual(2, second["attempt"])
        running_again = self.store.transition_job(
            owner, agent["agent_id"], job_id, second["lease_token"], "RUNNING"
        )
        self.assertEqual("RUNNING", running_again["status"])
        dead_letter = self.store.transition_job(
            owner, agent["agent_id"], job_id, second["lease_token"], "FAILED",
            retryable=True, failure_code="agent_io_transient",
        )
        self.assertEqual("FAILED", dead_letter["status"])
        self.assertTrue(dead_letter["dead_lettered_at"])
        self.assertIsNone(dead_letter["retry_after"])
        self.assertIsNone(self.store.claim_local_job(owner, agent["agent_id"], lease_seconds=120))

    def test_postgres_transaction_rolls_back_on_exception(self):
        marker = "rollback-" + uuid.uuid4().hex
        with self.assertRaisesRegex(RuntimeError, "intentional integration rollback"):
            with self.store._transaction() as db:
                self.store._execute(
                    db,
                    "INSERT INTO research_os_schema_migrations(component,version,applied_at) VALUES(?,?,?)",
                    (marker, 99, "2026-11-29T00:00:00Z"),
                )
                raise RuntimeError("intentional integration rollback")
        with self.store._reader() as db:
            row = self.store._execute(
                db,
                "SELECT component FROM research_os_schema_migrations WHERE component=?",
                (marker,),
            ).fetchone()
        self.assertIsNone(row)


if __name__ == "__main__":
    unittest.main()

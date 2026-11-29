from __future__ import annotations

import os
import unittest
import uuid

try:
    from .cloud_local_store import CloudLocalStore
except ImportError:  # pragma: no cover
    from cloud_local_store import CloudLocalStore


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

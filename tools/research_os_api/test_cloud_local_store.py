from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

try:
    from .cloud_local_store import CloudLocalStore
    from . import cloud_local_store as cloud_local_store_module
except ImportError:  # pragma: no cover - direct unittest discovery
    from cloud_local_store import CloudLocalStore
    import cloud_local_store as cloud_local_store_module


def sample_job(owner="user-a", job_id="job-1", key="idempotency-key-0001"):
    return {
        "contract_version": "1.0", "request_id": "req-1", "correlation_id": "corr-1",
        "created_at": "2026-11-03T00:00:00Z",
        "actor": {"principal_type": "user", "principal_id": owner},
        "owner_id": owner, "job_id": job_id, "execution_mode": "LOCAL",
        "status": "WAITING_FOR_LOCAL_AGENT", "task_type": "repo.audit",
        "required_capabilities": ["filesystem.read"], "data_classification": "LOCAL_ONLY",
        "idempotency_key": key, "input_refs": [], "output_refs": [],
        "policy_decision_id": "cloud-local.local-only.v1", "attempt": 0,
    }


class CloudLocalStoreTests(unittest.TestCase):
    def setUp(self):
        import os
        from unittest.mock import patch

        self.temp = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {
            "RESEARCH_OS_RUNTIME_MODE": "local",
            "RESEARCH_OS_DATABASE_URL": "",
            "RENDER": "",
        }, clear=False)
        self.env.start()
        self.store = CloudLocalStore(sqlite_path=Path(self.temp.name) / "runtime.sqlite3")

    def tearDown(self):
        self.store.close()
        self.env.stop()
        self.temp.cleanup()

    def enroll(self):
        grant = self.store.create_enrollment_grant("user-a")
        return self.store.enroll_agent(
            grant, owner_id="user-a", device_id="device-1", protocol_versions=["1.0"],
            capabilities=[{"name": "filesystem.read", "version": "1"}],
            os_name="Windows", os_version="11", agent_version="1.0.0",
        )

    def test_cloud_mode_fails_closed_without_postgresql(self):
        import os
        from unittest.mock import patch

        with patch.dict(os.environ, {"RESEARCH_OS_RUNTIME_MODE": "cloud", "RESEARCH_OS_DATABASE_URL": "", "RENDER": ""}, clear=False):
            with self.assertRaisesRegex(RuntimeError, "must point to PostgreSQL"):
                CloudLocalStore(sqlite_path=Path(self.temp.name) / "cloud.sqlite3")

    def test_local_mode_keeps_sqlite_available_without_postgresql(self):
        import os
        from unittest.mock import patch

        with patch.dict(os.environ, {"RESEARCH_OS_RUNTIME_MODE": "local", "RESEARCH_OS_DATABASE_URL": "", "RENDER": ""}, clear=False):
            local = CloudLocalStore(sqlite_path=Path(self.temp.name) / "local.sqlite3")
            self.assertEqual("sqlite", local.backend)
            self.assertTrue(local.check_ready())
            local.close()

    def test_sqlite_schema_is_versioned_and_readiness_is_available(self):
        self.assertEqual(self.store.schema_version(), 1)
        self.assertTrue(self.store.check_ready())
        self.store.close()

    def test_job_idempotency_and_owner_scope(self):
        first, replay = self.store.create_job(sample_job())
        second, replayed = self.store.create_job(sample_job(job_id="job-duplicate"))
        self.assertFalse(replay)
        self.assertTrue(replayed)
        self.assertEqual(first["job_id"], second["job_id"])
        self.assertIsNone(self.store.get_job("user-b", first["job_id"]))
        self.assertEqual(1, len(self.store.list_jobs("user-a")))

    def test_enrollment_grant_is_single_use_and_token_is_not_in_contract(self):
        grant = self.store.create_enrollment_grant("user-a")
        agent, token = self.store.enroll_agent(
            grant, owner_id="user-a", device_id="device-1", protocol_versions=["1.0"],
            capabilities=[], os_name="Windows", agent_version="1.0.0",
        )
        self.assertNotIn("token", agent)
        self.assertIsNotNone(self.store.authenticate_agent(token))
        with self.assertRaisesRegex(ValueError, "enrollment_grant_invalid_or_expired"):
            self.store.enroll_agent(
                grant, owner_id="user-a", device_id="device-2", protocol_versions=["1.0"],
                capabilities=[], os_name="Windows", agent_version="1.0.0",
            )

    def test_grant_cannot_cross_owner_boundary(self):
        grant = self.store.create_enrollment_grant("user-a")
        with self.assertRaisesRegex(ValueError, "enrollment_grant_invalid_or_expired"):
            self.store.enroll_agent(
                grant, owner_id="user-b", device_id="device-2", protocol_versions=["1.0"],
                capabilities=[], os_name="Windows", agent_version="1.0.0",
            )

    def test_local_agent_claims_only_matching_local_jobs(self):
        agent, _ = self.enroll()
        self.store.create_job(sample_job())
        claimed = self.store.claim_local_job("user-a", agent["agent_id"])
        self.assertEqual("ASSIGNED", claimed["status"])
        self.assertEqual(agent["agent_id"], claimed["assigned_worker_id"])
        self.assertTrue(claimed["lease_token"])
        self.assertIsNone(self.store.claim_local_job("user-a", agent["agent_id"]))

    def test_lease_is_fenced_by_agent_and_token(self):
        agent, _ = self.enroll()
        self.store.create_job(sample_job())
        claimed = self.store.claim_local_job("user-a", agent["agent_id"])
        self.assertIsNone(self.store.renew_lease("user-a", "other-agent", claimed["job_id"], claimed["lease_token"]))
        renewed = self.store.renew_lease("user-a", agent["agent_id"], claimed["job_id"], claimed["lease_token"])
        self.assertIsNotNone(renewed)
        self.assertEqual(claimed["lease_token"], renewed["lease_id"])

    def test_revoked_agent_cannot_authenticate_or_claim(self):
        agent, token = self.enroll()
        self.assertTrue(self.store.revoke_agent("user-a", agent["agent_id"]))
        self.assertIsNone(self.store.authenticate_agent(token))
        with self.assertRaisesRegex(ValueError, "agent_not_active"):
            self.store.claim_local_job("user-a", agent["agent_id"])

    def test_checkpoints_are_lease_fenced_append_only_and_owner_scoped(self):
        agent, _ = self.enroll()
        source_job = sample_job()
        source_job["source_sha"] = "b" * 40
        self.store.create_job(source_job)
        claimed = self.store.claim_local_job("user-a", agent["agent_id"])
        running = self.store.transition_job("user-a", agent["agent_id"], claimed["job_id"], claimed["lease_token"], "RUNNING")
        self.assertEqual("RUNNING", running["status"])
        checkpoint = {
            "contract_version": "1.0", "checkpoint_id": "cp-1", "job_id": "job-1",
            "owner_id": "user-a", "stage_id": "stage-1", "source_sha": "b" * 40,
            "workflow_state": "PAUSED", "next_action": "resume after review",
            "evidence_refs": [], "created_at": "2026-11-03T00:00:00Z", "created_by": agent["agent_id"],
        }
        saved = self.store.create_checkpoint("user-a", agent["agent_id"], "job-1", claimed["lease_token"], checkpoint)
        self.assertEqual("cp-1", saved["checkpoint_id"])
        self.assertEqual("CHECKPOINTING", self.store.get_job("user-a", "job-1")["status"])
        self.assertEqual([checkpoint], self.store.list_checkpoints("user-a", "job-1"))
        self.assertEqual("READY", self.store.resume_checkpoint("user-a", "job-1", "cp-1")["status"])
        self.assertIsNone(self.store.resume_checkpoint("user-b", "job-1", "cp-1"))
        with self.assertRaises(Exception):
            self.store.create_checkpoint("user-a", agent["agent_id"], "job-1", claimed["lease_token"], checkpoint)

    def test_deferred_checkpoint_never_promotes_to_ready_on_resume(self):
        agent, _ = self.enroll()
        source_job = sample_job()
        source_job["source_sha"] = "c" * 40
        self.store.create_job(source_job)
        claimed = self.store.claim_local_job("user-a", agent["agent_id"])
        self.store.transition_job("user-a", agent["agent_id"], "job-1", claimed["lease_token"], "RUNNING")
        checkpoint = {
            "contract_version": "1.0", "checkpoint_id": "cp-deferred", "job_id": "job-1",
            "owner_id": "user-a", "stage_id": "stage-1", "source_sha": "c" * 40,
            "workflow_state": "DEFERRED", "next_action": "wait for approval",
            "evidence_refs": [], "created_at": "2026-11-03T00:00:00Z", "created_by": agent["agent_id"],
        }
        self.store.create_checkpoint("user-a", agent["agent_id"], "job-1", claimed["lease_token"], checkpoint)
        result = self.store.resume_checkpoint("user-a", "job-1", "cp-deferred")
        self.assertEqual("HOLD", result["status"])
        self.assertIn("checkpoint_not_resumable", result["failures"])

    def test_evidence_is_append_only_and_owner_scoped(self):
        evidence = {
            "contract_version": "1.0", "evidence_id": "ev-1", "job_id": "job-1",
            "owner_id": "user-a", "stage_id": "stage-1", "actor_id": "agent-1",
            "event_type": "job.started", "occurred_at": "2026-11-03T00:00:00Z",
            "result": "INFO", "source_sha": "a" * 40,
            "policy_decision_id": "cloud-local.local-only.v1", "correlation_id": "corr-1",
        }
        self.store.append_evidence("user-a", evidence)
        self.assertEqual([evidence], self.store.list_evidence("user-a", "job-1"))
        self.assertEqual([], self.store.list_evidence("user-b", "job-1"))
        with self.assertRaises(Exception):
            self.store.append_evidence("user-a", evidence)

    def test_recovery_registry_is_atomic_under_concurrent_retries(self):
        from concurrent.futures import ThreadPoolExecutor

        key = "f" * 64

        def recover(index):
            payload = {
                "contract_version": "1.0",
                "evidence_id": f"ev-rec-concurrent-{index}",
                "job_id": "job-concurrent",
                "owner_id": "user-a",
                "occurred_at": "2026-11-03T00:00:00Z",
                "evidence_class": "RECOVERED",
                "recovery_key": key,
            }
            return self.store.append_recovered_evidence("user-a", payload)

        with ThreadPoolExecutor(max_workers=12) as pool:
            results = list(pool.map(recover, range(12)))

        evidence_ids = {item[0]["evidence_id"] for item in results}
        created_count = sum(1 for _, created in results if created)
        self.assertEqual(1, len(evidence_ids))
        self.assertEqual(1, created_count)
        self.assertEqual(1, len(self.store.list_evidence("user-a", "job-concurrent")))


    def test_agent_token_expiry_and_rotation(self):
        from datetime import datetime, timedelta, timezone
        from unittest.mock import patch

        base = datetime(2026, 11, 29, 8, 0, 0, tzinfo=timezone.utc)
        with patch.object(cloud_local_store_module, "_now", return_value=base):
            agent, token = self.enroll()
            self.assertEqual("2026-11-29T09:00:00Z", agent["token_expires_at"])
            self.assertEqual(1, agent["token_generation"])
            self.assertIsNone(agent["token_rotated_at"])
            self.assertNotIn("token", agent)
            self.assertIsNotNone(self.store.authenticate_agent(token))
            rotated = self.store.rotate_agent_token("user-a", agent["agent_id"])
            self.assertIsNotNone(rotated)
            rotated_agent, rotated_token = rotated
            self.assertEqual(2, rotated_agent["token_generation"])
            self.assertEqual("2026-11-29T08:00:00Z", rotated_agent["token_rotated_at"])
            self.assertEqual("2026-11-29T09:00:00Z", rotated_agent["token_expires_at"])
            self.assertNotEqual(token, rotated_token)
            self.assertIsNone(self.store.authenticate_agent(token))
            self.assertIsNotNone(self.store.authenticate_agent(rotated_token))
        with patch.object(cloud_local_store_module, "_now", return_value=base + timedelta(seconds=3601)):
            self.assertIsNone(self.store.authenticate_agent(rotated_token))
            recovered = self.store.rotate_agent_token("user-a", agent["agent_id"])
            self.assertIsNotNone(recovered)
            recovered_agent, recovered_token = recovered
            self.assertEqual(3, recovered_agent["token_generation"])
            self.assertEqual("2026-11-29T10:00:01Z", recovered_agent["token_expires_at"])
            self.assertIsNotNone(self.store.authenticate_agent(recovered_token))

    def test_revoked_or_foreign_agent_cannot_rotate_token(self):
        agent, token = self.enroll()
        self.assertIsNone(self.store.rotate_agent_token("user-b", agent["agent_id"]))
        self.assertTrue(self.store.revoke_agent("user-a", agent["agent_id"]))
        self.assertIsNone(self.store.rotate_agent_token("user-a", agent["agent_id"]))
        self.assertIsNone(self.store.authenticate_agent(token))

    def test_stale_heartbeat_marks_agent_offline_and_heartbeat_recovers(self):
        from datetime import datetime, timedelta, timezone
        from unittest.mock import patch

        base = datetime(2026, 11, 29, 8, 0, 0, tzinfo=timezone.utc)
        with patch.object(cloud_local_store_module, "_now", return_value=base):
            agent, token = self.enroll()
            self.store.create_job(sample_job())
            self.assertEqual("ACTIVE", self.store.authenticate_agent(token)["agent"]["lifecycle_state"])
        with patch.object(cloud_local_store_module, "_now", return_value=base + timedelta(seconds=91)):
            identity = self.store.authenticate_agent(token)
            self.assertIsNotNone(identity)
            self.assertEqual("OFFLINE", identity["agent"]["lifecycle_state"])
            self.assertEqual("OFFLINE", self.store.list_agents("user-a")[0]["lifecycle_state"])
            with self.assertRaisesRegex(ValueError, "agent_offline"):
                self.store.claim_local_job("user-a", agent["agent_id"])
            heartbeat = self.store.heartbeat_agent("user-a", agent["agent_id"])
            self.assertEqual("ACTIVE", heartbeat["lifecycle_state"])
            self.assertEqual("2026-11-29T08:01:31Z", heartbeat["last_heartbeat_at"])
            claimed = self.store.claim_local_job("user-a", agent["agent_id"])
            self.assertEqual("ASSIGNED", claimed["status"])

    def test_agent_protocol_and_version_compatibility_are_enforced(self):
        from datetime import datetime, timedelta, timezone
        from unittest.mock import patch

        base = datetime(2026, 11, 29, 8, 0, 0, tzinfo=timezone.utc)
        with patch.object(cloud_local_store_module, "_now", return_value=base):
            grant = self.store.create_enrollment_grant("user-a")
            with self.assertRaisesRegex(ValueError, "unsupported_protocol_version"):
                self.store.enroll_agent(
                    grant, owner_id="user-a", device_id="device-1", protocol_versions=["2.0"],
                    capabilities=[], os_name="Windows", agent_version="1.0.0",
                )
            # Failed compatibility checks must not consume the single-use grant.
            agent, token = self.store.enroll_agent(
                grant, owner_id="user-a", device_id="device-1", protocol_versions=["1.0"],
                capabilities=[], os_name="Windows", agent_version="1.0.0",
            )
            self.assertEqual("1.0", agent["negotiated_protocol_version"])

            strict = CloudLocalStore(
                sqlite_path=Path(self.temp.name) / "compat.sqlite3",
                supported_protocol_versions=["1.0", "1.1"],
                min_agent_version="1.2.0",
            )
            try:
                compat_grant = strict.create_enrollment_grant("user-a")
                with self.assertRaisesRegex(ValueError, "agent_version_unsupported"):
                    strict.enroll_agent(
                        compat_grant, owner_id="user-a", device_id="device-1", protocol_versions=["1.0"],
                        capabilities=[], os_name="Windows", agent_version="1.1.9",
                    )
                compat_agent, _ = strict.enroll_agent(
                    compat_grant, owner_id="user-a", device_id="device-1", protocol_versions=["1.0", "1.1"],
                    capabilities=[], os_name="Windows", agent_version="1.2.0",
                )
                self.assertEqual("1.1", compat_agent["negotiated_protocol_version"])
                with self.assertRaisesRegex(ValueError, "unsupported_protocol_version"):
                    strict.enroll_agent(
                        strict.create_enrollment_grant("user-a"), owner_id="user-a", device_id="device-2",
                        protocol_versions=["2.0"], capabilities=[], os_name="Windows", agent_version="1.2.0",
                    )
                with self.assertRaisesRegex(ValueError, "agent_version_invalid"):
                    strict.enroll_agent(
                        strict.create_enrollment_grant("user-a"), owner_id="user-a", device_id="device-3",
                        protocol_versions=["1.0"], capabilities=[], os_name="Windows", agent_version="not-a-version",
                    )
            finally:
                strict.close()

        upgraded = CloudLocalStore(
            sqlite_path=Path(self.temp.name) / "runtime.sqlite3", min_agent_version="2.0.0"
        )
        try:
            with patch.object(cloud_local_store_module, "_now", return_value=base + timedelta(seconds=1)):
                identity = upgraded.authenticate_agent(token)
                self.assertIsNotNone(identity)
                self.assertEqual("DEGRADED", identity["agent"]["lifecycle_state"])
                with self.assertRaisesRegex(ValueError, "agent_version_unsupported"):
                    upgraded.heartbeat_agent("user-a", agent["agent_id"])
                with self.assertRaisesRegex(ValueError, "agent_version_unsupported"):
                    upgraded.claim_local_job("user-a", agent["agent_id"])
        finally:
            upgraded.close()

    def test_recovery_audit_is_append_only_and_owner_scoped(self):
        record = {
            "owner_id": "user-a",
            "job_id": "job-audit",
            "actor_id": "user-a",
            "requested_event_type": "artifact.committed",
            "selected_route": "CHECKPOINT_FALLBACK",
            "decision_status": "RECOVERY_AVAILABLE",
            "source_refs": ["cp-verified"],
            "reason": "primary evidence missing",
        }
        saved = self.store.append_recovery_audit("user-a", record)
        self.assertTrue(saved["audit_id"])
        self.assertEqual([saved], self.store.list_recovery_audit("user-a", "job-audit"))
        self.assertEqual([], self.store.list_recovery_audit("user-b", "job-audit"))
        with self.assertRaises(Exception):
            self.store.append_recovery_audit("user-a", dict(record, audit_id=saved["audit_id"]))
        with self.assertRaisesRegex(ValueError, "recovery_audit_scope_mismatch"):
            self.store.append_recovery_audit("user-b", record)



if __name__ == "__main__":
    unittest.main()

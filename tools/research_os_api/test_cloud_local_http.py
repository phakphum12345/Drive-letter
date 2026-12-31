from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

try:
    from .cloud_local_http import CloudLocalHTTP
    from .cloud_local_store import CloudLocalStore
    from . import cloud_local_store as cloud_local_store_module
except ImportError:  # pragma: no cover - direct unittest discovery
    from cloud_local_http import CloudLocalHTTP
    from cloud_local_store import CloudLocalStore
    import cloud_local_store as cloud_local_store_module


class CloudLocalHTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = CloudLocalStore(sqlite_path=Path(self.temp.name) / "runtime.sqlite3")

        def resolve(headers):
            user_id = headers.get("X-Test-User")
            if not user_id:
                raise ValueError("missing session")
            return {"user_id": user_id, "email": user_id + "@example.test", "role": "OWNER"}

        self.api = CloudLocalHTTP(self.store, resolve)
        self.user_headers = {"X-Test-User": "user-a"}

    def tearDown(self):
        self.temp.cleanup()

    def request(self, method, path, headers=None, body=None):
        return self.api.dispatch(method, path, headers or {}, body or {})

    def create_local_job(self, **overrides):
        body = {
            "execution_mode": "LOCAL",
            "data_classification": "LOCAL_ONLY",
            "task_type": "repo.audit",
            "required_capabilities": ["repository.inspect"],
            "idempotency_key": "idempotency-key-00000001",
            "source_sha": "a" * 40,
            "owner_id": "attacker-controlled",
        }
        body.update(overrides)
        status, result = self.request("POST", "/api/v1/jobs", self.user_headers, body)
        self.assertEqual(201, status, result)
        return result["job"]

    def enroll_agent(self, capabilities=None, device_id="device-1"):
        status, grant = self.request(
            "POST", "/api/v1/agents/enrollment-grants", self.user_headers, {"ttl_seconds": 600}
        )
        self.assertEqual(201, status, grant)
        status, enrolled = self.request(
            "POST", "/api/v1/agents/enroll", {},
            {
                "enrollment_token": grant["enrollment_token"],
                "device_id": device_id,
                "protocol_versions": ["1.0"],
                "capabilities": capabilities if capabilities is not None else [{"name": "repository.inspect", "version": "1"}],
                "os_name": "Windows",
                "os_version": "11",
                "agent_version": "1.0.0",
            },
        )
        self.assertEqual(201, status, enrolled)
        return enrolled["agent"], {"Authorization": "Bearer " + enrolled["agent_token"]}

    def test_job_owner_and_actor_are_derived_from_session(self):
        job = self.create_local_job()
        self.assertEqual("user-a", job["owner_id"])
        self.assertEqual("user-a", job["actor"]["principal_id"])
        status, result = self.request("GET", "/api/v1/jobs/" + job["job_id"], self.user_headers)
        self.assertEqual(200, status)
        self.assertEqual(job["job_id"], result["job"]["job_id"])
        status, _ = self.request("GET", "/api/v1/jobs/" + job["job_id"], {"X-Test-User": "user-b"})
        self.assertEqual(404, status)
        status, _ = self.request("GET", f"/api/v1/jobs/{job['job_id']}/evidence", {"X-Test-User": "user-b"})
        self.assertEqual(404, status)
        status, _ = self.request("GET", f"/api/v1/jobs/{job['job_id']}/checkpoints", {"X-Test-User": "user-b"})
        self.assertEqual(404, status)

    def test_jobs_agents_and_evidence_reads_are_authenticated_and_owner_scoped(self):
        first = self.create_local_job(idempotency_key="list-owner-a-00000001")
        second_headers = {"X-Test-User": "user-b"}
        second_body = {
            "execution_mode": "LOCAL", "data_classification": "LOCAL_ONLY",
            "task_type": "repo.audit", "required_capabilities": ["repository.inspect"],
            "idempotency_key": "list-owner-b-00000001", "source_sha": "b" * 40,
        }
        status, second = self.request("POST", "/api/v1/jobs", second_headers, second_body)
        self.assertEqual(201, status, second)

        status, listed = self.request("GET", "/api/v1/jobs?limit=20", self.user_headers)
        self.assertEqual(200, status, listed)
        self.assertEqual([first["job_id"]], [job["job_id"] for job in listed["jobs"]])
        status, foreign = self.request("GET", "/api/v1/jobs", second_headers)
        self.assertEqual(200, status, foreign)
        self.assertEqual([second["job"]["job_id"]], [job["job_id"] for job in foreign["jobs"]])

        status, agents = self.request("GET", "/api/v1/agents", self.user_headers)
        self.assertEqual(200, status, agents)
        self.assertEqual([], agents["agents"])

        status, evidence = self.request(
            "GET", f"/api/v1/jobs/{first['job_id']}/evidence", self.user_headers
        )
        self.assertEqual(200, status, evidence)
        self.assertEqual([], evidence["evidence"])
        status, hidden = self.request(
            "GET", f"/api/v1/jobs/{first['job_id']}/evidence", second_headers
        )
        self.assertEqual(404, status)
        self.assertEqual("job_not_found", hidden["error"])

        for path in ("/api/v1/jobs", "/api/v1/agents",
                     f"/api/v1/jobs/{first['job_id']}/evidence"):
            status, denied = self.request("GET", path, {})
            self.assertEqual(401, status, (path, denied))


    def test_jobs_list_supports_bounded_pagination_and_status_filter(self):
        created = [
            self.create_local_job(idempotency_key=f"jobs-page-{index:08d}")
            for index in range(3)
        ]
        status, first_page = self.request(
            "GET", "/api/v1/jobs?limit=2&offset=0", self.user_headers
        )
        self.assertEqual(200, status, first_page)
        self.assertEqual(2, first_page["count"])
        self.assertEqual(2, first_page["limit"])
        self.assertEqual(0, first_page["offset"])
        self.assertTrue(first_page["has_more"])

        status, second_page = self.request(
            "GET", "/api/v1/jobs?limit=2&offset=2", self.user_headers
        )
        self.assertEqual(200, status, second_page)
        self.assertEqual(1, second_page["count"])
        self.assertFalse(second_page["has_more"])
        ids = [job["job_id"] for job in first_page["jobs"] + second_page["jobs"]]
        self.assertEqual(3, len(set(ids)))
        self.assertEqual({job["job_id"] for job in created}, set(ids))

        status, waiting = self.request(
            "GET", "/api/v1/jobs?status=WAITING_FOR_LOCAL_AGENT", self.user_headers
        )
        self.assertEqual(200, status, waiting)
        self.assertEqual(3, waiting["count"])
        self.assertTrue(all(job["status"] == "WAITING_FOR_LOCAL_AGENT" for job in waiting["jobs"]))

        status, failed = self.request("GET", "/api/v1/jobs?status=FAILED", self.user_headers)
        self.assertEqual(200, status, failed)
        self.assertEqual([], failed["jobs"])
        status, invalid = self.request("GET", "/api/v1/jobs?status=UNKNOWN_STATE", self.user_headers)
        self.assertEqual(400, status, invalid)



    def test_jobs_list_maximum_page_reports_has_more(self):
        for index in range(101):
            self.create_local_job(idempotency_key=f"jobs-max-page-{index:08d}")
        status, page = self.request("GET", "/api/v1/jobs?limit=100&offset=0", self.user_headers)
        self.assertEqual(200, status, page)
        self.assertEqual(100, page["count"])
        self.assertEqual(100, page["limit"])
        self.assertTrue(page["has_more"])
        self.assertEqual(100, len({job["job_id"] for job in page["jobs"]}))

    def test_agent_and_evidence_reads_support_bounded_owner_scoped_pagination(self):
        self.enroll_agent(device_id="device-page-1")
        self.enroll_agent(device_id="device-page-2")
        self.enroll_agent(device_id="device-page-3")
        status, first_agents = self.request(
            "GET", "/api/v1/agents?limit=2&offset=0", self.user_headers
        )
        self.assertEqual(200, status, first_agents)
        self.assertEqual(2, first_agents["count"])
        self.assertEqual(2, first_agents["limit"])
        self.assertEqual(0, first_agents["offset"])
        self.assertTrue(first_agents["has_more"])
        status, second_agents = self.request(
            "GET", "/api/v1/agents?limit=2&offset=2", self.user_headers
        )
        self.assertEqual(200, status, second_agents)
        self.assertEqual(1, second_agents["count"])
        self.assertFalse(second_agents["has_more"])
        agent_ids = [item["agent_id"] for item in first_agents["agents"] + second_agents["agents"]]
        self.assertEqual(3, len(set(agent_ids)))

        job = self.create_local_job(idempotency_key="evidence-page-00000001")
        agent, agent_headers = self.enroll_agent(device_id="device-evidence-page")
        for index in range(3):
            status, appended = self.request(
                "POST", "/api/v1/evidence", agent_headers,
                {"job_id": job["job_id"], "stage_id": "stage-page",
                 "event_type": "job.started", "result": "INFO"},
            )
            self.assertEqual(201, status, appended)

        status, first_page = self.request(
            "GET", f"/api/v1/jobs/{job['job_id']}/evidence?limit=2&offset=0",
            self.user_headers,
        )
        self.assertEqual(200, status, first_page)
        self.assertEqual(2, first_page["count"])
        self.assertTrue(first_page["has_more"])
        status, second_page = self.request(
            "GET", f"/api/v1/jobs/{job['job_id']}/evidence?limit=2&offset=2",
            self.user_headers,
        )
        self.assertEqual(200, status, second_page)
        self.assertEqual(1, second_page["count"])
        self.assertFalse(second_page["has_more"])
        evidence_ids = [
            item["evidence_id"] for item in first_page["evidence"] + second_page["evidence"]
        ]
        self.assertEqual(3, len(set(evidence_ids)))

        status, denied = self.request(
            "GET", f"/api/v1/jobs/{job['job_id']}/evidence?limit=2",
            {"X-Test-User": "user-b"},
        )
        self.assertEqual(404, status)
        self.assertEqual("job_not_found", denied["error"])

        status, invalid = self.request(
            "GET", "/api/v1/agents?limit=not-a-number", self.user_headers
        )
        self.assertEqual(400, status)

    def test_local_only_job_is_rejected_for_cloud_or_auto(self):
        for mode in ("CLOUD", "AUTO"):
            status, result = self.request(
                "POST", "/api/v1/jobs", self.user_headers,
                {
                    "execution_mode": mode, "data_classification": "LOCAL_ONLY",
                    "task_type": "repo.audit", "idempotency_key": "key-for-mode-" + mode + "-0001",
                    "source_sha": "a" * 40,
                },
            )
            self.assertEqual(403, status)
            self.assertEqual("locality_policy_denied", result["error"])

    def test_repo_audit_requires_source_sha_and_adds_repository_capability(self):
        status, missing = self.request(
            "POST", "/api/v1/jobs", self.user_headers,
            {"execution_mode": "LOCAL", "data_classification": "LOCAL_ONLY",
             "task_type": "repo.audit", "idempotency_key": "repo-audit-key-00000001"},
        )
        self.assertEqual(400, status)
        self.assertIn("source_sha", missing["detail"])
        status, created = self.request(
            "POST", "/api/v1/jobs", self.user_headers,
            {"execution_mode": "LOCAL", "data_classification": "LOCAL_ONLY",
             "task_type": "repo.audit", "idempotency_key": "repo-audit-key-00000002",
             "source_sha": "d" * 40},
        )
        self.assertEqual(201, status, created)
        self.assertIn("repository.inspect", created["job"]["required_capabilities"])

    def test_cloud_execution_requires_public_data_until_upload_consent_exists(self):
        for classification in ("INTERNAL", "CONFIDENTIAL"):
            status, result = self.request(
                "POST", "/api/v1/jobs", self.user_headers,
                {
                    "execution_mode": "CLOUD", "data_classification": classification,
                    "task_type": "repo.audit", "idempotency_key": "consent-key-" + classification.lower() + "-0001",
                    "source_sha": "a" * 40,
                },
            )
            self.assertEqual(403, status)
            self.assertEqual("cloud_data_consent_required", result["error"])

    def test_user_authentication_is_required_for_job_creation(self):
        status, result = self.request(
            "POST", "/api/v1/jobs", {},
            {"execution_mode": "LOCAL", "data_classification": "LOCAL_ONLY",
             "task_type": "repo.audit", "idempotency_key": "idempotency-key-00000002",
             "source_sha": "a" * 40},
        )
        self.assertEqual(401, status)
        self.assertEqual("authentication_required", result["error"])

    def test_agent_enrollment_heartbeat_claim_and_lease_transition(self):
        self.create_local_job()
        agent, agent_headers = self.enroll_agent()
        status, heartbeat = self.request("POST", "/api/v1/agents/heartbeat", agent_headers, {})
        self.assertEqual(200, status)
        self.assertEqual("ACTIVE", heartbeat["agent"]["lifecycle_state"])

        status, claim = self.request("POST", "/api/v1/agents/claim", agent_headers, {})
        self.assertEqual(200, status)
        job = claim["job"]
        self.assertEqual(agent["agent_id"], job["assigned_worker_id"])
        lease = job["lease_token"]

        status, running = self.request(
            "POST", f"/api/v1/jobs/{job['job_id']}/transition", agent_headers,
            {"lease_token": lease, "status": "RUNNING", "stage_id": "repo.audit"},
        )
        self.assertEqual(200, status, running)
        self.assertEqual("RUNNING", running["job"]["status"])

        status, stale_renewal = self.request(
            "POST", f"/api/v1/jobs/{job['job_id']}/lease/renew", agent_headers,
            {"lease_token": "stale-lease-token", "lease_seconds": 120},
        )
        self.assertEqual(409, status, stale_renewal)

        status, renewed = self.request(
            "POST", f"/api/v1/jobs/{job['job_id']}/lease/renew", agent_headers,
            {"lease_token": lease, "lease_seconds": 120},
        )
        self.assertEqual(200, status, renewed)
        self.assertTrue(renewed["job"]["lease_expires_at"])

        status, completed = self.request(
            "POST", f"/api/v1/jobs/{job['job_id']}/transition", agent_headers,
            {"lease_token": lease, "status": "COMPLETED", "stage_id": "repo.audit"},
        )
        self.assertEqual(200, status, completed)
        self.assertEqual("COMPLETED", completed["job"]["status"])
        self.assertIsNone(completed["job"]["lease_id"])
        self.assertEqual("job.completed", completed["evidence"]["event_type"])
        status, evidence_list = self.request(
            "GET", f"/api/v1/jobs/{job['job_id']}/evidence", self.user_headers
        )
        self.assertEqual(200, status)
        self.assertCountEqual(["job.started", "job.completed"], [item["event_type"] for item in evidence_list["evidence"]])


    def test_expired_agent_lease_is_explicitly_failed_and_audited_without_retry(self):
        base = datetime(2026, 11, 29, 8, 0, 0, tzinfo=timezone.utc)
        with patch.object(cloud_local_store_module, "_now", return_value=base):
            job = self.create_local_job()
            agent, agent_headers = self.enroll_agent()
            status, claim = self.request("POST", "/api/v1/agents/claim", agent_headers, {})
            self.assertEqual(200, status, claim)
            lease_token = claim["job"]["lease_token"]

        with patch.object(cloud_local_store_module, "_now", return_value=base + timedelta(seconds=61)):
            preview_status, preview_result = self.request(
                "GET", f"/api/v1/jobs/{job['job_id']}/lease/recover/preview", self.user_headers
            )
            self.assertEqual(200, preview_status, preview_result)
            preview = preview_result["preview"]
            self.assertTrue(preview["eligible"])
            self.assertEqual("ASSIGNED", preview["current_status"])
            self.assertEqual("FAILED", preview["proposed_status"])
            self.assertFalse(preview["automatic_retry"])
            self.assertNotIn("lease_id", preview)
            self.assertNotIn("lease_token", preview)
            self.assertEqual("ASSIGNED", self.store.get_job("user-a", job["job_id"])["status"])
            foreign_preview_status, foreign_preview = self.request(
                "GET", f"/api/v1/jobs/{job['job_id']}/lease/recover/preview", {"X-Test-User": "user-b"}
            )
            self.assertEqual(404, foreign_preview_status)
            self.assertEqual("job_not_found", foreign_preview["error"])
            fingerprint = preview["lease_fingerprint"]
            self.assertEqual(64, len(fingerprint))

            status, missing_confirmation = self.request(
                "POST", f"/api/v1/jobs/{job['job_id']}/lease/recover", self.user_headers, {}
            )
            self.assertEqual(400, status)
            self.assertEqual("explicit_preview_confirmation_required", missing_confirmation["error"])

            status, invalid_fingerprint = self.request(
                "POST", f"/api/v1/jobs/{job['job_id']}/lease/recover", self.user_headers,
                {"confirm": True, "lease_fingerprint": "not-a-fingerprint"},
            )
            self.assertEqual(400, status)

            status, result = self.request(
                "POST", f"/api/v1/jobs/{job['job_id']}/lease/recover", self.user_headers,
                {"confirm": True, "lease_fingerprint": fingerprint},
            )
            self.assertEqual(200, status, result)
            self.assertEqual("FAILED", result["job"]["status"])
            self.assertEqual("lease_expired", result["job"]["failure_code"])
            self.assertEqual("MANUAL_REVIEW_REQUIRED", result["recovery_state"])
            self.assertFalse(result["automatic_retry"])
            self.assertIsNone(result["job"]["lease_id"])
            self.assertIsNone(result["job"]["lease_expires_at"])

            status, repeated = self.request(
                "POST", f"/api/v1/jobs/{job['job_id']}/lease/recover", self.user_headers,
                {"confirm": True, "lease_fingerprint": fingerprint},
            )
            self.assertEqual(409, status)
            self.assertEqual("lease_preview_stale_or_job_not_recoverable", repeated["error"])

            status, foreign = self.request(
                "POST", f"/api/v1/jobs/{job['job_id']}/lease/recover", {"X-Test-User": "user-b"},
                {"confirm": True, "lease_fingerprint": fingerprint},
            )
            self.assertEqual(404, status)
            self.assertEqual("job_not_found", foreign["error"])

            stale_transition = self.request(
                "POST", f"/api/v1/jobs/{job['job_id']}/transition", agent_headers,
                {"lease_token": lease_token, "status": "COMPLETED"},
            )
            self.assertNotEqual(200, stale_transition[0])

        audits = self.store.list_recovery_audit("user-a", job["job_id"])
        self.assertEqual(1, len(audits))
        self.assertEqual("job.lease_expired", audits[0]["event_type"])
        self.assertEqual("MANUAL_REVIEW_REQUIRED", audits[0]["decision"])
        self.assertFalse(audits[0]["automatic_retry"])



    def test_retryable_failure_uses_bounded_backoff_then_dead_letters(self):
        job = self.create_local_job(
            idempotency_key="retry-dead-letter-00000001",
            max_attempts=2,
        )
        agent, agent_headers = self.enroll_agent(device_id="retry-agent")
        base_time = datetime.now(timezone.utc)

        with patch.object(cloud_local_store_module, "_now", return_value=base_time):
            status, claim = self.request(
                "POST", "/api/v1/agents/claim", agent_headers, {"lease_seconds": 120}
            )
            self.assertEqual(200, status, claim)
            first_lease = claim["job"]["lease_token"]
            self.assertEqual(1, claim["job"]["attempt"])

            status, running = self.request(
                "POST", f"/api/v1/jobs/{job['job_id']}/transition", agent_headers,
                {"lease_token": first_lease, "status": "RUNNING", "stage_id": "retry-test"},
            )
            self.assertEqual(200, status, running)
            status, retry = self.request(
                "POST", f"/api/v1/jobs/{job['job_id']}/transition", agent_headers,
                {"lease_token": first_lease, "status": "FAILED", "stage_id": "retry-test",
                 "retryable": True, "failure_code": "agent_io_transient"},
            )
            self.assertEqual(200, status, retry)
            self.assertEqual("RETRY_WAIT", retry["job"]["status"])
            self.assertEqual("agent_io_transient", retry["job"]["failure_code"])
            self.assertTrue(retry["job"]["retry_after"])
            self.assertIsNone(retry["job"]["dead_lettered_at"])
            self.assertEqual("RETRYABLE_FAILURE", retry["evidence"]["result"])
            status, retry_wait_list = self.request("GET", "/api/v1/jobs?status=RETRY_WAIT", self.user_headers)
            self.assertEqual(200, status, retry_wait_list)
            self.assertIn(job["job_id"], [item["job_id"] for item in retry_wait_list["jobs"]])

            status, too_early = self.request(
                "POST", "/api/v1/agents/claim", agent_headers, {"lease_seconds": 120}
            )
            self.assertEqual(200, status, too_early)
            self.assertIsNone(too_early["job"])

        future = base_time + timedelta(seconds=30)
        with patch.object(cloud_local_store_module, "_now", return_value=future):
            status, second_claim = self.request(
                "POST", "/api/v1/agents/claim", agent_headers, {"lease_seconds": 120}
            )
            self.assertEqual(200, status, second_claim)
            self.assertEqual(job["job_id"], second_claim["job"]["job_id"])
            self.assertEqual(2, second_claim["job"]["attempt"])

            second_lease = second_claim["job"]["lease_token"]
            status, running_again = self.request(
                "POST", f"/api/v1/jobs/{job['job_id']}/transition", agent_headers,
                {"lease_token": second_lease, "status": "RUNNING", "stage_id": "retry-test"},
            )
            self.assertEqual(200, status, running_again)
            status, dead_letter = self.request(
                "POST", f"/api/v1/jobs/{job['job_id']}/transition", agent_headers,
                {"lease_token": second_lease, "status": "FAILED", "stage_id": "retry-test",
                 "retryable": True, "failure_code": "agent_io_transient"},
            )
            self.assertEqual(200, status, dead_letter)
            self.assertEqual("FAILED", dead_letter["job"]["status"])
            self.assertEqual("agent_io_transient", dead_letter["job"]["failure_code"])
            self.assertTrue(dead_letter["job"]["dead_lettered_at"])
            self.assertIsNone(dead_letter["job"]["retry_after"])
            self.assertEqual("TERMINAL_FAILURE", dead_letter["evidence"]["result"])
            status, no_third_attempt = self.request(
                "POST", "/api/v1/agents/claim", agent_headers, {"lease_seconds": 120}
            )
            self.assertEqual(200, status, no_third_attempt)
            self.assertIsNone(no_third_attempt["job"])


    def test_non_idempotent_task_cannot_be_automatically_retried(self):
        job = self.create_local_job(
            idempotency_key="unsafe-retry-task-0001",
            task_type="file.write",
        )
        agent, agent_headers = self.enroll_agent(device_id="unsafe-retry-agent")
        status, claim = self.request("POST", "/api/v1/agents/claim", agent_headers, {})
        self.assertEqual(200, status, claim)
        lease = claim["job"]["lease_token"]
        status, _ = self.request(
            "POST", f"/api/v1/jobs/{job['job_id']}/transition", agent_headers,
            {"lease_token": lease, "status": "RUNNING", "stage_id": "unsafe-retry-test"},
        )
        self.assertEqual(200, status)
        status, terminal = self.request(
            "POST", f"/api/v1/jobs/{job['job_id']}/transition", agent_headers,
            {"lease_token": lease, "status": "FAILED", "stage_id": "unsafe-retry-test",
             "retryable": True, "failure_code": "agent_io_transient"},
        )
        self.assertEqual(200, status, terminal)
        self.assertEqual("FAILED", terminal["job"]["status"])
        self.assertEqual("retry_not_safe_for_task_type", terminal["job"]["failure_code"])
        self.assertTrue(terminal["job"]["dead_lettered_at"])
        self.assertIsNone(terminal["job"]["retry_after"])
        status, claim_again = self.request("POST", "/api/v1/agents/claim", agent_headers, {})
        self.assertEqual(200, status, claim_again)
        self.assertIsNone(claim_again["job"])

    def test_permanent_agent_failure_is_dead_lettered_without_retry(self):
        job = self.create_local_job(
            idempotency_key="permanent-dead-letter-0001",
            max_attempts=3,
        )
        agent, agent_headers = self.enroll_agent(device_id="permanent-agent")
        status, claim = self.request("POST", "/api/v1/agents/claim", agent_headers, {})
        self.assertEqual(200, status, claim)
        lease = claim["job"]["lease_token"]
        status, _ = self.request(
            "POST", f"/api/v1/jobs/{job['job_id']}/transition", agent_headers,
            {"lease_token": lease, "status": "RUNNING", "stage_id": "permanent-test"},
        )
        self.assertEqual(200, status)
        status, failed = self.request(
            "POST", f"/api/v1/jobs/{job['job_id']}/transition", agent_headers,
            {"lease_token": lease, "status": "FAILED", "stage_id": "permanent-test",
             "retryable": False, "failure_code": "agent_permanent_failure"},
        )
        self.assertEqual(200, status, failed)
        self.assertEqual("FAILED", failed["job"]["status"])
        self.assertTrue(failed["job"]["dead_lettered_at"])
        self.assertIsNone(failed["job"]["retry_after"])
        self.assertEqual("TERMINAL_FAILURE", failed["evidence"]["result"])
        status, dead_letter_list = self.request("GET", "/api/v1/jobs?status=FAILED", self.user_headers)
        self.assertEqual(200, status, dead_letter_list)
        self.assertIn(job["job_id"], [item["job_id"] for item in dead_letter_list["jobs"]])
        status, no_retry = self.request("POST", "/api/v1/agents/claim", agent_headers, {})
        self.assertEqual(200, status, no_retry)
        self.assertIsNone(no_retry["job"])

    def test_active_lease_cannot_be_recovered_without_expired_preview(self):
        agent, agent_headers = self.enroll_agent()
        job = self.create_local_job()
        status, claim = self.request("POST", "/api/v1/agents/claim", agent_headers, {})
        self.assertEqual(200, status, claim)
        status, preview = self.request(
            "GET", f"/api/v1/jobs/{job['job_id']}/lease/recover/preview", self.user_headers
        )
        self.assertEqual(200, status, preview)
        self.assertFalse(preview["preview"]["eligible"])
        self.assertIsNone(preview["preview"]["lease_fingerprint"])
        status, result = self.request(
            "POST", f"/api/v1/jobs/{job['job_id']}/lease/recover", self.user_headers,
            {"confirm": True, "lease_fingerprint": "a" * 64},
        )
        self.assertEqual(409, status)
        self.assertEqual("lease_preview_stale_or_job_not_recoverable", result["error"])
        self.assertEqual("ASSIGNED", self.store.get_job("user-a", job["job_id"])["status"])


    def test_agent_without_repository_inspect_cannot_claim_repo_audit(self):
        self.create_local_job()
        _, headers = self.enroll_agent(capabilities=[{"name": "filesystem.read", "version": "1"}])
        status, claim = self.request("POST", "/api/v1/agents/claim", headers, {})
        self.assertEqual(200, status, claim)
        self.assertIsNone(claim["job"])

    def test_agent_token_is_required_and_grant_is_single_use(self):
        status, grant = self.request(
            "POST", "/api/v1/agents/enrollment-grants", self.user_headers, {}
        )
        self.assertEqual(201, status)
        enrollment = {
            "enrollment_token": grant["enrollment_token"], "device_id": "device-1",
            "protocol_versions": ["1.0"], "capabilities": [],
            "os_name": "Windows", "agent_version": "1.0.0",
        }
        status, enrolled = self.request("POST", "/api/v1/agents/enroll", {}, enrollment)
        self.assertEqual(201, status)
        self.assertNotIn("agent_token", enrolled["agent"])
        status, duplicate = self.request("POST", "/api/v1/agents/enroll", {}, enrollment)
        self.assertEqual(401, status)
        self.assertEqual("enrollment_grant_invalid_or_expired", duplicate["error"])
        status, result = self.request("POST", "/api/v1/agents/claim", {}, {})
        self.assertEqual(401, status)
        self.assertEqual("agent_authentication_required", result["error"])

    def test_agent_evidence_is_server_scoped_and_append_only(self):
        job = self.create_local_job()
        agent, headers = self.enroll_agent()
        status, claim = self.request("POST", "/api/v1/agents/claim", headers, {})
        self.assertEqual(200, status)
        status, result = self.request(
            "POST", "/api/v1/evidence", headers,
            {"job_id": job["job_id"], "stage_id": "stage-1",
             "event_type": "job.started", "result": "INFO"},
        )
        self.assertEqual(201, status, result)
        evidence = result["evidence"]
        self.assertEqual("user-a", evidence["owner_id"])
        self.assertEqual(agent["agent_id"], evidence["actor_id"])
        self.assertEqual("a" * 40, evidence["source_sha"])
        status, listing = self.request(
            "GET", f"/api/v1/jobs/{job['job_id']}/evidence", self.user_headers
        )
        self.assertEqual(200, status)
        self.assertEqual([evidence], listing["evidence"])

    def test_checkpoint_create_list_and_resume_preflight(self):
        job = self.create_local_job()
        agent, headers = self.enroll_agent()
        status, claim = self.request("POST", "/api/v1/agents/claim", headers, {})
        self.assertEqual(200, status)
        lease = claim["job"]["lease_token"]
        status, running = self.request(
            "POST", f"/api/v1/jobs/{job['job_id']}/transition", headers,
            {"lease_token": lease, "status": "RUNNING"},
        )
        self.assertEqual(200, status, running)
        status, saved = self.request(
            "POST", f"/api/v1/jobs/{job['job_id']}/checkpoints", headers,
            {"lease_token": lease, "stage_id": "stage-1", "workflow_state": "PAUSED",
             "next_action": "resume after review", "evidence_refs": []},
        )
        self.assertEqual(201, status, saved)
        checkpoint_id = saved["checkpoint"]["checkpoint_id"]
        self.assertEqual(agent["agent_id"], saved["checkpoint"]["created_by"])
        status, listing = self.request(
            "GET", f"/api/v1/jobs/{job['job_id']}/checkpoints", self.user_headers
        )
        self.assertEqual(200, status)
        self.assertEqual(1, listing["count"])
        status, resume = self.request(
            "POST", f"/api/v1/jobs/{job['job_id']}/checkpoints/{checkpoint_id}/resume", self.user_headers, {}
        )
        self.assertEqual(200, status)
        self.assertEqual("READY", resume["resume"]["status"])

    def test_agent_token_rotation_expiry_and_offline_liveness(self):
        base = datetime(2026, 11, 29, 9, 0, 0, tzinfo=timezone.utc)
        with patch.object(cloud_local_store_module, "_now", return_value=base):
            self.create_local_job()
            agent, headers = self.enroll_agent()
            status, rotated = self.request("POST", "/api/v1/agents/token/rotate", headers, {})
            self.assertEqual(200, status, rotated)
            self.assertEqual("one_time", rotated["token_delivery"])
            self.assertEqual(2, rotated["agent"]["token_generation"])
            new_headers = {"Authorization": "Bearer " + rotated["agent_token"]}
            status, old = self.request("POST", "/api/v1/agents/heartbeat", headers, {})
            self.assertEqual(401, status, old)
            self.assertEqual("agent_authentication_required", old["error"])
        with patch.object(cloud_local_store_module, "_now", return_value=base + timedelta(seconds=91)):
            status, offline = self.request("POST", "/api/v1/agents/claim", new_headers, {})
            self.assertEqual(409, status, offline)
            self.assertEqual("agent_offline", offline["error"])
            status, beat = self.request("POST", "/api/v1/agents/heartbeat", new_headers, {})
            self.assertEqual(200, status, beat)
            self.assertEqual("ACTIVE", beat["agent"]["lifecycle_state"])
            status, claim = self.request("POST", "/api/v1/agents/claim", new_headers, {})
            self.assertEqual(200, status, claim)
        with patch.object(cloud_local_store_module, "_now", return_value=base + timedelta(seconds=3601)):
            status, expired = self.request("POST", "/api/v1/agents/heartbeat", new_headers, {})
            self.assertEqual(401, status, expired)
            status, owner_rotated = self.request(
                "POST", f"/api/v1/agents/{agent['agent_id']}/rotate-token", self.user_headers, {}
            )
            self.assertEqual(200, status, owner_rotated)
            recovered_headers = {"Authorization": "Bearer " + owner_rotated["agent_token"]}
            status, recovered = self.request("POST", "/api/v1/agents/heartbeat", recovered_headers, {})
            self.assertEqual(200, status, recovered)
            self.assertEqual("ACTIVE", recovered["agent"]["lifecycle_state"])

    def test_foreign_owner_cannot_rotate_agent_token(self):
        agent, headers = self.enroll_agent()
        status, result = self.request(
            "POST", f"/api/v1/agents/{agent['agent_id']}/rotate-token", {"X-Test-User": "user-b"}, {}
        )
        self.assertEqual(404, status, result)
        status, still_valid = self.request("POST", "/api/v1/agents/heartbeat", headers, {})
        self.assertEqual(200, status, still_valid)

    def test_agent_protocol_and_version_compatibility_errors(self):
        temp = tempfile.TemporaryDirectory()
        store = CloudLocalStore(
            sqlite_path=Path(temp.name) / "compat.sqlite3",
            supported_protocol_versions=["1.0"], min_agent_version="1.2.0",
        )

        def resolve(headers):
            user_id = headers.get("X-Test-User")
            if not user_id:
                raise ValueError("missing session")
            return {"user_id": user_id, "email": user_id + "@example.test", "role": "OWNER"}

        try:
            api = CloudLocalHTTP(store, resolve)
            status, grant = api.dispatch("POST", "/api/v1/agents/enrollment-grants", self.user_headers, {"ttl_seconds": 600})
            self.assertEqual(201, status, grant)
            body = {
                "enrollment_token": grant["enrollment_token"], "device_id": "device-1",
                "protocol_versions": ["2.0"], "capabilities": [], "os_name": "Windows",
                "os_version": "11", "agent_version": "1.2.0",
            }
            status, bad_protocol = api.dispatch("POST", "/api/v1/agents/enroll", {}, body)
            self.assertEqual(400, status, bad_protocol)
            self.assertIn("unsupported_protocol_version", bad_protocol.get("detail", ""))
            body["protocol_versions"] = ["1.0"]
            body["agent_version"] = "1.0.9"
            status, bad_version = api.dispatch("POST", "/api/v1/agents/enroll", {}, body)
            self.assertEqual(400, status, bad_version)
            self.assertIn("agent_version_unsupported", bad_version.get("detail", ""))
            body["agent_version"] = "1.2.0"
            status, enrolled = api.dispatch("POST", "/api/v1/agents/enroll", {}, body)
            self.assertEqual(201, status, enrolled)
            self.assertEqual("1.0", enrolled["agent"]["negotiated_protocol_version"])
            store.close()

            upgraded = CloudLocalStore(
                sqlite_path=Path(temp.name) / "compat.sqlite3", min_agent_version="2.0.0"
            )
            try:
                api2 = CloudLocalHTTP(upgraded, resolve)
                headers = {"Authorization": "Bearer " + enrolled["agent_token"]}
                status, degraded = api2.dispatch("POST", "/api/v1/agents/heartbeat", headers, {})
                self.assertEqual(400, status, degraded)
                self.assertIn("agent_version_unsupported", degraded.get("detail", ""))
                status, claim_denied = api2.dispatch("POST", "/api/v1/agents/claim", headers, {})
                self.assertEqual(400, status, claim_denied)
                self.assertIn("agent_version_unsupported", claim_denied.get("detail", ""))
            finally:
                upgraded.close()
        finally:
            temp.cleanup()

    def test_owner_can_revoke_agent_and_revoked_token_stops_working(self):
        agent, headers = self.enroll_agent()
        status, result = self.request(
            "POST", f"/api/v1/agents/{agent['agent_id']}/revoke", self.user_headers, {}
        )
        self.assertEqual(200, status)
        status, denied = self.request("POST", "/api/v1/agents/heartbeat", headers, {})
        self.assertEqual(401, status)
        self.assertEqual("agent_authentication_required", denied["error"])



    def test_foreign_owner_cannot_mutate_job_checkpoint_evidence_or_agent(self):
        job = self.create_local_job(idempotency_key="tenant-boundary-job-000001")
        agent, agent_headers = self.enroll_agent(device_id="tenant-boundary-agent")
        status, claim = self.request("POST", "/api/v1/agents/claim", agent_headers, {})
        self.assertEqual(200, status, claim)
        lease = claim["job"]["lease_token"]
        status, running = self.request(
            "POST", f"/api/v1/jobs/{job['job_id']}/transition", agent_headers,
            {"lease_token": lease, "status": "RUNNING", "stage_id": "tenant-boundary"},
        )
        self.assertEqual(200, status, running)
        status, checkpoint = self.request(
            "POST", f"/api/v1/jobs/{job['job_id']}/checkpoints", agent_headers,
            {"lease_token": lease, "stage_id": "tenant-boundary",
             "workflow_state": "PAUSED", "next_action": "review", "evidence_refs": []},
        )
        self.assertEqual(201, status, checkpoint)
        checkpoint_id = checkpoint["checkpoint"]["checkpoint_id"]
        foreign_headers = {"X-Test-User": "user-b"}

        foreign_requests = [
            ("GET", f"/api/v1/jobs/{job['job_id']}/evidence/resolve?stage_id=tenant-boundary&event_type=artifact.committed", None),
            ("POST", f"/api/v1/jobs/{job['job_id']}/evidence/recover", {"stage_id": "tenant-boundary", "event_type": "artifact.committed"}),
            ("POST", f"/api/v1/jobs/{job['job_id']}/checkpoints/{checkpoint_id}/resume", {}),
            ("POST", f"/api/v1/jobs/{job['job_id']}/cancel", {}),
            ("POST", f"/api/v1/agents/{agent['agent_id']}/revoke", {}),
        ]
        for method, path, body in foreign_requests:
            with self.subTest(method=method, path=path):
                status, result = self.request(method, path, foreign_headers, body)
                self.assertEqual(404, status, (method, path, result))
                anonymous_status, anonymous_result = self.request(method, path, {}, body)
                self.assertEqual(401, anonymous_status, (method, path, anonymous_result))

        # Foreign attempts must not alter the legitimate owner's records or Agent.
        self.assertEqual("CHECKPOINTING", self.store.get_job("user-a", job["job_id"])["status"])
        self.assertEqual(1, len(self.store.list_checkpoints("user-a", job["job_id"])))
        status, heartbeat = self.request("POST", "/api/v1/agents/heartbeat", agent_headers, {})
        self.assertEqual(200, status, heartbeat)
        self.assertEqual("ACTIVE", heartbeat["agent"]["lifecycle_state"])


    def test_evidence_recovery_is_provenance_labeled_and_idempotent(self):
        job = self.create_local_job()
        agent, headers = self.enroll_agent()
        status, claim = self.request("POST", "/api/v1/agents/claim", headers, {})
        self.assertEqual(200, status)
        lease = claim["job"]["lease_token"]
        status, started = self.request(
            "POST", f"/api/v1/jobs/{job['job_id']}/transition", headers,
            {"lease_token": lease, "status": "RUNNING"},
        )
        self.assertEqual(200, status, started)
        status, checkpoint = self.request(
            "POST", f"/api/v1/jobs/{job['job_id']}/checkpoints", headers,
            {"lease_token": lease, "stage_id": "stage-recovery", "workflow_state": "PAUSED",
             "next_action": "resume", "evidence_refs": []},
        )
        self.assertEqual(201, status, checkpoint)
        path = f"/api/v1/jobs/{job['job_id']}/evidence/recover"
        payload = {"stage_id": "stage-recovery", "event_type": "artifact.committed"}
        status, recovered = self.request("POST", path, self.user_headers, payload)
        self.assertEqual(201, status, recovered)
        self.assertEqual("RECOVERED", recovered["recovery_status"])
        self.assertEqual("RECOVERED", recovered["evidence"]["evidence_class"])
        self.assertEqual("artifact.committed", recovered["evidence"]["recovered_event_type"])
        self.assertIn(checkpoint["checkpoint"]["checkpoint_id"], recovered["evidence"]["recovery_sources"])
        status, again = self.request("POST", path, self.user_headers, payload)
        self.assertEqual(200, status, again)
        self.assertTrue(again["reused"])
        self.assertEqual(recovered["evidence"]["evidence_id"], again["evidence"]["evidence_id"])
        status, resolved = self.request("GET", f"/api/v1/jobs/{job['job_id']}/evidence/resolve?stage_id=stage-recovery&event_type=artifact.committed", self.user_headers)
        self.assertEqual(200, status, resolved)
        self.assertEqual("FALLBACK", resolved["resolution"]["route"])

    def test_evidence_resolver_never_crosses_owner_job_or_source_sha(self):
        try:
            from .evidence_recovery import resolve_evidence
        except ImportError:
            from evidence_recovery import resolve_evidence
        records = [{"evidence_id": "foreign", "owner_id": "user-b", "job_id": "job-x",
                    "stage_id": "stage-1", "event_type": "job.completed", "source_sha": "a" * 40,
                    "evidence_class": "ORIGINAL"}]
        result = resolve_evidence(records, owner_id="user-a", job_id="job-x",
                                  stage_id="stage-1", event_type="job.completed", source_sha="a" * 40)
        self.assertEqual("MISSING", result["status"])
        self.assertIsNone(result["evidence"])

    def test_evidence_resolver_prefers_original_then_fallback(self):
        try:
            from .evidence_recovery import resolve_evidence
        except ImportError:
            from evidence_recovery import resolve_evidence
        base = {"owner_id": "user-a", "job_id": "job-x", "stage_id": "stage-1",
                "event_type": "job.completed", "source_sha": "b" * 40}
        recovered = dict(base, evidence_id="recovered", event_type="evidence.recovered",
                         recovered_event_type="job.completed", evidence_class="RECOVERED")
        original = dict(base, evidence_id="original", evidence_class="ORIGINAL")
        self.assertEqual("FALLBACK", resolve_evidence([recovered], owner_id="user-a",
            job_id="job-x", stage_id="stage-1", event_type="job.completed",
            source_sha="b" * 40)["route"])
        self.assertEqual("PRIMARY", resolve_evidence([recovered, original], owner_id="user-a",
            job_id="job-x", stage_id="stage-1", event_type="job.completed",
            source_sha="b" * 40)["route"])


if __name__ == "__main__":
    unittest.main()

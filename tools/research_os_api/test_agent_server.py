from __future__ import annotations

import json
import hashlib
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import agent_server
from agent_runtime import AgentTaskQueue, SharedContextStore
from agent_orchestrator import AgentOrchestrator
from auth_session import issue_session


def _test_executor(task, context):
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

class AgentServerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.original = agent_server.ORCHESTRATOR
        self.original_secret = os.environ.get("RESEARCH_OS_SESSION_SECRET")
        os.environ["RESEARCH_OS_SESSION_SECRET"] = "test-only-agent-server-session-secret"
        self.session = issue_session({"sub": "agent-test-user", "email": "agent-test@example.test", "role": "owner"})
        self.other_session = issue_session({"sub": "agent-other-user", "email": "agent-other@example.test", "role": "owner"})
        self.temp_dir = tempfile.TemporaryDirectory()
        agent_server.ORCHESTRATOR = AgentOrchestrator(
            runtime=AgentTaskQueue(
                context_store=SharedContextStore(self.temp_dir.name),
                executor=_test_executor,
            ),
            storage_path=Path(self.temp_dir.name) / "agents" / "orchestrations.json",
        )
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), agent_server.AgentResearchOSHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        agent_server.ORCHESTRATOR = self.original
        if self.original_secret is None:
            os.environ.pop("RESEARCH_OS_SESSION_SECRET", None)
        else:
            os.environ["RESEARCH_OS_SESSION_SECRET"] = self.original_secret
        self.temp_dir.cleanup()

    def request(self, path: str, *, method: str = "GET", body=None, authenticated: bool = True, session: str | None = None):
        data = None if body is None else json.dumps(body).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if authenticated:
            headers["X-Research-OS-Session"] = session or self.session
        request = urllib.request.Request(
            self.base + path,
            data=data,
            headers=headers,
            method=method,
        )
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_agent_discovery_and_readiness_routes(self) -> None:
        status, listed = self.request("/v1/agents")
        self.assertEqual(status, 200)
        self.assertGreaterEqual(listed["count"], 6)
        ids = {agent["agent_id"] for agent in listed["agents"]}
        self.assertIn("developer", ids)
        self.assertIn("research", ids)
        self.assertFalse(listed["execution"]["executor_configured"])
        self.assertEqual(listed["execution"]["state"], "governed_executor_not_configured")
        self.assertEqual(listed["execution"]["provider_health"], "not_checked")
        self.assertFalse(listed["permission_grants"]["available"])
        self.assertEqual(listed["permission_grants"]["state"], "unavailable_fail_closed")
        self.assertEqual(listed["permission_grants"]["backend_mode"], "legacy_or_missing_store")
        self.assertTrue(listed["permission_grants"]["fail_closed"])

        status, readiness = self.request("/v1/agents/readiness")
        self.assertEqual(status, 200)
        self.assertTrue(readiness["agent_registry_ready"])
        self.assertFalse(readiness["execution_ready"])
        self.assertFalse(readiness["ready"])
        self.assertEqual(readiness["execution"]["state"], "governed_executor_not_configured")
        self.assertEqual(readiness["permission_grants"]["state"], "unavailable_fail_closed")
        self.assertEqual(readiness["ready_count"], readiness["agent_count"])

        status, discovered = self.request("/v1/agents/discover?capability=debug")
        self.assertEqual(status, 200)
        self.assertEqual(discovered["count"], 1)
        self.assertEqual(discovered["agents"][0]["agent_id"], "developer")
        self.assertTrue(discovered["filters"]["ready_only"])

    def test_cloud_mode_cannot_fall_back_to_legacy_json_orchestration(self) -> None:
        from unittest.mock import patch

        with patch.dict(os.environ, {
            "RENDER": "true",
            "RESEARCH_OS_RUNTIME_MODE": "local",
            "RESEARCH_OS_ORCHESTRATION_BACKEND": "",
        }, clear=False):
            with self.assertRaisesRegex(RuntimeError, "explicit RESEARCH_OS_ORCHESTRATION_BACKEND"):
                agent_server._configured_orchestrator()

        with patch.dict(os.environ, {
            "RENDER": "true",
            "RESEARCH_OS_RUNTIME_MODE": "local",
            "RESEARCH_OS_ORCHESTRATION_BACKEND": "json",
        }, clear=False):
            with self.assertRaisesRegex(RuntimeError, "cloud mode requires the database"):
                agent_server._configured_orchestrator()

        with patch.dict(os.environ, {
            "RENDER": "true",
            "RESEARCH_OS_RUNTIME_MODE": "local",
            "RESEARCH_OS_ORCHESTRATION_BACKEND": "database",
            "RESEARCH_OS_DATABASE_URL": "",
        }, clear=False):
            with self.assertRaisesRegex(RuntimeError, "must point to PostgreSQL"):
                agent_server._configured_orchestrator()

        with patch.dict(os.environ, {
            "RENDER": "",
            "RESEARCH_OS_RUNTIME_MODE": "local",
            "RESEARCH_OS_ORCHESTRATION_BACKEND": "json",
        }, clear=False):
            self.assertIs(
                agent_server._configured_orchestrator(),
                agent_server._LEGACY_ORCHESTRATOR,
            )

    def test_local_database_backend_factory_uses_configured_data_root(self) -> None:
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {
                "RENDER": "",
                "RESEARCH_OS_RUNTIME_MODE": "local",
                "RESEARCH_OS_ORCHESTRATION_BACKEND": "database",
                "RESEARCH_OS_DATABASE_URL": "",
                "RESEARCH_OS_DATA_DIR": directory,
            }, clear=False):
                orchestrator = agent_server._configured_orchestrator()
                try:
                    created = orchestrator.create_run(
                        "configured local durable store",
                        [{"step_id": "one", "objective": "persist locally"}],
                        owner_id="configured-owner",
                    )
                    self.assertEqual(
                        created["run_id"],
                        orchestrator.get(created["run_id"], owner_id="configured-owner")["run_id"],
                    )
                    self.assertIsNotNone(orchestrator.permission_store)
                    self.assertTrue((Path(directory) / "cloud_local.sqlite3").exists())
                finally:
                    orchestrator.close()

    def test_invalid_orchestration_steps_are_rejected_before_run_creation(self) -> None:
        status, rejected = self.request(
            "/v1/agents/orchestrations",
            method="POST",
            body={
                "objective": "invalid request must not create a run",
                "steps": [
                    {"step_id": "valid", "objective": "valid step"},
                    "not-an-object",
                ],
            },
        )
        self.assertEqual(status, 400)
        self.assertEqual(rejected["error"], "bad_request")

        status, listed = self.request("/v1/agents/orchestrations")
        self.assertEqual(status, 200)
        self.assertEqual(listed["count"], 0)
        self.assertEqual(listed["runs"], [])

    def test_non_owner_cannot_control_workflow(self) -> None:
        non_owner = issue_session({"sub": "agent-test-user-2", "email": "user@example.test", "role": "user"})
        original = self.session
        self.session = non_owner
        status, created = self.request(
            "/v1/agents/orchestrations",
            method="POST",
            body={"objective": "authorization boundary", "steps": [{"step_id": "research", "objective": "inspect", "requested_agent": "research"}]},
        )
        self.assertEqual(status, 201)
        run_id = created["run"]["run_id"]
        status, denied = self.request(f"/v1/agents/orchestrations/{run_id}/execute", method="POST", body={})
        self.assertEqual(status, 403)
        self.assertEqual(denied["error"], "owner_authorization_required")
        self.session = original

    def test_database_orchestration_requires_owner_approved_per_step_grant(self) -> None:
        from cloud_local_store import CloudLocalStore
        from orchestration_durable_store import DurableOrchestrationStore
        from orchestration_permission_store import OrchestrationPermissionStore

        db = CloudLocalStore(sqlite_path=Path(self.temp_dir.name) / "permission-api.sqlite3")
        durable = DurableOrchestrationStore(db)
        permissions = OrchestrationPermissionStore(db)
        orchestrator = AgentOrchestrator(
            runtime=AgentTaskQueue(
                context_store=SharedContextStore(self.temp_dir.name),
                executor=_test_executor,
            ),
            durable_store=durable,
            permission_store=permissions,
        )
        previous = agent_server.ORCHESTRATOR
        agent_server.ORCHESTRATOR = orchestrator
        try:
            status, durable_readiness = self.request("/v1/agents/readiness")
            self.assertEqual(200, status)
            self.assertTrue(durable_readiness["permission_grants"]["available"])
            self.assertEqual(durable_readiness["permission_grants"]["state"], "available")
            self.assertEqual(durable_readiness["permission_grants"]["backend_mode"], "durable_database")
            self.assertTrue(durable_readiness["permission_grants"]["fail_closed"])
            status, created = self.request(
                "/v1/agents/orchestrations",
                method="POST",
                body={
                    "objective": "owner approved action",
                    "steps": [{"step_id": "write", "objective": "write one record"}],
                },
            )
            self.assertEqual(201, status)
            run_id = created["run"]["run_id"]

            status, waiting = self.request(
                f"/v1/agents/orchestrations/{run_id}/execute",
                method="POST",
                body={"confirmed": True},
            )
            self.assertEqual(200, status)
            self.assertEqual("awaiting_permission", waiting["run"]["status"])
            self.assertNotIn("permission_session_id", waiting["run"]["steps"][0])
            self.assertEqual(0, len(orchestrator.runtime._tasks))

            status, requested = self.request(
                f"/v1/agents/orchestrations/{run_id}/steps/write/permission-grant",
                method="POST",
                body={
                    "owner_id": "forged-owner",
                    "session_id": "forged-session",
                    "risk_class": "read_only",
                    "principal_id": "forged-principal",
                },
            )
            self.assertEqual(201, status)
            grant_id = requested["grant"]["grant_id"]
            self.assertEqual("pending", requested["grant"]["state"])
            self.assertEqual("agent-test-user", requested["grant"]["owner_id"])
            self.assertEqual("agent-test-user", requested["grant"]["principal_id"])
            self.assertTrue(requested["grant"]["session_bound"])
            self.assertNotIn("session_id", requested["grant"])
            self.assertNotIn("dispatch_idempotency_key", requested["grant"])
            self.assertNotIn("fencing_token", requested["grant"])

            status, inspected = self.request(
                f"/v1/agents/orchestrations/{run_id}/permission-grants/{grant_id}",
            )
            self.assertEqual(200, status)
            self.assertEqual("pending", inspected["grant"]["state"])
            self.assertNotIn("session_id", inspected["grant"])

            original_session = self.session
            self.session = self.other_session
            status, cross_owner = self.request(
                f"/v1/agents/orchestrations/{run_id}/permission-grants/{grant_id}",
            )
            self.assertEqual(404, status)
            self.session = original_session

            status, approved = self.request(
                f"/v1/agents/orchestrations/{run_id}/permission-grants/{grant_id}/approve",
                method="POST",
                body={"reason": "explicit owner approval"},
            )
            self.assertEqual(200, status)
            self.assertEqual("approved", approved["grant"]["state"])

            status, completed = self.request(
                f"/v1/agents/orchestrations/{run_id}/execute",
                method="POST",
                body={"confirmed": False},
            )
            self.assertEqual(200, status)
            self.assertEqual("completed", completed["run"]["status"], repr(completed["run"]))
            self.assertEqual(1, len(orchestrator.runtime._tasks))
            audit = permissions.list_audit(owner_id="agent-test-user", grant_id=grant_id)
            self.assertEqual(
                ["grant.requested", "grant.approved", "grant.consumed"],
                [item["event_type"] for item in audit],
            )
        finally:
            agent_server.ORCHESTRATOR = previous
            orchestrator.close()

    def test_changed_owner_session_revokes_grant_before_executor_dispatch(self) -> None:
        from tools.research_os_api.agent_orchestrator import AgentOrchestrator
        from tools.research_os_api.agent_runtime import AgentTaskQueue
        from tools.research_os_api.orchestration_durable_store import DurableOrchestrationStore
        from tools.research_os_api.orchestration_permission_store import OrchestrationPermissionStore
        from tools.research_os_api.cloud_local_store import CloudLocalStore

        db = CloudLocalStore(sqlite_path=Path(self.temp_dir.name) / "changed-session.sqlite3")
        durable = DurableOrchestrationStore(db)
        permissions = OrchestrationPermissionStore(durable.store)
        orchestrator = AgentOrchestrator(
            runtime=AgentTaskQueue(
                context_store=SharedContextStore(self.temp_dir.name),
                executor=_test_executor,
            ),
            durable_store=durable,
            permission_store=permissions,
        )
        previous = agent_server.ORCHESTRATOR
        agent_server.ORCHESTRATOR = orchestrator
        try:
            status, created = self.request(
                "/v1/agents/orchestrations",
                method="POST",
                body={
                    "objective": "session-bound operation",
                    "steps": [{"step_id": "write", "objective": "write one record"}],
                },
            )
            self.assertEqual(201, status)
            run_id = created["run"]["run_id"]
            status, waiting = self.request(
                f"/v1/agents/orchestrations/{run_id}/execute",
                method="POST",
                body={},
            )
            self.assertEqual(200, status)
            self.assertEqual("awaiting_permission", waiting["run"]["status"])
            status, requested = self.request(
                f"/v1/agents/orchestrations/{run_id}/steps/write/permission-grant",
                method="POST",
                body={},
            )
            self.assertEqual(201, status)
            grant_id = requested["grant"]["grant_id"]
            status, approved = self.request(
                f"/v1/agents/orchestrations/{run_id}/permission-grants/{grant_id}/approve",
                method="POST",
                body={},
            )
            self.assertEqual(200, status)
            self.assertEqual("approved", approved["grant"]["state"])

            changed_session = issue_session({
                "sub": "agent-test-user",
                "email": "agent-test@example.test",
                "role": "owner",
            })
            status, blocked = self.request(
                f"/v1/agents/orchestrations/{run_id}/execute",
                method="POST",
                body={},
                session=changed_session,
            )
            self.assertEqual(200, status)
            self.assertEqual("awaiting_permission", blocked["run"]["status"])
            self.assertIn("different session", blocked["run"]["steps"][0]["error"])
            self.assertEqual("revoked", permissions.get_grant(
                owner_id="agent-test-user", grant_id=grant_id
            )["state"])
            self.assertEqual(0, len(orchestrator.runtime._tasks))
        finally:
            agent_server.ORCHESTRATOR = previous
            orchestrator.close()

    def test_create_get_list_and_execute(self) -> None:
        status, created = self.request(
            "/v1/agents/orchestrations",
            method="POST",
            body={
                "objective": "research and summarize repository state",
                "steps": [
                    {"step_id": "research", "objective": "research repository architecture", "requested_agent": "research"},
                    {"step_id": "github", "objective": "review github repository workflow", "requested_agent": "github", "depends_on": ["research"]},
                ],
            },
        )
        self.assertEqual(status, 201)
        run_id = created["run"]["run_id"]
        self.assertEqual(created["run"]["status"], "planned")
        self.assertEqual(created["run"]["events"][0]["event_type"], "run.created")

        status, listed = self.request("/v1/agents/orchestrations")
        self.assertEqual(status, 200)
        self.assertEqual(listed["count"], 1)
        self.assertEqual(listed["runs"][0]["run_id"], run_id)

        status, fetched = self.request(f"/v1/agents/orchestrations/{run_id}")
        self.assertEqual(status, 200)
        self.assertEqual(fetched["run"]["objective"], "research and summarize repository state")

        status, executed = self.request(f"/v1/agents/orchestrations/{run_id}/execute", method="POST", body={})
        self.assertEqual(status, 200)
        self.assertEqual(executed["run"]["status"], "completed")
        self.assertTrue(all(step["status"] == "completed" for step in executed["run"]["steps"]))
        self.assertTrue(all(step["attempt_count"] == 1 for step in executed["run"]["steps"]))

    def test_orchestration_reads_and_actions_are_owner_scoped(self) -> None:
        status, created = self.request(
            "/v1/agents/orchestrations",
            method="POST",
            body={"owner_id": "forged-owner", "objective": "owner one private workflow", "steps": [{"step_id": "private", "objective": "owner one private objective", "requested_agent": "research"}]},
        )
        self.assertEqual(status, 201)
        run_id = created["run"]["run_id"]
        self.assertEqual(created["run"]["owner_id"], "agent-test-user")

        status, listed = self.request("/v1/agents/orchestrations", session=self.other_session)
        self.assertEqual(status, 200)
        self.assertEqual(listed["count"], 0)

        for path in (
            f"/v1/agents/orchestrations/{run_id}",
            f"/v1/agents/orchestrations/{run_id}/timeline",
        ):
            status, hidden = self.request(path, session=self.other_session)
            self.assertEqual(status, 404)
            self.assertEqual(hidden["error"], "orchestration_not_found")

        for action in ("execute", "confirm", "retry", "cancel"):
            status, denied = self.request(
                f"/v1/agents/orchestrations/{run_id}/{action}",
                method="POST",
                body={"step_id": "private"},
                session=self.other_session,
            )
            with self.subTest(foreign_owner_action=action):
                self.assertEqual(status, 404)
                self.assertEqual(denied["error"], "orchestration_error")

        status, owner_view = self.request(f"/v1/agents/orchestrations/{run_id}")
        self.assertEqual(status, 200)
        self.assertEqual(owner_view["run"]["owner_id"], "agent-test-user")
        self.assertEqual(owner_view["run"]["status"], "planned")

    def test_history_filters_and_timeline(self) -> None:
        status, research = self.request(
            "/v1/agents/orchestrations",
            method="POST",
            body={"objective": "research durable history", "steps": [{"step_id": "research", "objective": "inspect repository history", "requested_agent": "research"}]},
        )
        self.assertEqual(status, 201)
        research_id = research["run"]["run_id"]

        status, shift = self.request(
            "/v1/agents/orchestrations",
            method="POST",
            body={"objective": "sync shift calendar", "steps": [{"step_id": "shift", "objective": "calendar_sync shift roster", "requested_agent": "shift"}]},
        )
        self.assertEqual(status, 201)
        shift_id = shift["run"]["run_id"]

        status, executed = self.request(f"/v1/agents/orchestrations/{research_id}/execute", method="POST", body={})
        self.assertEqual(status, 200)
        self.assertEqual(executed["run"]["status"], "completed")

        status, filtered = self.request("/v1/agents/orchestrations?status=completed&agent=research&q=history&limit=10")
        self.assertEqual(status, 200)
        self.assertEqual(filtered["count"], 1)
        self.assertEqual(filtered["runs"][0]["run_id"], research_id)
        self.assertEqual(filtered["filters"]["status"], "completed")
        self.assertEqual(filtered["filters"]["agent"], "research")

        status, shift_filtered = self.request("/v1/agents/orchestrations?agent=shift")
        self.assertEqual(status, 200)
        self.assertEqual(shift_filtered["count"], 1)
        self.assertEqual(shift_filtered["runs"][0]["run_id"], shift_id)

        status, timeline = self.request(f"/v1/agents/orchestrations/{research_id}/timeline")
        self.assertEqual(status, 200)
        self.assertEqual(timeline["run_id"], research_id)
        self.assertGreaterEqual(timeline["count"], 4)
        event_types = [event["event_type"] for event in timeline["events"]]
        self.assertIn("run.created", event_types)
        self.assertIn("run.execution_started", event_types)
        self.assertIn("step.attempt_started", event_types)
        self.assertIn("step.completed", event_types)
        self.assertIn("run.status_changed", event_types)

        status, invalid = self.request("/v1/agents/orchestrations?limit=201")
        self.assertEqual(status, 400)
        self.assertEqual(invalid["error"], "bad_request")

    def test_confirmation_route_resumes_write_capable_plan(self) -> None:
        status, created = self.request(
            "/v1/agents/orchestrations",
            method="POST",
            body={"objective": "analyze and sync shift calendar", "steps": [{"step_id": "shift", "objective": "analyze shift roster and calendar_sync", "requested_agent": "shift"}]},
        )
        self.assertEqual(status, 201)
        run_id = created["run"]["run_id"]

        status, executed = self.request(f"/v1/agents/orchestrations/{run_id}/execute", method="POST", body={})
        self.assertEqual(status, 200)
        self.assertEqual(executed["run"]["status"], "awaiting_confirmation")

        status, confirmed = self.request(f"/v1/agents/orchestrations/{run_id}/confirm", method="POST", body={})
        self.assertEqual(status, 200)
        self.assertEqual(confirmed["run"]["status"], "completed")

    def test_cancel_and_retry_routes(self) -> None:
        status, created = self.request(
            "/v1/agents/orchestrations",
            method="POST",
            body={"objective": "cancel this run", "steps": [{"step_id": "research", "objective": "wait for cancellation", "requested_agent": "research", "max_attempts": 2}]},
        )
        self.assertEqual(status, 201)
        run_id = created["run"]["run_id"]
        self.assertEqual(created["run"]["steps"][0]["max_attempts"], 2)

        status, retry = self.request(f"/v1/agents/orchestrations/{run_id}/retry", method="POST", body={"step_id": "research"})
        self.assertEqual(status, 400)
        self.assertIn("no retryable failed steps", retry["detail"])

        status, cancelled = self.request(f"/v1/agents/orchestrations/{run_id}/cancel", method="POST", body={})
        self.assertEqual(status, 200)
        self.assertEqual(cancelled["run"]["status"], "cancelled")
        self.assertEqual(cancelled["run"]["steps"][0]["status"], "cancelled")

        status, blocked = self.request(f"/v1/agents/orchestrations/{run_id}/execute", method="POST", body={})
        self.assertEqual(status, 400)
        self.assertIn("cancelled", blocked["detail"])

    def test_rejects_invalid_contract_and_unknown_run(self) -> None:
        status, payload = self.request("/v1/agents/orchestrations", method="POST", body={"objective": "bad", "steps": "not-an-array"})
        self.assertEqual(status, 400)
        self.assertEqual(payload["error"], "bad_request")

        status, payload = self.request(
            "/v1/agents/orchestrations",
            method="POST",
            body={"objective": "bad retry limit", "steps": [{"step_id": "x", "objective": "x", "max_attempts": 6}]},
        )
        self.assertEqual(status, 400)
        self.assertIn("max_attempts", payload["detail"])

        status, payload = self.request("/v1/agents/orchestrations/missing")
        self.assertEqual(status, 404)
        self.assertEqual(payload["error"], "orchestration_not_found")

        status, payload = self.request("/v1/agents/orchestrations/missing/timeline")
        self.assertEqual(status, 404)
        self.assertEqual(payload["error"], "orchestration_not_found")


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import json
import os
import tempfile
import io
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from contextlib import redirect_stderr
import hashlib
import hmac

import agent_server
from agent_orchestrator import AgentOrchestrator
from agent_runtime import AgentTaskQueue, SharedContextStore
from auth_session import issue_session
from v2_server import Provenance, V2ResearchOSHandler, WorkspaceKnowledgeEngine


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

class V2CompatibilityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.original = agent_server.ORCHESTRATOR
        self.original_data_dir = os.environ.get("RESEARCH_OS_DATA_DIR")
        self.original_secret = os.environ.get("RESEARCH_OS_SESSION_SECRET")
        self.temp = tempfile.TemporaryDirectory()
        os.environ["RESEARCH_OS_DATA_DIR"] = self.temp.name
        os.environ["RESEARCH_OS_SESSION_SECRET"] = "test-only-v2-server-session-secret"
        self.session = issue_session({"sub": "v2-test-owner", "email": "v2-owner@example.test", "role": "owner"})
        self.other_session = issue_session({"sub": "v2-other-owner", "email": "other-owner@example.test", "role": "owner"})
        agent_server.ORCHESTRATOR = AgentOrchestrator(
            runtime=AgentTaskQueue(
                context_store=SharedContextStore(self.temp.name),
                executor=_test_executor,
            ),
            storage_path=Path(self.temp.name) / "agents" / "orchestrations.json"
        )
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), V2ResearchOSHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        agent_server.ORCHESTRATOR = self.original
        if self.original_data_dir is None:
            os.environ.pop("RESEARCH_OS_DATA_DIR", None)
        else:
            os.environ["RESEARCH_OS_DATA_DIR"] = self.original_data_dir
        if self.original_secret is None:
            os.environ.pop("RESEARCH_OS_SESSION_SECRET", None)
        else:
            os.environ["RESEARCH_OS_SESSION_SECRET"] = self.original_secret
        self.temp.cleanup()

    def request(
        self,
        path: str,
        *,
        method: str = "GET",
        body=None,
        authenticated: bool = True,
        session: str | None = None,
    ):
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

    def create_run(self, index: int) -> str:
        status, created = self.request(
            "/v2/orchestrations",
            method="POST",
            body={
                "objective": f"V2 compatibility run {index}",
                "steps": [
                    {
                        "step_id": "research",
                        "objective": f"research compatibility evidence {index}",
                        "requested_agent": "research",
                    }
                ],
            },
        )
        self.assertEqual(status, 201)
        self.assertEqual(created["api_version"], "v2")
        return created["run"]["run_id"]

    def test_v2_master_delegates_to_v3_core(self) -> None:
        status, payload = self.request("/v2/master")
        self.assertEqual(status, 200)
        self.assertEqual(payload["api_version"], "v2")
        self.assertEqual(payload["master"]["contract"], "unified-master-orchestrator-v3-full")
        self.assertEqual(payload["master"]["capacity"]["assistant_6x3_capacity"], 216)
        self.assertEqual(payload["master"]["capacity"]["max_leaf_capacity"], 46656)

    def test_v1_and_v2_agent_catalog_share_registry(self) -> None:
        status_v1, v1 = self.request("/v1/agents")
        status_v2, v2 = self.request("/v2/agents")
        self.assertEqual((status_v1, status_v2), (200, 200))
        self.assertEqual(v2["api_version"], "v2")
        self.assertEqual(v1["count"], v2["count"])
        self.assertEqual(
            {item["agent_id"] for item in v1["agents"]},
            {item["agent_id"] for item in v2["agents"]},
        )

    def test_v2_orchestration_is_visible_through_v1(self) -> None:
        run_id = self.create_run(1)

        status_v1, v1 = self.request(f"/v1/agents/orchestrations/{run_id}")
        status_v2, v2 = self.request(f"/v2/orchestrations/{run_id}")
        self.assertEqual((status_v1, status_v2), (200, 200))
        self.assertEqual(v1["run"]["run_id"], run_id)
        self.assertEqual(v2["run"], v1["run"])

        execute_status, executed = self.request(
            f"/v2/orchestrations/{run_id}/execute",
            method="POST",
            body={},
        )
        self.assertEqual(execute_status, 200)
        self.assertEqual(executed["run"]["status"], "completed")

        _, history = self.request("/v1/agents/orchestrations?status=completed&limit=10")
        self.assertEqual(history["count"], 1)
        self.assertEqual(history["runs"][0]["run_id"], run_id)

    def test_v2_cursor_pagination_preserves_filters(self) -> None:
        ids = [self.create_run(index) for index in range(3)]
        status, first = self.request(
            "/v2/orchestrations?page_size=2&q=compatibility&agent=research"
        )
        self.assertEqual(status, 200)
        self.assertEqual(first["api_version"], "v2")
        self.assertEqual(len(first["items"]), 2)
        self.assertEqual(first["page"]["page_size"], 2)
        cursor = first["page"]["next_cursor"]
        self.assertIsInstance(cursor, str)

        status, second = self.request(
            f"/v2/orchestrations?page_size=2&q=compatibility&agent=research&cursor={cursor}"
        )
        self.assertEqual(status, 200)
        self.assertEqual(len(second["items"]), 1)
        self.assertIsNone(second["page"]["next_cursor"])
        returned = {item["run_id"] for item in first["items"] + second["items"]}
        self.assertEqual(returned, set(ids))

    def test_v2_workspace_catalog_and_knowledge_search_use_existing_index(self) -> None:
        engine = WorkspaceKnowledgeEngine(self.temp.name)
        engine.create_workspace("Research", workspace_id="research", owner_id="v2-test-owner")
        for index in range(2):
            engine.upsert_record(
                "research",
                kind="research_artifact",
                title=f"Evidence {index}",
                content=f"durable workspace evidence record {index}",
                provenance=Provenance(
                    source_type="research_artifact",
                    source_id=f"artifact-{index}",
                    evidence=[f"source-{index}"],
                ),
            )

        status, catalog = self.request("/v2/workspaces")
        self.assertEqual(status, 200)
        self.assertEqual(catalog["api_version"], "v2")
        self.assertEqual(catalog["count"], 1)
        self.assertEqual(catalog["workspaces"][0]["workspace_id"], "research")

        status, first = self.request(
            "/v2/workspaces/research/knowledge?q=evidence&page_size=1"
        )
        self.assertEqual(status, 200)
        self.assertEqual(first["workspace_id"], "research")
        self.assertEqual(len(first["items"]), 1)
        self.assertEqual(first["items"][0]["provenance"]["source_type"], "research_artifact")
        cursor = first["page"]["next_cursor"]
        self.assertIsInstance(cursor, str)

        status, second = self.request(
            f"/v2/workspaces/research/knowledge?q=evidence&page_size=1&cursor={cursor}"
        )
        self.assertEqual(status, 200)
        self.assertEqual(len(second["items"]), 1)
        self.assertIsNone(second["page"]["next_cursor"])

        status, missing = self.request("/v2/workspaces/missing/knowledge?q=x")
        self.assertEqual(status, 404)
        self.assertEqual(missing["error"]["code"], "workspace_not_found")

    def test_v2_workspace_reads_are_owner_scoped_and_legacy_data_fails_closed(self) -> None:
        engine = WorkspaceKnowledgeEngine(self.temp.name)
        engine.create_workspace("Mine", workspace_id="mine", owner_id="v2-test-owner")
        engine.create_workspace("Other", workspace_id="other", owner_id="v2-other-owner")
        legacy_export = Path(self.temp.name) / "legacy-workspace-v1.json"
        legacy_export.write_text(
            json.dumps({
                "schema_version": 1,
                "workspace": {"workspace_id": "legacy-unowned", "name": "Legacy"},
                "records": [],
            }),
            encoding="utf-8",
        )
        engine.import_workspace(legacy_export)
        for workspace_id, content in (
            ("mine", "owner one private knowledge"),
            ("other", "owner two private knowledge"),
        ):
            engine.upsert_record(
                workspace_id,
                kind="document",
                title=workspace_id,
                content=content,
                provenance=Provenance(source_type="document", source_id="shared-source"),
                record_id="shared-record-id",
            )

        status, mine = self.request("/v2/workspaces")
        self.assertEqual(status, 200)
        self.assertEqual([item["workspace_id"] for item in mine["workspaces"]], ["mine"])

        status, other = self.request("/v2/workspaces", session=self.other_session)
        self.assertEqual(status, 200)
        self.assertEqual([item["workspace_id"] for item in other["workspaces"]], ["other"])

        status, mine_knowledge = self.request("/v2/workspaces/mine/knowledge?q=private")
        self.assertEqual(status, 200)
        self.assertEqual(mine_knowledge["items"][0]["content"], "owner one private knowledge")

        status, forbidden = self.request("/v2/workspaces/other/knowledge?q=private")
        self.assertEqual(status, 404)
        self.assertEqual(forbidden["error"]["code"], "workspace_not_found")

        status, other_knowledge = self.request(
            "/v2/workspaces/other/knowledge?q=private",
            session=self.other_session,
        )
        self.assertEqual(status, 200)
        self.assertEqual(other_knowledge["items"][0]["content"], "owner two private knowledge")

        for session in (self.session, self.other_session):
            status, hidden_legacy = self.request(
                "/v2/workspaces/legacy-unowned/knowledge?q=legacy",
                session=session,
            )
            self.assertEqual(status, 404)
            self.assertEqual(hidden_legacy["error"]["code"], "workspace_not_found")


    def test_v2_orchestration_reads_and_actions_are_owner_scoped(self) -> None:
        run_id = self.create_run(321)

        status, mine = self.request("/v2/orchestrations")
        self.assertEqual(status, 200)
        self.assertEqual([item["run_id"] for item in mine["items"]], [run_id])

        status, other = self.request("/v2/orchestrations", session=self.other_session)
        self.assertEqual(status, 200)
        self.assertEqual(other["items"], [])

        for path in (
            f"/v2/orchestrations/{run_id}",
            f"/v2/orchestrations/{run_id}/timeline",
        ):
            status, hidden = self.request(path, session=self.other_session)
            self.assertEqual(status, 404)
            self.assertEqual(hidden["error"]["code"], "orchestration_not_found")

        for action in ("execute", "confirm", "retry", "cancel"):
            status, denied = self.request(
                f"/v2/orchestrations/{run_id}/{action}",
                method="POST",
                body={"step_id": "private"},
                session=self.other_session,
            )
            with self.subTest(foreign_owner_action=action):
                self.assertEqual(status, 404)
                self.assertEqual(denied["error"]["code"], "orchestration_error")

        status, own = self.request(f"/v2/orchestrations/{run_id}")
        self.assertEqual(status, 200)
        self.assertEqual(own["run"]["owner_id"], "v2-test-owner")

    def test_v2_workspace_and_orchestration_reads_require_authenticated_session(self) -> None:
        self.create_run(99)
        engine = WorkspaceKnowledgeEngine(self.temp.name)
        engine.create_workspace("Private research", workspace_id="private-research", owner_id="v2-test-owner")

        protected_paths = (
            "/v2/orchestrations",
            "/v2/workspaces",
            "/v2/workspaces/private-research/knowledge?q=research",
        )
        for path in protected_paths:
            with self.subTest(path=path):
                status, payload = self.request(path, authenticated=False)
                self.assertEqual(status, 401)
                self.assertEqual(payload["error"]["code"], "authentication_required")

        # Existing authenticated clients retain the same read functionality.
        for path in protected_paths:
            with self.subTest(authenticated_path=path):
                status, _ = self.request(path)
                self.assertEqual(status, 200)

    def test_v2_errors_have_machine_readable_envelope(self) -> None:
        status, payload = self.request("/v2/orchestrations?page_size=101")
        self.assertEqual(status, 400)
        self.assertEqual(payload["api_version"], "v2")
        self.assertEqual(payload["error"]["code"], "invalid_pagination")
        self.assertEqual(payload["error"]["status"], 400)
        self.assertIn("page_size", payload["error"]["message"])

        status, missing = self.request("/v2/orchestrations/does-not-exist")
        self.assertEqual(status, 404)
        self.assertEqual(missing["error"]["code"], "orchestration_not_found")
        self.assertEqual(missing["error"]["status"], 404)

    def test_protected_routes_fail_closed_without_session(self) -> None:
        status_v1, payload_v1 = self.request("/v1/agents", authenticated=False)
        status_v2, payload_v2 = self.request("/v2/agents", authenticated=False)
        self.assertEqual((status_v1, status_v2), (401, 401))
        self.assertEqual(payload_v1["error"], "authentication_required")
        self.assertEqual(payload_v2["error"]["code"], "authentication_required")

    def test_workspace_access_audit_is_correlated_pseudonymous_and_content_free(self) -> None:
        engine = WorkspaceKnowledgeEngine(self.temp.name)
        engine.create_workspace("Private workspace name", workspace_id="private-ws", owner_id="v2-test-owner")
        engine.create_workspace("Foreign workspace name", workspace_id="foreign-ws", owner_id="v2-other-owner")
        engine.upsert_record(
            "private-ws",
            kind="document",
            title="Private title",
            content="sensitive record body",
            provenance=Provenance(source_type="document", source_id="private-source"),
        )

        stream = io.StringIO()
        with redirect_stderr(stream):
            status, _ = self.request("/v2/workspaces")
            self.assertEqual(status, 200)
            status, _ = self.request(
                "/v2/workspaces/private-ws/knowledge?q=private%20search%20phrase"
            )
            self.assertEqual(status, 200)
            status, denied = self.request(
                "/v2/workspaces/foreign-ws/knowledge?q=private%20search%20phrase"
            )
            self.assertEqual(status, 404)
            self.assertEqual(denied["error"]["code"], "workspace_not_found")

        lines = [line for line in stream.getvalue().splitlines() if line.startswith("{")]
        events = [json.loads(line) for line in lines]
        access = [item for item in events if item.get("event_type") == "workspace.access"]
        self.assertGreaterEqual(len(access), 4)
        details = [item["detail"] for item in access]
        self.assertTrue(any(item["operation"] == "workspace.list" for item in details))
        self.assertTrue(any(
            item["operation"] == "knowledge.search" and item["outcome"] == "allowed"
            for item in details
        ))
        self.assertTrue(any(
            item["operation"] == "knowledge.search" and item["outcome"] == "denied"
            for item in details
        ))
        audit_key = b"test-only-v2-server-session-secret"
        owner_ref = hmac.new(audit_key, b"v2-test-owner", hashlib.sha256).hexdigest()[:16]
        workspace_ref = hmac.new(audit_key, b"private-ws", hashlib.sha256).hexdigest()[:16]
        self.assertTrue(any(item.get("owner_ref") == owner_ref for item in details))
        self.assertTrue(any(item.get("workspace_ref") == workspace_ref for item in details))
        for event in access:
            self.assertTrue(event.get("correlation_id"))
        output = stream.getvalue()
        for forbidden in (
            "v2-test-owner", "private-ws", "foreign-ws",
            "Private workspace name", "Foreign workspace name",
            "Private title", "sensitive record body", "private search phrase",
        ):
            self.assertNotIn(forbidden, output)


if __name__ == "__main__":
    unittest.main()

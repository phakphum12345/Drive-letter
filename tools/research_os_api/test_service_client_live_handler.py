from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

_TOOLS_DIR = str(Path(__file__).resolve().parent)
_PROJECT_ROOT = str(Path(__file__).resolve().parents[2])
for _entry in (_PROJECT_ROOT, _TOOLS_DIR):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

import agent_server
from tools.research_os_api.agent_orchestrator import AgentOrchestrator
from tools.research_os_api.agent_platform import AgentRegistry
from tools.research_os_api.api_platform.management_service import JsonManagementStore, ManagementService
from tools.research_os_api.service_client.routes import JsonMissionStore, ServiceClientRouter


class ServiceClientLiveHandlerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("RESEARCH_OS_API_KEY_PEPPER", "service-client-live-test-pepper")

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_key_store = os.environ.get("RESEARCH_OS_API_KEY_STORE")
        os.environ["RESEARCH_OS_API_KEY_STORE"] = str(Path(self.temp.name) / "api_keys.json")
        self.old_router = agent_server._SERVICE_CLIENT_ROUTER
        self.service = ManagementService(JsonManagementStore(Path(self.temp.name) / "management.json"))
        self.orchestrator = AgentOrchestrator(
            storage_path=Path(self.temp.name) / "orchestrations.json",
        )
        self.router = ServiceClientRouter(
            key_manager=self.service.key_manager,
            management_service=self.service,
            mission_store=JsonMissionStore(Path(self.temp.name) / "missions.json"),
            registry=AgentRegistry(),
            orchestrator=self.orchestrator,
            policy_version="policy-2026-12-28",
        )
        agent_server._SERVICE_CLIENT_ROUTER = self.router
        self.alpha = self._provision(
            "org-alpha", "proj-alpha", "app-alpha", "principal-alpha",
            ["agent:catalog:read", "agent:analysis:create", "agent:run:read"],
        )
        self.beta = self._provision(
            "org-beta", "proj-beta", "app-beta", "principal-beta",
            ["agent:catalog:read", "agent:analysis:create", "agent:run:read"],
        )
        self.read_only = self._provision(
            "org-read", "proj-read", "app-read", "principal-read", ["agent:catalog:read"],
        )
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), agent_server.AgentResearchOSHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        agent_server._SERVICE_CLIENT_ROUTER = self.old_router
        if self.old_key_store is None:
            os.environ.pop("RESEARCH_OS_API_KEY_STORE", None)
        else:
            os.environ["RESEARCH_OS_API_KEY_STORE"] = self.old_key_store
        self.temp.cleanup()

    def _provision(self, org, project, app, principal, scopes):
        self.service.create("organizations", {"organization_id": org, "name": org})
        self.service.create("projects", {"project_id": project, "organization_id": org, "name": project})
        self.service.create(
            "applications",
            {"application_id": app, "project_id": project, "name": app, "service_account": True},
        )
        existing_scopes = {item["scope_id"] for item in self.service.list("scopes")}
        for scope in scopes:
            if scope not in existing_scopes:
                self.service.create("scopes", {"scope_id": scope, "name": scope})
        self.service.create("plans", {"plan_id": f"plan-{org}", "project_id": project, "name": "analysis"})
        self.service.create(
            "entitlements",
            {"entitlement_id": f"ent-{org}", "plan_id": f"plan-{org}", "scope_ids": scopes},
        )
        return self.service.create_api_key({
            "application_id": app,
            "principal_id": principal,
            "entitlement_id": f"ent-{org}",
            "scopes": scopes,
        })

    def _headers(self, key, **extra):
        headers = {
            "Authorization": f"Bearer {key['raw_secret']}",
            "Idempotency-Key": "idem-live-alpha-000001",
            "X-Correlation-ID": "corr-live-0001",
        }
        headers.update(extra)
        return headers

    def _mission_request(self):
        return {
            "contract_version": "1",
            "objective": "Read-only analysis of the reported issue",
            "source": {
                "repository": "phakphum12345/Drive-letter",
                "ref": "main",
                "source_sha": "a" * 40,
            },
            "task_revision": 3,
            "expected_policy_version": "policy-2026-12-28",
            "context": {
                "summary": "Repository excerpt is untrusted input.",
                "evidence": [{
                    "kind": "issue",
                    "source_id": "issue:170",
                    "source_sha": "a" * 40,
                    "content_sha256": "b" * 64,
                    "excerpt": "untrusted issue text",
                    "trust": "untrusted",
                }],
            },
            "steps": [{
                "step_id": "step-one",
                "objective": "Review the issue with evidence",
                "requested_agent": "research",
                "depends_on": [],
                "output_contract": "findings",
            }],
        }

    def request(self, path, *, method="GET", headers=None, body=None, raw_body=None):
        if raw_body is not None:
            data = raw_body
        else:
            data = None if body is None else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(
            self.base + path,
            data=data,
            headers={"Content-Type": "application/json", **(headers or {})},
            method=method,
        )
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_live_handler_enforces_service_auth_scope_and_mission_lifecycle(self):
        status, body = self.request("/service/v1/agents")
        self.assertEqual(status, 401)
        self.assertEqual(body["contract_version"], "1")
        self.assertEqual(body["error"]["code"], "unauthorized")

        status, body = self.request(
            "/service/v1/analysis/missions",
            method="POST",
            headers=self._headers(self.read_only),
            body=self._mission_request(),
        )
        self.assertEqual(status, 403)
        self.assertEqual(body["error"]["code"], "insufficient_scope")

        status, catalog = self.request("/service/v1/agents", headers=self._headers(self.alpha))
        self.assertEqual(status, 200)
        self.assertEqual(catalog["contract_version"], "1")
        self.assertTrue(catalog["agents"])
        self.assertNotIn("provider_credentials", json.dumps(catalog))

        status, readiness = self.request(
            "/service/v1/agents/readiness", headers=self._headers(self.alpha),
        )
        self.assertEqual(status, 200)
        self.assertEqual(readiness["provider_state"], "unknown")
        self.assertNotEqual(readiness["state"], "ready")

        status, accepted = self.request(
            "/service/v1/analysis/missions",
            method="POST",
            headers=self._headers(self.alpha),
            body=self._mission_request(),
        )
        self.assertEqual(status, 202)
        self.assertEqual(accepted["status"], "accepted")
        self.assertNotIn("completed", json.dumps(accepted))
        mission_id = accepted["mission_id"]

        status, replay = self.request(
            "/service/v1/analysis/missions",
            method="POST",
            headers=self._headers(self.alpha),
            body=self._mission_request(),
        )
        self.assertEqual(status, 202)
        self.assertEqual(replay["mission_id"], mission_id)
        self.assertTrue(replay["replayed"])

        status, detail = self.request(
            f"/service/v1/analysis/missions/{mission_id}",
            headers=self._headers(self.alpha),
        )
        self.assertEqual(status, 200)
        self.assertEqual(detail["mission_id"], mission_id)
        self.assertEqual(detail["steps"][0]["status"], "planned")
        self.assertNotIn("result", detail)

        status, timeline = self.request(
            f"/service/v1/analysis/missions/{mission_id}/timeline",
            headers=self._headers(self.alpha),
        )
        self.assertEqual(status, 200)
        linked = [
            event for event in timeline["events"]
            if event["type"] == "mission.orchestrator_run_linked"
        ]
        self.assertEqual(len(linked), 1)
        ref = linked[0]["evidence_refs"][0]
        self.assertTrue(ref.startswith("orchestration:"))
        run_id = ref.split(":", 1)[1]
        run = self.orchestrator.get(run_id, owner_id="org-alpha")
        self.assertEqual(run["objective"], self._mission_request()["objective"])
        self.assertEqual(run["status"], "planned")
        self.assertNotIn("completed", json.dumps(run))
        self.assertEqual(len(self.orchestrator.list(owner_id="org-alpha")), 1)

        status, listing = self.request(
            "/service/v1/analysis/missions?limit=10",
            headers=self._headers(self.alpha),
        )
        self.assertEqual(status, 200)
        self.assertEqual([item["mission_id"] for item in listing["items"]], [mission_id])

        status, hidden = self.request(
            f"/service/v1/analysis/missions/{mission_id}",
            headers=self._headers(self.beta),
        )
        self.assertEqual(status, 404)

        status, bad_json = self.request(
            "/service/v1/analysis/missions",
            method="POST",
            headers=self._headers(self.alpha, **{"Idempotency-Key": "idem-live-bad-000001"}),
            raw_body=b"{broken",
        )
        self.assertEqual(status, 400)
        self.assertEqual(bad_json["error"]["code"], "invalid_request")

    def test_default_router_factory_uses_management_data_dir_and_orchestrator(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {
                "RESEARCH_OS_API_MANAGEMENT_DATA_DIR": str(Path(directory) / "management"),
                "RESEARCH_OS_SERVICE_CLIENT_DATA_DIR": str(Path(directory) / "service_client"),
                "RESEARCH_OS_API_KEY_STORE": str(Path(directory) / "api_keys.json"),
                "RESEARCH_OS_API_KEY_PEPPER": "service-client-factory-test-pepper",
            }, clear=False):
                agent_server._SERVICE_CLIENT_ROUTER = None
                try:
                    router = agent_server._configured_service_client_router()
                    self.assertIsInstance(router, ServiceClientRouter)
                    self.assertIs(router.orchestrator, agent_server.ORCHESTRATOR)
                    self.assertEqual(router.provider_state, "unknown")
                    self.assertTrue((Path(directory) / "service_client" / "missions.json").exists())
                finally:
                    agent_server._SERVICE_CLIENT_ROUTER = self.old_router


if __name__ == "__main__":
    unittest.main()

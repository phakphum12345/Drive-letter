from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from unittest.mock import patch

try:
    from . import server as server_module
    from .auth_session import issue_session
    from .v2_observability import record_request, reset_request_metrics
except ImportError:  # pragma: no cover
    import server as server_module
    from auth_session import issue_session
    from v2_observability import record_request, reset_request_metrics


class ResearchOSObservabilityHttpTests(unittest.TestCase):
    def setUp(self) -> None:
        self.previous = {
            key: os.environ.get(key)
            for key in ("RESEARCH_OS_DATA_DIR", "RESEARCH_OS_V3_DATA_DIR", "RESEARCH_OS_SESSION_SECRET")
        }
        self.temp = tempfile.TemporaryDirectory()
        os.environ["RESEARCH_OS_DATA_DIR"] = self.temp.name
        os.environ["RESEARCH_OS_V3_DATA_DIR"] = str(os.path.join(self.temp.name, "v3"))
        os.environ["RESEARCH_OS_SESSION_SECRET"] = "test-only-observability-session-secret"
        reset_request_metrics()
        self.health_patch = patch.object(
            server_module, "get_google_workspace_dashboard", return_value={"connected": False}
        )
        self.health_patch.start()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), server_module.ResearchOSHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.health_patch.stop()
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.temp.cleanup()

    def request(self, path: str, *, session: str | None = None, correlation: str | None = None):
        headers = {"Accept": "application/json"}
        if session:
            headers["X-Research-OS-Session"] = session
        if correlation is not None:
            headers["X-Correlation-ID"] = correlation
        request = urllib.request.Request(self.base + path, headers=headers, method="GET")
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, json.loads(response.read().decode("utf-8")), response.headers
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8")), exc.headers

    def test_correlation_id_is_echoed_and_invalid_values_are_replaced(self) -> None:
        status, health, headers = self.request("/health", correlation="trace-abc-123")
        self.assertEqual(status, 200, health)
        self.assertEqual(headers.get("X-Correlation-ID"), "trace-abc-123")

        status, health, headers = self.request("/health", correlation="not a valid id")
        self.assertEqual(status, 200, health)
        self.assertRegex(headers.get("X-Correlation-ID", ""), r"^[0-9a-f]{32}$")

    def test_metrics_endpoint_requires_owner_and_exposes_redacted_process_metrics(self) -> None:
        status, unauthorized, _ = self.request("/v1/observability/metrics")
        self.assertEqual(status, 401, unauthorized)

        member = issue_session({"user_id": "metrics-member", "email": "member@example.test", "role": "member"})
        status, forbidden, _ = self.request("/v1/observability/metrics", session=member)
        self.assertEqual(status, 403, forbidden)

        owner = issue_session({"user_id": "metrics-owner", "email": "owner@example.test", "role": "owner"})
        status, health, headers = self.request("/health", session=owner, correlation="metrics-health-1")
        self.assertEqual(status, 200, health)
        self.assertEqual(headers.get("X-Correlation-ID"), "metrics-health-1")

        status, payload, _ = self.request("/v1/observability/metrics", session=owner)
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["service"], "research-os-api")
        metrics = payload["metrics"]
        self.assertGreaterEqual(metrics["requests_total"], 3)
        self.assertGreaterEqual(metrics["responses_by_status"]["401"], 1)
        self.assertGreaterEqual(metrics["responses_by_status"]["403"], 1)
        self.assertIn("GET /health", metrics["requests_by_route"])
        self.assertIn("GET /v1/*", metrics["requests_by_route"])
        self.assertNotIn(member, json.dumps(payload))
        self.assertNotIn(owner, json.dumps(payload))

    def test_alerts_endpoint_requires_owner_and_evaluates_live_metrics(self) -> None:
        status, unauthorized, _ = self.request("/v1/observability/alerts")
        self.assertEqual(status, 401, unauthorized)

        member = issue_session({"user_id": "alerts-member", "email": "member@example.test", "role": "member"})
        status, forbidden, _ = self.request("/v1/observability/alerts", session=member)
        self.assertEqual(status, 403, forbidden)

        for _ in range(5):
            record_request("GET", "/health", 503, 1.0)
        owner = issue_session({"user_id": "alerts-owner", "email": "owner@example.test", "role": "owner"})
        status, payload, _ = self.request("/v1/observability/alerts", session=owner)
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["service"], "research-os-api")
        alerts = payload["alerts"]
        self.assertIn(alerts["status"], {"ok", "firing", "unknown"})
        self.assertLessEqual(len(alerts["rules"]), 20)
        by_id = {rule["rule_id"]: rule for rule in alerts["rules"]}
        self.assertEqual(by_id["api_5xx_errors"]["status"], "firing")
        self.assertIn("delivery", alerts)
        self.assertFalse(alerts["delivery"]["configured"])
        serialized = json.dumps(payload)
        self.assertNotIn("owner@example.test", serialized)
        self.assertNotIn("alerts-owner", serialized)


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.request import urlopen
from unittest.mock import patch

API_ROOT = Path(__file__).resolve().parent
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))
import server


class PackageControlHttpTests(unittest.TestCase):
    def setUp(self):
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.ResearchOSHandler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.httpd.server_port}"

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=3)

    def test_package_inventory_endpoint_is_read_only_and_secret_safe(self):
        with urlopen(self.base + "/v1/control-center/packages", timeout=3) as response:
            payload = json.loads(response.read().decode("utf-8"))
            self.assertEqual(200, response.status)
        self.assertEqual("read_only_inventory", payload["authority"])
        self.assertFalse(payload["execution_enabled"])
        self.assertGreater(payload["count"], 0)
        worker = next(item for item in payload["packages"] if item["id"] == "worker.queue")
        binding = next(item for item in worker["function_bindings"] if item["function_id"] == "job.lease.recover")
        self.assertEqual("EXECUTABLE_VERIFIED", binding["status"])
        self.assertEqual("POST", binding["method"])
        self.assertIn("recover_expired_lease", binding["executor"])
        for package in payload["packages"]:
            self.assertNotIn("api_secret", package)
            self.assertNotIn("client_secret", package)

    def test_provider_status_endpoint_reports_configured_fallback_without_secrets(self):
        with patch.dict(os.environ, {}, clear=True):
            with urlopen(self.base + "/v1/ai/connections", timeout=3) as response:
                empty = json.loads(response.read().decode("utf-8"))
        openai = next(item for item in empty["providers"] if item["provider"] == "openai")
        self.assertFalse(openai["api_fallback_available"])
        self.assertNotIn("api_key", str(empty))
        self.assertNotIn("RESEARCH_OS_GEMINI_API_KEY", str(empty))

        with patch.dict(
            os.environ,
            {
                "RESEARCH_OS_GEMINI_API_KEY": "test-secret-never-returned",
                "RESEARCH_OS_GEMINI_MODEL": "gemini-test",
            },
            clear=True,
        ):
            with urlopen(self.base + "/v1/ai/connections", timeout=3) as response:
                configured = json.loads(response.read().decode("utf-8"))
        gemini = next(item for item in configured["providers"] if item["provider"] == "gemini")
        self.assertTrue(gemini["api_fallback_available"])
        self.assertTrue(gemini["credential_configured"])
        self.assertEqual("CONFIGURED", gemini["state"])
        self.assertNotIn("test-secret-never-returned", json.dumps(configured))
        self.assertFalse(gemini["secret_exposed"])

    def test_package_control_script_passes_node_syntax_check(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js is not installed in this test environment")
        script = API_ROOT.parents[1] / "apps" / "research_os_web" / "package-control.js"
        result = subprocess.run(
            [node, "--check", str(script)],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)

    def test_read_only_function_runner_dom_harness(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js is not installed in this test environment")
        harness = API_ROOT / "test_package_control_browser.js"
        script = API_ROOT.parents[1] / "apps" / "research_os_web" / "package-control.js"
        result = subprocess.run(
            [node, str(harness), str(script)],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertIn("DOM harness: PASS", result.stdout)

    def test_package_control_page_and_script_are_served(self):
        with urlopen(self.base + "/packages", timeout=3) as response:
            page = response.read().decode("utf-8")
            self.assertEqual(200, response.status)
        self.assertIn("Package & Function Control", page)
        self.assertIn("LIMITED PREVIEW + EXPLICIT CONFIRM", page)
        self.assertIn("UNKNOWN FUNCTIONS HAVE NO EXECUTOR", page)
        with urlopen(self.base + "/package-control.js", timeout=3) as response:
            script = response.read().decode("utf-8")
            self.assertEqual(200, response.status)
        self.assertIn("execution_enabled", script)
        self.assertIn('fetch("/v1/control-center/packages"', script)
        self.assertIn("Executor binding", script)
        self.assertIn("NOT_REGISTERED", script)
        self.assertIn("NOT_BOUND", script)
        self.assertIn("binding.route", script)
        self.assertIn("Function-level test evidence", script)
        self.assertIn("READ_ONLY_EXECUTORS", script)
        self.assertIn("runReadOnlyFunction", script)
        self.assertIn("JOB_STATUS_FILTERS", script)
        self.assertIn("Filter by job status", script)
        self.assertIn("&status=", script)
        self.assertIn("metrics.read", script)
        self.assertIn("/v1/observability/metrics", script)
        self.assertIn('credentials:"same-origin"', script)
        self.assertIn('method:"GET"', script)
        self.assertIn('"[REDACTED]"', script)
        self.assertIn("function-result", script)
        self.assertIn("job.lease.recover.preview", script)
        self.assertIn('"provider.catalog": () => "/v1/providers"', script)
        self.assertIn('"provider.status": () => "/v1/ai/connections"', script)
        self.assertIn('path !== "/v1/ai/connections"', script)
        self.assertIn('path !== "/v1/providers"', script)
        self.assertIn('"session.status": () => "/v1/auth/status"', script)
        self.assertIn('path !== "/v1/auth/status"', script)
        self.assertIn('"audit.query": () => "/v1/control-center/audits?limit=50"', script)
        self.assertIn('path !== "/v1/control-center/audits?limit=50"', script)
        self.assertIn('"project.read": () => "/v1/projects"', script)
        self.assertIn('path !== "/v1/projects"', script)
        self.assertIn('"health.read": () => "/health"', script)
        self.assertIn('"workspace.list": () => "/v2/workspaces"', script)
        self.assertIn('"knowledge.search": (_jobId, _status, workspaceId, query)', script)
        self.assertIn('Workspace ID for knowledge search', script)
        self.assertIn('Knowledge search query', script)
        self.assertIn('path === "/v2/workspaces"', script)
        self.assertIn('path !== "/health"', script)
        self.assertIn('"api.metadata.read": () => "/platform/v1/apis"', script)
        self.assertIn('path !== "/platform/v1/apis"', script)
        self.assertIn("/lease/recover/preview", script)
        self.assertIn("MUTATION CONTROL", script)
        self.assertIn("Confirm recovery — mark FAILED", script)
        self.assertIn("Preview หมดอายุหรือสถานะเปลี่ยนแล้ว", script)
        self.assertIn("ผลการยืนยันยังไม่แน่ชัด", script)
        self.assertIn("AbortController", script)
        self.assertIn("request timed out after 15 seconds", script)
        self.assertIn('cache:"no-store"', script)
        self.assertIn('content-type', script)
        self.assertIn("A-Za-z0-9._:-", script)
        self.assertIn("READ-ONLY REQUESTS ONLY", script)


if __name__ == "__main__":
    unittest.main()

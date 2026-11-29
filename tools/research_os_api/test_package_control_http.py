from __future__ import annotations

import json
import sys
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.request import urlopen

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
        for package in payload["packages"]:
            self.assertNotIn("api_secret", package)
            self.assertNotIn("client_secret", package)

    def test_package_control_page_and_script_are_served(self):
        with urlopen(self.base + "/packages", timeout=3) as response:
            page = response.read().decode("utf-8")
            self.assertEqual(200, response.status)
        self.assertIn("Package & Function Control", page)
        with urlopen(self.base + "/package-control.js", timeout=3) as response:
            script = response.read().decode("utf-8")
            self.assertEqual(200, response.status)
        self.assertIn("execution_enabled", script)
        self.assertIn('fetch("/v1/control-center/packages"', script)
        self.assertIn("Executor binding", script)
        self.assertIn("NOT_REGISTERED", script)
        self.assertIn("NOT_BOUND", script)


if __name__ == "__main__":
    unittest.main()

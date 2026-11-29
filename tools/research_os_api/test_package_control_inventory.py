from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

try:
    from .package_control_inventory import load_package_inventory
except ImportError:
    from package_control_inventory import load_package_inventory


class PackageControlInventoryTests(unittest.TestCase):
    def write_inventory(self, root, packages):
        path = Path(root) / "inventory.json"
        path.write_text(json.dumps({"schema_version": "1.0", "packages": packages}), encoding="utf-8")
        return path

    def test_inventory_is_read_only_and_projects_allowlisted_fields(self):
        with tempfile.TemporaryDirectory() as temp:
            path = self.write_inventory(temp, [{
                "id": "demo.package", "name": "Demo", "surface": "web",
                "page_status": "EXISTING_PARTIAL", "function_status": "PARTIAL",
                "functions": ["inspect"], "gaps": ["executor"], "tests": [],
                "risk": "LOW", "api_secret": "must-not-leak",
                "function_bindings": [{"function_id": "inspect", "status": "EXECUTABLE_VERIFIED",
                    "method": "GET", "route": "/safe", "executor": "Safe.read",
                    "tests": ["test_safe"], "api_secret": "must-not-leak"}],
            }])
            result = load_package_inventory(path)
            self.assertFalse(result["execution_enabled"])
            self.assertEqual("read_only_inventory", result["authority"])
            self.assertNotIn("api_secret", result["packages"][0])
            binding = result["packages"][0]["function_bindings"][0]
            self.assertEqual("EXECUTABLE_VERIFIED", binding["status"])
            self.assertNotIn("api_secret", binding)

    def test_duplicate_ids_fail_closed(self):
        with tempfile.TemporaryDirectory() as temp:
            package = {"id": "same", "function_status": "PARTIAL",
                       "functions": [], "gaps": [], "tests": []}
            path = self.write_inventory(temp, [package, package])
            with self.assertRaisesRegex(RuntimeError, "duplicate"):
                load_package_inventory(path)

    def test_unknown_execution_state_fails_closed(self):
        with tempfile.TemporaryDirectory() as temp:
            path = self.write_inventory(temp, [{
                "id": "bad", "function_status": "READY",
                "functions": [], "gaps": [], "tests": [],
            }])
            with self.assertRaisesRegex(RuntimeError, "unsupported function status"):
                load_package_inventory(path)

    def test_function_binding_must_reference_a_known_function(self):
        with tempfile.TemporaryDirectory() as temp:
            path = self.write_inventory(temp, [{
                "id": "demo", "function_status": "PARTIAL",
                "functions": ["inspect"], "gaps": [], "tests": [],
                "function_bindings": [{"function_id": "unknown", "status": "PARTIAL", "tests": []}],
            }])
            with self.assertRaisesRegex(RuntimeError, "unknown function binding"):
                load_package_inventory(path)

    def test_malformed_inventory_fails_closed(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "inventory.json"
            path.write_text("{broken", encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "unavailable or invalid"):
                load_package_inventory(path)


if __name__ == "__main__":
    unittest.main()

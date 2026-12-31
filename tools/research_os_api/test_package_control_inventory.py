from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

try:
    from .package_control_inventory import ALLOWED_FUNCTION_STATES, load_package_inventory
except ImportError:
    from package_control_inventory import ALLOWED_FUNCTION_STATES, load_package_inventory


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

    def test_unhashable_package_state_fails_closed_without_type_error(self):
        with tempfile.TemporaryDirectory() as temp:
            path = self.write_inventory(temp, [{
                "id": "bad", "function_status": ["READY"],
                "functions": [], "gaps": [], "tests": [],
            }])
            with self.assertRaisesRegex(RuntimeError, "unsupported function status"):
                load_package_inventory(path)

    def test_control_contract_is_allowlisted_and_validated(self):
        with tempfile.TemporaryDirectory() as temp:
            path = self.write_inventory(temp, [])
            payload = json.loads(path.read_text(encoding="utf-8"))
            payload["control_contract"] = {
                "package_page": ["overview", "runtime"],
                "safety": ["execution_disabled", "secret_safe_projection"],
                "secret_material": ["must-not-leak"],
            }
            path.write_text(json.dumps(payload), encoding="utf-8")
            result = load_package_inventory(path)
            self.assertEqual(["overview", "runtime"], result["control_contract"]["package_page"])
            self.assertEqual(["execution_disabled", "secret_safe_projection"], result["control_contract"]["safety"])
            self.assertNotIn("secret_material", result["control_contract"])

    def test_malformed_control_contract_fails_closed(self):
        with tempfile.TemporaryDirectory() as temp:
            path = self.write_inventory(temp, [])
            payload = json.loads(path.read_text(encoding="utf-8"))
            payload["control_contract"] = {"package_page": {"secret": "value"}}
            path.write_text(json.dumps(payload), encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "contract package_page is invalid"):
                load_package_inventory(path)

    def test_binding_metadata_must_be_bounded_strings(self):
        with tempfile.TemporaryDirectory() as temp:
            path = self.write_inventory(temp, [{
                "id": "demo", "function_status": "PARTIAL",
                "functions": ["inspect"], "gaps": [], "tests": [],
                "function_bindings": [{
                    "function_id": "inspect", "status": "PARTIAL",
                    "executor": {"secret": "must-not-leak"}, "tests": [],
                }],
            }])
            with self.assertRaisesRegex(RuntimeError, "invalid executor"):
                load_package_inventory(path)

    def test_malformed_inventory_fails_closed(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "inventory.json"
            path.write_text("{broken", encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "unavailable or invalid"):
                load_package_inventory(path)

    def test_every_declared_function_has_a_disposition_and_source_reference(self):
        inventory = load_package_inventory()
        self.assertEqual(18, inventory["count"])
        declared = 0
        for package in inventory["packages"]:
            bindings = package.get("function_bindings", [])
            binding_ids = [binding["function_id"] for binding in bindings]
            self.assertEqual(len(binding_ids), len(set(binding_ids)), package["id"])
            self.assertEqual(set(package["functions"]), set(binding_ids), package["id"])
            for binding in bindings:
                declared += 1
                self.assertIn(binding["status"], ALLOWED_FUNCTION_STATES, binding)
                self.assertTrue(str(binding.get("executor", "")).strip(), binding)
                source_reference = " ".join(
                    str(binding.get(field, ""))
                    for field in ("executor", "route", "method")
                )
                self.assertTrue(
                    any(
                        token in source_reference
                        for token in (".py", ".ps1", ".yml", ".dart", "/", "::", "NOT_REGISTERED")
                    ),
                    binding,
                )
                self.assertIsInstance(binding.get("tests"), list, binding)
        self.assertEqual(76, declared)


if __name__ == "__main__":
    unittest.main()

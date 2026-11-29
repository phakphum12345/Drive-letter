from __future__ import annotations

import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MATRIX = ROOT / "current" / "PACKAGE_FUNCTION_CONTROL_SURFACE.json"


class PackageFunctionControlSurfaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.matrix = json.loads(MATRIX.read_text(encoding="utf-8"))

    def test_package_ids_are_unique_and_complete(self):
        packages = self.matrix["packages"]
        ids = [item["id"] for item in packages]
        self.assertGreaterEqual(len(ids), 15)
        self.assertEqual(len(ids), len(set(ids)))
        for item in packages:
            self.assertTrue(item["name"])
            self.assertTrue(item["surface"])
            self.assertTrue(item["page_status"])
            self.assertTrue(item["function_status"])
            self.assertIsInstance(item["functions"], list)
            self.assertIsInstance(item["gaps"], list)

    def test_missing_executor_is_never_described_as_executable(self):
        for item in self.matrix["packages"]:
            if item["function_status"] == "MISSING_EXECUTOR":
                self.assertTrue(item["gaps"])
                self.assertNotEqual(item["page_status"], "EXECUTABLE_VERIFIED")

    def test_owner_friend_remains_a_separate_protected_boundary(self):
        owner = next(item for item in self.matrix["packages"] if item["id"] == "owner.friend")
        self.assertEqual(owner["surface"], "owner_boundary")
        self.assertEqual(owner["function_status"], "BLOCKED_EXTERNAL")
        self.assertIn("separate", owner["page_status"].lower())

    def test_critical_external_dependencies_are_not_claimed_as_pass(self):
        for item in self.matrix["packages"]:
            if item["risk"] == "CRITICAL" and item["function_status"] != "EXECUTABLE_VERIFIED":
                self.assertTrue(item["gaps"])

    def test_required_gates_include_exact_sha_and_security(self):
        self.assertIn("exact_sha_ci", self.matrix["required_gates"])
        self.assertIn("security_audit", self.matrix["required_gates"])
        self.assertIn("evidence_artifact", self.matrix["required_gates"])


if __name__ == "__main__":
    unittest.main()

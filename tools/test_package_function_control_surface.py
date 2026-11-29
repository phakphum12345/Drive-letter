from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MATRIX = ROOT / "current" / "PACKAGE_FUNCTION_CONTROL_SURFACE.json"
READINESS = ROOT / "docs" / "FINAL_E2E_RELEASE_READINESS_REPORT.md"
GAPS = ROOT / "docs" / "FINAL_REMAINING_GAP_REGISTER.md"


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

    def test_every_verified_binding_has_a_complete_execution_contract(self):
        required = {
            "function_id", "status", "method", "route", "executor",
            "authorization", "input_schema", "output_schema", "approval",
            "timeout_retry", "audit", "tests",
        }
        for package in self.matrix["packages"]:
            declared = set(package["functions"])
            seen = set()
            for binding in package.get("function_bindings", []):
                function_id = binding.get("function_id")
                self.assertIn(function_id, declared, package["id"])
                self.assertNotIn(function_id, seen, package["id"])
                seen.add(function_id)
                if binding.get("status") == "EXECUTABLE_VERIFIED":
                    self.assertTrue(required.issubset(binding), (package["id"], function_id))
                    for field in required - {"tests"}:
                        self.assertTrue(binding[field], (package["id"], function_id, field))
                    self.assertIsInstance(binding["tests"], list)
                    self.assertTrue(binding["tests"], (package["id"], function_id, "tests"))

    def test_readiness_report_counts_match_the_machine_inventory(self):
        packages = self.matrix["packages"]
        package_count = len(packages)
        function_count = sum(len(item["functions"]) for item in packages)
        binding_count = sum(
            1
            for item in packages
            for binding in item.get("function_bindings", [])
            if binding.get("status") == "EXECUTABLE_VERIFIED"
        )
        partial_count = sum(
            1
            for item in packages
            for binding in item.get("function_bindings", [])
            if binding.get("status") == "PARTIAL"
        )
        unbound_count = function_count - binding_count - partial_count
        report = READINESS.read_text(encoding="utf-8")
        self.assertRegex(
            report,
            rf"{package_count} packages and {function_count} declared functions",
        )
        self.assertRegex(
            report,
            rf"{binding_count} functions? across \d+ packages? have verified executor bindings",
        )
        self.assertRegex(report, rf"{partial_count} source-backed partial bindings?")
        self.assertRegex(report, rf"{unbound_count} functions have no verified executor binding")
        self.assertIn("NOT_READY_FOR_PRODUCTION", report)
        self.assertNotIn("FULL_E2E_PASS", report)

    def test_external_release_gaps_remain_explicit(self):
        gaps = GAPS.read_text(encoding="utf-8")
        self.assertIn("NOT_READY_FOR_PRODUCTION", gaps)
        for required in (
            "Hosted durable database and volume",
            "Live identity and tenant isolation",
            "Worker/Windows Agent deployment",
            "Production observability",
            "Full user journey",
        ):
            self.assertIn(required, gaps)


    def test_workspace_routes_have_verified_owner_scope_audit_and_read_only_inspector(self):
        package = next(item for item in self.matrix["packages"] if item["id"] == "projects.files")
        bindings = {item["function_id"]: item for item in package.get("function_bindings", [])}
        for function_id in ("workspace.list", "knowledge.search"):
            binding = bindings[function_id]
            self.assertEqual(binding["status"], "EXECUTABLE_VERIFIED")
            self.assertIn("verified principal.user_id", binding["authorization"].lower())
            self.assertIn("workspace.access", binding["audit"])
            self.assertTrue(binding["tests"])
        ui = (ROOT / "apps" / "research_os_web" / "package-control.js").read_text(encoding="utf-8")
        self.assertIn('"workspace.list":', ui)
        self.assertIn('"knowledge.search":', ui)
        self.assertIn('path === "/v2/workspaces"', ui)
        self.assertIn("Workspace ID for knowledge search", ui)
        self.assertIn("Knowledge search query", ui)
        self.assertTrue(any("Runtime log retention" in gap for gap in package["gaps"]))

    def test_api_key_lifecycle_remains_partial_until_cross_store_atomicity(self):
        package = next(item for item in self.matrix["packages"] if item["id"] == "api.management")
        binding = next(item for item in package["function_bindings"] if item["function_id"] == "api_key.lifecycle")
        self.assertEqual(binding["status"], "PARTIAL")
        self.assertIn("not atomic", binding["audit"].lower())
        self.assertIn("no Function Inspector mutation control", binding["gap"])



if __name__ == "__main__":
    unittest.main()

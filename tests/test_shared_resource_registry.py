from __future__ import annotations

import copy
import unittest
from pathlib import Path

from tools.validate_shared_resource_registry import (
    load_registry,
    validate_registry,
    validate_registry_data,
)


class SharedResourceRegistryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(__file__).parents[1]
        self.data = load_registry(self.root)

    def test_repository_registry_is_complete_and_valid(self) -> None:
        result = validate_registry(self.root)
        self.assertEqual(result["status"], "PASS", result["errors"])
        self.assertEqual(result["resource_count"], 16)
        self.assertEqual(result["capability_count"], 16)
        self.assertEqual(result["app_shell_count"], 7)

    def test_missing_owner_field_fails_closed(self) -> None:
        data = copy.deepcopy(self.data)
        del data["resources"][0]["canonical_interface"]
        errors = validate_registry_data(data, self.root)["errors"]
        self.assertTrue(any("canonical_interface" in error for error in errors), errors)

    def test_capability_matrix_must_cover_every_resource(self) -> None:
        data = copy.deepcopy(self.data)
        data["capability_matrix"] = data["capability_matrix"][:-1]
        errors = validate_registry_data(data, self.root)["errors"]
        self.assertTrue(any("capability_matrix must cover every resource" in error for error in errors), errors)

    def test_private_friend_cloud_capability_cannot_be_enabled(self) -> None:
        data = copy.deepcopy(self.data)
        for entry in data["capability_matrix"]:
            if entry["resource_id"] == "owner_friend_runtime":
                entry["cloud"]["status"] = "supported"
        errors = validate_registry_data(data, self.root)["errors"]
        self.assertTrue(any("owner_friend_runtime.cloud must be disabled" in error for error in errors), errors)

    def test_missing_app_shell_role_or_contract_fails(self) -> None:
        data = copy.deepcopy(self.data)
        data["app_shells"][0]["role"] = "copy"
        data["app_shells"][0]["route_contract"] = "apps/research_os_flutter/lib/missing.dart"
        errors = validate_registry_data(data, self.root)["errors"]
        self.assertTrue(any(".role is invalid" in error for error in errors), errors)
        self.assertTrue(any("route_contract path missing" in error for error in errors), errors)

    def test_migration_plan_cannot_delete_history(self) -> None:
        data = copy.deepcopy(self.data)
        data["migration_plan"][0]["deletes_history"] = True
        errors = validate_registry_data(data, self.root)["errors"]
        self.assertTrue(any("deletes_history must be false" in error for error in errors), errors)

    def test_architecture_contract_and_registry_shells_agree(self) -> None:
        data = copy.deepcopy(self.data)
        data["app_shells"] = [s for s in data["app_shells"] if s["path"] != "v3/flutter_app"]
        errors = validate_registry_data(data, self.root)["errors"]
        self.assertTrue(any("missing required app shells" in error for error in errors), errors)


if __name__ == "__main__":
    unittest.main()

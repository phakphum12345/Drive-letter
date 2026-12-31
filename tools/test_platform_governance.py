import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class PlatformGovernanceTests(unittest.TestCase):
    def test_contract_is_active_and_fail_closed(self):
        contract = json.loads((ROOT / "current/RESEARCH_OS_PLATFORM_GOVERNANCE_CONTRACT.json").read_text(encoding="utf-8"))
        self.assertEqual(contract["status"], "ACTIVE")
        self.assertEqual(contract["authority"]["release_authority"], "FINAL_GATE")
        self.assertFalse(contract["authority"]["may_release"])
        self.assertTrue(contract["authority"]["must_not_create_duplicate_authority"])
        self.assertTrue(contract["evidence_coverage"]["unknown_is_not_pass"])

    def test_validator_passes_against_canonical_sources(self):
        result = subprocess.run([sys.executable, "tools/validate_platform_governance.py"], cwd=ROOT, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("RESEARCH_OS_PLATFORM_GOVERNANCE=PASS", result.stdout)

    def test_navigation_count_is_derived_not_hardcoded(self):
        source = (ROOT / "tools/validate_platform_governance.py").read_text(encoding="utf-8")
        self.assertNotIn("expected_destination_count", source)
        self.assertNotIn("range(17)", source)
        self.assertNotIn("range(18)", source)

    def test_governance_lifecycle_register_validates(self):
        from tools.governance_lifecycle_register import validate_governance_lifecycle
        self.assertEqual(validate_governance_lifecycle(ROOT), [])

    def test_governance_lifecycle_rejects_unsafe_claims(self):
        import copy
        from tools.governance_lifecycle_register import load_register, validate_register
        data = copy.deepcopy(load_register(ROOT))
        data["analytics"]["data_minimization"]["prohibited_fields"] = [
            f for f in data["analytics"]["data_minimization"]["prohibited_fields"] if f != "raw_prompt"
        ]
        failures = validate_register(data, ROOT)
        self.assertIn("analytics:prohibited_fields_missing:raw_prompt", failures)
        data = copy.deepcopy(load_register(ROOT))
        data["continuity"]["objectives"].update({"measured": True, "values": {"rpo_minutes": 0}})
        failures = validate_register(data, ROOT)
        self.assertTrue(any("measured_without_evidence" in f for f in failures), failures)
        data = copy.deepcopy(load_register(ROOT))
        for store in data["privacy_by_design"]["data_classification_retention_matrix"]:
            if store["store_id"] == "oauth_state_tokens":
                store["backup_inclusion"] = "INCLUDED"
                store["exclude_from_generic_unencrypted_backup"] = False
        failures = validate_register(data, ROOT)
        self.assertTrue(any("secret_not_excluded_from_generic_backup" in f for f in failures), failures)
        data = copy.deepcopy(load_register(ROOT))
        data["standards_mapping"][0]["conformance_claim"] = "CERTIFIED"
        failures = validate_register(data, ROOT)
        self.assertTrue(any("conformance_claim" in f for f in failures), failures)
        data = copy.deepcopy(load_register(ROOT))
        data["retirement"]["preserve_user_data"] = False
        failures = validate_register(data, ROOT)
        self.assertIn("retirement:preserve_user_data", failures)

    def test_governance_lifecycle_document_matches_register(self):
        from tools.governance_lifecycle_register import DOC_PATH, load_register, render_markdown
        expected = render_markdown(load_register(ROOT))
        actual = (ROOT / DOC_PATH).read_text(encoding="utf-8").replace("\r\n", "\n")
        self.assertEqual(actual, expected)


if __name__ == "__main__":
    unittest.main()

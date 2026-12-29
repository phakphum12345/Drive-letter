"""Contract tests for exact-SHA Flutter scope classification and conditional validation."""
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "research-os-final-gate.yml"
RESEARCH_GATE_WORKFLOW = ROOT / ".github" / "workflows" / "research-os-gate.yml"
RESEARCH_CI_WORKFLOW = ROOT / ".github" / "workflows" / "research-os-ci.yml"
VERIFIER = ROOT / "tools" / "aeos" / "verify_pr_checks.py"


class FinalGateFlutterScopeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workflow = WORKFLOW.read_text(encoding="utf-8")
        cls.research_gate = RESEARCH_GATE_WORKFLOW.read_text(encoding="utf-8")
        cls.research_ci = RESEARCH_CI_WORKFLOW.read_text(encoding="utf-8")
        cls.verifier = VERIFIER.read_text(encoding="utf-8")
        start = cls.workflow.index("  detect-flutter-scope:\n")
        end = cls.workflow.index("  python-gate:\n", start)
        cls.scope_job = cls.workflow[start:end]
        start = cls.workflow.index("  flutter-gate:\n")
        end = cls.workflow.index("  source_integrity:\n", start)
        cls.flutter_job = cls.workflow[start:end]

    def test_scope_detector_covers_authoritative_flutter_inputs(self):
        self.assertIn("tools/aeos/(verify_pr_checks|test_verify_pr_checks)", self.workflow)
        self.assertIn("v3/flutter_app/", self.workflow)
        self.assertIn("packages/research_os_contracts/", self.workflow)
        self.assertIn(".github/actions/flutter-setup/", self.workflow)
        self.assertIn("research-os-final-gate|v3-candidate|v3-clean-core", self.workflow)

    def test_scope_classifier_records_relevance_without_waiving_validation(self):
        self.assertIn("name: Classify legacy Flutter Windows scope", self.scope_job)
        self.assertIn("outputs:", self.scope_job)
        self.assertIn("run_flutter:", self.scope_job)
        self.assertIn("LEGACY_FLUTTER_WINDOWS=SCOPE_NOT_RELEVANT_BUT_VALIDATED", self.scope_job)
        self.assertNotIn("SKIP_LEGACY_FLUTTER:", self.scope_job)
        self.assertNotIn("SKIPPED_BY_MANUAL_INPUT", self.scope_job)
        self.assertNotIn("SCOPE_WAIVER=VERIFIED", self.scope_job)

    def test_flutter_job_runs_after_scope_classification_even_when_scope_is_not_relevant(self):
        header = self.flutter_job.split("    steps:\n", 1)[0]
        self.assertIn("needs: [detect-flutter-scope, python-gate]", header)
        self.assertIn("needs.detect-flutter-scope.result == 'success'", header)
        self.assertNotIn("outputs.run_flutter == 'true'", header)

    def test_apple_validation_runs_only_for_explicitly_relevant_scope(self):
        start = self.research_gate.index("  apple-quality:\n")
        end = self.research_gate.index("  gate:\n", start)
        apple_job = self.research_gate[start:end]
        header = apple_job.split("    steps:\n", 1)[0]
        self.assertIn("needs: [python-quality, detect-apple-scope]", header)
        self.assertIn("needs.detect-apple-scope.result == 'success'", header)
        self.assertIn("needs.detect-apple-scope.outputs.run_apple == 'true'", header)
        self.assertIn("needs.python-quality.result == 'success'", header)

        gate_start = self.research_gate.index("  gate:\n")
        gate = self.research_gate[gate_start:]
        self.assertIn('apple_scope="${{ needs.detect-apple-scope.outputs.run_apple }}"', gate)
        self.assertIn('apple_result="${{ needs.apple-quality.result }}"', gate)
        self.assertIn('if [[ "$apple_scope" == "true" ]]; then', gate)
        self.assertIn('test "$apple_result" = success', gate)
        self.assertIn('elif [[ "$apple_scope" == "false" ]]; then', gate)
        self.assertIn('test "$apple_result" = skipped', gate)
        self.assertIn("Apple scope is missing or unknown", gate)
        self.assertIn("cancelled/abandoned/unknown must never be accepted", gate)
        self.assertNotIn('test "${{ needs.apple-quality.result }}" = success', gate)

    def test_image_publish_policy_job_finishes_without_publishing_pull_requests(self):
        start = self.research_ci.index("  push-image:\n")
        push_job = self.research_ci[start:]
        header = push_job.split("    steps:\n", 1)[0]
        self.assertIn("needs.build-and-test-image.result == 'success'", header)
        self.assertIn("needs.registry-credentials.result == 'success'", header)
        self.assertIn("if: ${{ github.event_name == 'pull_request' }}", push_job)
        self.assertIn("IMAGE_PUBLISH=NOT_APPLICABLE_FOR_PULL_REQUEST", push_job)

        publish_guard = "if: ${{ github.event_name == 'push' && needs.registry-credentials.outputs.available == 'true' }}"
        login_start = push_job.index("      - name: Log in to registry")
        publish_start = push_job.index("      - name: Build and push image")
        login_block = push_job[login_start:publish_start]
        publish_block = push_job[publish_start:]
        self.assertIn(publish_guard, login_block)
        self.assertIn(publish_guard, publish_block)
        self.assertIn("push: true", publish_block)

    def test_verifier_requires_trusted_exact_sha_scope_proof(self):
        self.assertIn("def prove_flutter_scope_skip(", self.verifier)
        self.assertIn('run.get("path") != ".github/workflows/research-os-final-gate.yml"', self.verifier)
        self.assertIn('run.get("head_sha") != expected_head_sha', self.verifier)
        self.assertIn('head.get("sha") != expected_head_sha', self.verifier)
        self.assertIn("all PR files are outside Flutter validation scope", self.verifier)
        self.assertIn("check_run+exact_scope_evidence", self.verifier)

    def test_contract_test_is_wired_into_final_gate(self):
        self.assertIn("python tools/aeos/test_final_gate_flutter_scope.py", self.workflow)


if __name__ == "__main__":
    unittest.main()

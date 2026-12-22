import unittest
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from unittest.mock import patch

MODULE_PATH = Path(__file__).with_name("verify_pr_checks.py")
SPEC = spec_from_file_location("verify_pr_checks", MODULE_PATH)
VERIFY_PR_CHECKS = module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(VERIFY_PR_CHECKS)

classify = VERIFY_PR_CHECKS.classify
normalize_check_run = VERIFY_PR_CHECKS.normalize_check_run
normalize_status_context = VERIFY_PR_CHECKS.normalize_status_context
poll_interval = VERIFY_PR_CHECKS.poll_interval
prove_pages_deploy_skip = VERIFY_PR_CHECKS.prove_pages_deploy_skip
current_pr_head = VERIFY_PR_CHECKS.current_pr_head


class VerifyPrChecksTests(unittest.TestCase):
    def test_self_check_run_is_excluded_by_run_url(self):
        self.assertIsNone(normalize_check_run({"name":"comprehensive-review","status":"in_progress","details_url":"https://github.com/o/r/actions/runs/123/job/456"}, "123"))

    def test_self_check_run_is_excluded_by_plain_run_url(self):
        self.assertIsNone(normalize_check_run({"name":"comprehensive-review","status":"completed","conclusion":"success","details_url":"https://github.com/o/r/actions/runs/123"}, "123"))

    def test_prior_aggregator_failure_is_not_external_ci_evidence(self):
        self.assertIsNone(normalize_check_run({"name":"comprehensive-review","status":"completed","conclusion":"failure","details_url":"https://github.com/o/r/actions/runs/999/job/1"}, "123"))

    def test_aggregator_status_context_is_excluded_across_run_ids(self):
        self.assertIsNone(normalize_status_context({"context":"AEOS One-Shot Comprehensive Review","state":"failure","target_url":"https://github.com/o/r/actions/runs/999"}, "123"))

    def test_apple_xcode_skip_is_not_applicable_only_with_exact_scope_evidence(self):
        check = {
            "name": "Flutter macOS and iOS Xcode Recon Build",
            "status": "completed",
            "conclusion": "skipped",
            "head_sha": "abc123",
            "details_url": "https://github.com/o/r/actions/runs/456/job/789",
        }
        normalized = normalize_check_run(check, "999")
        with (
            patch.object(VERIFY_PR_CHECKS, "request_json", side_effect=[
                ({"name":"Research OS Gate","path":".github/workflows/research-os-gate.yml",
                  "event":"pull_request","head_sha":"abc123","status":"completed","conclusion":"success"}, {}),
                ({"run_id":456,"name":"Flutter macOS and iOS Xcode Recon Build",
                  "status":"completed","conclusion":"skipped"}, {}),
                ({"head":{"sha":"abc123"},"base":{"sha":"base456"}}, {}),
            ]),
            patch.object(VERIFY_PR_CHECKS, "paginate", return_value=[{
                "name":"Decide whether Apple platform validation is relevant",
                "run_id":456,"status":"completed","conclusion":"success",
            }]),
            patch.object(VERIFY_PR_CHECKS, "paginate_array", return_value=[
                {"filename":"owner_special/research_os_friend/providers.py"},
                {"filename":"tools/aeos/verify_pr_checks.py"},
            ]),
        ):
            result = VERIFY_PR_CHECKS.prove_apple_scope_skip(check, normalized, "o/r", "36", "abc123")
        self.assertEqual(result["bucket"], "not_applicable")
        self.assertEqual(result["source"], "check_run+exact_apple_scope_evidence")
        self.assertIn("Apple scope detector passed", result["reason_code"])

    def test_apple_xcode_skip_rejects_scope_job_from_another_run(self):
        check = {
            "name": "Flutter macOS and iOS Xcode Recon Build",
            "status": "completed",
            "conclusion": "skipped",
            "head_sha": "abc123",
            "details_url": "https://github.com/o/r/actions/runs/456/job/789",
        }
        normalized = VERIFY_PR_CHECKS.normalize_check_run(check, "999")
        with (
            patch.object(VERIFY_PR_CHECKS, "request_json", side_effect=[
                ({"name":"Research OS Gate","path":".github/workflows/research-os-gate.yml",
                  "event":"pull_request","head_sha":"abc123","status":"completed","conclusion":"success"}, {}),
                ({"run_id":456,"name":"Flutter macOS and iOS Xcode Recon Build",
                  "status":"completed","conclusion":"skipped"}, {}),
                ({"head":{"sha":"abc123"},"base":{"sha":"base456"}}, {}),
            ]),
            patch.object(VERIFY_PR_CHECKS, "paginate", return_value=[{
                "name":"Decide whether Apple platform validation is relevant",
                "run_id":457,"status":"completed","conclusion":"success",
            }]),
            patch.object(VERIFY_PR_CHECKS, "paginate_array", return_value=[
                {"filename":"owner_special/research_os_friend/providers.py"},
            ]),
        ):
            result = VERIFY_PR_CHECKS.prove_apple_scope_skip(check, normalized, "o/r", "36", "abc123")
        self.assertEqual(result["bucket"], "unproven")

    def test_apple_xcode_skip_with_flutter_change_remains_unproven(self):
        check = {
            "name": "Flutter macOS and iOS Xcode Recon Build",
            "status": "completed",
            "conclusion": "skipped",
            "head_sha": "abc123",
            "details_url": "https://github.com/o/r/actions/runs/456/job/789",
        }
        normalized = normalize_check_run(check, "999")
        with (
            patch.object(VERIFY_PR_CHECKS, "request_json", side_effect=[
                ({"name":"Research OS Gate","path":".github/workflows/research-os-gate.yml",
                  "event":"pull_request","head_sha":"abc123","status":"completed","conclusion":"success"}, {}),
                ({"run_id":456,"name":"Flutter macOS and iOS Xcode Recon Build",
                  "status":"completed","conclusion":"skipped"}, {}),
                ({"head":{"sha":"abc123"},"base":{"sha":"base456"}}, {}),
            ]),
            patch.object(VERIFY_PR_CHECKS, "paginate", return_value=[{
                "name":"Decide whether Apple platform validation is relevant",
                "run_id":456,"status":"completed","conclusion":"success",
            }]),
            patch.object(VERIFY_PR_CHECKS, "paginate_array", return_value=[
                {"filename":"v3/flutter_app/lib/main.dart"},
            ]),
        ):
            result = VERIFY_PR_CHECKS.prove_apple_scope_skip(check, normalized, "o/r", "36", "abc123")
        self.assertEqual(result["bucket"], "unproven")

    def test_apple_xcode_skip_with_relevant_workflow_patch_remains_unproven(self):
        check = {
            "name": "Flutter macOS and iOS Xcode Recon Build",
            "status": "completed",
            "conclusion": "skipped",
            "head_sha": "abc123",
            "details_url": "https://github.com/o/r/actions/runs/456/job/789",
        }
        normalized = normalize_check_run(check, "999")
        with (
            patch.object(VERIFY_PR_CHECKS, "request_json", side_effect=[
                ({"name":"Research OS Gate","path":".github/workflows/research-os-gate.yml",
                  "event":"pull_request","head_sha":"abc123","status":"completed","conclusion":"success"}, {}),
                ({"run_id":456,"name":"Flutter macOS and iOS Xcode Recon Build",
                  "status":"completed","conclusion":"skipped"}, {}),
                ({"head":{"sha":"abc123"},"base":{"sha":"base456"}}, {}),
            ]),
            patch.object(VERIFY_PR_CHECKS, "paginate", return_value=[{
                "name":"Decide whether Apple platform validation is relevant",
                "run_id":456,"status":"completed","conclusion":"success",
            }]),
            patch.object(VERIFY_PR_CHECKS, "paginate_array", return_value=[
                {"filename":".github/workflows/research-os-gate.yml",
                 "patch":"@@ -1 +1 @@\n-runs-on: ubuntu-latest\n+runs-on: macos-latest"},
            ]),
        ):
            result = VERIFY_PR_CHECKS.prove_apple_scope_skip(check, normalized, "o/r", "36", "abc123")
        self.assertEqual(result["bucket"], "unproven")

    def test_apple_xcode_skip_without_exact_scope_detector_remains_unproven(self):
        check = {
            "name": "Flutter macOS and iOS Xcode Recon Build",
            "status": "completed",
            "conclusion": "skipped",
            "head_sha": "abc123",
            "details_url": "https://github.com/o/r/actions/runs/456/job/789",
        }
        normalized = normalize_check_run(check, "999")
        with (
            patch.object(VERIFY_PR_CHECKS, "request_json", side_effect=[
                ({"name":"Research OS Gate","path":".github/workflows/research-os-gate.yml",
                  "event":"pull_request","head_sha":"abc123","status":"completed","conclusion":"success"}, {}),
                ({"run_id":456,"name":"Flutter macOS and iOS Xcode Recon Build",
                  "status":"completed","conclusion":"skipped"}, {}),
                ({"head":{"sha":"abc123"},"base":{"sha":"base456"}}, {}),
            ]),
            patch.object(VERIFY_PR_CHECKS, "paginate", return_value=[{
                "name":"Decide whether Apple platform validation is relevant",
                "run_id":456,"head_sha":"abc123","status":"completed","conclusion":"failure",
            }]),
            patch.object(VERIFY_PR_CHECKS, "paginate_array", return_value=[
                {"filename":"owner_special/research_os_friend/providers.py"},
            ]),
        ):
            result = VERIFY_PR_CHECKS.prove_apple_scope_skip(check, normalized, "o/r", "36", "abc123")
        self.assertEqual(result["bucket"], "unproven")

    def test_scoped_skips_wait_for_parent_workflow_to_finish(self):
        cases = [
            (
                {"name":"Flutter macOS and iOS Xcode Recon Build","status":"completed","conclusion":"skipped",
                 "details_url":"https://github.com/o/r/actions/runs/456/job/789"},
                {"name":"Research OS Gate","path":".github/workflows/research-os-gate.yml",
                 "event":"pull_request","head_sha":"abc123","status":"in_progress","conclusion":None},
                VERIFY_PR_CHECKS.prove_apple_scope_skip,
            ),
            (
                {"name":"Flutter Windows build analyze test","status":"completed","conclusion":"skipped",
                 "details_url":"https://github.com/o/r/actions/runs/456/job/789"},
                {"name":"Research OS Final Gate","path":".github/workflows/research-os-final-gate.yml",
                 "event":"pull_request","head_sha":"abc123","status":"in_progress","conclusion":None},
                VERIFY_PR_CHECKS.prove_flutter_scope_skip,
            ),
            (
                {"name":"Deploy Research OS GitHub Pages","status":"completed","conclusion":"skipped",
                 "head_sha":"abc123","details_url":"https://github.com/o/r/actions/runs/456/job/789"},
                {"name":"Research OS GitHub Pages","path":".github/workflows/research-os-github-pages.yml",
                 "event":"pull_request","head_sha":"abc123","status":"in_progress","conclusion":None},
                prove_pages_deploy_skip,
            ),
        ]
        for check, run, prove in cases:
            with self.subTest(name=check["name"]), patch.object(
                VERIFY_PR_CHECKS, "request_json", return_value=(run, {})
            ):
                normalized = normalize_check_run(check, "999")
                result = prove(check, normalized, "o/r", "36", "abc123")
                self.assertEqual(result["bucket"], "pending")
                self.assertEqual(result["state"], "PARENT_WORKFLOW_IN_PROGRESS")
                self.assertEqual(result["reason_code"], "WAITING_FOR_PARENT_WORKFLOW_TERMINAL")
                pending, failed, unproven = classify([result])
                self.assertEqual(len(pending), 1)
                self.assertFalse(failed)
                self.assertFalse(unproven)

    def test_failed_parent_workflow_does_not_authorize_a_scoped_skip(self):
        check = {
            "name": "Flutter macOS and iOS Xcode Recon Build",
            "status": "completed",
            "conclusion": "skipped",
            "head_sha": "abc123",
            "details_url": "https://github.com/o/r/actions/runs/456/job/789",
        }
        normalized = normalize_check_run(check, "999")
        failed_run = {
            "name": "Research OS Gate",
            "path": ".github/workflows/research-os-gate.yml",
            "event": "pull_request",
            "head_sha": "abc123",
            "status": "completed",
            "conclusion": "failure",
        }
        with patch.object(VERIFY_PR_CHECKS, "request_json", return_value=(failed_run, {})):
            result = VERIFY_PR_CHECKS.prove_apple_scope_skip(check, normalized, "o/r", "36", "abc123")
        self.assertEqual(result["bucket"], "unproven")

    def test_skipped_check_run_is_unproven_not_passing(self):
        check = normalize_check_run({"name":"build-ios-unsigned-ipa","status":"completed","conclusion":"skipped","details_url":"https://github.com/o/r/actions/runs/999/job/1"}, "123")
        self.assertEqual(check["bucket"], "unproven")
        self.assertEqual(check["state"], "SKIPPED")

    def test_explicitly_non_applicable_push_image_skip_is_reasoned(self):
        check = normalize_check_run({"name":"push-image","status":"completed","conclusion":"skipped","details_url":"https://github.com/o/r/actions/runs/999/job/1"}, "123")
        self.assertEqual(check["bucket"], "not_applicable")
        self.assertIn("only on push", check["reason_code"])

    @patch.object(VERIFY_PR_CHECKS, "paginate_array", return_value=[{"filename":"tools/recover-research-os-runtime.ps1"}])
    @patch.object(VERIFY_PR_CHECKS, "paginate", return_value=[{
        "name":"Decide whether legacy Flutter Windows validation is relevant",
        "run_id":456,"conclusion":"success",
    }])
    @patch.object(VERIFY_PR_CHECKS, "request_json")
    def test_flutter_skip_is_not_applicable_only_with_exact_scope_evidence(self, request, _jobs, _files):
        request.side_effect = [
            ({"name":"Research OS Final Gate","path":".github/workflows/research-os-final-gate.yml",
              "event":"pull_request","head_sha":"abc123","status":"completed","conclusion":"success"}, {}),
            ({"run_id":456,"name":"Flutter Windows build analyze test",
              "status":"completed","conclusion":"skipped"}, {}),
            ({"head":{"sha":"abc123"},"base":{"sha":"base456"}}, {}),
        ]
        check = {"name":"Flutter Windows build analyze test","status":"completed","conclusion":"skipped",
                 "details_url":"https://github.com/o/r/actions/runs/456/job/789"}
        normalized = normalize_check_run(check, "999")
        result = VERIFY_PR_CHECKS.prove_flutter_scope_skip(check, normalized, "o/r", "36", "abc123")
        self.assertEqual(result["bucket"], "not_applicable")
        self.assertIn("all PR files are outside", result["reason_code"])
        self.assertEqual(result["source"], "check_run+exact_scope_evidence")

    @patch.object(VERIFY_PR_CHECKS, "paginate_array", return_value=[{"filename":"v3/flutter_app/lib/main.dart"}])
    @patch.object(VERIFY_PR_CHECKS, "paginate", return_value=[{
        "name":"Decide whether legacy Flutter Windows validation is relevant",
        "run_id":456,"conclusion":"success",
    }])
    @patch.object(VERIFY_PR_CHECKS, "request_json")
    def test_flutter_skip_with_relevant_changed_file_remains_unproven(self, request, _jobs, _files):
        request.side_effect = [
            ({"name":"Research OS Final Gate","path":".github/workflows/research-os-final-gate.yml",
              "event":"pull_request","head_sha":"abc123","status":"completed","conclusion":"success"}, {}),
            ({"run_id":456,"name":"Flutter Windows build analyze test",
              "status":"completed","conclusion":"skipped"}, {}),
            ({"head":{"sha":"abc123"},"base":{"sha":"base456"}}, {}),
        ]
        check = {"name":"Flutter Windows build analyze test","status":"completed","conclusion":"skipped",
                 "details_url":"https://github.com/o/r/actions/runs/456/job/789"}
        normalized = normalize_check_run(check, "999")
        result = VERIFY_PR_CHECKS.prove_flutter_scope_skip(check, normalized, "o/r", "36", "abc123")
        self.assertEqual(result["bucket"], "unproven")

    def test_flutter_skip_without_pull_request_number_remains_unproven(self):
        check = {"name":"Flutter Windows build analyze test","status":"completed","conclusion":"skipped",
                 "details_url":"https://github.com/o/r/actions/runs/456/job/789"}
        normalized = normalize_check_run(check, "999")
        result = VERIFY_PR_CHECKS.prove_flutter_scope_skip(check, normalized, "o/r", "", "abc123")
        self.assertEqual(result["bucket"], "unproven")

    @patch.object(VERIFY_PR_CHECKS, "paginate", return_value=[{
        "name":"Validate and package static Research OS web UI",
        "run_id":456,"head_sha":"abc123","status":"completed","conclusion":"success",
    }])
    @patch.object(VERIFY_PR_CHECKS, "request_json")
    def test_pages_deploy_skip_is_not_applicable_only_after_exact_pr_build_passes(self, request, _jobs):
        request.side_effect = [
            ({"name":"Research OS GitHub Pages",
              "path":".github/workflows/research-os-github-pages.yml",
              "event":"pull_request","head_sha":"abc123","status":"completed","conclusion":"success"}, {}),
            ({"run_id":456,"head_sha":"abc123","name":"Deploy Research OS GitHub Pages",
              "status":"completed","conclusion":"skipped"}, {}),
        ]
        check = {"name":"Deploy Research OS GitHub Pages","status":"completed","conclusion":"skipped",
                 "head_sha":"abc123","details_url":"https://github.com/o/r/actions/runs/456/job/789"}
        normalized = normalize_check_run(check, "999")
        result = prove_pages_deploy_skip(check, normalized, "o/r", "84", "abc123")
        self.assertEqual(result["bucket"], "not_applicable")
        self.assertIn("static-site build and artifact upload passed", result["reason_code"])
        self.assertEqual(result["source"], "check_run+exact_pages_build_evidence")

    @patch.object(VERIFY_PR_CHECKS, "paginate", return_value=[{
        "name":"Validate and package static Research OS web UI",
        "run_id":456,"head_sha":"abc123","status":"completed","conclusion":"failure",
    }])
    @patch.object(VERIFY_PR_CHECKS, "request_json")
    def test_pages_deploy_skip_with_failed_build_remains_unproven(self, request, _jobs):
        request.side_effect = [
            ({"name":"Research OS GitHub Pages",
              "path":".github/workflows/research-os-github-pages.yml",
              "event":"pull_request","head_sha":"abc123","status":"completed","conclusion":"success"}, {}),
            ({"run_id":456,"head_sha":"abc123","name":"Deploy Research OS GitHub Pages",
              "status":"completed","conclusion":"skipped"}, {}),
        ]
        check = {"name":"Deploy Research OS GitHub Pages","status":"completed","conclusion":"skipped",
                 "head_sha":"abc123","details_url":"https://github.com/o/r/actions/runs/456/job/789"}
        normalized = normalize_check_run(check, "999")
        result = prove_pages_deploy_skip(check, normalized, "o/r", "84", "abc123")
        self.assertEqual(result["bucket"], "unproven")

    @patch.object(VERIFY_PR_CHECKS, "request_json", return_value=({
        "name":"Research OS GitHub Pages",
        "path":".github/workflows/research-os-github-pages.yml",
        "event":"push","head_sha":"abc123","status":"completed","conclusion":"success",
    }, {}))
    def test_pages_deploy_skip_from_non_pr_event_remains_unproven(self, request):
        check = {"name":"Deploy Research OS GitHub Pages","status":"completed","conclusion":"skipped",
                 "head_sha":"abc123","details_url":"https://github.com/o/r/actions/runs/456/job/789"}
        normalized = normalize_check_run(check, "999")
        result = prove_pages_deploy_skip(check, normalized, "o/r", "84", "abc123")
        self.assertEqual(result["bucket"], "unproven")
        request.assert_called_once()

    def test_pages_deploy_skip_without_pr_number_remains_unproven(self):
        check = {"name":"Deploy Research OS GitHub Pages","status":"completed","conclusion":"skipped",
                 "head_sha":"abc123","details_url":"https://github.com/o/r/actions/runs/456/job/789"}
        normalized = normalize_check_run(check, "999")
        result = prove_pages_deploy_skip(check, normalized, "o/r", "", "abc123")
        self.assertEqual(result["bucket"], "unproven")

    def test_neutral_check_run_is_unproven_not_passing(self):
        check = normalize_check_run({"name":"non-blocking-note","status":"completed","conclusion":"neutral"}, "123")
        self.assertEqual(check["bucket"], "unproven")
        self.assertEqual(check["state"], "NEUTRAL")

    def test_pending_and_failed_checks_are_classified_separately(self):
        pending, bad, unproven = classify([{"source":"check_run","name":"ci","bucket":"pending","state":"IN_PROGRESS"},{"source":"status","name":"lint","bucket":"fail","state":"FAILURE"},{"source":"check_run","name":"optional?","bucket":"unproven","state":"SKIPPED"}])
        self.assertEqual([item["name"] for item in pending], ["ci"])
        self.assertEqual([item["name"] for item in bad], ["lint"])
        self.assertEqual([item["name"] for item in unproven], ["optional?"])

    def test_status_context_can_be_excluded_by_run_url(self):
        self.assertIsNone(normalize_status_context({"context":"AEOS One-Shot Comprehensive Review","state":"pending","target_url":"https://github.com/o/r/actions/runs/123/job/456"}, "123"))

    def test_status_context_can_be_excluded_by_plain_run_url(self):
        self.assertIsNone(normalize_status_context({"context":"AEOS One-Shot Comprehensive Review","state":"pending","target_url":"https://github.com/o/r/actions/runs/123"}, "123"))

    def test_poll_interval_backs_off_and_caps(self):
        self.assertEqual(poll_interval(1, 5, 30), 5)
        self.assertEqual(poll_interval(4, 5, 30), 10)
        self.assertEqual(poll_interval(7, 5, 30), 20)
        self.assertEqual(poll_interval(10, 5, 30), 30)

    @patch.object(VERIFY_PR_CHECKS, "request_json", return_value=({"head":{"sha":"abc123"}}, {}))
    def test_current_pr_head_reads_live_api_identity(self, _request):
        self.assertEqual(current_pr_head("o/r", "390"), "abc123")

    @patch.object(VERIFY_PR_CHECKS, "request_json", return_value=({"head":{"sha":""}}, {}))
    def test_current_pr_head_fails_closed_when_missing(self, _request):
        with self.assertRaises(RuntimeError):
            current_pr_head("o/r", "390")

    @patch.object(VERIFY_PR_CHECKS, "request_json", return_value=({
        "run_id": 456,
        "head_sha": "abc123",
        "name": "build",
        "status": "completed",
        "conclusion": "success",
    }, {}))
    def test_stale_pending_check_reconciles_only_matching_completed_job(self, request):
        original = {
            "name": "build",
            "status": "in_progress",
            "conclusion": None,
            "head_sha": "abc123",
            "details_url": "https://github.com/o/r/actions/runs/456/job/789",
        }
        normalized = normalize_check_run(original, "999")
        result = VERIFY_PR_CHECKS.reconcile_pending_job_check(
            original, normalized, "o/r", "abc123", "999"
        )
        self.assertEqual(result["bucket"], "pass")
        self.assertEqual(result["state"], "SUCCESS")
        self.assertEqual(result["source"], "check_run+actions_job")
        request.assert_called_once_with("https://api.github.com/repos/o/r/actions/jobs/789")

    @patch.object(VERIFY_PR_CHECKS, "request_json", return_value=({
        "run_id": 456,
        "head_sha": "different-sha",
        "name": "build",
        "status": "completed",
        "conclusion": "success",
    }, {}))
    def test_stale_pending_check_does_not_accept_different_job_sha(self, _request):
        original = {
            "name": "build",
            "status": "in_progress",
            "head_sha": "abc123",
            "details_url": "https://github.com/o/r/actions/runs/456/job/789",
        }
        normalized = normalize_check_run(original, "999")
        result = VERIFY_PR_CHECKS.reconcile_pending_job_check(
            original, normalized, "o/r", "abc123", "999"
        )
        self.assertEqual(result["bucket"], "pending")

    @patch.object(VERIFY_PR_CHECKS, "request_json", return_value=({
        "run_id": 456,
        "head_sha": "abc123",
        "name": "build",
        "status": "completed",
        "conclusion": "failure",
    }, {}))
    def test_stale_pending_check_preserves_real_job_failure(self, _request):
        original = {
            "name": "build",
            "status": "in_progress",
            "head_sha": "abc123",
            "details_url": "https://github.com/o/r/actions/runs/456/job/789",
        }
        normalized = normalize_check_run(original, "999")
        result = VERIFY_PR_CHECKS.reconcile_pending_job_check(
            original, normalized, "o/r", "abc123", "999"
        )
        self.assertEqual(result["bucket"], "fail")
        self.assertEqual(result["state"], "FAILURE")

    @patch.object(VERIFY_PR_CHECKS, "request_json")
    def test_pending_check_with_untrusted_url_is_not_reconciled(self, request):
        original = {
            "name": "build",
            "status": "in_progress",
            "head_sha": "abc123",
            "details_url": "https://example.com/o/r/actions/runs/456/job/789",
        }
        normalized = normalize_check_run(original, "999")
        result = VERIFY_PR_CHECKS.reconcile_pending_job_check(
            original, normalized, "o/r", "abc123", "999"
        )
        self.assertEqual(result["bucket"], "pending")
        request.assert_not_called()



    @patch.object(VERIFY_PR_CHECKS, "request_json", return_value=({
        "run_id": 999,
        "head_sha": "abc123",
        "name": "build",
        "status": "completed",
        "conclusion": "success",
    }, {}))
    def test_stale_pending_check_does_not_accept_different_run_id(self, _request):
        original = {
            "name": "build",
            "status": "in_progress",
            "head_sha": "abc123",
            "details_url": "https://github.com/o/r/actions/runs/456/job/789",
        }
        normalized = normalize_check_run(original, "1000")
        result = VERIFY_PR_CHECKS.reconcile_pending_job_check(
            original, normalized, "o/r", "abc123", "1000"
        )
        self.assertEqual(result["bucket"], "pending")

    @patch.object(VERIFY_PR_CHECKS, "request_json", return_value=({
        "run_id": 456,
        "head_sha": "abc123",
        "name": "build",
        "status": "in_progress",
        "conclusion": None,
    }, {}))
    def test_matching_but_running_job_remains_pending(self, _request):
        original = {
            "name": "build",
            "status": "in_progress",
            "head_sha": "abc123",
            "details_url": "https://github.com/o/r/actions/runs/456/job/789",
        }
        normalized = normalize_check_run(original, "1000")
        result = VERIFY_PR_CHECKS.reconcile_pending_job_check(
            original, normalized, "o/r", "abc123", "1000"
        )
        self.assertEqual(result["bucket"], "pending")

    @patch.object(VERIFY_PR_CHECKS, "request_json", return_value=({
        "run_id": 456,
        "head_sha": "abc123",
        "name": "build",
        "status": "completed",
        "conclusion": "success",
    }, {}))
    @patch.object(VERIFY_PR_CHECKS, "paginate")
    @patch.object(VERIFY_PR_CHECKS, "request_json")
    @patch.object(VERIFY_PR_CHECKS, "paginate_array", return_value=[
        {"filename": "owner_special/research_os_friend/providers.py"},
        {"filename": "tools/aeos/verify_pr_checks.py"},
    ])
    @patch.object(VERIFY_PR_CHECKS, "paginate")
    def test_fetch_external_checks_proves_scope_after_pending_job_reconciles_to_skipped(
        self, paginate, _files, request
    ):
        check = {
            "name": "Flutter macOS and iOS Xcode Recon Build",
            "status": "in_progress",
            "conclusion": None,
            "head_sha": "abc123",
            "details_url": "https://github.com/o/r/actions/runs/456/job/789",
        }
        scope_job = {
            "name": "Decide whether Apple platform validation is relevant",
            "run_id": 456,
            "status": "completed",
            "conclusion": "success",
        }
        paginate.side_effect = lambda url, key: (
            [check] if "/check-runs?" in url
            else [scope_job] if "/actions/runs/456/jobs?" in url
            else []
        )

        def request_payload(url):
            if url.endswith("/actions/jobs/789"):
                # First call reconciles the pending check; the second proves
                # that the terminal skip belongs to the exact Apple job.
                return ({
                    "run_id": 456,
                    "head_sha": "abc123",
                    "name": "Flutter macOS and iOS Xcode Recon Build",
                    "status": "completed",
                    "conclusion": "skipped",
                }, {})
            if url.endswith("/actions/runs/456"):
                return ({
                    "name": "Research OS Gate",
                    "path": ".github/workflows/research-os-gate.yml",
                    "event": "pull_request",
                    "head_sha": "abc123",
                    "status": "completed",
                    "conclusion": "success",
                }, {})
            if url.endswith("/pulls/36"):
                return ({
                    "head": {"sha": "abc123"},
                    "base": {"sha": "base456"},
                }, {})
            self.fail(f"Unexpected GitHub request: {url}")

        request.side_effect = request_payload
        result = VERIFY_PR_CHECKS.fetch_external_checks(
            "o/r", "abc123", "999", "36"
        )

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["bucket"], "not_applicable")
        self.assertEqual(
            result[0]["source"],
            "check_run+exact_apple_scope_evidence",
        )
        self.assertIn("Apple scope detector passed", result[0]["reason_code"])
        self.assertEqual(request.call_count, 4)

    def test_fetch_external_checks_integrates_exact_job_reconciliation(self, paginate, _request):
        check_run = {
            "name": "build",
            "status": "in_progress",
            "conclusion": None,
            "head_sha": "abc123",
            "details_url": "https://github.com/o/r/actions/runs/456/job/789",
        }
        paginate.side_effect = [[check_run], []]
        result = VERIFY_PR_CHECKS.fetch_external_checks("o/r", "abc123", "1000")
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["bucket"], "pass")
        self.assertEqual(result[0]["source"], "check_run+actions_job")


if __name__ == "__main__":
    unittest.main()
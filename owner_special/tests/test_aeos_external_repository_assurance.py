from __future__ import annotations
import unittest
from tools.aeos_external_repository_assurance import ExternalAssuranceError, normalize_github_actions_snapshot

SHA = "a" * 40
OTHER_SHA = "b" * 40

def run(*, name="Build", workflow_id=None, sha=SHA, status="completed", conclusion="success", run_id=1, run_number=1, attempt=1, event="push"):
    return {"id": run_id, "workflow_id": workflow_id or (10 if name == "Build" else 20), "name": name,
            "head_sha": sha, "status": status, "conclusion": conclusion,
            "run_number": run_number, "run_attempt": attempt, "event": event}

def snapshot(runs, *, complete=True, required=("Build",)):
    return normalize_github_actions_snapshot(repository_full_name="owner/calendar", expected_sha=SHA, expected_event="push",
        workflow_runs=runs, required_workflows=[{"workflow_id": 10 if name == "Build" else 20, "name": name} for name in required], complete_snapshot=complete)

class ExternalRepositoryAssuranceTests(unittest.TestCase):
    def test_exact_sha_complete_required_workflows_pass(self):
        result = snapshot([run(), run(name="Test", run_id=2)], required=("Build", "Test"))
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["source_sha"], SHA)
        self.assertEqual(len(result["evidence_id"]), 64)

    def test_partial_pagination_never_passes(self):
        self.assertEqual(snapshot([run()], complete=False)["status"], "INSUFFICIENT_EVIDENCE")

    def test_missing_required_workflow_never_passes(self):
        result = snapshot([run()], required=("Build", "Test"))
        self.assertEqual(result["status"], "INSUFFICIENT_EVIDENCE")
        self.assertEqual(result["missing_required_workflows"], [{"workflow_id": 20, "name": "Test"}])

    def test_latest_wrong_sha_is_stale_not_old_pass(self):
        result = snapshot([run(), run(sha=OTHER_SHA, run_id=2, run_number=2)])
        self.assertEqual(result["status"], "STALE")
        self.assertEqual(result["workflow_results"][0]["head_sha"], OTHER_SHA)

    def test_failed_required_workflow_fails(self):
        self.assertEqual(snapshot([run(conclusion="failure")])["status"], "FAIL")

    def test_in_progress_required_workflow_is_pending(self):
        self.assertEqual(snapshot([run(status="in_progress", conclusion=None)])["status"], "PENDING")

    def test_skipped_required_workflow_is_not_pass(self):
        self.assertEqual(snapshot([run(conclusion="skipped")])["status"], "SKIPPED")

    def test_unknown_completed_conclusion_is_rejected(self):
        with self.assertRaises(ExternalAssuranceError):
            snapshot([run(conclusion="made_up")])

    def test_duplicate_run_ids_are_rejected(self):
        with self.assertRaises(ExternalAssuranceError):
            snapshot([run(), run(name="Test", run_id=1)], required=("Build", "Test"))

    def test_invalid_or_short_sha_is_rejected(self):
        with self.assertRaises(ExternalAssuranceError):
            normalize_github_actions_snapshot(repository_full_name="owner/calendar", expected_sha="abc", expected_event="push",
                workflow_runs=[run()], required_workflows=[{"workflow_id": 10, "name": "Build"}], complete_snapshot=True)

    def test_empty_required_workflows_are_rejected(self):
        with self.assertRaises(ExternalAssuranceError):
            snapshot([run()], required=())


    def test_newer_different_event_does_not_mask_matching_event(self):
        result = snapshot([run(), run(run_id=2, run_number=2, event="workflow_dispatch")])
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["workflow_results"][0]["event"], "push")

    def test_wrong_event_cannot_satisfy_required_workflow(self):
        result = snapshot([run(event="pull_request")])
        self.assertEqual(result["status"], "INSUFFICIENT_EVIDENCE")
        self.assertEqual(result["missing_required_workflows"], [{"workflow_id": 10, "name": "Build"}])

    def test_dot_path_segments_are_rejected_as_repository_identity(self):
        with self.assertRaises(ExternalAssuranceError):
            normalize_github_actions_snapshot(repository_full_name="../calendar", expected_sha=SHA,
                expected_event="push", workflow_runs=[run()], required_workflows=["Build"], complete_snapshot=True)


    def test_same_workflow_name_with_wrong_id_cannot_satisfy_policy(self):
        result = snapshot([run(workflow_id=99)])
        self.assertEqual(result["status"], "INSUFFICIENT_EVIDENCE")
        self.assertEqual(result["missing_required_workflows"], [{"workflow_id": 10, "name": "Build"}])

    def test_duplicate_required_workflow_ids_are_rejected(self):
        with self.assertRaises(ExternalAssuranceError):
            normalize_github_actions_snapshot(repository_full_name="owner/calendar", expected_sha=SHA,
                expected_event="push", workflow_runs=[run()],
                required_workflows=[{"workflow_id": 10, "name": "Build"}, {"workflow_id": 10, "name": "Second"}],
                complete_snapshot=True)

    def test_evidence_id_is_deterministic(self):
        self.assertEqual(snapshot([run()])["evidence_id"], snapshot([run()])["evidence_id"])

if __name__ == "__main__":
    unittest.main()

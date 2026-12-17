from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from research_os_friend.agent_runtime import AgentRun, AgentRunStatus, AgentTraceEvent
from research_os_friend.approval import ApprovalState
from research_os_friend.learning import LearningRecord
from research_os_friend.models import FriendRequest
from research_os_friend.runtime import FriendRuntime
from research_os_friend.schedule_generation.models import GenerationResult, Schedule
from research_os_friend.schedule_generation.preview import PreviewNotFoundError


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


class FriendStorageRestartMatrixTests(unittest.TestCase):
    def test_all_owner_file_stores_round_trip_after_runtime_restart(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            runtime = FriendRuntime.create_owner_special(
                "owner-a",
                data_root=root,
                repository_root=REPOSITORY_ROOT,
            )
            profile_id = "work"
            session_id = "project-a"

            evidence_id = runtime.orchestrator.evidence.record(
                owner_id="owner-a",
                profile_id=profile_id,
                session_id=session_id,
                event="storage.matrix",
                data={"authorization": "Bearer abcdefghijklmnopqrstuvwxyz"},
            )

            learning = LearningRecord(
                record_id="learning-1",
                owner_id="owner-a",
                skill_id="research.storage.audit",
                trigger="storage restart matrix",
                decision_source="automated-test",
                tools_used=("test.storage",),
                source_commit="a" * 40,
                source_workflow_run="run-143",
                changed_files=("owner_special/tests/test_friend_storage_restart_matrix.py",),
                validation_result="passed",
                pr_reference="#143",
                verification_timestamp="2026-12-17T00:00:00Z",
                confidence=0.95,
            )
            runtime.learning_store.add(learning)
            runtime.learning_store.promote(learning.record_id, "validated")
            reusable = runtime.learning_store.promote(learning.record_id, "reusable")

            trace = AgentRun(
                run_id="trace-run-1",
                owner_id="owner-a",
                profile_id=profile_id,
                session_id=session_id,
                goal="verify Friend trace persistence",
                status=AgentRunStatus.COMPLETED,
                events=(
                    AgentTraceEvent(
                        sequence=1,
                        event="completed",
                        status=AgentRunStatus.COMPLETED,
                        timestamp="2026-12-17T00:00:00Z",
                        data={"evidence_id": evidence_id},
                    ),
                ),
            )
            runtime.agent_trace_store.save(trace)

            request = FriendRequest(
                owner_id="owner-a",
                profile_id=profile_id,
                session_id=session_id,
                text="run a protected operation",
                requested_tools=("shell",),
            )
            pending = runtime.orchestrator.approval_gate.inspect(
                runtime.owner,
                request,
                "shell",
            )
            self.assertEqual(pending.state, ApprovalState.PENDING)

            generation = GenerationResult(
                schedule=Schedule.empty_month(2026, 12),
                conflicts=(),
                uncovered_requirements=(),
                assignments_created=0,
            )
            preview = runtime.previews.create(
                owner_id="owner-a",
                profile_id=profile_id,
                session_id=session_id,
                result=generation.to_dict(),
            )

            owner_root = root / "owners" / "owner-a"
            expected_paths = (
                owner_root / "evidence" / "events.jsonl",
                owner_root / "learning" / "learning.json",
                owner_root / "agent" / "traces.json",
                owner_root / "agent" / "approvals.json",
                owner_root
                / "schedule_previews"
                / profile_id
                / session_id
                / f"{preview.preview_id}.json",
            )
            for path in expected_paths:
                with self.subTest(path=str(path)):
                    self.assertTrue(path.is_file(), f"missing persisted store: {path}")

            evidence_payload = json.loads(expected_paths[0].read_text(encoding="utf-8").splitlines()[0])
            self.assertEqual(evidence_payload["owner_id"], "owner-a")
            self.assertEqual(evidence_payload["profile_id"], profile_id)
            self.assertEqual(evidence_payload["session_id"], session_id)
            self.assertIn("[REDACTED]", json.dumps(evidence_payload["data"]))

            restarted = FriendRuntime.create_owner_special(
                "owner-a",
                data_root=root,
                repository_root=REPOSITORY_ROOT,
            )
            self.assertEqual(
                restarted.learning_store.reusable(
                    owner_id="owner-a",
                    skill_id="research.storage.audit",
                ),
                (reusable,),
            )
            self.assertEqual(
                restarted.agent_trace_store.get(trace.run_id, owner_id="owner-a"),
                trace,
            )
            self.assertEqual(
                restarted.orchestrator.approval_gate.get(pending.approval_id).state,
                ApprovalState.PENDING,
            )
            restored_preview = restarted.previews.get(
                owner_id="owner-a",
                profile_id=profile_id,
                session_id=session_id,
                preview_id=preview.preview_id,
            )
            self.assertEqual(restored_preview.preview_id, preview.preview_id)

            approved = restarted.orchestrator.approval_gate.approve(
                restarted.owner,
                request,
                "shell",
            )
            self.assertEqual(approved.state, ApprovalState.APPROVED)

            restarted_again = FriendRuntime.create_owner_special(
                "owner-a",
                data_root=root,
                repository_root=REPOSITORY_ROOT,
            )
            self.assertEqual(
                restarted_again.orchestrator.approval_gate.get(pending.approval_id).state,
                ApprovalState.APPROVED,
            )

            other_owner = FriendRuntime.create_owner_special(
                "owner-b",
                data_root=root,
                repository_root=REPOSITORY_ROOT,
            )
            self.assertEqual(other_owner.learning_store.reusable(owner_id="owner-b"), ())
            self.assertIsNone(
                other_owner.agent_trace_store.get(trace.run_id, owner_id="owner-b")
            )
            self.assertEqual(
                other_owner.orchestrator.approval_gate.list(owner_id="owner-b"),
                (),
            )
            with self.assertRaises(PreviewNotFoundError):
                other_owner.previews.get(
                    owner_id="owner-b",
                    profile_id=profile_id,
                    session_id=session_id,
                    preview_id=preview.preview_id,
                )


if __name__ == "__main__":
    unittest.main()

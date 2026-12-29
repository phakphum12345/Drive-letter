from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.research_os_api.api_platform.management_service import (
    JsonManagementStore,
    ManagementService,
)


class ManagementKeyLifecycleRecoveryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.env = patch.dict(os.environ, {
            "RESEARCH_OS_API_KEY_PEPPER": "test-key-lifecycle-pepper",
            "RESEARCH_OS_API_KEY_STORE": str(self.root / "api_keys.json"),
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        self.store = JsonManagementStore(self.root / "management.json")
        self.service = ManagementService(self.store)
        self._seed_management_resources()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _seed_management_resources(self) -> None:
        self.service.create(
            "organizations", {"organization_id": "org-1", "name": "Org"},
            actor="owner-1",
        )
        self.service.create(
            "projects", {"project_id": "project-1", "organization_id": "org-1", "name": "Project"},
            actor="owner-1",
        )
        self.service.create(
            "applications", {"application_id": "app-1", "project_id": "project-1", "name": "App"},
            actor="owner-1",
        )
        self.service.create(
            "scopes", {"scope_id": "scope-read", "name": "read"},
            actor="owner-1",
        )
        self.service.create(
            "plans", {"plan_id": "plan-1", "project_id": "project-1", "name": "Plan"},
            actor="owner-1",
        )
        self.service.create(
            "entitlements", {
                "entitlement_id": "ent-1", "plan_id": "plan-1",
                "scope_ids": ["scope-read"],
            },
            actor="owner-1",
        )

    def _create_payload(self, operation_id: str = "create-op-1") -> dict:
        return {
            "application_id": "app-1",
            "principal_id": "principal-1",
            "scopes": ["scope-read"],
            "entitlement_id": "ent-1",
            "operation_id": operation_id,
        }

    def _fail_management_write_once(self, predicate):
        original = self.store._write
        failed = {"value": False}

        def write(state):
            if not failed["value"] and predicate(state):
                failed["value"] = True
                raise OSError("injected management-store commit failure")
            return original(state)

        return write, failed

    def test_interrupted_create_revokes_unacknowledged_credential_and_recovers_metadata(self):
        original_create = self.service.key_manager.create
        delivered = []

        def capture_secret(*args, **kwargs):
            result = original_create(*args, **kwargs)
            delivered.append(result[1])
            return result

        write, failed = self._fail_management_write_once(
            lambda state: bool(state.get("resources", {}).get("api_keys"))
        )
        with patch.object(self.service.key_manager, "create", side_effect=capture_secret):
            with patch.object(self.store, "_write", side_effect=write):
                with self.assertRaisesRegex(OSError, "injected management-store commit failure"):
                    self.service.create_api_key(self._create_payload(), actor="owner-1")

        self.assertTrue(failed["value"])
        self.assertEqual(1, len(delivered))
        secret = delivered[0]
        records = self.service.key_manager.list("principal-1")
        self.assertEqual(1, len(records))
        self.assertIsNotNone(records[0].revoked_at)
        self.assertEqual("create-op-1:recovery", records[0].operation_id)
        metadata = self.store.get("api_keys", records[0].key_id)
        self.assertIsNotNone(metadata["revoked_at"])
        self.assertEqual({}, self.store.pending_key_lifecycles())
        audit = self.store.audit()
        self.assertTrue(any(item["action"] == "create_recovered_revoked" for item in audit))
        self.assertNotIn(secret, (self.root / "api_keys.json").read_text(encoding="utf-8"))
        self.assertNotIn(secret, (self.root / "management.json").read_text(encoding="utf-8"))

    def test_interrupted_revoke_recovers_revoked_metadata_and_audit(self):
        created = self.service.create_api_key(self._create_payload("create-for-revoke"), actor="owner-1")
        key_id = created["key_id"]
        secret = created["raw_secret"]
        original_commit = self.store.commit_key_lifecycle
        attempts = {"count": 0}

        def fail_first_commit(*args, **kwargs):
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise OSError("injected management-store commit failure")
            return original_commit(*args, **kwargs)

        with patch.object(self.store, "commit_key_lifecycle", side_effect=fail_first_commit):
            with self.assertRaisesRegex(OSError, "injected management-store commit failure"):
                self.service.revoke_api_key(key_id, actor="owner-1", operation_id="revoke-op-1")

        self.assertEqual(2, attempts["count"], "recovery must retry the atomic metadata/audit commit")
        self.assertIsNotNone(self.store.get("api_keys", key_id)["revoked_at"])
        self.assertIsNone(self.service.key_manager.verify(secret))
        self.assertEqual({}, self.store.pending_key_lifecycles())
        self.assertTrue(any(
            item["identifier"] == key_id
            and item["action"] == "revoke_recovered"
            and item["outcome"] == "recovered"
            for item in self.store.audit()
        ))

    def test_create_operation_replay_does_not_create_another_key_or_redeliver_secret(self):
        first = self.service.create_api_key(self._create_payload("stable-create-op"), actor="owner-1")
        second = self.service.create_api_key(self._create_payload("stable-create-op"), actor="owner-1")
        self.assertEqual(first["key_id"], second["key_id"])
        self.assertTrue(second["operation_replayed"])
        self.assertEqual("unavailable_on_replay", second["secret_delivery"])
        self.assertNotIn("raw_secret", second)
        self.assertEqual(1, len(self.service.key_manager.list("principal-1")))

    def test_reused_operation_id_with_different_create_intent_is_rejected(self):
        self.service.create_api_key(self._create_payload("conflict-op"), actor="owner-1")
        conflicting = self._create_payload("conflict-op")
        conflicting["scopes"] = []
        with self.assertRaisesRegex(ValueError, "operation identity conflict"):
            self.service.create_api_key(conflicting, actor="owner-1")
        self.assertEqual(1, len(self.service.key_manager.list("principal-1")))

    def test_revoke_operation_replay_is_idempotent_and_conflicts_are_rejected(self):
        first = self.service.create_api_key(self._create_payload("create-for-replay"), actor="owner-1")
        key_id = first["key_id"]
        revoked = self.service.revoke_api_key(
            key_id, actor="owner-1", operation_id="stable-revoke-op"
        )
        audit_count = len(self.store.audit())
        replay = self.service.revoke_api_key(
            key_id, actor="owner-1", operation_id="stable-revoke-op"
        )
        self.assertEqual(revoked["key_id"], replay["key_id"])
        self.assertTrue(replay["operation_replayed"])
        self.assertEqual(audit_count, len(self.store.audit()))

        second = self.service.create_api_key(self._create_payload("create-second-key"), actor="owner-1")
        with self.assertRaisesRegex(ValueError, "operation identity conflict"):
            self.service.revoke_api_key(
                second["key_id"], actor="owner-1", operation_id="stable-revoke-op"
            )

    def test_failure_before_credential_create_discards_only_uncommitted_intent(self):
        with patch.object(self.service.key_manager, "create", side_effect=RuntimeError("credential store unavailable")):
            with self.assertRaisesRegex(RuntimeError, "credential store unavailable"):
                self.service.create_api_key(self._create_payload("create-not-committed"), actor="owner-1")
        self.assertEqual({}, self.store.pending_key_lifecycles())
        self.assertEqual((), self.service.key_manager.list("principal-1"))
        self.assertEqual([], self.store.list("api_keys"))


if __name__ == "__main__":
    unittest.main()

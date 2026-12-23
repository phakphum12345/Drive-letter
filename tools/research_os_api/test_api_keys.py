import os
import unittest
from datetime import datetime, timedelta, timezone

from api_key_store import InMemoryAPIKeyStore
from api_keys import APIKeyManager


class APIKeyManagerTests(unittest.TestCase):
    def setUp(self):
        os.environ["RESEARCH_OS_API_KEY_PEPPER"] = "test-pepper"

    def test_manager_uses_injected_canonical_store(self):
        store = InMemoryAPIKeyStore()
        manager = APIKeyManager(store)
        record, raw = manager.create("user-1", {"agent:run"})
        self.assertIsNotNone(store.get(record.key_id))
        self.assertEqual(manager.verify(raw, required_scope="agent:run").key_id, record.key_id)

    def test_scope_expiry_and_revoke_are_enforced(self):
        store = InMemoryAPIKeyStore()
        manager = APIKeyManager(store)
        expires_at = datetime.now(timezone.utc) + timedelta(minutes=5)
        record, raw = manager.create("user-1", {"agent:run"}, expires_at=expires_at)
        self.assertIsNone(manager.verify(raw, required_scope="admin"))
        self.assertIsNotNone(manager.verify(raw, required_scope="agent:run"))
        manager.revoke(record.key_id)
        self.assertIsNone(manager.verify(raw))

    def test_rotate_returns_one_new_secret_and_revokes_old_key(self):
        store = InMemoryAPIKeyStore()
        manager = APIKeyManager(store)
        original, original_raw = manager.create("user-1", {"agent:run"})
        replacement, replacement_raw = manager.rotate(original.key_id, "user-1", {"agent:run", "research:read"})

        self.assertIsNone(manager.verify(original_raw))
        self.assertEqual(manager.verify(replacement_raw).key_id, replacement.key_id)
        self.assertEqual(replacement.scopes, frozenset({"agent:run", "research:read"}))
        self.assertIsNotNone(store.get(original.key_id).revoked_at)
        self.assertIsNone(store.get(replacement.key_id).revoked_at)

    def test_rotate_wrong_owner_keeps_original_key_active(self):
        store = InMemoryAPIKeyStore()
        manager = APIKeyManager(store)
        original, original_raw = manager.create("user-1", {"agent:run"})

        with self.assertRaisesRegex(ValueError, "unknown key"):
            manager.rotate(original.key_id, "user-2", {"agent:run"})

        self.assertIsNotNone(manager.verify(original_raw))
        self.assertEqual(len(store.list("user-1")), 1)

    def test_rotation_operation_identity_is_persisted_on_both_records(self):
        store = InMemoryAPIKeyStore()
        manager = APIKeyManager(store)
        original, _ = manager.create("user-1", {"agent:run"})
        replacement, _ = manager.rotate(
            original.key_id, "user-1", {"agent:run"}, operation_id="rotation-123"
        )

        self.assertEqual(manager.get(original.key_id).operation_id, "rotation-123")
        self.assertEqual(manager.get(replacement.key_id).operation_id, "rotation-123")

    def test_unknown_and_invalid_keys_fail_closed(self):
        manager = APIKeyManager(InMemoryAPIKeyStore())
        self.assertIsNone(manager.verify("invalid"))
        with self.assertRaises(ValueError):
            manager.revoke("missing")


if __name__ == "__main__":
    unittest.main()

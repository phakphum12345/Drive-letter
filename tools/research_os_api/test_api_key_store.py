import unittest
import json
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from api_key_store import InMemoryAPIKeyStore, JsonAPIKeyStore, StoredAPIKey


class APIKeyStoreTests(unittest.TestCase):
    def _record(self, key_id="key_1", principal_id="user-1", digest="digest-1"):
        return StoredAPIKey(
            key_id=key_id,
            principal_id=principal_id,
            fingerprint="fingerprint",
            digest=digest,
            scopes=frozenset({"agent:run"}),
            created_at=datetime(2026, 9, 14, tzinfo=timezone.utc),
            expires_at=None,
        )

    def test_put_get_and_find_by_digest(self):
        store = InMemoryAPIKeyStore()
        record = self._record()
        store.put(record)
        self.assertEqual(store.get(record.key_id), record)
        self.assertEqual(store.find_by_digest(record.digest), record)

    def test_list_can_be_scoped_to_principal(self):
        store = InMemoryAPIKeyStore()
        store.put(self._record())
        store.put(self._record("key_2", "user-2", "digest-2"))
        self.assertEqual([item.key_id for item in store.list("user-1")], ["key_1"])
        self.assertEqual(len(store.list()), 2)

    def test_revoke_is_idempotent_and_persistent(self):
        store = InMemoryAPIKeyStore()
        record = self._record()
        store.put(record)
        revoked_at = datetime(2026, 9, 15, tzinfo=timezone.utc)
        revoked = store.revoke(record.key_id, revoked_at)
        self.assertEqual(revoked.revoked_at, revoked_at)
        self.assertEqual(store.revoke(record.key_id, revoked_at), revoked)

    def test_rotate_replaces_old_and_adds_new_as_one_store_transition(self):
        store = InMemoryAPIKeyStore()
        original = self._record()
        store.put(original)
        successor = self._record("key_2", "user-1", "digest-2")
        revoked_at = datetime(2026, 9, 16, tzinfo=timezone.utc)

        revoked, created = store.rotate(original.key_id, "user-1", successor, revoked_at)

        self.assertEqual(revoked.revoked_at, revoked_at)
        self.assertEqual(created, successor)
        self.assertEqual(store.get(original.key_id), revoked)
        self.assertEqual(store.get(successor.key_id), successor)
        self.assertEqual(len(store.list("user-1")), 2)

    def test_rotate_rejects_wrong_owner_without_mutating_either_record(self):
        store = InMemoryAPIKeyStore()
        original = self._record()
        store.put(original)
        successor = self._record("key_2", "user-2", "digest-2")

        with self.assertRaises(KeyError):
            store.rotate(original.key_id, "user-2", successor, datetime.now(timezone.utc))

        self.assertEqual(store.get(original.key_id), original)
        self.assertIsNone(store.get(successor.key_id))

    def test_rotate_rejects_duplicate_successor_without_revoking_old_key(self):
        store = InMemoryAPIKeyStore()
        original = self._record()
        store.put(original)
        duplicate = self._record("key_2", "user-1", original.digest)

        with self.assertRaisesRegex(ValueError, "identity already exists"):
            store.rotate(original.key_id, "user-1", duplicate, datetime.now(timezone.utc))

        self.assertEqual(store.get(original.key_id), original)
        self.assertIsNone(store.get(duplicate.key_id))

    def test_json_rotation_write_failure_keeps_old_key_active(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "keys.json"
            store = JsonAPIKeyStore(path)
            original = self._record()
            store.put(original)
            successor = self._record("key_2", "user-1", "digest-2")
            before = path.read_text(encoding="utf-8")

            with patch.object(store, "_write", side_effect=OSError("simulated disk failure")):
                with self.assertRaisesRegex(OSError, "simulated disk failure"):
                    store.rotate(original.key_id, "user-1", successor, datetime.now(timezone.utc))

            self.assertEqual(path.read_text(encoding="utf-8"), before)
            self.assertEqual(store.get(original.key_id), original)
            self.assertIsNone(store.get(successor.key_id))

    def test_json_rotation_publishes_both_records_together(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = JsonAPIKeyStore(Path(tmp) / "keys.json")
            original = self._record()
            successor = self._record("key_2", "user-1", "digest-2")
            store.put(original)

            revoked, created = store.rotate(
                original.key_id, "user-1", successor, datetime.now(timezone.utc)
            )

            persisted = json.loads(store.path.read_text(encoding="utf-8"))
            self.assertEqual(set(persisted), {original.key_id, successor.key_id})
            self.assertIsNotNone(revoked.revoked_at)
            self.assertEqual(created, successor)
            self.assertEqual(store.get(original.key_id), revoked)
            self.assertEqual(store.get(successor.key_id), successor)

    def test_json_store_round_trips_operation_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = JsonAPIKeyStore(Path(tmp) / "keys.json")
            original = self._record()
            store.put(original)
            replacement = self._record("key_2", "user-1", "digest-2")
            store.rotate(
                original.key_id, "user-1", replacement,
                datetime.now(timezone.utc), "rotation-123",
            )

            self.assertEqual(store.get(original.key_id).operation_id, "rotation-123")
            self.assertEqual(store.get(replacement.key_id).operation_id, "rotation-123")

    def test_revoke_unknown_key_fails_closed(self):
        with self.assertRaises(KeyError):
            InMemoryAPIKeyStore().revoke("missing", datetime.now(timezone.utc))


if __name__ == "__main__":
    unittest.main()

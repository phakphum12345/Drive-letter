from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    from . import conversation_store
except ImportError:
    import conversation_store


class ConversationStoreDurabilityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {"RESEARCH_OS_DATA_DIR": self.temp.name}, clear=False)
        self.env.start()
        conversation_store._LOCK.acquire()
        conversation_store._LOCK.release()

    def tearDown(self):
        self.env.stop()
        self.temp.cleanup()

    def test_corrupt_store_fails_closed_instead_of_returning_empty_data(self):
        path = Path(self.temp.name) / "sessions" / "conversations.json"
        path.parent.mkdir(parents=True)
        path.write_text("{broken", encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "refusing an empty-store fallback"):
            conversation_store.list_sessions()

    def test_user_scoped_session_survives_atomic_persistence(self):
        item = {"id": "session-a", "title": "A", "updated_at": 10, "messages": [{"role": "user", "text": "hello"}]}
        conversation_store.upsert_session(item, user_id="google:user-a")
        self.assertEqual("session-a", conversation_store.list_sessions("google:user-a")[0]["id"])
        self.assertEqual([], conversation_store.list_sessions("google:user-b"))
        path = Path(self.temp.name) / "sessions" / "conversations.json"
        payload = json.loads(path.read_text(encoding="utf-8"))
        self.assertIn("google:user-a", payload["users"])

    def test_delete_only_affects_requested_user_scope(self):
        item = {"id": "shared-id", "title": "A", "updated_at": 10, "messages": []}
        conversation_store.upsert_session(item, user_id="user-a")
        conversation_store.upsert_session(item, user_id="user-b")
        self.assertTrue(conversation_store.delete_session("shared-id", user_id="user-a"))
        self.assertEqual([], conversation_store.list_sessions("user-a"))
        self.assertEqual(1, len(conversation_store.list_sessions("user-b")))


if __name__ == "__main__":
    unittest.main()

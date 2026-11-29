from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import auth_session


class SessionRevocationHardeningTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {
            "RESEARCH_OS_SESSION_SECRET": "isolated-session-revocation-test-secret",
            "RESEARCH_OS_V3_DATA_DIR": self.temp.name,
        }, clear=False)
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.temp.cleanup()

    def test_revoke_session_denies_only_that_session(self):
        first = auth_session.issue_session({"user_id": "user-a", "email": "a@example.test"})
        second = auth_session.issue_session({"user_id": "user-a", "email": "a@example.test"})
        auth_session.revoke_session(first)
        with self.assertRaisesRegex(ValueError, "session revoked"):
            auth_session.verify_session(first)
        self.assertEqual("user-a", auth_session.verify_session(second)["user_id"])

    def test_revoke_all_denies_sessions_issued_before_marker(self):
        token = auth_session.issue_session({"user_id": "user-b", "email": "b@example.test"})
        auth_session.revoke_all_sessions("user-b")
        with self.assertRaisesRegex(ValueError, "session revoked"):
            auth_session.verify_session(token)

    def test_corrupt_revoke_all_marker_fails_closed(self):
        token = auth_session.issue_session({"user_id": "user-c", "email": "c@example.test"})
        scope = auth_session._user_scope("user-c")
        scope.mkdir(parents=True, exist_ok=True)
        (scope / "revocation" / "all.revoked").parent.mkdir(parents=True, exist_ok=True)
        (scope / "revocation" / "all.revoked").write_text("not-a-timestamp", encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "refusing authorization"):
            auth_session.verify_session(token)

    def test_session_marker_rejects_path_components(self):
        store = auth_session.SessionRevocationStore()
        for value in ("../escape", "a/b", "a\\b", ""):
            with self.subTest(value=value), self.assertRaises(ValueError):
                store._marker("user-a", value)

    def test_revocation_marker_write_is_atomic_and_has_no_temp_residue(self):
        token = auth_session.issue_session({"user_id": "user-d", "email": "d@example.test"})
        auth_session.revoke_session(token)
        directory = auth_session._user_scope("user-d")
        marker_files = list((directory / "revocation").glob("*.tmp"))
        self.assertEqual([], marker_files)
        with self.assertRaisesRegex(ValueError, "session revoked"):
            auth_session.verify_session(token)


if __name__ == "__main__":
    unittest.main()

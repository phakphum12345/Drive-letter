from __future__ import annotations

import unittest
from unittest.mock import patch

import identity_context


class IdentityContextTests(unittest.TestCase):
    def test_friend_scope_comes_from_verified_session_not_client_headers(self):
        principal = {
            "user_id": "google:subject-a",
            "role": "USER",
            "session_id": "session_A-123",
        }
        headers = {
            "X-Research-OS-Owner": "attacker-owner",
            "X-Research-OS-Profile": "attacker-profile",
            "X-Research-OS-Session": "attacker-session",
            "X-Research-OS-Role": "OWNER",
            "X-Test-User": "attacker-user",
        }
        with patch.object(identity_context, "require_session", return_value=principal):
            context = identity_context.resolve_identity_context(headers)
        self.assertEqual("google:subject-a", context.user_id)
        self.assertEqual("google:subject-a", context.owner_id)
        self.assertEqual("user", context.role)
        self.assertEqual("session_A-123", context.session_id)
        self.assertTrue(context.profile_id.startswith("user-"))
        self.assertEqual(
            {
                "X-Research-OS-Owner": "google:subject-a",
                "X-Research-OS-Profile": context.profile_id,
                "X-Research-OS-Session": "session_A-123",
            },
            context.friend_headers(),
        )

    def test_distinct_principals_receive_distinct_stable_profile_ids(self):
        headers = {}
        principals = [
            {"user_id": "google:subject-a", "role": "USER", "session_id": "session_A-123"},
            {"user_id": "github:subject-b", "role": "USER", "session_id": "session_B-456"},
        ]
        contexts = []
        for principal in principals:
            with patch.object(identity_context, "require_session", return_value=principal):
                contexts.append(identity_context.resolve_identity_context(headers))
        self.assertNotEqual(contexts[0].profile_id, contexts[1].profile_id)
        with patch.object(identity_context, "require_session", return_value=principals[0]):
            repeated = identity_context.resolve_identity_context(headers)
        self.assertEqual(contexts[0].profile_id, repeated.profile_id)

    def test_configured_friend_owner_is_server_supplied_and_profiles_stay_separate(self):
        headers = {"X-Research-OS-Owner": "attacker-owner"}
        principal = {"user_id": "google:subject-a", "role": "OWNER", "session_id": "session_A-123"}
        with patch.object(identity_context, "require_session", return_value=principal):
            context = identity_context.resolve_identity_context(
                headers, friend_owner_id="owner-special"
            )
        self.assertEqual("owner-special", context.owner_id)
        self.assertNotEqual("attacker-owner", context.owner_id)
        self.assertEqual("google:subject-a", context.user_id)

    def test_invalid_user_scope_is_rejected(self):
        invalid = [
            "",
            "../escape",
            "user/other",
            "user with spaces",
            "user\nforged",
        ]
        for user_id in invalid:
            with self.subTest(user_id=user_id):
                principal = {
                    "user_id": user_id,
                    "role": "USER",
                    "session_id": "session_A-123",
                }
                with patch.object(identity_context, "require_session", return_value=principal):
                    with self.assertRaisesRegex(ValueError, "invalid user_id"):
                        identity_context.resolve_identity_context({})

    def test_invalid_session_scope_is_rejected(self):
        for session_id in ("", "../escape", "session/other", "x" * 65):
            with self.subTest(session_id=session_id):
                principal = {
                    "user_id": "google:subject-a",
                    "role": "USER",
                    "session_id": session_id,
                }
                with patch.object(identity_context, "require_session", return_value=principal):
                    with self.assertRaisesRegex(ValueError, "invalid session_id"):
                        identity_context.resolve_identity_context({})

    def test_invalid_server_friend_owner_is_rejected(self):
        principal = {
            "user_id": "google:subject-a",
            "role": "USER",
            "session_id": "session_A-123",
        }
        with patch.object(identity_context, "require_session", return_value=principal):
            with self.assertRaisesRegex(ValueError, "invalid owner_id"):
                identity_context.resolve_identity_context({}, friend_owner_id="../owner")


if __name__ == "__main__":
    unittest.main()

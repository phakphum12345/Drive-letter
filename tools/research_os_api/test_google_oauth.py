import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from google_oauth import GoogleOAuthBroker, GoogleOAuthError


class GoogleOAuthBrokerTest(unittest.TestCase):
    def test_begin_requires_backend_credentials(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(GoogleOAuthError):
                GoogleOAuthBroker(tmp).begin()

    def test_begin_builds_google_authorization_url_without_exposing_secret(self):
        env = {
            "RESEARCH_OS_GOOGLE_CLIENT_ID": "client-id.apps.googleusercontent.com",
            "RESEARCH_OS_GOOGLE_CLIENT_SECRET": "super-secret",
            "RESEARCH_OS_API_PORT": "8787",
            "RESEARCH_OS_API_BASE_URL": "https://research.example.test",
        }
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, env, clear=True):
            broker = GoogleOAuthBroker(tmp)
            payload = broker.begin()
            url = payload["authorization_url"]
            self.assertIn("accounts.google.com/o/oauth2/v2/auth", url)
            self.assertIn("client-id.apps.googleusercontent.com", url)
            self.assertNotIn("super-secret", url)
            self.assertIn("https%3A%2F%2Fresearch.example.test%2Fv1%2Fgoogle-workspace%2Foauth%2Fcallback", url)
            self.assertTrue((Path(tmp) / "google_workspace" / "oauth_state.json").exists())

    def test_status_and_disconnect_use_backend_token_store(self):
        env = {
            "RESEARCH_OS_GOOGLE_CLIENT_ID": "client-id",
            "RESEARCH_OS_GOOGLE_CLIENT_SECRET": "client-secret",
        }
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, env, clear=True):
            broker = GoogleOAuthBroker(tmp)
            self.assertFalse(broker.status()["connected"])
            broker.token_path.write_text(json.dumps({"refresh_token": "refresh"}), encoding="utf-8")
            self.assertTrue(broker.status()["connected"])
            result = broker.disconnect()
            self.assertTrue(result["disconnected"])
            self.assertFalse(broker.token_path.exists())


    def test_begin_prefers_matched_web_client_credentials_from_secret_file(self):
        env = {
            "RESEARCH_OS_GOOGLE_CLIENT_ID": "stale-env-client-id",
            "RESEARCH_OS_GOOGLE_CLIENT_SECRET": "stale-env-secret",
            "RESEARCH_OS_GOOGLE_CLIENT_JSON_FILE": "",
            "RESEARCH_OS_API_BASE_URL": "https://research.example.test",
        }
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, env, clear=True):
            client_file = Path(tmp) / "client_secret.json"
            client_file.write_text(
                json.dumps({
                    "web": {
                        "client_id": "secret-file-client.apps.googleusercontent.com",
                        "client_secret": "secret-file-secret",
                        "redirect_uris": [
                            "https://research.example.test/v1/google-workspace/oauth/callback"
                        ],
                    }
                }),
                encoding="utf-8",
            )
            os.environ["RESEARCH_OS_GOOGLE_CLIENT_JSON_FILE"] = str(client_file)
            broker = GoogleOAuthBroker(tmp)
            payload = broker.begin()
            self.assertIn("secret-file-client.apps.googleusercontent.com", payload["authorization_url"])
            self.assertNotIn("stale-env-client-id", payload["authorization_url"])
            self.assertNotIn("secret-file-secret", payload["authorization_url"])
            self.assertEqual(broker.client_secret, "secret-file-secret")

    def test_begin_rejects_secret_file_with_unregistered_redirect_uri(self):
        env = {
            "RESEARCH_OS_GOOGLE_CLIENT_ID": "stale-env-client-id",
            "RESEARCH_OS_GOOGLE_CLIENT_SECRET": "stale-env-secret",
            "RESEARCH_OS_API_BASE_URL": "https://research.example.test",
        }
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, env, clear=True):
            client_file = Path(tmp) / "client_secret.json"
            client_file.write_text(
                json.dumps({
                    "web": {
                        "client_id": "file-client-id",
                        "client_secret": "file-client-secret",
                        "redirect_uris": ["https://wrong.example.test/callback"],
                    }
                }),
                encoding="utf-8",
            )
            os.environ["RESEARCH_OS_GOOGLE_CLIENT_JSON_FILE"] = str(client_file)
            with self.assertRaisesRegex(GoogleOAuthError, "not listed"):
                GoogleOAuthBroker(tmp).begin()

    def test_failed_token_exchange_consumes_oauth_state(self):
        env = {
            "RESEARCH_OS_GOOGLE_CLIENT_ID": "client-id",
            "RESEARCH_OS_GOOGLE_CLIENT_SECRET": "client-secret",
        }
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, env, clear=True):
            broker = GoogleOAuthBroker(tmp)
            state = broker.begin()["state"]
            with patch("google_oauth.urlopen", side_effect=OSError("network down")):
                with self.assertRaisesRegex(GoogleOAuthError, "token exchange failed"):
                    broker.complete(code="code", state=state)
            self.assertFalse(broker.state_path.exists())
            with self.assertRaisesRegex(GoogleOAuthError, "missing or expired"):
                broker.complete(code="code", state=state)

    def test_concurrent_oauth_callback_replay_is_rejected_before_exchange(self):
        env = {
            "RESEARCH_OS_GOOGLE_CLIENT_ID": "client-id",
            "RESEARCH_OS_GOOGLE_CLIENT_SECRET": "client-secret",
        }

        class FakeResponse:
            def __init__(self, payload):
                self._body = json.dumps(payload).encode("utf-8")

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return self._body

        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, env, clear=True):
            broker = GoogleOAuthBroker(tmp)
            state = broker.begin()["state"]
            entered = threading.Event()
            token_calls = []
            lock = threading.Lock()

            def fake_urlopen(request, timeout=0):
                if request.full_url.endswith("/token"):
                    with lock:
                        token_calls.append(1)
                        first = len(token_calls) == 1
                    if first:
                        entered.set()
                        time.sleep(0.15)
                    return FakeResponse({"access_token": "token", "refresh_token": "refresh"})
                return FakeResponse({"sub": "sub", "email": "owner@example.com", "email_verified": True})

            results = []
            errors = []

            def callback():
                try:
                    results.append(broker.complete(code="code", state=state))
                except Exception as exc:
                    errors.append(exc)

            with patch("google_oauth.urlopen", side_effect=fake_urlopen):
                first = threading.Thread(target=callback)
                first.start()
                self.assertTrue(entered.wait(2))
                second = threading.Thread(target=callback)
                second.start()
                first.join(5)
                second.join(5)

            self.assertEqual(len(token_calls), 1)
            self.assertEqual(len(results), 1)
            self.assertEqual(len(errors), 1)
            self.assertIsInstance(errors[0], GoogleOAuthError)
            self.assertIn("missing or expired", str(errors[0]))

    def test_invalid_secret_file_does_not_fall_back_to_environment_credentials(self):
        env = {
            "RESEARCH_OS_GOOGLE_CLIENT_ID": "env-client-id",
            "RESEARCH_OS_GOOGLE_CLIENT_SECRET": "env-client-secret",
            "RESEARCH_OS_GOOGLE_CLIENT_JSON_FILE": "/missing/client_secret.json",
        }
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, env, clear=True):
            broker = GoogleOAuthBroker(tmp)
            self.assertFalse(broker.config.oauth_configured)
            with self.assertRaises(GoogleOAuthError):
                broker.begin()



if __name__ == "__main__":
    unittest.main()

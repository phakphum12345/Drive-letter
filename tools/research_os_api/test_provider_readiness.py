import io
import json
import os
import unittest
from unittest.mock import patch

import provider_readiness
from providers import ProviderError, build_provider


class ProviderReadinessTests(unittest.TestCase):
    def test_mock_is_ready_in_local_mode(self):
        with patch.dict(os.environ, {}, clear=True):
            status = provider_readiness.inspect_provider("mock")
        self.assertTrue(status["ready"])
        self.assertEqual([], status["missing"])

    def test_mock_is_blocked_in_cloud_runtime_readiness_and_factory(self):
        for env in (
            {"RENDER": "true", "RESEARCH_OS_PROVIDER": "mock"},
            {"RESEARCH_OS_RUNTIME_MODE": "cloud", "RESEARCH_OS_PROVIDER": "mock"},
        ):
            with self.subTest(env=env):
                with patch.dict(os.environ, env, clear=True):
                    status = provider_readiness.inspect_provider("mock")
                    self.assertFalse(status["ready"])
                    self.assertIn("mock provider is test-only and disabled in cloud mode", status["missing"])
                    with self.assertRaisesRegex(ProviderError, "mock provider is test-only"):
                        build_provider("mock")

    def test_anthropic_reports_missing_without_secret_values(self):
        with patch.dict(os.environ, {}, clear=True):
            status = provider_readiness.inspect_provider("anthropic")
        self.assertFalse(status["ready"])
        self.assertIn("RESEARCH_OS_ANTHROPIC_API_KEY", status["missing"])
        self.assertNotIn("api_key", status)

    def test_openai_compatible_requires_api_key(self):
        env = {
            "RESEARCH_OS_OPENAI_ENDPOINT": "https://api.openai.com/v1/chat/completions",
            "RESEARCH_OS_OPENAI_MODEL": "gpt-test",
        }
        with patch.dict(os.environ, env, clear=True):
            status = provider_readiness.inspect_provider("openai-compatible")
        self.assertFalse(status["ready"])
        self.assertIn("RESEARCH_OS_OPENAI_API_KEY", status["missing"])

    def test_openai_compatible_ready_with_key_endpoint_and_model(self):
        env = {
            "RESEARCH_OS_OPENAI_API_KEY": "test-key",
            "RESEARCH_OS_OPENAI_ENDPOINT": "https://api.openai.com/v1/chat/completions",
            "RESEARCH_OS_OPENAI_MODEL": "gpt-test",
        }
        with patch.dict(os.environ, env, clear=True):
            status = provider_readiness.inspect_provider("openai-compatible")
        self.assertTrue(status["ready"])
        self.assertEqual([], status["missing"])

    def test_local_ready_without_api_key(self):
        env = {
            "RESEARCH_OS_OPENAI_ENDPOINT": "http://localhost:11434/v1/chat/completions",
            "RESEARCH_OS_OPENAI_MODEL": "local-model",
        }
        with patch.dict(os.environ, env, clear=True):
            status = provider_readiness.inspect_provider("local")
        self.assertTrue(status["ready"])


    def test_local_ollama_environment_is_ready_without_api_key(self):
        env = {
            "OLLAMA_BASE_URL": "http://127.0.0.1:11434/v1",
            "OLLAMA_MODEL": "llama3.2:3b",
        }
        with patch.dict(os.environ, env, clear=True):
            status = provider_readiness.inspect_provider("local")
        self.assertTrue(status["ready"])
        self.assertEqual([], status["missing"])
        self.assertTrue(status["endpoint_configured"])
        self.assertTrue(status["model_configured"])

    def test_local_factory_uses_ollama_endpoint_model_and_provider_identity(self):
        env = {
            "OLLAMA_BASE_URL": "http://127.0.0.1:11434/v1",
            "OLLAMA_MODEL": "llama3.2:3b",
        }
        with patch.dict(os.environ, env, clear=True):
            readiness = provider_readiness.inspect_provider("local")
            provider = build_provider("local")
        self.assertTrue(readiness["ready"])
        self.assertTrue(readiness["endpoint_configured"])
        self.assertTrue(readiness["model_configured"])
        self.assertEqual("http://127.0.0.1:11434/v1/chat/completions", provider.endpoint)
        self.assertEqual("llama3.2:3b", provider.default_model)
        self.assertEqual("local", provider.name)
        self.assertIsNone(provider.api_key)

    def test_local_factory_uses_root_ollama_base_url(self):
        env = {
            "OLLAMA_BASE_URL": "http://localhost:11434",
            "OLLAMA_MODEL": "qwen2.5:3b",
        }
        with patch.dict(os.environ, env, clear=True):
            provider = build_provider("local")
        self.assertEqual(
            "http://localhost:11434/v1/chat/completions",
            provider.endpoint,
        )
        self.assertEqual("qwen2.5:3b", provider.default_model)

    def test_local_factory_uses_openai_compatible_overrides_when_ollama_vars_missing(self):
        env = {
            "RESEARCH_OS_OPENAI_ENDPOINT": "http://127.0.0.1:11434/custom/chat/completions",
            "RESEARCH_OS_OPENAI_MODEL": "local-override",
        }
        with patch.dict(os.environ, env, clear=True):
            readiness = provider_readiness.inspect_provider("local")
            provider = build_provider("local")
        self.assertTrue(readiness["ready"])
        self.assertEqual(env["RESEARCH_OS_OPENAI_ENDPOINT"], provider.endpoint)
        self.assertEqual(env["RESEARCH_OS_OPENAI_MODEL"], provider.default_model)
        self.assertEqual("local", provider.name)

    def test_unsupported_active_provider_returns_safe_error_instead_of_raising(self):
        output = io.StringIO()
        with patch.dict(os.environ, {"RESEARCH_OS_PROVIDER": "not-a-provider"}, clear=True):
            with patch("sys.stdout", output):
                exit_code = provider_readiness.main()
        report = json.loads(output.getvalue())
        self.assertEqual(2, exit_code)
        self.assertEqual("unsupported_active_provider", report["error"])
        self.assertFalse(report["active_provider_ready"])
        self.assertIsNone(report["active_provider_connected"])
        self.assertEqual("not_checked", report["active_provider_health"])
        self.assertNotIn("api_key", report)

    def test_configuration_readiness_does_not_claim_live_connection(self):
        env = {
            "RESEARCH_OS_PROVIDER": "local",
            "OLLAMA_BASE_URL": "http://127.0.0.1:11434/v1",
            "OLLAMA_MODEL": "llama3.2:3b",
        }
        output = io.StringIO()
        with patch.dict(os.environ, env, clear=True):
            with patch("sys.stdout", output):
                exit_code = provider_readiness.main()
        report = json.loads(output.getvalue())
        self.assertEqual(0, exit_code)
        self.assertTrue(report["active_provider_ready"])
        self.assertIsNone(report["active_provider_connected"])
        self.assertEqual("not_checked", report["active_provider_health"])

    def test_gemini_accepts_render_secret_alias_without_exposing_secret(self):
        env = {
            "GEMINI_API_KEY": "test-secret",
            "RESEARCH_OS_GEMINI_MODEL": "gemini-3-flash-preview",
        }
        with patch.dict(os.environ, env, clear=True):
            status = provider_readiness.inspect_provider("gemini")
        self.assertTrue(status["ready"])
        self.assertEqual([], status["missing"])
        self.assertTrue(status["endpoint_configured"])
        self.assertNotIn("test-secret", str(status))
        self.assertNotIn("api_key", status)


if __name__ == "__main__":
    unittest.main()

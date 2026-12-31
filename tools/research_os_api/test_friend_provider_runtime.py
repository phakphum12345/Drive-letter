from decimal import Decimal
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from owner_special.research_os_friend.models import FriendRequest
from owner_special.research_os_friend.runtime import FriendRuntime

from owner_special.research_os_friend.provider_settings import (
    GeminiProvider,
    OpenAICompatibleProvider,
    build_environment_provider,
)


class FakeTransport:
    def __init__(self, payload):
        self.payload = payload
        self.last_url = None
        self.last_headers = None
        self.last_payload = None

    def get_json(self, url, *, headers, timeout):
        self.last_url = url
        self.last_headers = headers
        return {"data": [{"id": "llama3.2:3b"}]}

    def post_json(self, url, *, headers, payload, timeout):
        self.last_url = url
        self.last_headers = headers
        self.last_payload = payload
        return self.payload


class FriendProviderRuntimeTests(unittest.TestCase):
    def test_gemini_uses_native_generate_content_and_measured_usage(self):
        transport = FakeTransport({
            "modelVersion": "gemini-3-flash-preview",
            "candidates": [{"content": {"parts": [{"text": "Gemini answer"}]}}],
            "usageMetadata": {
                "promptTokenCount": 100,
                "toolUsePromptTokenCount": 0,
                "cachedContentTokenCount": 0,
                "candidatesTokenCount": 20,
                "thoughtsTokenCount": 10,
                "totalTokenCount": 130,
            },
        })
        provider = GeminiProvider(
            api_key="test-secret",
            model="gemini-3-flash-preview",
            transport=transport,
        )
        result = provider.complete(prompt="question", context=("memory",))

        self.assertEqual(result.text, "Gemini answer")
        self.assertEqual(result.usage, {"requests": 1, "tokens": 130})
        self.assertEqual(result.actual_cost, Decimal("0.00014"))
        self.assertIn("generateContent", transport.last_url)
        self.assertNotIn("test-secret", transport.last_url)
        self.assertEqual(transport.last_headers["x-goog-api-key"], "test-secret")
        self.assertEqual(
            transport.last_payload["contents"][0]["parts"][0]["text"],
            "Owner context:\nmemory\n\nquestion",
        )
        self.assertNotIn("test-secret", str(result.raw))

    def test_gemini_health_uses_models_get_and_secret_header(self):
        transport = FakeTransport({"name": "models/gemini-3-flash-preview"})
        provider = GeminiProvider(
            api_key="test-secret",
            model="gemini-3-flash-preview",
            transport=transport,
        )
        result = provider.test_connection()
        self.assertTrue(result["connected"])
        self.assertEqual(result["provider"], "gemini")
        self.assertNotIn("test-secret", transport.last_url)
        self.assertEqual(transport.last_headers["x-goog-api-key"], "test-secret")

    def test_gemini_missing_usage_does_not_invent_cost(self):
        transport = FakeTransport({
            "candidates": [{"content": {"parts": [{"text": "answer"}]}}],
        })
        result = GeminiProvider(
            api_key="test-secret",
            model="unknown-model",
            transport=transport,
        ).complete(prompt="question", context=())
        self.assertIsNone(result.actual_cost)
        self.assertEqual(result.usage, {"requests": 1})

    def test_gemini_cached_usage_fails_closed_for_cost_measurement(self):
        transport = FakeTransport({
            "candidates": [{"content": {"parts": [{"text": "answer"}]}}],
            "usageMetadata": {
                "promptTokenCount": 100,
                "cachedContentTokenCount": 80,
                "candidatesTokenCount": 20,
                "thoughtsTokenCount": 0,
                "totalTokenCount": 120,
            },
        })
        result = GeminiProvider(
            api_key="test-secret",
            model="gemini-3-flash-preview",
            transport=transport,
        ).complete(prompt="question", context=())
        self.assertIsNone(result.actual_cost)

    def test_ollama_local_has_no_bearer_secret_and_no_api_charge(self):
        transport = FakeTransport({
            "choices": [{"message": {"content": "local answer"}}],
            "usage": {"prompt_tokens": 8, "completion_tokens": 5, "total_tokens": 13},
        })
        provider = OpenAICompatibleProvider(
            base_url="http://127.0.0.1:11434/v1",
            model="llama3.2:3b",
            api_key="",
            transport=transport,
            name="ollama-local",
            local=True,
        )
        result = provider.complete(prompt="question", context=())
        self.assertEqual(result.text, "local answer")
        self.assertEqual(result.usage, {"requests": 1, "tokens": 13})
        self.assertEqual(result.actual_cost, Decimal("0"))
        self.assertNotIn("Authorization", transport.last_headers)
        health = provider.test_connection()
        self.assertTrue(health["connected"])
        self.assertEqual("llama3.2:3b", health["model"])

    def test_ollama_local_missing_or_empty_usage_fails_closed(self):
        for payload in (
            {"choices": [{"message": {"content": "answer"}}]},
            {"choices": [{"message": {"content": "answer"}}], "usage": {}},
        ):
            provider = OpenAICompatibleProvider(
                base_url="http://127.0.0.1:11434/v1",
                model="llama3.2:3b",
                api_key="",
                transport=FakeTransport(payload),
                name="ollama-local",
                local=True,
            )
            with self.subTest(payload=payload), self.assertRaisesRegex(
                ValueError, "missing authoritative token usage"
            ):
                provider.complete(prompt="question", context=())

    def test_ollama_local_rejects_non_integer_and_negative_usage(self):
        for usage in (
            {"total_tokens": 1.5},
            {"total_tokens": True},
            {"total_tokens": -1},
            {"prompt_tokens": 2},
        ):
            provider = OpenAICompatibleProvider(
                base_url="http://127.0.0.1:11434/v1",
                model="llama3.2:3b",
                api_key="",
                transport=FakeTransport({
                    "choices": [{"message": {"content": "answer"}}],
                    "usage": usage,
                }),
                name="ollama-local",
                local=True,
            )
            with self.subTest(usage=usage), self.assertRaises(ValueError):
                provider.complete(prompt="question", context=())

    def test_ollama_local_accepts_authoritative_total_tokens_alone(self):
        provider = OpenAICompatibleProvider(
            base_url="http://127.0.0.1:11434/v1",
            model="llama3.2:3b",
            api_key="",
            transport=FakeTransport({
                "choices": [{"message": {"content": "answer"}}],
                "usage": {"total_tokens": 13},
            }),
            name="ollama-local",
            local=True,
        )
        result = provider.complete(prompt="question", context=())
        self.assertEqual(result.usage, {"requests": 1, "tokens": 13})
        self.assertEqual(result.actual_cost, Decimal("0"))

    def test_ollama_local_rejects_inconsistent_total_tokens(self):
        provider = OpenAICompatibleProvider(
            base_url="http://127.0.0.1:11434/v1",
            model="llama3.2:3b",
            api_key="",
            transport=FakeTransport({
                "choices": [{"message": {"content": "answer"}}],
                "usage": {
                    "prompt_tokens": 8,
                    "completion_tokens": 5,
                    "total_tokens": 14,
                },
            }),
            name="ollama-local",
            local=True,
        )
        with self.assertRaisesRegex(ValueError, "does not match"):
            provider.complete(prompt="question", context=())

    def test_gemini_mode_requires_existing_secret_without_exposing_it(self):
        with patch.dict(os.environ, {"RESEARCH_OS_PROVIDER": "gemini"}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "credential is not configured"):
                build_environment_provider()

    def test_gemini_mode_selects_gemini_provider(self):
        with patch.dict(
            os.environ,
            {"RESEARCH_OS_PROVIDER": "gemini", "GEMINI_API_KEY": "test-secret"},
            clear=True,
        ):
            provider = build_environment_provider()
        self.assertEqual(provider.name, "gemini")

    def test_local_mode_selects_ollama_provider(self):
        with patch.dict(os.environ, {"RESEARCH_OS_PROVIDER": "local"}, clear=True):
            provider = build_environment_provider()
        self.assertEqual(provider.name, "ollama-local")
        self.assertTrue(provider.local)

    def test_local_runtime_failure_does_not_fall_back_to_cloud_or_mock(self):
        class OfflineLocalProvider:
            name = "ollama-local"

            def __init__(self):
                self.calls = 0

            def complete(self, *, prompt, context):
                self.calls += 1
                raise ConnectionError("local Ollama is unavailable")

        local = OfflineLocalProvider()
        with (
            patch.dict(os.environ, {"RESEARCH_OS_PROVIDER": "local"}, clear=True),
            patch(
                "owner_special.research_os_friend.runtime.build_environment_provider",
                return_value=local,
            ),
        ):
            runtime = FriendRuntime.create_owner_special("provider-fallback-test")
            self.assertEqual(("ollama-local",), runtime.orchestrator.providers.names())
            with self.assertRaisesRegex(
                RuntimeError, "all providers failed: ollama-local:ConnectionError"
            ):
                runtime.ask(
                    FriendRequest(
                        owner_id="provider-fallback-test",
                        text="synthetic local-only provider fallback probe",
                    )
                )
            self.assertEqual(1, local.calls)
            self.assertEqual(("ollama-local",), runtime.orchestrator.providers.names())

    def test_mock_is_only_selected_explicitly_and_reports_local_readiness(self):
        with patch.dict(os.environ, {"RESEARCH_OS_PROVIDER": "mock"}, clear=True):
            provider = build_environment_provider()
        self.assertEqual(provider.name, "owner-mock")
        self.assertEqual(
            provider.test_connection(),
            {"connected": True, "provider": "owner-mock", "model": "mock"},
        )


    def test_cloud_fallback_is_registered_only_when_explicitly_enabled_for_local_mode(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(
            os.environ,
            {
                "RESEARCH_OS_PROVIDER": "local",
                "RESEARCH_OS_CLOUD_FALLBACK_ENABLED": "true",
                "GEMINI_API_KEY": "test-secret",
            },
            clear=True,
        ):
            runtime = FriendRuntime.create_owner_special(
                "consent-fallback-test",
                data_root=Path(tmp),
            )
            self.assertEqual(
                ("ollama-local", "gemini"),
                runtime.orchestrator.providers.names(),
            )

    def test_provider_router_never_uses_secondary_provider_without_per_request_consent(self):
        from owner_special.research_os_friend.providers import ProviderResult, ProviderRouter

        class OfflineLocal:
            name = "ollama-local"

            def __init__(self):
                self.calls = 0

            def complete(self, *, prompt, context):
                self.calls += 1
                raise ConnectionError("local unavailable")

        class Cloud:
            name = "gemini"

            def __init__(self):
                self.calls = 0

            def complete(self, *, prompt, context):
                self.calls += 1
                return ProviderResult(text="cloud answer")

        class OtherCloud:
            name = "openai-compatible"

            def __init__(self):
                self.calls = 0

            def complete(self, *, prompt, context):
                self.calls += 1
                return ProviderResult(text="unauthorized secondary")

        local = OfflineLocal()
        cloud = Cloud()
        other = OtherCloud()
        router = ProviderRouter()
        router.register(local)
        router.register(cloud)
        router.register(other)

        with self.assertRaisesRegex(RuntimeError, "all providers failed: ollama-local:ConnectionError"):
            router.complete(prompt="synthetic", context=())
        self.assertEqual(0, cloud.calls)

        name, result = router.complete(
            prompt="synthetic",
            context=(),
            allow_cloud_fallback=True,
        )
        self.assertEqual("gemini", name)
        self.assertEqual("cloud answer", result.text)
        self.assertEqual(1, cloud.calls)
        self.assertEqual(0, other.calls)


if __name__ == "__main__":
    unittest.main()

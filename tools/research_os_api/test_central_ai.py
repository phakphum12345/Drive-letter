import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import central_ai
import providers
from providers import MockProvider, OpenAICompatibleProvider, build_provider

class CentralAITests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        env = {
            "RESEARCH_OS_CENTRAL_CACHE_DB": str(Path(self.tmp.name) / "cache.db"),
            "OLLAMA_BASE_URL": "http://127.0.0.1:9",
        }
        self.env_patch = patch.dict(os.environ, env)
        self.env_patch.start()

    def tearDown(self):
        self.env_patch.stop()
        self.tmp.cleanup()

    def test_exact_cache_hit_second_call(self):
        provider = central_ai.CentralAIProvider(MockProvider())
        first = provider.generate("explain async await")
        self.assertEqual("model", first.raw["central_ai"]["source"])
        time.sleep(0.5)
        second = provider.generate("explain async await")
        self.assertEqual("cache", second.raw["central_ai"]["source"])
        self.assertEqual("instant", second.raw["central_ai"]["scope"])
        self.assertEqual(first.text, second.text)

    def test_scope_by_prompt_size(self):
        self.assertEqual("quick", central_ai.pick_scope("hi"))
        self.assertEqual("normal", central_ai.pick_scope("x" * 2000))
        self.assertEqual("deep", central_ai.pick_scope("x" * 20000))

    def test_compress_trims_middle(self):
        out = central_ai.compress("a" * 10000, 1000)
        self.assertLess(len(out), 1100)
        self.assertIn("trimmed", out)

    def test_wrapper_delegates_identity_and_attrs(self):
        provider = build_provider("mock")
        self.assertEqual("mock", provider.name)

    def test_central_can_be_disabled(self):
        with patch.dict(os.environ, {"RESEARCH_OS_CENTRAL_AI": "0"}):
            provider = build_provider("mock")
        self.assertIsInstance(provider, MockProvider)



class OllamaKeepAliveTests(unittest.TestCase):
    def _capture_payload(self, provider_name):
        captured = {}

        def fake_post(url, payload, headers):
            captured.update(payload)
            return {"choices": [{"message": {"content": "ok"}}]}

        provider = OpenAICompatibleProvider(
            endpoint="http://127.0.0.1:11434/v1/chat/completions",
            api_key="",
            default_model="llama3.2:3b",
            provider_name=provider_name,
        )
        with patch.object(providers, "_post_json", fake_post):
            provider.generate("hi")
        return captured

    def test_local_provider_sends_keep_alive(self):
        self.assertEqual("30m", self._capture_payload("local")["keep_alive"])

    def test_cloud_provider_omits_keep_alive(self):
        self.assertNotIn("keep_alive", self._capture_payload("openai"))

if __name__ == "__main__":
    unittest.main()

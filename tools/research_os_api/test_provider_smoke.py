from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from providers import ProviderError
from provider_smoke import _safe_error_message


class ProviderSmokeRedactionTests(unittest.TestCase):
    def test_gemini_render_alias_is_redacted_from_endpoint_query_errors(self):
        sample_value = "test-gemini-" + ("x" * 24)
        with patch.dict(os.environ, {"GEMINI_API_KEY": sample_value}, clear=True):
            message = _safe_error_message(
                ProviderError(
                    "provider request failed for "
                    + "https://generativelanguage.googleapis.com/v1beta/models/test:generateContent?key="
                    + sample_value
                )
            )
        self.assertNotIn(sample_value, message)
        self.assertIn("key=***", message)

    def test_research_os_gemini_key_is_redacted_from_endpoint_query_errors(self):
        sample_value = "synthetic-" + "gemini-" + ("y" * 24)
        with patch.dict(os.environ, {"RESEARCH_OS_GEMINI_API_KEY": sample_value}, clear=True):
            message = _safe_error_message(
                ProviderError("request failed: https://example.invalid?key=" + sample_value)
            )
        self.assertNotIn(sample_value, message)
        self.assertIn("key=***", message)

    def test_bearer_and_query_token_values_are_redacted(self):
        sample_value = "opaque-" + ("z" * 20)
        with patch.dict(os.environ, {}, clear=True):
            message = _safe_error_message(
                ProviderError(
                    "Authorization: Bearer " + sample_value
                    + "; url=https://example.invalid?access_token=" + sample_value
                )
            )
        self.assertNotIn(sample_value, message)
        self.assertIn("Bearer ***", message)
        self.assertIn("access_token=***", message)


if __name__ == "__main__":
    unittest.main()

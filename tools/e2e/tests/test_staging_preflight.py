from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tools.e2e.staging_preflight import (
    PreflightError,
    build_evidence,
    validate_target_url,
    write_evidence,
)

VALID_ENV = {
    "RESEARCH_OS_E2E_TARGET_ENV": "staging",
    "RESEARCH_OS_E2E_SOURCE_SHA": "a" * 40,
    "RESEARCH_OS_E2E_RUN_ID": "ci-run-123",
    "RESEARCH_OS_E2E_ALLOWED_HOSTS": "staging.example.test",
    "RESEARCH_OS_E2E_BASE_URL": "https://staging.example.test",
}


class StagingPreflightTests(unittest.TestCase):
    def test_valid_explicit_staging_target_builds_non_mutating_evidence(self):
        evidence = build_evidence(VALID_ENV)
        self.assertEqual(evidence["status"], "PASS")
        self.assertEqual(evidence["target_environment"], "staging")
        self.assertFalse(evidence["network_accessed"])
        self.assertFalse(evidence["application_state_mutated"])
        self.assertEqual(evidence["source_sha"], "a" * 40)

    def test_production_or_unspecified_host_fails_closed(self):
        with self.assertRaisesRegex(PreflightError, "allow-list"):
            validate_target_url(
                "https://research-os-api-phakphoum.onrender.com",
                {"staging.example.test"},
            )

    def test_non_staging_environment_fails_closed(self):
        env = {**VALID_ENV, "RESEARCH_OS_E2E_TARGET_ENV": "production"}
        with self.assertRaisesRegex(PreflightError, "exactly 'staging'"):
            build_evidence(env)

    def test_missing_sha_fails_closed(self):
        env = {key: value for key, value in VALID_ENV.items() if key != "RESEARCH_OS_E2E_SOURCE_SHA"}
        with self.assertRaisesRegex(PreflightError, "SOURCE_SHA"):
            build_evidence(env)

    def test_http_private_ip_and_url_credentials_are_rejected(self):
        for url in (
            "http://staging.example.test",
            "https://127.0.0.1",
            "https://user:password@staging.example.test",
        ):
            with self.subTest(url=url), self.assertRaises(PreflightError):
                validate_target_url(url, {"staging.example.test", "127.0.0.1"})

    def test_evidence_is_written_without_overwriting_existing_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "evidence"
            evidence = build_evidence(VALID_ENV)
            path = write_evidence(evidence, output)
            self.assertTrue(path.is_file())
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["source_sha"], "a" * 40)
            with self.assertRaisesRegex(PreflightError, "already exists"):
                write_evidence(evidence, output)


if __name__ == "__main__":
    unittest.main()

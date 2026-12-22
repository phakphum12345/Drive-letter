"""Regression tests for canonical iOS IPA workflow concurrency."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parent
WORKFLOW = ROOT.parent / ".github" / "workflows" / "research-os-ios-ipa.yml"


class ResearchOSIosIpaConcurrencyTests(unittest.TestCase):
    def test_new_main_push_does_not_cancel_existing_exact_sha_build(self):
        source = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("group: research-os-ios-ipa-${{ github.ref }}", source)
        self.assertIn("cancel-in-progress: false", source)
        self.assertNotIn("cancel-in-progress: true", source)


if __name__ == "__main__":
    unittest.main()

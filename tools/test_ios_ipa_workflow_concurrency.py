"""Regression tests for canonical iOS IPA workflow concurrency."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parent
WORKFLOW = ROOT.parent / ".github" / "workflows" / "research-os-ios-ipa.yml"


class ResearchOSIosIpaConcurrencyTests(unittest.TestCase):
    def test_each_exact_sha_run_has_an_independent_concurrency_group(self):
        source = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("group: research-os-ios-ipa-${{ github.run_id }}", source)
        self.assertIn("cancel-in-progress: false", source)
        self.assertNotIn("group: research-os-ios-ipa-${{ github.ref }}", source)
        self.assertNotIn("cancel-in-progress: true", source)


if __name__ == "__main__":
    unittest.main()

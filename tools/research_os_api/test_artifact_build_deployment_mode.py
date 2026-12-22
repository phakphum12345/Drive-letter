from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "artifacts-build.yml"
IOS_WORKFLOW = ROOT / ".github" / "workflows" / "research-os-ios-ipa.yml"


class ArtifactDeploymentModeTests(unittest.TestCase):
    def test_mode_switch_and_endpoints_are_declared(self) -> None:
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("deployment_mode:", text)
        self.assertIn("          - local\n          - render", text)
        self.assertIn("default: local", text)
        self.assertIn("https://research-os-api-phakphoum-v0wf.onrender.com", text)
        self.assertNotIn("https://research-os-api-phakphoum.onrender.com", text)
        self.assertIn("http://127.0.0.1:8787", text)

    def test_all_flutter_targets_use_the_selected_endpoint(self) -> None:
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn('flutter build web --release --dart-define=RESEARCH_OS_API_BASE_URL="$API_BASE_URL"', text)
        self.assertIn('flutter build windows --release --dart-define=RESEARCH_OS_API_BASE_URL="$env:API_BASE_URL"', text)
        ios_text = IOS_WORKFLOW.read_text(encoding="utf-8")
        self.assertIn('flutter build ios --release --no-codesign', ios_text)
        self.assertIn('--dart-define=RESEARCH_OS_API_BASE_URL="$API_BASE_URL"', ios_text)

    def test_website_artifact_checksum_includes_deployment_manifest(self) -> None:
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("Generate website artifact checksums", text)
        self.assertIn('root.rglob("*")', text)
        self.assertIn('path.name != "SHA256SUMS.txt"', text)
        self.assertIn('(root / "SHA256SUMS.txt").write_text', text)
        self.assertIn('path.relative_to(root).as_posix()', text)

    def test_windows_checksums_use_portable_relative_paths(self) -> None:
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("[IO.Path]::GetRelativePath($checksumRoot, $_.FullName)", text)
        self.assertIn('deployment-manifest.json', text)

    def test_manifests_bind_mode_endpoint_and_target_sha(self) -> None:
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn('"deployment_mode":os.environ["DEPLOYMENT_MODE"]', text)
        self.assertIn('"api_base_default":os.environ["API_BASE_URL"]', text)
        self.assertIn('deployment_mode = $env:DEPLOYMENT_MODE', text)
        self.assertIn('api_base_default = $env:API_BASE_URL', text)
        ios_text = IOS_WORKFLOW.read_text(encoding="utf-8")
        self.assertIn('"target_sha": os.environ["TARGET_SHA"]', ios_text)
        self.assertIn('"api_base_default": os.environ["API_BASE_URL"]', ios_text)
        self.assertIn('"signing": "not-signed"', ios_text)
        self.assertIn('root / "deployment-manifest.json"', ios_text)
        self.assertIn('root / "SHA256SUMS.txt"', ios_text)
        self.assertIn('name: research-os-ios-unsigned-${{ github.sha }}', ios_text)


if __name__ == "__main__":
    unittest.main()

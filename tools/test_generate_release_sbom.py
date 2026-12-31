#!/usr/bin/env python3
"""Regression tests for deterministic release SBOM generation and verification."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

try:
    from .generate_release_sbom import build_sbom, verify_sbom
except ImportError:
    from generate_release_sbom import build_sbom, verify_sbom

TARGET = "a" * 40
RUN_ID = "123456"


class ReleaseSbomTests(unittest.TestCase):
    def make_artifact(self, root: Path) -> Path:
        artifact = root / "artifact"
        (artifact / "app").mkdir(parents=True)
        (artifact / "app" / "research_os_flutter.exe").write_bytes(b"binary")
        (artifact / "deployment-manifest.json").write_text('{"artifact":"test"}', encoding="utf-8")
        return artifact

    def generate(self, artifact: Path, output: Path, run_id: str = RUN_ID, name: str = "Research OS Artifact Build") -> dict:
        sbom = build_sbom(
            artifact,
            TARGET,
            workflow_run_id=run_id,
            workflow_name=name,
            version="2.0.0-rc.1+1",
            output=output,
        )
        output.write_text(json.dumps(sbom, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return sbom

    def test_generates_valid_deterministic_cyclonedx_bound_to_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            artifact = self.make_artifact(root)
            first = root / "first.cdx.json"
            second = root / "second.cdx.json"
            self.generate(artifact, first)
            self.generate(artifact, second)
            self.assertEqual(first.read_bytes(), second.read_bytes())
            sbom = json.loads(first.read_text(encoding="utf-8"))
            self.assertEqual(sbom["bomFormat"], "CycloneDX")
            self.assertEqual(sbom["specVersion"], "1.5")
            self.assertTrue(sbom["serialNumber"].startswith("urn:uuid:"))
            self.assertEqual(len(sbom["components"]), 2)
            self.assertEqual(sbom["metadata"]["component"]["properties"][0]["value"], TARGET)
            result = verify_sbom(first, TARGET, artifact_dir=artifact, workflow_run_id=RUN_ID, workflow_name="Research OS Artifact Build")
            self.assertEqual(result["components"], 2)
            self.assertEqual(result["target_sha"], TARGET)

    def test_verify_rejects_tampered_artifact_bytes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            artifact = self.make_artifact(root)
            sbom_path = root / "SBOM.cdx.json"
            self.generate(artifact, sbom_path)
            (artifact / "app" / "research_os_flutter.exe").write_bytes(b"tampered")
            with self.assertRaisesRegex(ValueError, "digest does not match"):
                verify_sbom(sbom_path, TARGET, artifact_dir=artifact)

    def test_verify_rejects_extra_or_missing_component(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            artifact = self.make_artifact(root)
            sbom_path = root / "SBOM.cdx.json"
            self.generate(artifact, sbom_path)
            (artifact / "extra.txt").write_text("extra", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "digest does not match|inventory mismatch"):
                verify_sbom(sbom_path, TARGET, artifact_dir=artifact)

    def test_verify_rejects_wrong_target_or_workflow_binding(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            artifact = self.make_artifact(root)
            sbom_path = root / "SBOM.cdx.json"
            self.generate(artifact, sbom_path)
            with self.assertRaisesRegex(ValueError, "target SHA mismatch"):
                verify_sbom(sbom_path, "b" * 40, artifact_dir=artifact)
            with self.assertRaisesRegex(ValueError, "workflow run id mismatch"):
                verify_sbom(sbom_path, TARGET, artifact_dir=artifact, workflow_run_id="999")
            with self.assertRaisesRegex(ValueError, "workflow name mismatch"):
                verify_sbom(sbom_path, TARGET, artifact_dir=artifact, workflow_name="Other")

    def test_verify_rejects_tampered_digest_or_serial(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            artifact = self.make_artifact(root)
            sbom_path = root / "SBOM.cdx.json"
            self.generate(artifact, sbom_path)
            sbom = json.loads(sbom_path.read_text(encoding="utf-8"))
            sbom["metadata"]["properties"][1]["value"] = "0" * 64
            sbom_path.write_text(json.dumps(sbom), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "component binding mismatch"):
                verify_sbom(sbom_path, TARGET, artifact_dir=artifact)

    def test_bindings_only_checks_release_metadata_without_artifact_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            artifact = self.make_artifact(root)
            sbom_path = root / "SBOM.cdx.json"
            self.generate(artifact, sbom_path)
            result = verify_sbom(sbom_path, TARGET, workflow_run_id=RUN_ID, workflow_name="Research OS Artifact Build", bindings_only=True)
            self.assertEqual(result["components"], 2)

    def test_derived_checksum_file_is_not_a_payload_component(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            artifact = self.make_artifact(root)
            (artifact / "SHA256SUMS.txt").write_text("0" * 64 + "  file\n", encoding="utf-8")
            sbom_path = root / "SBOM.cdx.json"
            self.generate(artifact, sbom_path)
            self.assertEqual(len(json.loads(sbom_path.read_text(encoding="utf-8"))["components"]), 2)
            verify_sbom(sbom_path, TARGET, artifact_dir=artifact)


if __name__ == "__main__":
    unittest.main()

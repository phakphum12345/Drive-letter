from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from tools.research_os_api.plugin_marketplace import (
    MarketplaceError,
    PluginMarketplace,
    sign_manifest,
)


PUBLISHER_SECRET = b"test-publisher-signing-key"
OWNER = {"id": "owner-1", "role": "owner", "tenant": "tenant-1"}
OTHER_OWNER = {"id": "owner-2", "role": "owner", "tenant": "tenant-2"}
USER = {"id": "user-1", "role": "user", "tenant": "tenant-1"}


def make_manifest(**overrides):
    manifest = {
        "schema_version": 1,
        "id": "com.example.reader",
        "version": "1.2.3",
        "publisher": "example-publisher",
        "package_digest": "sha256:" + hashlib.sha256(b"plugin-package").hexdigest(),
        "entrypoint": "main.py",
        "files": ["main.py", "assets/icon.txt"],
        "capabilities": ["read:project", "read:evidence"],
        "min_platform": "1.0.0",
        "runtime": "python3.13",
        "dependencies": [],
    }
    manifest.update(overrides)
    return sign_manifest(manifest, PUBLISHER_SECRET)


class PluginMarketplaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.market = PluginMarketplace(
            Path(self.temp.name) / "plugins",
            publishers={"example-publisher": {"secret": PUBLISHER_SECRET, "revoked": False}},
            platform_version="1.5.0",
        )

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_unsigned_and_bad_signature_are_rejected(self) -> None:
        unsigned = make_manifest()
        unsigned.pop("signature")
        with self.assertRaisesRegex(MarketplaceError, "signature_required"):
            self.market.preview(unsigned)

        bad = make_manifest()
        bad["signature"] = "00" * 32
        with self.assertRaisesRegex(MarketplaceError, "signature_invalid"):
            self.market.preview(bad)

    def test_revoked_publisher_and_unknown_publisher_are_rejected(self) -> None:
        revoked = PluginMarketplace(
            Path(self.temp.name) / "revoked",
            publishers={"example-publisher": {"secret": PUBLISHER_SECRET, "revoked": True}},
            platform_version="1.5.0",
        )
        with self.assertRaisesRegex(MarketplaceError, "publisher_revoked"):
            revoked.preview(make_manifest())

        unknown = make_manifest(publisher="unknown-publisher")
        unknown = sign_manifest(unknown, PUBLISHER_SECRET)
        with self.assertRaisesRegex(MarketplaceError, "publisher_unknown"):
            self.market.preview(unknown)

    def test_invalid_manifest_and_path_traversal_are_rejected(self) -> None:
        with self.assertRaisesRegex(MarketplaceError, "entrypoint_invalid"):
            self.market.preview(make_manifest(entrypoint="../escape.py"))
        with self.assertRaisesRegex(MarketplaceError, "file_path_invalid"):
            self.market.preview(make_manifest(files=["main.py", "..\\escape.py"]))
        with self.assertRaisesRegex(MarketplaceError, "secret_material_forbidden"):
            self.market.preview(make_manifest(metadata={"api_token": "raw-secret"}))
        with self.assertRaisesRegex(MarketplaceError, "capability_invalid"):
            self.market.preview(make_manifest(capabilities=["process:exec"]))
        with self.assertRaisesRegex(MarketplaceError, "package_digest_invalid"):
            self.market.preview(make_manifest(package_digest="md5:abc"))

    def test_incompatible_platform_and_dependency_confusion_are_rejected(self) -> None:
        with self.assertRaisesRegex(MarketplaceError, "platform_incompatible"):
            self.market.preview(make_manifest(min_platform="2.0.0"))

        missing_dep = make_manifest(dependencies=[{"id": "com.example.base", "version": "1.0.0"}])
        with self.assertRaisesRegex(MarketplaceError, "dependency_missing"):
            self.market.install(
                missing_dep,
                actor=OWNER,
                operation_id="op-install-1",
                confirm=True,
                artifact=b"plugin-package",
            )
        traversal_dep = make_manifest(dependencies=[{"id": "../escape", "version": "1.0.0"}])
        with self.assertRaisesRegex(MarketplaceError, "dependency_invalid"):
            self.market.preview(traversal_dep)

    def test_digest_mismatch_and_owner_confirmation_are_required(self) -> None:
        manifest = make_manifest()
        with self.assertRaisesRegex(MarketplaceError, "artifact_digest_mismatch"):
            self.market.install(
                manifest,
                actor=OWNER,
                operation_id="op-install-1",
                confirm=True,
                artifact=b"tampered-package",
            )
        with self.assertRaisesRegex(MarketplaceError, "owner_confirmation_required"):
            self.market.install(
                manifest,
                actor=OWNER,
                operation_id="op-install-1",
                confirm=False,
                artifact=b"plugin-package",
            )

    def test_default_disabled_and_explicit_owner_scoped_capability_grants(self) -> None:
        manifest = make_manifest()
        installed = self.market.install(
            manifest,
            actor=OWNER,
            operation_id="op-install-1",
            confirm=True,
            artifact=b"plugin-package",
        )
        self.assertEqual("installed", installed["status"])
        self.assertEqual([], installed["granted_capabilities"])
        self.assertFalse(installed["enabled"])

        with self.assertRaisesRegex(MarketplaceError, "owner_required"):
            self.market.enable(
                manifest["id"], ["read:project"],
                actor=USER,
                operation_id="op-enable-user",
                confirm=True,
            )
        with self.assertRaisesRegex(MarketplaceError, "tenant_scope_mismatch"):
            self.market.enable(
                manifest["id"], ["read:project"],
                actor=OTHER_OWNER,
                operation_id="op-enable-other",
                confirm=True,
            )
        with self.assertRaisesRegex(MarketplaceError, "capability_not_declared"):
            self.market.enable(
                manifest["id"], ["read:secrets"],
                actor=OWNER,
                operation_id="op-enable-over",
                confirm=True,
            )

        enabled = self.market.enable(
            manifest["id"], ["read:evidence"],
            actor=OWNER,
            operation_id="op-enable-1",
            confirm=True,
        )
        self.assertTrue(enabled["enabled"])
        self.assertEqual(["read:evidence"], enabled["granted_capabilities"])

        # Repeating the same operation is idempotent; reusing it for another payload is rejected.
        repeated = self.market.enable(
            manifest["id"], ["read:evidence"],
            actor=OWNER,
            operation_id="op-enable-1",
            confirm=True,
        )
        self.assertEqual(enabled["status"], repeated["status"])
        with self.assertRaisesRegex(MarketplaceError, "operation_id_conflict"):
            self.market.enable(
                manifest["id"], ["read:project"],
                actor=OWNER,
                operation_id="op-enable-1",
                confirm=True,
            )

    def test_update_disable_uninstall_rollback_and_audit(self) -> None:
        manifest_v1 = make_manifest()
        self.market.install(manifest_v1, actor=OWNER, operation_id="op-1", confirm=True, artifact=b"plugin-package")
        self.market.enable(manifest_v1["id"], ["read:project"], actor=OWNER, operation_id="op-2", confirm=True)

        manifest_v2 = make_manifest(version="2.0.0")
        self.market.install(manifest_v2, actor=OWNER, operation_id="op-3", confirm=True, artifact=b"plugin-package")
        self.assertEqual("2.0.0", self.market.get(manifest_v1["id"])["version"])

        rolled = self.market.rollback(
            manifest_v1["id"], "1.2.3", actor=OWNER, operation_id="op-4", confirm=True
        )
        self.assertEqual("1.2.3", rolled["version"])
        self.assertFalse(rolled["enabled"])
        with self.assertRaisesRegex(MarketplaceError, "rollback_target_missing"):
            self.market.rollback(
                manifest_v1["id"], "9.9.9", actor=OWNER, operation_id="op-5", confirm=True
            )

        disabled = self.market.disable(manifest_v1["id"], actor=OWNER, operation_id="op-6", confirm=True)
        self.assertFalse(disabled["enabled"])
        removed = self.market.uninstall(manifest_v1["id"], actor=OWNER, operation_id="op-7", confirm=True)
        self.assertEqual("uninstalled", removed["status"])
        self.assertIsNone(self.market.get(manifest_v1["id"]))

        audit_path = Path(self.temp.name) / "plugins" / "audit.jsonl"
        raw_audit = audit_path.read_text(encoding="utf-8")
        entries = [json.loads(line) for line in raw_audit.splitlines() if line.strip()]
        self.assertGreaterEqual(len(entries), 6)
        self.assertTrue(all(entry["actor"] == OWNER["id"] and entry["tenant"] == OWNER["tenant"] for entry in entries))
        self.assertNotIn("test-publisher-signing-key", raw_audit)
        self.assertNotIn("raw-secret", raw_audit)

    def test_preview_has_no_side_effects_and_no_raw_secrets(self) -> None:
        preview = self.market.preview(make_manifest())
        self.assertEqual("com.example.reader", preview["id"])
        self.assertEqual(["read:evidence", "read:project"], sorted(preview["capabilities"]))
        self.assertFalse(preview["installed"])
        self.assertIsNone(self.market.get("com.example.reader"))


if __name__ == "__main__":
    unittest.main()

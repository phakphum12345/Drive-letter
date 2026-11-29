from __future__ import annotations

import json
import tempfile
import unittest
import zipfile
from pathlib import Path

try:
    from .durable_backup import BackupError, build_backup, restore_backup, verify_backup
except ImportError:
    from durable_backup import BackupError, build_backup, restore_backup, verify_backup


class DurableBackupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.source = self.root / "source"
        self.source.mkdir()
        (self.source / "nested").mkdir()
        (self.source / "nested" / "record.json").write_text('{"safe":true}', encoding="utf-8")
        (self.source / "state.db").write_bytes(b"sqlite-placeholder")
        self.archive = self.root / "backups" / "snapshot.zip"

    def tearDown(self):
        self.temp.cleanup()

    def test_backup_manifest_and_sha256_verify(self):
        manifest = build_backup(self.source, self.archive)
        self.assertEqual(manifest["file_count"], 2)
        checked = verify_backup(self.archive)
        self.assertEqual(checked["files"], manifest["files"])

    def test_archive_is_never_overwritten(self):
        build_backup(self.source, self.archive)
        with self.assertRaisesRegex(BackupError, "refusing overwrite"):
            build_backup(self.source, self.archive)

    def test_corrupted_payload_fails_checksum(self):
        build_backup(self.source, self.archive)
        damaged = self.root / "damaged.zip"
        with zipfile.ZipFile(self.archive) as src, zipfile.ZipFile(damaged, "w") as dst:
            for name in src.namelist():
                data = src.read(name)
                if name == "state.db":
                    data += b"tampered"
                dst.writestr(name, data)
        with self.assertRaisesRegex(BackupError, "checksum or size mismatch"):
            verify_backup(damaged)

    def test_restore_defaults_to_dry_run_and_preserves_source(self):
        build_backup(self.source, self.archive)
        destination = self.root / "restored"
        result = restore_backup(self.archive, destination)
        self.assertEqual(result["status"], "DRY_RUN")
        self.assertFalse(destination.exists())
        self.assertTrue((self.source / "state.db").exists())

    def test_restore_apply_and_verify_bytes(self):
        build_backup(self.source, self.archive)
        destination = self.root / "restored"
        result = restore_backup(self.archive, destination, apply=True)
        self.assertEqual(result["status"], "APPLIED")
        self.assertEqual((destination / "state.db").read_bytes(), b"sqlite-placeholder")
        self.assertEqual((destination / "nested" / "record.json").read_text(encoding="utf-8"), '{"safe":true}')

    def test_restore_refuses_to_overwrite_any_existing_file(self):
        build_backup(self.source, self.archive)
        destination = self.root / "restored"
        destination.mkdir()
        (destination / "keep.txt").write_text("keep", encoding="utf-8")
        with self.assertRaisesRegex(BackupError, "overwrite"):
            restore_backup(self.archive, destination, apply=True)
        self.assertEqual((destination / "keep.txt").read_text(encoding="utf-8"), "keep")

    def test_manifest_rejects_path_traversal(self):
        build_backup(self.source, self.archive)
        unsafe = self.root / "unsafe.zip"
        with zipfile.ZipFile(self.archive) as src, zipfile.ZipFile(unsafe, "w") as dst:
            manifest = json.loads(src.read("research-os-backup-manifest.json"))
            manifest["files"][0]["path"] = "../escape.txt"
            dst.writestr("research-os-backup-manifest.json", json.dumps(manifest))
            for name in src.namelist():
                if name != "research-os-backup-manifest.json":
                    dst.writestr(name, src.read(name))
        with self.assertRaisesRegex(BackupError, "unsafe archive path"):
            verify_backup(unsafe)


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import hashlib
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

    def test_restore_refuses_symlink_destination(self):
        build_backup(self.source, self.archive)
        target = self.root / "actual-target"
        target.mkdir()
        destination = self.root / "restored-link"
        try:
            destination.symlink_to(target, target_is_directory=True)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"directory symlinks unavailable: {exc}")
        with self.assertRaisesRegex(BackupError, "path must not contain symbolic links"):
            restore_backup(self.archive, destination, apply=True)
        self.assertEqual(list(target.iterdir()), [])

    def test_restore_refuses_symlink_parent_directory(self):
        build_backup(self.source, self.archive)
        target = self.root / "actual-parent"
        target.mkdir()
        link_parent = self.root / "linked-parent"
        try:
            link_parent.symlink_to(target, target_is_directory=True)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"directory symlinks unavailable: {exc}")
        destination = link_parent / "restored"
        with self.assertRaisesRegex(BackupError, "path must not contain symbolic links"):
            restore_backup(self.archive, destination, apply=True)
        self.assertEqual(list(target.iterdir()), [])

    def _rewrite_manifest(self, name, mutate):
        build_backup(self.source, self.archive)
        malformed = self.root / name
        with zipfile.ZipFile(self.archive) as src, zipfile.ZipFile(malformed, "w") as dst:
            manifest = json.loads(src.read("research-os-backup-manifest.json"))
            mutate(manifest)
            dst.writestr("research-os-backup-manifest.json", json.dumps(manifest))
            for entry in src.namelist():
                if entry != "research-os-backup-manifest.json":
                    dst.writestr(entry, src.read(entry))
        return malformed

    def test_manifest_rejects_non_object_root(self):
        build_backup(self.source, self.archive)
        malformed = self.root / "root-list.zip"
        with zipfile.ZipFile(self.archive) as src, zipfile.ZipFile(malformed, "w") as dst:
            dst.writestr("research-os-backup-manifest.json", "[]")
            for entry in src.namelist():
                if entry != "research-os-backup-manifest.json":
                    dst.writestr(entry, src.read(entry))
        with self.assertRaisesRegex(BackupError, "must be a JSON object"):
            verify_backup(malformed)

    def test_manifest_rejects_non_object_file_entry(self):
        malformed = self._rewrite_manifest("entry-list.zip", lambda value: value["files"].__setitem__(0, "state.db"))
        with self.assertRaisesRegex(BackupError, "file entry must be an object"):
            verify_backup(malformed)

    def test_manifest_rejects_invalid_checksum_metadata(self):
        malformed = self._rewrite_manifest("bad-checksum.zip", lambda value: value["files"][0].update({"sha256": "not-a-digest"}))
        with self.assertRaisesRegex(BackupError, "checksum is invalid"):
            verify_backup(malformed)

    def test_manifest_rejects_invalid_size_metadata(self):
        malformed = self._rewrite_manifest("bad-size.zip", lambda value: value["files"][0].update({"size": True}))
        with self.assertRaisesRegex(BackupError, "file size is invalid"):
            verify_backup(malformed)

    def test_backup_excludes_secret_bearing_and_owner_friend_files(self):
        (self.source / "oauth_token.json").write_text('{"access_token":"secret"}', encoding="utf-8")
        (self.source / "identity_oauth_state.json").write_text("secret-state", encoding="utf-8")
        (self.source / "oauth_handoffs.json").write_text("secret-handoff", encoding="utf-8")
        owner_dir = self.source / "owners" / "owner-a" / "memory"
        owner_dir.mkdir(parents=True)
        (owner_dir / "memory.json").write_text("private friend memory", encoding="utf-8")

        manifest = build_backup(self.source, self.archive)

        self.assertEqual(manifest["file_count"], 2)
        self.assertEqual(manifest["excluded_count"], 4)
        self.assertEqual(
            {item["path"] for item in manifest["excluded_files"]},
            {
                "oauth_token.json",
                "identity_oauth_state.json",
                "oauth_handoffs.json",
                "owners/owner-a/memory/memory.json",
            },
        )
        with zipfile.ZipFile(self.archive) as bundle:
            names = set(bundle.namelist())
        self.assertNotIn("oauth_token.json", names)
        self.assertNotIn("identity_oauth_state.json", names)
        self.assertNotIn("oauth_handoffs.json", names)
        self.assertNotIn("owners/owner-a/memory/memory.json", names)
        verified = verify_backup(self.archive)
        self.assertEqual(verified["excluded_count"], 4)

    def test_manifest_rejects_excluded_path_also_in_file_inventory(self):
        (self.source / "oauth_token.json").write_text("secret", encoding="utf-8")
        build_backup(self.source, self.archive)
        malformed = self.root / "conflicting-exclusion.zip"
        with zipfile.ZipFile(self.archive) as src, zipfile.ZipFile(malformed, "w") as dst:
            manifest = json.loads(src.read("research-os-backup-manifest.json"))
            manifest["files"].append({
                "path": "oauth_token.json",
                "size": 6,
                "sha256": hashlib.sha256(b"secret").hexdigest(),
            })
            manifest["file_count"] = len(manifest["files"])
            dst.writestr("research-os-backup-manifest.json", json.dumps(manifest))
            for name in src.namelist():
                if name != "research-os-backup-manifest.json":
                    dst.writestr(name, src.read(name))
            dst.writestr("oauth_token.json", b"secret")
        with self.assertRaisesRegex(BackupError, "excluded file inventory is invalid"):
            verify_backup(malformed)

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

"""Contract tests for the DCP-owned MCP engine core."""
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.mcp_engine.engine import (
    EngineError, copy_apply, copy_preview, diff_files, inspect_file,
)


class NativeEngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.src = self.base / "src"
        self.dst = self.base / "dst"
        self.src.mkdir()
        self.dst.mkdir()
        (self.src / "hello.txt").write_text("alpha\nbeta\n", encoding="utf-8")
        (self.dst / "hello.txt").write_text("alpha\ngamma\n", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_inspect_reports_sha_and_read_only(self):
        result = inspect_file(self.src, "hello.txt")
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(len(result["sha256"]), 64)
        self.assertEqual(result["operation"], "READ_ONLY")

    def test_diff_reports_unified_changes(self):
        result = diff_files(self.src, "hello.txt", self.dst, "hello.txt")
        self.assertFalse(result["equal"])
        self.assertEqual(result["diff_type"], "unified")
        self.assertIn("-beta", result["diff"])
        self.assertIn("+gamma", result["diff"])

    def test_path_traversal_is_rejected(self):
        with self.assertRaises(EngineError):
            inspect_file(self.src, "../dst/hello.txt")

    def test_absolute_path_is_rejected(self):
        with self.assertRaises(EngineError):
            inspect_file(self.src, str(self.src / "hello.txt"))

    @unittest.skipUnless(hasattr(os, "O_NOFOLLOW"), "symlink tests require no-follow filesystem support")
    def test_inspect_rejects_file_symlinks_even_when_target_is_inside_root(self):
        link = self.src / "linked.txt"
        link.symlink_to(self.src / "hello.txt")
        with self.assertRaises(EngineError):
            inspect_file(self.src, "linked.txt")

    @unittest.skipUnless(hasattr(os, "O_NOFOLLOW"), "symlink tests require no-follow filesystem support")
    def test_inspect_rejects_symlinked_parent_directories(self):
        link = self.src / "linked-directory"
        link.symlink_to(self.dst, target_is_directory=True)
        with self.assertRaises(EngineError):
            inspect_file(self.src, "linked-directory/hello.txt")

    @unittest.skipUnless(os.name == "posix" and hasattr(os, "O_NOFOLLOW"), "race test requires POSIX openat semantics")
    def test_openat_rejects_symlink_swapped_at_open_time(self):
        outside = self.base / "outside.txt"
        outside.write_text("must not be read", encoding="utf-8")
        source = self.src / "hello.txt"
        parked = self.src / "hello.parked"
        original_open = os.open
        swapped = False

        def swap_before_final_open(path, flags, *args, **kwargs):
            nonlocal swapped
            if path == "hello.txt" and kwargs.get("dir_fd") is not None and not swapped:
                swapped = True
                source.rename(parked)
                source.symlink_to(outside)
                try:
                    return original_open(path, flags, *args, **kwargs)
                finally:
                    source.unlink()
                    parked.rename(source)
            return original_open(path, flags, *args, **kwargs)

        with patch("tools.mcp_engine.engine.os.open", side_effect=swap_before_final_open):
            with self.assertRaises(EngineError):
                inspect_file(self.src, "hello.txt")

        self.assertTrue(swapped)
        self.assertEqual(outside.read_text(encoding="utf-8"), "must not be read")
        self.assertEqual(source.read_text(encoding="utf-8"), "alpha\nbeta\n")

    def test_copy_preview_never_writes(self):
        result = copy_preview(self.src, "hello.txt", self.dst, "copy.txt")
        self.assertFalse(result["writes_performed"])
        self.assertFalse((self.dst / "copy.txt").exists())

    def test_copy_apply_creates_new_file_and_verifies_hash(self):
        result = copy_apply(self.src, "hello.txt", self.dst, "copy.txt")
        self.assertEqual(result["status"], "PASS")
        self.assertTrue(result["writes_performed"])
        self.assertEqual(result["source_sha256"], result["destination_sha256"])
        self.assertEqual((self.dst / "copy.txt").read_text(encoding="utf-8"), "alpha\nbeta\n")

    def test_existing_destination_is_never_overwritten(self):
        before = (self.dst / "hello.txt").read_bytes()
        with self.assertRaises(EngineError):
            copy_apply(self.src, "hello.txt", self.dst, "hello.txt")
        self.assertEqual((self.dst / "hello.txt").read_bytes(), before)

    def test_copy_apply_preserves_destination_created_during_exclusive_open(self):
        target = self.dst / "racing.txt"
        original_open = Path.open

        def create_competing_file(path, mode="r", *args, **kwargs):
            if path == target and mode == "xb":
                # Simulate another process winning the race after the pre-check.
                with open(target, "wb") as competing:
                    competing.write(b"owned by another process")
                raise FileExistsError(str(target))
            return original_open(path, mode, *args, **kwargs)

        with patch.object(Path, "open", autospec=True, side_effect=create_competing_file):
            with self.assertRaises(FileExistsError):
                copy_apply(self.src, "hello.txt", self.dst, "racing.txt")

        self.assertEqual(target.read_bytes(), b"owned by another process")

    def test_destination_traversal_is_rejected(self):
        with self.assertRaises(EngineError):
            copy_preview(self.src, "hello.txt", self.dst, "../escape.txt")

    def test_binary_diff_returns_metadata_not_garbled_text(self):
        (self.src / "blob.bin").write_bytes(b"\x00\xff")
        (self.dst / "blob.bin").write_bytes(b"\x00\xfe")
        result = diff_files(self.src, "blob.bin", self.dst, "blob.bin")
        self.assertEqual(result["diff_type"], "binary")
        self.assertIsNone(result["diff"])

    def test_stream_hash_enforces_limit_after_file_is_open(self):
        import tools.mcp_engine.engine as engine
        original_limit = engine.MAX_FILE_BYTES
        try:
            engine.MAX_FILE_BYTES = 4
            with self.assertRaises(EngineError):
                engine._sha256_stream(io.BytesIO(b"12345"))
        finally:
            engine.MAX_FILE_BYTES = original_limit

    def test_oversized_files_are_rejected(self):
        import tools.mcp_engine.engine as engine
        original_limit = engine.MAX_FILE_BYTES
        try:
            engine.MAX_FILE_BYTES = 2
            with self.assertRaises(EngineError):
                inspect_file(self.src, "hello.txt")
        finally:
            engine.MAX_FILE_BYTES = original_limit


if __name__ == "__main__":
    unittest.main()

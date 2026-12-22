"""Native, local-first source inspection and copy-preview engine.

This module is deliberately independent of third-party MCP servers. It exposes
small functions that a future MCP adapter can call after applying authorization.
"""
from __future__ import annotations

import argparse
import difflib
import errno
import hashlib
import json
import os
import stat
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Any

MAX_FILE_BYTES = 2 * 1024 * 1024
# Capture filesystem capabilities once at import time. Tests and wrappers may
# instrument os.open, but that must not silently change the selected security
# strategy after the platform capability check has been established.
_SUPPORTS_OPENAT = (
    os.name == "posix"
    and bool(getattr(os, "O_NOFOLLOW", 0))
    and hasattr(os, "O_DIRECTORY")
    and os.open in getattr(os, "supports_dir_fd", set())
)


class EngineError(ValueError):
    """A safe, user-correctable engine error."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(64 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


@contextmanager
def _rooted_file(root: str | Path, relative_path: str):
    """Open one regular file beneath a trusted root without following symlinks.

    POSIX hosts use openat-style directory descriptors so path components are
    resolved relative to already-open directories. Other hosts use a
    no-follow final open plus before/after component identity checks. All
    consumers read from the returned descriptor, never by reopening its path.
    """
    base = Path(root).expanduser().resolve(strict=True)
    if not base.is_dir():
        raise EngineError("Root must be an existing directory.")
    relative = Path(relative_path)
    if relative.is_absolute() or not relative.parts or any(part in ("", ".", "..") for part in relative.parts):
        raise EngineError("Use a clean relative path inside the configured root.")
    parts = relative.parts
    candidate = base.joinpath(*parts)
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    nonblock = getattr(os, "O_NONBLOCK", 0)
    binary = getattr(os, "O_BINARY", 0)
    descriptor = None

    if _SUPPORTS_OPENAT:
        root_fd = os.open(base, os.O_RDONLY | os.O_DIRECTORY)
        current_dir_fd = root_fd
        try:
            try:
                for part in parts[:-1]:
                    next_dir_fd = os.open(
                        part,
                        os.O_RDONLY | os.O_DIRECTORY | nofollow,
                        dir_fd=current_dir_fd,
                    )
                    if current_dir_fd != root_fd:
                        os.close(current_dir_fd)
                    current_dir_fd = next_dir_fd
                descriptor = os.open(
                    parts[-1],
                    os.O_RDONLY | nofollow | nonblock,
                    dir_fd=current_dir_fd,
                )
            except OSError as exc:
                if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                    raise EngineError(
                        "Path contains a symbolic link or non-directory component."
                    ) from None
                raise
        finally:
            if current_dir_fd != root_fd:
                os.close(current_dir_fd)
            os.close(root_fd)
    else:
        # Portable fallback: reject every symlink component, then verify the
        # opened file identity against the path after open. File content is
        # still read only through the verified descriptor.
        current = base
        for index, part in enumerate(parts):
            current = current / part
            item_stat = current.lstat()
            if stat.S_ISLNK(item_stat.st_mode):
                raise EngineError("Symbolic links are not allowed under the configured root.")
            if index < len(parts) - 1 and not stat.S_ISDIR(item_stat.st_mode):
                raise EngineError("Every parent path component must be a directory.")
        descriptor = os.open(candidate, os.O_RDONLY | nofollow | nonblock | binary)
        opened_stat = os.fstat(descriptor)
        after_stat = candidate.lstat()
        current = base
        for index, part in enumerate(parts):
            current = current / part
            item_stat = current.lstat()
            if stat.S_ISLNK(item_stat.st_mode):
                os.close(descriptor)
                descriptor = None
                raise EngineError("Symbolic links are not allowed under the configured root.")
        if (
            stat.S_ISLNK(after_stat.st_mode)
            or (opened_stat.st_dev, opened_stat.st_ino) != (after_stat.st_dev, after_stat.st_ino)
        ):
            os.close(descriptor)
            descriptor = None
            raise EngineError("Path changed while it was being opened; refusing access.")

    try:
        opened_stat = os.fstat(descriptor)
        if not stat.S_ISREG(opened_stat.st_mode):
            raise EngineError("Path must identify an existing regular file.")
        if opened_stat.st_size > MAX_FILE_BYTES:
            raise EngineError(f"File exceeds the {MAX_FILE_BYTES}-byte inspection limit.")
        stream = os.fdopen(descriptor, "rb")
        descriptor = None
        with stream:
            yield base, candidate, stream, opened_stat
    finally:
        if descriptor is not None:
            os.close(descriptor)


def _sha256_stream(stream) -> str:
    digest = hashlib.sha256()
    total = 0
    while True:
        chunk = stream.read(min(64 * 1024, MAX_FILE_BYTES + 1 - total))
        if not chunk:
            break
        total += len(chunk)
        if total > MAX_FILE_BYTES:
            raise EngineError(f"File exceeds the {MAX_FILE_BYTES}-byte inspection limit.")
        digest.update(chunk)
    return digest.hexdigest()


def _copy_bounded(source, destination) -> None:
    """Copy at most MAX_FILE_BYTES even if the source grows after fstat."""
    total = 0
    while True:
        chunk = source.read(min(64 * 1024, MAX_FILE_BYTES + 1 - total))
        if not chunk:
            break
        total += len(chunk)
        if total > MAX_FILE_BYTES:
            raise EngineError(f"File exceeds the {MAX_FILE_BYTES}-byte inspection limit.")
        destination.write(chunk)


def inspect_file(root: str | Path, relative_path: str) -> dict[str, Any]:
    with _rooted_file(root, relative_path) as (base, path, stream, opened_stat):
        data = stream.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            raise EngineError(f"File exceeds the {MAX_FILE_BYTES}-byte inspection limit.")
        try:
            data.decode("utf-8")
            encoding = "utf-8"
        except UnicodeDecodeError:
            encoding = "binary-or-non-utf8"
        return {
            "status": "PASS",
            "root": str(base),
            "path": path.relative_to(base).as_posix(),
            "size_bytes": opened_stat.st_size,
            "sha256": hashlib.sha256(data).hexdigest(),
            "encoding": encoding,
            "operation": "READ_ONLY",
        }


def diff_files(
    left_root: str | Path, left_path: str,
    right_root: str | Path, right_path: str,
) -> dict[str, Any]:
    with _rooted_file(left_root, left_path) as (left_base, left, left_stream, _):
        left_bytes = left_stream.read(MAX_FILE_BYTES + 1)
    with _rooted_file(right_root, right_path) as (right_base, right, right_stream, _):
        right_bytes = right_stream.read(MAX_FILE_BYTES + 1)
    if len(left_bytes) > MAX_FILE_BYTES or len(right_bytes) > MAX_FILE_BYTES:
        raise EngineError(f"File exceeds the {MAX_FILE_BYTES}-byte inspection limit.")
    left_hash = hashlib.sha256(left_bytes).hexdigest()
    right_hash = hashlib.sha256(right_bytes).hexdigest()
    result: dict[str, Any] = {
        "status": "PASS",
        "left": {"root": str(left_base), "path": left.relative_to(left_base).as_posix(), "sha256": left_hash},
        "right": {"root": str(right_base), "path": right.relative_to(right_base).as_posix(), "sha256": right_hash},
        "equal": left_hash == right_hash,
        "operation": "READ_ONLY",
    }
    try:
        left_lines = left_bytes.decode("utf-8").splitlines(keepends=True)
        right_lines = right_bytes.decode("utf-8").splitlines(keepends=True)
    except UnicodeDecodeError:
        result["diff_type"] = "binary"
        result["diff"] = None
        return result
    result["diff_type"] = "unified"
    result["diff"] = "".join(difflib.unified_diff(
        left_lines, right_lines,
        fromfile=f"a/{left.relative_to(left_base).as_posix()}",
        tofile=f"b/{right.relative_to(right_base).as_posix()}",
    ))
    return result


def copy_preview(source_root: str | Path, source_path: str,
                 destination_root: str | Path, destination_path: str) -> dict[str, Any]:
    with _rooted_file(source_root, source_path) as (source_base, source, source_stream, _):
        source_hash = _sha256_stream(source_stream)
    destination_base = Path(destination_root).expanduser().resolve(strict=True)
    if not destination_base.is_dir():
        raise EngineError("Destination root must be an existing directory.")
    rel = Path(destination_path)
    if rel.is_absolute() or not rel.parts or any(part in ("..", ".") for part in rel.parts):
        raise EngineError("Destination must be a clean relative path inside destination root.")
    target = (destination_base / rel).resolve(strict=False)
    try:
        target.relative_to(destination_base)
    except ValueError as exc:
        raise EngineError("Destination escapes the configured root.") from exc
    if target.exists():
        raise EngineError("Destination already exists; overwrite is not supported.")
    return {
        "status": "PASS",
        "operation": "COPY_PREVIEW_ONLY",
        "source": str(source),
        "source_sha256": source_hash,
        "destination": str(target),
        "destination_exists": False,
        "writes_performed": False,
        "approval_required_for_apply": True,
    }


def copy_apply(source_root: str | Path, source_path: str,
               destination_root: str | Path, destination_path: str) -> dict[str, Any]:
    """Copy to a new destination only; never overwrite existing data."""
    preview = copy_preview(source_root, source_path, destination_root, destination_path)
    target = Path(preview["destination"])
    # Re-check destination immediately before writing. No overwrite path exists.
    if target.exists():
        raise EngineError("Destination appeared after preview; refusing to overwrite.")
    target.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation protects against accidental replacement of an existing file.
    created_by_operation = False
    try:
        with _rooted_file(source_root, source_path) as (_, _, src, _):
            # If exclusive creation fails, this operation owns no destination
            # and must not remove a file created by another process.
            with target.open("xb") as dst:
                created_by_operation = True
                _copy_bounded(src, dst)
    except Exception:
        if created_by_operation:
            try:
                target.unlink(missing_ok=True)
            except OSError:
                pass
        raise
    copied_hash = sha256_file(target)
    if copied_hash != preview["source_sha256"]:
        target.unlink(missing_ok=True)
        raise EngineError("Post-copy SHA-256 mismatch; destination was removed.")
    return {
        **preview,
        "operation": "COPY_APPLIED",
        "writes_performed": True,
        "destination_sha256": copied_hash,
        "status": "PASS",
    }


def _emit(value: dict[str, Any]) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="DCP native source inspection engine")
    sub = parser.add_subparsers(dest="command", required=True)
    inspect_cmd = sub.add_parser("inspect")
    inspect_cmd.add_argument("--root", required=True)
    inspect_cmd.add_argument("--path", required=True)
    diff_cmd = sub.add_parser("diff")
    diff_cmd.add_argument("--left-root", required=True)
    diff_cmd.add_argument("--left-path", required=True)
    diff_cmd.add_argument("--right-root", required=True)
    diff_cmd.add_argument("--right-path", required=True)
    preview_cmd = sub.add_parser("copy-preview")
    for command in (preview_cmd,):
        command.add_argument("--source-root", required=True)
        command.add_argument("--source-path", required=True)
        command.add_argument("--destination-root", required=True)
        command.add_argument("--destination-path", required=True)
    apply_cmd = sub.add_parser("copy-apply", help="Copy to a new path; existing files are never overwritten")
    apply_cmd.add_argument("--source-root", required=True)
    apply_cmd.add_argument("--source-path", required=True)
    apply_cmd.add_argument("--destination-root", required=True)
    apply_cmd.add_argument("--destination-path", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "inspect":
            result = inspect_file(args.root, args.path)
        elif args.command == "diff":
            result = diff_files(args.left_root, args.left_path, args.right_root, args.right_path)
        elif args.command == "copy-preview":
            result = copy_preview(args.source_root, args.source_path, args.destination_root, args.destination_path)
        else:
            result = copy_apply(args.source_root, args.source_path, args.destination_root, args.destination_path)
        _emit(result)
        return 0
    except (EngineError, OSError) as exc:
        _emit({"status": "FAIL", "error": str(exc), "writes_performed": False})
        return 2


if __name__ == "__main__":
    sys.exit(main())

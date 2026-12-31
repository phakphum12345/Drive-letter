"""Verified, non-destructive backup/restore primitives for Research OS data.

Archives contain a versioned manifest and SHA-256 for every regular file.
Restore is dry-run by default; apply refuses to overwrite existing destinations.
No source data is deleted and no encryption key or cloud service is assumed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import stat
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

FORMAT = "research-os-backup"
VERSION = 1
MANIFEST = "research-os-backup-manifest.json"

# Generic ZIP backups are integrity-checked but not encrypted. Keep
# secret-bearing OAuth/session files and Owner Friend data out of them until a
# separately approved encryption and key-management policy exists.
SECRET_FILENAMES = frozenset({
    "oauth_state.json",
    "oauth_token.json",
    "oauth_handoffs.json",
    "identity_oauth_state.json",
    "identity_oauth_token.json",
    "session_secret",
    ".session_secret",
})
OWNER_FRIEND_DIRS = frozenset({"owners", "owner_special", ".research_os_owner_special"})


class BackupError(RuntimeError):
    """Raised when backup evidence or restore safety cannot be verified."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_relative(raw: str) -> PurePosixPath:
    value = PurePosixPath(raw)
    if value.is_absolute() or not value.parts or any(part in {"", ".", ".."} for part in value.parts):
        raise BackupError(f"unsafe archive path: {raw}")
    if value.as_posix() != raw or ":" in raw or "\\" in raw or "\x00" in raw:
        raise BackupError(f"unsafe archive path: {raw}")
    return value


def _excluded_reason(relative: PurePosixPath) -> str | None:
    if relative.name in SECRET_FILENAMES:
        return "secret_material"
    if any(part in OWNER_FRIEND_DIRS for part in relative.parts):
        return "owner_friend_data"
    return None


def build_backup(source: Path, archive: Path) -> dict[str, Any]:
    source = source.expanduser().resolve()
    archive = archive.expanduser().resolve()
    if not source.is_dir():
        raise BackupError(f"data directory not found: {source}")
    if archive.exists():
        raise BackupError(f"backup already exists; refusing overwrite: {archive}")
    if archive == source or source in archive.parents:
        raise BackupError("backup archive must be outside the source data directory")
    files = []
    excluded: list[dict[str, str]] = []
    for path in sorted(source.rglob("*")):
        if path.is_symlink():
            raise BackupError(f"symbolic links are not supported in backup: {path}")
        if path.is_file():
            relative = path.relative_to(source).as_posix()
            safe_relative = _safe_relative(relative)
            reason = _excluded_reason(safe_relative)
            if reason:
                excluded.append({"path": relative, "reason": reason})
                continue
            files.append({"path": relative, "size": path.stat().st_size, "sha256": _sha256(path)})
    if not files:
        raise BackupError("no backup-eligible regular files found in data directory")
    manifest = {
        "format": FORMAT,
        "version": VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "source_label": source.name,
        "file_count": len(files),
        "files": files,
        "excluded_count": len(excluded),
        "excluded_files": excluded,
    }
    archive.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=archive.name + ".", suffix=".tmp", dir=archive.parent)
    os.close(fd)
    temp = Path(temp_name)
    try:
        with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
            bundle.writestr(MANIFEST, json.dumps(manifest, indent=2, sort_keys=True))
            for item in files:
                bundle.write(source / Path(*PurePosixPath(item["path"]).parts), item["path"])
        verify_backup(temp)
        os.replace(temp, archive)
    finally:
        if temp.exists():
            temp.unlink()
    return manifest


def verify_backup(archive: Path) -> dict[str, Any]:
    archive = archive.expanduser().resolve()
    if not archive.is_file():
        raise BackupError(f"backup archive not found: {archive}")
    try:
        with zipfile.ZipFile(archive, "r") as bundle:
            names = bundle.namelist()
            if len(names) != len(set(names)):
                raise BackupError("archive contains duplicate paths")
            if MANIFEST not in names:
                raise BackupError("backup manifest is missing")
            manifest = json.loads(bundle.read(MANIFEST))
            if not isinstance(manifest, dict):
                raise BackupError("backup manifest must be a JSON object")
            if manifest.get("format") != FORMAT or manifest.get("version") != VERSION:
                raise BackupError("unsupported backup format or version")
            listed = manifest.get("files")
            if not isinstance(listed, list) or manifest.get("file_count") != len(listed):
                raise BackupError("manifest file inventory is invalid")
            expected = {MANIFEST}
            for item in listed:
                if not isinstance(item, dict):
                    raise BackupError("manifest file entry must be an object")
                raw_path = item.get("path")
                if not isinstance(raw_path, str):
                    raise BackupError("manifest file path must be a string")
                relative = _safe_relative(raw_path).as_posix()
                if relative in expected:
                    raise BackupError("manifest contains duplicate file path")
                expected.add(relative)
                info = bundle.getinfo(relative)
                if stat.S_ISLNK(info.external_attr >> 16):
                    raise BackupError(f"symbolic link entry is forbidden: {relative}")
                size = item.get("size")
                digest = item.get("sha256")
                if isinstance(size, bool) or not isinstance(size, int) or size < 0:
                    raise BackupError(f"manifest file size is invalid: {relative}")
                if not isinstance(digest, str) or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
                    raise BackupError(f"manifest checksum is invalid: {relative}")
                data_hash = hashlib.sha256(bundle.read(info)).hexdigest()
                if info.file_size != size or data_hash != digest:
                    raise BackupError(f"checksum or size mismatch: {relative}")
            if set(names) != expected:
                raise BackupError("archive contains unmanifested or missing entries")
            excluded = manifest.get("excluded_files", [])
            if not isinstance(excluded, list) or manifest.get("excluded_count", len(excluded)) != len(excluded):
                raise BackupError("manifest excluded file inventory is invalid")
            excluded_paths: set[str] = set()
            for item in excluded:
                if not isinstance(item, dict):
                    raise BackupError("manifest excluded file entry must be an object")
                raw_path = item.get("path")
                reason = item.get("reason")
                if not isinstance(raw_path, str) or not isinstance(reason, str) or not reason:
                    raise BackupError("manifest excluded file entry is invalid")
                relative = _safe_relative(raw_path).as_posix()
                if relative in excluded_paths or relative == MANIFEST or relative in expected:
                    raise BackupError("manifest excluded file inventory is invalid")
                excluded_paths.add(relative)
            return manifest
    except (zipfile.BadZipFile, KeyError, json.JSONDecodeError, OSError, TypeError, ValueError) as exc:
        if isinstance(exc, BackupError):
            raise
        raise BackupError(f"backup verification failed: {exc}") from exc


def restore_backup(archive: Path, destination: Path, *, apply: bool = False) -> dict[str, Any]:
    manifest = verify_backup(archive)
    destination = Path(os.path.abspath(destination.expanduser()))
    # Reject symlinks in every existing path component, not only the final
    # destination. A symlinked parent could otherwise redirect a new directory.
    for component in (destination, *destination.parents):
        if component.is_symlink():
            raise BackupError("restore destination path must not contain symbolic links")
    destination = destination.resolve()
    if destination.exists() and not destination.is_dir():
        raise BackupError("restore destination exists and is not a directory")
    conflicts = []
    for item in manifest["files"]:
        target = destination / Path(*PurePosixPath(item["path"]).parts)
        if target.exists():
            conflicts.append(item["path"])
    report = {
        "status": "BLOCKED" if conflicts else ("APPLIED" if apply else "DRY_RUN"),
        "destination": str(destination),
        "file_count": manifest["file_count"],
        "conflicts": conflicts,
        "overwrites": 0,
        "source_deleted": False,
    }
    if conflicts:
        raise BackupError("restore would overwrite existing files: " + ", ".join(conflicts[:10]))
    if not apply:
        return report

    destination.parent.mkdir(parents=True, exist_ok=True)
    staging: Path | None = Path(tempfile.mkdtemp(prefix=destination.name + ".restore-", dir=destination.parent))
    try:
        with zipfile.ZipFile(archive, "r") as bundle:
            for item in manifest["files"]:
                relative = _safe_relative(item["path"])
                target = staging / Path(*relative.parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                with bundle.open(relative.as_posix()) as src, target.open("xb") as dst:
                    shutil.copyfileobj(src, dst)
        if destination.exists() and any(destination.iterdir()):
            raise BackupError("restore destination changed during restore; refusing to overwrite")
        if destination.exists():
            destination.rmdir()
        os.replace(staging, destination)
        staging = None
        return report
    finally:
        if staging is not None and staging.exists():
            shutil.rmtree(staging, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    backup = sub.add_parser("backup")
    backup.add_argument("--source", type=Path, required=True)
    backup.add_argument("--archive", type=Path, required=True)
    verify = sub.add_parser("verify")
    verify.add_argument("--archive", type=Path, required=True)
    restore = sub.add_parser("restore")
    restore.add_argument("--archive", type=Path, required=True)
    restore.add_argument("--destination", type=Path, required=True)
    restore.add_argument("--apply", action="store_true", help="apply after verification; default is dry-run")
    args = parser.parse_args()
    try:
        if args.command == "backup":
            result = build_backup(args.source, args.archive)
        elif args.command == "verify":
            result = verify_backup(args.archive)
        else:
            result = restore_backup(args.archive, args.destination, apply=args.apply)
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0
    except BackupError as exc:
        print(json.dumps({"status": "BLOCKED", "error": str(exc)}, indent=2))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

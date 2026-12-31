"""Owner-scoped signed plugin manifest validation and lifecycle.

This module deliberately does not execute plugin code. It stores only signed
metadata and explicit owner grants; execution isolation must be provided by a
separate sandbox runtime.
"""
from __future__ import annotations

import copy
import hashlib
import hmac
import json
import os
import re
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class MarketplaceError(ValueError):
    """A fail-closed marketplace validation or lifecycle error."""


ALLOWED_CAPABILITIES = {
    "read:project",
    "read:evidence",
    "read:files",
    "write:notes",
}
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,127}$")
_VERSION_RE = re.compile(r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")
_DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
_SECRET_KEY_MARKERS = ("secret", "token", "password", "passwd", "private_key", "api_key", "credential")


def _fail(code: str, detail: str = "") -> None:
    raise MarketplaceError(code if not detail else f"{code}: {detail}")


def _canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sign_manifest(manifest: dict[str, Any], secret: bytes | str) -> dict[str, Any]:
    """Return a copy of *manifest* with a canonical HMAC-SHA256 signature."""
    if isinstance(secret, str):
        secret = secret.encode("utf-8")
    if not isinstance(manifest, dict):
        _fail("manifest_invalid", "manifest must be an object")
    unsigned = {key: copy.deepcopy(value) for key, value in manifest.items() if key != "signature"}
    digest = hmac.new(secret, _canonical(unsigned), hashlib.sha256).hexdigest()
    unsigned["signature"] = "hmac-sha256:" + digest
    return unsigned


def _version_tuple(version: str) -> tuple[int, int, int]:
    core = re.split(r"[-+]", version, maxsplit=1)[0]
    return tuple(int(part) for part in core.split(".")[:3])  # type: ignore[return-value]


def _safe_relative_path(value: Any, code: str) -> str:
    if not isinstance(value, str) or not value or "\x00" in value or "\\" in value:
        _fail(code)
    if value.startswith("/") or re.match(r"^[A-Za-z]:", value):
        _fail(code)
    parts = value.split("/")
    if any(part in ("", ".", "..") for part in parts):
        _fail(code)
    return value


def _check_no_secret_material(value: Any) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            if isinstance(key, str) and any(marker in key.lower() for marker in _SECRET_KEY_MARKERS):
                _fail("secret_material_forbidden")
            _check_no_secret_material(child)
    elif isinstance(value, list):
        for child in value:
            _check_no_secret_material(child)
    elif isinstance(value, (str, bytes)) and len(value) > 32:
        # No special scan of normal strings; secret storage is forbidden by key policy.
        return


class PluginMarketplace:
    """Persistent, owner-scoped plugin lifecycle store with signed manifests."""

    def __init__(
        self,
        store_dir: str | os.PathLike[str],
        *,
        publishers: dict[str, dict[str, Any] | bytes | str],
        platform_version: str = "1.0.0",
    ) -> None:
        self.store_dir = Path(store_dir)
        self.store_dir.mkdir(parents=True, exist_ok=True)
        self.publishers = publishers
        self.platform_version = platform_version
        self._lock = threading.RLock()
        self._state_path = self.store_dir / "state.json"
        self._audit_path = self.store_dir / "audit.jsonl"
        self._state = self._load_state()

    # ------------------------------------------------------------------ store
    def _load_state(self) -> dict[str, Any]:
        if not self._state_path.is_file():
            return {"installed": {}, "versions": {}, "operations": {}}
        try:
            state = json.loads(self._state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _fail("state_corrupt")
        if not isinstance(state, dict):
            _fail("state_corrupt")
        state.setdefault("installed", {})
        state.setdefault("versions", {})
        state.setdefault("operations", {})
        return state

    def _save_state(self) -> None:
        payload = json.dumps(self._state, sort_keys=True, ensure_ascii=False, indent=2)
        fd, tmp_name = tempfile.mkstemp(prefix=".state-", dir=str(self.store_dir))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, self._state_path)
        finally:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)

    def _audit(self, operation: str, actor: dict[str, Any], plugin_id: str, version: str, outcome: str) -> None:
        entry = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "operation": operation,
            "plugin_id": plugin_id,
            "version": version,
            "actor": actor.get("id"),
            "tenant": actor.get("tenant"),
            "outcome": outcome,
        }
        with self._audit_path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(entry, sort_keys=True, ensure_ascii=False) + "\n")
            handle.flush()
            os.fsync(handle.fileno())

    # ------------------------------------------------------------- validation
    def _require_owner(self, actor: Any) -> dict[str, Any]:
        if not isinstance(actor, dict) or actor.get("role") != "owner" or not actor.get("id"):
            _fail("owner_required")
        if not actor.get("tenant"):
            _fail("tenant_scope_mismatch")
        return actor

    def _publisher_key(self, publisher: str) -> bytes:
        if publisher not in self.publishers:
            _fail("publisher_unknown")
        config = self.publishers[publisher]
        if isinstance(config, dict):
            if config.get("revoked"):
                _fail("publisher_revoked")
            secret = config.get("secret")
        else:
            secret = config
        if isinstance(secret, str):
            secret = secret.encode("utf-8")
        if not isinstance(secret, (bytes, bytearray)) or not secret:
            _fail("publisher_unknown")
        return bytes(secret)

    def validate_manifest(self, manifest: Any) -> dict[str, Any]:
        if not isinstance(manifest, dict):
            _fail("manifest_invalid")
        allowed_keys = {
            "schema_version", "id", "version", "publisher", "package_digest",
            "signature", "entrypoint", "files", "capabilities", "min_platform",
            "runtime", "dependencies", "metadata", "description", "license",
        }
        extra = set(manifest) - allowed_keys
        if extra:
            _fail("manifest_field_unknown")
        _check_no_secret_material(manifest.get("metadata", {}))
        _check_no_secret_material({k: v for k, v in manifest.items() if k not in {
            "signature", "package_digest", "publisher", "entrypoint", "files"
        }})
        if manifest.get("schema_version") != 1:
            _fail("schema_version_invalid")
        plugin_id = manifest.get("id")
        if not isinstance(plugin_id, str) or not _ID_RE.match(plugin_id) or ".." in plugin_id:
            _fail("id_invalid")
        version = manifest.get("version")
        if not isinstance(version, str) or not _VERSION_RE.match(version):
            _fail("version_invalid")
        publisher = manifest.get("publisher")
        if not isinstance(publisher, str) or not _ID_RE.match(publisher):
            _fail("publisher_invalid")
        publisher_key = self._publisher_key(publisher)

        signature = manifest.get("signature")
        if not isinstance(signature, str) or not signature:
            _fail("signature_required")
        if not signature.startswith("hmac-sha256:"):
            _fail("signature_invalid")
        unsigned = {key: copy.deepcopy(value) for key, value in manifest.items() if key != "signature"}
        expected = "hmac-sha256:" + hmac.new(publisher_key, _canonical(unsigned), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            _fail("signature_invalid")

        digest = manifest.get("package_digest")
        if not isinstance(digest, str) or not _DIGEST_RE.match(digest):
            _fail("package_digest_invalid")
        _safe_relative_path(manifest.get("entrypoint"), "entrypoint_invalid")
        files = manifest.get("files", [])
        if not isinstance(files, list):
            _fail("file_path_invalid")
        for item in files:
            _safe_relative_path(item, "file_path_invalid")

        capabilities = manifest.get("capabilities", [])
        if not isinstance(capabilities, list):
            _fail("capability_invalid")
        if len(capabilities) > 16 or len(set(capabilities)) != len(capabilities):
            _fail("capability_invalid")
        for capability in capabilities:
            if not isinstance(capability, str) or capability not in ALLOWED_CAPABILITIES:
                _fail("capability_invalid")

        min_platform = manifest.get("min_platform")
        if not isinstance(min_platform, str) or not _VERSION_RE.match(min_platform):
            _fail("min_platform_invalid")
        if _version_tuple(self.platform_version) < _version_tuple(min_platform):
            _fail("platform_incompatible")
        runtime = manifest.get("runtime")
        if not isinstance(runtime, str) or not runtime.strip() or len(runtime) > 80:
            _fail("runtime_invalid")

        dependencies = manifest.get("dependencies", [])
        if not isinstance(dependencies, list) or len(dependencies) > 32:
            _fail("dependency_invalid")
        seen_deps: set[str] = set()
        for dep in dependencies:
            if not isinstance(dep, dict) or set(dep) != {"id", "version"}:
                _fail("dependency_invalid")
            dep_id, dep_version = dep.get("id"), dep.get("version")
            if (not isinstance(dep_id, str) or not _ID_RE.match(dep_id) or ".." in dep_id
                    or not isinstance(dep_version, str) or not _VERSION_RE.match(dep_version)
                    or dep_id in seen_deps or dep_id == plugin_id):
                _fail("dependency_invalid")
            seen_deps.add(dep_id)

        metadata = manifest.get("metadata", {})
        if metadata is not None and not isinstance(metadata, dict):
            _fail("manifest_invalid")
        return copy.deepcopy(manifest)

    # ------------------------------------------------------------- operations
    def _operation_key(self, operation_id: Any) -> str:
        if not isinstance(operation_id, str) or not operation_id or len(operation_id) > 128:
            _fail("operation_id_invalid")
        return operation_id

    def _begin_operation(
        self,
        operation_id: str,
        request: dict[str, Any],
        actor: dict[str, Any],
    ) -> tuple[str, dict[str, Any] | None]:
        self._require_owner(actor)
        key = self._operation_key(operation_id)
        request_hash = hashlib.sha256(_canonical(request)).hexdigest()
        existing = self._state["operations"].get(key)
        if existing is not None:
            if existing.get("request_hash") != request_hash or existing.get("tenant") != actor.get("tenant"):
                _fail("operation_id_conflict")
            return key, copy.deepcopy(existing.get("result"))
        return key, None

    def _finish_operation(
        self,
        operation_id: str,
        request: dict[str, Any],
        actor: dict[str, Any],
        result: dict[str, Any],
    ) -> None:
        request_hash = hashlib.sha256(_canonical(request)).hexdigest()
        self._state["operations"][operation_id] = {
            "request_hash": request_hash,
            "tenant": actor.get("tenant"),
            "result": copy.deepcopy(result),
        }

    def _require_plugin_scope(self, record: dict[str, Any], actor: dict[str, Any]) -> None:
        self._require_owner(actor)
        if record.get("tenant") != actor.get("tenant"):
            _fail("tenant_scope_mismatch")

    def _check_dependencies(self, manifest: dict[str, Any]) -> None:
        for dep in manifest.get("dependencies", []):
            current = self._state["installed"].get(dep["id"])
            if not current or current.get("version") != dep["version"]:
                _fail("dependency_missing")

    def preview(self, manifest: Any) -> dict[str, Any]:
        with self._lock:
            valid = self.validate_manifest(manifest)
            current = self._state["installed"].get(valid["id"])
            return {
                "id": valid["id"],
                "version": valid["version"],
                "publisher": valid["publisher"],
                "package_digest": valid["package_digest"],
                "capabilities": sorted(valid.get("capabilities", [])),
                "granted_capabilities": list(current.get("granted_capabilities", [])) if current else [],
                "installed": bool(current),
                "active_version": current.get("version") if current else None,
                "requires_owner_confirmation": True,
                "requires_secret_handoff": False,
            }

    def get(self, plugin_id: str) -> dict[str, Any] | None:
        with self._lock:
            current = self._state["installed"].get(plugin_id)
            return copy.deepcopy(current) if current else None

    def list_installed(self) -> list[dict[str, Any]]:
        with self._lock:
            return [copy.deepcopy(self._state["installed"][key]) for key in sorted(self._state["installed"])]

    def install(
        self,
        manifest: Any,
        *,
        actor: dict[str, Any],
        operation_id: str,
        confirm: bool,
        artifact: bytes | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            valid = self.validate_manifest(manifest)
            plugin_id = valid["id"]
            request = {
                "action": "install", "plugin_id": plugin_id, "version": valid["version"],
                "package_digest": valid["package_digest"],
            }
            key, prior = self._begin_operation(operation_id, request, actor)
            if prior is not None:
                return prior
            if not confirm:
                _fail("owner_confirmation_required")
            if not isinstance(artifact, (bytes, bytearray)):
                _fail("artifact_required")
            actual_digest = "sha256:" + hashlib.sha256(bytes(artifact)).hexdigest()
            if not hmac.compare_digest(actual_digest, valid["package_digest"]):
                _fail("artifact_digest_mismatch")
            self._check_dependencies(valid)

            existing = self._state["installed"].get(plugin_id)
            if existing is not None and existing.get("tenant") != actor.get("tenant"):
                _fail("tenant_scope_mismatch")
            versions = self._state["versions"].setdefault(plugin_id, {})
            if existing is not None:
                versions.setdefault(existing["version"], copy.deepcopy(existing["manifest"]))
            versions[valid["version"]] = copy.deepcopy(valid)
            record = {
                "id": plugin_id,
                "tenant": actor.get("tenant"),
                "version": valid["version"],
                "publisher": valid["publisher"],
                "package_digest": valid["package_digest"],
                "manifest": copy.deepcopy(valid),
                "status": "installed",
                "enabled": False,
                "granted_capabilities": [],
            }
            self._state["installed"][plugin_id] = record
            result = copy.deepcopy(record)
            self._finish_operation(key, request, actor, result)
            self._save_state()
            self._audit("install" if existing is None else "update", actor, plugin_id, valid["version"], "ok")
            return result

    def enable(
        self,
        plugin_id: str,
        capabilities: list[str],
        *,
        actor: dict[str, Any],
        operation_id: str,
        confirm: bool,
    ) -> dict[str, Any]:
        with self._lock:
            record = self._state["installed"].get(plugin_id)
            if record is None:
                _fail("plugin_not_installed")
            self._require_plugin_scope(record, actor)
            if not isinstance(capabilities, list) or any(not isinstance(item, str) for item in capabilities):
                _fail("capability_invalid")
            if len(set(capabilities)) != len(capabilities):
                _fail("capability_invalid")
            request = {"action": "enable", "plugin_id": plugin_id, "capabilities": sorted(capabilities)}
            key, prior = self._begin_operation(operation_id, request, actor)
            if prior is not None:
                return prior
            if not confirm:
                _fail("owner_confirmation_required")
            declared = set(record["manifest"].get("capabilities", []))
            if any(capability not in declared for capability in capabilities):
                _fail("capability_not_declared")
            record["granted_capabilities"] = sorted(capabilities)
            record["status"] = "enabled" if capabilities else "disabled"
            record["enabled"] = bool(capabilities)
            result = copy.deepcopy(record)
            self._finish_operation(key, request, actor, result)
            self._save_state()
            self._audit("enable", actor, plugin_id, record["version"], "ok")
            return result

    def disable(
        self,
        plugin_id: str,
        *,
        actor: dict[str, Any],
        operation_id: str,
        confirm: bool,
    ) -> dict[str, Any]:
        with self._lock:
            record = self._state["installed"].get(plugin_id)
            if record is None:
                _fail("plugin_not_installed")
            self._require_plugin_scope(record, actor)
            request = {"action": "disable", "plugin_id": plugin_id}
            key, prior = self._begin_operation(operation_id, request, actor)
            if prior is not None:
                return prior
            if not confirm:
                _fail("owner_confirmation_required")
            record["granted_capabilities"] = []
            record["enabled"] = False
            record["status"] = "disabled"
            result = copy.deepcopy(record)
            self._finish_operation(key, request, actor, result)
            self._save_state()
            self._audit("disable", actor, plugin_id, record["version"], "ok")
            return result

    def rollback(
        self,
        plugin_id: str,
        target_version: str,
        *,
        actor: dict[str, Any],
        operation_id: str,
        confirm: bool,
    ) -> dict[str, Any]:
        with self._lock:
            record = self._state["installed"].get(plugin_id)
            if record is None:
                _fail("plugin_not_installed")
            self._require_plugin_scope(record, actor)
            if not isinstance(target_version, str) or not _VERSION_RE.match(target_version):
                _fail("version_invalid")
            request = {"action": "rollback", "plugin_id": plugin_id, "target_version": target_version}
            key, prior = self._begin_operation(operation_id, request, actor)
            if prior is not None:
                return prior
            if not confirm:
                _fail("owner_confirmation_required")
            target = self._state["versions"].get(plugin_id, {}).get(target_version)
            if target is None:
                _fail("rollback_target_missing")
            # Verify retained signature again before restoring.
            self.validate_manifest(target)
            self._state["versions"][plugin_id][record["version"]] = copy.deepcopy(record["manifest"])
            restored = {
                "id": plugin_id,
                "tenant": actor.get("tenant"),
                "version": target_version,
                "publisher": target["publisher"],
                "package_digest": target["package_digest"],
                "manifest": copy.deepcopy(target),
                "status": "installed",
                "enabled": False,
                "granted_capabilities": [],
            }
            self._state["installed"][plugin_id] = restored
            result = copy.deepcopy(restored)
            self._finish_operation(key, request, actor, result)
            self._save_state()
            self._audit("rollback", actor, plugin_id, target_version, "ok")
            return result

    def uninstall(
        self,
        plugin_id: str,
        *,
        actor: dict[str, Any],
        operation_id: str,
        confirm: bool,
    ) -> dict[str, Any]:
        with self._lock:
            record = self._state["installed"].get(plugin_id)
            if record is None:
                _fail("plugin_not_installed")
            self._require_plugin_scope(record, actor)
            request = {"action": "uninstall", "plugin_id": plugin_id}
            key, prior = self._begin_operation(operation_id, request, actor)
            if prior is not None:
                return prior
            if not confirm:
                _fail("owner_confirmation_required")
            version = record["version"]
            self._state["versions"].setdefault(plugin_id, {})[version] = copy.deepcopy(record["manifest"])
            del self._state["installed"][plugin_id]
            result = {"id": plugin_id, "version": version, "status": "uninstalled", "enabled": False,
                      "granted_capabilities": []}
            self._finish_operation(key, request, actor, result)
            self._save_state()
            self._audit("uninstall", actor, plugin_id, version, "ok")
            return result

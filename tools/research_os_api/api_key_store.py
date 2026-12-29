"""Canonical persistence boundary for Research OS API-key records.

The API-key lifecycle manager owns credential generation and verification
semantics. This module owns the persistence contract so runtime integrations
do not depend on an in-memory dictionary implementation.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
import json
import os
from pathlib import Path
import tempfile
import threading
from typing import Protocol


@dataclass(frozen=True)
class StoredAPIKey:
    key_id: str
    principal_id: str
    fingerprint: str
    digest: str
    scopes: frozenset[str]
    created_at: datetime
    expires_at: datetime | None
    revoked_at: datetime | None = None
    operation_id: str | None = None


class APIKeyStore(Protocol):
    """Minimal canonical persistence contract for API-key records."""

    def put(self, record: StoredAPIKey) -> None: ...
    def get(self, key_id: str) -> StoredAPIKey | None: ...
    def find_by_digest(self, digest: str) -> StoredAPIKey | None: ...
    def revoke(self, key_id: str, revoked_at: datetime, operation_id: str | None = None) -> StoredAPIKey: ...
    def rotate(self, old_key_id: str, expected_principal_id: str, new_record: StoredAPIKey, revoked_at: datetime, operation_id: str | None = None) -> tuple[StoredAPIKey, StoredAPIKey]: ...
    def list(self, principal_id: str | None = None) -> tuple[StoredAPIKey, ...]: ...


class InMemoryAPIKeyStore:
    """Deterministic test/development adapter for the canonical store contract."""

    def __init__(self) -> None:
        self._records: dict[str, StoredAPIKey] = {}
        self._lock = threading.RLock()

    def put(self, record: StoredAPIKey) -> None:
        with self._lock:
            self._records[record.key_id] = record

    def get(self, key_id: str) -> StoredAPIKey | None:
        with self._lock:
            return self._records.get(key_id)

    def find_by_digest(self, digest: str) -> StoredAPIKey | None:
        with self._lock:
            for record in self._records.values():
                if record.digest == digest:
                    return record
            return None

    def revoke(self, key_id: str, revoked_at: datetime, operation_id: str | None = None) -> StoredAPIKey:
        with self._lock:
            record = self._records.get(key_id)
            if record is None:
                raise KeyError(key_id)
            if record.revoked_at is not None:
                return record
            updated = StoredAPIKey(record.key_id, record.principal_id, record.fingerprint, record.digest, record.scopes, record.created_at, record.expires_at, revoked_at, operation_id)
            self._records[key_id] = updated
            return updated

    def rotate(self, old_key_id: str, expected_principal_id: str, new_record: StoredAPIKey, revoked_at: datetime, operation_id: str | None = None) -> tuple[StoredAPIKey, StoredAPIKey]:
        with self._lock:
            current = self._records.get(old_key_id)
            if current is None or current.principal_id != expected_principal_id:
                raise KeyError(old_key_id)
            if current.revoked_at is not None:
                raise ValueError("key is already revoked")
            if new_record.principal_id != expected_principal_id:
                raise ValueError("replacement key principal does not match")
            if new_record.key_id in self._records or any(item.digest == new_record.digest for item in self._records.values()):
                raise ValueError("replacement key identity already exists")
            new_record = replace(new_record, operation_id=operation_id or new_record.operation_id)
            revoked = StoredAPIKey(current.key_id, current.principal_id, current.fingerprint, current.digest, current.scopes, current.created_at, current.expires_at, revoked_at, operation_id)
            updated = dict(self._records)
            updated[old_key_id] = revoked
            updated[new_record.key_id] = new_record
            self._records = updated
            return revoked, new_record

    def list(self, principal_id: str | None = None) -> tuple[StoredAPIKey, ...]:
        with self._lock:
            values = tuple(self._records.values())
        if principal_id is None:
            return values
        return tuple(record for record in values if record.principal_id == principal_id)


class JsonAPIKeyStore:
    """Durable API-key adapter; stores digests/fingerprints only, never raw secrets."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        if not self.path.exists():
            self._write({})

    def _read(self) -> dict[str, dict]:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError) as exc:
            raise RuntimeError("API-key store is unavailable or corrupt") from exc

    def _write(self, data: dict[str, dict]) -> None:
        fd, tmp = tempfile.mkstemp(prefix=self.path.name + ".", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(data, handle, sort_keys=True, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, self.path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    @staticmethod
    def _encode(record: StoredAPIKey) -> dict:
        return {
            "key_id": record.key_id,
            "principal_id": record.principal_id,
            "fingerprint": record.fingerprint,
            "digest": record.digest,
            "scopes": sorted(record.scopes),
            "created_at": record.created_at.isoformat(),
            "expires_at": record.expires_at.isoformat() if record.expires_at else None,
            "revoked_at": record.revoked_at.isoformat() if record.revoked_at else None,
            "operation_id": record.operation_id,
        }

    @staticmethod
    def _decode(payload: dict) -> StoredAPIKey:
        return StoredAPIKey(
            payload["key_id"], payload["principal_id"], payload["fingerprint"],
            payload["digest"], frozenset(payload.get("scopes", [])),
            datetime.fromisoformat(payload["created_at"]),
            datetime.fromisoformat(payload["expires_at"]) if payload.get("expires_at") else None,
            datetime.fromisoformat(payload["revoked_at"]) if payload.get("revoked_at") else None,
            payload.get("operation_id"),
        )

    def put(self, record: StoredAPIKey) -> None:
        with self._lock:
            data = self._read()
            data[record.key_id] = self._encode(record)
            self._write(data)

    def get(self, key_id: str) -> StoredAPIKey | None:
        with self._lock:
            value = self._read().get(key_id)
            return self._decode(value) if value else None

    def find_by_digest(self, digest: str) -> StoredAPIKey | None:
        with self._lock:
            for value in self._read().values():
                if value.get("digest") == digest:
                    return self._decode(value)
        return None

    def revoke(self, key_id: str, revoked_at: datetime, operation_id: str | None = None) -> StoredAPIKey:
        with self._lock:
            current = self.get(key_id)
            if current is None:
                raise KeyError(key_id)
            updated = StoredAPIKey(
                current.key_id, current.principal_id, current.fingerprint, current.digest,
                current.scopes, current.created_at, current.expires_at,
                current.revoked_at or revoked_at, operation_id or current.operation_id,
            )
            self.put(updated)
            return updated

    def rotate(self, old_key_id: str, expected_principal_id: str, new_record: StoredAPIKey, revoked_at: datetime, operation_id: str | None = None) -> tuple[StoredAPIKey, StoredAPIKey]:
        """Replace an active key and add its successor in one atomic file publish."""
        with self._lock:
            data = self._read()
            current_payload = data.get(old_key_id)
            if current_payload is None:
                raise KeyError(old_key_id)
            current = self._decode(current_payload)
            if current.principal_id != expected_principal_id:
                raise KeyError(old_key_id)
            if current.revoked_at is not None:
                raise ValueError("key is already revoked")
            if new_record.principal_id != expected_principal_id:
                raise ValueError("replacement key principal does not match")
            if new_record.key_id in data or any(item.get("digest") == new_record.digest for item in data.values()):
                raise ValueError("replacement key identity already exists")
            new_record = replace(new_record, operation_id=operation_id or new_record.operation_id)
            revoked = StoredAPIKey(current.key_id, current.principal_id, current.fingerprint, current.digest, current.scopes, current.created_at, current.expires_at, revoked_at, operation_id)
            replacement = dict(data)
            replacement[old_key_id] = self._encode(revoked)
            replacement[new_record.key_id] = self._encode(new_record)
            self._write(replacement)
            return revoked, new_record

    def list(self, principal_id: str | None = None) -> tuple[StoredAPIKey, ...]:
        with self._lock:
            values = tuple(self._decode(value) for value in self._read().values())
        if principal_id is None:
            return values
        return tuple(value for value in values if value.principal_id == principal_id)

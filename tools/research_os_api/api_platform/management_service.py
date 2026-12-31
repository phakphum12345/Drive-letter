"""Durable management-plane registry and service for Research OS APIs.

This module owns metadata/lifecycle only. Runtime authorization, quota, budget,
admission, routing, usage accounting, and evidence remain canonical elsewhere.
"""
from __future__ import annotations

import json
import os
import secrets
import tempfile
import threading
import uuid
from dataclasses import asdict, fields, replace
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Type

from tools.research_os_api.api_key_store import JsonAPIKeyStore
from tools.research_os_api.api_keys import APIKeyManager
from tools.research_os_api.api_management_models import (
    API, APIEndpoint, APIKey, APIVersion, APIProduct, Application,
    DeveloperPortalMetadata, Entitlement, GatewayRoute, Lifecycle, Organization,
    Plan, Project, Scope, VersionPublication, Webhook,
)
from tools.research_os_api.api_platform.api_management_registry import ManagementRegistry

RESOURCE_TYPES: dict[str, Type[Any]] = {
    "organizations": Organization,
    "projects": Project,
    "applications": Application,
    "apis": API,
    "versions": APIVersion,
    "endpoints": APIEndpoint,
    "scopes": Scope,
    "api_keys": APIKey,
    "plans": Plan,
    "entitlements": Entitlement,
    "routes": GatewayRoute,
    "webhooks": Webhook,
    "products": APIProduct,
    "portals": DeveloperPortalMetadata,
}
ID_FIELDS = {
    "organizations": "organization_id", "projects": "project_id",
    "applications": "application_id", "apis": "api_id", "versions": "version_id",
    "endpoints": "endpoint_id", "scopes": "scope_id", "api_keys": "key_id",
    "plans": "plan_id", "entitlements": "entitlement_id", "routes": "route_id",
    "webhooks": "webhook_id", "products": "product_id", "portals": "project_id",
}
TUPLE_FIELDS = {
    "endpoints": {"scopes"}, "api_keys": {"scopes"}, "entitlements": {"scope_ids", "policy_ids"},
    "plans": {"entitlement_ids"}, "webhooks": {"event_types"}, "products": {"api_ids", "plan_ids"},
    "portals": {"sdk_languages"},
}
DATETIME_FIELDS = {"api_keys": {"created_at", "expires_at", "revoked_at"}}
RELATION_ORDER = ("organizations", "projects", "applications", "apis", "versions",
                  "scopes", "endpoints", "plans", "entitlements", "api_keys",
                  "routes", "webhooks", "products", "portals")


def _jsonable(value: Any) -> Any:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, tuple):
        return [_jsonable(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if hasattr(value, "__dataclass_fields__"):
        return {k: _jsonable(v) for k, v in asdict(value).items()}
    return value


def _decode(resource: str, payload: dict[str, Any]) -> Any:
    cls = RESOURCE_TYPES[resource]
    data = dict(payload)
    for name in TUPLE_FIELDS.get(resource, set()):
        if name in data:
            data[name] = tuple(data[name] or ())
    for name in DATETIME_FIELDS.get(resource, set()):
        value = data.get(name)
        data[name] = datetime.fromisoformat(value) if isinstance(value, str) and value else None
    if cls in (API, Plan) and isinstance(data.get("lifecycle"), str):
        data["lifecycle"] = Lifecycle(data["lifecycle"])
    return cls(**{field.name: data[field.name] for field in fields(cls) if field.name in data})


class JsonManagementStore:
    """Atomic JSON persistence for management metadata; secrets are never stored here."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        if not self.path.exists():
            self._write({"resources": {resource: {} for resource in RESOURCE_TYPES}, "audit": []})

    def _read(self) -> dict[str, Any]:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError) as exc:
            raise RuntimeError("management store is unavailable or corrupt") from exc

    def _write(self, value: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp = tempfile.mkstemp(prefix=self.path.name + ".", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(value, handle, ensure_ascii=False, indent=2, sort_keys=True)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp, self.path)
        finally:
            if os.path.exists(temp):
                os.unlink(temp)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return self._read()

    def put(self, resource: str, identifier: str, payload: dict[str, Any]) -> None:
        with self._lock:
            state = self._read()
            state["resources"].setdefault(resource, {})[identifier] = _jsonable(payload)
            self._write(state)

    def put_with_audit(
        self,
        resource: str,
        identifier: str,
        payload: dict[str, Any],
        *,
        actor: str,
        action: str,
        outcome: str = "success",
    ) -> None:
        """Persist a metadata mutation and its audit event in one atomic file replace."""
        with self._lock:
            state = self._read()
            state["resources"].setdefault(resource, {})[identifier] = _jsonable(payload)
            state.setdefault("audit", []).append({
                "actor": actor,
                "resource": resource,
                "identifier": identifier,
                "action": action,
                "outcome": outcome,
                "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            })
            self._write(state)

    def begin_key_rotation(self, operation_id: str, intent: dict[str, Any]) -> None:
        with self._lock:
            state = self._read()
            pending = state.setdefault("pending_key_rotations", {})
            existing = pending.get(operation_id)
            if existing is not None and existing != _jsonable(intent):
                raise ValueError("key rotation operation identity conflict")
            pending[operation_id] = _jsonable(intent)
            self._write(state)

    def commit_key_rotation(
        self, operation_id: str, old_payload: dict[str, Any],
        new_payload: dict[str, Any], *, actor: str, recovered: bool = False,
    ) -> None:
        """Commit both key metadata rows and audit events, clearing the recovery journal atomically."""
        with self._lock:
            state = self._read()
            pending = state.setdefault("pending_key_rotations", {})
            if operation_id not in pending:
                raise KeyError("pending key rotation not found")
            resources = state.setdefault("resources", {})
            keys = resources.setdefault("api_keys", {})
            old_id = str(old_payload["key_id"])
            new_id = str(new_payload["key_id"])
            keys[old_id] = _jsonable(old_payload)
            keys[new_id] = _jsonable(new_payload)
            timestamp = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            suffix = "recovered_abandoned" if recovered else "rotate"
            state.setdefault("audit", []).extend([
                {"actor": actor, "resource": "api_keys", "identifier": old_id,
                 "action": suffix + "_revoke_old", "outcome": "recovered" if recovered else "success",
                 "timestamp": timestamp},
                {"actor": actor, "resource": "api_keys", "identifier": new_id,
                 "action": suffix + "_revoke_replacement" if recovered else "rotate_create",
                 "outcome": "recovered" if recovered else "success", "timestamp": timestamp},
            ])
            pending.pop(operation_id, None)
            self._write(state)

    def pending_key_rotations(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            return dict(self._read().get("pending_key_rotations", {}))

    def begin_key_lifecycle(self, operation_id: str, intent: dict[str, Any]) -> None:
        if not operation_id.strip() or len(operation_id) > 128:
            raise ValueError("key lifecycle operation_id is invalid")
        with self._lock:
            state = self._read()
            completed = state.setdefault("completed_key_lifecycles", {}).get(operation_id)
            if completed is not None:
                if completed.get("intent") != _jsonable(intent):
                    raise ValueError("key lifecycle operation identity conflict")
                return
            pending = state.setdefault("pending_key_lifecycles", {})
            existing = pending.get(operation_id)
            if existing is not None and existing != _jsonable(intent):
                raise ValueError("key lifecycle operation identity conflict")
            pending[operation_id] = _jsonable(intent)
            self._write(state)

    def commit_key_lifecycle(
        self, operation_id: str, payload: dict[str, Any], *,
        actor: str, action: str, outcome: str = "success",
    ) -> None:
        """Atomically commit API-key metadata/audit and complete its journal."""
        with self._lock:
            state = self._read()
            pending = state.setdefault("pending_key_lifecycles", {})
            intent = pending.get(operation_id)
            if intent is None:
                completed = state.setdefault("completed_key_lifecycles", {}).get(operation_id)
                if completed is not None and completed.get("metadata") == _jsonable(payload):
                    return
                raise KeyError("pending key lifecycle operation not found")
            key_id = str(payload["key_id"])
            state.setdefault("resources", {}).setdefault("api_keys", {})[key_id] = _jsonable(payload)
            timestamp = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            state.setdefault("audit", []).append({
                "actor": actor, "resource": "api_keys", "identifier": key_id,
                "action": action, "outcome": outcome, "timestamp": timestamp,
            })
            state.setdefault("completed_key_lifecycles", {})[operation_id] = {
                "intent": intent, "metadata": _jsonable(payload), "actor": actor,
                "action": action, "outcome": outcome, "timestamp": timestamp,
            }
            pending.pop(operation_id, None)
            self._write(state)

    def pending_key_lifecycles(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            return dict(self._read().get("pending_key_lifecycles", {}))

    def completed_key_lifecycle(self, operation_id: str) -> dict[str, Any] | None:
        with self._lock:
            return self._read().get("completed_key_lifecycles", {}).get(operation_id)

    def discard_key_lifecycle(self, operation_id: str) -> None:
        with self._lock:
            state = self._read()
            state.setdefault("pending_key_lifecycles", {}).pop(operation_id, None)
            self._write(state)


    def discard_key_rotation(self, operation_id: str) -> None:
        with self._lock:
            state = self._read()
            state.setdefault("pending_key_rotations", {}).pop(operation_id, None)
            self._write(state)

    def list(self, resource: str) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._read()["resources"].get(resource, {}).values())

    def get(self, resource: str, identifier: str) -> dict[str, Any] | None:
        with self._lock:
            return self._read()["resources"].get(resource, {}).get(identifier)

    def record_audit(self, actor: str, resource: str, identifier: str, action: str, outcome: str) -> None:
        with self._lock:
            state = self._read()
            state.setdefault("audit", []).append({
                "actor": actor, "resource": resource, "identifier": identifier,
                "action": action, "outcome": outcome, "timestamp": datetime.utcnow().isoformat() + "Z",
            })
            self._write(state)

    def audit(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._read().get("audit", []))

    def commit_version_publication(
        self,
        versions: dict[str, dict[str, Any]],
        publication: dict[str, Any],
        *,
        actor: str,
        action: str,
        identifier: str,
        outcome: str = "success",
    ) -> None:
        """Persist version state, an immutable publication record and audit atomically."""
        with self._lock:
            state = self._read()
            stored_versions = state.setdefault("resources", {}).setdefault("versions", {})
            for version_id, payload in versions.items():
                stored_versions[version_id] = _jsonable(payload)
            state.setdefault("publications", []).append(_jsonable(publication))
            state.setdefault("audit", []).append({
                "actor": actor,
                "resource": "versions",
                "identifier": identifier,
                "action": action,
                "outcome": outcome,
                "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                "publication_id": publication.get("publication_id"),
                "reviewer": publication.get("reviewer"),
                "decision": publication.get("decision"),
                "notes": publication.get("notes"),
                "evidence": list(publication.get("evidence") or []),
            })
            self._write(state)

    def publications(self) -> list[dict[str, Any]]:
        """Return the append-only publication lineage in commit order."""
        with self._lock:
            return [dict(item) for item in self._read().get("publications", [])]


class ManagementService:
    """CRUD/lifecycle facade over the canonical management registry."""

    def __init__(self, store: JsonManagementStore) -> None:
        self.store = store
        self.registry = ManagementRegistry()
        self._load()
        key_path = Path(os.getenv("RESEARCH_OS_API_KEY_STORE", str(self.store.path.with_name("api_keys.json"))))
        self.key_manager = APIKeyManager(JsonAPIKeyStore(key_path))
        self._recover_pending_key_rotations()
        self._recover_pending_key_lifecycles()

    @classmethod
    def from_env(cls) -> "ManagementService":
        root = Path(os.getenv("RESEARCH_OS_API_MANAGEMENT_DATA_DIR", "research/data/api_management"))
        return cls(JsonManagementStore(root / "management.json"))

    def _load(self) -> None:
        self.registry = ManagementRegistry()
        state = self.store.snapshot().get("resources", {})
        for resource in RELATION_ORDER:
            for payload in state.get(resource, {}).values():
                self._add_typed(resource, _decode(resource, payload))

    def _add_typed(self, resource: str, obj: Any) -> Any:
        # API keys are credential lifecycle records and require their effective
        # entitlement at the management boundary; the registry validates the
        # application relationship and scope subset.
        if resource == "api_keys":
            if obj.entitlement_id is None:
                raise ValueError("api key requires entitlement_id")
            entitlement = self.registry.entitlements.get(obj.entitlement_id)
            if entitlement is None:
                raise ValueError("api key references unknown entitlement")
            return self.registry.add_api_key(obj, entitlement_scope_ids=entitlement.scope_ids)
        method = {
            "organizations": "add_organization", "projects": "add_project",
            "applications": "add_application", "apis": "add_api", "versions": "add_version",
            "endpoints": "add_endpoint", "scopes": "add_scope", "plans": "add_plan",
            "entitlements": "add_entitlement", "routes": "add_route", "webhooks": "add_webhook",
            "products": "add_product", "portals": "set_portal",
        }.get(resource)
        if method is None:
            raise ValueError(f"unsupported management resource: {resource}")
        return getattr(self.registry, method)(obj)

    def _persist(self, resource: str, obj: Any, *, actor: str, action: str) -> dict[str, Any]:
        identifier = getattr(obj, ID_FIELDS[resource])
        payload = _jsonable(asdict(obj))
        try:
            self.store.put_with_audit(
                resource, identifier, payload, actor=actor, action=action, outcome="success"
            )
        except Exception:
            # Keep the in-memory registry aligned with the last committed snapshot.
            self._load()
            raise
        return payload

    def create_api_key(self, payload: dict[str, Any], *, actor: str = "system") -> dict[str, Any]:
        application_id = str(payload.get("application_id", "")).strip()
        principal_id = str(payload.get("principal_id", "")).strip()
        scopes = frozenset(str(value) for value in payload.get("scopes", []))
        entitlement_id = str(payload.get("entitlement_id", "")).strip()
        if not application_id or not principal_id:
            raise ValueError("application_id and principal_id are required")
        if not entitlement_id:
            raise ValueError("entitlement_id is required")
        entitlement = _decode("entitlements", self.get("entitlements", entitlement_id))
        if not set(scopes).issubset(set(entitlement.scope_ids)):
            raise ValueError("api key scopes exceed entitlement")
        application = _decode("applications", self.get("applications", application_id))
        if application.application_id != application_id:
            raise ValueError("application mismatch")
        if payload.get("raw_secret") is not None:
            raise ValueError("raw_secret is server-generated")
        expires = payload.get("expires_at")
        expires_at = datetime.fromisoformat(expires) if isinstance(expires, str) and expires else None
        operation_id = str(payload.get("operation_id") or secrets.token_hex(16)).strip()
        if not operation_id or len(operation_id) > 128:
            raise ValueError("key lifecycle operation_id is invalid")
        intent = {
            "operation": "create", "principal_id": principal_id,
            "application_id": application_id, "scopes": sorted(scopes),
            "entitlement_id": entitlement_id,
            "expires_at": expires_at.isoformat() if expires_at else None,
            "actor": actor,
        }
        if operation_id in self.store.pending_key_lifecycles():
            self._recover_pending_key_lifecycles()
        completed = self.store.completed_key_lifecycle(operation_id)
        if completed is not None:
            if completed.get("intent") != _jsonable(intent):
                raise ValueError("key lifecycle operation identity conflict")
            replay = dict(completed["metadata"])
            replay["operation_replayed"] = True
            replay["secret_delivery"] = "unavailable_on_replay"
            return replay

        self.store.begin_key_lifecycle(operation_id, intent)
        try:
            record, secret = self.key_manager.create(
                principal_id, set(scopes), expires_at=expires_at,
                operation_id=operation_id,
            )
            obj = self._api_key_metadata(record, application_id, scopes, entitlement_id)
            self._add_typed("api_keys", obj)
            result = _jsonable(asdict(obj))
            self.store.commit_key_lifecycle(
                operation_id, result, actor=actor, action="create",
            )
        except Exception:
            self._recover_pending_key_lifecycles()
            raise
        self._load()
        result["raw_secret"] = secret
        return result

    def revoke_api_key(
        self, key_id: str, *, actor: str = "system",
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        current_payload = self.get("api_keys", key_id)
        current = _decode("api_keys", current_payload)
        operation_id = str(operation_id or secrets.token_hex(16)).strip()
        if not operation_id or len(operation_id) > 128:
            raise ValueError("key lifecycle operation_id is invalid")
        principal_id = self.key_manager.get(key_id).principal_id
        if operation_id in self.store.pending_key_lifecycles():
            self._recover_pending_key_lifecycles()
            current_payload = self.get("api_keys", key_id)
            current = _decode("api_keys", current_payload)
        completed = self.store.completed_key_lifecycle(operation_id)
        if completed is not None:
            prior = completed.get("intent") or {}
            if (
                prior.get("operation") != "revoke"
                or prior.get("key_id") != key_id
                or prior.get("principal_id") != principal_id
                or prior.get("actor") != actor
            ):
                raise ValueError("key lifecycle operation identity conflict")
            replay = dict(completed["metadata"])
            replay["operation_replayed"] = True
            return replay
        if current.revoked_at is not None:
            return _jsonable(asdict(current))
        intent = {
            "operation": "revoke", "key_id": key_id,
            "principal_id": principal_id,
            "metadata": _jsonable(asdict(current)), "actor": actor,
        }

        self.store.begin_key_lifecycle(operation_id, intent)
        try:
            record = self.key_manager.revoke(key_id, operation_id=operation_id)
            updated = replace(current, revoked_at=record.revoked_at)
            result = _jsonable(asdict(updated))
            self.store.commit_key_lifecycle(
                operation_id, result, actor=actor, action="revoke",
            )
        except Exception:
            self._recover_pending_key_lifecycles()
            raise
        self._load()
        return result

    def _recover_pending_key_lifecycles(self) -> None:
        """Reconcile interrupted API-key create/revoke across the two canonical stores."""
        for operation_id, intent in self.store.pending_key_lifecycles().items():
            operation = str(intent.get("operation") or "")
            actor = str(intent.get("actor") or "recovery")
            if operation == "create":
                principal_id = str(intent.get("principal_id") or "")
                matches = [
                    item for item in self.key_manager.list(principal_id)
                    if item.operation_id in {operation_id, operation_id + ":recovery"}
                ]
                if not matches:
                    self.store.discard_key_lifecycle(operation_id)
                    continue
                if len(matches) != 1:
                    raise RuntimeError("ambiguous API-key create recovery identity")
                record = matches[0]
                if record.revoked_at is None:
                    record = self.key_manager.revoke(
                        record.key_id, operation_id=operation_id + ":recovery",
                    )
                metadata = self._api_key_metadata(
                    record, str(intent["application_id"]),
                    frozenset(intent["scopes"]), str(intent["entitlement_id"]),
                )
                self.store.commit_key_lifecycle(
                    operation_id, _jsonable(asdict(metadata)), actor=actor,
                    action="create_recovered_revoked", outcome="recovered",
                )
                continue

            if operation == "revoke":
                key_id = str(intent.get("key_id") or "")
                record = self.key_manager.get(key_id) if key_id else None
                if record is None:
                    raise RuntimeError("cannot recover API-key revoke without credential record")
                if record.revoked_at is None:
                    self.store.discard_key_lifecycle(operation_id)
                    continue
                metadata_payload = self.store.get("api_keys", key_id) or intent.get("metadata")
                if not isinstance(metadata_payload, dict):
                    raise RuntimeError("cannot recover API-key revoke without metadata")
                metadata = replace(
                    _decode("api_keys", metadata_payload),
                    revoked_at=record.revoked_at,
                )
                self.store.commit_key_lifecycle(
                    operation_id, _jsonable(asdict(metadata)), actor=actor,
                    action="revoke_recovered", outcome="recovered",
                )
                continue

            raise RuntimeError("unknown API-key lifecycle recovery operation")
        self._load()

    @staticmethod
    def _api_key_metadata(record: Any, application_id: str, scopes: frozenset[str], entitlement_id: str) -> APIKey:
        return APIKey(
            record.key_id, application_id, record.fingerprint, tuple(sorted(scopes)),
            record.created_at, record.expires_at, record.revoked_at, entitlement_id,
        )

    def _recover_pending_key_rotations(self) -> None:
        """Fail closed after a crash between credential-store and metadata-store commits."""
        for operation_id, intent in self.store.pending_key_rotations().items():
            old_key_id = str(intent.get("old_key_id") or "")
            principal_id = str(intent.get("principal_id") or "")
            old_record = self.key_manager.get(old_key_id) if old_key_id else None
            replacement = next(
                (item for item in self.key_manager.list(principal_id)
                 if item.operation_id == operation_id and item.key_id != old_key_id),
                None,
            )
            if (
                old_record is None or old_record.revoked_at is None
                or old_record.operation_id != operation_id or replacement is None
            ):
                # The credential transition did not commit. Keep the old key
                # state authoritative and remove only the unused intent.
                self.store.discard_key_rotation(operation_id)
                continue

            # The credential store committed but metadata/audit did not. The
            # raw successor secret was never safely acknowledged to the caller;
            # revoke it during recovery and commit a consistent terminal state.
            recovered_replacement = self.key_manager.revoke(
                replacement.key_id,
                operation_id=operation_id + ":recovery",
            )
            old_payload = self.store.get("api_keys", old_key_id)
            if old_payload is None:
                raise RuntimeError("cannot recover API-key rotation without old metadata")
            old_metadata = replace(
                _decode("api_keys", old_payload),
                revoked_at=old_record.revoked_at,
            )
            new_metadata = self._api_key_metadata(
                recovered_replacement,
                str(intent["application_id"]),
                frozenset(intent["scopes"]),
                str(intent["entitlement_id"]),
            )
            self.store.commit_key_rotation(
                operation_id, _jsonable(asdict(old_metadata)),
                _jsonable(asdict(new_metadata)), actor=str(intent.get("actor") or "recovery"),
                recovered=True,
            )
        self._load()

    def rotate_api_key(self, key_id: str, payload: dict[str, Any], *, actor: str = "system") -> dict[str, Any]:
        current = _decode("api_keys", self.get("api_keys", key_id))
        scopes = frozenset(str(value) for value in payload.get("scopes", current.scopes))
        entitlement_id = str(payload.get("entitlement_id", current.entitlement_id or "")).strip()
        if not entitlement_id:
            raise ValueError("entitlement_id is required")
        entitlement = _decode("entitlements", self.get("entitlements", entitlement_id))
        if not set(scopes).issubset(set(entitlement.scope_ids)):
            raise ValueError("api key scopes exceed entitlement")
        expires = payload.get("expires_at")
        expires_at = datetime.fromisoformat(expires) if isinstance(expires, str) and expires else None
        operation_id = secrets.token_hex(16)
        principal_id = self.key_manager.get(key_id).principal_id
        self.store.begin_key_rotation(operation_id, {
            "old_key_id": key_id,
            "principal_id": principal_id,
            "application_id": current.application_id,
            "scopes": sorted(scopes),
            "entitlement_id": entitlement_id,
            "actor": actor,
        })
        try:
            record, secret = self.key_manager.rotate(
                key_id, principal_id, set(scopes), expires_at=expires_at,
                operation_id=operation_id,
            )
            old_record = self.key_manager.get(key_id)
            old_metadata = replace(current, revoked_at=old_record.revoked_at)
            replacement = self._api_key_metadata(record, current.application_id, scopes, entitlement_id)
            self.store.commit_key_rotation(
                operation_id, _jsonable(asdict(old_metadata)),
                _jsonable(asdict(replacement)), actor=actor,
            )
        except Exception:
            # If the credential store committed but the metadata write failed,
            # this converts the uncertain operation into a fully revoked,
            # audited state. If storage is still unavailable, the journal
            # remains for startup recovery on the next service instance.
            self._recover_pending_key_rotations()
            raise
        self._load()
        result = _jsonable(asdict(replacement))
        result["raw_secret"] = secret
        return result
    def create(self, resource: str, payload: dict[str, Any], *, actor: str = "system") -> dict[str, Any]:
        if resource not in RESOURCE_TYPES:
            raise ValueError("unknown management resource")
        if resource == "api_keys":
            raise ValueError("API keys require the credential lifecycle service")
        payload = dict(payload)
        id_field = ID_FIELDS[resource]
        if resource != "portals" and not str(payload.get(id_field) or "").strip():
            payload[id_field] = f"{resource[:-1] if resource.endswith('s') else resource}-{uuid.uuid4().hex[:16]}"
        obj = _decode(resource, payload)
        self._add_typed(resource, obj)
        return self._persist(resource, obj, actor=actor, action="create")

    def list(self, resource: str) -> list[dict[str, Any]]:
        if resource not in RESOURCE_TYPES:
            raise ValueError("unknown management resource")
        return self.store.list(resource)

    def get(self, resource: str, identifier: str) -> dict[str, Any]:
        value = self.store.get(resource, identifier)
        if value is None:
            raise KeyError(f"management object not found: {resource}/{identifier}")
        return value

    def update(self, resource: str, identifier: str, changes: dict[str, Any], *, actor: str = "system") -> dict[str, Any]:
        current = _decode(resource, self.get(resource, identifier))
        allowed = {field.name for field in fields(current)}
        unknown = sorted(set(changes) - allowed)
        if unknown:
            raise ValueError("unknown fields: " + ", ".join(unknown))
        candidate_data = _jsonable(asdict(current))
        candidate_data.update(changes)
        candidate = _decode(resource, candidate_data)
        self._replace_and_validate(resource, identifier, candidate)
        return self._persist(resource, candidate, actor=actor, action="update")

    def lifecycle(self, resource: str, identifier: str, action: str, *, actor: str = "system") -> dict[str, Any]:
        if resource == "versions" and action in {"publish", "release", "rollback", "retire"}:
            raise ValueError("version publication requires explicit reviewed action")
        current = _decode(resource, self.get(resource, identifier))
        if resource not in {"apis", "plans", "products", "routes", "webhooks", "versions"}:
            raise ValueError("lifecycle action is not supported for this resource")
        if resource == "routes" or resource == "webhooks":
            enabled = action == "enable"
            candidate = replace(current, enabled=enabled)
        elif resource == "versions":
            candidate = replace(current, released=action == "release")
        else:
            lifecycle = Lifecycle.ACTIVE if action in {"publish", "enable", "release"} else Lifecycle.DISABLED
            candidate = replace(current, lifecycle=lifecycle)
        self._replace_and_validate(resource, identifier, candidate)
        return self._persist(resource, candidate, actor=actor, action=action)

    @staticmethod
    def _validate_publication_review(review: Any, actor: str) -> dict[str, Any]:
        reviewer = str(actor or "").strip()
        if not reviewer:
            raise ValueError("version publication requires an authenticated reviewer")
        if not isinstance(review, dict):
            raise ValueError("version publication requires an explicit owner review")
        if "reviewer" in review:
            raise ValueError("reviewer is derived from the authenticated principal")
        decision = str(review.get("decision") or "").strip().upper()
        if decision != "APPROVED":
            raise ValueError("version publication review decision must be APPROVED")
        raw_notes = review.get("notes")
        if raw_notes is not None and not isinstance(raw_notes, str):
            raise ValueError("review notes must be text")
        notes = str(raw_notes or "").strip()
        raw_evidence = review.get("evidence")
        if raw_evidence is None:
            evidence: tuple[str, ...] = ()
        elif isinstance(raw_evidence, str):
            evidence = (raw_evidence.strip(),) if raw_evidence.strip() else ()
        elif isinstance(raw_evidence, (list, tuple)) and all(
            isinstance(item, str) and item.strip() for item in raw_evidence
        ):
            evidence = tuple(item.strip() for item in raw_evidence)
        else:
            raise ValueError("review evidence must be text or a list of text items")
        if not notes and not evidence:
            raise ValueError("version publication review requires notes or evidence")
        return {"reviewer": reviewer, "decision": decision, "notes": notes, "evidence": evidence}

    def _version_for_publication(self, version_id: str, api_id: str | None = None) -> APIVersion:
        payload = self.store.get("versions", version_id)
        if payload is None:
            raise ValueError(f"unknown version: {version_id}")
        version = _decode("versions", payload)
        if api_id is not None and version.api_id != api_id:
            raise ValueError("version does not belong to the requested api")
        return version

    def _released_versions(self, api_id: str) -> list[APIVersion]:
        return [
            version for version in self.registry.versions.values()
            if version.api_id == api_id and version.released
        ]

    @staticmethod
    def _publication_record(
        *, version: APIVersion, action: str, review: dict[str, Any], previous_version_id: str | None
    ) -> dict[str, Any]:
        return _jsonable(asdict(VersionPublication(
            publication_id="pub-" + uuid.uuid4().hex,
            api_id=version.api_id,
            version_id=version.version_id,
            action=action,
            reviewer=review["reviewer"],
            decision=review["decision"],
            notes=review["notes"],
            evidence=tuple(review["evidence"]),
            previous_version_id=previous_version_id,
            created_at=datetime.now(timezone.utc),
        )))

    def _commit_version_publication(
        self,
        updates: dict[str, APIVersion],
        *,
        publication: dict[str, Any],
        actor: str,
        action: str,
        identifier: str,
    ) -> dict[str, Any]:
        payloads = {version_id: _jsonable(asdict(version)) for version_id, version in updates.items()}
        try:
            self.store.commit_version_publication(
                payloads, publication, actor=actor, action=action, identifier=identifier
            )
        except Exception:
            self._load()
            raise
        self._load()
        return payloads[identifier]

    def publish_version(self, version_id: str, review: Any, *, actor: str) -> dict[str, Any]:
        review_record = self._validate_publication_review(review, actor)
        current = self._version_for_publication(version_id)
        if current.released:
            raise ValueError("version is already released")
        released_now = self._released_versions(current.api_id)
        if len(released_now) > 1:
            raise ValueError("api has inconsistent released versions")
        updates = {current.version_id: replace(current, released=True)}
        previous_id = released_now[0].version_id if released_now else None
        if released_now:
            updates[previous_id] = replace(released_now[0], released=False)
        publication = self._publication_record(
            version=current, action="publish", review=review_record, previous_version_id=previous_id
        )
        return self._commit_version_publication(
            updates, publication=publication, actor=review_record["reviewer"],
            action="publish", identifier=current.version_id,
        )

    def rollback_version(
        self, version_id: str, review: Any, *, actor: str, api_id: str | None = None
    ) -> dict[str, Any]:
        review_record = self._validate_publication_review(review, actor)
        target = self._version_for_publication(version_id, api_id)
        if target.released:
            raise ValueError("version is already released")
        prior_releases = [
            item for item in self.store.publications()
            if item.get("version_id") == target.version_id
            and item.get("api_id") == target.api_id
            and item.get("action") in {"publish", "rollback"}
            and item.get("decision") == "APPROVED"
        ]
        if not prior_releases:
            raise ValueError("version has no prior release history for rollback")
        released_now = self._released_versions(target.api_id)
        if len(released_now) != 1:
            raise ValueError("api must have exactly one released version to roll back")
        current = released_now[0]
        updates = {
            current.version_id: replace(current, released=False),
            target.version_id: replace(target, released=True),
        }
        publication = self._publication_record(
            version=target, action="rollback", review=review_record,
            previous_version_id=current.version_id,
        )
        return self._commit_version_publication(
            updates, publication=publication, actor=review_record["reviewer"],
            action="rollback", identifier=target.version_id,
        )

    def retire_version(
        self, version_id: str, review: Any, *, actor: str, api_id: str | None = None
    ) -> dict[str, Any]:
        review_record = self._validate_publication_review(review, actor)
        target = self._version_for_publication(version_id, api_id)
        if not target.released:
            raise ValueError("version is not released")
        updates = {target.version_id: replace(target, released=False)}
        publication = self._publication_record(
            version=target, action="retire", review=review_record, previous_version_id=None
        )
        return self._commit_version_publication(
            updates, publication=publication, actor=review_record["reviewer"],
            action="retire", identifier=target.version_id,
        )

    def version_lineage(
        self, *, version_id: str | None = None, api_id: str | None = None
    ) -> list[dict[str, Any]]:
        records = self.store.publications()
        if version_id is not None:
            records = [item for item in records if item.get("version_id") == version_id]
        if api_id is not None:
            records = [item for item in records if item.get("api_id") == api_id]
        return records

    def _replace_and_validate(self, resource: str, identifier: str, candidate: Any) -> None:
        original = self.store.get(resource, identifier)
        if original is None:
            raise KeyError(identifier)
        setattr(self.registry, resource, dict(getattr(self.registry, resource)))
        getattr(self.registry, resource)[identifier] = candidate
        try:
            rebuilt = ManagementRegistry()
            for name in RELATION_ORDER:
                values = dict(getattr(self.registry, name))
                for key, obj in values.items():
                    if name == resource and key == identifier:
                        obj = candidate
                    if name == "api_keys":
                        if obj.entitlement_id is None or obj.entitlement_id not in rebuilt.entitlements:
                            raise ValueError("api key references unknown entitlement")
                        rebuilt.add_api_key(obj, entitlement_scope_ids=rebuilt.entitlements[obj.entitlement_id].scope_ids)
                    elif name == "portals":
                        rebuilt.set_portal(obj)
                    else:
                        method = {
                            "organizations": "add_organization", "projects": "add_project",
                            "applications": "add_application", "apis": "add_api", "versions": "add_version",
                            "endpoints": "add_endpoint", "scopes": "add_scope", "plans": "add_plan",
                            "entitlements": "add_entitlement", "routes": "add_route",
                            "webhooks": "add_webhook", "products": "add_product",
                        }[name]
                        getattr(rebuilt, method)(obj)
        except Exception:
            self._load()
            raise
        # Validation updates only the in-memory registry. _persist() is the
        # single durable commit point for both resource metadata and its audit.
        self.registry = rebuilt


def default_management_service() -> ManagementService:
    return ManagementService.from_env()

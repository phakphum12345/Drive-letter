"""HTTP adapter for the API Management Platform.

The adapter is intentionally thin: authentication is delegated to the canonical
Research OS session verifier and execution authority remains the runtime control
plane. This module only maps HTTP requests to management metadata operations.
"""
from __future__ import annotations

from dataclasses import asdict
import base64
import binascii
import json
from datetime import datetime, timedelta, timezone
from typing import Any, Callable
from urllib.parse import parse_qs, urlsplit

from tools.research_os_api.api_platform.management_service import ManagementService
from tools.research_os_api.api_platform.quota_admin import QuotaAdminError, QuotaPolicyAdmin
from tools.research_os_api.api_platform.sdk_metadata import build_sdk_metadata

RESOURCE_BY_SEGMENT = {
    "organizations": "organizations", "projects": "projects", "applications": "applications",
    "apis": "apis", "versions": "versions", "endpoints": "endpoints", "scopes": "scopes",
    "plans": "plans", "entitlements": "entitlements", "products": "products",
    "routes": "routes", "webhooks": "webhooks",
}
STATUS = {"GET": 200, "POST": 201, "PATCH": 200}


class ManagementHTTP:
    def __init__(self, service: ManagementService, authenticate: Callable[[Any], dict[str, Any] | None],
                 *, quota_admin: QuotaPolicyAdmin | None = None) -> None:
        self.service = service
        self.authenticate = authenticate
        self.quota_admin = quota_admin

    @staticmethod
    def _segments(path: str) -> list[str]:
        parts = [part for part in urlsplit(path).path.split("/") if part]
        if len(parts) < 2 or parts[0:2] != ["platform", "v1"]:
            raise ValueError("management path must use /platform/v1")
        return parts[2:]

    @staticmethod
    def _audit_timestamp(value: Any) -> datetime:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("audit timestamp is missing")
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError("audit timestamp must include a timezone")
        return parsed.astimezone(timezone.utc)

    def _audit_query(self, path: str, principal: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        query = parse_qs(urlsplit(path).query, keep_blank_values=True)
        allowed = {"resource", "identifier", "action", "outcome", "since", "until", "limit", "cursor"}
        unknown = sorted(set(query) - allowed)
        if unknown:
            return 400, {"error": "unsupported_audit_filter", "filters": unknown}
        if any(len(values) != 1 for values in query.values()):
            return 400, {"error": "duplicate_audit_filter"}
        owner_id = str(principal.get("user_id") or "").strip()
        if not owner_id:
            return 403, {"error": "owner_identity_required"}

        values = {name: entries[0].strip() for name, entries in query.items()}
        filters = {}
        for name in ("resource", "identifier", "action", "outcome"):
            value = values.get(name, "")
            if len(value) > 128:
                return 400, {"error": "audit_filter_too_long", "filter": name}
            if value:
                filters[name] = value

        try:
            limit = int(values.get("limit", "50"))
        except ValueError:
            return 400, {"error": "invalid_audit_limit"}
        if not 1 <= limit <= 100:
            return 400, {"error": "invalid_audit_limit", "minimum": 1, "maximum": 100}

        try:
            since = self._audit_timestamp(values["since"]) if values.get("since") else None
            until = self._audit_timestamp(values["until"]) if values.get("until") else None
        except (TypeError, ValueError):
            return 400, {"error": "invalid_audit_time_range"}
        if since and until and since > until:
            return 400, {"error": "invalid_audit_time_range"}
        if since and until and until - since > timedelta(days=366):
            return 400, {"error": "audit_time_range_too_wide", "maximum_days": 366}

        cursor_key = None
        token = values.get("cursor", "")
        if token:
            try:
                decoded = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
                parts = json.loads(decoded.decode("utf-8"))
                if not isinstance(parts, list) or len(parts) != 6:
                    raise ValueError("invalid cursor shape")
                cursor_time = self._audit_timestamp(parts[0])
                cursor_key = (cursor_time, *(str(part) for part in parts[1:]))
                if cursor_key[1] != owner_id or any(len(str(part)) > 256 for part in parts):
                    raise ValueError("invalid cursor scope")
            except (ValueError, TypeError, UnicodeDecodeError, binascii.Error, json.JSONDecodeError):
                return 400, {"error": "invalid_audit_cursor"}

        try:
            raw_items = self.service.store.audit()
        except Exception:
            return 503, {"error": "audit_store_unavailable"}
        if not isinstance(raw_items, list) or len(raw_items) > 10000:
            return 503, {"error": "audit_scan_limit_exceeded", "maximum_records": 10000}

        records = []
        for raw in raw_items:
            if not isinstance(raw, dict) or raw.get("actor") != owner_id:
                continue
            try:
                timestamp = self._audit_timestamp(raw.get("timestamp"))
            except (TypeError, ValueError):
                return 503, {"error": "audit_record_invalid"}
            record = {
                "actor": owner_id,
                "resource": str(raw.get("resource") or ""),
                "identifier": str(raw.get("identifier") or ""),
                "action": str(raw.get("action") or ""),
                "outcome": str(raw.get("outcome") or ""),
                "timestamp": timestamp.isoformat().replace("+00:00", "Z"),
            }
            if any(record[name] != expected for name, expected in filters.items()):
                continue
            if since and timestamp < since:
                continue
            if until and timestamp > until:
                continue
            key = (timestamp, record["actor"], record["resource"], record["identifier"], record["action"], record["outcome"])
            if cursor_key is not None and key <= cursor_key:
                continue
            records.append((key, record))

        records.sort(key=lambda item: item[0])
        page = records[:limit]
        next_cursor = None
        if len(records) > limit and page:
            key = page[-1][0]
            payload = [key[0].isoformat().replace("+00:00", "Z"), *key[1:]]
            next_cursor = base64.urlsafe_b64encode(
                json.dumps(payload, separators=(",", ":")).encode("utf-8")
            ).decode("ascii").rstrip("=")
        return 200, {
            "items": [record for _, record in page],
            "count": len(page),
            "limit": limit,
            "next_cursor": next_cursor,
            "source": "management-audit",
            "scope": "authenticated-owner-actor",
        }

    def dispatch(self, method: str, path: str, headers: Any, body: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]]:
        principal = self.authenticate(headers)
        if principal is None:
            return 401, {"error": "invalid_session"}
        if str(principal.get("role") or "").strip().upper() != "OWNER":
            return 403, {"error": "owner_required"}
        actor = str(principal.get("user_id") or principal.get("email") or "unknown")
        method = method.upper()
        parts = self._segments(path)
        body = body or {}
        if not parts:
            return 200, {"service": "research-os-api-management", "namespace": "/platform/v1", "status": "ready"}
        if parts[0] == "sdk-metadata" and method == "GET":
            return 200, build_sdk_metadata()

        if parts[0] in {"quota-policies", "quotas"}:
            admin = self.quota_admin or getattr(self.service, "quota_admin", None)
            if admin is None:
                return 503, {"error": "quota_admin_not_configured", "retryable": False}
            if len(parts) > 3:
                return 404, {"error": "not_found", "retryable": False}
            try:
                if len(parts) == 1:
                    if method == "GET":
                        query = parse_qs(urlsplit(path).query)
                        values = admin.list(
                            actor,
                            project_id=(query.get("project_id") or [None])[0],
                            principal_id=(query.get("principal_id") or [None])[0],
                            limit=int((query.get("limit") or [100])[0]),
                        )
                        return 200, {"items": values, "count": len(values), "source": "canonical-governance"}
                    if method == "POST":
                        if body.get("owner_id") is not None and body.get("owner_id") != actor:
                            raise QuotaAdminError("SCOPE_DENIED", "owner_id must match the verified owner")
                        if "owner_id" in body:
                            body = {key: value for key, value in body.items() if key != "owner_id"}
                        policy = admin.create(
                            actor, str(body.get("policy_id") or ""), str(body.get("project_id") or ""),
                            str(body.get("principal_id") or ""), body.get("limits"),
                            application_id=body.get("application_id"),
                        )
                        return 201, policy
                    return 405, {"error": "method_not_allowed", "retryable": False}
                policy_id = parts[1]
                if len(parts) == 2:
                    if method == "GET":
                        query = parse_qs(urlsplit(path).query)
                        return 200, admin.get(
                            actor, policy_id, project_id=(query.get("project_id") or [None])[0]
                        )
                    if method == "PATCH":
                        if "owner_id" in body:
                            raise QuotaAdminError("SCOPE_DENIED", "owner_id cannot be changed")
                        payload = admin.update(
                            actor, policy_id, str(body.get("project_id") or ""),
                            body.get("expected_version"), body.get("limits"),
                            principal_id=body.get("principal_id"),
                            application_id=body.get("application_id"),
                        )
                        return 200, payload
                    return 405, {"error": "method_not_allowed", "retryable": False}
                return 405, {"error": "method_not_allowed", "retryable": False}
            except KeyError:
                return 404, {"error": "not_found", "retryable": False}
            except QuotaAdminError as exc:
                status = 403 if exc.code == "SCOPE_DENIED" else 422
                return status, {"error": exc.code.lower(), "retryable": False}
            except (TypeError, ValueError):
                return 422, {"error": "invalid_quota_policy", "retryable": False}

        # Nested collections.
        if parts[0] == "developer-portal":
            project_id = parts[1] if len(parts) > 1 else str(body.get("project_id", "")).strip()
            if method == "GET":
                return 200, self.service.get("portals", project_id)
            if method in {"POST", "PATCH"}:
                if method == "POST":
                    payload = dict(body); payload["project_id"] = project_id
                    return 201, self.service.create("portals", payload, actor=actor)
                return 200, self.service.update("portals", project_id, body, actor=actor)

        if parts[0] == "applications" and len(parts) >= 3 and parts[2] == "keys":
            application_id = parts[1]
            if len(parts) == 3:
                if method == "GET":
                    values = [value for value in self.service.list("api_keys") if value.get("application_id") == application_id]
                    return 200, {"items": values, "count": len(values)}
                if method == "POST":
                    payload = dict(body); payload["application_id"] = application_id
                    return 201, self.service.create_api_key(payload, actor=actor)
                return 405, {"error": "method_not_allowed"}
            if len(parts) == 4 and method == "GET":
                value = self.service.get("api_keys", parts[3])
                if value.get("application_id") != application_id:
                    return 404, {"error": "not_found"}
                return 200, value
            if len(parts) == 5 and parts[4] in {"revoke", "rotate"}:
                if method != "POST":
                    return 405, {"error": "method_not_allowed"}
                key_id, action = parts[3], parts[4]
                key = self.service.get("api_keys", key_id)
                if key.get("application_id") != application_id:
                    return 404, {"error": "not_found"}
                if action == "revoke":
                    return 200, self.service.revoke_api_key(key_id, actor=actor, operation_id=body.get("operation_id"))
                return 200, self.service.rotate_api_key(key_id, body, actor=actor)
            return 405, {"error": "method_not_allowed"}

        if parts[0] in {"apis", "versions", "plans", "applications", "products", "routes", "webhooks"} and len(parts) == 3:
            parent, identifier, action = parts[0], parts[1], parts[2]
            if action in {"publish", "disable", "enable", "release", "retire", "revoke", "rotate"}:
                if method != "POST":
                    return 405, {"error": "method_not_allowed"}
                return 200, self.service.lifecycle(RESOURCE_BY_SEGMENT[parent], identifier, action, actor=actor)

        if len(parts) == 3 and parts[0] == "apis" and parts[2] == "versions":
            api_id = parts[1]
            if method == "GET":
                values = [value for value in self.service.list("versions") if value.get("api_id") == api_id]
                return 200, {"items": values, "count": len(values)}
            if method == "POST":
                payload = dict(body); payload["api_id"] = api_id
                return 201, self.service.create("versions", payload, actor=actor)

        if len(parts) == 3 and parts[0] == "versions" and parts[2] == "endpoints":
            version_id = parts[1]
            if method == "GET":
                values = [value for value in self.service.list("endpoints") if value.get("version_id") == version_id]
                return 200, {"items": values, "count": len(values)}
            if method == "POST":
                payload = dict(body); payload["version_id"] = version_id
                return 201, self.service.create("endpoints", payload, actor=actor)

        if len(parts) == 3 and parts[0] == "plans" and parts[2] == "entitlements":
            plan_id = parts[1]
            if method == "GET":
                values = [value for value in self.service.list("entitlements") if value.get("plan_id") == plan_id]
                return 200, {"items": values, "count": len(values)}
            if method == "POST":
                payload = dict(body); payload["plan_id"] = plan_id
                return 201, self.service.create("entitlements", payload, actor=actor)

        # Standard resource collection/item operations.
        resource = RESOURCE_BY_SEGMENT.get(parts[0])
        if resource is None:
            if parts[0] in {"usage", "costs"}:
                # Do not present an empty placeholder as a healthy ledger
                # projection. The canonical ResourceControlPlane ledger is
                # not yet connected to this management read model.
                return 503, {
                    "items": [],
                    "count": 0,
                    "source": "runtime-ledger-projection",
                    "status": "NOT_CONFIGURED",
                    "error": "runtime_ledger_projection_unavailable",
                }
            if parts[0] == "audit":
                if method != "GET":
                    return 405, {"error": "method_not_allowed"}
                return self._audit_query(path, principal)
            raise KeyError("unknown management resource")

        if method == "GET" and len(parts) == 1:
            values = self.service.list(resource)
            return 200, {"items": values, "count": len(values)}
        if method == "POST" and len(parts) == 1:
            return 201, self.service.create(resource, body, actor=actor)
        if len(parts) >= 2:
            identifier = parts[1]
            if method == "GET":
                return 200, self.service.get(resource, identifier)
            if method == "PATCH":
                return 200, self.service.update(resource, identifier, body, actor=actor)
        raise KeyError("unsupported management operation")

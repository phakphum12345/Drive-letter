#!/usr/bin/env python3
"""Research OS API V2 compatibility, pagination, workspace and readiness facade.

V2 uses the same V1 runtime/orchestrator owners and the existing Workspace
Knowledge Engine. Only transport contracts are versioned here; state and
business logic remain single-source.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit, urlunsplit

import agent_server
from agent_server import AgentResearchOSHandler
from v2_observability import readiness_snapshot, structured_event

_CURATOR_DIR = Path(__file__).resolve().parents[1] / "research_curator"
if str(_CURATOR_DIR) not in sys.path:
    sys.path.insert(0, str(_CURATOR_DIR))
from workspace_engine import Provenance, WorkspaceKnowledgeEngine  # noqa: E402


class V2ResearchOSHandler(AgentResearchOSHandler):
    """Expose V2 contracts while preserving every supported V1 route."""

    _v2_aliases = (
        ("/v2/orchestrations", "/v1/agents/orchestrations"),
        ("/v2/agents", "/v1/agents"),
    )
    _v2_request = False

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlsplit(self.path)
        self._v2_request = parsed.path.startswith("/v2/")

        # These routes expose user workspace content and orchestration history.
        # Keep their read boundary consistent with the protected V1 APIs.
        protected_read = (
            parsed.path in {"/v2/orchestrations", "/v2/workspaces"}
            or (
                parsed.path.startswith("/v2/workspaces/")
                and parsed.path.endswith("/knowledge")
            )
        )
        principal = None
        owner_id = ""
        if protected_read:
            principal = self._require_principal()
            if not principal:
                return
            owner_id = str(principal.get("user_id") or "").strip()
            if not owner_id:
                self._send(
                    HTTPStatus.UNAUTHORIZED,
                    {"error": "invalid_session_identity", "detail": "Verified session identity is incomplete."},
                )
                return

        if parsed.path == "/v2/health/readiness":
            payload = readiness_snapshot()
            self._send(
                HTTPStatus.OK if payload["ready"] else HTTPStatus.SERVICE_UNAVAILABLE,
                payload,
            )
            return

        if parsed.path == "/v2/master":
            self._send_v2_master()
            return

        if parsed.path == "/v2/orchestrations":
            self._send_v2_orchestration_page(parsed.query, owner_id)
            return

        if parsed.path == "/v2/workspaces":
            self._send_v2_workspaces(owner_id)
            return

        if parsed.path.startswith("/v2/workspaces/") and parsed.path.endswith("/knowledge"):
            workspace_id = unquote(parsed.path[len("/v2/workspaces/") : -len("/knowledge")]).strip("/")
            self._send_v2_workspace_knowledge(workspace_id, parsed.query, owner_id=owner_id)
            return

        self._rewrite_v2_path()
        super().do_GET()

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlsplit(self.path)
        self._v2_request = parsed.path.startswith("/v2/")
        self._rewrite_v2_path()
        super().do_POST()

    def _send_v2_master(self) -> None:
        """Expose the V3 UnifiedMaster contract through the V2 transport.

        The V3 core remains the single source of truth for scale profiles and
        orchestration decisions. If it is absent or cannot be imported, fail
        explicitly instead of silently falling back to a V1 implementation.
        """
        repo_root = Path(__file__).resolve().parents[2]
        v3_root = repo_root / "v3"
        if not v3_root.is_dir():
            self._send(
                HTTPStatus.SERVICE_UNAVAILABLE,
                {
                    "error": "unified_master_unavailable",
                    "detail": f"V3 core not found: {v3_root}",
                },
            )
            return

        v3_path = str(v3_root)
        inserted = False
        if v3_path not in sys.path:
            sys.path.insert(0, v3_path)
            inserted = True
        try:
            from research_os_v3 import UnifiedMasterOrchestrator, Workload
            from research_os_v3.models import SCALE_PROFILES

            master = UnifiedMasterOrchestrator()
            decision = master.decide(
                Workload(estimated_leaf_tasks=1, risk=1, parallelism=1)
            )
            profile_6x3 = next(item for item in SCALE_PROFILES if item.tier.value == "6^3")
            profile_6x6 = next(item for item in SCALE_PROFILES if item.tier.value == "6^6")
            maximum = SCALE_PROFILES[-1]
            self._send(
                HTTPStatus.OK,
                {
                    "master": {
                        "contract": master.contract,
                        "scale": decision.profile.tier.value,
                        "fanout": decision.profile.fanout,
                        "depth": decision.profile.depth,
                        "capacity": {
                            "assistant_6x3_capacity": profile_6x3.capacity,
                            "max_leaf_capacity": profile_6x6.capacity,
                            "system_maximum_logical_capacity": maximum.capacity,
                        },
                        "demand": decision.demand,
                        "provider": decision.provider,
                        "reason": decision.reason,
                    }
                },
            )
        except Exception as exc:
            self._send(
                HTTPStatus.SERVICE_UNAVAILABLE,
                {
                    "error": "unified_master_unavailable",
                    "detail": f"{type(exc).__name__}: {exc}",
                },
            )
        finally:
            if inserted:
                try:
                    sys.path.remove(v3_path)
                except ValueError:
                    pass

    def _workspace_engine(self) -> WorkspaceKnowledgeEngine:
        data_dir = os.environ.get("RESEARCH_OS_DATA_DIR") or str(Path.home() / "ResearchOSData")
        return WorkspaceKnowledgeEngine(data_dir)

    def _audit_workspace_access(
        self,
        owner_id: str,
        workspace_id: str | None,
        operation: str,
        outcome: str,
        *,
        result_count: int | None = None,
    ) -> None:
        """Emit a correlated, content-free audit event for an owner-scoped read.

        Identity and workspace references are pseudonymized; search text,
        workspace names, record content and credentials are never logged.
        """
        audit_key = (os.environ.get("RESEARCH_OS_SESSION_SECRET") or "").strip()
        if not audit_key:
            raise RuntimeError("RESEARCH_OS_SESSION_SECRET is required for workspace audit")
        key = audit_key.encode("utf-8")
        owner_ref = hmac.new(key, owner_id.encode("utf-8"), hashlib.sha256).hexdigest()[:16]
        workspace_ref = (
            hmac.new(key, workspace_id.encode("utf-8"), hashlib.sha256).hexdigest()[:16]
            if workspace_id else None
        )
        detail: dict[str, Any] = {
            "owner_ref": owner_ref,
            "workspace_ref": workspace_ref,
            "operation": operation,
            "outcome": outcome,
        }
        if result_count is not None:
            detail["result_count"] = max(0, int(result_count))
        event = structured_event(
            "workspace.access",
            correlation=self._correlation_id(),
            detail=detail,
        )
        sys.stderr.write(json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n")
        sys.stderr.flush()

    def _send_v2_workspaces(self, owner_id: str) -> None:
        try:
            workspaces = self._workspace_engine().list_workspaces(owner_id=owner_id)
            self._audit_workspace_access(
                owner_id, None, "workspace.list", "allowed",
                result_count=len(workspaces),
            )
            for workspace in workspaces:
                self._audit_workspace_access(
                    owner_id, str(workspace["workspace_id"]),
                    "workspace.metadata.read", "allowed",
                )
            self._send(
                HTTPStatus.OK,
                {"workspaces": workspaces, "count": len(workspaces)},
            )
        except (OSError, RuntimeError, ValueError) as exc:
            self._send(
                HTTPStatus.SERVICE_UNAVAILABLE,
                {"error": "workspace_index_unavailable", "detail": str(exc)},
            )

    def _send_v2_workspace_knowledge(
        self,
        workspace_id: str,
        raw_query: str,
        *,
        owner_id: str,
    ) -> None:
        if not workspace_id:
            self._send(
                HTTPStatus.BAD_REQUEST,
                {"error": "workspace_id_required", "detail": "workspace_id is required"},
            )
            return
        try:
            query = parse_qs(raw_query)
            page_size = int(self._first(query, "page_size") or "25")
            if page_size < 1 or page_size > 100:
                raise ValueError("page_size must be between 1 and 100")
            offset = self._decode_cursor(self._first(query, "cursor"))
            text_query = self._first(query, "q") or ""
            kinds_raw = self._first(query, "kinds") or ""
            kinds = [item.strip() for item in kinds_raw.split(",") if item.strip()]
            engine = self._workspace_engine()
            if len(text_query) > 256:
                raise ValueError("q must be at most 256 characters")
            if len(kinds) > 20 or any(len(item) > 64 for item in kinds):
                raise ValueError("kinds must contain at most 20 values of at most 64 characters")
            records = engine.search(
                workspace_id,
                text_query,
                kinds=kinds,
                limit=200,
                owner_id=owner_id,
            )
            items = records[offset : offset + page_size]
            self._audit_workspace_access(
                owner_id, workspace_id, "knowledge.search", "allowed",
                result_count=len(items),
            )
            next_offset = offset + len(items)
            next_cursor = self._encode_cursor(next_offset) if next_offset < len(records) else None
            self._send(
                HTTPStatus.OK,
                {
                    "workspace_id": workspace_id,
                    "items": items,
                    "page": {
                        "page_size": page_size,
                        "returned": len(items),
                        "next_cursor": next_cursor,
                    },
                    "filters": {"q": text_query, "kinds": kinds},
                },
            )
        except ValueError as exc:
            message = str(exc)
            status = HTTPStatus.NOT_FOUND if message.startswith("unknown workspace:") else HTTPStatus.BAD_REQUEST
            code = "workspace_not_found" if status == HTTPStatus.NOT_FOUND else "invalid_workspace_query"
            if status == HTTPStatus.NOT_FOUND:
                try:
                    self._audit_workspace_access(
                        owner_id, workspace_id, "knowledge.search", "denied",
                    )
                except (OSError, RuntimeError):
                    self._send(
                        HTTPStatus.SERVICE_UNAVAILABLE,
                        {"error": "workspace_audit_unavailable", "detail": "Access audit event could not be emitted."},
                    )
                    return
            self._send(status, {"error": code, "detail": message})
        except (OSError, RuntimeError) as exc:
            self._send(
                HTTPStatus.SERVICE_UNAVAILABLE,
                {"error": "workspace_index_unavailable", "detail": str(exc)},
            )

    def _send_v2_orchestration_page(self, raw_query: str, owner_id: str) -> None:
        try:
            query = parse_qs(raw_query)
            page_size = int(self._first(query, "page_size") or "50")
            if page_size < 1 or page_size > 100:
                raise ValueError("page_size must be between 1 and 100")
            offset = self._decode_cursor(self._first(query, "cursor"))
            all_runs = agent_server.ORCHESTRATOR.list(
                status=self._first(query, "status"),
                query=self._first(query, "q"),
                agent=self._first(query, "agent"),
                limit=200,
                owner_id=owner_id,
            )
            items = all_runs[offset : offset + page_size]
            next_offset = offset + len(items)
            next_cursor = (
                self._encode_cursor(next_offset) if next_offset < len(all_runs) else None
            )
            self._send(
                HTTPStatus.OK,
                {
                    "items": items,
                    "page": {
                        "page_size": page_size,
                        "returned": len(items),
                        "next_cursor": next_cursor,
                    },
                    "filters": {
                        "status": self._first(query, "status"),
                        "q": self._first(query, "q"),
                        "agent": self._first(query, "agent"),
                    },
                },
            )
        except (TypeError, ValueError) as exc:
            self._send(
                HTTPStatus.BAD_REQUEST,
                {"error": "invalid_pagination", "detail": str(exc)},
            )

    def _send(self, status: HTTPStatus | int, payload: dict[str, Any]) -> None:
        status_code = int(status)
        if self._v2_request:
            if status_code >= 400:
                raw_code = payload.get("error")
                if isinstance(raw_code, dict):
                    payload = payload
                else:
                    code = raw_code if isinstance(raw_code, str) else f"http_{status_code}"
                    message = str(payload.get("detail") or payload.get("message") or code)
                    payload = {
                        "api_version": "v2",
                        "error": {
                            "code": code,
                            "message": message,
                            "status": status_code,
                        },
                    }
            else:
                payload = {"api_version": "v2", **payload}
        super()._send(status, payload)

    def _rewrite_v2_path(self) -> None:
        parsed = urlsplit(self.path)
        rewritten = parsed.path
        for source, target in self._v2_aliases:
            if rewritten == source or rewritten.startswith(source + "/"):
                rewritten = target + rewritten[len(source) :]
                break
        if rewritten == parsed.path:
            return
        self.path = urlunsplit(
            (parsed.scheme, parsed.netloc, rewritten, parsed.query, parsed.fragment)
        )

    @staticmethod
    def _first(query: dict[str, list[str]], key: str) -> str | None:
        values = query.get(key)
        if not values:
            return None
        value = values[0].strip()
        return value or None

    @staticmethod
    def _encode_cursor(offset: int) -> str:
        return base64.urlsafe_b64encode(str(offset).encode("ascii")).decode("ascii").rstrip("=")

    @staticmethod
    def _decode_cursor(value: str | None) -> int:
        if not value:
            return 0
        try:
            padded = value + "=" * (-len(value) % 4)
            decoded = base64.urlsafe_b64decode(padded.encode("ascii")).decode("ascii")
            offset = int(decoded)
        except (ValueError, UnicodeError) as exc:
            raise ValueError("cursor is invalid") from exc
        if offset < 0:
            raise ValueError("cursor is invalid")
        return offset


__all__ = ["Provenance", "V2ResearchOSHandler", "WorkspaceKnowledgeEngine"]

#!/usr/bin/env python3
"""Research OS HTTP API with Multi-Agent Orchestrator routes."""

from __future__ import annotations

import argparse
import os
from http import HTTPStatus
from http.server import ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from agent_orchestrator import AgentOrchestrator, close_legacy_orchestrator, get_legacy_orchestrator
from agent_platform import REGISTRY
from api_auth import require_session
from file_acl import ACLAuthorizationError, FileACLStore
from google_identity import GoogleIdentityBroker
from server import ResearchOSHandler


def _configured_orchestrator() -> AgentOrchestrator:
    """Select the orchestration backend without unsafe cloud fallback.

    Local mode keeps legacy JSON unless database mode is explicitly enabled.
    Cloud/Render mode always requires PostgreSQL-backed orchestration.
    Database mode never silently falls back to JSON.
    """
    configured_backend = os.getenv("RESEARCH_OS_ORCHESTRATION_BACKEND", "").strip().casefold()
    cloud_mode = (
        os.getenv("RENDER", "").strip().casefold() == "true"
        or os.getenv("RESEARCH_OS_RUNTIME_MODE", "").strip().casefold() == "cloud"
    )
    if cloud_mode and not configured_backend:
        raise RuntimeError(
            "cloud mode requires explicit RESEARCH_OS_ORCHESTRATION_BACKEND=database configuration"
        )
    backend = configured_backend or "json"
    if cloud_mode and backend != "database":
        raise RuntimeError("cloud mode requires the database orchestration backend")
    if backend in {"", "json", "legacy"}:
        return get_legacy_orchestrator()
    if backend != "database":
        raise RuntimeError("RESEARCH_OS_ORCHESTRATION_BACKEND must be json or database")
    try:
        from cloud_local_store import CloudLocalStore
        from orchestration_durable_store import DurableOrchestrationStore
    except ImportError:  # pragma: no cover - package import fallback
        from .cloud_local_store import CloudLocalStore
        from .orchestration_durable_store import DurableOrchestrationStore
    # CloudLocalStore enforces PostgreSQL in cloud/Render mode. No JSON or
    # ephemeral SQLite fallback is permitted there.
    store = CloudLocalStore()
    try:
        durable_store = DurableOrchestrationStore(store)
        return AgentOrchestrator(durable_store=durable_store)
    except Exception:
        store.close()
        raise


# Backend construction is deliberately deferred until the process entrypoint starts.
# Importing this module for handler registration or tests must not initialize
# production storage or depend on the ambient Render environment.
ORCHESTRATOR: AgentOrchestrator | None = None


def configure_orchestrator() -> AgentOrchestrator:
    """Initialize the configured backend once, at explicit application startup."""
    global ORCHESTRATOR
    if ORCHESTRATOR is None:
        ORCHESTRATOR = _configured_orchestrator()
    return ORCHESTRATOR


def close_orchestrator() -> None:
    """Close the process-owned orchestrator when one was initialized."""
    global ORCHESTRATOR
    orchestrator = ORCHESTRATOR
    ORCHESTRATOR = None
    if orchestrator is not None:
        orchestrator.close()
    close_legacy_orchestrator()


class AgentResearchOSHandler(ResearchOSHandler):
    """Adds agent discovery, orchestration and resource ACL routes."""

    _agents_prefix = "/v1/agents"
    _prefix = "/v1/agents/orchestrations"
    _acl_prefix = "/v1/files/acl"
    _protected_prefixes = (_agents_prefix, _acl_prefix)

    @staticmethod
    def _acl_store() -> FileACLStore:
        root = GoogleIdentityBroker().root
        return FileACLStore(root / "file_acl.json")

    def _require_principal(self) -> dict[str, object] | None:
        """Resolve the trusted Research OS session before serving protected routes."""
        try:
            return require_session(dict(self.headers.items()))
        except ValueError as exc:
            self._send(
                HTTPStatus.UNAUTHORIZED,
                {"error": "authentication_required", "detail": str(exc)},
            )
        except RuntimeError as exc:
            self._send(
                HTTPStatus.SERVICE_UNAVAILABLE,
                {"error": "authentication_unavailable", "detail": str(exc)},
            )
        return None

    def _require_owner(self) -> dict[str, object] | None:
        principal = self._require_principal()
        if not principal:
            return None
        role = str(principal.get("role") or "").strip().casefold()
        if role != "owner":
            self._send(HTTPStatus.FORBIDDEN, {"error": "owner_authorization_required", "detail": "Owner authority is required for workflow control actions"})
            return None
        return principal

    def _signed_in_email(self) -> str:
        principal = self._require_principal()
        if not principal:
            raise ACLAuthorizationError("Research OS session is required")
        email = str(principal.get("email") or "").strip()
        if not email:
            raise ACLAuthorizationError("Research OS session identity is incomplete")
        return email

    def _is_protected_path(self, path: str) -> bool:
        return any(path == prefix or path.startswith(prefix + "/") for prefix in self._protected_prefixes)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlsplit(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        principal = None
        if self._is_protected_path(path):
            principal = self._require_principal()
            if not principal:
                return
        owner_id = str(principal.get("user_id") or "").strip() if principal else ""
        if path == self._prefix or path.startswith(self._prefix + "/"):
            if not owner_id:
                self._send(HTTPStatus.UNAUTHORIZED, {"error": "invalid_session_identity", "detail": "Verified session identity is incomplete."})
                return

        if path == self._agents_prefix:
            agents = REGISTRY.list()
            self._send(HTTPStatus.OK, {"agents": agents, "count": len(agents)})
            return

        if path == self._agents_prefix + "/readiness":
            self._send(HTTPStatus.OK, REGISTRY.readiness())
            return

        if path == self._agents_prefix + "/discover":
            ready_raw = self._first_query_value(query, "ready_only")
            ready_only = ready_raw is None or ready_raw.casefold() not in {"0", "false", "no"}
            agents = REGISTRY.discover(
                capability=self._first_query_value(query, "capability"),
                permission=self._first_query_value(query, "permission"),
                ready_only=ready_only,
            )
            self._send(
                HTTPStatus.OK,
                {
                    "agents": agents,
                    "count": len(agents),
                    "filters": {
                        "capability": self._first_query_value(query, "capability"),
                        "permission": self._first_query_value(query, "permission"),
                        "ready_only": ready_only,
                    },
                },
            )
            return

        if path.startswith(self._acl_prefix + "/"):
            resource_id = path[len(self._acl_prefix) + 1:].strip("/")
            try:
                actor = self._signed_in_email()
                store = self._acl_store()
                if resource_id == "":
                    self._send(HTTPStatus.NOT_FOUND, {"error": "not_found", "path": path})
                    return
                action = self._first_query_value(query, "action") or "read"
                allowed = store.authorize(resource_id, actor, action)
                self._send(HTTPStatus.OK, {"resource_id": resource_id, "actor": actor, "action": action, "allowed": allowed})
            except ACLAuthorizationError as exc:
                self._send(HTTPStatus.FORBIDDEN, {"error": "acl_denied", "detail": str(exc)})
            return

        if path == self._acl_prefix:
            try:
                actor = self._signed_in_email()
                resource_id = self._first_query_value(query, "resource")
                if not resource_id:
                    raise ValueError("resource is required")
                self._send(HTTPStatus.OK, {"resource_id": resource_id, "actor": actor, "acl": self._acl_store().snapshot(resource_id)})
            except ACLAuthorizationError as exc:
                self._send(HTTPStatus.FORBIDDEN, {"error": "acl_denied", "detail": str(exc)})
            except ValueError as exc:
                self._send(HTTPStatus.BAD_REQUEST, {"error": "bad_request", "detail": str(exc)})
            return

        if path == self._prefix:
            try:
                limit_raw = self._first_query_value(query, "limit")
                limit = int(limit_raw) if limit_raw else None
                runs = configure_orchestrator().list(
                    status=self._first_query_value(query, "status"),
                    query=self._first_query_value(query, "q"),
                    agent=self._first_query_value(query, "agent"),
                    limit=limit,
                    owner_id=owner_id,
                )
                self._send(
                    HTTPStatus.OK,
                    {
                        "runs": runs,
                        "count": len(runs),
                        "filters": {
                            "status": self._first_query_value(query, "status"),
                            "q": self._first_query_value(query, "q"),
                            "agent": self._first_query_value(query, "agent"),
                            "limit": limit,
                        },
                    },
                )
            except (TypeError, ValueError) as exc:
                self._send(HTTPStatus.BAD_REQUEST, {"error": "bad_request", "detail": str(exc)})
            return

        if path.startswith(self._prefix + "/"):
            relative = path[len(self._prefix) + 1 :].strip("/")
            parts = relative.split("/") if relative else []
            if len(parts) == 2 and parts[1] == "timeline":
                run_id = parts[0]
                try:
                    events = configure_orchestrator().timeline(run_id, owner_id=owner_id)
                    self._send(HTTPStatus.OK, {"run_id": run_id, "events": events, "count": len(events)})
                except ValueError as exc:
                    self._send(HTTPStatus.NOT_FOUND, {"error": "orchestration_not_found", "detail": str(exc)})
                return

            if len(parts) != 1 or not parts[0]:
                self._send(HTTPStatus.NOT_FOUND, {"error": "not_found", "path": path})
                return
            run_id = parts[0]
            try:
                self._send(HTTPStatus.OK, {"run": configure_orchestrator().get(run_id, owner_id=owner_id)})
            except ValueError as exc:
                self._send(HTTPStatus.NOT_FOUND, {"error": "orchestration_not_found", "detail": str(exc)})
            return

        super().do_GET()

    def do_POST(self) -> None:  # noqa: N802
        path = urlsplit(self.path).path

        principal = None
        if self._is_protected_path(path):
            principal = self._require_principal()
            if not principal:
                return
        owner_id = str(principal.get("user_id") or "").strip() if principal else ""
        if path == self._prefix or path.startswith(self._prefix + "/"):
            if not owner_id:
                self._send(HTTPStatus.UNAUTHORIZED, {"error": "invalid_session_identity", "detail": "Verified session identity is incomplete."})
                return

        if path == self._acl_prefix:
            try:
                body = self._read_json()
                resource_id = str(body.get("resource_id", "")).strip()
                if not resource_id:
                    raise ValueError("resource_id is required")
                actor = self._signed_in_email()
                acl = self._acl_store().create(resource_id, actor)
                self._send(HTTPStatus.CREATED, {"resource_id": resource_id, "actor": actor, "acl": acl})
            except ACLAuthorizationError as exc:
                self._send(HTTPStatus.FORBIDDEN, {"error": "acl_denied", "detail": str(exc)})
            except ValueError as exc:
                self._send(HTTPStatus.BAD_REQUEST, {"error": "bad_request", "detail": str(exc)})
            return

        if path.startswith(self._acl_prefix + "/"):
            relative = path[len(self._acl_prefix) + 1:].strip("/")
            parts = relative.split("/") if relative else []
            if len(parts) != 2 or parts[1] not in {"share", "revoke", "transfer"}:
                self._send(HTTPStatus.NOT_FOUND, {"error": "not_found", "path": path})
                return
            resource_id, action = parts
            try:
                body = self._read_json()
                actor = self._signed_in_email()
                store = self._acl_store()
                target = str(body.get("email", "")).strip()
                if not target:
                    raise ValueError("email is required")
                if action == "share":
                    acl = store.share(resource_id, actor, target)
                elif action == "revoke":
                    acl = store.revoke(resource_id, actor, target)
                else:
                    acl = store.transfer(resource_id, actor, target)
                self._send(HTTPStatus.OK, {"resource_id": resource_id, "actor": actor, "action": action, "acl": acl})
            except ACLAuthorizationError as exc:
                self._send(HTTPStatus.FORBIDDEN, {"error": "acl_denied", "detail": str(exc)})
            except ValueError as exc:
                self._send(HTTPStatus.BAD_REQUEST, {"error": "bad_request", "detail": str(exc)})
            return

        if path == self._prefix:
            try:
                body = self._read_json()
                steps = body.get("steps")
                if not isinstance(steps, list):
                    raise ValueError("steps must be an array")
                if not all(isinstance(item, dict) for item in steps):
                    raise ValueError("every step must be an object")
                run = configure_orchestrator().create_run(
                    str(body.get("objective", "")),
                    [dict(item) for item in steps],
                    owner_id=owner_id,
                )
                self._send(HTTPStatus.CREATED, {"run": run})
            except (TypeError, ValueError) as exc:
                self._send(HTTPStatus.BAD_REQUEST, {"error": "bad_request", "detail": str(exc)})
            return

        if path.startswith(self._prefix + "/"):
            relative = path[len(self._prefix) + 1:].strip("/")
            parts = relative.split("/") if relative else []
            if len(parts) != 2 or parts[1] not in {"execute", "confirm", "retry", "cancel"}:
                self._send(HTTPStatus.NOT_FOUND, {"error": "not_found", "path": path})
                return
            run_id, action = parts
            try:
                if action in {"execute", "confirm", "retry", "cancel"}:
                    principal = self._require_owner()
                    if not principal:
                        return
                    owner_id = str(principal.get("user_id") or "").strip()
                    if not owner_id:
                        self._send(HTTPStatus.UNAUTHORIZED, {"error": "invalid_session_identity", "detail": "Verified session identity is incomplete."})
                        return
                body = self._read_json()
                if action == "execute":
                    run = configure_orchestrator().execute(run_id, confirmed=bool(body.get("confirmed", False)), owner_id=owner_id)
                elif action == "confirm":
                    run = configure_orchestrator().confirm(run_id, owner_id=owner_id)
                elif action == "retry":
                    step_id = body.get("step_id")
                    run = configure_orchestrator().retry(run_id, step_id=str(step_id).strip() if step_id else None, owner_id=owner_id)
                else:
                    run = configure_orchestrator().cancel(run_id, owner_id=owner_id)
                self._send(HTTPStatus.OK, {"run": run})
            except ValueError as exc:
                message = str(exc)
                if message.startswith("unknown orchestration run:"):
                    status = HTTPStatus.NOT_FOUND
                elif (
                    "already claimed" in message
                    or "reconciliation required" in message
                    or "operator reconciliation" in message
                    or "claim expired" in message
                ):
                    status = HTTPStatus.CONFLICT
                else:
                    status = HTTPStatus.BAD_REQUEST
                self._send(status, {"error": "orchestration_error", "detail": message})
            return

        super().do_POST()

    @staticmethod
    def _first_query_value(query: dict[str, list[str]], key: str) -> str | None:
        values = query.get(key)
        if not values:
            return None
        value = values[0].strip()
        return value or None


def main() -> int:
    parser = argparse.ArgumentParser(description="Research OS API with Multi-Agent Orchestrator")
    parser.add_argument("--host", default=os.getenv("RESEARCH_OS_API_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("RESEARCH_OS_API_PORT", "8787")))
    args = parser.parse_args()
    server = None
    try:
        configure_orchestrator()
        server = ThreadingHTTPServer((args.host, args.port), AgentResearchOSHandler)
        print(f"Research OS Agent API listening on http://{args.host}:{args.port}")
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if server is not None:
            server.server_close()
        close_orchestrator()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

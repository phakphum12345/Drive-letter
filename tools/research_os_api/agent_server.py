#!/usr/bin/env python3
"""Research OS HTTP API with Multi-Agent Orchestrator routes."""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import threading
import time
from http import HTTPStatus
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from agent_orchestrator import AgentOrchestrator, ORCHESTRATOR as _LEGACY_ORCHESTRATOR
from agent_provider_executor import GovernedAgentProviderExecutor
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
        return _LEGACY_ORCHESTRATOR
    if backend != "database":
        raise RuntimeError("RESEARCH_OS_ORCHESTRATION_BACKEND must be json or database")
    try:
        from cloud_local_store import CloudLocalStore
        from orchestration_durable_store import DurableOrchestrationStore
        from orchestration_permission_store import OrchestrationPermissionStore
    except ImportError:  # pragma: no cover - package import fallback
        from .cloud_local_store import CloudLocalStore
        from .orchestration_durable_store import DurableOrchestrationStore
        from .orchestration_permission_store import OrchestrationPermissionStore
    # CloudLocalStore enforces PostgreSQL in cloud/Render mode. No JSON or
    # ephemeral SQLite fallback is permitted there.
    store = CloudLocalStore()
    try:
        durable_store = DurableOrchestrationStore(store)
        permission_store = OrchestrationPermissionStore(store)
        return AgentOrchestrator(
            durable_store=durable_store,
            permission_store=permission_store,
        )
    except Exception:
        store.close()
        raise


ORCHESTRATOR = _configured_orchestrator()
_SERVICE_CLIENT_ROUTER = None
_SERVICE_CLIENT_ROUTER_LOCK = threading.Lock()


def _configured_service_client_router():
    """Build the live service-client router over canonical stores and orchestrator."""
    global _SERVICE_CLIENT_ROUTER
    if _SERVICE_CLIENT_ROUTER is not None:
        return _SERVICE_CLIENT_ROUTER
    with _SERVICE_CLIENT_ROUTER_LOCK:
        if _SERVICE_CLIENT_ROUTER is not None:
            return _SERVICE_CLIENT_ROUTER
        from tools.research_os_api.api_platform.management_service import ManagementService
        from tools.research_os_api.service_client.routes import JsonMissionStore, ServiceClientRouter

        management = ManagementService.from_env()
        configured_root = os.getenv("RESEARCH_OS_SERVICE_CLIENT_DATA_DIR", "").strip()
        if configured_root:
            root = Path(configured_root)
        else:
            data_dir = os.getenv("RESEARCH_OS_DATA_DIR", "").strip()
            root = Path(data_dir) / "service_client" if data_dir else Path("research/data/service_client")
        router = ServiceClientRouter(
            key_manager=management.key_manager,
            management_service=management,
            mission_store=JsonMissionStore(root / "missions.json"),
            registry=REGISTRY,
            orchestrator=ORCHESTRATOR,
            policy_version=os.getenv("RESEARCH_OS_SERVICE_CLIENT_POLICY_VERSION", "service-analysis-v1"),
            provider_state=os.getenv("RESEARCH_OS_SERVICE_CLIENT_PROVIDER_STATE", "unknown"),
        )
        _SERVICE_CLIENT_ROUTER = router
        return router


def _execution_readiness(orchestrator: AgentOrchestrator | None = None) -> dict[str, object]:
    """Report governed execution configuration separately from agent discovery health.

    A ready Agent definition or injected test callable is not proof that the
    canonical ResourceControlPlane-backed provider executor is configured.
    This endpoint intentionally does not perform a provider call or expose
    provider credentials/health claims.
    """
    target = orchestrator or ORCHESTRATOR
    runtime = getattr(target, "runtime", None)
    executor = getattr(runtime, "executor", None)
    configured = isinstance(executor, GovernedAgentProviderExecutor)
    adapter = getattr(executor, "_adapter", None) if configured else None
    control_plane = getattr(adapter, "control_plane", None)
    durable_accounting = getattr(control_plane, "durable_store", None) is not None
    policy = getattr(control_plane, "policy", None)
    policy_configured = policy is not None and bool(policy.snapshot())
    if not configured:
        state = "governed_executor_not_configured"
    elif not durable_accounting:
        state = "durable_resource_control_store_missing"
    elif not policy_configured:
        state = "resource_control_policy_not_configured"
    else:
        state = "governed_executor_durable_unverified"
    return {
        "executor_configured": configured,
        "durable_accounting_ready": durable_accounting,
        "policy_configured": policy_configured,
        "execution_ready": False,
        "state": state,
        "provider_health": "not_checked",
        "live_inference_verified": False,
    }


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

    def _handle_service_client(self, method: str) -> bool:
        path = urlsplit(self.path).path
        if not (path == "/service/v1" or path.startswith("/service/v1/")):
            return False
        from tools.research_os_api.service_client.routes import CONTRACT_VERSION, ServiceError

        headers = dict(self.headers.items())
        raw_correlation = self.headers.get("X-Correlation-ID", "").strip()
        correlation = (
            raw_correlation
            if 8 <= len(raw_correlation) <= 128
            else "service-" + os.urandom(8).hex()
        )
        body = None
        if method == "POST" and self.headers.get("Content-Length", "0") not in ("", "0"):
            try:
                body = self._read_json()
            except ValueError:
                error = ServiceError(
                    400, "invalid_request", "Request body must be a valid JSON object"
                ).payload(correlation)
                self._send(HTTPStatus.BAD_REQUEST, error)
                return True
        try:
            router = _configured_service_client_router()
        except Exception:
            error = ServiceError(
                503, "unavailable", "Service dependency is unavailable", retryable=True
            ).payload(correlation)
            self._send(HTTPStatus.SERVICE_UNAVAILABLE, {"contract_version": CONTRACT_VERSION, **error})
            return True
        status, payload = router.dispatch(method, self.path, headers, body)
        self._send(status, payload)
        return True

    def do_GET(self) -> None:  # noqa: N802
        if self._handle_service_client("GET"):
            return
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
            execution = _execution_readiness(ORCHESTRATOR)
            self._send(
                HTTPStatus.OK,
                {"agents": agents, "count": len(agents), "execution": execution},
            )
            return

        if path == self._agents_prefix + "/readiness":
            readiness = REGISTRY.readiness()
            registry_ready = bool(readiness.get("ready"))
            execution = _execution_readiness(ORCHESTRATOR)
            readiness["agent_registry_ready"] = registry_ready
            readiness["execution_ready"] = bool(execution["execution_ready"])
            readiness["execution"] = execution
            # "ready" now means the complete governed execution path is
            # configured, not merely that Agent definitions are healthy.
            readiness["ready"] = registry_ready and bool(execution["execution_ready"])
            return self._send(HTTPStatus.OK, readiness)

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
                runs = ORCHESTRATOR.list(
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
            if len(parts) == 3 and parts[1] == "permission-grants":
                principal = self._require_owner()
                if not principal:
                    return
                owner = str(principal.get("user_id") or "").strip()
                try:
                    grant = ORCHESTRATOR.get_step_permission_grant(
                        parts[0], parts[2], owner_id=owner
                    )
                    self._send(HTTPStatus.OK, {"grant": grant})
                except PermissionError as exc:
                    self._send(HTTPStatus.FORBIDDEN, {"error": "permission_denied", "detail": str(exc)})
                except ValueError as exc:
                    self._send(HTTPStatus.NOT_FOUND, {"error": "permission_grant_not_found", "detail": str(exc)})
                return
            if len(parts) == 2 and parts[1] == "timeline":
                run_id = parts[0]
                try:
                    events = ORCHESTRATOR.timeline(run_id, owner_id=owner_id)
                    self._send(HTTPStatus.OK, {"run_id": run_id, "events": events, "count": len(events)})
                except ValueError as exc:
                    self._send(HTTPStatus.NOT_FOUND, {"error": "orchestration_not_found", "detail": str(exc)})
                return

            if len(parts) != 1 or not parts[0]:
                self._send(HTTPStatus.NOT_FOUND, {"error": "not_found", "path": path})
                return
            run_id = parts[0]
            try:
                self._send(HTTPStatus.OK, {"run": ORCHESTRATOR.get(run_id, owner_id=owner_id)})
            except ValueError as exc:
                self._send(HTTPStatus.NOT_FOUND, {"error": "orchestration_not_found", "detail": str(exc)})
            return

        super().do_GET()

    def _handle_executor_callback(self) -> None:
        secret = os.getenv("RESEARCH_OS_EXECUTOR_CALLBACK_SECRET", "")
        if len(secret) < 32:
            self._send(
                HTTPStatus.SERVICE_UNAVAILABLE,
                {"error": "executor_callback_not_configured"},
            )
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send(HTTPStatus.BAD_REQUEST, {"error": "invalid_content_length"})
            return
        if length < 1 or length > 65536:
            self._send(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "callback_payload_size_invalid"})
            return
        raw = self.rfile.read(length)
        timestamp = self.headers.get("X-Research-OS-Callback-Timestamp", "")
        signature = self.headers.get("X-Research-OS-Callback-Signature", "")
        try:
            timestamp_value = int(timestamp)
        except (TypeError, ValueError):
            self._send(HTTPStatus.UNAUTHORIZED, {"error": "callback_signature_invalid"})
            return
        if abs(int(time.time()) - timestamp_value) > 300:
            self._send(HTTPStatus.UNAUTHORIZED, {"error": "callback_timestamp_expired"})
            return
        executor_id = str(self.headers.get("X-Research-OS-Executor-ID", "")).strip()
        if (
            not executor_id
            or len(executor_id) > 128
            or any(character.isspace() for character in executor_id)
        ):
            self._send(HTTPStatus.BAD_REQUEST, {"error": "callback_executor_identity_invalid"})
            return
        signed = (
            timestamp.encode("ascii") + b"." + executor_id.encode("utf-8") + b"." + raw
        )
        expected = "sha256=" + hmac.new(
            secret.encode("utf-8"), signed, hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(expected, signature):
            self._send(HTTPStatus.UNAUTHORIZED, {"error": "callback_signature_invalid"})
            return
        try:
            body = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            self._send(HTTPStatus.BAD_REQUEST, {"error": "callback_json_invalid"})
            return
        if not isinstance(body, dict) or not isinstance(body.get("payload"), dict):
            self._send(HTTPStatus.BAD_REQUEST, {"error": "callback_payload_invalid"})
            return
        callback_id = str(body.get("callback_id") or "").strip()
        idempotency_key = str(body.get("idempotency_key") or "").strip()
        request_fingerprint = str(body.get("request_fingerprint") or "").strip()
        task_id = str(body.get("task_id") or "").strip() or None
        status = str(body.get("status") or "").strip().lower()
        if not callback_id or not idempotency_key or not request_fingerprint or not status:
            self._send(HTTPStatus.BAD_REQUEST, {"error": "callback_identity_incomplete"})
            return
        store = getattr(ORCHESTRATOR, "durable_store", None)
        if store is None:
            self._send(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "durable_orchestration_unavailable"})
            return
        intent = store.get_dispatch_intent_by_key(idempotency_key)
        if intent is None:
            self._send(HTTPStatus.NOT_FOUND, {"error": "dispatch_intent_not_found"})
            return
        if executor_id != intent["executor_id"]:
            self._send(HTTPStatus.FORBIDDEN, {"error": "callback_executor_mismatch"})
            return
        try:
            result = store.record_executor_callback(
                executor_id=executor_id,
                callback_id=callback_id,
                owner_id=intent["owner_id"],
                run_id=intent["run_id"],
                step_id=intent["step_id"],
                attempt=intent["attempt"],
                idempotency_key=idempotency_key,
                request_fingerprint=request_fingerprint,
                task_id=task_id,
                status=status,
                payload=body["payload"],
                authenticated=True,
            )
        except ValueError as exc:
            self._send(HTTPStatus.BAD_REQUEST, {"error": "callback_rejected", "detail": str(exc)})
            return
        applicability = result["applicability"]
        response_status = {
            "candidate": HTTPStatus.ACCEPTED,
            "duplicate": HTTPStatus.OK,
            "stale": HTTPStatus.ACCEPTED,
            "conflict": HTTPStatus.CONFLICT,
            "rejected": HTTPStatus.UNAUTHORIZED,
        }.get(applicability, HTTPStatus.BAD_REQUEST)
        self._send(response_status, {"callback": result})

    def do_POST(self) -> None:  # noqa: N802
        if self._handle_service_client("POST"):
            return
        path = urlsplit(self.path).path
        if path == "/v1/agents/orchestrations/callbacks":
            self._handle_executor_callback()
            return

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
                run = ORCHESTRATOR.create_run(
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
            if len(parts) == 4 and parts[1] == "steps" and parts[3] == "permission-grant":
                principal = self._require_owner()
                if not principal:
                    return
                owner = str(principal.get("user_id") or "").strip()
                session = str(principal.get("session_id") or "").strip()
                try:
                    grant = ORCHESTRATOR.request_step_permission_grant(
                        parts[0], parts[2], owner_id=owner,
                        principal_id=owner, session_id=session,
                    )
                    self._send(HTTPStatus.CREATED, {"grant": grant})
                except PermissionError as exc:
                    self._send(HTTPStatus.FORBIDDEN, {"error": "permission_denied", "detail": str(exc)})
                except ValueError as exc:
                    self._send(HTTPStatus.BAD_REQUEST, {"error": "bad_request", "detail": str(exc)})
                return
            if len(parts) == 4 and parts[1] == "permission-grants" and parts[3] in {"approve", "deny", "revoke"}:
                principal = self._require_owner()
                if not principal:
                    return
                owner = str(principal.get("user_id") or "").strip()
                try:
                    if parts[3] == "revoke":
                        revoked = ORCHESTRATOR.revoke_step_permission_grant(
                            parts[0], parts[2], owner_id=owner, actor_id=owner,
                            reason=str((self._read_json() or {}).get("reason") or ""),
                        )
                        self._send(HTTPStatus.OK, {"revoked": revoked})
                    else:
                        body = self._read_json()
                        grant = ORCHESTRATOR.decide_step_permission_grant(
                            parts[0], parts[2], owner_id=owner, approver_id=owner,
                            approved=parts[3] == "approve",
                            reason=str(body.get("reason") or ""),
                        )
                        self._send(HTTPStatus.OK, {"grant": grant})
                except PermissionError as exc:
                    self._send(HTTPStatus.FORBIDDEN, {"error": "permission_denied", "detail": str(exc)})
                except ValueError as exc:
                    self._send(HTTPStatus.BAD_REQUEST, {"error": "bad_request", "detail": str(exc)})
                return
            if len(parts) != 2 or parts[1] not in {"execute", "confirm", "retry", "cancel", "reconcile"}:
                self._send(HTTPStatus.NOT_FOUND, {"error": "not_found", "path": path})
                return
            run_id, action = parts
            try:
                session_id_value = str(principal.get("session_id") or "").strip() if principal else ""
                if action in {"execute", "confirm", "retry", "cancel"}:
                    principal = self._require_owner()
                    if not principal:
                        return
                    owner_id = str(principal.get("user_id") or "").strip()
                    session_id_value = str(principal.get("session_id") or "").strip()
                    if not owner_id or not session_id_value:
                        self._send(HTTPStatus.UNAUTHORIZED, {"error": "invalid_session_identity", "detail": "Verified session identity is incomplete."})
                        return
                body = self._read_json()
                if action == "execute":
                    run = ORCHESTRATOR.execute(
                        run_id, confirmed=bool(body.get("confirmed", False)),
                        owner_id=owner_id, session_id=session_id_value,
                    )
                elif action == "confirm":
                    run = ORCHESTRATOR.confirm(
                        run_id, owner_id=owner_id, session_id=session_id_value
                    )
                elif action == "retry":
                    step_id = body.get("step_id")
                    run = ORCHESTRATOR.retry(
                        run_id, step_id=str(step_id).strip() if step_id else None,
                        owner_id=owner_id, session_id=session_id_value,
                    )
                elif action == "reconcile":
                    callback_id = str(body.get("callback_id") or "").strip()
                    if not callback_id:
                        raise ValueError("callback_id is required")
                    run = ORCHESTRATOR.reconcile_executor_callback(
                        run_id, callback_id, owner_id=owner_id
                    )
                else:
                    run = ORCHESTRATOR.cancel(run_id, owner_id=owner_id)
                self._send(HTTPStatus.OK, {"run": run})
            except PermissionError as exc:
                self._send(HTTPStatus.FORBIDDEN, {"error": "permission_denied", "detail": str(exc)})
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
    server = ThreadingHTTPServer((args.host, args.port), AgentResearchOSHandler)
    print(f"Research OS Agent API listening on http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        ORCHESTRATOR.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

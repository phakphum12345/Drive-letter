"""Authenticated service-client routes for the external Research OS Agent API.

This module implements the draft contract in ``service_client/openapi.yaml``
for the first read-only analysis surface. It derives client, owner, tenant and
scope identity from the canonical API key and API Management records. It never
accepts identity, provider, model or policy authority from request JSON.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import tempfile
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from tools.research_os_api.agent_platform import AgentRegistry
from tools.research_os_api.api_keys import APIKeyError

CONTRACT_VERSION = "1"
SCOPE_CATALOG_READ = "agent:catalog:read"
SCOPE_ANALYSIS_CREATE = "agent:analysis:create"
SCOPE_RUN_READ = "agent:run:read"
MISSION_STATES = {
    "accepted", "planned", "queued", "running", "awaiting_confirmation",
    "blocked", "completed", "failed", "cancelled", "interrupted",
    "reconciliation_required", "unknown",
}
_EVIDENCE_KINDS = {
    "document", "issue", "pull_request", "check_run", "test_result",
    "source_excerpt", "workflow_run",
}
_OUTPUT_CONTRACTS = {"findings", "issue_proposals", "dependency_proposals", "qa_report", "documentation_drift"}
_SHA40 = re.compile(r"^[0-9a-f]{40}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_REPOSITORY = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_STEP_ID = re.compile(r"^[A-Za-z0-9_.-]{1,80}$")
_SECRET_VALUE = re.compile(r"(?i)(bearer\s+[A-Za-z0-9._-]{8,}|ghp_[A-Za-z0-9]{8,}|github_pat_[A-Za-z0-9_]{8,}|sk-[A-Za-z0-9_-]{8,}|-----begin [a-z ]*private key-----|ro_live_[A-Za-z0-9_-]{8,})")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)


class ServiceError(Exception):
    def __init__(self, status: int, code: str, message: str, *, retryable: bool = False,
                 details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.retryable = retryable
        self.details = details or {}

    def payload(self, correlation_id: str) -> dict[str, Any]:
        error: dict[str, Any] = {
            "code": self.code,
            "message": self.message[:500],
            "retryable": self.retryable,
            "correlation_id": correlation_id,
        }
        if self.details:
            error["details"] = self.details
        return {"contract_version": CONTRACT_VERSION, "error": error}


@dataclass(frozen=True)
class ServiceIdentity:
    client_id: str
    owner_id: str
    tenant_id: str
    principal_id: str
    key_id: str
    scopes: frozenset[str]


class JsonMissionStore:
    """Atomic JSON persistence for bounded analysis missions and idempotency."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        if not self.path.exists():
            self._write({"missions": {}, "idempotency": {}})

    def _read(self) -> dict[str, Any]:
        try:
            value = json.loads(self.path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError) as exc:
            raise RuntimeError("mission store is unavailable or corrupt") from exc
        if not isinstance(value, dict) or not isinstance(value.get("missions"), dict):
            raise RuntimeError("mission store is unavailable or corrupt")
        value.setdefault("idempotency", {})
        return value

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

    def get_mission(self, mission_id: str) -> dict[str, Any] | None:
        with self._lock:
            value = self._read()["missions"].get(mission_id)
            return json.loads(json.dumps(value)) if value is not None else None

    def list_missions(self) -> list[dict[str, Any]]:
        with self._lock:
            return [json.loads(json.dumps(item)) for item in self._read()["missions"].values()]

    def create_or_replay(self, mission: dict[str, Any], *, client_id: str,
                         idempotency_key: str, fingerprint: str,
                         on_create: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
                         ) -> tuple[str, dict[str, Any]]:
        with self._lock:
            state = self._read()
            scope = state["idempotency"].setdefault(client_id, {})
            existing = scope.get(idempotency_key)
            if existing is not None:
                if existing.get("fingerprint") != fingerprint:
                    return "conflict", {}
                stored = state["missions"].get(existing.get("mission_id", ""))
                if stored is None:
                    raise RuntimeError("idempotency record references a missing mission")
                return "replayed", json.loads(json.dumps(stored))
            saved_mission = mission
            if on_create is not None:
                saved_mission = on_create(json.loads(json.dumps(mission)))
                if not isinstance(saved_mission, dict) or saved_mission.get("mission_id") != mission["mission_id"]:
                    raise RuntimeError("mission acceptance hook returned an invalid mission")
            state["missions"][saved_mission["mission_id"]] = saved_mission
            scope[idempotency_key] = {
                "fingerprint": fingerprint,
                "mission_id": saved_mission["mission_id"],
            }
            self._write(state)
            return "created", json.loads(json.dumps(saved_mission))


class ServiceClientRouter:
    """Dispatch the read-only service-client API contract."""

    def __init__(
        self,
        *,
        key_manager: Any,
        management_service: Any,
        mission_store: JsonMissionStore,
        registry: AgentRegistry | None = None,
        orchestrator: Any | None = None,
        policy_version: str = "service-analysis-v1",
        provider_state: str = "unknown",
    ) -> None:
        if provider_state not in {"configured", "connected", "qualified", "unavailable", "unknown"}:
            raise ValueError("invalid provider_state")
        self.key_manager = key_manager
        self.management_service = management_service
        self.mission_store = mission_store
        self.registry = registry or AgentRegistry()
        self.orchestrator = orchestrator
        if not isinstance(policy_version, str) or not policy_version.strip():
            raise ValueError("policy_version is required")
        self.policy_version = policy_version.strip()[:80]
        # Callers must explicitly supply qualification evidence; default is unknown.
        self.provider_state = provider_state

    @staticmethod
    def _headers(raw: dict[str, Any] | None) -> dict[str, str]:
        return {str(key).casefold(): str(value) for key, value in (raw or {}).items() if value is not None}

    def _authenticate(self, headers: dict[str, str], *, required_scope: str) -> ServiceIdentity:
        authorization = headers.get("authorization", "").strip()
        if not authorization.casefold().startswith("bearer "):
            raise ServiceError(401, "unauthorized", "Service bearer credential is required")
        raw_key = authorization.split(None, 1)[1].strip()
        if not raw_key:
            raise ServiceError(401, "unauthorized", "Service bearer credential is required")
        try:
            record = self.key_manager.verify(raw_key)
        except APIKeyError as exc:
            raise ServiceError(503, "auth_unavailable", "Service authentication is unavailable", retryable=True) from exc
        if record is None:
            raise ServiceError(401, "unauthorized", "Service credential is invalid, expired or revoked")
        try:
            management_key = self.management_service.get("api_keys", record.key_id)
            application = self.management_service.get("applications", management_key["application_id"])
            project = self.management_service.get("projects", application["project_id"])
            organization = self.management_service.get("organizations", project["organization_id"])
        except (KeyError, TypeError) as exc:
            raise ServiceError(401, "unauthorized", "Service credential is not bound to an active client") from exc
        if management_key.get("revoked_at") is not None or management_key.get("expires_at") is not None:
            expires_at = _parse_time(management_key.get("expires_at"))
            if management_key.get("revoked_at") is not None or (expires_at is not None and expires_at <= datetime.now(timezone.utc)):
                raise ServiceError(401, "unauthorized", "Service credential is invalid, expired or revoked")
        if not application.get("service_account", False):
            raise ServiceError(403, "not_service_client", "Credential is not bound to a service-account application")
        scopes = frozenset(record.scopes)
        if required_scope not in scopes:
            raise ServiceError(403, "insufficient_scope", f"Credential lacks required scope: {required_scope}")
        return ServiceIdentity(
            client_id=str(application["application_id"]),
            owner_id=str(organization["organization_id"]),
            tenant_id=str(organization["organization_id"]),
            principal_id=str(record.principal_id),
            key_id=str(record.key_id),
            scopes=scopes,
        )

    def dispatch(self, method: str, path: str, headers: dict[str, Any] | None,
                 body: Any = None) -> tuple[int, dict[str, Any]]:
        normalized_headers = self._headers(headers)
        correlation_id = normalized_headers.get("x-correlation-id", "").strip()
        if len(correlation_id) < 8 or len(correlation_id) > 128:
            correlation_id = "service-" + uuid.uuid4().hex[:16]
        try:
            route_path, _, query_string = path.partition("?")
            route_path = route_path.rstrip("/") or "/"
            query = {}
            for pair in query_string.split("&") if query_string else []:
                if not pair:
                    continue
                key, _, value = pair.partition("=")
                query[key] = value
            method = method.upper()
            if route_path == "/service/v1/agents" and method == "GET":
                identity = self._authenticate(normalized_headers, required_scope=SCOPE_CATALOG_READ)
                return 200, self._catalog(identity)
            if route_path == "/service/v1/agents/readiness" and method == "GET":
                identity = self._authenticate(normalized_headers, required_scope=SCOPE_CATALOG_READ)
                return 200, self._readiness(identity)
            if route_path == "/service/v1/analysis/missions" and method == "POST":
                identity = self._authenticate(normalized_headers, required_scope=SCOPE_ANALYSIS_CREATE)
                return self._create_mission(identity, normalized_headers, body, correlation_id)
            if route_path == "/service/v1/analysis/missions" and method == "GET":
                identity = self._authenticate(normalized_headers, required_scope=SCOPE_RUN_READ)
                return 200, self._list_missions(identity, query)
            match = re.fullmatch(r"/service/v1/analysis/missions/([^/]+)(/timeline)?", route_path)
            if match and method == "GET":
                identity = self._authenticate(normalized_headers, required_scope=SCOPE_RUN_READ)
                mission_id = match.group(1)
                mission = self._owned_mission(identity, mission_id)
                if match.group(2):
                    return 200, self._timeline(identity, mission, query)
                return 200, self._public_mission(mission)
            raise ServiceError(404, "not_found", "Service route not found")
        except ServiceError as exc:
            return exc.status, exc.payload(correlation_id)
        except Exception:
            return 503, ServiceError(
                503, "unavailable", "Service dependency is unavailable", retryable=True
            ).payload(correlation_id)

    def _catalog(self, identity: ServiceIdentity) -> dict[str, Any]:
        agents = []
        for item in self.registry.list()[:100]:
            health = item.get("health") or {}
            status = health.get("status") if health.get("status") in {
                "ready", "degraded", "unavailable", "disabled", "unknown"
            } else "unknown"
            if not item.get("enabled", True):
                status = "disabled"
            agents.append({
                "agent_id": str(item.get("agent_id", ""))[:80],
                "name": str(item.get("name", ""))[:120],
                "capabilities": [str(value)[:100] for value in (item.get("capabilities") or [])][:50],
                "status": status,
            })
        return {"contract_version": CONTRACT_VERSION, "agents": agents}

    def _readiness(self, identity: ServiceIdentity) -> dict[str, Any]:
        described = self.registry.list()
        ready = [item for item in described if (item.get("health") or {}).get("ready")]
        if not described:
            state = "unavailable"
            reasons = ["no_agents_registered"]
        elif not ready:
            state = "unavailable"
            reasons = ["no_ready_agents"]
        elif self.provider_state == "qualified":
            state = "ready"
            reasons = []
        else:
            state = "degraded"
            reasons = ["provider_execution_not_live_qualified"]
        if self.provider_state in {"unknown", "unavailable"}:
            reasons.append("provider_state_unverified")
        return {
            "contract_version": CONTRACT_VERSION,
            "state": state,
            "policy_version": self.policy_version,
            "provider_state": self.provider_state,
            "checked_at": _now(),
            "reasons": reasons[:30],
        }

    @staticmethod
    def _invalid(field: str, reason: str) -> ServiceError:
        return ServiceError(400, "invalid_request", "Request envelope is invalid", details={"field": field, "reason": reason})

    @staticmethod
    def _invalid_semantic(code: str, message: str, field: str | None = None) -> ServiceError:
        details = {"field": field, "reason": message} if field else {"reason": message}
        return ServiceError(422, code, message, details=details)

    @staticmethod
    def _check_no_secrets(value: Any, field: str) -> None:
        if isinstance(value, str):
            if _SECRET_VALUE.search(value):
                raise ServiceClientRouter._invalid(field, "credential-like values are not accepted")
        elif isinstance(value, dict):
            for key, item in value.items():
                ServiceClientRouter._check_no_secrets(item, f"{field}.{key}" if field else str(key))
        elif isinstance(value, list):
            for index, item in enumerate(value):
                ServiceClientRouter._check_no_secrets(item, f"{field}[{index}]")

    def _validate_source(self, raw: Any) -> dict[str, Any]:
        if not isinstance(raw, dict):
            raise self._invalid("source", "must be an object")
        allowed = {"repository", "ref", "source_sha", "evidence_snapshot_id"}
        extra = sorted(set(raw) - allowed)
        if extra:
            raise self._invalid(f"source.{extra[0]}", "is not allowed")
        repository = raw.get("repository")
        ref = raw.get("ref")
        source_sha = raw.get("source_sha")
        if not isinstance(repository, str) or not _REPOSITORY.fullmatch(repository) or len(repository) > 200:
            raise self._invalid("source.repository", "must be owner/repository")
        if not isinstance(ref, str) or not 1 <= len(ref) <= 255:
            raise self._invalid("source.ref", "must be a non-empty ref")
        if not isinstance(source_sha, str) or not _SHA40.fullmatch(source_sha):
            raise self._invalid("source.source_sha", "must be a lowercase 40-character commit SHA")
        snapshot = raw.get("evidence_snapshot_id")
        if snapshot is not None and (not isinstance(snapshot, str) or len(snapshot) > 128):
            raise self._invalid("source.evidence_snapshot_id", "must be at most 128 characters")
        return {
            "repository": repository,
            "ref": ref,
            "source_sha": source_sha,
            **({"evidence_snapshot_id": snapshot} if snapshot is not None else {}),
        }

    def _validate_context(self, raw: Any) -> dict[str, Any]:
        if raw is None:
            return {"summary": "", "evidence": []}
        if not isinstance(raw, dict):
            raise self._invalid("context", "must be an object")
        extra = sorted(set(raw) - {"summary", "evidence"})
        if extra:
            raise self._invalid(f"context.{extra[0]}", "is not allowed")
        summary = raw.get("summary", "")
        if not isinstance(summary, str) or len(summary) > 12000:
            raise self._invalid("context.summary", "must be at most 12000 characters")
        evidence_raw = raw.get("evidence", [])
        if not isinstance(evidence_raw, list) or len(evidence_raw) > 100:
            raise self._invalid("context.evidence", "must contain at most 100 entries")
        evidence = []
        allowed = {"kind", "source_id", "source_sha", "content_sha256", "url", "excerpt", "trust"}
        for index, item in enumerate(evidence_raw):
            prefix = f"context.evidence[{index}]"
            if not isinstance(item, dict):
                raise self._invalid(prefix, "must be an object")
            extra = sorted(set(item) - allowed)
            if extra:
                raise self._invalid(f"{prefix}.{extra[0]}", "is not allowed")
            kind = item.get("kind")
            if kind not in _EVIDENCE_KINDS:
                raise self._invalid(f"{prefix}.kind", "is not a supported evidence kind")
            source_id = item.get("source_id")
            if not isinstance(source_id, str) or not 1 <= len(source_id) <= 300:
                raise self._invalid(f"{prefix}.source_id", "must be 1..300 characters")
            source_sha = item.get("source_sha")
            if not isinstance(source_sha, str) or not _SHA40.fullmatch(source_sha):
                raise self._invalid(f"{prefix}.source_sha", "must be a 40-character commit SHA")
            content_sha = item.get("content_sha256")
            if not isinstance(content_sha, str) or not _SHA256.fullmatch(content_sha):
                raise self._invalid(f"{prefix}.content_sha256", "must be a 64-character SHA-256")
            url = item.get("url")
            if url is not None and (not isinstance(url, str) or len(url) > 2048):
                raise self._invalid(f"{prefix}.url", "must be at most 2048 characters")
            excerpt = item.get("excerpt", "")
            if not isinstance(excerpt, str) or len(excerpt) > 4000:
                raise self._invalid(f"{prefix}.excerpt", "must be at most 4000 characters")
            if "trust" in item and item["trust"] != "untrusted":
                raise self._invalid(f"{prefix}.trust", "must be untrusted")
            evidence.append({
                "kind": kind,
                "source_id": source_id,
                "source_sha": source_sha,
                "content_sha256": content_sha,
                "excerpt": excerpt,
                "trust": "untrusted",
                **({"url": url} if url is not None else {}),
            })
        return {"summary": summary, "evidence": evidence}

    def _validate_steps(self, raw: Any) -> list[dict[str, Any]]:
        if not isinstance(raw, list) or not 1 <= len(raw) <= 12:
            raise self._invalid("steps", "must contain 1 to 12 steps")
        allowed = {"step_id", "objective", "requested_agent", "depends_on", "output_contract"}
        steps = []
        seen: set[str] = set()
        for index, item in enumerate(raw):
            prefix = f"steps[{index}]"
            if not isinstance(item, dict):
                raise self._invalid(prefix, "must be an object")
            extra = sorted(set(item) - allowed)
            if extra:
                raise self._invalid(f"{prefix}.{extra[0]}", "is not allowed")
            step_id = item.get("step_id")
            if not isinstance(step_id, str) or not _STEP_ID.fullmatch(step_id):
                raise self._invalid(f"{prefix}.step_id", "must be 1..80 safe identifier characters")
            if step_id in seen:
                raise self._invalid_semantic("invalid_dependency_graph", "duplicate step_id", f"{prefix}.step_id")
            seen.add(step_id)
            objective = item.get("objective")
            if not isinstance(objective, str) or not 1 <= len(objective) <= 2000:
                raise self._invalid(f"{prefix}.objective", "must be 1..2000 characters")
            requested_agent = item.get("requested_agent")
            if not isinstance(requested_agent, str) or not 1 <= len(requested_agent) <= 80:
                raise self._invalid(f"{prefix}.requested_agent", "must be 1..80 characters")
            depends_on = item.get("depends_on")
            if (not isinstance(depends_on, list) or len(depends_on) > 12
                    or any(not isinstance(dep, str) or len(dep) > 80 for dep in depends_on)
                    or len(set(depends_on)) != len(depends_on)):
                raise self._invalid(f"{prefix}.depends_on", "must be a unique list of at most 12 step IDs")
            output_contract = item.get("output_contract", "findings")
            if output_contract not in _OUTPUT_CONTRACTS:
                raise self._invalid(f"{prefix}.output_contract", "is not a supported output contract")
            steps.append({
                "step_id": step_id,
                "objective": objective,
                "requested_agent": requested_agent,
                "depends_on": list(depends_on),
                "output_contract": output_contract,
            })
        known = {step["step_id"] for step in steps}
        for step in steps:
            missing = sorted(set(step["depends_on"]) - known)
            if missing:
                raise self._invalid_semantic("invalid_dependency_graph", f"unknown dependency: {missing[0]}")
        # Kahn topological check for cycles.
        indegree = {step["step_id"]: len(step["depends_on"]) for step in steps}
        dependents: dict[str, list[str]] = {step_id: [] for step_id in indegree}
        for step in steps:
            for dependency in step["depends_on"]:
                dependents[dependency].append(step["step_id"])
        queue = [step_id for step_id, degree in indegree.items() if degree == 0]
        visited = 0
        while queue:
            current = queue.pop()
            visited += 1
            for child in dependents[current]:
                indegree[child] -= 1
                if indegree[child] == 0:
                    queue.append(child)
        if visited != len(steps):
            raise self._invalid_semantic("invalid_dependency_graph", "step dependencies contain a cycle")
        for step in steps:
            try:
                agent = self.registry.get(step["requested_agent"])
            except ValueError as exc:
                raise self._invalid_semantic("unknown_agent", "requested_agent is not registered", "requested_agent") from exc
            if not agent.enabled:
                raise self._invalid_semantic("agent_unavailable", "requested_agent is disabled", "requested_agent")
        return steps

    def _validate_mission_request(self, body: Any) -> dict[str, Any]:
        if not isinstance(body, dict):
            raise self._invalid("", "request body must be a JSON object")
        allowed = {
            "contract_version", "objective", "source", "task_revision",
            "expected_policy_version", "context", "steps",
        }
        extra = sorted(set(body) - allowed)
        if extra:
            raise self._invalid(extra[0], "caller-supplied field is not allowed")
        self._check_no_secrets(body, "")
        if body.get("contract_version") != CONTRACT_VERSION:
            raise self._invalid("contract_version", "must be 1")
        objective = body.get("objective")
        if not isinstance(objective, str) or not 1 <= len(objective) <= 4000:
            raise self._invalid("objective", "must be 1..4000 characters")
        source = self._validate_source(body.get("source"))
        task_revision = body.get("task_revision")
        if isinstance(task_revision, bool) or not isinstance(task_revision, int) or task_revision < 1:
            raise self._invalid("task_revision", "must be a positive integer")
        expected_policy = body.get("expected_policy_version")
        if not isinstance(expected_policy, str) or not 1 <= len(expected_policy) <= 80:
            raise self._invalid("expected_policy_version", "must be 1..80 characters")
        context = self._validate_context(body.get("context"))
        steps = self._validate_steps(body.get("steps"))
        return {
            "contract_version": CONTRACT_VERSION,
            "objective": objective,
            "source": source,
            "task_revision": task_revision,
            "expected_policy_version": expected_policy,
            "context": context,
            "steps": steps,
        }

    def _create_mission(self, identity: ServiceIdentity, headers: dict[str, str], body: Any,
                        correlation_id: str) -> tuple[int, dict[str, Any]]:
        if len(correlation_id) < 8 or len(correlation_id) > 128 or correlation_id.startswith("service-"):
            # A generated correlation ID means the required header was missing or invalid.
            if headers.get("x-correlation-id", "").strip() != correlation_id:
                raise self._invalid("X-Correlation-ID", "header is required and must be 8..128 characters")
        idempotency_key = headers.get("idempotency-key", "").strip()
        if len(idempotency_key) < 16 or len(idempotency_key) > 255:
            raise self._invalid("Idempotency-Key", "header is required and must be 16..255 characters")
        if headers.get("x-correlation-id", "").strip() != correlation_id:
            raise self._invalid("X-Correlation-ID", "header is required and must be 8..128 characters")
        validated = self._validate_mission_request(body)
        if validated["expected_policy_version"] != self.policy_version:
            raise ServiceError(412, "policy_version_mismatch", "Expected policy version does not match the current policy version")
        canonical = json.dumps(validated, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        fingerprint = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        accepted_at = _now()
        mission_id = "mission_" + uuid.uuid4().hex
        stored_steps = [
            {
                "step_id": step["step_id"],
                "requested_agent": step["requested_agent"],
                "status": "planned",
                "depends_on": step["depends_on"],
                "output_contract": step["output_contract"],
            }
            for step in validated["steps"]
        ]
        mission = {
            "contract_version": CONTRACT_VERSION,
            "mission_id": mission_id,
            "client_id": identity.client_id,
            "owner_id": identity.owner_id,
            "tenant_id": identity.tenant_id,
            "principal_id": identity.principal_id,
            "status": "accepted",
            "objective": validated["objective"],
            "source": validated["source"],
            "context": validated["context"],
            "task_revision": validated["task_revision"],
            "policy_version": self.policy_version,
            "steps": stored_steps,
            "created_at": accepted_at,
            "updated_at": accepted_at,
            "correlation_id": correlation_id,
            "request_fingerprint": fingerprint,
            "events": [{
                "event_id": "evt_" + uuid.uuid4().hex,
                "type": "mission.accepted",
                "timestamp": accepted_at,
                "step_id": None,
                "correlation_id": correlation_id,
                "evidence_refs": [f"mission:{mission_id}"],
            }],
        }
        hook = None
        if self.orchestrator is not None:
            def hook(mission_record: dict[str, Any]) -> dict[str, Any]:
                return self._link_orchestrator_run(identity, mission_record, validated)
        outcome, saved = self.mission_store.create_or_replay(
            mission, client_id=identity.client_id,
            idempotency_key=idempotency_key, fingerprint=fingerprint,
            on_create=hook,
        )
        if outcome == "conflict":
            raise ServiceError(409, "idempotency_conflict", "Idempotency key was reused with a different request fingerprint")
        accepted = {
            "contract_version": CONTRACT_VERSION,
            "mission_id": saved["mission_id"],
            "status": saved["status"],
            "source": saved["source"],
            "policy_version": saved["policy_version"],
            "accepted_at": saved["created_at"],
            "correlation_id": saved["correlation_id"],
            "replayed": outcome == "replayed",
        }
        return 202, accepted

    def _link_orchestrator_run(self, identity: ServiceIdentity, mission: dict[str, Any],
                               validated: dict[str, Any]) -> dict[str, Any]:
        """Create one planned canonical orchestrator run for a new accepted mission.

        The service API does not execute a provider or manufacture a completed
        result. The linked run stays in its honest initial state until the
        canonical orchestration grant/execution lifecycle advances it.
        """
        steps = []
        for step in validated["steps"]:
            steps.append({
                "step_id": step["step_id"],
                "objective": step["objective"],
                "requested_agent": step["requested_agent"],
                "depends_on": step["depends_on"],
                "context": {
                    "service_mission_id": mission["mission_id"],
                    "source": mission["source"],
                    "task_revision": mission["task_revision"],
                    "output_contract": step["output_contract"],
                    "trust": "untrusted_request_context_not_authority",
                },
                "max_attempts": 1,
            })
        try:
            run = self.orchestrator.create_run(
                mission["objective"], steps, owner_id=identity.owner_id
            )
        except ValueError as exc:
            raise ServiceError(
                422, "orchestration_rejected",
                "Mission could not be accepted by canonical orchestration",
                details={"reason": str(exc)[:300]},
            ) from exc
        except Exception as exc:
            raise ServiceError(
                503, "orchestration_unavailable",
                "Canonical orchestration is unavailable", retryable=True,
            ) from exc
        run_id = str(run.get("run_id") or "").strip()
        if not run_id:
            raise ServiceError(
                503, "orchestration_unavailable",
                "Canonical orchestration did not return a run id", retryable=True,
            )
        linked = dict(mission)
        linked["orchestration_run_id"] = run_id
        linked["events"] = list(mission.get("events") or []) + [{
            "event_id": "evt_" + uuid.uuid4().hex,
            "type": "mission.orchestrator_run_linked",
            "timestamp": _now(),
            "step_id": None,
            "correlation_id": mission["correlation_id"],
            "evidence_refs": [f"orchestration:{run_id}"],
        }]
        return linked

    def _owned_mission(self, identity: ServiceIdentity, mission_id: str) -> dict[str, Any]:
        mission = self.mission_store.get_mission(mission_id)
        if mission is None or any(mission.get(field) != getattr(identity, field)
                                  for field in ("client_id", "owner_id", "tenant_id")):
            raise ServiceError(404, "mission_not_found", "Mission not found in this service-client scope")
        return mission

    @staticmethod
    def _public_mission(mission: dict[str, Any]) -> dict[str, Any]:
        steps = []
        for step in mission.get("steps", []):
            item = {
                "step_id": step.get("step_id"),
                "requested_agent": step.get("requested_agent"),
                "status": step.get("status", "planned"),
                "result_hash": None,
                "evidence_refs": [],
                "error_code": None,
            }
            steps.append(item)
        return {
            "contract_version": CONTRACT_VERSION,
            "mission_id": mission["mission_id"],
            "status": mission["status"],
            "source": mission["source"],
            "task_revision": mission["task_revision"],
            "policy_version": mission["policy_version"],
            "steps": steps,
            "created_at": mission["created_at"],
            "updated_at": mission["updated_at"],
        }

    def _list_missions(self, identity: ServiceIdentity, query: dict[str, str]) -> dict[str, Any]:
        status = query.get("status")
        if status is not None and status not in MISSION_STATES:
            raise self._invalid("status", "is not a supported lifecycle state")
        raw_limit = query.get("limit")
        try:
            limit = 25 if raw_limit in (None, "") else int(raw_limit)
        except (TypeError, ValueError) as exc:
            raise self._invalid("limit", "must be an integer") from exc
        if isinstance(limit, bool) or limit < 1 or limit > 100:
            raise self._invalid("limit", "must be between 1 and 100")
        cursor = query.get("cursor")
        offset = 0
        if cursor:
            if len(cursor) > 512:
                raise self._invalid("cursor", "must be at most 512 characters")
            try:
                decoded = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode("ascii")
                offset = int(decoded)
            except (ValueError, UnicodeDecodeError) as exc:
                raise self._invalid("cursor", "is not valid") from exc
            if offset < 0:
                raise self._invalid("cursor", "is not valid")
        owned = [
            mission for mission in self.mission_store.list_missions()
            if mission.get("client_id") == identity.client_id
            and mission.get("owner_id") == identity.owner_id
            and mission.get("tenant_id") == identity.tenant_id
        ]
        if status is not None:
            owned = [mission for mission in owned if mission.get("status") == status]
        owned.sort(key=lambda item: (item.get("created_at", ""), item.get("mission_id", "")), reverse=True)
        selected = owned[offset:offset + limit]
        next_cursor = None
        if offset + limit < len(owned):
            token = base64.urlsafe_b64encode(str(offset + limit).encode("ascii")).decode("ascii").rstrip("=")
            next_cursor = token
        return {
            "contract_version": CONTRACT_VERSION,
            "items": [self._public_mission(mission) for mission in selected],
            "limit": limit,
            "next_cursor": next_cursor,
        }

    @staticmethod
    def _timeline(identity: ServiceIdentity, mission: dict[str, Any], query: dict[str, str]) -> dict[str, Any]:
        cursor = query.get("cursor")
        offset = 0
        if cursor:
            if len(cursor) > 512:
                raise ServiceClientRouter._invalid("cursor", "must be at most 512 characters")
            try:
                decoded = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode("ascii")
                offset = int(decoded)
            except (ValueError, UnicodeDecodeError) as exc:
                raise ServiceClientRouter._invalid("cursor", "is not valid") from exc
        events = mission.get("events", [])
        if not isinstance(events, list):
            events = []
        events = sorted(events, key=lambda item: (item.get("timestamp", ""), item.get("event_id", "")))[:1000]
        selected = events[offset:offset + 100]
        next_cursor = None
        if offset + 100 < len(events):
            next_cursor = base64.urlsafe_b64encode(str(offset + 100).encode("ascii")).decode("ascii").rstrip("=")
        return {
            "contract_version": CONTRACT_VERSION,
            "mission_id": mission["mission_id"],
            "events": selected,
            "next_cursor": next_cursor,
        }

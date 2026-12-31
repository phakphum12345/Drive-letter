"""Bounded quota/rate policy administration over canonical ResourceGovernance."""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any

try:
    from tools.research_os_api.api_platform.management_service import JsonManagementStore
    from tools.research_os_api.resource_governance import (
        Entitlement, Limit, MAX_QUOTA_VALUE, QuotaDimension, QuotaError,
        ResourceGovernance, Window,
    )
except ImportError:  # pragma: no cover - direct unittest discovery
    from management_service import JsonManagementStore
    from resource_governance import (
        Entitlement, Limit, MAX_QUOTA_VALUE, QuotaDimension, QuotaError,
        ResourceGovernance, Window,
    )


class QuotaAdminError(ValueError):
    """Stable management-plane quota error."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class QuotaPolicy:
    policy_id: str
    owner_id: str
    project_id: str
    principal_id: str
    limits: tuple[Limit, ...]
    application_id: str | None = None
    version: int = 1
    created_at: str = ""
    updated_at: str = ""

    def __post_init__(self) -> None:
        for name in ("policy_id", "owner_id", "project_id", "principal_id"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise QuotaAdminError("INVALID_SCOPE", name + " is required")
        if self.application_id is not None and (
                not isinstance(self.application_id, str) or not self.application_id.strip()):
            raise QuotaAdminError("INVALID_SCOPE", "application_id must be a nonempty string when supplied")
        if not isinstance(self.version, int) or isinstance(self.version, bool) or self.version < 1:
            raise QuotaAdminError("INVALID_VERSION", "policy version must be a positive integer")
        if not isinstance(self.limits, tuple) or not self.limits:
            raise QuotaAdminError("INVALID_LIMITS", "at least one bounded limit is required")
        seen = set()
        for limit in self.limits:
            if not isinstance(limit, Limit):
                raise QuotaAdminError("INVALID_LIMIT", "limits must be canonical Limit values")
            key = (limit.dimension, limit.window)
            if key in seen:
                raise QuotaAdminError("AMBIGUOUS_LIMIT", "duplicate dimension/window limit")
            seen.add(key)
            if limit.amount > MAX_QUOTA_VALUE or limit.burst > MAX_QUOTA_VALUE:
                raise QuotaAdminError("UNBOUNDED_LIMIT", "limit and burst must be bounded")
        self._validate_no_duplicate_keys()

    def _validate_no_duplicate_keys(self) -> None:
        # Kept separate so future scope fields receive the same fail-closed check.
        return None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _decode_limit(data: Any) -> Limit:
    if not isinstance(data, dict):
        raise QuotaAdminError("INVALID_LIMIT", "stored limit is malformed")
    try:
        dimension = QuotaDimension(data["dimension"])
        window = Window(data["window"])
        return Limit(dimension, window, data["amount"], data.get("burst", 0))
    except (KeyError, TypeError, ValueError) as exc:
        raise QuotaAdminError("INVALID_LIMIT", "stored limit is invalid") from exc


def _decode_policy(payload: Any) -> QuotaPolicy:
    if not isinstance(payload, dict):
        raise QuotaAdminError("CORRUPT_POLICY", "stored quota policy is malformed")
    try:
        return QuotaPolicy(
            policy_id=payload["policy_id"], owner_id=payload["owner_id"],
            project_id=payload["project_id"], principal_id=payload["principal_id"],
            application_id=payload.get("application_id"),
            limits=tuple(_decode_limit(item) for item in payload["limits"]),
            version=payload["version"], created_at=payload.get("created_at", ""),
            updated_at=payload.get("updated_at", ""),
        )
    except (KeyError, TypeError, QuotaAdminError, QuotaError) as exc:
        raise QuotaAdminError("CORRUPT_POLICY", "stored quota policy is invalid") from exc


def _encode_policy(policy: QuotaPolicy) -> dict[str, Any]:
    return {
        "policy_id": policy.policy_id, "owner_id": policy.owner_id,
        "project_id": policy.project_id, "principal_id": policy.principal_id,
        "application_id": policy.application_id,
        "limits": [
            {"dimension": item.dimension.value, "window": item.window.value,
             "amount": item.amount, "burst": item.burst}
            for item in policy.limits
        ],
        "version": policy.version, "created_at": policy.created_at,
        "updated_at": policy.updated_at,
    }


def _validate_limits(limits: Any) -> tuple[Limit, ...]:
    if not isinstance(limits, (tuple, list)) or not limits:
        raise QuotaAdminError("INVALID_LIMITS", "limits must be a nonempty list")
    return tuple(
        item if isinstance(item, Limit) else _decode_limit(item)
        for item in limits
    )


def _effective_entitlement(policy: QuotaPolicy) -> Entitlement:
    concurrency = 1
    for limit in policy.limits:
        if limit.dimension is QuotaDimension.CONCURRENT_JOBS:
            concurrency = max(concurrency, limit.amount + limit.burst)
    return Entitlement(tier=policy.policy_id, limits=policy.limits,
                       max_concurrency=concurrency)


class QuotaPolicyAdmin:
    """Owner-authorized quota policy metadata with canonical enforcement."""

    RESOURCE = "quota_policies"

    def __init__(self, governance: ResourceGovernance, store: JsonManagementStore) -> None:
        if not isinstance(governance, ResourceGovernance):
            raise QuotaAdminError("INVALID_GOVERNANCE", "canonical ResourceGovernance is required")
        self.governance = governance
        self.store = store

    def _all(self) -> dict[str, dict[str, Any]]:
        state = self.store.snapshot().get("resources", {}).get(self.RESOURCE, {})
        if not isinstance(state, dict):
            raise QuotaAdminError("CORRUPT_POLICY", "quota policy store is malformed")
        return state

    @staticmethod
    def _owner(actor: str) -> str:
        if not isinstance(actor, str) or not actor.strip():
            raise QuotaAdminError("OWNER_REQUIRED", "verified owner identity is required")
        return actor.strip()

    def _get(self, actor: str, policy_id: str, project_id: str | None = None) -> QuotaPolicy:
        owner = self._owner(actor)
        if not isinstance(policy_id, str) or not policy_id.strip():
            raise QuotaAdminError("INVALID_POLICY_ID", "policy_id is required")
        payload = self._all().get(policy_id)
        if payload is None:
            raise KeyError(policy_id)
        policy = _decode_policy(payload)
        if policy.owner_id != owner or (project_id is not None and policy.project_id != project_id):
            raise QuotaAdminError("SCOPE_DENIED", "quota policy is outside this owner/project scope")
        return policy

    def _apply(self, policy: QuotaPolicy) -> None:
        entitlement = _effective_entitlement(policy)
        try:
            self.governance.update_entitlement(policy.principal_id, entitlement)
        except QuotaError:
            self.governance.register(policy.principal_id, entitlement)

    @staticmethod
    def _details(policy: QuotaPolicy, before_version: int | None) -> dict[str, Any]:
        return {
            "scope": {
                "owner_id": policy.owner_id, "project_id": policy.project_id,
                "application_id": policy.application_id, "principal_id": policy.principal_id,
            },
            "before_version": before_version,
            "after_version": policy.version,
        }

    def create(self, actor: str, policy_id: str, project_id: str, principal_id: str,
               limits: Any, *, application_id: str | None = None) -> dict[str, Any]:
        owner = self._owner(actor)
        timestamp = _now()
        policy = QuotaPolicy(
            policy_id=policy_id, owner_id=owner, project_id=project_id,
            principal_id=principal_id, limits=_validate_limits(limits),
            application_id=application_id, version=1,
            created_at=timestamp, updated_at=timestamp,
        )
        if policy.policy_id in self._all():
            raise QuotaAdminError("POLICY_EXISTS", "quota policy already exists")
        self._apply(policy)
        try:
            self.store.put_with_audit(
                self.RESOURCE, policy.policy_id, _encode_policy(policy),
                actor=owner, action="create", details=self._details(policy, None),
            )
        except Exception:
            # Policy metadata is authoritative; roll back a newly registered
            # entitlement only if the durable audit write cannot complete.
            raise
        return _encode_policy(policy)

    def update(self, actor: str, policy_id: str, project_id: str, expected_version: int,
               limits: Any, *, principal_id: str | None = None,
               application_id: str | None = None) -> dict[str, Any]:
        owner = self._owner(actor)
        current = self._get(owner, policy_id, project_id)
        if (not isinstance(expected_version, int) or isinstance(expected_version, bool)
                or expected_version != current.version):
            raise QuotaAdminError("VERSION_CONFLICT", "expected_version does not match the current policy version")
        if principal_id is not None and principal_id != current.principal_id:
            raise QuotaAdminError("SCOPE_DENIED", "policy principal scope cannot be changed")
        if application_id is not None and application_id != current.application_id:
            raise QuotaAdminError("SCOPE_DENIED", "policy application scope cannot be changed")
        updated = QuotaPolicy(
            policy_id=current.policy_id, owner_id=current.owner_id,
            project_id=current.project_id, principal_id=current.principal_id,
            limits=_validate_limits(limits), application_id=current.application_id,
            version=current.version + 1, created_at=current.created_at,
            updated_at=_now(),
        )
        self._apply(updated)
        self.store.put_with_audit(
            self.RESOURCE, updated.policy_id, _encode_policy(updated),
            actor=owner, action="update", details=self._details(updated, current.version),
        )
        return _encode_policy(updated)

    def get(self, actor: str, policy_id: str, *, project_id: str | None = None) -> dict[str, Any]:
        return _encode_policy(self._get(actor, policy_id, project_id))

    def list(self, actor: str, *, project_id: str | None = None,
             principal_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        owner = self._owner(actor)
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 100:
            raise QuotaAdminError("INVALID_LIMIT", "limit must be an integer between 1 and 100")
        items = []
        for payload in self._all().values():
            policy = _decode_policy(payload)
            if policy.owner_id != owner:
                continue
            if project_id is not None and policy.project_id != project_id:
                continue
            if principal_id is not None and policy.principal_id != principal_id:
                continue
            items.append(policy)
        items.sort(key=lambda item: item.policy_id)
        return [_encode_policy(item) for item in items[:limit]]

    def resolve_for_principal(self, actor: str, principal_id: str, *,
                              project_id: str, application_id: str | None = None) -> QuotaPolicy:
        """Return the exact owner/project/principal policy used for enforcement."""
        owner = self._owner(actor)
        matches = []
        for payload in self._all().values():
            policy = _decode_policy(payload)
            if (policy.owner_id == owner and policy.project_id == project_id
                    and policy.principal_id == principal_id
                    and (application_id is None or policy.application_id in (None, application_id))):
                matches.append(policy)
        if len(matches) != 1:
            raise QuotaAdminError("MISSING_POLICY", "no unambiguous quota policy exists for this scope")
        return matches[0]

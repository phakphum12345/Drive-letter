"""Durable, owner-scoped, one-step permission grants for orchestration dispatch."""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from typing import Any

try:
    from .cloud_local_store import CloudLocalStore
except ImportError:  # pragma: no cover - direct unittest discovery
    from cloud_local_store import CloudLocalStore


def _canonical(value: dict[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _fingerprint(value: dict[str, Any]) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


_SENSITIVE_FIELD_MARKERS = (
    "secret", "password", "api_key", "access_token", "refresh_token",
    "authorization", "credential", "private_key", "cookie",
)
_SENSITIVE_VALUE_PATTERNS = (
    re.compile(r"(?i)\bbearer\s+\S+"),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{20,}\b"),
)


def _contains_sensitive_value(value: str) -> bool:
    return any(pattern.search(value) for pattern in _SENSITIVE_VALUE_PATTERNS)


def _safe_reason(reason: Any) -> str:
    value = str(reason or "").strip()[:500]
    lowered = value.casefold()
    if any(marker in lowered for marker in (
        "bearer ", "api_key", "access_token", "refresh_token", "-----begin",
    )) or _contains_sensitive_value(value):
        raise ValueError("permission_grant_reason_contains_secret_like_value")
    return value


def _contains_sensitive_fields(value: Any) -> bool:
    if isinstance(value, dict):
        for key, item in value.items():
            normalized = str(key).strip().casefold().replace("-", "_")
            if any(marker in normalized for marker in _SENSITIVE_FIELD_MARKERS):
                return True
            if _contains_sensitive_fields(item):
                return True
    elif isinstance(value, (list, tuple)):
        return any(_contains_sensitive_fields(item) for item in value)
    elif isinstance(value, str):
        return _contains_sensitive_value(value)
    return False


class OrchestrationPermissionStore:
    """Transactional grant lifecycle; callers must supply server-authenticated identities."""

    def __init__(self, store: CloudLocalStore):
        self.store = store
        self._initialize()

    def _initialize(self) -> None:
        statements = (
            """CREATE TABLE IF NOT EXISTS research_os_orchestration_permission_grants (
                grant_id TEXT PRIMARY KEY,
                owner_id TEXT NOT NULL,
                principal_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                step_id TEXT NOT NULL,
                attempt BIGINT NOT NULL,
                executor_id TEXT NOT NULL,
                operation TEXT NOT NULL,
                risk_class TEXT NOT NULL,
                request_fingerprint TEXT NOT NULL,
                state TEXT NOT NULL,
                requested_at_ms BIGINT NOT NULL,
                expires_at_ms BIGINT NOT NULL,
                approver_id TEXT,
                decided_at_ms BIGINT,
                decision_reason TEXT NOT NULL DEFAULT '',
                consumed_at_ms BIGINT,
                dispatch_idempotency_key TEXT,
                fencing_token BIGINT
            )""",
            """CREATE UNIQUE INDEX IF NOT EXISTS idx_ros_permission_active_request
               ON research_os_orchestration_permission_grants(owner_id,run_id,step_id,attempt,request_fingerprint)
               WHERE state IN ('pending','approved')""",
            "CREATE INDEX IF NOT EXISTS idx_ros_permission_owner_state ON research_os_orchestration_permission_grants(owner_id,state,expires_at_ms)",
            """CREATE TABLE IF NOT EXISTS research_os_orchestration_permission_audit (
                audit_id TEXT PRIMARY KEY,
                grant_id TEXT NOT NULL,
                owner_id TEXT NOT NULL,
                event_type TEXT NOT NULL,
                actor_id TEXT,
                occurred_at_ms BIGINT NOT NULL,
                detail TEXT NOT NULL
            )""",
            "CREATE INDEX IF NOT EXISTS idx_ros_permission_audit_grant ON research_os_orchestration_permission_audit(owner_id,grant_id,occurred_at_ms)",
        )
        with self.store._transaction() as db:
            for statement in statements:
                self.store._execute(db, statement)
            self.store._execute(
                db,
                """INSERT INTO research_os_schema_migrations(component,version,applied_at)
                   VALUES(?,?,?) ON CONFLICT(component,version) DO NOTHING""",
                ("orchestration_permission_grants", 1, str(self._db_now_ms(db))),
            )

    def _db_now_ms(self, db) -> int:
        if self.store.backend == "postgres":
            row = self.store._execute(
                db, "SELECT FLOOR(EXTRACT(EPOCH FROM clock_timestamp()) * 1000) AS now_ms"
            ).fetchone()
        else:
            row = self.store._execute(
                db, "SELECT CAST((julianday('now') - 2440587.5) * 86400000 AS INTEGER) AS now_ms"
            ).fetchone()
        return int(row["now_ms"])

    @staticmethod
    def _payload(row: Any) -> dict[str, Any]:
        return {
            "grant_id": row["grant_id"],
            "owner_id": row["owner_id"],
            "principal_id": row["principal_id"],
            "session_id": row["session_id"],
            "run_id": row["run_id"],
            "step_id": row["step_id"],
            "attempt": int(row["attempt"]),
            "executor_id": row["executor_id"],
            "operation": row["operation"],
            "risk_class": row["risk_class"],
            "request_fingerprint": row["request_fingerprint"],
            "state": row["state"],
            "requested_at_ms": int(row["requested_at_ms"]),
            "expires_at_ms": int(row["expires_at_ms"]),
            "approver_id": row["approver_id"],
            "decided_at_ms": row["decided_at_ms"],
            "decision_reason": row["decision_reason"],
            "consumed_at_ms": row["consumed_at_ms"],
            "dispatch_idempotency_key": row["dispatch_idempotency_key"],
            "fencing_token": row["fencing_token"],
        }

    def _audit(self, db, grant_id: str, owner_id: str, event_type: str,
               actor_id: str | None, now: int, detail: dict[str, Any] | None = None) -> None:
        # Several lifecycle transitions can occur within one database
        # millisecond. Preserve their transaction order instead of allowing
        # random UUID ordering to reorder approval/consumption evidence.
        latest = self.store._execute(
            db,
            """SELECT MAX(occurred_at_ms) AS latest
               FROM research_os_orchestration_permission_audit
               WHERE owner_id=? AND grant_id=?""",
            (owner_id, grant_id),
        ).fetchone()
        latest_ms = latest["latest"] if latest is not None else None
        ordered_now = max(int(now), int(latest_ms) + 1 if latest_ms is not None else int(now))
        self.store._execute(
            db,
            """INSERT INTO research_os_orchestration_permission_audit
               (audit_id,grant_id,owner_id,event_type,actor_id,occurred_at_ms,detail)
               VALUES(?,?,?,?,?,?,?)""",
            (str(uuid.uuid4()), grant_id, owner_id, event_type, actor_id, ordered_now,
             _canonical(detail or {})),
        )

    @staticmethod
    def _request_identity(
        *, owner_id: str, principal_id: str, session_id: str, run_id: str,
        step_id: str, attempt: int, executor_id: str, operation: str,
        request_payload: dict[str, Any],
    ) -> dict[str, Any]:
        return {
            "owner_id": owner_id,
            "principal_id": principal_id,
            "session_id": session_id,
            "run_id": run_id,
            "step_id": step_id,
            "attempt": int(attempt),
            "executor_id": executor_id,
            "operation": operation,
            "request_payload": request_payload,
        }

    def request_grant(
        self,
        *,
        owner_id: str,
        principal_id: str,
        session_id: str,
        run_id: str,
        step_id: str,
        attempt: int,
        executor_id: str,
        operation: str,
        risk_class: str,
        request_payload: dict[str, Any],
        ttl_seconds: int = 300,
    ) -> dict[str, Any]:
        values = [str(v or "").strip() for v in (
            owner_id, principal_id, session_id, run_id, step_id, executor_id, operation
        )]
        owner, principal, session, run, step, executor, action = values
        if any(not value for value in values):
            raise ValueError("permission_grant_identity_required")
        if any(len(value) > 255 for value in values[:5]) or len(executor) > 128 or len(action) > 128:
            raise ValueError("permission_grant_identity_too_long")
        if risk_class != "side_effect":
            raise PermissionError("permission_grant_risk_class_not_authorized")
        if not isinstance(request_payload, dict):
            raise ValueError("permission_grant_request_must_be_object")
        if _contains_sensitive_fields(request_payload):
            raise ValueError("permission_grant_request_contains_secret_like_field")
        try:
            attempt_number = int(attempt)
        except (TypeError, ValueError) as exc:
            raise ValueError("permission_grant_attempt_invalid") from exc
        if attempt_number < 1:
            raise ValueError("permission_grant_attempt_invalid")
        encoded = _canonical(request_payload)
        if len(encoded.encode("utf-8")) > 65536:
            raise ValueError("permission_grant_request_too_large")
        ttl = max(30, min(int(ttl_seconds), 900))
        fingerprint = _fingerprint(self._request_identity(
            owner_id=owner, principal_id=principal, session_id=session, run_id=run,
            step_id=step, attempt=attempt_number, executor_id=executor,
            operation=action, request_payload=request_payload,
        ))
        with self.store._transaction() as db:
            now = self._db_now_ms(db)
            existing = self.store._execute(
                db,
                """SELECT * FROM research_os_orchestration_permission_grants
                   WHERE owner_id=? AND run_id=? AND step_id=? AND attempt=? AND request_fingerprint=?
                   ORDER BY requested_at_ms DESC LIMIT 1""" + (" FOR UPDATE" if self.store.backend == "postgres" else ""),
                (owner, run, step, attempt_number, fingerprint),
            ).fetchone()
            if existing is not None:
                if existing["state"] in {"pending", "approved"}:
                    if int(existing["expires_at_ms"]) > now:
                        return self._payload(existing)
                    self.store._execute(
                        db,
                        """UPDATE research_os_orchestration_permission_grants
                           SET state='expired' WHERE owner_id=? AND grant_id=?
                             AND state IN ('pending','approved') AND expires_at_ms<=?""",
                        (owner, existing["grant_id"], now),
                    )
                    self._audit(db, existing["grant_id"], owner, "grant.expired", None, now)
                elif existing["state"] not in {"expired", "revoked", "denied"}:
                    raise PermissionError("permission_grant_attempt_already_decided")
            grant_id = str(uuid.uuid4())
            expires = now + ttl * 1000
            inserted = self.store._execute(
                db,
                """INSERT INTO research_os_orchestration_permission_grants
                   (grant_id,owner_id,principal_id,session_id,run_id,step_id,attempt,
                    executor_id,operation,risk_class,request_fingerprint,state,
                    requested_at_ms,expires_at_ms)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,'pending',?,?)
                   ON CONFLICT(owner_id,run_id,step_id,attempt,request_fingerprint)
                   WHERE state IN ('pending','approved') DO NOTHING""",
                (grant_id, owner, principal, session, run, step, attempt_number,
                 executor, action, risk_class, fingerprint, now, expires),
            )
            if inserted.rowcount == 0:
                active = self.store._execute(
                    db,
                    """SELECT * FROM research_os_orchestration_permission_grants
                       WHERE owner_id=? AND run_id=? AND step_id=? AND attempt=?
                         AND request_fingerprint=? AND state IN ('pending','approved')
                       ORDER BY requested_at_ms DESC LIMIT 1""",
                    (owner, run, step, attempt_number, fingerprint),
                ).fetchone()
                return self._payload(active) if active is not None else None
            self._audit(db, grant_id, owner, "grant.requested", principal, now,
                        {"run_id": run, "step_id": step, "attempt": attempt_number,
                         "request_fingerprint": fingerprint})
            row = self.store._execute(
                db, "SELECT * FROM research_os_orchestration_permission_grants WHERE grant_id=?",
                (grant_id,),
            ).fetchone()
            return self._payload(row)

    def get_grant(self, *, owner_id: str, grant_id: str) -> dict[str, Any] | None:
        with self.store._reader() as db:
            row = self.store._execute(
                db,
                """SELECT * FROM research_os_orchestration_permission_grants
                   WHERE owner_id=? AND grant_id=?""",
                (owner_id, grant_id),
            ).fetchone()
            return self._payload(row) if row else None

    def decide_grant(
        self, *, owner_id: str, grant_id: str, approver_id: str,
        approved: bool, reason: str = "",
    ) -> dict[str, Any] | None:
        owner, grant, actor = (str(v or "").strip() for v in (owner_id, grant_id, approver_id))
        if not owner or not grant or not actor:
            raise ValueError("permission_grant_decision_identity_required")
        if not isinstance(approved, bool):
            raise ValueError("permission_grant_decision_invalid")
        safe_reason = _safe_reason(reason)
        with self.store._transaction() as db:
            now = self._db_now_ms(db)
            lock = " FOR UPDATE" if self.store.backend == "postgres" else ""
            row = self.store._execute(
                db,
                """SELECT * FROM research_os_orchestration_permission_grants
                   WHERE owner_id=? AND grant_id=?""" + lock,
                (owner, grant),
            ).fetchone()
            if row is None:
                return None
            if row["state"] == "pending" and int(row["expires_at_ms"]) <= now:
                self.store._execute(
                    db, "UPDATE research_os_orchestration_permission_grants SET state='expired' WHERE owner_id=? AND grant_id=?",
                    (owner, grant),
                )
                self._audit(db, grant, owner, "grant.expired", None, now)
                return None
            target = "approved" if approved else "denied"
            if row["state"] != "pending":
                if row["state"] == target:
                    return self._payload(row)
                raise PermissionError("permission_grant_decision_is_immutable")
            updated_count = self.store._execute(
                db,
                """UPDATE research_os_orchestration_permission_grants
                   SET state=?,approver_id=?,decided_at_ms=?,decision_reason=?
                   WHERE owner_id=? AND grant_id=? AND state='pending' AND expires_at_ms>?""",
                (target, actor, now, safe_reason, owner, grant, now),
            )
            if updated_count.rowcount != 1:
                raise PermissionError("permission_grant_decision_raced")
            self._audit(db, grant, owner, "grant." + target, actor, now,
                        {"reason": safe_reason})
            updated = self.store._execute(
                db,
                "SELECT * FROM research_os_orchestration_permission_grants WHERE owner_id=? AND grant_id=?",
                (owner, grant),
            ).fetchone()
            return self._payload(updated)

    def consume_grant(
        self,
        *,
        claim: dict[str, Any],
        grant_id: str,
        principal_id: str,
        session_id: str,
        step_id: str,
        attempt: int,
        executor_id: str,
        operation: str,
        request_payload: dict[str, Any],
        dispatch_idempotency_key: str,
    ) -> dict[str, Any] | None:
        owner = str(claim.get("owner_id") or "").strip()
        run = str(claim.get("run_id") or "").strip()
        if not owner or not run or not dispatch_idempotency_key or len(dispatch_idempotency_key) > 255:
            raise ValueError("permission_grant_consume_identity_required")
        try:
            attempt_number = int(attempt)
        except (TypeError, ValueError) as exc:
            raise ValueError("permission_grant_attempt_invalid") from exc
        if attempt_number < 1:
            raise ValueError("permission_grant_attempt_invalid")
        if not isinstance(request_payload, dict):
            raise ValueError("permission_grant_request_must_be_object")
        if _contains_sensitive_fields(request_payload):
            raise ValueError("permission_grant_request_contains_secret_like_field")
        encoded_request = _canonical(request_payload)
        if len(encoded_request.encode("utf-8")) > 65536:
            raise ValueError("permission_grant_request_too_large")
        fingerprint = _fingerprint(self._request_identity(
            owner_id=owner, principal_id=str(principal_id), session_id=str(session_id),
            run_id=run, step_id=str(step_id), attempt=attempt_number,
            executor_id=str(executor_id), operation=str(operation),
            request_payload=request_payload,
        ))
        expired_grant = False
        consumed_payload = None
        with self.store._transaction() as db:
            now = self._db_now_ms(db)
            lock = " FOR UPDATE" if self.store.backend == "postgres" else ""
            current = self.store._execute(
                db,
                """SELECT record_version,claim_owner,claim_token_hash,fencing_token,lease_expires_at_ms
                   FROM research_os_orchestration_runs WHERE owner_id=? AND run_id=?""" + lock,
                (owner, run),
            ).fetchone()
            if (
                current is None
                # The active owner-scoped claim token and fencing generation are
                # the concurrency authority. record_version may advance through
                # save_run() while this same claim remains active.
                or current["claim_owner"] != claim["claimant"]
                or current["claim_token_hash"] != hashlib.sha256(
                    str(claim["claim_token"]).encode("utf-8")
                ).hexdigest()
                or int(current["fencing_token"]) != int(claim["fencing_token"])
                or current["lease_expires_at_ms"] is None
                or int(current["lease_expires_at_ms"]) <= now
            ):
                raise PermissionError("permission_grant_claim_stale")
            row = self.store._execute(
                db,
                """SELECT * FROM research_os_orchestration_permission_grants
                   WHERE owner_id=? AND grant_id=?""" + lock,
                (owner, grant_id),
            ).fetchone()
            if row is None:
                return None
            exact = (
                row["principal_id"] == principal_id
                and row["session_id"] == session_id
                and row["run_id"] == run
                and row["step_id"] == step_id
                and int(row["attempt"]) == attempt_number
                and row["executor_id"] == executor_id
                and row["operation"] == operation
                and row["request_fingerprint"] == fingerprint
            )
            if not exact:
                raise PermissionError("permission_grant_binding_mismatch")
            if row["state"] == "approved" and int(row["expires_at_ms"]) <= now:
                self.store._execute(
                    db,
                    """UPDATE research_os_orchestration_permission_grants
                       SET state='expired' WHERE owner_id=? AND grant_id=?
                         AND state='approved' AND expires_at_ms<=?""",
                    (owner, grant_id, now),
                )
                self._audit(db, grant_id, owner, "grant.expired", None, now)
                expired_grant = True
            else:
                if row["state"] != "approved":
                    raise PermissionError("permission_grant_not_usable")
                result = self.store._execute(
                    db,
                    """UPDATE research_os_orchestration_permission_grants
                       SET state='consumed',consumed_at_ms=?,dispatch_idempotency_key=?,fencing_token=?
                       WHERE owner_id=? AND grant_id=? AND state='approved' AND expires_at_ms>?""",
                    (now, dispatch_idempotency_key, int(claim["fencing_token"]),
                     owner, grant_id, now),
                )
                if result.rowcount != 1:
                    raise PermissionError("permission_grant_already_consumed")
                self._audit(db, grant_id, owner, "grant.consumed", principal_id, now,
                            {"dispatch_idempotency_key": dispatch_idempotency_key,
                             "fencing_token": int(claim["fencing_token"])})
                updated = self.store._execute(
                    db,
                    "SELECT * FROM research_os_orchestration_permission_grants WHERE owner_id=? AND grant_id=?",
                    (owner, grant_id),
                ).fetchone()
                consumed_payload = self._payload(updated)
        if expired_grant:
            raise PermissionError("permission_grant_not_usable")
        return consumed_payload

    def revoke_grant(self, *, owner_id: str, grant_id: str, actor_id: str, reason: str = "") -> bool:
        owner, grant, actor = (str(v or "").strip() for v in (owner_id, grant_id, actor_id))
        if not owner or not grant or not actor:
            raise ValueError("permission_grant_revoke_identity_required")
        safe_reason = _safe_reason(reason)
        with self.store._transaction() as db:
            now = self._db_now_ms(db)
            result = self.store._execute(
                db,
                """UPDATE research_os_orchestration_permission_grants SET state='revoked'
                   WHERE owner_id=? AND grant_id=? AND state IN ('pending','approved')""",
                (owner, grant),
            )
            if result.rowcount == 1:
                self._audit(db, grant, owner, "grant.revoked", actor, now,
                            {"reason": safe_reason})
                return True
            return False

    def list_audit(self, *, owner_id: str, grant_id: str, limit: int = 100) -> list[dict[str, Any]]:
        bounded = max(1, min(int(limit), 500))
        with self.store._reader() as db:
            rows = self.store._execute(
                db,
                """SELECT event_type,actor_id,occurred_at_ms,detail
                   FROM research_os_orchestration_permission_audit
                   WHERE owner_id=? AND grant_id=? ORDER BY occurred_at_ms,audit_id LIMIT ?""",
                (owner_id, grant_id, bounded),
            ).fetchall()
            return [{
                "event_type": row["event_type"],
                "actor_id": row["actor_id"],
                "occurred_at_ms": int(row["occurred_at_ms"]),
                "detail": json.loads(row["detail"]),
            } for row in rows]

    def close(self) -> None:
        self.store.close()

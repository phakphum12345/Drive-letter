"""Transactional, owner-scoped orchestration records and fenced lifecycle claims.

This layer deliberately reuses CloudLocalStore's SQLite/PostgreSQL connection,
transaction, migration, and cloud fail-closed policy. AgentOrchestrator can use
it through an explicit database backend; the legacy JSON store remains separate
and is never silently imported or dual-written.
"""
from __future__ import annotations

import hashlib
import json
import secrets
import re
import uuid
from typing import Any

try:
    from .cloud_local_store import CloudLocalStore
except ImportError:  # pragma: no cover - direct unittest discovery
    from cloud_local_store import CloudLocalStore


_UNSAFE_AFTER_EXPIRED_CLAIM = {
    "running", "queued", "blocked", "interrupted", "awaiting_confirmation"
}
_TERMINAL_RUN_STATES = {"completed", "failed", "cancelled"}


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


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
        return any(pattern.search(value) for pattern in _SENSITIVE_VALUE_PATTERNS)
    return False


class DurableOrchestrationStore:
    """Canonical DB state with atomic claims, lease renewal and fencing."""

    def __init__(self, store: CloudLocalStore):
        self.store = store
        self._initialize()

    def _initialize(self) -> None:
        ddl = (
            """CREATE TABLE IF NOT EXISTS research_os_orchestration_runs (
                owner_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                payload TEXT NOT NULL,
                record_version BIGINT NOT NULL,
                fencing_token BIGINT NOT NULL DEFAULT 0,
                claim_owner TEXT,
                claim_token_hash TEXT,
                lease_expires_at_ms BIGINT,
                created_at_ms BIGINT NOT NULL,
                updated_at_ms BIGINT NOT NULL,
                PRIMARY KEY(owner_id, run_id)
            )""",
            "CREATE INDEX IF NOT EXISTS idx_ros_orchestration_owner_updated ON research_os_orchestration_runs(owner_id,updated_at_ms)",
            """CREATE TABLE IF NOT EXISTS research_os_orchestration_claim_audit (
                audit_id TEXT PRIMARY KEY,
                owner_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                event_type TEXT NOT NULL,
                claimant TEXT,
                fencing_token BIGINT NOT NULL,
                occurred_at_ms BIGINT NOT NULL,
                detail TEXT NOT NULL
            )""",
            "CREATE INDEX IF NOT EXISTS idx_ros_orchestration_claim_audit_run ON research_os_orchestration_claim_audit(owner_id,run_id,occurred_at_ms)",
            """CREATE TABLE IF NOT EXISTS research_os_orchestration_dispatch_intents (
                owner_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                step_id TEXT NOT NULL,
                attempt BIGINT NOT NULL,
                idempotency_key TEXT NOT NULL UNIQUE,
                request_fingerprint TEXT NOT NULL,
                executor_id TEXT NOT NULL,
                operation TEXT NOT NULL,
                request_payload TEXT NOT NULL,
                status TEXT NOT NULL,
                task_id TEXT,
                fencing_token BIGINT NOT NULL,
                result_fingerprint TEXT,
                result_payload TEXT,
                created_at_ms BIGINT NOT NULL,
                updated_at_ms BIGINT NOT NULL,
                PRIMARY KEY(owner_id,run_id,step_id,attempt)
            )""",
            "CREATE INDEX IF NOT EXISTS idx_ros_dispatch_run_status ON research_os_orchestration_dispatch_intents(owner_id,run_id,status)",
            """CREATE TABLE IF NOT EXISTS research_os_orchestration_callback_inbox (
                inbox_id TEXT PRIMARY KEY,
                executor_id TEXT NOT NULL,
                callback_id TEXT NOT NULL,
                owner_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                step_id TEXT NOT NULL,
                attempt BIGINT NOT NULL,
                idempotency_key TEXT NOT NULL,
                request_fingerprint TEXT NOT NULL,
                task_id TEXT,
                status TEXT NOT NULL,
                payload_fingerprint TEXT NOT NULL,
                payload TEXT NOT NULL,
                authentication_status TEXT NOT NULL,
                applicability TEXT NOT NULL,
                received_at_ms BIGINT NOT NULL,
                UNIQUE(executor_id,callback_id)
            )""",
            "CREATE INDEX IF NOT EXISTS idx_ros_callback_run_attempt ON research_os_orchestration_callback_inbox(owner_id,run_id,step_id,attempt,received_at_ms)",
            """CREATE TABLE IF NOT EXISTS research_os_orchestration_callback_conflicts (
                conflict_id TEXT PRIMARY KEY,
                executor_id TEXT NOT NULL,
                callback_id TEXT NOT NULL,
                existing_fingerprint TEXT NOT NULL,
                conflicting_fingerprint TEXT NOT NULL,
                received_at_ms BIGINT NOT NULL,
                detail TEXT NOT NULL
            )""",
        )
        with self.store._transaction() as db:
            for statement in ddl:
                self.store._execute(db, statement)
            self.store._execute(
                db,
                """INSERT INTO research_os_schema_migrations(component,version,applied_at)
                   VALUES(?,?,?) ON CONFLICT(component,version) DO NOTHING""",
                ("durable_orchestration", 1, str(self._db_now_ms(db))),
            )
            self.store._execute(
                db,
                """INSERT INTO research_os_schema_migrations(component,version,applied_at)
                   VALUES(?,?,?) ON CONFLICT(component,version) DO NOTHING""",
                ("durable_orchestration", 2, str(self._db_now_ms(db))),
            )

    def schema_version(self) -> int:
        with self.store._reader() as db:
            row = self.store._execute(
                db,
                "SELECT MAX(version) AS version FROM research_os_schema_migrations WHERE component=?",
                ("durable_orchestration",),
            ).fetchone()
            return int(row["version"] or 0)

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

    def _audit_claim(self, db, owner_id: str, run_id: str, event_type: str,
                     claimant: str | None, fencing_token: int, occurred_at_ms: int,
                     detail: dict[str, Any] | None = None) -> None:
        self.store._execute(
            db,
            """INSERT INTO research_os_orchestration_claim_audit
               (audit_id,owner_id,run_id,event_type,claimant,fencing_token,occurred_at_ms,detail)
               VALUES(?,?,?,?,?,?,?,?)""",
            (str(uuid.uuid4()), owner_id, run_id, event_type, claimant,
             int(fencing_token), int(occurred_at_ms),
             json.dumps(detail or {}, ensure_ascii=False, sort_keys=True, separators=(",", ":"))),
        )

    @staticmethod
    def _decode(row: Any) -> dict[str, Any] | None:
        return json.loads(row["payload"]) if row else None

    def create_run(self, owner_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        owner = str(owner_id or "").strip()
        run_id = str(payload.get("run_id") or "").strip()
        if not owner or not run_id or payload.get("owner_id") != owner:
            raise ValueError("orchestration_owner_scope_invalid")
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        with self.store._transaction() as db:
            now = self._db_now_ms(db)
            self.store._execute(
                db,
                """INSERT INTO research_os_orchestration_runs
                   (owner_id,run_id,payload,record_version,fencing_token,created_at_ms,updated_at_ms)
                   VALUES(?,?,?,1,0,?,?)""",
                (owner, run_id, encoded, now, now),
            )
        return dict(payload)

    def get_run(self, owner_id: str, run_id: str) -> dict[str, Any] | None:
        with self.store._reader() as db:
            row = self.store._execute(
                db,
                "SELECT payload FROM research_os_orchestration_runs WHERE owner_id=? AND run_id=?",
                (owner_id, run_id),
            ).fetchone()
            return self._decode(row)

    def list_runs(self, owner_id: str, limit: int = 200) -> list[dict[str, Any]]:
        bounded = max(1, min(int(limit), 200))
        with self.store._reader() as db:
            rows = self.store._execute(
                db,
                """SELECT payload FROM research_os_orchestration_runs
                   WHERE owner_id=? ORDER BY created_at_ms DESC,run_id LIMIT ?""",
                (owner_id, bounded),
            ).fetchall()
            return [self._decode(row) for row in rows]

    def acquire_claim(
        self, owner_id: str, run_id: str, claimant: str, ttl_seconds: int = 30
    ) -> dict[str, Any] | None:
        owner, claimant = str(owner_id or "").strip(), str(claimant or "").strip()
        ttl = max(5, min(int(ttl_seconds), 300))
        if not owner or not claimant:
            raise ValueError("orchestration_claim_identity_required")
        credential = secrets.token_urlsafe(32)
        with self.store._transaction() as db:
            lock = " FOR UPDATE" if self.store.backend == "postgres" else ""
            row = self.store._execute(
                db,
                """SELECT payload,record_version,fencing_token,claim_owner,
                          claim_token_hash,lease_expires_at_ms
                   FROM research_os_orchestration_runs WHERE owner_id=? AND run_id=?""" + lock,
                (owner, run_id),
            ).fetchone()
            if row is None:
                return None
            now = self._db_now_ms(db)
            expires = row["lease_expires_at_ms"]
            claim_state_present = any(
                value is not None
                for value in (
                    row["claim_owner"],
                    row["claim_token_hash"],
                    expires,
                )
            )
            claim_state_complete = (
                bool(row["claim_owner"])
                and bool(row["claim_token_hash"])
                and expires is not None
            )
            payload = self._decode(row)
            if claim_state_present and not claim_state_complete:
                # Claim metadata is an atomic tuple. A partially persisted or
                # manually corrupted tuple must never be overwritten as if the
                # run had no claim; its execution outcome is not trustworthy.
                previous = payload.get("status")
                payload["status"] = "reconciliation_required"
                for step in payload.get("steps", []):
                    if str(step.get("status") or "") not in {
                        "completed", "failed", "cancelled"
                    }:
                        step["status"] = "reconciliation_required"
                        step["error"] = "claim metadata is incomplete; operator reconciliation required"
                payload.setdefault("events", []).append({
                    "event_id": str(uuid.uuid4()),
                    "event_type": "run.claim_corrupt_reconciliation_required",
                    "timestamp": now / 1000,
                    "run_status": "reconciliation_required",
                    "step_id": None,
                    "detail": {
                        "previous_status": previous,
                        "reason": "claim_metadata_tuple_incomplete",
                    },
                })
                self.store._execute(
                    db,
                    """UPDATE research_os_orchestration_runs
                       SET payload=?,record_version=record_version+1,claim_owner=NULL,
                           claim_token_hash=NULL,lease_expires_at_ms=NULL,updated_at_ms=?
                       WHERE owner_id=? AND run_id=?""",
                    (
                        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
                        now, owner, run_id,
                    ),
                )
                self._audit_claim(
                    db, owner, run_id, "claim.corrupt_reconciliation_required",
                    row["claim_owner"], int(row["fencing_token"]), now,
                    {"action": "reconciliation_required"},
                )
                return None
            active_claim = claim_state_complete
            if active_claim and int(expires) > now:
                return None
            if active_claim:
                # A missing expiry is corrupt claim state; an expired lease is
                # not proof that the old executor stopped.
                if expires is None or payload.get("status") in _UNSAFE_AFTER_EXPIRED_CLAIM or any(
                    str(step.get("status") or "") in _UNSAFE_AFTER_EXPIRED_CLAIM
                    for step in payload.get("steps", [])
                ):
                    previous = payload.get("status")
                    payload["status"] = "reconciliation_required"
                    for step in payload.get("steps", []):
                        if str(step.get("status") or "") in _UNSAFE_AFTER_EXPIRED_CLAIM:
                            step["status"] = "reconciliation_required"
                            step["error"] = "claim expired; executor outcome is ambiguous"
                    payload.setdefault("events", []).append({
                        "event_id": str(uuid.uuid4()),
                        "event_type": "run.claim_expired_reconciliation_required",
                        "timestamp": now / 1000,
                        "run_status": "reconciliation_required",
                        "step_id": None,
                        "detail": {"previous_status": previous, "reason": "expired_claim_does_not_prove_executor_stopped"},
                    })
                    self.store._execute(
                        db,
                        """UPDATE research_os_orchestration_runs
                           SET payload=?,record_version=record_version+1,claim_owner=NULL,
                               claim_token_hash=NULL,lease_expires_at_ms=NULL,updated_at_ms=?
                           WHERE owner_id=? AND run_id=?""",
                        (json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
                         now, owner, run_id),
                    )
                    self._audit_claim(
                        db, owner, run_id, "claim.expired_ambiguous", row["claim_owner"],
                        int(row["fencing_token"]), now,
                        {"action": "reconciliation_required"},
                    )
                    return None
                self._audit_claim(
                    db, owner, run_id, "claim.expired_reclaimed", row["claim_owner"],
                    int(row["fencing_token"]), now,
                    {"action": "new_fencing_generation"},
                )
            fence = int(row["fencing_token"]) + 1
            lease_until = now + ttl * 1000
            self.store._execute(
                db,
                """UPDATE research_os_orchestration_runs
                   SET fencing_token=?,claim_owner=?,claim_token_hash=?,lease_expires_at_ms=?,updated_at_ms=?
                   WHERE owner_id=? AND run_id=?""",
                (fence, claimant, _token_hash(credential), lease_until, now, owner, run_id),
            )
            self._audit_claim(db, owner, run_id, "claim.acquired", claimant, fence, now,
                              {"lease_expires_at_ms": lease_until})
            return {
                "owner_id": owner,
                "run_id": run_id,
                "claimant": claimant,
                "claim_token": credential,
                "fencing_token": fence,
                "record_version": int(row["record_version"]),
                "lease_expires_at_ms": lease_until,
            }

    def renew_claim(self, claim: dict[str, Any], ttl_seconds: int = 30) -> dict[str, Any] | None:
        ttl = max(5, min(int(ttl_seconds), 300))
        with self.store._transaction() as db:
            now = self._db_now_ms(db)
            lease_until = now + ttl * 1000
            result = self.store._execute(
                db,
                """UPDATE research_os_orchestration_runs SET lease_expires_at_ms=?,updated_at_ms=?
                   WHERE owner_id=? AND run_id=? AND claim_owner=? AND claim_token_hash=?
                     AND fencing_token=? AND lease_expires_at_ms>?""",
                (lease_until, now, claim["owner_id"], claim["run_id"], claim["claimant"],
                 _token_hash(claim["claim_token"]), int(claim["fencing_token"]), now),
            )
            if result.rowcount != 1:
                return None
            self._audit_claim(
                db, claim["owner_id"], claim["run_id"], "claim.renewed",
                claim["claimant"], int(claim["fencing_token"]), now,
                {"lease_expires_at_ms": lease_until},
            )
            renewed = dict(claim)
            renewed["lease_expires_at_ms"] = lease_until
            return renewed

    def claim_is_current(self, claim: dict[str, Any]) -> bool:
        """Return whether a claim still owns the active run fencing generation."""
        required = ("owner_id", "run_id", "claimant", "claim_token", "fencing_token")
        if not isinstance(claim, dict) or any(not claim.get(name) for name in required):
            return False
        with self.store._reader() as db:
            row = self.store._execute(
                db,
                """SELECT claim_owner,claim_token_hash,fencing_token,lease_expires_at_ms
                   FROM research_os_orchestration_runs WHERE owner_id=? AND run_id=?""",
                (claim["owner_id"], claim["run_id"]),
            ).fetchone()
            if row is None:
                return False
            now = self._db_now_ms(db)
        return bool(
            row["claim_owner"] == claim["claimant"]
            and row["claim_token_hash"] == _token_hash(str(claim["claim_token"]))
            and int(row["fencing_token"]) == int(claim["fencing_token"])
            and row["lease_expires_at_ms"] is not None
            and int(row["lease_expires_at_ms"]) > now
        )

    def save_run(self, claim: dict[str, Any], payload: dict[str, Any]) -> int | None:
        if payload.get("run_id") != claim.get("run_id") or payload.get("owner_id") != claim.get("owner_id"):
            raise ValueError("orchestration_record_scope_mismatch")
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        with self.store._transaction() as db:
            now = self._db_now_ms(db)
            result = self.store._execute(
                db,
                """UPDATE research_os_orchestration_runs
                   SET payload=?,record_version=record_version+1,updated_at_ms=?
                   WHERE owner_id=? AND run_id=? AND record_version=? AND claim_owner=?
                     AND claim_token_hash=? AND fencing_token=? AND lease_expires_at_ms>?""",
                (encoded, now, claim["owner_id"], claim["run_id"], int(claim["record_version"]),
                 claim["claimant"], _token_hash(claim["claim_token"]),
                 int(claim["fencing_token"]), now),
            )
            if result.rowcount != 1:
                return None
            next_version = int(claim["record_version"]) + 1
            claim["record_version"] = next_version
            return next_version

    def release_claim(self, claim: dict[str, Any]) -> bool:
        with self.store._transaction() as db:
            now = self._db_now_ms(db)
            result = self.store._execute(
                db,
                """UPDATE research_os_orchestration_runs
                   SET claim_owner=NULL,claim_token_hash=NULL,lease_expires_at_ms=NULL,updated_at_ms=?
                   WHERE owner_id=? AND run_id=? AND claim_owner=? AND claim_token_hash=?
                     AND fencing_token=? AND lease_expires_at_ms>?""",
                (now, claim["owner_id"], claim["run_id"], claim["claimant"],
                 _token_hash(claim["claim_token"]), int(claim["fencing_token"]), now),
            )
            if result.rowcount == 1:
                self._audit_claim(
                    db, claim["owner_id"], claim["run_id"], "claim.released",
                    claim["claimant"], int(claim["fencing_token"]), now,
                )
                return True
            return False

    def list_claim_audit(self, owner_id: str, run_id: str, limit: int = 100) -> list[dict[str, Any]]:
        bounded = max(1, min(int(limit), 500))
        with self.store._reader() as db:
            rows = self.store._execute(
                db,
                """SELECT audit_id,event_type,claimant,fencing_token,occurred_at_ms,detail
                   FROM research_os_orchestration_claim_audit
                   WHERE owner_id=? AND run_id=?
                   ORDER BY occurred_at_ms,audit_id LIMIT ?""",
                (owner_id, run_id, bounded),
            ).fetchall()
            return [{
                "audit_id": row["audit_id"],
                "event_type": row["event_type"],
                "claimant": row["claimant"],
                "fencing_token": int(row["fencing_token"]),
                "occurred_at_ms": int(row["occurred_at_ms"]),
                "detail": json.loads(row["detail"]),
            } for row in rows]

    @staticmethod
    def _canonical_json(value: dict[str, Any]) -> str:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))

    @classmethod
    def _fingerprint(cls, value: dict[str, Any]) -> str:
        return hashlib.sha256(cls._canonical_json(value).encode("utf-8")).hexdigest()

    @classmethod
    def derive_dispatch_idempotency_key(
        cls,
        *,
        owner_id: str,
        run_id: str,
        step_id: str,
        attempt: int,
        executor_id: str,
        operation: str,
    ) -> str:
        identity = {
            "schema": "research-os-dispatch-identity/v1",
            "owner_id": str(owner_id),
            "run_id": str(run_id),
            "step_id": str(step_id),
            "attempt": int(attempt),
            "executor_id": str(executor_id),
            "operation": str(operation),
        }
        return "ros-dispatch-v1-" + cls._fingerprint(identity)

    @staticmethod
    def _dispatch_payload(row: Any) -> dict[str, Any]:
        return {
            "owner_id": row["owner_id"],
            "run_id": row["run_id"],
            "step_id": row["step_id"],
            "attempt": int(row["attempt"]),
            "idempotency_key": row["idempotency_key"],
            "request_fingerprint": row["request_fingerprint"],
            "executor_id": row["executor_id"],
            "operation": row["operation"],
            "request_payload": json.loads(row["request_payload"]),
            "status": row["status"],
            "task_id": row["task_id"],
            "fencing_token": int(row["fencing_token"]),
            "result_fingerprint": row["result_fingerprint"],
            "result": json.loads(row["result_payload"]) if row["result_payload"] else None,
            "created_at_ms": int(row["created_at_ms"]),
            "updated_at_ms": int(row["updated_at_ms"]),
        }

    def prepare_dispatch(
        self,
        claim: dict[str, Any],
        *,
        step_id: str,
        attempt: int,
        idempotency_key: str,
        executor_id: str,
        operation: str,
        request_payload: dict[str, Any],
    ) -> dict[str, Any]:
        """Durably reserve one logical side effect before invoking an executor.

        Repeated identical calls return the existing intent. A key or attempt
        reused with different immutable input is a hard conflict.
        """
        step = str(step_id or "").strip()
        key = str(idempotency_key or "").strip()
        executor = str(executor_id or "").strip()
        action = str(operation or "").strip()
        try:
            attempt_number = int(attempt)
        except (TypeError, ValueError) as exc:
            raise ValueError("dispatch_attempt_invalid") from exc
        if not step or len(step) > 128 or not key or len(key) > 255:
            raise ValueError("dispatch_identity_invalid")
        if not executor or len(executor) > 128 or not action or len(action) > 128:
            raise ValueError("dispatch_executor_or_operation_invalid")
        if attempt_number < 1:
            raise ValueError("dispatch_attempt_invalid")
        expected_key = self.derive_dispatch_idempotency_key(
            owner_id=claim["owner_id"], run_id=claim["run_id"], step_id=step,
            attempt=attempt_number, executor_id=executor, operation=action,
        )
        if key != expected_key:
            raise ValueError("dispatch_idempotency_key_mismatch")
        if not isinstance(request_payload, dict):
            raise ValueError("dispatch_request_must_be_object")
        if _contains_sensitive_fields(request_payload):
            raise ValueError("dispatch_request_contains_secret_like_field")
        encoded_request = self._canonical_json(request_payload)
        if len(encoded_request.encode("utf-8")) > 65536:
            raise ValueError("dispatch_request_too_large")
        fingerprint_input = {
            "owner_id": claim["owner_id"],
            "run_id": claim["run_id"],
            "step_id": step,
            "attempt": attempt_number,
            "executor_id": executor,
            "operation": action,
            "request_payload": request_payload,
        }
        fingerprint = self._fingerprint(fingerprint_input)
        with self.store._transaction() as db:
            now = self._db_now_ms(db)
            lock = " FOR UPDATE" if self.store.backend == "postgres" else ""
            run = self.store._execute(
                db,
                """SELECT record_version,claim_owner,claim_token_hash,fencing_token,lease_expires_at_ms
                   FROM research_os_orchestration_runs WHERE owner_id=? AND run_id=?""" + lock,
                (claim["owner_id"], claim["run_id"]),
            ).fetchone()
            if (
                run is None
                or int(run["record_version"]) != int(claim["record_version"])
                or run["claim_owner"] != claim["claimant"]
                or run["claim_token_hash"] != _token_hash(claim["claim_token"])
                or int(run["fencing_token"]) != int(claim["fencing_token"])
                or run["lease_expires_at_ms"] is None
                or int(run["lease_expires_at_ms"]) <= now
            ):
                raise ValueError("dispatch_claim_stale")
            existing = self.store._execute(
                db,
                """SELECT * FROM research_os_orchestration_dispatch_intents
                   WHERE idempotency_key=? OR
                     (owner_id=? AND run_id=? AND step_id=? AND attempt=?)""",
                (key, claim["owner_id"], claim["run_id"], step, attempt_number),
            ).fetchone()
            if existing is not None:
                same_identity = (
                    existing["owner_id"] == claim["owner_id"]
                    and existing["run_id"] == claim["run_id"]
                    and existing["step_id"] == step
                    and int(existing["attempt"]) == attempt_number
                    and existing["idempotency_key"] == key
                )
                if not same_identity or existing["request_fingerprint"] != fingerprint:
                    self._audit_claim(
                        db, claim["owner_id"], claim["run_id"], "dispatch.idempotency_conflict",
                        claim["claimant"], int(claim["fencing_token"]), now,
                        {"step_id": step, "attempt": attempt_number},
                    )
                    raise ValueError("dispatch_idempotency_conflict")
                return self._dispatch_payload(existing)
            self.store._execute(
                db,
                """INSERT INTO research_os_orchestration_dispatch_intents
                   (owner_id,run_id,step_id,attempt,idempotency_key,request_fingerprint,
                    executor_id,operation,request_payload,status,fencing_token,
                    created_at_ms,updated_at_ms)
                   VALUES(?,?,?,?,?,?,?,?,?,'prepared',?,?,?)""",
                (claim["owner_id"], claim["run_id"], step, attempt_number, key, fingerprint,
                 executor, action, encoded_request, int(claim["fencing_token"]), now, now),
            )
            self._audit_claim(
                db, claim["owner_id"], claim["run_id"], "dispatch.prepared",
                claim["claimant"], int(claim["fencing_token"]), now,
                {"step_id": step, "attempt": attempt_number, "idempotency_key": key,
                 "request_fingerprint": fingerprint},
            )
            row = self.store._execute(
                db,
                """SELECT * FROM research_os_orchestration_dispatch_intents
                   WHERE owner_id=? AND run_id=? AND step_id=? AND attempt=?""",
                (claim["owner_id"], claim["run_id"], step, attempt_number),
            ).fetchone()
            return self._dispatch_payload(row)

    def transition_dispatch(
        self,
        claim: dict[str, Any],
        idempotency_key: str,
        *,
        expected_status: str,
        status: str,
        task_id: str | None = None,
        result: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        allowed = {
            "prepared": {"dispatching", "reconciliation_required"},
            "dispatching": {"accepted", "completed", "failed", "reconciliation_required"},
            "accepted": {"completed", "failed", "reconciliation_required"},
        }
        if status not in allowed.get(expected_status, set()):
            raise ValueError("dispatch_transition_invalid")
        if result is not None and not isinstance(result, dict):
            raise ValueError("dispatch_result_must_be_object")
        if result is not None and _contains_sensitive_fields(result):
            raise ValueError("dispatch_result_contains_secret_like_field")
        encoded_result = self._canonical_json(result) if result is not None else None
        if encoded_result is not None and len(encoded_result.encode("utf-8")) > 65536:
            raise ValueError("dispatch_result_too_large")
        result_fingerprint = self._fingerprint(result) if result is not None else None
        with self.store._transaction() as db:
            now = self._db_now_ms(db)
            row = self.store._execute(
                db,
                """SELECT * FROM research_os_orchestration_dispatch_intents
                   WHERE owner_id=? AND run_id=? AND idempotency_key=?""",
                (claim["owner_id"], claim["run_id"], idempotency_key),
            ).fetchone()
            if row is None:
                return None
            lock = " FOR UPDATE" if self.store.backend == "postgres" else ""
            run = self.store._execute(
                db,
                """SELECT record_version,claim_owner,claim_token_hash,fencing_token,lease_expires_at_ms
                   FROM research_os_orchestration_runs WHERE owner_id=? AND run_id=?""" + lock,
                (claim["owner_id"], claim["run_id"]),
            ).fetchone()
            if (
                run is None
                # The active owner-scoped claim and fencing token are the
                # concurrency authority for dispatch transitions. The run
                # record_version may advance through save_run() while this
                # same claim is held; requiring the caller's earlier snapshot
                # version here incorrectly rejects a valid terminal transition.
                or run["claim_owner"] != claim["claimant"]
                or run["claim_token_hash"] != _token_hash(claim["claim_token"])
                or int(run["fencing_token"]) != int(claim["fencing_token"])
                or run["lease_expires_at_ms"] is None
                or int(run["lease_expires_at_ms"]) <= now
                # An accepted intent can outlive the claim that dispatched it
                # while awaiting explicit confirmation. Rebind it only under
                # the currently active run claim; a future fence is always stale,
                # and non-accepted intents must remain on their original fence.
                or int(row["fencing_token"]) > int(claim["fencing_token"])
                or (
                    int(row["fencing_token"]) != int(claim["fencing_token"])
                    and expected_status != "accepted"
                )
                or row["status"] != expected_status
            ):
                return None
            self.store._execute(
                db,
                """UPDATE research_os_orchestration_dispatch_intents
                   SET status=?,task_id=COALESCE(?,task_id),result_fingerprint=?,
                       result_payload=?,fencing_token=?,updated_at_ms=?
                   WHERE owner_id=? AND run_id=? AND idempotency_key=? AND status=?
                     AND fencing_token=?""",
                (status, task_id, result_fingerprint, encoded_result,
                 int(claim["fencing_token"]), now,
                 claim["owner_id"], claim["run_id"], idempotency_key, expected_status,
                 int(row["fencing_token"])),
            )
            self._audit_claim(
                db, claim["owner_id"], claim["run_id"], "dispatch." + status,
                claim["claimant"], int(claim["fencing_token"]), now,
                {"idempotency_key": idempotency_key, "task_id": task_id},
            )
            updated = self.store._execute(
                db,
                """SELECT * FROM research_os_orchestration_dispatch_intents
                   WHERE owner_id=? AND run_id=? AND idempotency_key=?""",
                (claim["owner_id"], claim["run_id"], idempotency_key),
            ).fetchone()
            return self._dispatch_payload(updated)

    def get_dispatch_intent_by_key(self, idempotency_key: str) -> dict[str, Any] | None:
        """Resolve a callback key to its server-owned dispatch identity."""
        with self.store._reader() as db:
            row = self.store._execute(
                db,
                """SELECT * FROM research_os_orchestration_dispatch_intents
                   WHERE idempotency_key=?""",
                (idempotency_key,),
            ).fetchone()
            return self._dispatch_payload(row) if row else None

    def get_dispatch_intent(
        self, owner_id: str, run_id: str, idempotency_key: str
    ) -> dict[str, Any] | None:
        with self.store._reader() as db:
            row = self.store._execute(
                db,
                """SELECT * FROM research_os_orchestration_dispatch_intents
                   WHERE owner_id=? AND run_id=? AND idempotency_key=?""",
                (owner_id, run_id, idempotency_key),
            ).fetchone()
            return self._dispatch_payload(row) if row else None

    def record_executor_callback(
        self,
        *,
        executor_id: str,
        callback_id: str,
        owner_id: str,
        run_id: str,
        step_id: str,
        attempt: int,
        idempotency_key: str,
        request_fingerprint: str,
        task_id: str | None,
        status: str,
        payload: dict[str, Any],
        authenticated: bool,
    ) -> dict[str, Any]:
        """Persist callback evidence without letting a callback bypass run fencing.

        Authentication is performed by the trusted callback ingress before this
        method is called. This method records that verification result and only
        classifies the callback; canonical run state is applied separately under
        a fresh owner-scoped claim.
        """
        fields = {
            "executor_id": str(executor_id or "").strip(),
            "callback_id": str(callback_id or "").strip(),
            "owner_id": str(owner_id or "").strip(),
            "run_id": str(run_id or "").strip(),
            "step_id": str(step_id or "").strip(),
            "idempotency_key": str(idempotency_key or "").strip(),
            "request_fingerprint": str(request_fingerprint or "").strip(),
            "status": str(status or "").strip().lower(),
        }
        if any(not fields[name] for name in fields):
            raise ValueError("executor_callback_identity_required")
        if any(len(fields[name]) > 255 for name in fields):
            raise ValueError("executor_callback_identity_too_long")
        try:
            attempt_number = int(attempt)
        except (TypeError, ValueError) as exc:
            raise ValueError("executor_callback_attempt_invalid") from exc
        if attempt_number < 1:
            raise ValueError("executor_callback_attempt_invalid")
        if fields["status"] not in {"accepted", "completed", "failed", "blocked"}:
            raise ValueError("executor_callback_status_invalid")
        if len(fields["request_fingerprint"]) != 64 or any(
            char not in "0123456789abcdef" for char in fields["request_fingerprint"].lower()
        ):
            raise ValueError("executor_callback_fingerprint_invalid")
        if task_id is not None and len(str(task_id)) > 255:
            raise ValueError("executor_callback_task_id_invalid")
        if not isinstance(authenticated, bool):
            raise ValueError("executor_callback_authentication_state_invalid")
        if not isinstance(payload, dict):
            raise ValueError("executor_callback_payload_invalid")
        if _contains_sensitive_fields(payload):
            raise ValueError("executor_callback_payload_contains_secret_like_field")
        encoded = self._canonical_json(payload)
        if len(encoded.encode("utf-8")) > 65536:
            raise ValueError("executor_callback_payload_too_large")
        payload_fingerprint = self._fingerprint({
            "executor_id": fields["executor_id"],
            "callback_id": fields["callback_id"],
            "owner_id": fields["owner_id"],
            "run_id": fields["run_id"],
            "step_id": fields["step_id"],
            "attempt": attempt_number,
            "idempotency_key": fields["idempotency_key"],
            "request_fingerprint": fields["request_fingerprint"],
            "task_id": task_id,
            "status": fields["status"],
            "payload": payload,
            "authenticated": bool(authenticated),
        })
        with self.store._transaction() as db:
            now = self._db_now_ms(db)
            existing = self.store._execute(
                db,
                """SELECT payload_fingerprint,applicability FROM research_os_orchestration_callback_inbox
                   WHERE executor_id=? AND callback_id=?""",
                (fields["executor_id"], fields["callback_id"]),
            ).fetchone()
            if existing is not None:
                if existing["payload_fingerprint"] == payload_fingerprint:
                    return {
                        "applicability": "duplicate",
                        "callback_id": fields["callback_id"],
                        "payload_fingerprint": payload_fingerprint,
                    }
                self.store._execute(
                    db,
                    """INSERT INTO research_os_orchestration_callback_conflicts
                       (conflict_id,executor_id,callback_id,existing_fingerprint,
                        conflicting_fingerprint,received_at_ms,detail)
                       VALUES(?,?,?,?,?,?,?)""",
                    (str(uuid.uuid4()), fields["executor_id"], fields["callback_id"],
                     existing["payload_fingerprint"], payload_fingerprint, now,
                     self._canonical_json({"reason": "callback_id_reused_with_different_payload"})),
                )
                self.store._execute(
                    db,
                    """UPDATE research_os_orchestration_dispatch_intents
                       SET status='reconciliation_required',updated_at_ms=?
                       WHERE owner_id=? AND run_id=? AND idempotency_key=?""",
                    (now, fields["owner_id"], fields["run_id"], fields["idempotency_key"]),
                )
                self._audit_claim(
                    db, fields["owner_id"], fields["run_id"], "callback.id_conflict",
                    None, 0, now, {"callback_id": fields["callback_id"]},
                )
                return {
                    "applicability": "conflict",
                    "callback_id": fields["callback_id"],
                    "payload_fingerprint": payload_fingerprint,
                }

            lock = " FOR UPDATE" if self.store.backend == "postgres" else ""
            intent = self.store._execute(
                db,
                """SELECT * FROM research_os_orchestration_dispatch_intents
                   WHERE owner_id=? AND run_id=? AND idempotency_key=?""" + lock,
                (fields["owner_id"], fields["run_id"], fields["idempotency_key"]),
            ).fetchone()
            applicability = "rejected"
            if authenticated and intent is not None:
                exact_binding = (
                    intent["step_id"] == fields["step_id"]
                    and int(intent["attempt"]) == attempt_number
                    and intent["executor_id"] == fields["executor_id"]
                    and intent["request_fingerprint"] == fields["request_fingerprint"]
                    and (not intent["task_id"] or intent["task_id"] == task_id)
                )
                run = self.store._execute(
                    db,
                    """SELECT fencing_token,payload FROM research_os_orchestration_runs
                       WHERE owner_id=? AND run_id=?""",
                    (fields["owner_id"], fields["run_id"]),
                ).fetchone()
                if not exact_binding:
                    applicability = "conflict"
                elif run is None:
                    applicability = "rejected"
                else:
                    run_payload = json.loads(run["payload"])
                    terminal = run_payload.get("status") in _TERMINAL_RUN_STATES
                    if terminal or int(run["fencing_token"]) != int(intent["fencing_token"]):
                        applicability = "stale"
                    elif intent["status"] in {"completed", "failed"}:
                        applicability = (
                            "duplicate" if intent["status"] == fields["status"] else "conflict"
                        )
                    elif intent["status"] not in {"dispatching", "accepted", "reconciliation_required"}:
                        applicability = "conflict"
                    else:
                        applicability = "candidate"
            elif not authenticated:
                applicability = "rejected"

            inserted = self.store._execute(
                db,
                """INSERT INTO research_os_orchestration_callback_inbox
                   (inbox_id,executor_id,callback_id,owner_id,run_id,step_id,attempt,
                    idempotency_key,request_fingerprint,task_id,status,payload_fingerprint,payload,
                    authentication_status,applicability,received_at_ms)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(executor_id,callback_id) DO NOTHING""",
                (str(uuid.uuid4()), fields["executor_id"], fields["callback_id"],
                 fields["owner_id"], fields["run_id"], fields["step_id"], attempt_number,
                 fields["idempotency_key"], fields["request_fingerprint"], task_id,
                 fields["status"], payload_fingerprint, encoded,
                 "verified" if authenticated else "rejected", applicability, now),
            )
            if inserted.rowcount == 0:
                raced = self.store._execute(
                    db,
                    """SELECT payload_fingerprint FROM research_os_orchestration_callback_inbox
                       WHERE executor_id=? AND callback_id=?""",
                    (fields["executor_id"], fields["callback_id"]),
                ).fetchone()
                if raced is not None and raced["payload_fingerprint"] == payload_fingerprint:
                    return {
                        "applicability": "duplicate",
                        "callback_id": fields["callback_id"],
                        "payload_fingerprint": payload_fingerprint,
                    }
                self.store._execute(
                    db,
                    """INSERT INTO research_os_orchestration_callback_conflicts
                       (conflict_id,executor_id,callback_id,existing_fingerprint,
                        conflicting_fingerprint,received_at_ms,detail)
                       VALUES(?,?,?,?,?,?,?)""",
                    (str(uuid.uuid4()), fields["executor_id"], fields["callback_id"],
                     raced["payload_fingerprint"] if raced else "unknown",
                     payload_fingerprint, now,
                     self._canonical_json({"reason": "concurrent_callback_id_conflict"})),
                )
                self.store._execute(
                    db,
                    """UPDATE research_os_orchestration_dispatch_intents
                       SET status='reconciliation_required',updated_at_ms=?
                       WHERE owner_id=? AND run_id=? AND idempotency_key=?""",
                    (now, fields["owner_id"], fields["run_id"], fields["idempotency_key"]),
                )
                self._audit_claim(
                    db, fields["owner_id"], fields["run_id"], "callback.id_conflict",
                    None, int(intent["fencing_token"]) if intent is not None else 0, now,
                    {"callback_id": fields["callback_id"]},
                )
                return {
                    "applicability": "conflict",
                    "callback_id": fields["callback_id"],
                    "payload_fingerprint": payload_fingerprint,
                }
            if applicability == "conflict" and intent is not None:
                self.store._execute(
                    db,
                    """UPDATE research_os_orchestration_dispatch_intents
                       SET status='reconciliation_required',updated_at_ms=?
                       WHERE owner_id=? AND run_id=? AND idempotency_key=?""",
                    (now, fields["owner_id"], fields["run_id"], fields["idempotency_key"]),
                )
            self._audit_claim(
                db, fields["owner_id"], fields["run_id"], "callback." + applicability,
                None, int(intent["fencing_token"]) if intent is not None else 0, now,
                {"callback_id": fields["callback_id"], "step_id": fields["step_id"],
                 "attempt": attempt_number},
            )
            return {
                "applicability": applicability,
                "callback_id": fields["callback_id"],
                "payload_fingerprint": payload_fingerprint,
            }

    def apply_executor_callback(
        self, claim: dict[str, Any], callback_id: str, *, allow_stale: bool = False
    ) -> dict[str, Any] | None:
        """Apply one verified candidate callback under a fresh current run claim."""
        owner, run_id = claim["owner_id"], claim["run_id"]
        with self.store._transaction() as db:
            now = self._db_now_ms(db)
            lock = " FOR UPDATE" if self.store.backend == "postgres" else ""
            run = self.store._execute(
                db,
                """SELECT payload,record_version,claim_owner,claim_token_hash,
                          fencing_token,lease_expires_at_ms
                   FROM research_os_orchestration_runs WHERE owner_id=? AND run_id=?""" + lock,
                (owner, run_id),
            ).fetchone()
            if (
                run is None
                or int(run["record_version"]) != int(claim["record_version"])
                or run["claim_owner"] != claim["claimant"]
                or run["claim_token_hash"] != _token_hash(claim["claim_token"])
                or int(run["fencing_token"]) != int(claim["fencing_token"])
                or run["lease_expires_at_ms"] is None
                or int(run["lease_expires_at_ms"]) <= now
            ):
                raise ValueError("callback_reconciliation_claim_stale")
            callback = self.store._execute(
                db,
                """SELECT * FROM research_os_orchestration_callback_inbox
                   WHERE owner_id=? AND run_id=? AND callback_id=?""",
                (owner, run_id, callback_id),
            ).fetchone()
            if callback is None or callback["authentication_status"] != "verified":
                return None
            if callback["applicability"] != "candidate" and not (
                allow_stale and callback["applicability"] == "stale"
            ):
                raise ValueError("callback_is_not_a_reconciliation_candidate")
            intent = self.store._execute(
                db,
                """SELECT * FROM research_os_orchestration_dispatch_intents
                   WHERE owner_id=? AND run_id=? AND idempotency_key=?""",
                (owner, run_id, callback["idempotency_key"]),
            ).fetchone()
            if (
                intent is None
                or intent["request_fingerprint"] != callback["request_fingerprint"]
                or intent["step_id"] != callback["step_id"]
                or int(intent["attempt"]) != int(callback["attempt"])
                or intent["executor_id"] != callback["executor_id"]
                or (intent["task_id"] and intent["task_id"] != callback["task_id"])
            ):
                raise ValueError("callback_dispatch_binding_mismatch")
            payload = json.loads(run["payload"])
            stale_generation = int(intent["fencing_token"]) != int(claim["fencing_token"])
            if stale_generation and not (
                allow_stale and callback["applicability"] == "stale"
                and payload.get("status") == "reconciliation_required"
            ):
                raise ValueError("callback_fencing_generation_is_stale")
            if payload.get("status") in _TERMINAL_RUN_STATES:
                raise ValueError("callback_run_is_terminal")
            steps = payload.get("steps", [])
            step = next(
                (item for item in steps if item.get("step_id") == callback["step_id"]),
                None,
            )
            if (
                step is None
                or int(step.get("attempt_count", 0)) != int(callback["attempt"])
                or step.get("status") not in {
                    "running", "reconciliation_required", "queued", "blocked", "interrupted"
                }
            ):
                raise ValueError("callback_step_attempt_is_not_current")
            if stale_generation and step.get("status") != "reconciliation_required":
                raise ValueError("stale_callback_step_is_not_reconciliation_required")
            callback_payload = json.loads(callback["payload"])
            # The signed envelope status is authoritative; payload fields are
            # only the bounded executor result snapshot.
            envelope_status = str(callback["status"]).lower()
            step_status = {
                "completed": "completed",
                "failed": "failed",
            }.get(envelope_status)
            dispatch_status = {
                "completed": "completed",
                "failed": "failed",
            }.get(envelope_status)
            if step_status is None or dispatch_status is None:
                raise ValueError("callback_status_not_applicable")
            if intent["status"] not in {
                "dispatching", "accepted", "reconciliation_required"
            }:
                raise ValueError("dispatch_intent_not_reconcilable")
            if dispatch_status == "reconciliation_required":
                raise ValueError("callback_status_requires_operator_review")
            result_payload = self._canonical_json(callback_payload)
            self.store._execute(
                db,
                """UPDATE research_os_orchestration_dispatch_intents
                   SET status=?,task_id=COALESCE(?,task_id),result_fingerprint=?,
                       result_payload=?,updated_at_ms=?
                   WHERE owner_id=? AND run_id=? AND idempotency_key=?""",
                (dispatch_status, callback["task_id"], self._fingerprint(callback_payload),
                 result_payload, now, owner, run_id, callback["idempotency_key"]),
            )
            self._audit_claim(
                db, owner, run_id,
                "callback.applied_after_operator_reconciliation" if stale_generation else "callback.applied",
                claim["claimant"], int(claim["fencing_token"]), now,
                {"callback_id": callback_id, "step_id": callback["step_id"],
                 "attempt": int(callback["attempt"]), "status": envelope_status},
            )
            return {
                "callback_id": callback_id,
                "step_id": callback["step_id"],
                "attempt": int(callback["attempt"]),
                "task_id": callback["task_id"],
                "status": envelope_status,
                "payload": callback_payload,
                "step_status": step_status,
            }

    def get_executor_callback(
        self, owner_id: str, run_id: str, callback_id: str
    ) -> dict[str, Any] | None:
        """Read one immutable callback envelope before any state transition."""
        with self.store._reader() as db:
            row = self.store._execute(
                db,
                """SELECT executor_id,callback_id,owner_id,run_id,step_id,attempt,idempotency_key,
                          request_fingerprint,task_id,status,payload_fingerprint,payload,
                          authentication_status,applicability,received_at_ms
                   FROM research_os_orchestration_callback_inbox
                   WHERE owner_id=? AND run_id=? AND callback_id=?""",
                (owner_id, run_id, callback_id),
            ).fetchone()
            if row is None:
                return None
            return {
                "executor_id": row["executor_id"],
                "callback_id": row["callback_id"],
                "owner_id": row["owner_id"],
                "run_id": row["run_id"],
                "step_id": row["step_id"],
                "attempt": int(row["attempt"]),
                "idempotency_key": row["idempotency_key"],
                "request_fingerprint": row["request_fingerprint"],
                "task_id": row["task_id"],
                "status": row["status"],
                "payload_fingerprint": row["payload_fingerprint"],
                "payload": json.loads(row["payload"]),
                "authentication_status": row["authentication_status"],
                "applicability": row["applicability"],
                "received_at_ms": int(row["received_at_ms"]),
            }

    def list_executor_callbacks(
        self, owner_id: str, run_id: str, limit: int = 100
    ) -> list[dict[str, Any]]:
        bounded = max(1, min(int(limit), 500))
        with self.store._reader() as db:
            rows = self.store._execute(
                db,
                """SELECT executor_id,callback_id,owner_id,run_id,step_id,attempt,idempotency_key,
                          request_fingerprint,task_id,status,payload_fingerprint,payload,
                          authentication_status,applicability,received_at_ms
                   FROM research_os_orchestration_callback_inbox
                   WHERE owner_id=? AND run_id=? ORDER BY received_at_ms,callback_id LIMIT ?""",
                (owner_id, run_id, bounded),
            ).fetchall()
            return [{
                "executor_id": row["executor_id"],
                "callback_id": row["callback_id"],
                "owner_id": row["owner_id"],
                "run_id": row["run_id"],
                "step_id": row["step_id"],
                "attempt": int(row["attempt"]),
                "idempotency_key": row["idempotency_key"],
                "request_fingerprint": row["request_fingerprint"],
                "task_id": row["task_id"],
                "status": row["status"],
                "payload_fingerprint": row["payload_fingerprint"],
                "payload": json.loads(row["payload"]),
                "authentication_status": row["authentication_status"],
                "applicability": row["applicability"],
                "received_at_ms": int(row["received_at_ms"]),
            } for row in rows]

    def close(self) -> None:
        """Close the backing pool when the service owning this store shuts down."""
        self.store.close()

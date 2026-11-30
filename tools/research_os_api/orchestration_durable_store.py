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
import uuid
from typing import Any

try:
    from .cloud_local_store import CloudLocalStore
except ImportError:  # pragma: no cover - direct unittest discovery
    from cloud_local_store import CloudLocalStore


_UNSAFE_AFTER_EXPIRED_CLAIM = {
    "running", "queued", "blocked", "interrupted", "awaiting_confirmation"
}


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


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

    def close(self) -> None:
        """Close the backing pool when the service owning this store shuts down."""
        self.store.close()

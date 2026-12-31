"""Durable, owner-scoped transaction journal for the canonical Resource Control Plane.

This repository adapter shares the existing CloudLocalStore database and its
SQLite/PostgreSQL transaction boundary. It is not a second database, queue, or
policy engine. Provider calls are fenced by a durable reservation state machine:
RESERVED -> EXECUTION_STARTED -> MEASURED -> FINALIZED. An interrupted
EXECUTION_STARTED call is quarantined for reconciliation and is never replayed.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
import uuid
from typing import Any

from resource_governance import Entitlement, QuotaDimension, Usage, Window


_ZERO_HASH = "0" * 64
_ACTIVE = ("RESERVED", "EXECUTION_STARTED", "MEASURED", "RECONCILIATION_REQUIRED")


def _stamp(value: datetime | None = None) -> str:
    return (value or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _window_start(now: datetime, window: Window) -> str:
    value = now.astimezone(timezone.utc).replace(second=0, microsecond=0)
    if window is Window.MINUTE:
        pass
    elif window is Window.HOUR:
        value = value.replace(minute=0)
    elif window is Window.DAY:
        value = value.replace(hour=0, minute=0)
    elif window is Window.MONTH:
        value = value.replace(day=1, hour=0)
    else:
        raise ValueError("unsupported_quota_window")
    return value.isoformat()


class ResourceControlReplay(RuntimeError):
    """An idempotency key already has an execution state; never invoke provider again."""


class DurableResourceControlStore:
    """Transactional accounting store backed by the shared CloudLocalStore DB."""

    def __init__(self, cloud_store: Any) -> None:
        for name in ("_transaction", "_reader", "_execute", "backend"):
            if not hasattr(cloud_store, name):
                raise TypeError("existing CloudLocalStore-compatible database is required")
        self.db = cloud_store
        self.initialize()
        self.recover()

    def initialize(self) -> None:
        ddl = (
            """CREATE TABLE IF NOT EXISTS resource_control_principals (
                principal_id TEXT PRIMARY KEY, entitlement TEXT NOT NULL,
                budget_currency TEXT NOT NULL, budget_limit TEXT NOT NULL,
                budget_committed TEXT NOT NULL DEFAULT '0',
                budget_reserved TEXT NOT NULL DEFAULT '0',
                active_concurrency INTEGER NOT NULL DEFAULT 0)""",
            """CREATE TABLE IF NOT EXISTS resource_control_reservations (
                principal_id TEXT NOT NULL, reservation_id TEXT NOT NULL,
                request_id TEXT NOT NULL, idempotency_key TEXT NOT NULL,
                fingerprint TEXT NOT NULL, usage_reserved TEXT NOT NULL,
                estimated_cost TEXT NOT NULL, currency TEXT NOT NULL,
                status TEXT NOT NULL, created_at TEXT NOT NULL, expires_at TEXT NOT NULL,
                measured TEXT, PRIMARY KEY(principal_id,reservation_id),
                UNIQUE(principal_id,idempotency_key))""",
            """CREATE INDEX IF NOT EXISTS idx_resource_control_recovery
                ON resource_control_reservations(status,created_at)""",
            """CREATE TABLE IF NOT EXISTS resource_control_quota_usage (
                principal_id TEXT NOT NULL, dimension TEXT NOT NULL, "window" TEXT NOT NULL,
                window_start TEXT NOT NULL, used INTEGER NOT NULL DEFAULT 0,
                reserved INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY(principal_id,dimension,"window",window_start))""",
            """CREATE TABLE IF NOT EXISTS resource_control_usage_ledger (
                principal_id TEXT NOT NULL, sequence INTEGER NOT NULL,
                admission_id TEXT NOT NULL, payload TEXT NOT NULL,
                previous_hash TEXT NOT NULL, entry_hash TEXT NOT NULL,
                PRIMARY KEY(principal_id,sequence), UNIQUE(principal_id,admission_id))""",
            """CREATE TABLE IF NOT EXISTS resource_control_evidence (
                principal_id TEXT NOT NULL, sequence INTEGER NOT NULL,
                admission_id TEXT NOT NULL, payload TEXT NOT NULL,
                previous_hash TEXT NOT NULL, evidence_hash TEXT NOT NULL,
                PRIMARY KEY(principal_id,sequence), UNIQUE(principal_id,admission_id))""",
        )
        with self.db._transaction() as conn:
            for statement in ddl:
                self.db._execute(conn, statement)
            self.db._execute(
                conn,
                """INSERT INTO research_os_schema_migrations(component,version,applied_at)
                   VALUES(?,?,?) ON CONFLICT(component,version) DO NOTHING""",
                ("resource_control_store", 1, _stamp()),
            )

    def _failure_point(self, stage: str) -> None:
        """Test seam for deterministic transaction failure injection."""
        return None

    def register_principal(self, principal_id: str, entitlement: Entitlement, budget: Any) -> None:
        if not isinstance(principal_id, str) or not principal_id.strip() or len(principal_id) > 256 or not isinstance(entitlement, Entitlement):
            raise ValueError("resource_control_principal_invalid")
        if not isinstance(budget.amount, Decimal) or not budget.amount.is_finite() or budget.amount < 0:
            raise ValueError("resource_control_budget_invalid")
        scopes = tuple(entitlement.scopes)
        if any(not isinstance(scope, str) or not scope.strip() for scope in scopes):
            raise ValueError("resource_control_entitlement_scope_invalid")
        limits = []
        seen_limits: set[tuple[str, str]] = set()
        for item in entitlement.limits:
            if not isinstance(item.dimension, QuotaDimension) or not isinstance(item.window, Window):
                raise ValueError("resource_control_entitlement_limit_invalid")
            key = (item.dimension.value, item.window.value)
            if key in seen_limits:
                raise ValueError("resource_control_duplicate_quota_limit")
            seen_limits.add(key)
            limits.append({"dimension": key[0], "window": key[1], "amount": item.amount})
        encoded = _json({
            "tier": entitlement.tier,
            "scopes": sorted(scopes),
            "limits": limits,
            "max_concurrency": entitlement.max_concurrency,
            "priority": entitlement.priority,
        })
        with self.db._transaction() as conn:
            lock_sql = "SELECT * FROM resource_control_principals WHERE principal_id=?"
            if self.db.backend == "postgres":
                lock_sql += " FOR UPDATE"
            row = self.db._execute(conn, lock_sql, (principal_id,)).fetchone()
            if row:
                active = self.db._execute(
                    conn, "SELECT COUNT(*) AS n FROM resource_control_reservations WHERE principal_id=? AND status IN ('RESERVED','EXECUTION_STARTED','MEASURED','RECONCILIATION_REQUIRED')",
                    (principal_id,),
                ).fetchone()
                has_active = int(active["n"]) > 0
                if str(row["budget_currency"]) != budget.currency:
                    if has_active:
                        raise ValueError("cannot_change_budget_currency_with_active_reservations")
                    if Decimal(str(row["budget_committed"])) or Decimal(str(row["budget_reserved"])):
                        raise ValueError("cannot_change_budget_currency_with_accounting")
                if budget.amount < Decimal(str(row["budget_committed"])) + Decimal(str(row["budget_reserved"])):
                    raise ValueError("budget_limit_below_committed_and_reserved")
                if has_active and json.loads(row["entitlement"]) != json.loads(encoded):
                    raise ValueError("cannot_change_entitlement_with_active_reservations")
            self.db._execute(
                conn,
                """INSERT INTO resource_control_principals
                   (principal_id,entitlement,budget_currency,budget_limit,budget_committed,budget_reserved,active_concurrency)
                   VALUES(?,?,?,?, '0','0',0)
                   ON CONFLICT(principal_id) DO UPDATE SET
                     entitlement=excluded.entitlement,
                     budget_currency=excluded.budget_currency,
                     budget_limit=excluded.budget_limit""",
                (principal_id, encoded, budget.currency, str(budget.amount)),
            )

    def reserve(
        self, *, principal_id: str, request_id: str, idempotency_key: str,
        usage: Usage, estimated_cost: Decimal, currency: str,
        scopes: frozenset[str], ttl_seconds: int = 300,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        if (not isinstance(principal_id, str) or not principal_id.strip() or len(principal_id) > 256
                or not isinstance(request_id, str) or not request_id.strip() or len(request_id) > 256):
            raise ValueError("resource_control_identity_required")
        if not isinstance(idempotency_key, str) or not idempotency_key or len(idempotency_key) > 256:
            raise ValueError("durable_idempotency_key_required")
        if isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, int) or not 1 <= ttl_seconds <= 86400:
            raise ValueError("resource_control_reservation_ttl_invalid")
        if not isinstance(usage, Usage) or not isinstance(estimated_cost, Decimal):
            raise TypeError("durable_reservation_measurement_invalid")
        if not estimated_cost.is_finite() or estimated_cost < 0:
            raise ValueError("durable_estimated_cost_invalid")
        currency = currency.strip().upper()
        fingerprint_payload = {
            "principal_id": principal_id, "request_id": request_id,
            "usage": usage.__dict__, "estimated_cost": str(estimated_cost),
            "currency": currency, "scopes": sorted(scopes),
        }
        fingerprint = hashlib.sha256(_json(fingerprint_payload).encode()).hexdigest()
        reservation_id = "rcres_" + uuid.uuid4().hex
        expires_at = _stamp(now.replace(microsecond=0) + timedelta(seconds=ttl_seconds))
        # Commit recovery independently of the new admission attempt. A later
        # quota/budget denial must not roll back expired-reservation cleanup or
        # a measured execution's pending settlement.
        self.recover_principal(principal_id, now=now)
        with self.db._transaction() as conn:
            principal = self._locked_principal(conn, principal_id)
            existing = self.db._execute(
                conn, "SELECT fingerprint,status FROM resource_control_reservations WHERE principal_id=? AND idempotency_key=?",
                (principal_id, idempotency_key),
            ).fetchone()
            if existing:
                if existing["fingerprint"] != fingerprint:
                    raise ValueError("resource_control_idempotency_conflict")
                raise ResourceControlReplay(str(existing["status"]))
            entitlement = json.loads(principal["entitlement"])
            if not set(scopes).issubset(set(entitlement["scopes"])):
                raise PermissionError("resource_control_scope_not_entitled")
            if currency != principal["budget_currency"]:
                raise ValueError("resource_control_budget_currency_mismatch")
            if Decimal(str(principal["budget_committed"])) + Decimal(str(principal["budget_reserved"])) + estimated_cost > Decimal(str(principal["budget_limit"])):
                raise PermissionError("resource_control_budget_exceeded")
            for limit in entitlement["limits"]:
                dimension = limit["dimension"]
                requested = int(getattr(usage, dimension))
                if not requested:
                    continue
                window = Window(limit["window"])
                start = _window_start(now, window)
                row = self.db._execute(
                    conn, """SELECT used,reserved FROM resource_control_quota_usage
                             WHERE principal_id=? AND dimension=? AND "window"=? AND window_start=?""",
                    (principal_id, dimension, limit["window"], start),
                ).fetchone()
                used = int(row["used"]) if row else 0
                reserved = int(row["reserved"]) if row else 0
                if used + reserved + requested > int(limit["amount"]):
                    raise PermissionError("resource_control_quota_exceeded:" + dimension + ":" + limit["window"])
            concurrent = int(usage.concurrent_jobs)
            if int(principal["active_concurrency"]) + concurrent > int(entitlement["max_concurrency"]):
                raise PermissionError("resource_control_concurrency_exceeded")
            for limit in entitlement["limits"]:
                dimension = limit["dimension"]
                requested = int(getattr(usage, dimension))
                if requested:
                    start = _window_start(now, Window(limit["window"]))
                    self.db._execute(
                        conn,
                        """INSERT INTO resource_control_quota_usage
                           (principal_id,dimension,"window",window_start,used,reserved)
                           VALUES(?,?,?,?,0,?)
                           ON CONFLICT(principal_id,dimension,"window",window_start)
                           DO UPDATE SET reserved=resource_control_quota_usage.reserved+excluded.reserved""",
                        (principal_id, dimension, limit["window"], start, requested),
                    )
            self.db._execute(
                conn,
                """UPDATE resource_control_principals SET
                   budget_reserved=?,active_concurrency=active_concurrency+?
                   WHERE principal_id=?""",
                (str(Decimal(str(principal["budget_reserved"])) + estimated_cost), concurrent, principal_id),
            )
            self._failure_point("after_reservation_counters")
            self.db._execute(
                conn,
                """INSERT INTO resource_control_reservations
                   (principal_id,reservation_id,request_id,idempotency_key,fingerprint,usage_reserved,
                    estimated_cost,currency,status,created_at,expires_at,measured)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,NULL)""",
                (principal_id, reservation_id, request_id, idempotency_key, fingerprint,
                 _json(usage.__dict__), str(estimated_cost), currency, "RESERVED", _stamp(now), expires_at),
            )
        return {"principal_id": principal_id, "reservation_id": reservation_id, "status": "RESERVED"}

    def _locked_principal(self, conn: Any, principal_id: str):
        sql = "SELECT * FROM resource_control_principals WHERE principal_id=?"
        if self.db.backend == "postgres":
            sql += " FOR UPDATE"
        row = self.db._execute(conn, sql, (principal_id,)).fetchone()
        if row is None:
            raise PermissionError("resource_control_principal_not_registered")
        return row

    def mark_execution_started(self, principal_id: str, reservation_id: str, *, lease_seconds: int = 3600) -> None:
        if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int) or not 1 <= lease_seconds <= 86400:
            raise ValueError("resource_control_execution_lease_invalid")
        with self.db._transaction() as conn:
            self._locked_principal(conn, principal_id)
            row = self.db._execute(
                conn, "SELECT status,expires_at FROM resource_control_reservations WHERE principal_id=? AND reservation_id=?" + (" FOR UPDATE" if self.db.backend == "postgres" else ""),
                (principal_id, reservation_id),
            ).fetchone()
            if row is None or row["status"] != "RESERVED" or datetime.fromisoformat(row["expires_at"]) <= datetime.now(timezone.utc):
                raise RuntimeError("resource_control_reservation_not_startable")
            lease_expires_at = _stamp(datetime.now(timezone.utc) + timedelta(seconds=lease_seconds))
            cur = self.db._execute(
                conn, """UPDATE resource_control_reservations SET status='EXECUTION_STARTED',expires_at=?
                         WHERE principal_id=? AND reservation_id=? AND status='RESERVED'""",
                (lease_expires_at, principal_id, reservation_id),
            )
            if cur.rowcount != 1:
                raise RuntimeError("resource_control_reservation_not_startable")

    def save_measurement(
        self, principal_id: str, reservation_id: str, *, usage: Usage,
        cost: Decimal, currency: str, provider: str, model: str,
        result_digest: str | None = None,
    ) -> None:
        if not isinstance(usage, Usage) or not isinstance(cost, Decimal) or not cost.is_finite() or cost < 0:
            raise ValueError("resource_control_measurement_invalid")
        if (not isinstance(provider, str) or not provider.strip() or len(provider) > 128
                or not isinstance(model, str) or not model.strip() or len(model) > 256):
            raise ValueError("resource_control_provider_identity_invalid")
        if result_digest is not None and (
            not isinstance(result_digest, str) or len(result_digest) != 64
            or any(character not in "0123456789abcdef" for character in result_digest.lower())
        ):
            raise ValueError("resource_control_result_digest_invalid")
        currency = currency.strip().upper()
        with self.db._transaction() as conn:
            self._locked_principal(conn, principal_id)
            row = self.db._execute(
                conn, """SELECT usage_reserved,estimated_cost,currency,status
                         FROM resource_control_reservations WHERE principal_id=? AND reservation_id=?""" + (" FOR UPDATE" if self.db.backend == "postgres" else ""),
                (principal_id, reservation_id),
            ).fetchone()
            if row is None or row["status"] != "EXECUTION_STARTED":
                raise RuntimeError("resource_control_execution_not_measurable")
            reserved = json.loads(row["usage_reserved"])
            for field in Usage.__dataclass_fields__:
                if int(getattr(usage, field)) > int(reserved[field]):
                    raise ValueError("resource_control_actual_usage_exceeds_reservation:" + field)
            if currency != row["currency"] or cost > Decimal(str(row["estimated_cost"])):
                raise ValueError("resource_control_actual_cost_exceeds_reservation")
            measured = {
                "usage": usage.__dict__, "cost": str(cost), "currency": currency,
                "provider": provider, "model": model, "result_digest": result_digest,
            }
            self.db._execute(
                conn, """UPDATE resource_control_reservations SET status='MEASURED',measured=?
                         WHERE principal_id=? AND reservation_id=?""",
                (_json(measured), principal_id, reservation_id),
            )

    def finalize(self, principal_id: str, reservation_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
        with self.db._transaction() as conn:
            self._locked_principal(conn, principal_id)
            row = self.db._execute(
                conn, """SELECT * FROM resource_control_reservations
                         WHERE principal_id=? AND reservation_id=?""" + (" FOR UPDATE" if self.db.backend == "postgres" else ""),
                (principal_id, reservation_id),
            ).fetchone()
            if row is None:
                raise KeyError("resource_control_reservation_not_found")
            if row["status"] == "FINALIZED":
                return self._ledger_for(conn, principal_id, reservation_id), self._evidence_for(conn, principal_id, reservation_id)
            if row["status"] != "MEASURED" or not row["measured"]:
                raise RuntimeError("resource_control_measurement_not_durable")
            result = self._finalize_locked(conn, row)
            return result

    def _finalize_locked(self, conn: Any, row: Any) -> tuple[dict[str, Any], dict[str, Any]]:
        principal_id = row["principal_id"]
        principal = self._locked_principal(conn, principal_id)
        reserved_usage = json.loads(row["usage_reserved"])
        measured = json.loads(row["measured"])
        actual_usage = measured["usage"]
        for field in Usage.__dataclass_fields__:
            if int(actual_usage[field]) > int(reserved_usage[field]):
                raise RuntimeError("resource_control_durable_measurement_exceeds_reservation")
        estimate, actual_cost = Decimal(str(row["estimated_cost"])), Decimal(str(measured["cost"]))
        if actual_cost < 0 or actual_cost > estimate or measured["currency"] != row["currency"]:
            raise RuntimeError("resource_control_durable_cost_exceeds_reservation")
        if Decimal(str(principal["budget_reserved"])) < estimate or int(principal["active_concurrency"]) < int(reserved_usage["concurrent_jobs"]):
            raise RuntimeError("resource_control_accounting_counter_inconsistent")
        now = datetime.fromisoformat(_stamp())
        entitlement = json.loads(principal["entitlement"])
        for limit in entitlement["limits"]:
            dimension, window = limit["dimension"], limit["window"]
            requested, actual = int(reserved_usage[dimension]), int(actual_usage[dimension])
            if requested:
                start = _window_start(datetime.fromisoformat(row["created_at"]), Window(window))
                quota_row = self.db._execute(
                    conn, """SELECT reserved FROM resource_control_quota_usage WHERE principal_id=? AND dimension=? AND "window"=? AND window_start=?""",
                    (principal_id, dimension, window, start),
                ).fetchone()
                if quota_row is None or int(quota_row["reserved"]) < requested:
                    raise RuntimeError("resource_control_quota_reservation_inconsistent")
                self.db._execute(
                    conn, """UPDATE resource_control_quota_usage
                             SET reserved=reserved-?,used=used+?
                             WHERE principal_id=? AND dimension=? AND "window"=? AND window_start=?""",
                    (requested, actual, principal_id, dimension, window, start),
                )
        self.db._execute(
            conn, """UPDATE resource_control_principals SET
                     budget_committed=?, budget_reserved=?, active_concurrency=active_concurrency-?
                     WHERE principal_id=?""",
            (str(Decimal(str(principal["budget_committed"])) + actual_cost),
             str(Decimal(str(principal["budget_reserved"])) - estimate),
             int(reserved_usage["concurrent_jobs"]), principal_id),
        )
        self._failure_point("after_accounting_updates")
        previous = self.db._execute(
            conn, "SELECT entry_hash,sequence FROM resource_control_usage_ledger WHERE principal_id=? ORDER BY sequence DESC LIMIT 1",
            (principal_id,),
        ).fetchone()
        sequence = int(previous["sequence"]) + 1 if previous else 1
        previous_hash = str(previous["entry_hash"]) if previous else _ZERO_HASH
        ledger_payload = {
            "sequence": sequence, "request_id": row["request_id"], "principal_id": principal_id,
            "admission_id": row["reservation_id"], "provider": measured["provider"],
            "model": measured["model"], "usage": actual_usage, "cost": measured["cost"],
            "currency": measured["currency"], "result_digest": measured.get("result_digest"),
            "status": "committed", "recorded_at": _stamp(now),
            "previous_hash": previous_hash,
        }
        entry_hash = hashlib.sha256(_json(ledger_payload).encode()).hexdigest()
        self.db._execute(
            conn, """INSERT INTO resource_control_usage_ledger
                     (principal_id,sequence,admission_id,payload,previous_hash,entry_hash)
                     VALUES(?,?,?,?,?,?)""",
            (principal_id, sequence, row["reservation_id"], _json(ledger_payload), previous_hash, entry_hash),
        )
        self._failure_point("after_ledger_insert")
        prev = self.db._execute(
            conn, "SELECT evidence_hash,sequence FROM resource_control_evidence WHERE principal_id=? ORDER BY sequence DESC LIMIT 1",
            (principal_id,),
        ).fetchone()
        ev_sequence = int(prev["sequence"]) + 1 if prev else 1
        prev_hash = str(prev["evidence_hash"]) if prev else _ZERO_HASH
        evidence_payload = {
            "sequence": ev_sequence, "request_id": row["request_id"], "principal_id": principal_id,
            "admission_id": row["reservation_id"], "provider": measured["provider"],
            "model": measured["model"], "usage": actual_usage, "cost": measured["cost"],
            "currency": measured["currency"], "result_digest": measured.get("result_digest"),
            "ledger_hash": entry_hash,
            "recorded_at": _stamp(now), "previous_hash": prev_hash,
        }
        evidence_hash = hashlib.sha256(_json(evidence_payload).encode()).hexdigest()
        evidence_payload["evidence_hash"] = evidence_hash
        self.db._execute(
            conn, """INSERT INTO resource_control_evidence
                     (principal_id,sequence,admission_id,payload,previous_hash,evidence_hash)
                     VALUES(?,?,?,?,?,?)""",
            (principal_id, ev_sequence, row["reservation_id"], _json(evidence_payload), prev_hash, evidence_hash),
        )
        self._failure_point("after_evidence_insert")
        self.db._execute(
            conn, """UPDATE resource_control_reservations SET status='FINALIZED'
                     WHERE principal_id=? AND reservation_id=? AND status='MEASURED'""",
            (principal_id, row["reservation_id"]),
        )
        self._failure_point("before_transaction_commit")
        return ledger_payload | {"entry_hash": entry_hash}, evidence_payload

    def _ledger_for(self, conn: Any, principal_id: str, reservation_id: str) -> dict[str, Any]:
        row = self.db._execute(
            conn, "SELECT payload,entry_hash FROM resource_control_usage_ledger WHERE principal_id=? AND admission_id=?",
            (principal_id, reservation_id),
        ).fetchone()
        if row is None:
            raise RuntimeError("resource_control_finalized_ledger_missing")
        return json.loads(row["payload"]) | {"entry_hash": row["entry_hash"]}

    def _evidence_for(self, conn: Any, principal_id: str, reservation_id: str) -> dict[str, Any]:
        row = self.db._execute(
            conn, "SELECT payload FROM resource_control_evidence WHERE principal_id=? AND admission_id=?",
            (principal_id, reservation_id),
        ).fetchone()
        if row is None:
            raise RuntimeError("resource_control_finalized_evidence_missing")
        return json.loads(row["payload"])

    def _release_locked(self, conn: Any, row: Any, status: str) -> None:
        principal_id = row["principal_id"]
        principal = self._locked_principal(conn, principal_id)
        reserved_usage = json.loads(row["usage_reserved"])
        if Decimal(str(principal["budget_reserved"])) < Decimal(str(row["estimated_cost"])) or int(principal["active_concurrency"]) < int(reserved_usage["concurrent_jobs"]):
            raise RuntimeError("resource_control_accounting_counter_inconsistent")
        entitlement = json.loads(principal["entitlement"])
        created = datetime.fromisoformat(row["created_at"])
        for limit in entitlement["limits"]:
            dimension, window = limit["dimension"], limit["window"]
            amount = int(reserved_usage[dimension])
            if amount:
                quota_row = self.db._execute(
                    conn, """SELECT reserved FROM resource_control_quota_usage WHERE principal_id=? AND dimension=? AND "window"=? AND window_start=?""",
                    (principal_id, dimension, window, _window_start(created, Window(window))),
                ).fetchone()
                if quota_row is None or int(quota_row["reserved"]) < amount:
                    raise RuntimeError("resource_control_quota_reservation_inconsistent")
                self.db._execute(
                    conn, """UPDATE resource_control_quota_usage SET reserved=reserved-?
                             WHERE principal_id=? AND dimension=? AND "window"=? AND window_start=?""",
                    (amount, principal_id, dimension, window, _window_start(created, Window(window))),
                )
        self.db._execute(
            conn, """UPDATE resource_control_principals SET budget_reserved=?,active_concurrency=active_concurrency-?
                     WHERE principal_id=?""",
            (str(Decimal(str(principal["budget_reserved"])) - Decimal(str(row["estimated_cost"]))),
             int(reserved_usage["concurrent_jobs"]), principal_id),
        )
        self.db._execute(
            conn, "UPDATE resource_control_reservations SET status=? WHERE principal_id=? AND reservation_id=?",
            (status, principal_id, row["reservation_id"]),
        )

    def release_before_execution(self, principal_id: str, reservation_id: str) -> None:
        with self.db._transaction() as conn:
            self._locked_principal(conn, principal_id)
            row = self.db._execute(
                conn, "SELECT * FROM resource_control_reservations WHERE principal_id=? AND reservation_id=?" + (" FOR UPDATE" if self.db.backend == "postgres" else ""),
                (principal_id, reservation_id),
            ).fetchone()
            if row is None:
                return
            if row["status"] == "RESERVED":
                self._release_locked(conn, row, "RELEASED")
            elif row["status"] in ("EXECUTION_STARTED", "RECONCILIATION_REQUIRED"):
                self.db._execute(
                    conn, "UPDATE resource_control_reservations SET status='RECONCILIATION_REQUIRED' WHERE principal_id=? AND reservation_id=?",
                    (principal_id, reservation_id),
                )

    def mark_reconciliation_required(self, principal_id: str, reservation_id: str) -> None:
        with self.db._transaction() as conn:
            self._locked_principal(conn, principal_id)
            self.db._execute(
                conn, """UPDATE resource_control_reservations SET status='RECONCILIATION_REQUIRED'
                         WHERE principal_id=? AND reservation_id=? AND status='EXECUTION_STARTED'""",
                (principal_id, reservation_id),
            )

    def _recover_principal_locked(
        self, conn: Any, principal_id: str, now: datetime,
        counts: dict[str, int],
    ) -> None:
        # Lock order is always principal then reservation. This serializes
        # multiple recovery workers with admission, measurement and settlement.
        self._locked_principal(conn, principal_id)
        query = """SELECT * FROM resource_control_reservations
                   WHERE principal_id=? AND status IN ('RESERVED','EXECUTION_STARTED','MEASURED')
                   ORDER BY created_at"""
        if self.db.backend == "postgres":
            query += " FOR UPDATE"
        rows = self.db._execute(conn, query, (principal_id,)).fetchall()
        for row in rows:
            if row["status"] == "RESERVED" and datetime.fromisoformat(row["expires_at"]) <= now:
                self._release_locked(conn, row, "EXPIRED")
                counts["expired_reservations"] += 1
            elif row["status"] == "EXECUTION_STARTED" and datetime.fromisoformat(row["expires_at"]) <= now:
                self.db._execute(
                    conn, "UPDATE resource_control_reservations SET status='RECONCILIATION_REQUIRED' WHERE principal_id=? AND reservation_id=?",
                    (principal_id, row["reservation_id"]),
                )
                counts["reconciliation_required"] += 1
            elif row["status"] == "MEASURED":
                self._finalize_locked(conn, row)
                counts["finalized_measurements"] += 1

    def recover_principal(
        self, principal_id: str, *, now: datetime | None = None,
    ) -> dict[str, int]:
        counts = {"expired_reservations": 0, "reconciliation_required": 0, "finalized_measurements": 0}
        with self.db._transaction() as conn:
            self._recover_principal_locked(
                conn, principal_id, (now or datetime.now(timezone.utc)).astimezone(timezone.utc), counts,
            )
        return counts

    def recover(self) -> dict[str, int]:
        counts = {"expired_reservations": 0, "reconciliation_required": 0, "finalized_measurements": 0}
        with self.db._transaction() as conn:
            # Enumerate tenant IDs without locking, then lock each principal in
            # stable order and re-read its current reservation states.
            owners = self.db._execute(
                conn, """SELECT DISTINCT principal_id FROM resource_control_reservations
                         WHERE status IN ('RESERVED','EXECUTION_STARTED','MEASURED')
                         ORDER BY principal_id""",
            ).fetchall()
            now = datetime.now(timezone.utc)
            for owner_row in owners:
                self._recover_principal_locked(conn, str(owner_row["principal_id"]), now, counts)
        return counts

    def ledger(self, principal_id: str) -> tuple[dict[str, Any], ...]:
        if not isinstance(principal_id, str) or not principal_id.strip():
            raise ValueError("resource_control_principal_scope_required")
        with self.db._reader() as conn:
            rows = self.db._execute(
                conn, "SELECT payload,entry_hash FROM resource_control_usage_ledger WHERE principal_id=? ORDER BY sequence",
                (principal_id,),
            ).fetchall()
            return tuple(json.loads(row["payload"]) | {"entry_hash": row["entry_hash"]} for row in rows)

    def evidence(self, principal_id: str) -> tuple[dict[str, Any], ...]:
        if not isinstance(principal_id, str) or not principal_id.strip():
            raise ValueError("resource_control_principal_scope_required")
        with self.db._reader() as conn:
            rows = self.db._execute(
                conn, "SELECT payload FROM resource_control_evidence WHERE principal_id=? ORDER BY sequence",
                (principal_id,),
            ).fetchall()
            return tuple(json.loads(row["payload"]) for row in rows)

    def snapshot(self, principal_id: str) -> dict[str, Any]:
        with self.db._reader() as conn:
            principal = self.db._execute(conn, "SELECT * FROM resource_control_principals WHERE principal_id=?", (principal_id,)).fetchone()
            if principal is None:
                raise KeyError("resource_control_principal_not_found")
            ledger = self.db._execute(conn, "SELECT COUNT(*) AS n FROM resource_control_usage_ledger WHERE principal_id=?", (principal_id,)).fetchone()
            evidence = self.db._execute(conn, "SELECT COUNT(*) AS n FROM resource_control_evidence WHERE principal_id=?", (principal_id,)).fetchone()
            last = self.db._execute(conn, "SELECT evidence_hash FROM resource_control_evidence WHERE principal_id=? ORDER BY sequence DESC LIMIT 1", (principal_id,)).fetchone()
            hashes = self.db._execute(
                conn, "SELECT entry_hash FROM resource_control_usage_ledger WHERE principal_id=? ORDER BY sequence",
                (principal_id,),
            ).fetchall()
            quota_rows = self.db._execute(
                conn, """SELECT dimension,"window",window_start,used,reserved
                         FROM resource_control_quota_usage WHERE principal_id=?
                         ORDER BY dimension,"window",window_start""",
                (principal_id,),
            ).fetchall()
            return {
                "principals": [principal_id], "ledger_entries": int(ledger["n"]),
                "evidence_entries": int(evidence["n"]),
                "evidence_root": str(last["evidence_hash"]) if last else _ZERO_HASH,
                "ledger_hashes": [str(item["entry_hash"]) for item in hashes],
                "budget_committed": str(principal["budget_committed"]),
                "budget_reserved": str(principal["budget_reserved"]),
                "active_concurrency": int(principal["active_concurrency"]),
                "quota_usage": [
                    {
                        "dimension": item["dimension"], "window": item["window"],
                        "window_start": item["window_start"], "used": int(item["used"]),
                        "reserved": int(item["reserved"]),
                    }
                    for item in quota_rows
                ],
            }

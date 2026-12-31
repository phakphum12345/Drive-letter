from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator, Mapping


@dataclass(frozen=True)
class QueueTask:
    task_id: str
    research_id: str
    payload: Mapping[str, object]
    attempts: int = 0
    lease_id: str | None = None
    lease_until: str | None = None


@dataclass(frozen=True)
class QueueOutboxEvent:
    event_id: str
    event_type: str
    task_id: str
    occurred_at: str
    payload: Mapping[str, object]


class LeaseOwnershipError(RuntimeError):
    """Raised when a worker tries to mutate a task without its active lease."""


class DurableTaskQueue:
    """Durable queue boundary with expiring worker leases."""

    def __init__(self, path: Path, *, default_lease_seconds: int = 30) -> None:
        if default_lease_seconds < 1:
            raise ValueError("default_lease_seconds must be at least 1")
        self.path = path
        self.default_lease_seconds = default_lease_seconds
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute(
                """CREATE TABLE IF NOT EXISTS research_queue (
                    task_id TEXT PRIMARY KEY,
                    research_id TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'queued',
                    available_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    lease_id TEXT,
                    lease_until TEXT,
                    worker_id TEXT
                )"""
            )
            columns = {row[1] for row in db.execute("PRAGMA table_info(research_queue)")}
            for name, definition in (
                ("lease_id", "TEXT"),
                ("lease_until", "TEXT"),
                ("worker_id", "TEXT"),
            ):
                if name not in columns:
                    db.execute(f"ALTER TABLE research_queue ADD COLUMN {name} {definition}")
            db.execute("CREATE INDEX IF NOT EXISTS idx_research_queue_ready ON research_queue(status, available_at)")
            db.execute("CREATE INDEX IF NOT EXISTS idx_research_queue_lease ON research_queue(status, lease_until)")
            db.execute(
                """CREATE TABLE IF NOT EXISTS queue_outbox (
                    event_id TEXT PRIMARY KEY,
                    event_type TEXT NOT NULL,
                    task_id TEXT NOT NULL,
                    occurred_at TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    published INTEGER NOT NULL DEFAULT 0
                )"""
            )
            db.execute("CREATE INDEX IF NOT EXISTS idx_queue_outbox_pending ON queue_outbox(published, occurred_at)")

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """Open a short-lived SQLite connection with explicit transaction ownership."""
        db = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        try:
            yield db
        except BaseException:
            try:
                db.rollback()
            finally:
                db.close()
            raise
        else:
            try:
                db.commit()
            finally:
                db.close()

    def enqueue(self, task: QueueTask) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as db:
            db.execute(
                "INSERT INTO research_queue "
                "(task_id,research_id,payload,attempts,status,available_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (task.task_id, task.research_id, json.dumps(dict(task.payload), sort_keys=True), task.attempts, "queued", now, now),
            )
            self._append_outbox(db, "task.queued", task.task_id, now, {"research_id": task.research_id})

    def enqueue_once(self, task: QueueTask) -> bool:
        """Insert a deterministic task once; identical retries are idempotent."""
        now = datetime.now(timezone.utc).isoformat()
        payload = json.dumps(dict(task.payload), sort_keys=True)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute(
                "SELECT research_id,payload FROM research_queue WHERE task_id=?",
                (task.task_id,),
            ).fetchone()
            if existing is not None:
                if existing[0] != task.research_id or existing[1] != payload:
                    raise ValueError("queue_task_conflict")
                return False
            db.execute(
                "INSERT INTO research_queue "
                "(task_id,research_id,payload,attempts,status,available_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (task.task_id, task.research_id, payload, task.attempts, "queued", now, now),
            )
            self._append_outbox(db, "task.queued", task.task_id, now, {"research_id": task.research_id})
        return True

    def get_task(self, task_id: str) -> QueueTask | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT task_id,research_id,payload,attempts,lease_id,lease_until "
                "FROM research_queue WHERE task_id=?",
                (task_id,),
            ).fetchone()
        if row is None:
            return None
        return QueueTask(row[0], row[1], json.loads(row[2]), row[3], row[4], row[5])

    def task_status(self, task_id: str) -> str | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT status FROM research_queue WHERE task_id=?", (task_id,)
            ).fetchone()
        return str(row[0]) if row is not None else None

    def validate_lease(self, task_id: str, lease_id: str) -> bool:
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._connect() as db:
            row = db.execute(
                "SELECT 1 FROM research_queue "
                "WHERE task_id=? AND status='running' AND lease_id=? AND lease_until>?",
                (task_id, lease_id, now_iso),
            ).fetchone()
        return row is not None

    def claim_task(
        self,
        task_id: str,
        *,
        worker_id: str | None = None,
        lease_seconds: int | None = None,
    ) -> QueueTask | None:
        """Claim one named task atomically under the same lease fence as claim()."""
        lease_seconds = self.default_lease_seconds if lease_seconds is None else lease_seconds
        if lease_seconds < 1:
            raise ValueError("lease_seconds must be at least 1")
        now = datetime.now(timezone.utc)
        now_iso = now.isoformat()
        lease_until = (now + timedelta(seconds=lease_seconds)).isoformat()
        lease_id = uuid.uuid4().hex
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT task_id,research_id,payload,attempts FROM research_queue "
                "WHERE task_id=? AND status='queued' AND available_at<=?",
                (task_id, now_iso),
            ).fetchone()
            if row is None:
                return None
            db.execute(
                "UPDATE research_queue SET status='running', updated_at=?, lease_id=?, lease_until=?, worker_id=? WHERE task_id=?",
                (now_iso, lease_id, lease_until, worker_id, row[0]),
            )
            self._append_outbox(db, "task.started", row[0], now_iso, {"worker_id": worker_id or ""})
        return QueueTask(row[0], row[1], json.loads(row[2]), row[3], lease_id, lease_until)

    def quarantine_task(self, task_id: str, *, reason: str = "reconciliation_required") -> bool:
        """Stop redelivery of a task whose dispatch outcome is ambiguous."""
        if not reason.strip():
            raise ValueError("quarantine reason is required")
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT status FROM research_queue WHERE task_id=?", (task_id,)
            ).fetchone()
            if row is None:
                return False
            if row[0] in {"completed", "failed"}:
                return False
            db.execute(
                "UPDATE research_queue SET status='failed', updated_at=?, lease_id=NULL, "
                "lease_until=NULL, worker_id=NULL WHERE task_id=?",
                (now_iso, task_id),
            )
            self._append_outbox(
                db, "task.reconciliation_required", task_id, now_iso, {"reason": reason}
            )
        return True

    def claim(self, *, worker_id: str | None = None, lease_seconds: int | None = None) -> QueueTask | None:
        lease_seconds = self.default_lease_seconds if lease_seconds is None else lease_seconds
        if lease_seconds < 1:
            raise ValueError("lease_seconds must be at least 1")
        now = datetime.now(timezone.utc)
        now_iso = now.isoformat()
        lease_until = (now + timedelta(seconds=lease_seconds)).isoformat()
        lease_id = uuid.uuid4().hex
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT task_id,research_id,payload,attempts FROM research_queue "
                "WHERE status='queued' AND available_at<=? ORDER BY available_at LIMIT 1",
                (now_iso,),
            ).fetchone()
            if row is None:
                return None
            db.execute(
                "UPDATE research_queue SET status='running', updated_at=?, lease_id=?, lease_until=?, worker_id=? WHERE task_id=?",
                (now_iso, lease_id, lease_until, worker_id, row[0]),
            )
            self._append_outbox(db, "task.started", row[0], now_iso, {"worker_id": worker_id or ""})
        return QueueTask(row[0], row[1], json.loads(row[2]), row[3], lease_id, lease_until)

    def renew_lease(self, task_id: str, lease_id: str, *, lease_seconds: int | None = None) -> QueueTask:
        lease_seconds = self.default_lease_seconds if lease_seconds is None else lease_seconds
        if lease_seconds < 1:
            raise ValueError("lease_seconds must be at least 1")
        with self._connect() as db:
            # Serialize lease validation and renewal with reclaim/claim writers.
            # The expiry predicate is repeated in the UPDATE as the final fence.
            db.execute("BEGIN IMMEDIATE")
            now = datetime.now(timezone.utc)
            now_iso = now.isoformat()
            new_until = (now + timedelta(seconds=lease_seconds)).isoformat()
            row = db.execute(
                "SELECT task_id,research_id,payload,attempts FROM research_queue "
                "WHERE task_id=? AND status='running' AND lease_id=? AND lease_until>?",
                (task_id, lease_id, now_iso),
            ).fetchone()
            if row is None:
                raise LeaseOwnershipError("task is not owned by the supplied active lease")
            cursor = db.execute(
                "UPDATE research_queue SET lease_until=?, updated_at=? "
                "WHERE task_id=? AND status='running' AND lease_id=? AND lease_until>?",
                (new_until, now_iso, task_id, lease_id, now_iso),
            )
            if cursor.rowcount != 1:
                raise LeaseOwnershipError("task ownership changed before lease renewal")
        return QueueTask(row[0], row[1], json.loads(row[2]), row[3], lease_id, new_until)

    def ack(self, task_id: str, lease_id: str) -> None:
        self._set_status(task_id, "completed", lease_id)

    def retry(self, task_id: str, lease_id: str, *, delay_seconds: int = 0) -> None:
        with self._connect() as db:
            # BEGIN IMMEDIATE prevents lease reclaim/claim from interleaving
            # between the ownership check and the state/outbox transition.
            db.execute("BEGIN IMMEDIATE")
            now = datetime.now(timezone.utc)
            now_iso = now.isoformat()
            available_at = (now + timedelta(seconds=max(0, delay_seconds))).isoformat()
            cursor = db.execute(
                "UPDATE research_queue SET status='queued', attempts=attempts+1, "
                "available_at=?, updated_at=?, lease_id=NULL, lease_until=NULL, worker_id=NULL "
                "WHERE task_id=? AND status='running' AND lease_id=? AND lease_until>?",
                (available_at, now_iso, task_id, lease_id, now_iso),
            )
            if cursor.rowcount != 1:
                raise LeaseOwnershipError("task is not owned by the supplied active lease")
            self._append_outbox(
                db,
                "task.retry_scheduled",
                task_id,
                now_iso,
                {"delay_seconds": max(0, delay_seconds)},
            )

    def fail(self, task_id: str, lease_id: str) -> None:
        self._set_status(task_id, "failed", lease_id)

    def recover_expired_leases(self) -> int:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as db:
            cursor = db.execute(
                "UPDATE research_queue SET status='queued', available_at=?, updated_at=?, lease_id=NULL, lease_until=NULL, worker_id=NULL WHERE status='running' AND lease_until IS NOT NULL AND lease_until<=?",
                (now, now, now),
            )
            return cursor.rowcount

    def _assert_lease(self, task_id: str, lease_id: str, now: datetime) -> None:
        with self._connect() as db:
            row = db.execute(
                "SELECT lease_until FROM research_queue WHERE task_id=? AND status='running' AND lease_id=?",
                (task_id, lease_id),
            ).fetchone()
        if row is None or row[0] is None or row[0] <= now.isoformat():
            raise LeaseOwnershipError("task is not owned by the supplied active lease")

    def _set_status(self, task_id: str, status: str, lease_id: str) -> None:
        with self._connect() as db:
            # The status transition and its outbox event are one fenced
            # transaction; stale/expired leases cannot commit after a reclaim.
            db.execute("BEGIN IMMEDIATE")
            now_iso = datetime.now(timezone.utc).isoformat()
            cursor = db.execute(
                "UPDATE research_queue SET status=?, updated_at=?, lease_id=NULL, lease_until=NULL, worker_id=NULL "
                "WHERE task_id=? AND status='running' AND lease_id=? AND lease_until>?",
                (status, now_iso, task_id, lease_id, now_iso),
            )
            if cursor.rowcount != 1:
                raise LeaseOwnershipError("task is not owned by the supplied active lease")
            event_type = "task.succeeded" if status == "completed" else "task.failed"
            self._append_outbox(db, event_type, task_id, now_iso, {})

    def outbox_events(self, *, include_published: bool = False) -> list[QueueOutboxEvent]:
        query = "SELECT event_id,event_type,task_id,occurred_at,payload FROM queue_outbox"
        if not include_published:
            query += " WHERE published=0"
        query += " ORDER BY occurred_at, event_id"
        with self._connect() as db:
            rows = db.execute(query).fetchall()
        return [QueueOutboxEvent(row[0], row[1], row[2], row[3], json.loads(row[4])) for row in rows]

    def mark_outbox_published(self, event_id: str) -> None:
        with self._connect() as db:
            cursor = db.execute(
                "UPDATE queue_outbox SET published=1 WHERE event_id=? AND published=0",
                (event_id,),
            )
            if cursor.rowcount != 1:
                raise ValueError("outbox event does not exist or is already published")

    def publish_outbox(self, event_store: object, *, workflow_id: str, correlation_id: str) -> int:
        """Publish queued transitions to a durable event store and acknowledge them."""
        if not workflow_id.strip() or not correlation_id.strip():
            raise ValueError("workflow_id and correlation_id are required")
        published = 0
        for item in self.outbox_events():
            event_store.append(
                item.event_type,
                workflow_id=workflow_id,
                task_id=item.task_id,
                correlation_id=correlation_id,
                causation_id="queue",
                producer="queue-outbox",
                payload=dict(item.payload),
                event_id=item.event_id,
            )
            self.mark_outbox_published(item.event_id)
            published += 1
        return published

    def drain_outbox(
        self,
        event_store: object,
        *,
        workflow_id: str,
        correlation_id: str,
        max_events: int | None = None,
    ) -> dict[str, int]:
        """Process a bounded batch while leaving failed items pending."""
        if max_events is not None and max_events < 1:
            raise ValueError("max_events must be at least 1")
        published = 0
        failed = 0
        for item in self.outbox_events()[:max_events]:
            try:
                event_store.append(
                    item.event_type,
                    workflow_id=workflow_id,
                    task_id=item.task_id,
                    correlation_id=correlation_id,
                    causation_id="queue",
                    producer="queue-outbox",
                    payload=dict(item.payload),
                    event_id=item.event_id,
                )
                self.mark_outbox_published(item.event_id)
            except Exception:
                failed += 1
                continue
            published += 1
        return {"published": published, "failed": failed}

    @staticmethod
    def _append_outbox(
        db: sqlite3.Connection,
        event_type: str,
        task_id: str,
        occurred_at: str,
        payload: Mapping[str, object],
    ) -> None:
        db.execute(
            "INSERT INTO queue_outbox VALUES (?, ?, ?, ?, ?, 0)",
            (uuid.uuid4().hex, event_type, task_id, occurred_at, json.dumps(dict(payload), sort_keys=True)),
        )

    def close(self) -> None:
        return None

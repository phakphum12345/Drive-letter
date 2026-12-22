from __future__ import annotations

import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from pathlib import Path

from v3.research_os_v3 import queue as queue_module
from v3.research_os_v3.queue import DurableTaskQueue, LeaseOwnershipError, QueueTask


class QueueLeaseFencingTests(unittest.TestCase):
    def test_stale_lease_cannot_ack_retry_or_fail_after_reclaim(self):
        path = Path(self.id().replace(".", "_") + ".db")
        try:
            queue = DurableTaskQueue(path, default_lease_seconds=30)
            queue.enqueue(QueueTask("task-1", "research-1", {"value": 1}))
            first = queue.claim(worker_id="worker-a", lease_seconds=30)
            self.assertIsNotNone(first)
            self.assertIsNotNone(first.lease_id)

            with sqlite3.connect(path) as db:
                db.execute(
                    "UPDATE research_queue SET lease_until=? WHERE task_id=?",
                    ("2000-01-01T00:00:00+00:00", "task-1"),
                )

            self.assertEqual(1, queue.recover_expired_leases())
            second = queue.claim(worker_id="worker-b", lease_seconds=30)
            self.assertIsNotNone(second)
            self.assertNotEqual(first.lease_id, second.lease_id)

            for operation in (
                lambda: queue.ack("task-1", first.lease_id),
                lambda: queue.retry("task-1", first.lease_id),
                lambda: queue.fail("task-1", first.lease_id),
            ):
                with self.assertRaises(LeaseOwnershipError):
                    operation()

            queue.ack("task-1", second.lease_id)
        finally:
            path.unlink(missing_ok=True)

    def test_expired_lease_is_revalidated_after_waiting_for_writer_lock(self):
        operations = ("renew", "retry", "ack", "fail")
        for operation_name in operations:
            with self.subTest(operation=operation_name), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "queue.db"
                queue = DurableTaskQueue(path, default_lease_seconds=30)
                queue.enqueue(QueueTask("task-1", "research-1", {"value": 1}))
                claimed = queue.claim(worker_id="worker-a", lease_seconds=30)
                self.assertIsNotNone(claimed)
                lease_id = claimed.lease_id

                # Hold SQLite's writer reservation and make the lease expire
                # in an uncommitted transaction. The worker's read must not
                # validate the old snapshot and then commit after this write.
                locker = sqlite3.connect(path, timeout=5, isolation_level=None)
                locker.execute("BEGIN IMMEDIATE")
                locker.execute(
                    "UPDATE research_queue SET lease_until=? WHERE task_id=?",
                    ("2000-01-01T00:00:00+00:00", "task-1"),
                )

                worker_name = f"lease-transition-{operation_name}"
                connection_started = threading.Event()
                finished = threading.Event()
                outcome = {}
                original_connect = queue_module.sqlite3.connect

                def tracked_connect(*args, **kwargs):
                    if threading.current_thread().name == worker_name:
                        connection_started.set()
                    return original_connect(*args, **kwargs)

                def execute_transition():
                    try:
                        if operation_name == "renew":
                            outcome["value"] = queue.renew_lease(
                                "task-1", lease_id, lease_seconds=30
                            )
                        elif operation_name == "retry":
                            queue.retry("task-1", lease_id)
                        elif operation_name == "ack":
                            queue.ack("task-1", lease_id)
                        else:
                            queue.fail("task-1", lease_id)
                    except BaseException as exc:
                        outcome["error"] = exc
                    finally:
                        finished.set()

                worker = threading.Thread(
                    target=execute_transition,
                    name=worker_name,
                    daemon=True,
                )
                try:
                    with patch.object(
                        queue_module.sqlite3,
                        "connect",
                        side_effect=tracked_connect,
                    ):
                        worker.start()
                        self.assertTrue(connection_started.wait(timeout=2))
                        # Allow either the atomic writer-lock request or the
                        # legacy pre-check read to reach SQLite before release.
                        time.sleep(0.05)
                        locker.execute("COMMIT")
                        self.assertTrue(finished.wait(timeout=3))
                        worker.join(timeout=1)
                finally:
                    try:
                        locker.rollback()
                    finally:
                        locker.close()

                self.assertIsInstance(
                    outcome.get("error"),
                    LeaseOwnershipError,
                    "an expired lease must not renew, retry, ack or fail after waiting on a writer lock",
                )
                with sqlite3.connect(path) as db:
                    row = db.execute(
                        "SELECT status, lease_id, lease_until FROM research_queue WHERE task_id=?",
                        ("task-1",),
                    ).fetchone()
                    outbox_count = db.execute(
                        "SELECT COUNT(*) FROM queue_outbox"
                    ).fetchone()[0]
                self.assertEqual(row[0], "running")
                self.assertEqual(row[1], lease_id)
                self.assertEqual(row[2], "2000-01-01T00:00:00+00:00")
                self.assertEqual(
                    outbox_count,
                    2,
                    "a rejected stale transition must not append an outbox event",
                )

    def test_active_owner_can_renew_and_complete(self):
        path = Path(self.id().replace(".", "_") + ".db")
        try:
            queue = DurableTaskQueue(path, default_lease_seconds=30)
            queue.enqueue(QueueTask("task-1", "research-1", {"value": 1}))
            claimed = queue.claim(worker_id="worker-a", lease_seconds=30)
            self.assertIsNotNone(claimed)
            renewed = queue.renew_lease("task-1", claimed.lease_id, lease_seconds=30)
            self.assertEqual(claimed.lease_id, renewed.lease_id)
            queue.ack("task-1", renewed.lease_id)
        finally:
            path.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from threading import Lock

from .event_delivery import DurableEventDelivery, EventEnvelope, EventDeliveryOwnershipError
from .worker_pool import StatelessWorkerPool

class WorkerPoolTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.delivery = DurableEventDelivery(Path(self.tmp.name) / "events.db")
        for i in range(4):
            self.delivery.append(EventEnvelope(event_id=f"e{i}", event_type="task", occurred_at="2026-01-01T00:00:00+00:00", workflow_id="w", task_id=f"t{i}", correlation_id="c", causation_id="root", sequence=i, producer="test", payload={"i": i}))
            self.delivery.register_delivery(event_id=f"e{i}", consumer="runner", delivery_id=f"d{i}", idempotency_key=f"k{i}")
    def tearDown(self) -> None:
        self.tmp.cleanup()
    def test_concurrency_never_exceeds_limit(self) -> None:
        lock, active, peak = Lock(), 0, 0
        def handler(_delivery):
            nonlocal active, peak
            with lock:
                active += 1; peak = max(peak, active)
            time.sleep(0.03)
            with lock: active -= 1
        results = StatelessWorkerPool(self.delivery, concurrency=2, handler=handler).run_once([f"d{i}" for i in range(4)])
        self.assertEqual(sum(r.status == "acked" for r in results), 4)
        self.assertLessEqual(peak, 2)
    def test_failed_handler_is_not_acked(self) -> None:
        results = StatelessWorkerPool(self.delivery, concurrency=1, handler=lambda _: (_ for _ in ()).throw(RuntimeError("boom"))).run_once(["d0"])
        self.assertEqual(results[0].status, "failed")
        self.assertEqual(self.delivery.get_delivery("d0").status, "delivering")
    def test_duplicate_delivery_ids_only_execute_once(self) -> None:
        seen = []
        results = StatelessWorkerPool(
            self.delivery,
            concurrency=2,
            handler=lambda delivery: seen.append(delivery.event_id),
        ).run_once(["d0", "d0"])
        self.assertCountEqual(["acked", "not_claimed"], [result.status for result in results])
        self.assertEqual(["e0"], seen)
        self.assertEqual("acked", self.delivery.get_delivery("d0").status)

    def test_failed_delivery_is_reclaimed_after_expiry_and_stale_lease_cannot_ack(self) -> None:
        path = self.delivery.path
        first_claims = []

        def fail_after_claim(delivery):
            first_claims.append(delivery)
            raise RuntimeError("simulated worker crash")

        first_result = StatelessWorkerPool(
            self.delivery, concurrency=1, handler=fail_after_claim, worker_prefix="crashed"
        ).run_once(["d1"])
        self.assertEqual("failed", first_result[0].status)
        self.assertEqual("delivering", self.delivery.get_delivery("d1").status)
        self.assertIsNotNone(first_claims[0].lease_id)

        # Simulate elapsed durable lease time without sleeping or depending on a clock.
        with sqlite3.connect(path) as db:
            db.execute(
                "UPDATE deliveries SET lease_until=? WHERE delivery_id=?",
                ("2000-01-01T00:00:00+00:00", "d1"),
            )
            db.commit()

        completed = []
        stale_rejections = []

        def recover_and_probe_stale_lease(delivery):
            try:
                self.delivery.ack("d1", first_claims[0].lease_id)
            except EventDeliveryOwnershipError:
                stale_rejections.append(True)
            completed.append(delivery.event_id)

        second_result = StatelessWorkerPool(
            self.delivery, concurrency=1, handler=recover_and_probe_stale_lease,
            worker_prefix="recovered",
        ).run_once(["d1"])
        self.assertEqual("acked", second_result[0].status)
        self.assertEqual(["e1"], completed)
        self.assertEqual([True], stale_rejections, "old lease cannot ACK while the new lease is active")
        self.assertEqual("acked", self.delivery.get_delivery("d1").status)
        # Once the delivery is already ACKed, repeated ACKs are intentionally idempotent.
        self.delivery.ack("d1", first_claims[0].lease_id)

    def test_duplicate_ack_is_harmless(self) -> None:
        seen = []
        result = StatelessWorkerPool(self.delivery, concurrency=1, handler=lambda d: seen.append(d.event_id)).run_once(["d0"])
        self.assertEqual(result[0].status, "acked")
        self.assertEqual(seen, ["e0"])
        self.assertEqual(self.delivery.get_delivery("d0").status, "acked")

if __name__ == "__main__": unittest.main()

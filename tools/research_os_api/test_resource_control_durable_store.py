from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import os
import uuid
from decimal import Decimal
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from budgets import BudgetLimit
from cloud_local_store import CloudLocalStore
from resource_control_durable_store import DurableResourceControlStore, ResourceControlReplay
from resource_control_plane import ResourceControlPlane
from resource_governance import Entitlement, Limit, QuotaDimension, Usage, Window


class DurableResourceControlStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db_path = Path(self.temp.name) / "shared.sqlite3"
        self.cloud = CloudLocalStore(sqlite_path=self.db_path)
        self.addCleanup(self.cloud.close)
        self.store = DurableResourceControlStore(self.cloud)
        self._register("owner-a", request_limit=5, budget="5.00", concurrency=3)
        self._register("owner-b", request_limit=5, budget="5.00", concurrency=3)

    def _register(self, owner: str, *, request_limit: int, budget: str, concurrency: int) -> None:
        entitlement = Entitlement(
            "test",
            scopes=frozenset({"agent:run"}),
            limits=(
                Limit(QuotaDimension.REQUESTS, Window.HOUR, request_limit),
                Limit(QuotaDimension.TOKENS, Window.HOUR, 100),
            ),
            max_concurrency=concurrency,
        )
        self.store.register_principal(owner, entitlement, BudgetLimit("USD", Decimal(budget)))

    def _reserve(
        self, owner: str = "owner-a", *, key: str = "key-1",
        request_id: str = "request-1", requests: int = 1, tokens: int = 10,
        cost: str = "1.00", concurrent: int = 1,
    ) -> str:
        result = self.store.reserve(
            principal_id=owner,
            request_id=request_id,
            idempotency_key=key,
            usage=Usage(requests=requests, tokens=tokens, concurrent_jobs=concurrent),
            estimated_cost=Decimal(cost),
            currency="USD",
            scopes=frozenset({"agent:run"}),
        )
        return result["reservation_id"]

    def _measure(self, owner: str, reservation_id: str, *, tokens: int = 5, cost: str = "0.25") -> None:
        self.store.mark_execution_started(owner, reservation_id)
        self.store.save_measurement(
            owner, reservation_id,
            usage=Usage(requests=1, tokens=tokens),
            cost=Decimal(cost), currency="USD",
            provider="test-provider", model="test-model",
            result_digest="a" * 64,
        )

    def test_owner_isolation_for_reservations_ledger_and_evidence(self) -> None:
        first = self._reserve("owner-a", key="same-key", request_id="same-request")
        second = self._reserve("owner-b", key="same-key", request_id="same-request")
        self._measure("owner-a", first)
        self._measure("owner-b", second)
        self.store.finalize("owner-a", first)
        self.store.finalize("owner-b", second)

        self.assertEqual(1, len(self.store.ledger("owner-a")))
        self.assertEqual(1, len(self.store.ledger("owner-b")))
        self.assertEqual(1, len(self.store.evidence("owner-a")))
        self.assertEqual(1, len(self.store.evidence("owner-b")))
        self.assertEqual("owner-a", self.store.ledger("owner-a")[0]["principal_id"])
        self.assertEqual("owner-b", self.store.evidence("owner-b")[0]["principal_id"])

    def test_resource_control_plane_requires_owner_scope_for_multi_principal_projections(self) -> None:
        first = self._reserve("owner-a", key="plane-a", request_id="plane-a-request")
        second = self._reserve("owner-b", key="plane-b", request_id="plane-b-request")
        self._measure("owner-a", first)
        self._measure("owner-b", second)
        self.store.finalize("owner-a", first)
        self.store.finalize("owner-b", second)

        plane = ResourceControlPlane(durable_store=self.store)
        entitlement = Entitlement(
            "test", scopes=frozenset({"agent:run"}),
            limits=(
                Limit(QuotaDimension.REQUESTS, Window.HOUR, 5),
                Limit(QuotaDimension.TOKENS, Window.HOUR, 100),
            ),
            max_concurrency=3,
        )
        plane.register_principal("owner-a", entitlement, BudgetLimit("USD", Decimal("5.00")))
        plane.register_principal("owner-b", entitlement, BudgetLimit("USD", Decimal("5.00")))

        with self.assertRaisesRegex(PermissionError, "principal_scope_required"):
            plane.ledger()
        with self.assertRaisesRegex(PermissionError, "principal_scope_required"):
            plane.evidence()
        self.assertEqual(["owner-a"], [item.principal_id for item in plane.ledger("owner-a")])
        self.assertEqual(["owner-b"], [item["principal_id"] for item in plane.evidence("owner-b")])

    def test_concurrent_reservations_cannot_oversubscribe_quota_or_budget(self) -> None:
        self._register("owner-a", request_limit=1, budget="1.00", concurrency=1)

        def attempt(index: int):
            try:
                return self._reserve("owner-a", key=f"parallel-{index}", request_id=f"req-{index}", cost="1.00")
            except PermissionError:
                return None

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(attempt, range(8)))
        accepted = [item for item in results if item]
        self.assertEqual(1, len(accepted))
        snapshot = self.store.snapshot("owner-a")
        self.assertEqual("1.00", snapshot["budget_reserved"])
        self.assertEqual(1, snapshot["active_concurrency"])

    def test_idempotency_replay_and_conflicting_intent_never_dispatch_again(self) -> None:
        self._reserve(key="stable-key")
        with self.assertRaises(ResourceControlReplay):
            self._reserve(key="stable-key")
        with self.assertRaisesRegex(ValueError, "idempotency_conflict"):
            self._reserve(key="stable-key", request_id="different-request", tokens=11)

    def test_failure_injection_rolls_back_accounting_ledger_and_evidence_atomically(self) -> None:
        for stage in (
            "after_accounting_updates",
            "after_ledger_insert",
            "after_evidence_insert",
            "before_transaction_commit",
        ):
            with self.subTest(stage=stage):
                reservation = self._reserve(key=f"failure-{stage}", request_id=f"request-{stage}")
                self._measure("owner-a", reservation)
                before = self.store.snapshot("owner-a")
                original = self.store._failure_point

                def fail(point: str, expected: str = stage) -> None:
                    if point == expected:
                        raise OSError("injected_resource_control_commit_failure")
                    original(point)

                with patch.object(self.store, "_failure_point", side_effect=fail):
                    with self.assertRaisesRegex(OSError, "injected_resource_control_commit_failure"):
                        self.store.finalize("owner-a", reservation)

                after = self.store.snapshot("owner-a")
                self.assertEqual(before["budget_committed"], after["budget_committed"])
                self.assertEqual(before["budget_reserved"], after["budget_reserved"])
                self.assertEqual(before["ledger_entries"], after["ledger_entries"])
                self.assertEqual(before["evidence_entries"], after["evidence_entries"])
                self.assertEqual(before["quota_usage"], after["quota_usage"])
                self.assertEqual(before["active_concurrency"], after["active_concurrency"])
                self.assertEqual(0, after["ledger_entries"] - before["ledger_entries"])
                self.assertEqual(0, after["evidence_entries"] - before["evidence_entries"])
                self.assertEqual("MEASURED", self._reservation_status("owner-a", reservation))

                recovered = self.store.recover()
                self.assertEqual(1, recovered["finalized_measurements"])
                self.assertEqual("FINALIZED", self._reservation_status("owner-a", reservation))
                self.assertEqual(before["ledger_entries"] + 1, self.store.snapshot("owner-a")["ledger_entries"])

    def test_failure_during_reservation_rolls_back_quota_budget_and_concurrency(self) -> None:
        with patch.object(self.store, "_failure_point", side_effect=OSError("injected_reserve_failure")):
            with self.assertRaisesRegex(OSError, "injected_reserve_failure"):
                self._reserve(key="failed-reservation")
        snapshot = self.store.snapshot("owner-a")
        self.assertEqual("0", snapshot["budget_reserved"])
        self.assertEqual(0, snapshot["active_concurrency"])
        retry = self._reserve(key="failed-reservation")
        self.assertTrue(retry.startswith("rcres_"))

    def test_restart_finalizes_measured_execution_exactly_once(self) -> None:
        self._register("owner-a", request_limit=1, budget="5.00", concurrency=3)
        reservation = self._reserve(key="restart-measured")
        self._measure("owner-a", reservation)
        self.cloud.close()

        reopened_cloud = CloudLocalStore(sqlite_path=self.db_path)
        reopened = DurableResourceControlStore(reopened_cloud)
        self.addCleanup(reopened_cloud.close)
        self.assertEqual("FINALIZED", self._reservation_status_with(reopened_cloud, "owner-a", reservation))
        self.assertEqual(1, len(reopened.ledger("owner-a")))
        self.assertEqual(1, len(reopened.evidence("owner-a")))
        snapshot = reopened.snapshot("owner-a")
        self.assertEqual("0.00", snapshot["budget_reserved"])
        self.assertEqual("0.25", snapshot["budget_committed"])
        self.assertEqual(0, snapshot["active_concurrency"])
        with self.assertRaises(PermissionError):
            reopened.reserve(
                principal_id="owner-a", request_id="after-restart", idempotency_key="after-restart",
                usage=Usage(requests=1, tokens=10, concurrent_jobs=1),
                estimated_cost=Decimal("1.00"), currency="USD", scopes=frozenset({"agent:run"}),
            )
        self.assertEqual(0, reopened.recover()["finalized_measurements"])

    def test_concurrent_recovery_finalizes_one_measured_record_once(self) -> None:
        reservation = self._reserve(key="concurrent-recovery")
        second_cloud = CloudLocalStore(sqlite_path=self.db_path)
        second_store = DurableResourceControlStore(second_cloud)
        self.addCleanup(second_cloud.close)
        self._measure("owner-a", reservation)

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda store: store.recover(), (self.store, second_store)))

        self.assertEqual(1, sum(item["finalized_measurements"] for item in outcomes))
        self.assertEqual(1, len(self.store.ledger("owner-a")))
        self.assertEqual(1, len(self.store.evidence("owner-a")))
        self.assertEqual("FINALIZED", self._reservation_status("owner-a", reservation))

    def test_recovery_does_not_quarantine_an_unexpired_provider_execution(self) -> None:
        reservation = self._reserve(key="active-execution-lease")
        self.store.mark_execution_started("owner-a", reservation)
        recovered = self.store.recover()
        self.assertEqual(0, recovered["reconciliation_required"])
        self.assertEqual("EXECUTION_STARTED", self._reservation_status("owner-a", reservation))
        self.assertEqual("1.00", self.store.snapshot("owner-a")["budget_reserved"])
        with self.assertRaises(ResourceControlReplay):
            self._reserve(key="active-execution-lease")

    def test_new_admission_quarantines_expired_unknown_execution_and_keeps_capacity_held(self) -> None:
        # Fill the budget with the unknown in-flight execution so a second
        # admission is denied while reconciliation deliberately retains capacity.
        self._register("owner-a", request_limit=5, budget="1.00", concurrency=3)
        reservation = self._reserve(key="expired-active-execution")
        self.store.mark_execution_started("owner-a", reservation)
        with self.cloud._transaction() as conn:
            self.cloud._execute(
                conn, "UPDATE resource_control_reservations SET expires_at=? WHERE principal_id=? AND reservation_id=?",
                ("2000-01-01T00:00:00+00:00", "owner-a", reservation),
            )
        with self.assertRaises(PermissionError):
            self._reserve(key="different-request-after-expiry", request_id="new-request")
        self.assertEqual("RECONCILIATION_REQUIRED", self._reservation_status("owner-a", reservation))
        self.assertEqual("1.00", self.store.snapshot("owner-a")["budget_reserved"])

    def test_restart_quarantines_unknown_provider_outcome_without_replay(self) -> None:
        reservation = self._reserve(key="restart-unknown")
        self.store.mark_execution_started("owner-a", reservation)
        with self.cloud._transaction() as conn:
            self.cloud._execute(
                conn, "UPDATE resource_control_reservations SET expires_at=? WHERE principal_id=? AND reservation_id=?",
                ("2000-01-01T00:00:00+00:00", "owner-a", reservation),
            )
        self.cloud.close()

        reopened_cloud = CloudLocalStore(sqlite_path=self.db_path)
        reopened = DurableResourceControlStore(reopened_cloud)
        self.addCleanup(reopened_cloud.close)
        self.assertEqual("RECONCILIATION_REQUIRED", self._reservation_status_with(reopened_cloud, "owner-a", reservation))
        self.assertEqual("1.00", reopened.snapshot("owner-a")["budget_reserved"])
        with self.assertRaises(ResourceControlReplay):
            reopened.reserve(
                principal_id="owner-a", request_id="request-1", idempotency_key="restart-unknown",
                usage=Usage(requests=1, tokens=10, concurrent_jobs=1),
                estimated_cost=Decimal("1.00"), currency="USD", scopes=frozenset({"agent:run"}),
            )

    def test_pre_execution_release_is_safe_and_releases_all_reserved_dimensions(self) -> None:
        reservation = self._reserve(key="safe-release")
        self.store.release_before_execution("owner-a", reservation)
        snapshot = self.store.snapshot("owner-a")
        self.assertEqual("0.00", snapshot["budget_reserved"])
        self.assertEqual(0, snapshot["active_concurrency"])
        self.assertEqual("RELEASED", self._reservation_status("owner-a", reservation))

    def _reservation_status(self, owner: str, reservation_id: str) -> str:
        return self._reservation_status_with(self.cloud, owner, reservation_id)

    @staticmethod
    def _reservation_status_with(cloud: CloudLocalStore, owner: str, reservation_id: str) -> str:
        with cloud._reader() as conn:
            row = cloud._execute(
                conn, "SELECT status FROM resource_control_reservations WHERE principal_id=? AND reservation_id=?",
                (owner, reservation_id),
            ).fetchone()
            return str(row["status"])


@unittest.skipUnless(
    os.getenv("RESEARCH_OS_TEST_POSTGRES_URL"),
    "disposable PostgreSQL integration database is not configured",
)
class DurableResourceControlPostgresTests(unittest.TestCase):
    def setUp(self) -> None:
        self.database_url = os.environ["RESEARCH_OS_TEST_POSTGRES_URL"]
        self.owner = "resource-control-pg-" + uuid.uuid4().hex
        self.cloud = CloudLocalStore(database_url=self.database_url)
        self.store = DurableResourceControlStore(self.cloud)
        entitlement = Entitlement(
            "postgres-test",
            scopes=frozenset({"agent:run"}),
            limits=(
                Limit(QuotaDimension.REQUESTS, Window.HOUR, 1),
                Limit(QuotaDimension.TOKENS, Window.HOUR, 100),
            ),
            max_concurrency=1,
        )
        self.store.register_principal(
            self.owner, entitlement, BudgetLimit("USD", Decimal("1.00"))
        )

    def tearDown(self) -> None:
        if self.cloud is not None:
            self.cloud.close()

    def _reserve(self, key: str, request_id: str) -> str:
        return self.store.reserve(
            principal_id=self.owner,
            request_id=request_id,
            idempotency_key=key,
            usage=Usage(requests=1, tokens=10, concurrent_jobs=1),
            estimated_cost=Decimal("1.00"),
            currency="USD",
            scopes=frozenset({"agent:run"}),
        )["reservation_id"]

    def _measure(self, reservation_id: str) -> None:
        self.store.mark_execution_started(self.owner, reservation_id)
        self.store.save_measurement(
            self.owner, reservation_id,
            usage=Usage(requests=1, tokens=5),
            cost=Decimal("0.25"), currency="USD",
            provider="postgres-test", model="test-model",
            result_digest="b" * 64,
        )

    def test_postgres_concurrent_reservations_have_one_quota_budget_winner(self) -> None:
        import threading
        from concurrent.futures import ThreadPoolExecutor

        barrier = threading.Barrier(6)

        def attempt(index: int):
            barrier.wait(timeout=10)
            try:
                return self._reserve(f"parallel-{index}", f"request-{index}")
            except PermissionError:
                return None

        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(attempt, range(6)))
        self.assertEqual(1, len([item for item in results if item]))
        snapshot = self.store.snapshot(self.owner)
        self.assertEqual("1.00", snapshot["budget_reserved"])
        self.assertEqual(1, snapshot["active_concurrency"])

    def test_postgres_failure_after_evidence_insert_rolls_back_and_recovers_measured_work(self) -> None:
        reservation = self._reserve("failure-recovery", "failure-request")
        self._measure(reservation)
        original = self.store._failure_point

        def fail(stage: str) -> None:
            if stage == "after_evidence_insert":
                raise OSError("injected_postgres_settlement_failure")
            original(stage)

        with patch.object(self.store, "_failure_point", side_effect=fail):
            with self.assertRaisesRegex(OSError, "injected_postgres_settlement_failure"):
                self.store.finalize(self.owner, reservation)

        snapshot = self.store.snapshot(self.owner)
        self.assertEqual("0", snapshot["budget_committed"])
        self.assertEqual("1.00", snapshot["budget_reserved"])
        self.assertEqual(0, snapshot["ledger_entries"])
        self.assertEqual(0, snapshot["evidence_entries"])

        recovered = self.store.recover()
        self.assertEqual(1, recovered["finalized_measurements"])
        self.assertEqual(1, len(self.store.ledger(self.owner)))
        self.assertEqual(1, len(self.store.evidence(self.owner)))
        self.assertEqual("0.25", self.store.snapshot(self.owner)["budget_committed"])

    def test_postgres_concurrent_recovery_finalizes_one_measured_record_once(self) -> None:
        from concurrent.futures import ThreadPoolExecutor

        reservation = self._reserve("parallel-recovery", "parallel-recovery-request")
        second_cloud = CloudLocalStore(database_url=self.database_url)
        second_store = DurableResourceControlStore(second_cloud)
        self.addCleanup(second_cloud.close)
        self._measure(reservation)

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda store: store.recover(), (self.store, second_store)))

        self.assertEqual(1, sum(item["finalized_measurements"] for item in outcomes))
        self.assertEqual(1, len(self.store.ledger(self.owner)))
        self.assertEqual(1, len(self.store.evidence(self.owner)))

    def test_postgres_restart_quarantines_expired_unknown_provider_outcome(self) -> None:
        reservation = self._reserve("unknown-expired", "unknown-expired-request")
        self.store.mark_execution_started(self.owner, reservation)
        with self.cloud._transaction() as conn:
            self.cloud._execute(
                conn, "UPDATE resource_control_reservations SET expires_at=? WHERE principal_id=? AND reservation_id=?",
                ("2000-01-01T00:00:00+00:00", self.owner, reservation),
            )
        self.assertEqual(1, self.store.recover()["reconciliation_required"])
        with self.assertRaises(ResourceControlReplay):
            self._reserve("unknown-expired", "unknown-expired-request")

    def test_postgres_restart_recovers_measured_record_once(self) -> None:
        reservation = self._reserve("restart-recovery", "restart-request")
        self._measure(reservation)
        self.cloud.close()
        self.cloud = None

        reopened = CloudLocalStore(database_url=self.database_url)
        recovered_store = DurableResourceControlStore(reopened)
        self.addCleanup(reopened.close)
        self.assertEqual(1, len(recovered_store.ledger(self.owner)))
        self.assertEqual(1, len(recovered_store.evidence(self.owner)))
        self.assertEqual(0, recovered_store.recover()["finalized_measurements"])
        snapshot = recovered_store.snapshot(self.owner)
        self.assertEqual("0.25", snapshot["budget_committed"])
        self.assertEqual("0.00", snapshot["budget_reserved"])


if __name__ == "__main__":
    unittest.main()

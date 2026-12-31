"""Adversarial tests for owner-scoped quota policy administration."""
from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

try:
    from tools.research_os_api.api_platform.management_http import ManagementHTTP
    from tools.research_os_api.api_platform.management_service import JsonManagementStore
    from tools.research_os_api.api_platform.quota_admin import (
        QuotaAdminError, QuotaPolicyAdmin,
    )
    from tools.research_os_api.resource_governance import (
        Decision, Entitlement, Limit, QuotaDimension, ResourceGovernance, Usage, Window,
    )
except ImportError:  # pragma: no cover - direct unittest discovery
    from api_platform.management_http import ManagementHTTP
    from api_platform.management_service import JsonManagementStore
    from api_platform.quota_admin import QuotaAdminError, QuotaPolicyAdmin
    from resource_governance import (
        Decision, Entitlement, Limit, QuotaDimension, ResourceGovernance, Usage, Window,
    )


NOW = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)


def policy_limits(amount=10, burst=2):
    return [
        {"dimension": "requests", "window": "day", "amount": amount, "burst": burst},
        {"dimension": "tokens", "window": "day", "amount": 1000, "burst": 0},
    ]


class QuotaPolicyAdminTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = JsonManagementStore(Path(self.tmp.name) / "management.json")
        self.governance = ResourceGovernance()
        self.admin = QuotaPolicyAdmin(self.governance, self.store)

    def test_create_enforces_canonical_governance_and_audits_scope(self):
        policy = self.admin.create(
            "owner-1", "pol-1", "project-1", "principal-1", policy_limits()
        )
        self.assertEqual(policy["version"], 1)
        self.assertEqual(policy["owner_id"], "owner-1")
        self.assertEqual(self.governance.evaluate(
            "principal-1", Usage(requests=12), now=NOW).decision, Decision.ALLOW
        )
        self.assertEqual(self.governance.evaluate(
            "principal-1", Usage(requests=13), now=NOW).decision, Decision.DENY
        )
        audit = self.store.audit()
        self.assertEqual(len(audit), 1)
        self.assertEqual(audit[0]["actor"], "owner-1")
        self.assertEqual(audit[0]["details"]["scope"]["project_id"], "project-1")
        self.assertIsNone(audit[0]["details"]["before_version"])
        self.assertEqual(audit[0]["details"]["after_version"], 1)
        self.assertNotIn("secret", json.dumps(audit).lower())

    def test_rejects_ambiguous_units_unbounded_and_bad_values(self):
        bad = [
            [{"dimension": "widgets", "window": "day", "amount": 1}],
            [{"dimension": "requests", "window": "fortnight", "amount": 1}],
            [{"dimension": "requests", "window": "day", "amount": -1}],
            [{"dimension": "requests", "window": "day", "amount": True}],
            [{"dimension": "requests", "window": "day", "amount": 10**12 + 1}],
            [{"dimension": "requests", "window": "day", "amount": 1, "burst": 10**12 + 1}],
            [
                {"dimension": "requests", "window": "day", "amount": 1},
                {"dimension": "requests", "window": "day", "amount": 2},
            ],
            [],
        ]
        for limits in bad:
            with self.subTest(limits=limits):
                with self.assertRaises(QuotaAdminError):
                    self.admin.create("owner-1", "pol-bad", "project-1", "principal-1", limits)
        self.assertEqual([], self.admin.list("owner-1"))
        self.assertEqual([], self.store.audit())

    def test_update_versions_preserves_admitted_usage_and_rejects_wrong_version(self):
        self.admin.create("owner-1", "pol-1", "project-1", "principal-1", policy_limits(amount=10, burst=0))
        reservation = self.governance.reserve("principal-1", Usage(requests=4), now=NOW)
        self.governance.commit(reservation.reservation_id, actual=Usage(requests=4), now=NOW)
        updated = self.admin.update(
            "owner-1", "pol-1", "project-1", 1, policy_limits(amount=2, burst=0)
        )
        self.assertEqual(updated["version"], 2)
        snapshot = self.governance.snapshot("principal-1", now=NOW)
        self.assertEqual(snapshot["requests:day:used"], 4)
        self.assertEqual(self.governance.evaluate(
            "principal-1", Usage(requests=1), now=NOW).decision, Decision.DENY
        )
        with self.assertRaises(QuotaAdminError) as caught:
            self.admin.update("owner-1", "pol-1", "project-1", 1, policy_limits())
        self.assertEqual(caught.exception.code, "VERSION_CONFLICT")
        audit = self.store.audit()
        self.assertEqual(audit[-1]["details"]["before_version"], 1)
        self.assertEqual(audit[-1]["details"]["after_version"], 2)

    def test_cross_owner_and_cross_project_access_is_denied(self):
        self.admin.create("owner-1", "pol-1", "project-1", "principal-1", policy_limits())
        for action in (
            lambda: self.admin.get("owner-2", "pol-1"),
            lambda: self.admin.get("owner-1", "pol-1", project_id="project-2"),
            lambda: self.admin.update("owner-2", "pol-1", "project-1", 1, policy_limits()),
            lambda: self.admin.update("owner-1", "pol-1", "project-2", 1, policy_limits()),
        ):
            with self.assertRaises(QuotaAdminError) as caught:
                action()
            self.assertEqual(caught.exception.code, "SCOPE_DENIED")
        self.assertEqual([], self.admin.list("owner-2"))
        self.assertEqual(1, self.admin.get("owner-1", "pol-1")["version"])

    def test_http_requires_owner_and_derives_actor_without_caller_owner(self):
        http = ManagementHTTP(object(), lambda headers: headers.get("principal"), quota_admin=self.admin)
        owner = {"principal": {"user_id": "owner-1", "role": "OWNER"}}
        user = {"principal": {"user_id": "user-1", "role": "USER"}}
        status, payload = http.dispatch("POST", "/platform/v1/quota-policies", user, {
            "policy_id": "pol-1", "project_id": "project-1", "principal_id": "principal-1",
            "limits": policy_limits(),
        })
        self.assertEqual(403, status)
        status, payload = http.dispatch("POST", "/platform/v1/quota-policies", owner, {
            "owner_id": "owner-2", "policy_id": "pol-1", "project_id": "project-1",
            "principal_id": "principal-1", "limits": policy_limits(),
        })
        self.assertEqual(403, status)
        status, payload = http.dispatch("POST", "/platform/v1/quota-policies", owner, {
            "policy_id": "pol-1", "project_id": "project-1", "principal_id": "principal-1",
            "limits": policy_limits(),
        })
        self.assertEqual(201, status)
        self.assertEqual(payload["owner_id"], "owner-1")
        status, payload = http.dispatch("GET", "/platform/v1/quota-policies/pol-1", owner)
        self.assertEqual(200, status)
        status, payload = http.dispatch("PATCH", "/platform/v1/quota-policies/pol-1", owner, {
            "project_id": "project-1", "expected_version": 1, "limits": policy_limits(amount=5),
        })
        self.assertEqual(200, status)
        self.assertEqual(payload["version"], 2)
        status, payload = http.dispatch("GET", "/platform/v1/quota-policies?limit=101", owner)
        self.assertEqual(422, status)

    def test_clock_window_and_burst_are_deterministic(self):
        self.admin.create("owner-1", "pol-1", "project-1", "principal-1",
                          [{"dimension": "requests", "window": "minute", "amount": 2, "burst": 1}])
        reservation = self.governance.reserve(
            "principal-1", Usage(requests=3), now=NOW)
        self.assertTrue(reservation.reservation_id)
        self.assertIs(self.governance.evaluate(
            "principal-1", Usage(requests=1), now=NOW).decision, Decision.DENY)
        self.governance.commit(reservation.reservation_id, actual=Usage(requests=3), now=NOW)
        later = NOW.replace(minute=1)
        self.assertIs(self.governance.evaluate(
            "principal-1", Usage(requests=3), now=later).decision, Decision.ALLOW)

    def test_resource_governance_update_preserves_admitted_usage(self):
        self.governance.register("principal-1", self._entitlement(10))
        reservation = self.governance.reserve("principal-1", Usage(requests=3), now=NOW)
        self.governance.commit(reservation.reservation_id, actual=Usage(requests=3), now=NOW)
        self.governance.update_entitlement("principal-1", self._entitlement(2))
        self.assertEqual(self.governance.snapshot("principal-1", now=NOW)["requests:day:used"], 3)
        self.assertIs(self.governance.evaluate(
            "principal-1", Usage(requests=1), now=NOW).decision, Decision.DENY)

    @staticmethod
    def _entitlement(amount):
        return Entitlement(tier="test", limits=(Limit(QuotaDimension.REQUESTS, Window.DAY, amount),))


if __name__ == "__main__":
    unittest.main()

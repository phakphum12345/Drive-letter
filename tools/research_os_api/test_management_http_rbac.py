from __future__ import annotations

import unittest


try:
    from .api_platform.management_http import ManagementHTTP
except ImportError:  # pragma: no cover - direct unittest discovery
    from api_platform.management_http import ManagementHTTP


class _Store:
    def audit(self):
        return [{
            "actor": "owner-1",
            "action": "create",
            "resource": "projects",
            "identifier": "project-1",
            "outcome": "success",
            "timestamp": "2026-12-28T10:00:00Z",
            "payload": {"private": "must-not-be-returned"},
            "token": "must-not-be-returned",
        }]


class _Service:
    def __init__(self):
        self.store = _Store()
        self.calls = []

    def list(self, resource):
        self.calls.append(("list", resource))
        return [{"id": "sample"}]

    def get(self, resource, identifier):
        self.calls.append(("get", resource, identifier))
        return {"id": identifier}


class ManagementHTTPAuthorizationTests(unittest.TestCase):
    def setUp(self):
        self.service = _Service()
        self.http = ManagementHTTP(self.service, lambda headers: headers.get("principal"))

    def test_unauthenticated_management_access_is_denied(self):
        status, payload = self.http.dispatch("GET", "/platform/v1/projects", {})
        self.assertEqual(401, status)
        self.assertEqual("invalid_session", payload["error"])
        self.assertEqual([], self.service.calls)

    def test_non_owner_cannot_read_or_mutate_management_resources(self):
        headers = {"principal": {"user_id": "user-1", "role": "USER"}}
        for method, path, body in (
            ("GET", "/platform/v1/", {}),
            ("GET", "/platform/v1/projects", {}),
            ("POST", "/platform/v1/projects", {"project_id": "x"}),
            ("PATCH", "/platform/v1/projects/x", {"name": "changed"}),
        ):
            status, payload = self.http.dispatch(method, path, headers, body)
            self.assertEqual(403, status)
            self.assertEqual("owner_required", payload["error"])
        self.assertEqual([], self.service.calls)

    def test_usage_and_cost_views_do_not_claim_empty_projection_is_ready(self):
        headers = {"principal": {"user_id": "owner-1", "role": "OWNER"}}
        for path in ("/platform/v1/usage", "/platform/v1/costs"):
            with self.subTest(path=path):
                status, payload = self.http.dispatch("GET", path, headers)
                self.assertEqual(503, status)
                self.assertEqual("NOT_CONFIGURED", payload["status"])
                self.assertEqual("runtime_ledger_projection_unavailable", payload["error"])
                self.assertEqual([], payload["items"])
        self.assertEqual([], self.service.calls)

    def test_owner_can_read_management_inventory_and_audit(self):
        headers = {"principal": {"user_id": "owner-1", "email": "owner@example.test", "role": "OWNER"}}
        status, projects = self.http.dispatch("GET", "/platform/v1/projects", headers)
        self.assertEqual(200, status)
        self.assertEqual(1, projects["count"])
        status, audit = self.http.dispatch("GET", "/platform/v1/audit", headers)
        self.assertEqual(200, status)
        self.assertEqual(1, audit["count"])


    def test_audit_is_owner_actor_scoped_and_redacts_unapproved_fields(self):
        self.service.store.audit = lambda: [
            {
                "actor": "owner-1", "resource": "projects", "identifier": "p-1",
                "action": "create", "outcome": "success",
                "timestamp": "2026-12-28T10:00:00Z",
                "payload": {"secret": "never-return"}, "token": "never-return",
            },
            {
                "actor": "owner-2", "resource": "projects", "identifier": "p-2",
                "action": "delete", "outcome": "success",
                "timestamp": "2026-12-28T10:01:00Z",
            },
        ]
        headers = {"principal": {"user_id": "owner-1", "role": "OWNER"}}
        status, result = self.http.dispatch("GET", "/platform/v1/audit", headers)
        self.assertEqual(200, status)
        self.assertEqual(1, result["count"])
        self.assertEqual("owner-1", result["items"][0]["actor"])
        self.assertNotIn("payload", result["items"][0])
        self.assertNotIn("token", result["items"][0])
        self.assertNotIn("secret", str(result))

    def test_audit_filters_and_keyset_cursor_are_bounded_and_stable(self):
        self.service.store.audit = lambda: [
            {"actor": "owner-1", "resource": "projects", "identifier": "p-1",
             "action": "create", "outcome": "success", "timestamp": "2026-12-28T10:00:00Z"},
            {"actor": "owner-1", "resource": "projects", "identifier": "p-2",
             "action": "update", "outcome": "success", "timestamp": "2026-12-28T10:01:00Z"},
            {"actor": "owner-1", "resource": "apis", "identifier": "a-1",
             "action": "create", "outcome": "success", "timestamp": "2026-12-28T10:02:00Z"},
            {"actor": "owner-2", "resource": "projects", "identifier": "p-3",
             "action": "create", "outcome": "success", "timestamp": "2026-12-28T10:03:00Z"},
        ]
        headers = {"principal": {"user_id": "owner-1", "role": "OWNER"}}
        status, first = self.http.dispatch(
            "GET", "/platform/v1/audit?resource=projects&limit=1", headers
        )
        self.assertEqual(200, status)
        self.assertEqual("p-1", first["items"][0]["identifier"])
        self.assertTrue(first["next_cursor"])
        status, second = self.http.dispatch(
            "GET", "/platform/v1/audit?resource=projects&limit=1&cursor=" + first["next_cursor"],
            headers,
        )
        self.assertEqual(200, status)
        self.assertEqual("p-2", second["items"][0]["identifier"])
        self.assertIsNone(second["next_cursor"])

    def test_audit_rejects_unbounded_or_malformed_query_inputs(self):
        headers = {"principal": {"user_id": "owner-1", "role": "OWNER"}}
        for path in (
            "/platform/v1/audit?limit=0",
            "/platform/v1/audit?limit=101",
            "/platform/v1/audit?unknown=value",
            "/platform/v1/audit?limit=1&limit=2",
            "/platform/v1/audit?cursor=not-a-cursor",
            "/platform/v1/audit?since=2026-01-01",
            "/platform/v1/audit?since=2024-01-01T00:00:00Z&until=2026-12-28T00:00:00Z",
        ):
            with self.subTest(path=path):
                status, payload = self.http.dispatch("GET", path, headers)
                self.assertEqual(400, status)
                self.assertTrue(payload["error"].startswith(("invalid_", "unsupported_", "duplicate_", "audit_")))

    def test_audit_requires_stable_verified_owner_identity_and_get_method(self):
        status, payload = self.http.dispatch(
            "GET", "/platform/v1/audit", {"principal": {"role": "OWNER", "email": "owner@example.test"}}
        )
        self.assertEqual(403, status)
        self.assertEqual("owner_identity_required", payload["error"])
        headers = {"principal": {"user_id": "owner-1", "role": "OWNER"}}
        status, payload = self.http.dispatch("POST", "/platform/v1/audit", headers)
        self.assertEqual(405, status)
        self.assertEqual("method_not_allowed", payload["error"])


if __name__ == "__main__":
    unittest.main()

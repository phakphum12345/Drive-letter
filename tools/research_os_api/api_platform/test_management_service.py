import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from tools.research_os_api.api_platform.management_http import ManagementHTTP
from tools.research_os_api.api_platform.management_service import JsonManagementStore, ManagementService


class ManagementServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("RESEARCH_OS_API_KEY_PEPPER", "test-only-pepper")

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.original_key_store = os.environ.get("RESEARCH_OS_API_KEY_STORE")
        os.environ["RESEARCH_OS_API_KEY_STORE"] = str(Path(self.temp.name) / "api_keys.json")
        self.service = ManagementService(JsonManagementStore(Path(self.temp.name) / "management.json"))

    def tearDown(self):
        if self.original_key_store is None:
            os.environ.pop("RESEARCH_OS_API_KEY_STORE", None)
        else:
            os.environ["RESEARCH_OS_API_KEY_STORE"] = self.original_key_store
        self.temp.cleanup()

    def _create_key_for_rotation(self):
        self.service.create("organizations", {"organization_id": "org-1", "name": "Research"})
        self.service.create("projects", {"project_id": "proj-1", "organization_id": "org-1", "name": "Platform"})
        self.service.create("applications", {"application_id": "app-1", "project_id": "proj-1", "name": "Console"})
        self.service.create("scopes", {"scope_id": "scope:read", "name": "Read"})
        self.service.create("plans", {"plan_id": "plan-1", "project_id": "proj-1", "name": "Default"})
        self.service.create("entitlements", {"entitlement_id": "ent-1", "plan_id": "plan-1", "scope_ids": ["scope:read"]})
        return self.service.create_api_key({
            "application_id": "app-1", "principal_id": "principal-1",
            "entitlement_id": "ent-1", "scopes": ["scope:read"],
        }, actor="owner-1")

    def test_full_metadata_hierarchy_is_durable(self):
        self.service.create("organizations", {"organization_id": "org-1", "name": "Research"})
        self.service.create("projects", {"project_id": "proj-1", "organization_id": "org-1", "name": "Platform"})
        self.service.create("applications", {"application_id": "app-1", "project_id": "proj-1", "name": "Console"})
        self.service.create("apis", {"api_id": "api-1", "project_id": "proj-1", "name": "Research API"})
        self.service.create("versions", {"version_id": "ver-1", "api_id": "api-1", "version": "1.0"})
        self.service.create("scopes", {"scope_id": "scope:read", "name": "scope:read"})
        self.service.create("endpoints", {"endpoint_id": "ep-1", "version_id": "ver-1", "method": "GET", "path": "/health", "operation_id": "health", "scopes": ["scope:read"]})
        self.service.create("plans", {"plan_id": "plan-1", "project_id": "proj-1", "name": "default"})
        self.service.create("entitlements", {"entitlement_id": "ent-1", "plan_id": "plan-1", "scope_ids": ["scope:read"]})
        self.service.create("routes", {"route_id": "route-1", "endpoint_id": "ep-1", "target": "runtime"})
        self.service.create("webhooks", {"webhook_id": "hook-1", "project_id": "proj-1", "url": "https://example.test/hook", "event_types": ["api.published"]})
        self.service.create("products", {"product_id": "product-1", "project_id": "proj-1", "name": "Core", "api_ids": ["api-1"], "plan_ids": ["plan-1"]})
        self.service.create("portals", {"project_id": "proj-1", "title": "Developer Portal", "sdk_languages": ["python"]})
        reopened = ManagementService(self.service.store)
        self.assertEqual(reopened.get("projects", "proj-1")["name"], "Platform")
        self.assertEqual(reopened.get("endpoints", "ep-1")["scopes"], ["scope:read"])

    def test_invalid_relationship_fails_closed(self):
        self.service.create("organizations", {"organization_id": "org-1", "name": "Research"})
        with self.assertRaises(ValueError):
            self.service.create("projects", {"project_id": "proj-1", "organization_id": "missing", "name": "Bad"})

    def test_lifecycle_is_metadata_only(self):
        self.service.create("organizations", {"organization_id": "org-1", "name": "Research"})
        self.service.create("projects", {"project_id": "proj-1", "organization_id": "org-1", "name": "Platform"})
        self.service.create("apis", {"api_id": "api-1", "project_id": "proj-1", "name": "Research API"})
        updated = self.service.lifecycle("apis", "api-1", "disable")
        self.assertEqual(updated["lifecycle"], "disabled")

    def test_api_key_scope_is_bound_to_entitlement(self):
        self.service.create("organizations", {"organization_id": "org-1", "name": "Research"})
        self.service.create("projects", {"project_id": "proj-1", "organization_id": "org-1", "name": "Platform"})
        self.service.create("applications", {"application_id": "app-1", "project_id": "proj-1", "name": "Console"})
        self.service.create("scopes", {"scope_id": "scope:read", "name": "scope:read"})
        self.service.create("scopes", {"scope_id": "scope:write", "name": "scope:write"})
        self.service.create("plans", {"plan_id": "plan-1", "project_id": "proj-1", "name": "default"})
        self.service.create("entitlements", {"entitlement_id": "ent-1", "plan_id": "plan-1", "scope_ids": ["scope:read"]})
        with self.assertRaises(ValueError):
            self.service.create_api_key({"application_id": "app-1", "principal_id": "principal-1", "entitlement_id": "ent-1", "scopes": ["scope:write"]})
        result = self.service.create_api_key({"application_id": "app-1", "principal_id": "principal-1", "entitlement_id": "ent-1", "scopes": ["scope:read"]})
        self.assertEqual(result["entitlement_id"], "ent-1")
        self.assertIn("raw_secret", result)

    def test_http_auth_and_crud(self):
        http = ManagementHTTP(self.service, lambda headers: {"user_id": "owner", "role": "OWNER"} if headers.get("X-Test-Auth") else None)
        status, _ = http.dispatch("GET", "/platform/v1/projects", {}, None)
        self.assertEqual(status, 401)
        status, body = http.dispatch("POST", "/platform/v1/organizations", {"X-Test-Auth": "1"}, {"organization_id": "org-1", "name": "Research"})
        self.assertEqual(status, 201)
        self.assertEqual(body["organization_id"], "org-1")
        status, body = http.dispatch("GET", "/platform/v1/organizations", {"X-Test-Auth": "1"}, None)
        self.assertEqual(status, 200)
        self.assertEqual(body["count"], 1)

    def test_rotation_metadata_and_audit_commit_together(self):
        created = self._create_key_for_rotation()
        old_id = created["key_id"]
        before = len(self.service.store.audit())

        rotated = self.service.rotate_api_key(
            old_id, {"scopes": ["scope:read"], "entitlement_id": "ent-1"}, actor="owner-1"
        )

        old_metadata = self.service.get("api_keys", old_id)
        new_metadata = self.service.get("api_keys", rotated["key_id"])
        audit = self.service.store.audit()[before:]
        self.assertIsNotNone(old_metadata["revoked_at"])
        self.assertIsNone(new_metadata["revoked_at"])
        self.assertEqual(len(audit), 2)
        self.assertEqual({item["identifier"] for item in audit}, {old_id, rotated["key_id"]})
        self.assertFalse(self.service.store.pending_key_rotations())
        self.assertNotIn(rotated["raw_secret"], json.dumps(self.service.store.snapshot()))

    def test_interrupted_rotation_recovers_to_consistent_revoked_state(self):
        created = self._create_key_for_rotation()
        old_id = created["key_id"]
        operation_id = "recovery-operation-1"
        self.service.store.begin_key_rotation(operation_id, {
            "old_key_id": old_id, "principal_id": "principal-1",
            "application_id": "app-1", "scopes": ["scope:read"],
            "entitlement_id": "ent-1", "actor": "owner-1",
        })
        replacement, raw = self.service.key_manager.rotate(
            old_id, "principal-1", {"scope:read"}, operation_id=operation_id,
        )

        reopened = ManagementService(self.service.store)
        old_metadata = reopened.get("api_keys", old_id)
        new_metadata = reopened.get("api_keys", replacement.key_id)

        self.assertIsNotNone(old_metadata["revoked_at"])
        self.assertIsNotNone(new_metadata["revoked_at"])
        self.assertIsNone(reopened.key_manager.verify(raw))
        self.assertFalse(reopened.store.pending_key_rotations())
        recovered_audit = [item for item in reopened.store.audit() if "recovered_abandoned" in item["action"]]
        self.assertEqual(len(recovered_audit), 2)
        self.assertNotIn(raw, json.dumps(reopened.store.snapshot()))

    def test_metadata_commit_failure_triggers_rotation_recovery(self):
        created = self._create_key_for_rotation()
        old_id = created["key_id"]
        commit = self.service.store.commit_key_rotation
        attempts = {"count": 0}

        def fail_first_commit(*args, **kwargs):
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise OSError("simulated metadata commit failure")
            return commit(*args, **kwargs)

        with patch.object(
            self.service.store, "commit_key_rotation", side_effect=fail_first_commit
        ) as commit_mock:
            with self.assertRaisesRegex(OSError, "simulated metadata commit failure"):
                self.service.rotate_api_key(
                    old_id, {"scopes": ["scope:read"], "entitlement_id": "ent-1"}, actor="owner-1"
                )

        old_record = self.service.key_manager.get(old_id)
        keys = self.service.key_manager.list("principal-1")
        replacement = next(item for item in keys if item.key_id != old_id)
        self.assertIsNotNone(old_record.revoked_at)
        self.assertIsNotNone(old_record.operation_id)
        self.assertEqual(replacement.operation_id, old_record.operation_id + ":recovery")
        self.assertEqual(commit_mock.call_count, 2, "recovery must atomically commit the reconciled metadata and audit")
        old_metadata = self.service.get("api_keys", old_id)
        new_metadata = self.service.get("api_keys", replacement.key_id)
        self.assertIsNotNone(old_metadata["revoked_at"])
        self.assertIsNotNone(new_metadata["revoked_at"])
        self.assertFalse(self.service.store.pending_key_rotations())
        self.assertEqual(len([item for item in self.service.store.audit() if "recovered_abandoned" in item["action"]]), 2)

    def test_audit_is_append_only(self):
        self.service.create("organizations", {"organization_id": "org-1", "name": "Research"}, actor="owner")
        audit = self.service.store.audit()
        self.assertEqual(len(audit), 1)
        self.assertEqual(audit[0]["action"], "create")
        self.assertEqual(audit[0]["actor"], "owner")

    def _seed_versions(self):
        self.service.create("organizations", {"organization_id": "org-1", "name": "Research"})
        self.service.create("projects", {"project_id": "proj-1", "organization_id": "org-1", "name": "Platform"})
        self.service.create("apis", {"api_id": "api-1", "project_id": "proj-1", "name": "Research API"})
        self.service.create("apis", {"api_id": "api-2", "project_id": "proj-1", "name": "Other API"})
        for version_id, api_id, version in (
            ("ver-1", "api-1", "1.0"), ("ver-2", "api-1", "1.1"),
            ("ver-3", "api-1", "1.2"), ("ver-other", "api-2", "1.0"),
        ):
            self.service.create("versions", {"version_id": version_id, "api_id": api_id, "version": version})

    def test_version_publication_requires_explicit_review_and_records_lineage(self):
        self._seed_versions()
        published = self.service.publish_version(
            "ver-1", {"decision": "APPROVED", "notes": "Reviewed endpoints", "evidence": ["review-1"]},
            actor="owner-1",
        )
        self.assertTrue(published["released"])
        lineage = self.service.version_lineage(version_id="ver-1")
        self.assertEqual(1, len(lineage))
        record = lineage[0]
        self.assertEqual("publish", record["action"])
        self.assertEqual("owner-1", record["reviewer"])
        self.assertEqual("APPROVED", record["decision"])
        self.assertEqual("Reviewed endpoints", record["notes"])
        self.assertEqual(["review-1"], record["evidence"])
        self.assertIsNone(record["previous_version_id"])
        audit = self.service.store.audit()[-1]
        self.assertEqual("publish", audit["action"])
        self.assertEqual("owner-1", audit["actor"])
        self.assertEqual("owner-1", audit["reviewer"])
        self.assertEqual("APPROVED", audit["decision"])
        reopened = ManagementService(self.service.store)
        self.assertTrue(reopened.get("versions", "ver-1")["released"])
        self.assertEqual(1, len(reopened.version_lineage(version_id="ver-1")))

    def test_version_publication_rejects_missing_or_denied_review(self):
        self._seed_versions()
        before = self.service.store.snapshot()
        audit_before = self.service.store.audit()
        invalid_reviews = (
            None,
            {},
            {"decision": "REJECTED", "notes": "No"},
            {"decision": "APPROVED"},
            {"decision": "APPROVED", "notes": "   "},
            {"decision": "APPROVED", "notes": "ok", "reviewer": "attacker"},
            {"decision": "MAYBE", "notes": "ok"},
        )
        for review in invalid_reviews:
            with self.subTest(review=review):
                with self.assertRaises(ValueError):
                    self.service.publish_version("ver-1", review, actor="owner-1")
        self.assertEqual(before, self.service.store.snapshot())
        self.assertEqual(audit_before, self.service.store.audit())
        with self.assertRaises(ValueError):
            self.service.publish_version("missing", {"decision": "APPROVED", "notes": "ok"}, actor="owner-1")
        with self.assertRaises(ValueError):
            self.service.publish_version("ver-1", {"decision": "APPROVED", "notes": "ok"}, actor="")
        with self.assertRaises(ValueError):
            self.service.lifecycle("versions", "ver-1", "release", actor="owner-1")
        self.assertFalse(self.service.get("versions", "ver-1")["released"])

    def test_version_rollback_swaps_released_version_and_keeps_immutable_history(self):
        self._seed_versions()
        review = {"decision": "APPROVED", "notes": "Reviewed release"}
        self.service.publish_version("ver-1", review, actor="owner-1")
        self.service.publish_version("ver-2", review, actor="owner-1")
        self.assertFalse(self.service.get("versions", "ver-1")["released"])
        self.assertTrue(self.service.get("versions", "ver-2")["released"])
        first_history = list(self.service.version_lineage(version_id="ver-1"))
        second_history = list(self.service.version_lineage(version_id="ver-2"))
        self.assertEqual("ver-1", second_history[0]["previous_version_id"])
        rolled = self.service.rollback_version("ver-1", {"decision": "APPROVED", "evidence": ["incident-77"]}, actor="owner-2")
        self.assertTrue(rolled["released"])
        self.assertTrue(self.service.get("versions", "ver-1")["released"])
        self.assertFalse(self.service.get("versions", "ver-2")["released"])
        lineage = self.service.version_lineage(api_id="api-1")
        self.assertEqual(3, len(lineage))
        self.assertEqual("rollback", lineage[-1]["action"])
        self.assertEqual("owner-2", lineage[-1]["reviewer"])
        self.assertEqual("ver-2", lineage[-1]["previous_version_id"])
        self.assertEqual(first_history + second_history, lineage[:2])
        with self.assertRaises(ValueError):
            self.service.publish_version("ver-1", review, actor="owner-1")
        with self.assertRaises(ValueError):
            self.service.rollback_version("ver-3", review, actor="owner-1")
        with self.assertRaises(ValueError):
            self.service.rollback_version("ver-1", {"decision": "REJECTED", "notes": "no"}, actor="owner-1")
        with self.assertRaises(ValueError):
            self.service.retire_version("ver-2", review, actor="owner-1")
        retired = self.service.retire_version("ver-1", review, actor="owner-1")
        self.assertFalse(retired["released"])
        self.assertEqual("retire", self.service.version_lineage(version_id="ver-1")[-1]["action"])
        self.assertEqual(4, len(self.service.store.publications()))

    def test_version_http_review_rollback_and_lineage_routes(self):
        self._seed_versions()
        http = ManagementHTTP(
            self.service,
            lambda headers: (
                {"user_id": "owner-1", "role": headers.get("X-Test-Role", "OWNER")}
                if headers.get("X-Test-Auth") else None
            ),
        )
        owner = {"X-Test-Auth": "1", "X-Test-Role": "OWNER"}
        user = {"X-Test-Auth": "1", "X-Test-Role": "USER"}
        review = {"review": {"decision": "APPROVED", "notes": "Reviewed", "evidence": ["ev-1"]}}
        status, denied = http.dispatch("POST", "/platform/v1/versions/ver-1/publish", user, review)
        self.assertEqual(403, status)
        self.assertEqual("owner_required", denied["error"])
        status, missing_review = http.dispatch("POST", "/platform/v1/versions/ver-1/publish", owner, {})
        self.assertIn(status, (400, 409))
        self.assertFalse(self.service.get("versions", "ver-1")["released"])
        status, published = http.dispatch("POST", "/platform/v1/versions/ver-1/publish", owner, review)
        self.assertEqual(200, status, published)
        self.assertTrue(published["released"])
        status, published_two = http.dispatch("POST", "/platform/v1/apis/api-1/versions/ver-2/publish", owner, review)
        self.assertEqual(200, status, published_two)
        status, cross = http.dispatch("POST", "/platform/v1/apis/api-2/versions/ver-2/rollback", owner, review)
        self.assertEqual(409, status, cross)
        status, rolled = http.dispatch("POST", "/platform/v1/apis/api-1/versions/ver-1/rollback", owner, review)
        self.assertEqual(200, status, rolled)
        self.assertTrue(rolled["released"])
        status, publications = http.dispatch("GET", "/platform/v1/versions/ver-1/publications", owner)
        self.assertEqual(200, status, publications)
        self.assertEqual(2, publications["count"])
        self.assertEqual("owner-1", publications["items"][0]["reviewer"])
        status, lineage = http.dispatch("GET", "/platform/v1/apis/api-1/lineage", owner)
        self.assertEqual(200, status, lineage)
        self.assertEqual(3, lineage["count"])
        status, unknown = http.dispatch("GET", "/platform/v1/versions/missing/publications", owner)
        self.assertEqual(404, status)
        status, method = http.dispatch("GET", "/platform/v1/versions/ver-1/publish", owner)
        self.assertEqual(405, status)


    def test_http_api_key_lifecycle_is_owner_only_and_secrets_are_one_time(self):
        self.service.create("organizations", {"organization_id": "org-1", "name": "Research"})
        self.service.create("projects", {"project_id": "proj-1", "organization_id": "org-1", "name": "Platform"})
        self.service.create("applications", {"application_id": "app-1", "project_id": "proj-1", "name": "Console"})
        self.service.create("scopes", {"scope_id": "scope:read", "name": "scope:read"})
        self.service.create("plans", {"plan_id": "plan-1", "project_id": "proj-1", "name": "default"})
        self.service.create("entitlements", {"entitlement_id": "ent-1", "plan_id": "plan-1", "scope_ids": ["scope:read"]})

        http = ManagementHTTP(
            self.service,
            lambda headers: (
                {"user_id": "owner-1", "role": headers.get("X-Test-Role", "OWNER")}
                if headers.get("X-Test-Auth") else None
            ),
        )
        collection = "/platform/v1/applications/app-1/keys"
        owner_headers = {"X-Test-Auth": "1", "X-Test-Role": "OWNER"}
        user_headers = {"X-Test-Auth": "1", "X-Test-Role": "USER"}

        status, denied = http.dispatch("GET", collection, user_headers)
        self.assertEqual(status, 403)
        self.assertEqual(denied["error"], "owner_required")

        status, created = http.dispatch(
            "POST",
            collection,
            owner_headers,
            {
                "principal_id": "principal-1",
                "entitlement_id": "ent-1",
                "scopes": ["scope:read"],
            },
        )
        self.assertEqual(status, 201)
        first_secret = created["raw_secret"]
        first_key_id = created["key_id"]
        self.assertTrue(first_secret.startswith("ro_live_"))

        status, listing = http.dispatch("GET", collection, owner_headers)
        self.assertEqual(status, 200)
        self.assertEqual(listing["count"], 1)
        self.assertEqual(listing["items"][0]["key_id"], first_key_id)
        self.assertNotIn(first_secret, json.dumps(listing))

        status, detail = http.dispatch("GET", collection + "/" + first_key_id, owner_headers)
        self.assertEqual(status, 200)
        self.assertEqual(detail["key_id"], first_key_id)
        self.assertNotIn("raw_secret", detail)

        status, rotated = http.dispatch(
            "POST",
            collection + "/" + first_key_id + "/rotate",
            owner_headers,
            {"scopes": ["scope:read"], "entitlement_id": "ent-1"},
        )
        self.assertEqual(status, 200)
        second_secret = rotated["raw_secret"]
        second_key_id = rotated["key_id"]
        self.assertNotEqual(first_secret, second_secret)
        self.assertIsNone(self.service.key_manager.verify(first_secret))
        self.assertIsNotNone(self.service.key_manager.verify(second_secret))

        status, revoked = http.dispatch(
            "POST",
            collection + "/" + second_key_id + "/revoke",
            owner_headers,
            {},
        )
        self.assertEqual(status, 200)
        self.assertIsNotNone(revoked["revoked_at"])
        self.assertIsNone(self.service.key_manager.verify(second_secret))



if __name__ == "__main__":
    unittest.main()

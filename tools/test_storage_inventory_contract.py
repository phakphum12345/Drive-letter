"""Regression tests for source-level Research OS storage inventory coverage.

These tests inspect repository source and the inventory document only. They do
not open user data, environment files, local data roots or hosted resources.
"""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


def source(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


class StorageInventoryContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inventory = source("docs/E2E_STORAGE_INVENTORY.md")

    def test_agent_context_and_legacy_orchestration_json_are_disclosed(self):
        runtime = source("tools/research_os_api/agent_runtime.py")
        orchestrator = source("tools/research_os_api/agent_orchestrator.py")
        self.assertIn("shared_context.json", runtime)
        self.assertIn('Path.home() / "ResearchOSData"', runtime)
        self.assertIn('"orchestrations.json"', orchestrator)
        for item in (
            "Agent shared context",
            "shared_context.json",
            "Legacy Agent orchestration JSON",
            "agents/orchestrations.json",
            "No TTL/compaction or owner partition",
        ):
            self.assertIn(item, self.inventory)

    def test_orchestration_run_and_permission_stores_reuse_cloud_local_store(self):
        run_store = source("tools/research_os_api/orchestration_durable_store.py")
        permission_store = source("tools/research_os_api/orchestration_permission_store.py")
        agent_server = source("tools/research_os_api/agent_server.py")
        self.assertIn("from .cloud_local_store import CloudLocalStore", run_store)
        self.assertIn("from .cloud_local_store import CloudLocalStore", permission_store)
        self.assertIn("DurableOrchestrationStore(store)", agent_server)
        self.assertIn("OrchestrationPermissionStore(store)", agent_server)
        self.assertIn(
            "share the existing `CloudLocalStore` connection",
            self.inventory,
        )
        self.assertIn("Not a separate database or backup format", self.inventory)

    def test_identity_acl_and_oauth_handoff_files_are_disclosed(self):
        identity = source("tools/research_os_api/google_identity.py")
        oauth = source("tools/research_os_api/google_oauth.py")
        handoff = source("tools/research_os_api/oauth_handoff.py")
        server = source("tools/research_os_api/agent_server.py")
        acl = source("tools/research_os_api/file_acl.py")
        self.assertIn("identity_oauth_state.json", identity)
        self.assertIn("identity_oauth_token.json", identity)
        self.assertIn('self.root / "roles.json"', identity)
        self.assertIn("oauth_state.json", oauth)
        self.assertIn("oauth_token.json", oauth)
        self.assertIn("oauth_handoffs.json", handoff)
        self.assertIn("GoogleIdentityBroker().root", server)
        self.assertIn("class FileACLStore", acl)
        for item in (
            "file_acl.json",
            "identity_oauth_state.json",
            "identity_oauth_token.json",
            "oauth_handoffs.json",
            "roles.json",
            "Secret-bearing token files",
        ):
            self.assertIn(item, self.inventory)

    def test_v3_file_backed_sqlite_boundaries_are_disclosed(self):
        governed = source("v3/research_os_v3/governed_runtime.py")
        dlq = source("v3/dlq/sqlite_store.py")
        evidence = source("v3/research_os_v3/persistent_evidence.py")
        checkpoint = source("v3/research_os_v3/research_checkpoint.py")
        self.assertIn('root / "event_delivery.sqlite3"', governed)
        self.assertIn('root / "resource_lineage.sqlite3"', governed)
        self.assertIn('root / "dlq.sqlite3"', governed)
        self.assertIn('database: str = ":memory:"', dlq)
        self.assertIn("def __init__(self, path: Path | str)", evidence)
        self.assertIn("def __init__(self, path: str | Path)", checkpoint)
        for item in (
            "event_delivery.sqlite3",
            "resource_lineage.sqlite3",
            "dlq.sqlite3",
            "evidence.sqlite",
            "checkpoint.sqlite",
            "no hosted durable-root mapping was found",
            "does not establish an owner/tenant partition",
        ):
            self.assertIn(item, self.inventory)

    def test_tool_evidence_sink_reuses_the_sqlite_evidence_store(self):
        sink = source("v3/research_os_v3/persistent_tool_evidence.py")
        self.assertIn("from .persistent_evidence import SQLiteEvidenceStore", sink)
        self.assertIn("self.store.add(", sink)
        self.assertIn(
            "not a second database",
            self.inventory,
        )

    def test_nvme_memory_region_is_not_misclassified_as_durable_record_storage(self):
        memory = source("tools/research_os_api/memory_fabric.py")
        self.assertIn('self.path.open("w+b")', memory)
        self.assertIn("self._file.truncate(self.size)", memory)
        self.assertIn("no production call site", self.inventory)
        self.assertIn("truncated on open", self.inventory)
        self.assertIn("not a record/evidence store", self.inventory)


if __name__ == "__main__":
    unittest.main()

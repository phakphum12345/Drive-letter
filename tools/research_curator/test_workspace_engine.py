import json
import tempfile
import unittest
from pathlib import Path

from workspace_engine import Provenance, WorkspaceKnowledgeEngine


class WorkspaceKnowledgeEngineTests(unittest.TestCase):
    def test_workspace_boundary_incremental_index_search_and_provenance(self):
        with tempfile.TemporaryDirectory() as tmp:
            engine = WorkspaceKnowledgeEngine(tmp)
            alpha = engine.create_workspace("Alpha", workspace_id="alpha", owner_id="owner-alpha")
            beta = engine.create_workspace("Beta", workspace_id="beta", owner_id="owner-beta")
            self.assertEqual(alpha["workspace_id"], "alpha")
            self.assertEqual(beta["workspace_id"], "beta")

            first = engine.upsert_record(
                "alpha",
                kind="document",
                title="Architecture Evidence",
                content="Research OS workspace knowledge evidence",
                provenance=Provenance(
                    source_type="document",
                    source_id="doc-1",
                    source_path="docs/architecture.md",
                    evidence=["ADR-001"],
                ),
                tags=["architecture"],
            )
            self.assertTrue(first["changed"])
            second = engine.upsert_record(
                "alpha",
                kind="document",
                title="Architecture Evidence",
                content="Research OS workspace knowledge evidence",
                provenance=Provenance(
                    source_type="document",
                    source_id="doc-1",
                    source_path="docs/architecture.md",
                    evidence=["ADR-001"],
                ),
                tags=["architecture"],
            )
            self.assertFalse(second["changed"])

            results = engine.search("alpha", "workspace evidence")
            self.assertEqual(len(results), 1)
            self.assertEqual(results[0]["provenance"]["source_id"], "doc-1")
            self.assertEqual(engine.search("beta", "workspace evidence"), [])

            restarted = WorkspaceKnowledgeEngine(tmp)
            self.assertEqual(len(restarted.search("alpha", "architecture")), 1)

    def test_duplicate_conflict_and_export_import_preserve_provenance(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            engine = WorkspaceKnowledgeEngine(root / "source")
            engine.create_workspace("Portable", workspace_id="portable", owner_id="owner-portable")

            provenance = Provenance(
                source_type="sheet",
                source_id="schedule-1",
                source_path="drive/schedule.xlsx",
                evidence=["row:12"],
            )
            engine.upsert_record(
                "portable",
                kind="table",
                title="Schedule A",
                content="ER morning assignment",
                provenance=provenance,
                record_id="schedule-a",
            )
            engine.upsert_record(
                "portable",
                kind="table",
                title="Schedule A duplicate",
                content="ER morning assignment",
                provenance=Provenance(
                    source_type="sheet",
                    source_id="schedule-dup",
                    source_path="drive/schedule-copy.xlsx",
                ),
                record_id="schedule-duplicate",
            )
            engine.upsert_record(
                "portable",
                kind="table",
                title="Schedule conflict",
                content="ER evening assignment",
                provenance=provenance,
                record_id="schedule-conflict",
            )

            detected = engine.detect_duplicates_and_conflicts("portable")
            self.assertEqual(len(detected["duplicates"]), 1)
            self.assertEqual(len(detected["conflicts"]), 1)
            self.assertEqual(detected["conflicts"][0]["source_id"], "schedule-1")

            export_path = engine.export_workspace("portable", root / "portable.json")
            payload = json.loads(export_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["schema_version"], 2)

            imported = WorkspaceKnowledgeEngine(root / "target")
            result = imported.import_workspace(export_path)
            self.assertEqual(result["records_imported"], 3)
            matches = imported.search("portable", "ER")
            self.assertEqual(len(matches), 3)
            source = next(item for item in matches if item["record_id"] == "schedule-a")
            self.assertEqual(source["provenance"]["source_path"], "drive/schedule.xlsx")
            self.assertEqual(source["provenance"]["evidence"], ["row:12"])


    def test_new_workspace_requires_verified_owner_assignment(self):
        with tempfile.TemporaryDirectory() as tmp:
            engine = WorkspaceKnowledgeEngine(tmp)
            with self.assertRaisesRegex(ValueError, "owner_id is required"):
                engine.create_workspace("Unowned new workspace", workspace_id="no-owner")
            created = engine.create_workspace(
                "Owned workspace",
                workspace_id="owned",
                owner_id="owner-verified",
            )
            self.assertEqual(created["owner_id"], "owner-verified")


    def test_record_ids_are_scoped_to_workspace_and_survive_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            engine = WorkspaceKnowledgeEngine(tmp)
            engine.create_workspace("Alpha", workspace_id="alpha", owner_id="owner-a")
            engine.create_workspace("Beta", workspace_id="beta", owner_id="owner-b")
            for workspace_id, content in (
                ("alpha", "alpha private knowledge"),
                ("beta", "beta private knowledge"),
            ):
                engine.upsert_record(
                    workspace_id,
                    kind="document",
                    title=workspace_id,
                    content=content,
                    provenance=Provenance(source_type="document", source_id="same-source"),
                    record_id="same-record-id",
                )

            self.assertEqual(len(engine.search("alpha", "private", owner_id="owner-a")), 1)
            self.assertEqual(len(engine.search("beta", "private", owner_id="owner-b")), 1)
            self.assertEqual(engine.list_workspaces(owner_id="owner-a")[0]["workspace_id"], "alpha")
            self.assertEqual(engine.list_workspaces(owner_id="owner-b")[0]["workspace_id"], "beta")
            with self.assertRaisesRegex(ValueError, "unknown workspace"):
                engine.search("beta", "private", owner_id="owner-a")

            restarted = WorkspaceKnowledgeEngine(tmp)
            alpha = restarted.search("alpha", "private", owner_id="owner-a")
            beta = restarted.search("beta", "private", owner_id="owner-b")
            self.assertEqual(alpha[0]["content"], "alpha private knowledge")
            self.assertEqual(beta[0]["content"], "beta private knowledge")

    def test_legacy_schema_one_export_remains_importable(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "legacy-v1.json"
            source.write_text(
                json.dumps({
                    "schema_version": 1,
                    "workspace": {
                        "workspace_id": "legacy-import",
                        "name": "Legacy import",
                    },
                    "records": [{
                        "record_id": "legacy-record",
                        "kind": "document",
                        "title": "Legacy evidence",
                        "content": "preserved legacy content",
                        "provenance": {
                            "source_type": "document",
                            "source_id": "legacy-source",
                        },
                        "tags": ["legacy"],
                    }],
                }),
                encoding="utf-8",
            )
            engine = WorkspaceKnowledgeEngine(Path(tmp) / "target")
            result = engine.import_workspace(source)
            self.assertEqual(result["records_imported"], 1)
            self.assertEqual(engine.search("legacy-import", "legacy")[0]["content"], "preserved legacy content")
            self.assertEqual(engine.list_workspaces(owner_id="owner-a"), [])


    def test_legacy_unowned_workspace_is_not_visible_in_owner_scoped_listing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "workspaces"
            root.mkdir()
            (root / "workspace-index.json").write_text(
                json.dumps({
                    "schema_version": 1,
                    "workspaces": [{"workspace_id": "legacy", "name": "Legacy"}],
                    "records": [],
                }),
                encoding="utf-8",
            )
            engine = WorkspaceKnowledgeEngine(tmp)
            self.assertEqual(engine.list_workspaces(owner_id="owner-a"), [])
            with self.assertRaisesRegex(ValueError, "unknown workspace"):
                engine.get_workspace("legacy", owner_id="owner-a")


if __name__ == "__main__":
    unittest.main()

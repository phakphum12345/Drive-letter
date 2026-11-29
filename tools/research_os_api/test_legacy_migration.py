from __future__ import annotations

import unittest

try:
    from .legacy_migration import InMemoryMigrationSink, MigrationError, MigrationRecord, migrate_records
except ImportError:
    from legacy_migration import InMemoryMigrationSink, MigrationError, MigrationRecord, migrate_records


def record(key="session-1", payload=None):
    return MigrationRecord(
        source_system="legacy-conversations",
        source_key=key,
        target_type="conversation",
        target_key="tenant-a/" + key,
        payload=payload or {"owner_id": "tenant-a", "messages": [{"role": "user", "text": "hello"}]},
    )


class LegacyMigrationTests(unittest.TestCase):
    def test_dry_run_never_writes_target_or_checkpoint(self):
        sink = InMemoryMigrationSink()
        result = migrate_records([record()], sink)
        self.assertEqual("DRY_RUN", result["status"])
        self.assertEqual(1, result["would_insert"])
        self.assertEqual({}, sink.records)

    def test_apply_is_idempotent_and_preserves_source(self):
        sink = InMemoryMigrationSink()
        first = migrate_records([record()], sink, apply=True)
        second = migrate_records([record()], sink, apply=True)
        self.assertEqual(1, first["inserted"])
        self.assertEqual(1, second["skipped"])
        self.assertEqual(0, second["inserted"])
        self.assertFalse(second["source_deleted"])
        self.assertEqual(1, len(sink.records))

    def test_changed_payload_for_same_source_identity_is_conflict(self):
        sink = InMemoryMigrationSink()
        migrate_records([record()], sink, apply=True)
        changed = record(payload={"owner_id": "tenant-a", "messages": []})
        result = migrate_records([changed], sink, apply=True)
        self.assertEqual("CONFLICT", result["status"])
        self.assertEqual(1, result["conflicts"])
        self.assertEqual(1, len(sink.records))

    def test_duplicate_source_identity_in_one_batch_is_rejected(self):
        with self.assertRaisesRegex(MigrationError, "duplicate source identity"):
            migrate_records([record(), record()], InMemoryMigrationSink())


if __name__ == "__main__":
    unittest.main()

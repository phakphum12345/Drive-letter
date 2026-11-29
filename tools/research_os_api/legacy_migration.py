"""Idempotent, checkpointed migration contract for legacy file-backed records.

This module is deliberately adapter-driven: it never discovers or migrates live
Owner data by itself. A production sink must provide atomic insert + checkpoint
semantics in one transaction before an apply migration can be enabled.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Iterable, Protocol


class MigrationError(RuntimeError):
    """Raised when source data is ambiguous or cannot be migrated safely."""


@dataclass(frozen=True)
class MigrationRecord:
    source_system: str
    source_key: str
    target_type: str
    target_key: str
    payload: dict[str, Any]

    @property
    def payload_sha256(self) -> str:
        encoded = json.dumps(self.payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


class MigrationSink(Protocol):
    """Target adapter; writes and checkpoint must commit atomically."""

    def get(self, source_system: str, source_key: str) -> tuple[str, str] | None:
        """Return (payload_sha256, target_key) for an imported source identity."""
        ...

    def put(self, record: MigrationRecord) -> None:
        """Insert target row and source checkpoint in one transaction."""
        ...


def migrate_records(records: Iterable[MigrationRecord], sink: MigrationSink, *, apply: bool = False) -> dict[str, Any]:
    seen: set[tuple[str, str]] = set()
    inserted = skipped = conflicts = 0
    decisions: list[dict[str, str]] = []
    for record in records:
        identity = (record.source_system, record.source_key)
        if not all(identity) or not record.target_type or not record.target_key:
            raise MigrationError("source and target identities are required")
        if identity in seen:
            raise MigrationError(f"duplicate source identity in migration input: {identity[0]}:{identity[1]}")
        seen.add(identity)
        existing = sink.get(*identity)
        if existing:
            if existing == (record.payload_sha256, record.target_key):
                skipped += 1
                decisions.append({"source_key": record.source_key, "decision": "ALREADY_IMPORTED"})
                continue
            conflicts += 1
            decisions.append({"source_key": record.source_key, "decision": "CONFLICT"})
            continue
        inserted += 1
        decisions.append({"source_key": record.source_key, "decision": "WOULD_IMPORT"})
        if apply:
            sink.put(record)
    return {
        "status": "CONFLICT" if conflicts else ("APPLIED" if apply else "DRY_RUN"),
        "apply": apply,
        "source_count": len(seen),
        "inserted": inserted if apply else 0,
        "would_insert": inserted if not apply else 0,
        "skipped": skipped,
        "conflicts": conflicts,
        "source_deleted": False,
        "decisions": decisions,
    }


class InMemoryMigrationSink:
    """Test-only sink that models an atomic target/checkpoint commit."""

    def __init__(self) -> None:
        self.records: dict[tuple[str, str], tuple[str, str, dict[str, Any]]] = {}

    def get(self, source_system: str, source_key: str) -> tuple[str, str] | None:
        value = self.records.get((source_system, source_key))
        return (value[0], value[1]) if value else None

    def put(self, record: MigrationRecord) -> None:
        identity = (record.source_system, record.source_key)
        existing = self.records.get(identity)
        value = (record.payload_sha256, record.target_key, dict(record.payload))
        if existing and existing != value:
            raise MigrationError(f"migration checkpoint conflict: {identity[0]}:{identity[1]}")
        self.records[identity] = value

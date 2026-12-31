#!/usr/bin/env python3
"""Verify a Research OS release SBOM against artifact bytes and source bindings."""
from __future__ import annotations

import argparse
from pathlib import Path

try:
    from .generate_release_sbom import verify_sbom
except ImportError:
    from generate_release_sbom import verify_sbom


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sbom", required=True, type=Path)
    parser.add_argument("--target-sha", required=True)
    parser.add_argument("--artifact-dir", type=Path)
    parser.add_argument("--workflow-run-id")
    parser.add_argument("--workflow-name")
    parser.add_argument("--bindings-only", action="store_true")
    args = parser.parse_args()
    try:
        result = verify_sbom(
            args.sbom,
            args.target_sha,
            artifact_dir=args.artifact_dir,
            workflow_run_id=args.workflow_run_id,
            workflow_name=args.workflow_name,
            bindings_only=args.bindings_only,
        )
    except (OSError, ValueError) as exc:
        print(f"SBOM_VERIFY=FAIL: {exc}")
        return 1
    print(
        f"SBOM_VERIFY=PASS components={result['components']} "
        f"artifact_digest={result['artifact_digest_sha256']} target_sha={result['target_sha']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

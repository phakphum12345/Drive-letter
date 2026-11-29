#!/usr/bin/env python3
"""Fail-closed, no-network preflight for disposable Research OS E2E staging.

This command does not call the target service, read credentials, or mutate application
state. It writes one non-overwriting preflight evidence document only after all
staging-boundary checks pass.
"""
from __future__ import annotations

import argparse
import ipaddress
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit


SHA_RE = re.compile(r"^(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})$")
RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
PROTECTED_PATHS = (
    Path("C:/ProgramData/ResearchOSOwnerSpecial"),
    Path("/var/lib/research-os"),
)


class PreflightError(ValueError):
    """Raised when the staging boundary cannot be proven safe."""


def _required(env: dict[str, str], key: str) -> str:
    value = env.get(key, "").strip()
    if not value:
        raise PreflightError(f"required environment variable is missing: {key}")
    return value


def validate_target_url(raw_url: str, allowed_hosts: set[str]) -> str:
    parsed = urlsplit(raw_url)
    if parsed.scheme != "https":
        raise PreflightError("staging target must use HTTPS")
    if not parsed.hostname or parsed.username or parsed.password:
        raise PreflightError("staging target must have a hostname and no URL credentials")
    if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        raise PreflightError("staging target must be an origin only (no path, query, or fragment)")
    host = parsed.hostname.rstrip(".").lower()
    if host not in allowed_hosts:
        raise PreflightError("staging target host is not in the explicit allow-list")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address is not None and not address.is_global:
        raise PreflightError("private, loopback, and reserved IP targets are forbidden")
    if parsed.port not in (None, 443):
        raise PreflightError("staging target must use the default HTTPS port")
    return f"https://{host}"


def build_evidence(env: dict[str, str]) -> dict[str, object]:
    if _required(env, "RESEARCH_OS_E2E_TARGET_ENV").lower() != "staging":
        raise PreflightError("RESEARCH_OS_E2E_TARGET_ENV must be exactly 'staging'")
    sha = _required(env, "RESEARCH_OS_E2E_SOURCE_SHA")
    if not SHA_RE.fullmatch(sha):
        raise PreflightError("RESEARCH_OS_E2E_SOURCE_SHA must be a full 40- or 64-character commit SHA")
    run_id = _required(env, "RESEARCH_OS_E2E_RUN_ID")
    if not RUN_ID_RE.fullmatch(run_id):
        raise PreflightError("RESEARCH_OS_E2E_RUN_ID contains unsupported characters")
    raw_hosts = _required(env, "RESEARCH_OS_E2E_ALLOWED_HOSTS")
    allowed_hosts = {item.strip().lower().rstrip(".") for item in raw_hosts.split(",") if item.strip()}
    if not allowed_hosts:
        raise PreflightError("explicit staging host allow-list is empty")
    origin = validate_target_url(_required(env, "RESEARCH_OS_E2E_BASE_URL"), allowed_hosts)
    return {
        "contract_version": "1.0",
        "run_id": run_id,
        "source_sha": sha.lower(),
        "target_environment": "staging",
        "target_origin": origin,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "status": "PASS",
        "network_accessed": False,
        "application_state_mutated": False,
        "checks": [
            "explicit_staging_environment",
            "full_source_sha",
            "explicit_host_allow_list",
            "https_origin_only",
            "public_target_address",
            "no_url_credentials",
            "no_application_network_calls",
        ],
    }


def write_evidence(evidence: dict[str, object], output_dir: Path) -> Path:
    destination = output_dir.expanduser().resolve()
    for protected in PROTECTED_PATHS:
        protected_resolved = protected.expanduser().resolve()
        if destination == protected_resolved or protected_resolved in destination.parents:
            raise PreflightError("evidence output cannot be inside a protected application data directory")
    if destination.exists():
        raise PreflightError("evidence output directory already exists; refusing to overwrite")
    destination.mkdir(parents=True, exist_ok=False)
    output_file = destination / "staging-preflight.json"
    output_file.write_text(json.dumps(evidence, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return output_file


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-dir", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        evidence = build_evidence(dict(os.environ))
        path = write_evidence(evidence, args.evidence_dir)
    except (PreflightError, OSError) as exc:
        print(f"STAGING_PREFLIGHT=BLOCKED: {exc}", file=sys.stderr)
        return 2
    print(f"STAGING_PREFLIGHT={evidence['status']}")
    print(f"SOURCE_SHA={evidence['source_sha']}")
    print(f"TARGET_ORIGIN={evidence['target_origin']}")
    print(f"NETWORK_ACCESSED={str(evidence['network_accessed']).lower()}")
    print(f"EVIDENCE_FILE={path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

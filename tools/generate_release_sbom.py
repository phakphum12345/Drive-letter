#!/usr/bin/env python3
"""Generate a deterministic CycloneDX 1.5 SBOM for a Research OS release artifact."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import uuid
from pathlib import Path, PurePosixPath
from typing import Any

SPEC_VERSION = "1.5"
GENERATOR = "research-os-release-sbom/1"
DERIVED_FILES = {"SHA256SUMS.txt"}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def safe_relative(root: Path, path: Path) -> str:
    relative = path.relative_to(root).as_posix()
    posix = PurePosixPath(relative)
    if not relative or "\\" in relative or posix.is_absolute() or any(p in ("", ".", "..") for p in posix.parts):
        raise ValueError(f"unsafe artifact path: {relative!r}")
    return relative


def artifact_records(artifact_dir: Path, exclude: set[Path] | None = None) -> list[dict[str, Any]]:
    root = artifact_dir.resolve()
    if not root.is_dir():
        raise ValueError(f"artifact directory does not exist: {artifact_dir}")
    excluded = {p.resolve() for p in (exclude or set())}
    records: list[dict[str, Any]] = []
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"symbolic links are not allowed in release artifact: {path}")
        if not path.is_file():
            continue
        relative = safe_relative(root, path)
        if relative in DERIVED_FILES or path.resolve() in excluded:
            continue
        data = path.read_bytes()
        records.append({
            "path": relative,
            "sha256": sha256_bytes(data),
            "bytes": len(data),
        })
    if not records:
        raise ValueError("release artifact contains no files")
    return records


def artifact_digest(records: list[dict[str, Any]]) -> str:
    canonical = "".join(
        f"{item['path']}\0{item['sha256']}\0{item['bytes']}\n" for item in sorted(records, key=lambda x: x["path"])
    ).encode("utf-8")
    return sha256_bytes(canonical)


def read_product_version(repo_root: Path) -> str:
    pubspec = repo_root / "apps" / "research_os_flutter" / "pubspec.yaml"
    if pubspec.is_file():
        match = re.search(r"^version:\s*([0-9A-Za-z.+-]+)", pubspec.read_text(encoding="utf-8"), re.MULTILINE)
        if match:
            return match.group(1)
    return "0.0.0"


def build_sbom(
    artifact_dir: Path,
    target_sha: str,
    workflow_run_id: str | None = None,
    workflow_name: str | None = None,
    version: str | None = None,
    output: Path | None = None,
) -> dict[str, Any]:
    if not re.fullmatch(r"[0-9a-f]{40}", target_sha or ""):
        raise ValueError("target SHA must be a full 40-character lowercase commit")
    exclude = {output} if output is not None else set()
    records = artifact_records(artifact_dir, exclude)
    digest = artifact_digest(records)
    product_version = version or read_product_version(Path(__file__).resolve().parents[1])
    serial = uuid.uuid5(uuid.NAMESPACE_URL, f"https://research-os.local/sbom/{target_sha}/{digest}")
    root_ref = f"pkg:generic/research-os@{product_version}?target_sha={target_sha}"
    properties = [
        {"name": "research_os:target_sha", "value": target_sha},
        {"name": "research_os:artifact_digest_sha256", "value": digest},
        {"name": "research_os:sbom_scope", "value": "release-artifact-files"},
        {"name": "research_os:generator", "value": GENERATOR},
    ]
    if workflow_run_id:
        properties.append({"name": "research_os:workflow_run_id", "value": str(workflow_run_id)})
    if workflow_name:
        properties.append({"name": "research_os:workflow_name", "value": str(workflow_name)})
    components = []
    for item in records:
        components.append({
            "type": "file",
            "bom-ref": f"file:{item['path']}",
            "name": item["path"],
            "version": target_sha[:12],
            "hashes": [{"alg": "SHA-256", "content": item["sha256"]}],
            "properties": [{"name": "research_os:bytes", "value": str(item["bytes"])}],
        })
    return {
        "bomFormat": "CycloneDX",
        "specVersion": SPEC_VERSION,
        "serialNumber": f"urn:uuid:{serial}",
        "version": 1,
        "metadata": {
            "component": {
                "type": "application",
                "bom-ref": root_ref,
                "name": "research-os",
                "version": product_version,
                "hashes": [{"alg": "SHA-256", "content": digest}],
                "properties": properties,
            },
            "properties": properties,
        },
        "components": components,
        "dependencies": [{
            "ref": root_ref,
            "dependsOn": [component["bom-ref"] for component in components],
        }],
    }


def _properties(items: Any) -> dict[str, str]:
    if not isinstance(items, list):
        raise ValueError("properties must be a list")
    result: dict[str, str] = {}
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str) or not isinstance(item.get("value"), str):
            raise ValueError("property entry is invalid")
        if item["name"] in result:
            raise ValueError(f"duplicate property: {item['name']}")
        result[item["name"]] = item["value"]
    return result


def verify_sbom(
    sbom_path: Path,
    target_sha: str,
    artifact_dir: Path | None = None,
    workflow_run_id: str | None = None,
    workflow_name: str | None = None,
    bindings_only: bool = False,
) -> dict[str, Any]:
    if not re.fullmatch(r"[0-9a-f]{40}", target_sha or ""):
        raise ValueError("target SHA must be a full 40-character lowercase commit")
    try:
        sbom = json.loads(sbom_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"SBOM is not valid JSON: {exc}") from exc
    if not isinstance(sbom, dict) or sbom.get("bomFormat") != "CycloneDX" or sbom.get("specVersion") != SPEC_VERSION:
        raise ValueError("SBOM must be CycloneDX 1.5 JSON")
    if sbom.get("version") != 1:
        raise ValueError("SBOM version must be 1")
    metadata = sbom.get("metadata")
    if not isinstance(metadata, dict) or not isinstance(metadata.get("component"), dict):
        raise ValueError("SBOM metadata component is missing")
    component = metadata["component"]
    props = _properties(metadata.get("properties"))
    if props.get("research_os:target_sha") != target_sha:
        raise ValueError("SBOM target SHA mismatch")
    computed_props = _properties(component.get("properties"))
    for key in ("research_os:target_sha", "research_os:artifact_digest_sha256"):
        if computed_props.get(key) != props.get(key):
            raise ValueError(f"SBOM component binding mismatch: {key}")
    if workflow_run_id and props.get("research_os:workflow_run_id") != str(workflow_run_id):
        raise ValueError("SBOM workflow run id mismatch")
    if workflow_name and props.get("research_os:workflow_name") != workflow_name:
        raise ValueError("SBOM workflow name mismatch")
    digest = props.get("research_os:artifact_digest_sha256", "")
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("SBOM artifact digest is invalid")
    if props.get("research_os:generator") != GENERATOR:
        raise ValueError("SBOM generator marker mismatch")
    serial = uuid.uuid5(uuid.NAMESPACE_URL, f"https://research-os.local/sbom/{target_sha}/{digest}")
    if sbom.get("serialNumber") != f"urn:uuid:{serial}":
        raise ValueError("SBOM serial number is not bound to target and artifact digest")
    components = sbom.get("components")
    if not isinstance(components, list) or not components:
        raise ValueError("SBOM components must be a non-empty list")
    declared: dict[str, tuple[str, int]] = {}
    refs: list[str] = []
    for item in components:
        if not isinstance(item, dict) or item.get("type") != "file":
            raise ValueError("SBOM file component is invalid")
        name = item.get("name")
        if not isinstance(name, str) or not name or "\\" in name:
            raise ValueError("SBOM component path is invalid")
        posix = PurePosixPath(name)
        if posix.is_absolute() or any(p in ("", ".", "..") for p in posix.parts):
            raise ValueError(f"SBOM component path escapes artifact: {name!r}")
        if name in declared:
            raise ValueError(f"duplicate SBOM component: {name}")
        hashes = item.get("hashes")
        if not isinstance(hashes, list) or len(hashes) != 1 or not isinstance(hashes[0], dict):
            raise ValueError(f"SBOM component hash missing: {name}")
        if hashes[0].get("alg") != "SHA-256" or not re.fullmatch(r"[0-9a-f]{64}", str(hashes[0].get("content", ""))):
            raise ValueError(f"SBOM component hash is invalid: {name}")
        cprops = _properties(item.get("properties"))
        raw_bytes = cprops.get("research_os:bytes")
        if raw_bytes is None or not raw_bytes.isdigit():
            raise ValueError(f"SBOM component byte size missing: {name}")
        declared[name] = (hashes[0]["content"], int(raw_bytes))
        refs.append(str(item.get("bom-ref")))
    if len(set(refs)) != len(refs):
        raise ValueError("SBOM component bom-ref values must be unique")
    if component.get("bom-ref") not in {d.get("ref") for d in sbom.get("dependencies", []) if isinstance(d, dict)}:
        raise ValueError("SBOM root dependency entry is missing")
    if not bindings_only:
        if artifact_dir is None:
            raise ValueError("artifact directory is required for full SBOM verification")
        exclude = {sbom_path}
        records = artifact_records(artifact_dir, exclude)
        actual_digest = artifact_digest(records)
        if actual_digest != digest:
            raise ValueError("SBOM artifact digest does not match artifact files")
        actual = {item["path"]: (item["sha256"], item["bytes"]) for item in records}
        if set(actual) != set(declared):
            missing = sorted(set(actual) - set(declared))
            extra = sorted(set(declared) - set(actual))
            raise ValueError(f"SBOM component inventory mismatch: missing={missing[:5]} extra={extra[:5]}")
        for path, expected in actual.items():
            if declared[path] != expected:
                raise ValueError(f"SBOM component digest mismatch: {path}")
    return {"components": len(declared), "artifact_digest_sha256": digest, "target_sha": target_sha}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-dir", required=True, type=Path)
    parser.add_argument("--target-sha", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--workflow-run-id")
    parser.add_argument("--workflow-name")
    parser.add_argument("--version")
    args = parser.parse_args()
    try:
        if not re.fullmatch(r"[0-9a-f]{40}", args.target_sha):
            raise ValueError("target SHA must be a full 40-character lowercase commit")
        sbom = build_sbom(
            args.artifact_dir,
            args.target_sha,
            workflow_run_id=args.workflow_run_id,
            workflow_name=args.workflow_name,
            version=args.version,
            output=args.output,
        )
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(sbom, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    except (OSError, ValueError) as exc:
        print(f"SBOM_GENERATE=FAIL: {exc}")
        return 1
    print(f"SBOM_GENERATE=PASS components={len(sbom['components'])} artifact_digest={sbom['metadata']['properties'][1]['value']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

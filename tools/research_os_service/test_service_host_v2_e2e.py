#!/usr/bin/env python3
"""Disposable Windows ServiceHost -> render_server -> V2 owner-isolation E2E."""
from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


def free_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def request_json(url: str, headers: dict[str, str] | None = None, timeout: float = 3.0) -> tuple[int, dict[str, Any]]:
    request = urllib.request.Request(url, headers=headers or {}, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
            return int(response.status), payload if isinstance(payload, dict) else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            payload = {}
        return int(exc.code), payload if isinstance(payload, dict) else {}


def wait_for_health(url: str, process: subprocess.Popen, label: str, headers: dict[str, str] | None = None) -> dict[str, Any]:
    deadline = time.monotonic() + 35
    last_status: int | None = None
    last_payload: dict[str, Any] = {}
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"{label} exited early with code {process.returncode}")
        try:
            last_status, last_payload = request_json(url, headers=headers, timeout=2)
            if last_status == 200 and last_payload.get("status") == "ok":
                return last_payload
        except (OSError, urllib.error.URLError, TimeoutError):
            pass
        time.sleep(0.25)
    raise TimeoutError(f"{label} did not become healthy; last_status={last_status}, payload={last_payload}")


def stop_process_tree(process: subprocess.Popen | None) -> None:
    if process is None or process.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    else:
        process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def tail(path: Path) -> str:
    if not path.exists():
        return ""
    try:
        return "\n".join(path.read_text(encoding="utf-8", errors="replace").splitlines()[-80:])
    except OSError:
        return ""


def error_code(payload: dict[str, Any]) -> str | None:
    value = payload.get("error")
    if isinstance(value, dict):
        return str(value.get("code") or "")
    return str(value or "") or None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-root", required=True, type=Path)
    parser.add_argument("--service-host-exe", required=True, type=Path)
    parser.add_argument("--temp-root", required=True, type=Path)
    args = parser.parse_args()

    if os.name != "nt":
        raise RuntimeError("This E2E must run on a Windows runner")
    repo_root = args.repo_root.resolve()
    service_host_exe = args.service_host_exe.resolve()
    work_root = args.temp_root.resolve()
    if not service_host_exe.is_file():
        raise FileNotFoundError(service_host_exe)
    work_root.mkdir(parents=True, exist_ok=True)
    api_data = work_root / "api-data"
    friend_data = work_root / "friend-data"
    v3_data = work_root / "v3-data"
    for directory in (api_data, friend_data, v3_data):
        directory.mkdir(parents=True, exist_ok=True)

    api_port = free_loopback_port()
    friend_port = free_loopback_port()
    api_base = f"http://127.0.0.1:{api_port}"
    friend_base = f"http://127.0.0.1:{friend_port}"
    session_secret = "ci-only-service-host-v2-secret-not-for-production"

    env = os.environ.copy()
    env.update({
        "RESEARCH_OS_PROVIDER": "mock",
        "RESEARCH_OS_DATA_DIR": str(api_data),
        "RESEARCH_OS_OWNER_DATA_ROOT": str(friend_data),
        "RESEARCH_OS_V3_DATA_DIR": str(v3_data),
        "RESEARCH_OS_SESSION_SECRET": session_secret,
        "RESEARCH_OS_API_HOST": "127.0.0.1",
        "RESEARCH_OS_API_PORT": str(api_port),
        "RESEARCH_OS_FRIEND_URL": friend_base,
        "RESEARCH_OS_FRIEND_OWNER": "owner",
        "RESEARCH_OS_REPO_ROOT": str(repo_root),
        "RESEARCH_OS_PYTHON_EXE": sys.executable,
        "RESEARCH_OS_REQUIRE_FRIEND_HEALTH": "true",
        "HOST": "127.0.0.1",
        "PORT": str(api_port),
    })
    env["PYTHONPATH"] = os.pathsep.join(str(path) for path in (
        repo_root,
        repo_root / "tools" / "research_os_api",
        repo_root / "tools" / "research_curator",
        repo_root / "owner_special",
    ))
    # Session issuance below runs in this test process; keep the same disposable
    # environment that the Friend and ServiceHost child processes will inherit.
    os.environ.update(env)

    friend_log_path = work_root / "friend-service.log"
    host_log_path = work_root / "service-host.log"
    friend_log = friend_log_path.open("w", encoding="utf-8")
    host_log = host_log_path.open("w", encoding="utf-8")
    friend_process: subprocess.Popen | None = None
    host_process: subprocess.Popen | None = None

    try:
        friend_script = repo_root / "owner_special" / "scripts" / "run_friend_service.py"
        friend_command = [
            sys.executable,
            str(friend_script),
            "--owner-id", "owner",
            "--host", "127.0.0.1",
            "--port", str(friend_port),
            "--data-root", str(friend_data),
            "--audit-path", str(friend_data / "audit.jsonl"),
            "--repository-root", str(repo_root),
        ]
        friend_process = subprocess.Popen(
            friend_command,
            cwd=str(repo_root),
            env=env,
            stdout=friend_log,
            stderr=subprocess.STDOUT,
        )
        wait_for_health(f"{friend_base}/owner/health", friend_process, "Owner Friend")
        provider_headers = {
            "Accept": "application/json",
            "X-Research-OS-Owner": "owner",
            "X-Research-OS-Profile": "default",
            "X-Research-OS-Session": "render-readiness",
        }
        provider_status, provider_payload = request_json(
            f"{friend_base}/owner/provider/health",
            headers=provider_headers,
            timeout=8,
        )
        if provider_status != 200 or provider_payload.get("connected") is not True or provider_payload.get("provider") != "owner-mock":
            raise RuntimeError(f"Mock Friend provider did not become ready: {provider_status} {provider_payload}")

        sys.path.insert(0, str(repo_root / "tools" / "research_os_api"))
        sys.path.insert(0, str(repo_root / "tools" / "research_curator"))
        from auth_session import issue_session
        from workspace_engine import Provenance, WorkspaceKnowledgeEngine

        engine = WorkspaceKnowledgeEngine(api_data)
        engine.create_workspace("Owner one", workspace_id="mine", owner_id="owner-one")
        engine.create_workspace("Owner two", workspace_id="other", owner_id="owner-two")
        engine.upsert_record(
            "mine",
            kind="document",
            title="Owner one evidence",
            content="owner-one private evidence",
            provenance=Provenance(source_type="document", source_id="same-source"),
            record_id="shared-record-id",
        )
        engine.upsert_record(
            "other",
            kind="document",
            title="Owner two evidence",
            content="owner-two private evidence",
            provenance=Provenance(source_type="document", source_id="same-source"),
            record_id="shared-record-id",
        )
        legacy_export = work_root / "legacy-workspace-v1.json"
        legacy_export.write_text(
            json.dumps({
                "schema_version": 1,
                "workspace": {"workspace_id": "legacy-unowned", "name": "Legacy"},
                "records": [],
            }),
            encoding="utf-8",
        )
        engine.import_workspace(legacy_export)

        owner_one_token = issue_session({"user_id": "owner-one", "email": "owner-one@example.test", "role": "owner"})
        owner_two_token = issue_session({"user_id": "owner-two", "email": "owner-two@example.test", "role": "owner"})

        host_process = subprocess.Popen(
            [str(service_host_exe)],
            cwd=str(service_host_exe.parent),
            env=env,
            stdout=host_log,
            stderr=subprocess.STDOUT,
        )
        wait_for_health(f"{api_base}/health", host_process, "Research OS Windows ServiceHost")

        status, payload = request_json(f"{api_base}/v2/workspaces")
        if status != 401:
            raise AssertionError(f"Unauthenticated workspace list should return 401, got {status}: {payload}")

        owner_one_headers = {"Accept": "application/json", "X-Research-OS-Session": owner_one_token}
        status, payload = request_json(f"{api_base}/v2/workspaces", headers=owner_one_headers)
        if status != 200:
            raise AssertionError(f"Owner one workspace list failed: {status}: {payload}")
        workspace_ids = [item.get("workspace_id") for item in payload.get("workspaces", [])]
        if workspace_ids != ["mine"]:
            raise AssertionError(f"Owner one saw an unexpected workspace set: {workspace_ids}")

        status, own_knowledge = request_json(
            f"{api_base}/v2/workspaces/mine/knowledge?q=private",
            headers=owner_one_headers,
        )
        if status != 200 or not any(item.get("content") == "owner-one private evidence" for item in own_knowledge.get("items", [])):
            raise AssertionError(f"Owner one could not read own knowledge: {status}: {own_knowledge}")

        status, foreign = request_json(
            f"{api_base}/v2/workspaces/other/knowledge?q=private",
            headers=owner_one_headers,
        )
        if status != 404 or error_code(foreign) != "workspace_not_found":
            raise AssertionError(f"Cross-owner knowledge must fail closed with 404: {status}: {foreign}")

        status, legacy = request_json(
            f"{api_base}/v2/workspaces/legacy-unowned/knowledge?q=legacy",
            headers=owner_one_headers,
        )
        if status != 404 or error_code(legacy) != "workspace_not_found":
            raise AssertionError(f"Ownerless legacy workspace must remain hidden: {status}: {legacy}")
        if error_code(legacy) != error_code(foreign):
            raise AssertionError("Foreign and ownerless workspace denial responses are distinguishable")

        owner_two_headers = {"Accept": "application/json", "X-Research-OS-Session": owner_two_token}
        status, payload = request_json(f"{api_base}/v2/workspaces", headers=owner_two_headers)
        if status != 200 or [item.get("workspace_id") for item in payload.get("workspaces", [])] != ["other"]:
            raise AssertionError(f"Owner two workspace list was not isolated: {status}: {payload}")
        status, own_two = request_json(
            f"{api_base}/v2/workspaces/other/knowledge?q=private",
            headers=owner_two_headers,
        )
        if status != 200 or not any(item.get("content") == "owner-two private evidence" for item in own_two.get("items", [])):
            raise AssertionError(f"Owner two could not read own knowledge: {status}: {own_two}")

        print("SERVICE_HOST_V2_OWNER_ISOLATION_E2E=PASS")
        print("SERVICE_HOST_ENTRYPOINT=render_server.py")
        print("AUTHENTICATION=PASS")
        print("CROSS_OWNER_AND_LEGACY_DENIAL=PASS")
        print("DISPOSABLE_DATA_ONLY=true")
        return 0
    except Exception:
        print("SERVICE_HOST_V2_OWNER_ISOLATION_E2E=FAIL")
        print("=== ServiceHost stdout/stderr ===")
        print(tail(host_log_path))
        print("=== Friend service stdout/stderr ===")
        print(tail(friend_log_path))
        api_error_log = api_data / "logs" / "service-api.err.log"
        api_output_log = api_data / "logs" / "service-api.out.log"
        print("=== API child stderr ===")
        print(tail(api_error_log))
        print("=== API child stdout ===")
        print(tail(api_output_log))
        raise
    finally:
        stop_process_tree(host_process)
        stop_process_tree(friend_process)
        friend_log.close()
        host_log.close()


if __name__ == "__main__":
    raise SystemExit(main())

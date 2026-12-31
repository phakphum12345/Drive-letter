"""Read-only MCP stdio adapter for the DCP native engine.

Supports the MCP 2026-07-28 stateless request envelope and the 2025-11-25
legacy initialize handshake for existing hosts. No inbound HTTP listener, OAuth
flow, shell, or write-capable engine function is exposed.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any

from tools.mcp_engine.engine import EngineError, diff_files, inspect_file
from tools.mcp_engine.crowdin_adapter import CrowdinAdapter, CrowdinAdapterError

PROTOCOL_VERSION = "2026-07-28"
LEGACY_PROTOCOL_VERSION = "2025-11-25"
SERVER_INFO = {"name": "dcp-native-mcp", "version": "0.2.0"}
SERVER_INFO_META_KEY = "io.modelcontextprotocol/serverInfo"
PROTOCOL_VERSION_META_KEY = "io.modelcontextprotocol/protocolVersion"
MAX_LINE_BYTES = 1024 * 1024
MAX_RESPONSE_BYTES = 1024 * 1024
DEFAULT_CALL_TIMEOUT_SECONDS = 15.0
CALL_TIMEOUT_ENV = "RESEARCH_OS_MCP_CALL_TIMEOUT_SECONDS"
TIMEOUT_ERROR_CODE = -32001
TIMEOUT_ERROR_MESSAGE = "Tool call timed out."
EOF_GRACE_SECONDS = 1.0


def _configured_call_timeout() -> float:
    raw = os.environ.get(CALL_TIMEOUT_ENV, "").strip()
    if not raw:
        return DEFAULT_CALL_TIMEOUT_SECONDS
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_CALL_TIMEOUT_SECONDS
    if not math.isfinite(value) or value <= 0:
        return DEFAULT_CALL_TIMEOUT_SECONDS
    return value


def _response(
    request_id: Any,
    result: dict[str, Any],
    *,
    modern: bool = False,
    cacheable: bool = False,
) -> dict[str, Any]:
    if modern:
        result.setdefault("_meta", {SERVER_INFO_META_KEY: SERVER_INFO})
        result.setdefault("resultType", "complete")
    if modern and cacheable:
        result.setdefault("ttlMs", 0)
        result.setdefault("cacheScope", "public")
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _error(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _text_result(value: dict[str, Any]) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": json.dumps(value, ensure_ascii=False, sort_keys=True)}],
        "structuredContent": value,
        "isError": False,
    }


def _tool_specs() -> list[dict[str, Any]]:
    return [
        {
            "name": "inspect_file",
            "description": "Read-only inspection of one existing file under the configured root; returns size, encoding and SHA-256.",
            "inputSchema": {
                "type": "object",
                "properties": {"path": {"type": "string", "minLength": 1}},
                "required": ["path"],
                "additionalProperties": False,
            },
        },
        {
            "name": "diff_files",
            "description": "Read-only comparison of two existing files under the configured root.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "left_path": {"type": "string", "minLength": 1},
                    "right_path": {"type": "string", "minLength": 1},
                },
                "required": ["left_path", "right_path"],
                "additionalProperties": False,
            },
        },
        {
            "name": "crowdin_list_projects",
            "description": "Read-only list of Crowdin projects available to the configured Crowdin token.",
            "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        },
        {
            "name": "crowdin_list_project_files",
            "description": "Read-only list of files in one numeric Crowdin project.",
            "inputSchema": {
                "type": "object",
                "properties": {"project_id": {"type": "string", "minLength": 1}},
                "required": ["project_id"],
                "additionalProperties": False,
            },
        },
    ]


def _dispatch(
    message: dict[str, Any],
    root: str,
    *,
    cancel_event: threading.Event | None = None,
) -> dict[str, Any] | None:
    if message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
        return _error(message.get("id"), -32600, "Invalid JSON-RPC request.")

    method = message["method"]
    request_id = message.get("id")
    is_notification = "id" not in message
    params = message.get("params")
    params = params if isinstance(params, dict) else {}
    envelope = params.get("_meta")
    envelope = envelope if isinstance(envelope, dict) else {}
    requested_version = envelope.get(PROTOCOL_VERSION_META_KEY)
    modern_request = requested_version == PROTOCOL_VERSION

    # 2026-07-28 discovery is a regular request, not an initialize handshake.
    if method == "server/discover":
        if not modern_request:
            return _error(request_id, -32022, "Unsupported protocol version.")
        return _response(request_id, {
            "supportedVersions": [PROTOCOL_VERSION],
            "capabilities": {"tools": {"listChanged": False}},
        }, modern=True, cacheable=True)

    # Retain compatibility with existing pre-2026 hosts, but never label their
    # handshake as 2026-07-28.
    if method == "initialize":
        init_params = message.get("params")
        if not isinstance(init_params, dict):
            return _error(request_id, -32602, "Invalid initialize params.")
        requested = init_params.get("protocolVersion")
        if requested != LEGACY_PROTOCOL_VERSION:
            return _error(request_id, -32022, "Unsupported protocol version.")
        return _response(request_id, {
            "protocolVersion": LEGACY_PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": SERVER_INFO,
        })
    if method == "notifications/initialized" or method == "notifications/cancelled":
        return None

    if not modern_request:
        # Non-discovery requests must be versioned either by the modern
        # per-request envelope or by the legacy initialize flow.
        if method not in ("ping", "tools/list", "tools/call"):
            return None if is_notification else _error(request_id, -32601, "Method not found.")
    elif method == "ping":
        # ping was removed from the modern protocol.
        return _error(request_id, -32601, "Method not found.")

    if method == "ping":
        return _response(request_id, {})
    if method == "tools/list":
        return _response(request_id, {"tools": _tool_specs()}, modern=modern_request, cacheable=modern_request)
    if method == "tools/call":
        params = message.get("params")
        if not isinstance(params, dict) or not isinstance(params.get("name"), str):
            return _error(request_id, -32602, "Invalid tools/call params.")
        name = params["name"]
        arguments = params.get("arguments", {})
        if not isinstance(arguments, dict):
            return _error(request_id, -32602, "Tool arguments must be an object.")
        allowed = {
            "inspect_file": {"path"},
            "diff_files": {"left_path", "right_path"},
            "crowdin_list_projects": set(),
            "crowdin_list_project_files": {"project_id"},
        }
        if name not in allowed:
            return _response(request_id, {
                "isError": True,
                "content": [{"type": "text", "text": "Unknown tool."}],
            }, modern=modern_request)
        if set(arguments) != allowed[name] or any(not isinstance(v, str) or not v for v in arguments.values()):
            return _error(request_id, -32602, "Invalid tool arguments.")
        if cancel_event is not None and cancel_event.is_set():
            return None
        try:
            if name == "inspect_file":
                value = inspect_file(root, arguments["path"])
            elif name == "diff_files":
                value = diff_files(root, arguments["left_path"], root, arguments["right_path"])
            else:
                adapter = CrowdinAdapter(os.environ.get("CROWDIN_PERSONAL_ACCESS_TOKEN", ""))
                if name == "crowdin_list_projects":
                    value = adapter.list_projects()
                else:
                    value = adapter.list_project_files(arguments["project_id"])
            if cancel_event is not None and cancel_event.is_set():
                return None
            return _response(request_id, _text_result(value), modern=modern_request)
        except CrowdinAdapterError as exc:
            return _response(request_id, {
                "content": [{"type": "text", "text": json.dumps({"status": "FAIL", "error": str(exc)}, ensure_ascii=False)}],
                "isError": True,
            }, modern=modern_request)
        except (EngineError, OSError, ValueError) as exc:
            safe_message = str(exc) if isinstance(exc, EngineError) else "Unable to inspect the requested file."
            return _response(request_id, {
                "content": [{"type": "text", "text": json.dumps({"status": "FAIL", "error": safe_message}, ensure_ascii=False)}],
                "isError": True,
            }, modern=modern_request)
    if is_notification:
        return None
    return _error(request_id, -32601, "Method not found.")


def _request_key(request_id: Any) -> str:
    return json.dumps(request_id, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


class _ResponseWriter:
    """Thread-safe, bounded, ordered JSON-RPC stdout writer."""

    def __init__(self, output_stream: Any) -> None:
        self._output = output_stream
        self._lock = threading.Lock()
        self._next_sequence = 0
        self._pending: dict[int, str | None] = {}
        self._closed = False

    @staticmethod
    def _encode(response: dict[str, Any]) -> str:
        encoded = json.dumps(response, ensure_ascii=False, separators=(",", ":"))
        if len(encoded.encode("utf-8")) > MAX_RESPONSE_BYTES:
            encoded = json.dumps(
                _error(response.get("id"), -32000, "Response exceeds the 1 MiB output limit."),
                separators=(",", ":"),
            )
        return encoded

    def emit(self, sequence: int, response: dict[str, Any]) -> None:
        with self._lock:
            if self._closed:
                return
            self._pending[sequence] = self._encode(response)
            self._flush_locked()

    def skip(self, sequence: int) -> None:
        with self._lock:
            if self._closed:
                return
            if sequence < self._next_sequence:
                return
            self._pending[sequence] = None
            self._flush_locked()

    def _flush_locked(self) -> None:
        while self._next_sequence in self._pending:
            encoded = self._pending.pop(self._next_sequence)
            self._next_sequence += 1
            if encoded is None:
                continue
            try:
                self._output.write(encoded + "\n")
                self._output.flush()
            except OSError:
                self._closed = True
                self._pending.clear()
                return

    def close(self) -> None:
        with self._lock:
            self._closed = True


class _RequestState:
    """One request with cancellation, timeout and completion state."""

    def __init__(
        self,
        *,
        sequence: int,
        request_id: Any,
        writer: _ResponseWriter,
        timeout: float,
        on_finish: Any,
    ) -> None:
        self.sequence = sequence
        self.request_id = request_id
        self.writer = writer
        self.timeout = timeout
        self.on_finish = on_finish
        self.cancel_event = threading.Event()
        self._lock = threading.Lock()
        self._finished = False
        self._timer: threading.Timer | None = None

    def start(self) -> None:
        timer = threading.Timer(self.timeout, self._on_timeout)
        timer.daemon = True
        with self._lock:
            if self._finished:
                timer.cancel()
                return
            self._timer = timer
        timer.start()

    def _on_timeout(self) -> None:
        with self._lock:
            if self._finished:
                return
            self._finished = True
            self._timer = None
        self.cancel_event.set()
        self.writer.emit(
            self.sequence,
            _error(self.request_id, TIMEOUT_ERROR_CODE, TIMEOUT_ERROR_MESSAGE),
        )
        self.on_finish(self)

    def finish(self, response: dict[str, Any] | None) -> bool:
        with self._lock:
            if self._finished:
                return False
            self._finished = True
            timer = self._timer
            self._timer = None
        if timer is not None:
            timer.cancel()
        if response is None:
            self.writer.skip(self.sequence)
        else:
            self.writer.emit(self.sequence, response)
        self.on_finish(self)
        return True

    def cancel(self) -> bool:
        with self._lock:
            if self._finished:
                return False
            self._finished = True
            timer = self._timer
            self._timer = None
        if timer is not None:
            timer.cancel()
        self.cancel_event.set()
        self.writer.skip(self.sequence)
        self.on_finish(self)
        return True


def serve(
    root: str,
    *,
    input_stream: Any | None = None,
    output_stream: Any | None = None,
    call_timeout: float | None = None,
    eof_grace: float = EOF_GRACE_SECONDS,
) -> int:
    try:
        resolved = Path(root).expanduser().resolve(strict=True)
        if not resolved.is_dir():
            raise ValueError("root is not a directory")
    except (OSError, ValueError):
        print("Configured root must be an existing directory.", file=sys.stderr)
        return 2

    timeout = _configured_call_timeout() if call_timeout is None else float(call_timeout)
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("call_timeout must be a positive finite number")

    in_stream = input_stream if input_stream is not None else sys.stdin.buffer
    out_stream = output_stream if output_stream is not None else sys.stdout
    writer = _ResponseWriter(out_stream)
    resolved_root = str(resolved)
    sequence_lock = threading.Lock()
    next_sequence = 0
    in_flight_lock = threading.Lock()
    in_flight_done = threading.Condition(in_flight_lock)
    in_flight: dict[tuple[str, str], _RequestState] = {}

    def allocate_sequence() -> int:
        nonlocal next_sequence
        with sequence_lock:
            sequence = next_sequence
            next_sequence += 1
            return sequence

    def finish_state(state: _RequestState, key: tuple[str, str]) -> None:
        with in_flight_done:
            if in_flight.get(key) is state:
                del in_flight[key]
            in_flight_done.notify_all()

    def run_tool_call(message: dict[str, Any], state: _RequestState) -> None:
        try:
            response = _dispatch(message, resolved_root, cancel_event=state.cancel_event)
        except Exception:
            response = _error(state.request_id, -32603, "Internal error.")
        state.finish(response)

    while True:
        raw = in_stream.readline(MAX_LINE_BYTES + 1)
        if not raw:
            break
        if len(raw) > MAX_LINE_BYTES:
            while raw and not raw.endswith(bytes([10])):
                raw = in_stream.readline(MAX_LINE_BYTES + 1)
            writer.emit(allocate_sequence(), _error(None, -32700, "Message exceeds the size limit."))
            continue
        try:
            message = json.loads(raw)
        except (json.JSONDecodeError, UnicodeDecodeError):
            writer.emit(allocate_sequence(), _error(None, -32700, "Parse error."))
            continue
        if not isinstance(message, dict):
            writer.emit(allocate_sequence(), _error(None, -32600, "Invalid JSON-RPC request."))
            continue
        method = message.get("method")
        if method == "notifications/cancelled":
            params = message.get("params")
            params = params if isinstance(params, dict) else {}
            target_id = params.get("requestId")
            key = ("tool", _request_key(target_id))
            with in_flight_done:
                state = in_flight.get(key)
            if state is not None:
                state.cancel()
            continue

        sequence = allocate_sequence()
        if method == "tools/call":
            request_id = message.get("id")
            key = ("tool", _request_key(request_id))
            with in_flight_done:
                duplicate = "id" in message and key in in_flight
                if not duplicate:
                    state = _RequestState(
                        sequence=sequence,
                        request_id=request_id,
                        writer=writer,
                        timeout=timeout,
                        on_finish=lambda item, state_key=key: finish_state(item, state_key),
                    )
                    in_flight[key] = state
            if duplicate:
                writer.emit(sequence, _error(request_id, -32600, "Duplicate in-flight request id."))
                continue
            state.start()
            worker = threading.Thread(
                target=run_tool_call,
                args=(message, state),
                name="mcp-tool-call",
                daemon=True,
            )
            worker.start()
            continue

        try:
            response = _dispatch(message, resolved_root)
        except Exception:
            response = _error(message.get("id"), -32603, "Internal error.")
        if response is None:
            writer.skip(sequence)
        else:
            writer.emit(sequence, response)

    # End of input: let fast calls complete briefly, then cancel remaining work
    # and return without waiting for daemon tool threads.
    deadline = time.monotonic() + max(0.0, float(eof_grace))
    with in_flight_done:
        while in_flight:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            in_flight_done.wait(remaining)
        remaining_states = list(in_flight.values())
    for state in remaining_states:
        state.cancel()
    writer.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="DCP read-only MCP stdio server")
    parser.add_argument("--root", required=True, help="Existing directory that bounds all file access")
    args = parser.parse_args(argv)
    return serve(args.root)


if __name__ == "__main__":
    raise SystemExit(main())

"""Protocol-level and official-client tests for the DCP read-only MCP stdio adapter."""
import asyncio
import io
import json
import queue
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.mcp_engine import server as mcp_server
from tools.mcp_engine.server import (
    DEFAULT_CALL_TIMEOUT_SECONDS,
    LEGACY_PROTOCOL_VERSION,
    PROTOCOL_VERSION,
    TIMEOUT_ERROR_CODE,
    _tool_specs,
)


class _PipeInput:
    """Blocking binary stdin substitute for in-process server tests."""

    def __init__(self):
        self._lines = queue.Queue()
        self._closed = False

    def feed(self, message):
        self._lines.put((json.dumps(message) + "\n").encode("utf-8"))

    def close(self):
        if not self._closed:
            self._closed = True
            self._lines.put(None)

    def readline(self, limit=-1):
        if self._closed and self._lines.empty():
            return b""
        item = self._lines.get(timeout=5)
        if item is None:
            return b""
        if limit is not None and limit >= 0 and len(item) > limit:
            return item[:limit]
        return item


class McpStdioServerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "a.txt").write_text("alpha\nbeta\n", encoding="utf-8")
        (self.root / "b.txt").write_text("alpha\ngamma\n", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def request(self, messages):
        payload = "".join(json.dumps(item) + "\n" for item in messages)
        result = subprocess.run(
            [sys.executable, "-m", "tools.mcp_engine.server", "--root", str(self.root)],
            input=payload, text=True, capture_output=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        return [json.loads(line) for line in result.stdout.splitlines() if line.strip()]

    def test_machine_readable_protocol_contract_matches_server_and_pinned_sdk(self):
        root = Path(__file__).resolve().parents[1]
        contract = json.loads(
            (root / "tools" / "mcp_engine" / "protocol_contract.json").read_text(encoding="utf-8")
        )
        requirements = (
            root / "tools" / "mcp_engine" / "test-requirements.txt"
        ).read_text(encoding="utf-8").splitlines()
        self.assertEqual(contract["transport"], "stdio")
        self.assertFalse(contract["remote_http_listener"])
        self.assertEqual(contract["protocol"]["modern_version"], PROTOCOL_VERSION)
        self.assertEqual(
            contract["protocol"]["legacy_compatibility_version"],
            LEGACY_PROTOCOL_VERSION,
        )
        self.assertEqual(contract["protocol"]["sdk"], {
            "package": "mcp",
            "version": "2.4.0",
            "requirements_file": "tools/mcp_engine/test-requirements.txt",
        })
        self.assertEqual(contract["capabilities"]["cancellation"], "notifications/cancelled")
        self.assertEqual(contract["limits"]["tool_timeout_seconds"], DEFAULT_CALL_TIMEOUT_SECONDS)
        self.assertEqual(contract["limits"]["tool_timeout_error_code"], TIMEOUT_ERROR_CODE)
        self.assertIn("mcp==2.4.0", requirements)
        self.assertFalse(contract["capabilities"]["write_tools"])
        self.assertEqual(
            {tool["name"] for tool in contract["tools"]},
            {tool["name"] for tool in _tool_specs()},
        )
        self.assertTrue(all(tool["operation"] == "READ_ONLY" for tool in contract["tools"]))

    def test_legacy_initialize_and_tools_list_expose_only_read_only_tools(self):
        replies = self.request([
            {"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}},
            },
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        ])
        self.assertEqual(replies[0]["result"]["protocolVersion"], "2025-11-25")
        names = {tool["name"] for tool in replies[1]["result"]["tools"]}
        self.assertEqual(names, {"inspect_file", "diff_files", "crowdin_list_projects", "crowdin_list_project_files"})

    def test_modern_discovery_has_correct_protocol_metadata(self):
        replies = self.request([{
            "jsonrpc": "2.0", "id": 1, "method": "server/discover",
            "params": {"_meta": {
                "io.modelcontextprotocol/protocolVersion": "2026-07-28",
                "io.modelcontextprotocol/clientCapabilities": {},
                "io.modelcontextprotocol/clientInfo": {"name": "test", "version": "1"},
            }},
        }])
        result = replies[0]["result"]
        self.assertEqual(result["supportedVersions"], ["2026-07-28"])
        self.assertEqual(result["resultType"], "complete")
        self.assertEqual(result["_meta"]["io.modelcontextprotocol/serverInfo"]["name"], "dcp-native-mcp")

    def test_modern_tools_list_exposes_registered_read_only_tools(self):
        replies = self.request([{
            "jsonrpc": "2.0", "id": 2, "method": "tools/list",
            "params": {"_meta": {"io.modelcontextprotocol/protocolVersion": "2026-07-28"}},
        }])
        names = {tool["name"] for tool in replies[0]["result"]["tools"]}
        self.assertEqual(names, {"inspect_file", "diff_files", "crowdin_list_projects", "crowdin_list_project_files"})

    def test_inspect_file_returns_hash_and_read_only_evidence(self):
        replies = self.request([{
            "jsonrpc": "2.0", "id": 3, "method": "tools/call",
            "params": {"_meta": {"io.modelcontextprotocol/protocolVersion": "2026-07-28"},
                       "name": "inspect_file", "arguments": {"path": "a.txt"}},
        }])
        value = replies[0]["result"]["structuredContent"]
        self.assertEqual(value["status"], "PASS")
        self.assertEqual(value["operation"], "READ_ONLY")
        self.assertEqual(len(value["sha256"]), 64)

    def test_diff_file_returns_diff(self):
        replies = self.request([{
            "jsonrpc": "2.0", "id": 4, "method": "tools/call",
            "params": {"_meta": {"io.modelcontextprotocol/protocolVersion": "2026-07-28"},
                       "name": "diff_files", "arguments": {"left_path": "a.txt", "right_path": "b.txt"}},
        }])
        value = replies[0]["result"]["structuredContent"]
        self.assertFalse(value["equal"])
        self.assertIn("-beta", value["diff"])
        self.assertIn("+gamma", value["diff"])

    def test_unknown_tool_is_rejected(self):
        replies = self.request([{
            "jsonrpc": "2.0", "id": 5, "method": "tools/call",
            "params": {"_meta": {"io.modelcontextprotocol/protocolVersion": "2026-07-28"},
                       "name": "copy_apply", "arguments": {}},
        }])
        self.assertTrue(replies[0]["result"]["isError"])

    def test_extra_arguments_are_rejected(self):
        replies = self.request([{
            "jsonrpc": "2.0", "id": 6, "method": "tools/call",
            "params": {"_meta": {"io.modelcontextprotocol/protocolVersion": "2026-07-28"},
                       "name": "inspect_file", "arguments": {"path": "a.txt", "apply": True}},
        }])
        self.assertEqual(replies[0]["error"]["code"], -32602)

    def test_path_traversal_is_denied(self):
        replies = self.request([{
            "jsonrpc": "2.0", "id": 7, "method": "tools/call",
            "params": {"_meta": {"io.modelcontextprotocol/protocolVersion": "2026-07-28"},
                       "name": "inspect_file", "arguments": {"path": "../outside.txt"}},
        }])
        self.assertTrue(replies[0]["result"]["isError"])

    def test_malformed_json_gets_parse_error(self):
        result = subprocess.run(
            [sys.executable, "-m", "tools.mcp_engine.server", "--root", str(self.root)],
            input="{bad json}\n", text=True, capture_output=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout)["error"]["code"], -32700)

    def test_oversized_message_is_rejected_and_server_recovers(self):
        payload = ("x" * (1024 * 1024 + 32)) + "\n" + json.dumps(
            {"jsonrpc": "2.0", "id": 9, "method": "ping"}
        ) + "\n"
        result = subprocess.run(
            [sys.executable, "-m", "tools.mcp_engine.server", "--root", str(self.root)],
            input=payload, text=True, capture_output=True, timeout=10,
        )
        replies = [json.loads(line) for line in result.stdout.splitlines() if line.strip()]
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(replies[0]["error"]["code"], -32700)
        self.assertEqual(replies[1]["id"], 9)
        self.assertEqual(replies[1]["result"], {})

    def test_oversized_tool_result_is_bounded_and_server_recovers(self):
        (self.root / "large-left.txt").write_text("a" * 600_000 + "\n", encoding="utf-8")
        (self.root / "large-right.txt").write_text("b" * 600_000 + "\n", encoding="utf-8")
        replies = self.request([
            {
                "jsonrpc": "2.0", "id": 10, "method": "tools/call",
                "params": {
                    "_meta": {"io.modelcontextprotocol/protocolVersion": "2026-07-28"},
                    "name": "diff_files",
                    "arguments": {"left_path": "large-left.txt", "right_path": "large-right.txt"},
                },
            },
            {
                "jsonrpc": "2.0", "id": 11, "method": "tools/list",
                "params": {"_meta": {"io.modelcontextprotocol/protocolVersion": "2026-07-28"}},
            },
        ])
        self.assertEqual(replies[0]["error"]["code"], -32000)
        self.assertIn("1 MiB output limit", replies[0]["error"]["message"])
        self.assertEqual(replies[1]["id"], 11)
        self.assertIn("inspect_file", {tool["name"] for tool in replies[1]["result"]["tools"]})

    def test_no_write_side_effects(self):
        before = sorted(p.name for p in self.root.iterdir())
        self.request([{
            "jsonrpc": "2.0", "id": 8, "method": "tools/call",
            "params": {"_meta": {"io.modelcontextprotocol/protocolVersion": "2026-07-28"},
                       "name": "inspect_file", "arguments": {"path": "a.txt"}},
        }])
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), before)

    def modern(self, request_id, method, **params):
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": method,
            "params": {
                "_meta": {"io.modelcontextprotocol/protocolVersion": PROTOCOL_VERSION},
                **params,
            },
        }

    def start_inprocess_server(self, *, call_timeout=5.0, eof_grace=0.15):
        pipe = _PipeInput()
        output = io.StringIO()
        result = {}

        def run():
            try:
                result["code"] = mcp_server.serve(
                    str(self.root),
                    input_stream=pipe,
                    output_stream=output,
                    call_timeout=call_timeout,
                    eof_grace=eof_grace,
                )
            except BaseException as exc:  # pragma: no cover - test failure detail
                result["error"] = exc

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        return pipe, output, thread, result

    @staticmethod
    def parsed_output(output):
        return [json.loads(line) for line in output.getvalue().splitlines() if line.strip()]

    def wait_for_replies(self, output, count, timeout=3.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            replies = self.parsed_output(output)
            if len(replies) >= count:
                return replies
            time.sleep(0.01)
        self.fail(f"expected {count} replies, saw {output.getvalue()!r}")

    def test_cancelled_in_flight_tool_call_suppresses_response_and_allows_next_request(self):
        started = threading.Event()
        release = threading.Event()

        def slow_inspect(root, path):
            started.set()
            if not release.wait(5):
                raise RuntimeError("test did not release slow tool")
            return {
                "status": "PASS", "operation": "READ_ONLY", "root": str(root),
                "path": path, "size_bytes": 0, "sha256": "0" * 64, "encoding": "utf-8",
            }

        pipe, output, thread, result = self.start_inprocess_server()
        with patch.object(mcp_server, "inspect_file", side_effect=slow_inspect):
            pipe.feed(self.modern(501, "tools/call", name="inspect_file", arguments={"path": "a.txt"}))
            self.assertTrue(started.wait(2), "slow tool call did not start")
            pipe.feed({
                "jsonrpc": "2.0",
                "method": "notifications/cancelled",
                "params": {"requestId": 501, "reason": "test cancellation"},
            })
            pipe.feed(self.modern(502, "tools/list"))
            replies = self.wait_for_replies(output, 1)
            self.assertEqual(replies[0]["id"], 502)
            self.assertIn("inspect_file", {tool["name"] for tool in replies[0]["result"]["tools"]})
            release.set()
            pipe.close()
            thread.join(2)
            self.assertFalse(thread.is_alive())
            self.assertEqual(result.get("code"), 0, result.get("error"))
            self.assertEqual([reply.get("id") for reply in self.parsed_output(output)], [502])

    def test_tool_timeout_returns_bounded_error_and_server_recovers(self):
        started = threading.Event()
        release = threading.Event()

        def slow_inspect(root, path):
            started.set()
            if not release.wait(5):
                raise RuntimeError("test did not release slow tool")
            return {"status": "PASS", "operation": "READ_ONLY"}

        pipe, output, thread, result = self.start_inprocess_server(call_timeout=0.15, eof_grace=0.1)
        with patch.object(mcp_server, "inspect_file", side_effect=slow_inspect):
            pipe.feed(self.modern(601, "tools/call", name="inspect_file", arguments={"path": "a.txt"}))
            self.assertTrue(started.wait(2), "slow tool call did not start")
            replies = self.wait_for_replies(output, 1)
            self.assertEqual(replies[0]["id"], 601)
            self.assertEqual(replies[0]["error"]["code"], TIMEOUT_ERROR_CODE)
            self.assertEqual(replies[0]["error"]["message"], "Tool call timed out.")
            pipe.feed(self.modern(602, "tools/list"))
            replies = self.wait_for_replies(output, 2)
            self.assertEqual([reply["id"] for reply in replies], [601, 602])
            self.assertIn("inspect_file", {tool["name"] for tool in replies[1]["result"]["tools"]})
            release.set()
            pipe.close()
            thread.join(2)
            self.assertFalse(thread.is_alive())
            self.assertEqual(result.get("code"), 0, result.get("error"))
            self.assertEqual([reply["id"] for reply in self.parsed_output(output)], [601, 602])

    def test_disconnect_cancels_in_flight_call_and_exits_without_response(self):
        started = threading.Event()
        release = threading.Event()

        def slow_inspect(root, path):
            started.set()
            if not release.wait(5):
                raise RuntimeError("test did not release slow tool")
            return {"status": "PASS", "operation": "READ_ONLY"}

        pipe, output, thread, result = self.start_inprocess_server(call_timeout=5.0, eof_grace=0.15)
        with patch.object(mcp_server, "inspect_file", side_effect=slow_inspect):
            pipe.feed(self.modern(701, "tools/call", name="inspect_file", arguments={"path": "a.txt"}))
            self.assertTrue(started.wait(2), "slow tool call did not start")
            close_started = time.monotonic()
            pipe.close()
            thread.join(2)
            elapsed = time.monotonic() - close_started
            self.assertFalse(thread.is_alive())
            self.assertEqual(result.get("code"), 0, result.get("error"))
            self.assertLess(elapsed, 2.0)
            self.assertEqual(output.getvalue(), "")
            release.set()
            time.sleep(0.1)
            self.assertEqual(output.getvalue(), "")


class OfficialMcpClientInteropTests(unittest.TestCase):
    """Exercise the actual stdio transport and modern negotiation in MCP SDK v2."""

    def test_official_sdk_discovers_lists_and_calls_only_read_tools(self):
        from mcp import Client, StdioServerParameters

        async def exercise():
            before = sorted(p.name for p in self.root.iterdir())
            params = StdioServerParameters(
                command=sys.executable,
                args=["-m", "tools.mcp_engine.server", "--root", str(self.root)],
            )
            async with Client(params) as client:
                self.assertEqual(client.protocol_version, "2026-07-28")
                self.assertEqual(client.server_info.name, "dcp-native-mcp")
                tools = await client.list_tools()
                self.assertEqual({tool.name for tool in tools.tools}, {"inspect_file", "diff_files", "crowdin_list_projects", "crowdin_list_project_files"})
                inspected = await client.call_tool("inspect_file", {"path": "a.txt"})
                self.assertFalse(inspected.is_error)
                self.assertEqual(inspected.structured_content["operation"], "READ_ONLY")
                denied = await client.call_tool("inspect_file", {"path": "../outside.txt"})
                self.assertTrue(denied.is_error)
            self.assertEqual(sorted(p.name for p in self.root.iterdir()), before)

        asyncio.run(exercise())

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "a.txt").write_text("alpha\nbeta\n", encoding="utf-8")
        (self.root / "b.txt").write_text("alpha\ngamma\n", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()


if __name__ == "__main__":
    unittest.main()

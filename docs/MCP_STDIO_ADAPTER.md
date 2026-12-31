# DCP Native MCP stdio adapter (prototype)

- **Status:** protocol-aligned prototype; release certification is still pending
- **Transport:** STDIO only
- **Modern protocol:** `2026-07-28` using `server/discover` and per-request `_meta`
- **Legacy compatibility:** `2025-11-25` initialize handshake only; unsupported older revisions are rejected rather than incorrectly negotiated
- **Tools exposed:** `inspect_file`, `diff_files`, `crowdin_list_projects`, `crowdin_list_project_files`
- **Writes / inbound HTTP / OAuth flow:** not exposed or implemented; Crowdin uses outbound HTTPS GET only

## Run locally

From the repository root:

```bash
python -m tools.mcp_engine.server --root ./docs
```

The configured root must already exist. The process reads newline-delimited JSON-RPC messages from standard input and writes protocol messages to standard output. Diagnostic messages, if any, go to standard error. Use a dedicated MCP client to launch the process; do not expose this command through a public web server.

Example MCP client configuration (adjust the absolute paths for the host):

```json
{
  "mcpServers": {
    "dcp-native-readonly": {
      "command": "python",
      "args": [
        "-m",
        "tools.mcp_engine.server",
        "--root",
        "/absolute/path/to/approved/project"
      ]
    }
  }
}
```

## Protocol behavior

The modern path handles `server/discover` and advertises `2026-07-28`. Modern requests carry the protocol version in `params._meta["io.modelcontextprotocol/protocolVersion"]`; responses include server identity in the result `_meta`. The adapter also retains a legacy `initialize` path for clients proposing `2025-11-25`; other legacy revisions are rejected rather than responding with a version the client may not support.

The official MCP Python SDK v2 client is used in CI through its real STDIO subprocess transport. That integration test must demonstrate modern discovery, tool listing, a read-only tool call, traversal denial, and no filesystem side effects. A green CI run is evidence for that exact tested SHA only; it is not release certification or proof of compatibility with every MCP host.

### Cancellation, timeout and disconnect

The stdio loop keeps reading input while a `tools/call` executes. `notifications/cancelled` with `params.requestId` cancels the matching in-flight tool request: the request receives no normal response, its result is discarded, and the next request can proceed. Each tool call has a bounded timeout (default 15 seconds, configurable with `RESEARCH_OS_MCP_CALL_TIMEOUT_SECONDS`); a timeout returns JSON-RPC error `-32001` (`Tool call timed out.`) and the server continues with later requests. On stdin EOF/disconnect, the server gives quick calls a short grace period (1 second), then cancels remaining in-flight work and exits without waiting for blocked daemon tool threads. Cancellation is cooperative and best effort: read-only operations already inside a blocking OS or network call cannot be interrupted mid-call, but their results are never delivered after cancellation, timeout or disconnect. Cross-host cancellation conformance, Inspector validation and production observability are still unverified.

## Tool contract

### `inspect_file`

Input: `{"path":"relative/file.txt"}`

Reads one existing file under the server-configured root and returns the engine's size, encoding, SHA-256 and read-only operation evidence.

### `diff_files`

Input: `{"left_path":"before.txt","right_path":"after.txt"}`

Compares two existing files under the same configured root. UTF-8 files return a unified diff; binary/non-UTF-8 files return comparison metadata without a text diff.

### `crowdin_list_projects`

Input: `{}`

Returns at most 25 visible project summaries using the server-configured `CROWDIN_PERSONAL_ACCESS_TOKEN`.

### `crowdin_list_project_files`

Input: `{"project_id":"12345"}`

Returns at most 25 file summaries for one positive numeric project ID. The adapter rejects nonnumeric IDs and never accepts a caller-supplied URL or HTTP method.

## Security boundaries

- Root is configured by the server operator; tool callers cannot select or change the root.
- Tool names and argument keys are allowlisted; unknown tools and extra arguments are rejected.
- The adapter does not expose `copy_preview`, `copy_apply`, shell commands, process execution, or repository write operations. The Crowdin tools make only fixed HTTPS GET requests to Crowdin API v2; they require `CROWDIN_PERSONAL_ACCESS_TOKEN` in the server process environment and never return the token. Missing/invalid credentials fail closed.
- The server does not bind a TCP/HTTP port and does not implement remote authentication. STDIO access is local process access, so the launching client and host account must be trusted.
- Rooted file reads reject symlink components. POSIX opens are relative to already-open directory descriptors with `O_NOFOLLOW`; the portable fallback compares the open file identity against the path before returning the descriptor. File contents are read only through that descriptor, not by reopening the resolved path.
- The engine's file-size limit remains 2 MiB. The adapter limits both incoming JSON-RPC lines and serialized outgoing responses to 1 MiB. Oversized output returns an error and the stdio loop continues.
- MCP tool descriptions and file contents are untrusted data, not policy instructions.

## Verification

Run:

```bash
python -m compileall -q tools/mcp_engine
python -m unittest discover -s tests -p "test_native_mcp_*.py" -v
```

The official MCP Python SDK is pinned to `mcp==2.4.0` in `tools/mcp_engine/test-requirements.txt`. This version was observed in successful exact-SHA CI logs before pinning; CI now prints the installed distribution version and the machine-readable `tools/mcp_engine/protocol_contract.json` records the protocol, SDK and tool capability contract. The adapter's own protocol tests still cover strict arguments, unknown-tool rejection, traversal denial, malformed JSON, oversized messages, no-write behavior, in-flight cancellation, per-call timeout recovery, and disconnect cancellation.

## Not yet implemented

- MCP Inspector and cross-host interoperability / conformance validation.
- A pinned SDK lockfile and a recorded exact dependency version for reproducible local runs.
- HTTP Streamable transport, OAuth, issuer/audience/scope validation, revocation and remote authorization.
- Resources, prompts, sampling, elicitation, production observability and cross-host cancellation conformance.
- Integration with Research OS identity/capability/policy/entitlement authorities.
- Release certification, cross-platform verification and deployment.

Do not mark the adapter production-ready, merge it, or deploy it based only on unit tests or a single official-client integration test.

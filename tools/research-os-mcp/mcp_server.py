#!/usr/bin/env python3
"""Research OS MCP server (stdio). Talks to Laravel platform at 127.0.0.1:8010."""
import sys, json, urllib.request

BASE = "http://127.0.0.1:8010"
HEADERS = {"Content-Type": "application/json", "X-Actor": "owner"}

def call(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, headers=HEADERS, method=method)
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.loads(r.read().decode())

TOOLS = [
    {"name": "research_generate", "description": "Ask local llama-16k model via Research OS",
     "inputSchema": {"type": "object", "properties": {"prompt": {"type": "string"}}, "required": ["prompt"]}},
    {"name": "research_operations", "description": "Research OS operations snapshot: status, provider, model, project",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "research_health", "description": "Laravel Research OS health",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "platform_identity", "description": "Resolve actor identity",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "platform_authorization", "description": "Decide if actor may do capability on resource",
     "inputSchema": {"type": "object", "properties": {"capability": {"type": "string"}, "resource": {"type": "string"}}, "required": ["capability", "resource"]}},
    {"name": "platform_workflow", "description": "Dispatch workflow command",
     "inputSchema": {"type": "object", "properties": {"command": {"type": "string"}, "topic": {"type": "string"}}, "required": ["command"]}},
    {"name": "platform_messaging", "description": "Publish message to topic",
     "inputSchema": {"type": "object", "properties": {"topic": {"type": "string"}, "text": {"type": "string"}}, "required": ["topic", "text"]}},
    {"name": "platform_evidence", "description": "Record evidence",
     "inputSchema": {"type": "object", "properties": {"kind": {"type": "string"}, "text": {"type": "string"}}, "required": ["text"]}},
    {"name": "platform_audit", "description": "Record audit event",
     "inputSchema": {"type": "object", "properties": {"action": {"type": "string"}}, "required": ["action"]}},
]

def run_tool(name, a):
    if name == "research_generate":
        r = call("POST", "/api/v1/platform/tools", {"tool": "generate", "input": {"prompt": a["prompt"]}})
        return (r.get("result") or {}).get("text") or json.dumps(r, ensure_ascii=False)
    if name == "research_operations":
        r = call("GET", "/api/v1/platform/operations")
        ro = r.get("research_os") or {}
        prov = (r.get("providers") or {}).get("active")
        models = [m.get("id") for m in ((r.get("adapter_models") or {}).get("data") or [])]
        projects = [p.get("display_name") for p in ((r.get("projects") or {}).get("projects") or [])]
        return "\n".join([
            "status: " + str(r.get("status")),
            "research_os_status: " + str(ro.get("status")),
            "research_os_version: " + str(ro.get("version")),
            "active_provider: " + str(prov),
            "models: " + ", ".join(str(m) for m in models),
            "projects: " + ", ".join(str(p) for p in projects),
            "memory: " + str(ro.get("memory")),
            "github: " + str(ro.get("github")),
        ])
    if name == "research_health":
        return json.dumps(call("GET", "/api/health"), ensure_ascii=False)
    if name == "platform_identity":
        return json.dumps(call("POST", "/api/v1/platform/identity", {}), ensure_ascii=False)
    if name == "platform_authorization":
        return json.dumps(call("POST", "/api/v1/platform/authorization",
                               {"capability": a["capability"], "resource": a["resource"]}), ensure_ascii=False)
    if name == "platform_workflow":
        return json.dumps(call("POST", "/api/v1/platform/workflow",
                               {"command": a["command"], "payload": {"topic": a.get("topic", "")}}), ensure_ascii=False)
    if name == "platform_messaging":
        return json.dumps(call("POST", "/api/v1/platform/messaging",
                               {"topic": a["topic"], "payload": {"text": a["text"]}}), ensure_ascii=False)
    if name == "platform_evidence":
        return json.dumps(call("POST", "/api/v1/platform/evidence",
                               {"evidence": {"kind": a.get("kind", "note"), "text": a["text"]}}), ensure_ascii=False)
    if name == "platform_audit":
        return json.dumps(call("POST", "/api/v1/platform/audit",
                               {"event": {"action": a["action"]}}), ensure_ascii=False)
    raise ValueError("unknown tool " + name)

def send(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()

for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    try:
        msg = json.loads(line)
    except Exception:
        continue
    mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
    if method == "initialize":
        send({"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": params.get("protocolVersion", "2024-11-05"),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "research-os", "version": "0.2.0"}}})
    elif method == "tools/list":
        send({"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}})
    elif method == "tools/call":
        try:
            text = run_tool(params.get("name"), params.get("arguments") or {})
            send({"jsonrpc": "2.0", "id": mid,
                  "result": {"content": [{"type": "text", "text": str(text)}], "isError": False}})
        except Exception as e:
            send({"jsonrpc": "2.0", "id": mid,
                  "result": {"content": [{"type": "text", "text": "error: " + str(e)}], "isError": True}})
    elif method == "ping":
        send({"jsonrpc": "2.0", "id": mid, "result": {}})
    elif mid is not None:
        send({"jsonrpc": "2.0", "id": mid,
              "error": {"code": -32601, "message": "method not found: " + str(method)}})

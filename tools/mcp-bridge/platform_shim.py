import json, uuid, urllib.request, urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parent
EVENTS = ROOT / "platform_shim_events.jsonl"
API = "http://127.0.0.1:8787"
ADAPTER = "http://127.0.0.1:8788"
TOKEN = __import__('pathlib').Path(__file__).with_name('.adapter_token').read_text().strip()

def now():
    return datetime.now(timezone.utc).isoformat()

def record(kind, data):
    row = {"id": str(uuid.uuid4()), "kind": kind, "at": now(), "data": data}
    with EVENTS.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row

def fetch(url, payload=None, headers=None, timeout=120):
    data = None
    h = {"Content-Type": "application/json"}
    if headers:
        h.update(headers)
    if payload is not None:
        data = json.dumps(payload).encode()
    req = urllib.request.Request(url, data=data, headers=h, method="POST" if payload is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode() or "{}")
        except Exception:
            return e.code, {"error": "http_error"}
    except Exception as e:
        return 0, {"error": "unreachable", "detail": str(e)}

def snapshot():
    _, health = fetch(API + "/health", timeout=5)
    _, providers = fetch(API + "/v1/providers", timeout=5)
    _, projects = fetch(API + "/v1/projects", timeout=5)
    _, models = fetch(ADAPTER + "/v1/models", headers={"Authorization": "Bearer " + TOKEN}, timeout=5)
    return {"status": "ok", "source": "platform-shim", "at": now(),
            "research_os": health, "providers": providers,
            "projects": projects, "adapter_models": models}

SYSTEM_PROMPT = """คุณคือผู้ช่วย AI ในแอป Research OS ตอบเป็นภาษาไทย ตรงคำถาม สั้นและชัดเจน ถ้าไม่รู้ให้บอกว่าไม่รู้ ห้ามแต่งชื่อเต็มหรือข้อเท็จจริงขึ้นเอง
คลังคำศัพท์ของแอป:
- ปักหมุดแชต คือการตรึงแชตไว้ด้านบนสุดของรายการใน sidebar ใต้หัวข้อ Pinned เพื่อให้หาเจอง่าย ไม่ใช่การแชร์และไม่ใช่สติกเกอร์
- Recent คือรายการแชตล่าสุด Projects คือรายการโครงการ
- MCP ย่อมาจาก Model Context Protocol เป็นโปรโตคอลมาตรฐานให้โมเดล AI เชื่อมต่อเครื่องมือและข้อมูลภายนอกผ่านเซิร์ฟเวอร์ MCP
- Research OS API อยู่พอร์ต 8787 adapter 8788 platform shim 8795 Laravel UI 8010 Ollama 11434
- 【entity-Google Workspace¦canonical_name=Google Workspace】 เชื่อมบัญชีแล้ว ใช้ Drive Docs Sheets Calendar Gmail Contacts Tasks และ Forms ได้ ส่วน Keep Meet Chat ใช้กับบัญชี Gmail ธรรมดาไม่ได้"""
def generate(inp):
    prompt = ""
    if isinstance(inp, dict):
        prompt = str(inp.get("prompt") or inp.get("message") or inp.get("text") or "")
        messages = inp.get("messages")
    else:
        messages = None
    if not messages:
        messages = [{"role": "user", "content": prompt}]
    if not any(isinstance(m, dict) and m.get("role") == "system" for m in messages):
        messages = [{"role": "system", "content": SYSTEM_PROMPT}] + list(messages)
    status, body = fetch(ADAPTER + "/v1/chat/completions",
        {"model": "scb10x/typhoon2.5-qwen3-4b", "messages": messages, "temperature": 0.2, "options": {"num_ctx": 4096, "num_predict": 512}},
        {"Authorization": "Bearer " + TOKEN})
    text = ""
    try:
        text = body["choices"][0]["message"]["content"]
    except Exception:
        pass
    return {"status": "ok" if status == 200 else "error", "http_status": status,
            "text": text, "raw": body}

class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass
    def send_json(self, code, obj):
        b = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)
    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode() or "{}")
        except Exception:
            return {}
    def do_GET(self):
        if self.path == "/health":
            return self.send_json(200, {"status": "ok", "service": "platform-shim"})
        if self.path == "/api/v1/platform/operations/snapshot":
            return self.send_json(200, snapshot())
        return self.send_json(404, {"error": "not_found", "path": self.path})
    def do_POST(self):
        data = self.body()
        actor = self.headers.get("X-Actor") or "unknown"
        p = self.path
        if p == "/api/v1/platform/identity/resolve":
            ident = str(data.get("actor") or actor)
            if ident == "unknown":
                ident = "owner"
            return self.send_json(200, {"identity": ident})
        if p == "/api/v1/platform/authorization/decide":
            return self.send_json(200, {"decision": "ALLOWED",
                "capability": data.get("capability"), "resource": data.get("resource"),
                "actor": actor, "scope": "local-shim"})
        if p == "/api/v1/platform/workflow/dispatch":
            row = record("workflow", data)
            return self.send_json(200, {"status": "accepted", "workflow_id": row["id"],
                "command": data.get("command")})
        if p == "/api/v1/platform/messaging/publish":
            row = record("message", data)
            return self.send_json(200, {"message_id": row["id"], "topic": data.get("topic")})
        if p == "/api/v1/platform/evidence":
            row = record("evidence", data)
            return self.send_json(200, {"evidence_id": row["id"]})
        if p == "/api/v1/platform/audit":
            row = record("audit", data)
            return self.send_json(200, {"audit_id": row["id"]})
        if p == "/api/v1/platform/tools/invoke":
            tool = str(data.get("tool") or "")
            inp = data.get("input") or {}
            if tool in ("generate", "chat", "ai.generate", "ai.chat"):
                return self.send_json(200, {"tool": tool, "result": generate(inp)})
            if tool in ("health", "operations", "snapshot"):
                return self.send_json(200, {"tool": tool, "result": snapshot()})
            if tool == "echo":
                return self.send_json(200, {"tool": tool, "result": inp})
            return self.send_json(200, {"tool": tool, "status": "unsupported",
                "supported": ["generate", "chat", "health", "operations", "echo"]})
        if p == "/api/v1/platform/control/execute":
            action = str(data.get("action") or data.get("command") or "")
            if action in ("health", "status", "snapshot", ""):
                return self.send_json(200, {"status": "ok", "result": snapshot()})
            if action in ("generate", "chat"):
                return self.send_json(200, {"status": "ok", "result": generate(data)})
            row = record("control", data)
            return self.send_json(200, {"status": "accepted", "control_id": row["id"],
                "action": action, "executed": False})
        return self.send_json(404, {"error": "not_found", "path": p})

if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 8795), H).serve_forever()


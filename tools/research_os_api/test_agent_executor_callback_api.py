from __future__ import annotations

import hashlib
import hmac
import json
import os
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import agent_server
from agent_orchestrator import AgentOrchestrator
from cloud_local_store import CloudLocalStore
from orchestration_durable_store import DurableOrchestrationStore


class AgentExecutorCallbackApiTests(unittest.TestCase):
    def setUp(self):
        self.original_orchestrator = agent_server.ORCHESTRATOR
        self.original_secret = os.environ.get("RESEARCH_OS_EXECUTOR_CALLBACK_SECRET")
        self.secret = hashlib.sha256(b"research-os-callback-test-fixture").hexdigest()
        os.environ["RESEARCH_OS_EXECUTOR_CALLBACK_SECRET"] = self.secret
        self.temp = tempfile.TemporaryDirectory()
        self.db = CloudLocalStore(sqlite_path=Path(self.temp.name) / "callbacks.sqlite3")
        self.store = DurableOrchestrationStore(self.db)
        self.store.create_run("owner-a", {
            "run_id": "run-a", "owner_id": "owner-a", "status": "running",
            "steps": [{"step_id": "step-a", "status": "running"}], "events": [],
        })
        self.claim = self.store.acquire_claim("owner-a", "run-a", "worker-a")
        self.key = self.store.derive_dispatch_idempotency_key(
            owner_id="owner-a", run_id="run-a", step_id="step-a", attempt=1,
            executor_id="research_os.agent_task_queue", operation="agent_task.submit",
        )
        intent = self.store.prepare_dispatch(
            self.claim, step_id="step-a", attempt=1, idempotency_key=self.key,
            executor_id="research_os.agent_task_queue", operation="agent_task.submit",
            request_payload={"objective": "test callback"},
        )
        self.store.transition_dispatch(
            self.claim, self.key, expected_status="prepared", status="dispatching",
        )
        self.fingerprint = intent["request_fingerprint"]
        agent_server.ORCHESTRATOR = AgentOrchestrator(durable_store=self.store, require_permission_grants=False)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), agent_server.AgentResearchOSHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}/v1/agents/orchestrations/callbacks"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        agent_server.ORCHESTRATOR = self.original_orchestrator
        if self.original_secret is None:
            os.environ.pop("RESEARCH_OS_EXECUTOR_CALLBACK_SECRET", None)
        else:
            os.environ["RESEARCH_OS_EXECUTOR_CALLBACK_SECRET"] = self.original_secret
        self.db.close()
        self.temp.cleanup()

    def _send_callback(self, *, callback_id="callback-1", payload=None, signature_override=None):
        body = {
            "callback_id": callback_id,
            "idempotency_key": self.key,
            "request_fingerprint": self.fingerprint,
            "task_id": "task-1",
            "status": "completed",
            "payload": payload or {"result": {"ok": True}},
            "owner_id": "attacker-forged-owner",
            "run_id": "attacker-forged-run",
        }
        raw = json.dumps(body, separators=(",", ":")).encode("utf-8")
        timestamp = str(int(time.time()))
        executor_id = "research_os.agent_task_queue"
        digest = hmac.new(
            self.secret.encode("utf-8"),
            timestamp.encode("ascii") + b"." + executor_id.encode("utf-8") + b"." + raw,
            hashlib.sha256,
        ).hexdigest()
        headers = {
            "Content-Type": "application/json",
            "Content-Length": str(len(raw)),
            "X-Research-OS-Callback-Timestamp": timestamp,
            "X-Research-OS-Callback-Signature": signature_override or ("sha256=" + digest),
            "X-Research-OS-Executor-ID": "research_os.agent_task_queue",
        }
        request = urllib.request.Request(self.url, data=raw, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_signed_callback_is_accepted_without_session_and_owner_is_server_derived(self):
        status, response = self._send_callback()
        self.assertEqual(202, status)
        self.assertEqual("candidate", response["callback"]["applicability"])
        callbacks = self.store.list_executor_callbacks("owner-a", "run-a")
        self.assertEqual(1, len(callbacks))
        self.assertEqual("owner-a", callbacks[0]["owner_id"])
        self.assertEqual("run-a", callbacks[0]["run_id"])

    def test_exact_duplicate_callback_is_idempotent(self):
        self.assertEqual(202, self._send_callback()[0])
        status, response = self._send_callback()
        self.assertEqual(200, status)
        self.assertEqual("duplicate", response["callback"]["applicability"])

    def test_invalid_signature_is_rejected(self):
        status, response = self._send_callback(signature_override="sha256=invalid")
        self.assertEqual(401, status)
        self.assertEqual("callback_signature_invalid", response["error"])

    def test_executor_identity_must_match_dispatch_intent(self):
        body = {
            "callback_id": "callback-other-executor",
            "idempotency_key": self.key,
            "request_fingerprint": self.fingerprint,
            "task_id": "task-1",
            "status": "completed",
            "payload": {"result": {"ok": True}},
        }
        raw = json.dumps(body, separators=(",", ":")).encode("utf-8")
        timestamp = str(int(time.time()))
        executor_id = "forged.executor"
        digest = hmac.new(
            self.secret.encode(),
            timestamp.encode() + b"." + executor_id.encode("utf-8") + b"." + raw,
            hashlib.sha256,
        ).hexdigest()
        request = urllib.request.Request(
            self.url, data=raw, method="POST",
            headers={
                "Content-Type": "application/json",
                "X-Research-OS-Callback-Timestamp": timestamp,
                "X-Research-OS-Callback-Signature": "sha256=" + digest,
                "X-Research-OS-Executor-ID": "forged.executor",
            },
        )
        try:
            urllib.request.urlopen(request, timeout=5)
            self.fail("executor mismatch should be rejected")
        except urllib.error.HTTPError as exc:
            self.assertEqual(403, exc.code)


if __name__ == "__main__":
    unittest.main()

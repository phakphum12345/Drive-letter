from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from v2_observability import (
    ALERT_RULES,
    correlation_id,
    diagnostics_bundle,
    evaluate_alerts,
    normalize_route,
    readiness_snapshot,
    record_request,
    request_metrics_snapshot,
    reset_request_metrics,
    redact,
    structured_event,
    write_diagnostics_bundle,
)


class V2ObservabilityTests(unittest.TestCase):
    def test_redaction_removes_nested_secret_values(self) -> None:
        payload = redact(
            {
                "api_key": "secret-value",
                "nested": {"Authorization": "Bearer hidden", "safe": "visible"},
                "items": [{"token": "hidden", "status": "ok"}],
            }
        )
        self.assertEqual(payload["api_key"], "[REDACTED]")
        self.assertEqual(payload["nested"]["Authorization"], "[REDACTED]")
        self.assertEqual(payload["nested"]["safe"], "visible")
        self.assertEqual(payload["items"][0]["token"], "[REDACTED]")

    def test_structured_event_contains_correlation_run_and_task_ids(self) -> None:
        event = structured_event(
            "orchestration.test",
            correlation="corr-123",
            run_id="run-1",
            task_id="task-1",
            detail={"status": "ok"},
        )
        self.assertEqual(event["correlation_id"], "corr-123")
        self.assertEqual(event["run_id"], "run-1")
        self.assertEqual(event["task_id"], "task-1")
        self.assertEqual(event["detail"]["status"], "ok")


    def test_correlation_id_rejects_unsafe_values(self) -> None:
        self.assertEqual(correlation_id("trace-123.safe"), "trace-123.safe")
        generated = correlation_id("invalid correlation id")
        self.assertRegex(generated, r"^[0-9a-f]{32}$")

    def test_request_metrics_normalize_routes_and_bound_cardinality(self) -> None:
        reset_request_metrics()
        record_request("GET", "/api/v1/jobs/job-secret-123/evidence?token=do-not-log", 200, 12.5)
        record_request("POST", "/api/v1/jobs/job-secret-456/transition", 409, 7.5)
        record_request("GET", "/v1/auth/session/secret-id", 401, 5)
        metrics = request_metrics_snapshot()
        self.assertEqual(metrics["requests_total"], 3)
        self.assertEqual(metrics["responses_by_status"], {"200": 1, "401": 1, "409": 1})
        self.assertEqual(metrics["requests_by_route"]["GET /api/v1/jobs/:job_id"], 1)
        self.assertEqual(metrics["requests_by_route"]["POST /api/v1/jobs/:job_id"], 1)
        self.assertEqual(metrics["requests_by_route"]["GET /v1/auth/*"], 1)
        self.assertNotIn("job-secret", json.dumps(metrics))
        self.assertNotIn("do-not-log", json.dumps(metrics))
        self.assertEqual(metrics["duration_ms"]["average"], 8.333)


    def test_readiness_and_bundle_are_secret_safe(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, patch.dict(
            os.environ,
            {
                "RESEARCH_OS_DATA_DIR": tmp,
                "RESEARCH_OS_PROVIDER": "mock",
                "RESEARCH_OS_FAKE_TOKEN": "must-not-leak",
            },
            clear=False,
        ):
            readiness = readiness_snapshot(tmp)
            self.assertTrue(readiness["ready"])
            self.assertTrue(readiness["storage"]["writable"])
            self.assertEqual(readiness["provider"]["provider"], "mock")

            bundle = diagnostics_bundle(tmp)
            self.assertEqual(bundle["environment"]["RESEARCH_OS_FAKE_TOKEN"], "[REDACTED]")
            serialized = json.dumps(bundle)
            self.assertNotIn("must-not-leak", serialized)

            target = Path(tmp) / "diagnostics" / "bundle.json"
            written = write_diagnostics_bundle(target, tmp)
            self.assertEqual(written, target)
            self.assertTrue(target.exists())
            self.assertNotIn("must-not-leak", target.read_text(encoding="utf-8"))
            self.assertIn("alerts", bundle)
            self.assertFalse(bundle["alerts"]["delivery"]["configured"])
            self.assertLessEqual(len(bundle["alerts"]["rules"]), 20)

    def test_alert_evaluation_fires_on_live_signals(self) -> None:
        reset_request_metrics()
        for _ in range(5):
            record_request("GET", "/health", 503, 1.0)
        result = evaluate_alerts(
            metrics=request_metrics_snapshot(),
            readiness={"storage": {"ready": False, "writable": False}, "provider": {"ready": False}},
            storage={"available": True, "free_ratio": 0.05},
            runtime={"task_queue": "active", "event_bus": "active"},
            durable={"delivery_failed": 2},
            telemetry={"queue_age_seconds": 600, "expired_leases": 3, "disconnected_agents": 1},
        )
        by_id = {rule["rule_id"]: rule for rule in result["rules"]}
        self.assertEqual(result["status"], "firing")
        self.assertTrue(result["delivery"]["configured"] is False)
        for rule_id in (
            "api_5xx_errors", "storage_not_writable", "storage_capacity_low",
            "provider_not_ready", "queue_age_high", "expired_leases_present",
            "agent_disconnected", "failed_event_deliveries",
        ):
            self.assertIn(rule_id, by_id)
            self.assertEqual(by_id[rule_id]["status"], "firing", by_id[rule_id])
        self.assertEqual(result["counts"]["firing"], 8)
        self.assertEqual(by_id["runtime_components"]["status"], "ok")
        self.assertEqual(len(result["rules"]), len(ALERT_RULES))

    def test_alert_evaluation_ok_and_unknown_without_sources(self) -> None:
        healthy = evaluate_alerts(
            metrics={"responses_by_status": {"200": 10}},
            readiness={"storage": {"ready": True, "writable": True}, "provider": {"ready": True}},
            storage={"available": True, "free_ratio": 0.5},
            runtime={"task_queue": "active", "event_bus": "active"},
            durable={"delivery_failed": 0},
            telemetry={"queue_age_seconds": 1, "expired_leases": 0, "disconnected_agents": 0},
        )
        self.assertEqual(healthy["status"], "ok")
        self.assertEqual(healthy["counts"]["firing"], 0)
        self.assertEqual(healthy["counts"]["unknown"], 0)

        missing = evaluate_alerts()
        self.assertEqual(missing["status"], "unknown")
        by_id = {rule["rule_id"]: rule for rule in missing["rules"]}
        for rule_id in ("queue_age_high", "expired_leases_present", "agent_disconnected"):
            self.assertEqual(by_id[rule_id]["status"], "unknown")
        self.assertEqual(len(missing["rules"]), len(ALERT_RULES))


if __name__ == "__main__":
    unittest.main()

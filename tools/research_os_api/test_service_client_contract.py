from __future__ import annotations

import re
import unittest
from pathlib import Path


SPEC = Path(__file__).parent / "service_client" / "openapi.yaml"


class ExternalAgentServiceContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = SPEC.read_text(encoding="utf-8")

    def test_contract_is_explicitly_draft_and_separate_from_live_openapi(self):
        self.assertIn("x-implementation-status: DRAFT_CONTRACT_ONLY", self.text)
        self.assertIn("x-owner-issue:", self.text)
        self.assertIn("x-consumer-issue:", self.text)
        self.assertNotIn("servers:", self.text)
        self.assertIn("DRAFT CONTRACT", (SPEC.parents[3] / "docs" / "RESEARCH_OS_EXTERNAL_AGENT_SERVICE_API.md").read_text(encoding="utf-8"))

    def test_all_openapi_schema_references_resolve(self):
        schemas = self.text.split("  schemas:\n", 1)[1]
        definitions = set(re.findall(r"^    ([A-Za-z][A-Za-z0-9]+):$", schemas, re.MULTILINE))
        references = set(re.findall(r"\$ref:\s*[\"']?#/components/schemas/([A-Za-z][A-Za-z0-9]+)", self.text))
        self.assertEqual(sorted(references - definitions), [])

    def test_initial_surface_contains_only_catalog_and_read_only_analysis(self):
        for route in (
            "/service/v1/agents:",
            "/service/v1/agents/readiness:",
            "/service/v1/analysis/missions:",
            "/service/v1/analysis/missions/{mission_id}:",
            "/service/v1/analysis/missions/{mission_id}/timeline:",
        ):
            self.assertIn(route, self.text)
        for forbidden in (
            "/execute:",
            "/github/",
            "/shell",
            "/filesystem",
            "/deploy",
            "/merge",
            "/repository/write",
        ):
            self.assertNotIn(forbidden, self.text)

    def test_every_operation_requires_service_bearer_authentication(self):
        self.assertIn("ResearchOSServiceBearer:", self.text)
        self.assertIn("scheme: bearer", self.text)
        self.assertGreaterEqual(self.text.count("ResearchOSServiceBearer: []"), 5)

    def test_mission_list_filter_supports_unknown_lifecycle_state(self):
        status_filter = self.text.split("- name: status", 1)[1].split("- name: limit", 1)[0]
        self.assertIn("unknown", status_filter)

    def test_mission_response_supports_all_orchestration_lifecycle_states(self):
        mission = self.text.split("    AnalysisMission:", 1)[1].split("    AnalysisStep:", 1)[0]
        for state in ("planned", "interrupted", "awaiting_confirmation", "reconciliation_required", "unknown"):
            self.assertIn(state, mission)

    def test_idempotent_replay_accepts_every_mission_lifecycle_state(self):
        accepted = self.text.split("    AnalysisMissionAccepted:", 1)[1].split(
            "    AnalysisMissionPage:", 1
        )[0]
        mission = self.text.split("    AnalysisMission:", 1)[1].split(
            "    AnalysisStep:", 1
        )[0]
        for state in (
            "accepted", "planned", "queued", "running", "awaiting_confirmation",
            "blocked", "completed", "failed", "cancelled", "interrupted",
            "reconciliation_required", "unknown",
        ):
            self.assertIn(state, accepted)
            self.assertIn(state, mission)

    def test_findings_evidence_and_timeline_correlation_are_bounded(self):
        finding = self.text.split("    AnalysisFinding:", 1)[1].split(
            "    IssueProposal:", 1
        )[0]
        timeline = self.text.split("    MissionTimeline:", 1)[1].split(
            "    ServiceError:", 1
        )[0]
        self.assertIn("maxLength: 300", finding)
        self.assertIn("correlation_id:", timeline)
        self.assertIn("maxLength: 128", timeline)

    def test_readiness_publishes_authoritative_policy_version(self):
        readiness = self.text.split("    AgentReadiness:", 1)[1].split("    CreateAnalysisMissionRequest:", 1)[0]
        self.assertIn("required: [contract_version, state, policy_version, checked_at]", readiness)
        self.assertIn("Authoritative active analysis policy version", readiness)

    def test_submission_is_idempotent_and_source_sha_bound(self):
        for marker in (
            "Idempotency-Key",
            "X-Correlation-ID",
            "source_sha:",
            "task_revision:",
            "policy_version:",
            "request fingerprint",
            "different canonical request fingerprint",
            '"412":',
            "Expected policy version does not match",
            "^[0-9a-f]{40}$",
        ):
            self.assertIn(marker, self.text)

    def test_request_cannot_supply_identity_or_provider_authority(self):
        request = self.text.split("    CreateAnalysisMissionRequest:", 1)[1].split(
            "    SourceBinding:", 1
        )[0]
        for forbidden in (
            "owner_id:",
            "tenant_id:",
            "principal_id:",
            "provider:",
            "model:",
            "scopes:",
            "permissions:",
            "github_token:",
            "api_key:",
        ):
            self.assertNotIn(forbidden, request)

    def test_untrusted_project_evidence_is_bounded_and_explicit(self):
        for marker in (
            "maxItems: 100",
            "maxLength: 4000",
            "trust:",
            "const: untrusted",
            "content_sha256:",
        ):
            self.assertIn(marker, self.text)

    def test_result_contract_keeps_agent_output_advisory_and_evidence_linked(self):
        for marker in (
            "confidence:",
            "alternative_hypotheses:",
            "evidence_refs:",
            "result_hash:",
            "ledger_ref:",
            "evidence_hash:",
            "reconciliation_required",
        ):
            self.assertIn(marker, self.text)

    def test_token_binding_declares_issuer_audience_and_lifecycle(self):
        for marker in (
            "x-token-binding:",
            "research-os-external-agent-service",
            "issuer:",
            "audience:",
            "client-id:",
            "tenant-mapping:",
            "policy-version:",
            "expiry:",
            "rotation:",
            "revocation:",
        ):
            self.assertIn(marker, self.text)

    def test_each_operation_declares_one_read_or_analysis_scope(self):
        operations = re.findall(r"operationId: (\w+)\n(?:    .*\n)*?      x-required-scope: ([\w:]+)", self.text)
        self.assertEqual(
            dict(operations),
            {
                "listServiceAgents": "agent:catalog:read",
                "getServiceAgentReadiness": "agent:catalog:read",
                "createAnalysisMission": "agent:analysis:create",
                "listAnalysisMissions": "agent:run:read",
                "getAnalysisMission": "agent:run:read",
                "getAnalysisMissionTimeline": "agent:run:read",
            },
        )
        self.assertEqual(self.text.count("x-required-scope:"), 6)

    def test_scopes_are_separated_by_read_catalog_create_analysis_and_read_runs(self):
        doc = (SPEC.parents[3] / "docs" / "RESEARCH_OS_EXTERNAL_AGENT_SERVICE_API.md").read_text(
            encoding="utf-8"
        )
        for scope in (
            "agent:catalog:read",
            "agent:analysis:create",
            "agent:run:read",
        ):
            self.assertIn(scope, doc)


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

from decimal import Decimal
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from agent_orchestrator import AgentOrchestrator
from agent_provider_executor import GovernedAgentProviderExecutor
from agent_runtime import AgentTaskQueue, SharedContextStore
from budgets import BudgetLimit
from cloud_local_store import CloudLocalStore
from resource_control_durable_store import DurableResourceControlStore
from execution_contract import MeasuredExecution
from policy import PolicyEffect, PolicyRule
from resource_control_plane import ResourceControlPlane
from resource_control_provider import ProviderControlRequest, ProviderResourceControlAdapter
from resource_governance import Entitlement, Limit, QuotaDimension, Usage, Window


def _executor(*, store_path: Path, request_limit: int = 10, provider_failure: Exception | None = None):
    cloud_store = CloudLocalStore(sqlite_path=store_path)
    durable_store = DurableResourceControlStore(cloud_store)
    plane = ResourceControlPlane(durable_store=durable_store)
    plane.register_principal(
        "owner-1",
        Entitlement(
            "pro",
            scopes=frozenset({"agent:run"}),
            limits=(Limit(QuotaDimension.REQUESTS, Window.HOUR, request_limit),),
            max_concurrency=2,
        ),
        BudgetLimit("USD", Decimal("10.00")),
    )
    plane.add_policy_rule(
        PolicyRule(
            rule_id="agent-run",
            effect=PolicyEffect.ALLOW,
            required_scopes=frozenset({"agent:run"}),
            principal_types=frozenset({"user"}),
        )
    )
    adapter = ProviderResourceControlAdapter(plane)
    observed = {"calls": 0, "principal_id": None, "prompt": None}

    def resolve_request(task, trusted_principal_id):
        observed["resolver_context"] = dict(task.context)
        return ProviderControlRequest(
            request_id=task.task_id,
            principal_id=trusted_principal_id,
            objective=task.objective,
            provider="local",
            model="test-model",
            estimated_usage=Usage(requests=1, tokens=12),
            estimated_cost=Decimal("0.10"),
            currency="USD",
            scopes=frozenset({"agent:run"}),
            idempotency_key=f"agent-task-{task.task_id}",
            available_providers=("local",),
            requested_agent=task.selected_agent,
            allow_agent_fallback=False,
            allow_provider_fallback=False,
        )

    def build_prompt(task, context):
        # This test prompt builder deliberately uses only the authorized task
        # objective; context fields never become principal or policy authority.
        return f"Analyze this task: {task.objective}"

    def call_provider(execution_context, prompt):
        observed["calls"] += 1
        observed["principal_id"] = execution_context.principal_id
        observed["prompt"] = prompt
        if provider_failure is not None:
            raise provider_failure
        return {
            "text": "governed test inference",
            "provider": execution_context.provider,
            "model": execution_context.model,
        }

    def measure_provider(raw, execution_context):
        return MeasuredExecution(
            value=raw,
            usage=Usage(requests=1, tokens=8),
            cost=Decimal("0.02"),
            currency="USD",
        )

    executor = GovernedAgentProviderExecutor(
        adapter,
        request_resolver=resolve_request,
        prompt_builder=build_prompt,
        provider_caller=call_provider,
        provider_measurer=measure_provider,
    )
    return executor, plane, observed


class GovernedAgentProviderExecutorTests(unittest.TestCase):
    def test_agent_task_completes_only_after_governed_measured_provider_call(self):
        with tempfile.TemporaryDirectory() as tmp:
            executor, plane, observed = _executor(store_path=Path(tmp) / "resource-control.sqlite3")
            runtime = AgentTaskQueue(
                context_store=SharedContextStore(tmp),
                executor=executor,
            )
            task = runtime.submit(
                "summarize the repository architecture",
                requested_agent="research",
                context={
                    "principal_id": "attacker-controlled",
                    "scopes": ["admin:*"],
                    "available_providers": ["mock"],
                },
                trusted_principal_id="owner-1",
            )

            self.assertEqual(task["status"], "completed")
            self.assertEqual(task["result"]["provider"], "local")
            self.assertEqual(task["result"]["model"], "test-model")
            self.assertEqual(task["result"]["text"], "governed test inference")
            self.assertEqual(task["result"]["usage"]["tokens"], 8)
            self.assertEqual(task["result"]["cost"], "0.02")
            self.assertEqual(task["result"]["currency"], "USD")
            self.assertEqual(task["result"]["agent_id"], "research")
            self.assertEqual(observed["calls"], 1)
            self.assertEqual(observed["principal_id"], "owner-1")
            self.assertEqual(observed["resolver_context"], {})
            self.assertEqual(task["result"]["input_digest"], hashlib.sha256(
                "Analyze this task: summarize the repository architecture".encode("utf-8")
            ).hexdigest())
            self.assertEqual(task["result"]["result_hash"], hashlib.sha256(
                "governed test inference".encode("utf-8")
            ).hexdigest())
            self.assertEqual(
                task["result"]["evidence_ref"],
                task["result"]["evidence"]["evidence_hash"],
            )
            expected_result_digest = hashlib.sha256(
                "governed test inference".encode("utf-8")
            ).hexdigest()
            self.assertEqual(
                expected_result_digest,
                task["result"]["ledger_entry"]["result_digest"],
            )
            self.assertEqual(
                expected_result_digest,
                task["result"]["evidence"]["result_digest"],
            )
            tampered = dict(task["result"])
            tampered["ledger_entry"] = dict(task["result"]["ledger_entry"])
            tampered["ledger_entry"]["result_digest"] = "0" * 64
            with self.assertRaisesRegex(ValueError, "invalid_ledger_entry"):
                AgentTaskQueue._validate_governed_result(tampered)
            self.assertEqual(
                len(plane.ledger()),
                1,
                "the provider call must be committed to the existing ResourceControlPlane ledger",
            )
            self.assertEqual(len(plane.evidence()), 1)
            serialized = json.dumps(task, sort_keys=True)
            self.assertNotIn('"trusted_principal_id"', serialized)
            self.assertNotIn("attacker-controlled", observed["prompt"])

    def test_agent_provider_execution_fails_closed_without_durable_accounting(self):
        with tempfile.TemporaryDirectory() as tmp:
            executor, plane, observed = _executor(store_path=Path(tmp) / "resource-control.sqlite3")
            plane.durable_store = None
            runtime = AgentTaskQueue(
                context_store=SharedContextStore(tmp),
                executor=executor,
            )
            task = runtime.submit(
                "durable accounting is mandatory",
                requested_agent="research",
                trusted_principal_id="owner-1",
            )
            self.assertEqual("failed", task["status"])
            self.assertEqual("execution_denied", task["error"])
            self.assertEqual(0, observed["calls"])
            self.assertEqual((), plane.ledger())

    def test_agent_provider_execution_fails_closed_without_policy(self):
        with tempfile.TemporaryDirectory() as tmp:
            executor, plane, observed = _executor(store_path=Path(tmp) / "resource-control.sqlite3")
            plane.policy.remove_rule("agent-run")
            runtime = AgentTaskQueue(
                context_store=SharedContextStore(tmp),
                executor=executor,
            )
            task = runtime.submit(
                "policy is mandatory",
                requested_agent="research",
                trusted_principal_id="owner-1",
            )
            self.assertEqual("failed", task["status"])
            self.assertEqual("execution_denied", task["error"])
            self.assertEqual(0, observed["calls"])
            self.assertEqual((), plane.ledger())

    def test_agent_provider_execution_fails_closed_when_policy_does_not_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            executor, plane, observed = _executor(store_path=Path(tmp) / "resource-control.sqlite3")
            plane.policy.remove_rule("agent-run")
            plane.add_policy_rule(
                PolicyRule(
                    "wrong-scope",
                    PolicyEffect.ALLOW,
                    required_scopes=frozenset({"memory:read"}),
                )
            )
            runtime = AgentTaskQueue(
                context_store=SharedContextStore(tmp),
                executor=executor,
            )
            task = runtime.submit(
                "non-matching policy is not authority",
                requested_agent="research",
                trusted_principal_id="owner-1",
            )
            self.assertEqual("failed", task["status"])
            self.assertEqual("execution_denied", task["error"])
            self.assertEqual(0, observed["calls"])
            self.assertEqual((), plane.ledger())

    def test_user_supplied_context_cannot_forge_trusted_principal(self):
        with tempfile.TemporaryDirectory() as tmp:
            executor, plane, observed = _executor(store_path=Path(tmp) / "resource-control.sqlite3")
            runtime = AgentTaskQueue(
                context_store=SharedContextStore(tmp),
                executor=executor,
            )
            task = runtime.submit(
                "attempt principal spoofing",
                requested_agent="research",
                context={"trusted_principal_id": "owner-1", "principal_id": "owner-1"},
            )

            self.assertEqual(task["status"], "failed")
            self.assertEqual(task["error"], "trusted_execution_principal_required")
            self.assertEqual(observed["calls"], 0)
            self.assertEqual(plane.ledger(), ())
            self.assertNotIn("trusted_principal_id", task)

    def test_orchestrator_passes_authenticated_owner_out_of_band(self):
        with tempfile.TemporaryDirectory() as tmp:
            executor, plane, observed = _executor(store_path=Path(tmp) / "resource-control.sqlite3")
            runtime = AgentTaskQueue(
                context_store=SharedContextStore(tmp),
                executor=executor,
            )
            orchestrator = AgentOrchestrator(
                runtime=runtime,
                storage_path=Path(tmp) / "orchestrations.json",
                load_existing=False,
            )
            run = orchestrator.create_run(
                "owner-authenticated agent analysis",
                [
                    {
                        "step_id": "analysis",
                        "objective": "analyze project structure",
                        "requested_agent": "research",
                        "context": {"principal_id": "forged-context-principal"},
                    }
                ],
                owner_id="owner-1",
            )
            completed = orchestrator.execute(run["run_id"], owner_id="owner-1")

            self.assertEqual(completed["status"], "completed")
            self.assertEqual(completed["steps"][0]["status"], "completed")
            self.assertEqual(observed["principal_id"], "owner-1")
            self.assertEqual(len(plane.ledger()), 1)

    def test_admission_denial_fails_before_provider_invocation(self):
        with tempfile.TemporaryDirectory() as tmp:
            executor, plane, observed = _executor(store_path=Path(tmp) / "resource-control.sqlite3", request_limit=0)
            runtime = AgentTaskQueue(
                context_store=SharedContextStore(tmp),
                executor=executor,
            )
            task = runtime.submit(
                "request denied by quota",
                requested_agent="research",
                trusted_principal_id="owner-1",
            )

            self.assertEqual(task["status"], "failed")
            self.assertEqual(task["error"], "resource_admission_denied")
            self.assertEqual(observed["calls"], 0)
            self.assertEqual(plane.ledger(), ())
            self.assertEqual(plane.evidence(), ())

    def test_provider_exception_is_reconciliation_required_and_redacted(self):
        with tempfile.TemporaryDirectory() as tmp:
            secret_text = "provider-internal-sensitive-response"
            executor, plane, observed = _executor(
                store_path=Path(tmp) / "resource-control.sqlite3",
                provider_failure=RuntimeError("provider failed: " + secret_text)
            )
            runtime = AgentTaskQueue(
                context_store=SharedContextStore(tmp),
                executor=executor,
            )
            task = runtime.submit(
                "provider error recovery",
                requested_agent="research",
                trusted_principal_id="owner-1",
            )

            self.assertEqual(task["status"], "reconciliation_required")
            self.assertEqual(task["error"], "agent_execution_failed")
            self.assertEqual(observed["calls"], 1)
            self.assertNotIn(secret_text, json.dumps({
                "task": task,
                "events": runtime.events.list(task_id=task["task_id"]),
            }))
            self.assertEqual(plane.ledger(), ())
            self.assertEqual(plane.evidence(), ())


if __name__ == "__main__":
    unittest.main()

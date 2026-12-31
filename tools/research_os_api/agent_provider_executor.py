"""Trusted, injectable Agent-to-provider execution through ResourceControlPlane.

The request resolver, prompt builder, provider caller and measurement callback
are all server-owned dependencies. This module deliberately has no default
provider, principal, scope, pricing, quota, or readiness policy: missing
configuration fails closed. It does not create a second router or ledger.
"""
from __future__ import annotations

import hashlib
from dataclasses import asdict, replace
from typing import Any, Callable

try:
    from .agent_runtime import AgentExecutionDenied, RuntimeTask
    from .execution_contract import ExecutionContext, MeasuredExecution
    from .resource_control_provider import ProviderControlRequest, ProviderResourceControlAdapter
    from .policy import PolicyContext
except ImportError:  # Support the legacy flat-module execution surface.
    from agent_runtime import AgentExecutionDenied, RuntimeTask
    from execution_contract import ExecutionContext, MeasuredExecution
    from resource_control_provider import ProviderControlRequest, ProviderResourceControlAdapter
    from policy import PolicyContext


RequestResolver = Callable[[RuntimeTask, str], ProviderControlRequest]
PromptBuilder = Callable[[RuntimeTask, dict[str, Any]], str]
ProviderCaller = Callable[[ExecutionContext, str], Any]
ProviderMeasurer = Callable[[Any, ExecutionContext], MeasuredExecution]


class GovernedAgentProviderExecutor:
    """Run one real provider call behind the existing governed adapter.

    `request_resolver` receives only the RuntimeTask and the principal supplied
    through the server-only AgentTaskQueue argument. It must derive scopes,
    provider allowlists, entitlement, budget estimates and fallback consent
    from server-owned policy, never from RuntimeTask.context.

    The prompt builder receives task context because it is user input, but it
    cannot choose principal, provider, model, scopes or admission policy.
    """

    def __init__(
        self,
        adapter: ProviderResourceControlAdapter,
        *,
        request_resolver: RequestResolver,
        prompt_builder: PromptBuilder,
        provider_caller: ProviderCaller,
        provider_measurer: ProviderMeasurer,
        max_prompt_chars: int = 32_000,
        max_output_chars: int = 64_000,
    ) -> None:
        if not isinstance(adapter, ProviderResourceControlAdapter):
            raise TypeError("canonical ProviderResourceControlAdapter is required")
        for name, callback in (
            ("request_resolver", request_resolver),
            ("prompt_builder", prompt_builder),
            ("provider_caller", provider_caller),
            ("provider_measurer", provider_measurer),
        ):
            if not callable(callback):
                raise TypeError(f"{name} must be a callable")
        if max_prompt_chars < 1 or max_output_chars < 1:
            raise ValueError("prompt and output bounds must be positive")
        self._adapter = adapter
        self._request_resolver = request_resolver
        self._prompt_builder = prompt_builder
        self._provider_caller = provider_caller
        self._provider_measurer = provider_measurer
        self._max_prompt_chars = max_prompt_chars
        self._max_output_chars = max_output_chars

    def execute(
        self,
        task: RuntimeTask,
        context: dict[str, Any],
        *,
        trusted_principal_id: str | None,
    ) -> dict[str, Any]:
        principal_id = str(trusted_principal_id or "").strip()
        if not principal_id:
            raise AgentExecutionDenied("trusted_execution_principal_required")
        control_plane = self._adapter.control_plane
        if getattr(control_plane, "durable_store", None) is None:
            raise AgentExecutionDenied("durable_resource_control_store_required")
        policy = getattr(control_plane, "policy", None)
        if policy is None or not policy.snapshot():
            raise AgentExecutionDenied("resource_control_policy_not_configured")

        # Do not expose user-controlled task context to the policy/request
        # resolver. It receives only stable task identity and the trusted owner.
        try:
            request_task = replace(task, context={})
            request = self._request_resolver(request_task, principal_id)
        except AgentExecutionDenied:
            raise
        except Exception as exc:
            raise AgentExecutionDenied("provider_request_resolver_invalid") from exc
        if not isinstance(request, ProviderControlRequest):
            raise AgentExecutionDenied("provider_request_resolver_invalid")
        if (
            request.principal_id != principal_id
            or request.request_id != task.task_id
            or request.objective != task.objective
        ):
            raise AgentExecutionDenied("provider_request_identity_mismatch")
        if request.requested_agent != task.selected_agent:
            raise AgentExecutionDenied("provider_request_agent_mismatch")
        policy_decision = policy.evaluate(
            PolicyContext(request.principal_id, request.scopes, request.principal_type),
            request.estimated_usage,
        )
        if policy_decision.rule_id == "default":
            raise AgentExecutionDenied("resource_control_policy_not_matched")
        if not request.idempotency_key:
            raise AgentExecutionDenied("provider_request_resolver_invalid")

        try:
            prompt = self._prompt_builder(task, dict(context))
        except Exception as exc:
            raise AgentExecutionDenied("provider_prompt_invalid") from exc
        if not isinstance(prompt, str) or not prompt.strip():
            raise AgentExecutionDenied("provider_prompt_invalid")
        if len(prompt) > self._max_prompt_chars:
            raise AgentExecutionDenied("provider_prompt_invalid")
        input_digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()

        def call_provider(execution_context: ExecutionContext) -> Any:
            return self._provider_caller(execution_context, prompt)

        def measure_provider(raw: Any, execution_context: ExecutionContext) -> MeasuredExecution:
            measured = self._provider_measurer(raw, execution_context)
            if not isinstance(measured, MeasuredExecution):
                raise TypeError("provider measurement must return MeasuredExecution")

            value = measured.value
            if isinstance(value, dict):
                # Persist only bounded, allowlisted response fields. Provider
                # raw payloads may contain headers, request metadata or other
                # material that must never enter task/API result objects.
                normalized = {"text": value.get("text")}
                if value.get("provider") is not None:
                    normalized["provider"] = str(value["provider"])
                if value.get("model") is not None:
                    normalized["model"] = str(value["model"])
            elif isinstance(value, str):
                normalized = {"text": value}
            else:
                text = getattr(value, "text", None)
                provider = getattr(value, "provider", None)
                model = getattr(value, "model", None)
                if not isinstance(text, str):
                    raise ValueError("provider result text is required")
                normalized = {"text": text}
                if provider is not None:
                    normalized["provider"] = str(provider)
                if model is not None:
                    normalized["model"] = str(model)

            result_text = normalized.get("text")
            if not isinstance(result_text, str) or not result_text.strip():
                raise ValueError("provider result text is required")
            if len(result_text) > self._max_output_chars:
                raise ValueError("provider result exceeds the configured output bound")

            returned_provider = str(normalized.get("provider") or execution_context.provider).strip()
            returned_model = str(normalized.get("model") or execution_context.model).strip()
            if (
                returned_provider.casefold() != execution_context.provider.casefold()
                or returned_model != execution_context.model
            ):
                raise ValueError("provider result identity does not match the admitted route")

            normalized.update(
                {
                    "provider": execution_context.provider,
                    "model": execution_context.model,
                    "input_digest": input_digest,
                }
            )
            return MeasuredExecution(
                value=normalized,
                usage=measured.usage,
                cost=measured.cost,
                currency=measured.currency,
            )

        governed = self._adapter.execute(
            request,
            provider_execute=call_provider,
            measure=measure_provider,
        )
        payload = asdict(governed)
        payload["input_digest"] = input_digest
        if isinstance(governed.text, str):
            payload["result_hash"] = hashlib.sha256(
                governed.text.encode("utf-8")
            ).hexdigest()
        if isinstance(governed.evidence, dict):
            payload["evidence_ref"] = governed.evidence.get("evidence_hash")
        return payload

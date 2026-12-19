from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Callable

from execution_contract import ExecutionContext, MeasuredExecution
from resource_control_plane import ExecutionResult, ResourceControlPlane
from resource_governance import Usage


@dataclass(frozen=True)
class ProviderControlRequest:
    """Trusted, operation-scoped request for one provider execution.

    Identity, scopes and provider availability must be derived by the server
    from an authenticated principal and provider-readiness policy. They are
    never copied from untrusted prompt/context data.
    """

    request_id: str
    principal_id: str
    objective: str
    provider: str
    model: str
    estimated_usage: Usage
    estimated_cost: Decimal
    currency: str
    scopes: frozenset[str]
    idempotency_key: str
    available_providers: tuple[str, ...]
    principal_type: str = "user"
    requested_agent: str | None = None
    allow_agent_fallback: bool = False
    allow_provider_fallback: bool = False

    def __post_init__(self) -> None:
        for name in ("request_id", "principal_id", "objective", "provider", "model", "currency", "idempotency_key", "principal_type"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} is required")
            object.__setattr__(self, name, value.strip())

        if not isinstance(self.estimated_usage, Usage):
            raise TypeError("estimated_usage must be a Usage instance")
        if not isinstance(self.estimated_cost, Decimal) or not self.estimated_cost.is_finite() or self.estimated_cost < 0:
            raise ValueError("estimated_cost must be a finite non-negative Decimal")

        currency = self.currency.upper()
        if len(currency) != 3 or not currency.isalpha():
            raise ValueError("currency must be a three-letter code")
        object.__setattr__(self, "currency", currency)

        if not isinstance(self.scopes, (set, frozenset, tuple, list)):
            raise TypeError("scopes must be a collection of scope identifiers")
        normalized_scopes = frozenset(str(scope).strip() for scope in self.scopes if str(scope).strip())
        if not normalized_scopes:
            raise ValueError("at least one operation scope is required")
        object.__setattr__(self, "scopes", normalized_scopes)

        if len(self.idempotency_key) > 256:
            raise ValueError("idempotency_key exceeds 256 characters")

        if not isinstance(self.available_providers, (tuple, list)) or not self.available_providers:
            raise ValueError("server-derived available_providers is required")
        providers = tuple(dict.fromkeys(str(item).strip() for item in self.available_providers if str(item).strip()))
        if not providers:
            raise ValueError("server-derived available_providers must contain at least one provider")
        if self.provider.casefold() not in {item.casefold() for item in providers}:
            raise ValueError("requested provider must be included in the allowed provider list")
        object.__setattr__(self, "available_providers", providers)

        if self.requested_agent is not None:
            if not isinstance(self.requested_agent, str) or not self.requested_agent.strip():
                raise ValueError("requested_agent must be a non-empty string when supplied")
            object.__setattr__(self, "requested_agent", self.requested_agent.strip())

        if not isinstance(self.allow_agent_fallback, bool):
            raise TypeError("allow_agent_fallback must be a boolean")
        if not isinstance(self.allow_provider_fallback, bool):
            raise TypeError("allow_provider_fallback must be a boolean")


class ProviderResourceControlAdapter:
    """Makes provider execution subordinate to the canonical ResourceControlPlane."""

    def __init__(self, control_plane: ResourceControlPlane) -> None:
        self.control_plane = control_plane

    def execute(
        self,
        request: ProviderControlRequest,
        *,
        provider_execute: Callable[[ExecutionContext], object],
        measure: Callable[[object, ExecutionContext], MeasuredExecution],
    ) -> ExecutionResult:
        def run(route: dict[str, object]) -> MeasuredExecution:
            selected_provider = str(route.get("provider") or "").strip()
            selected_model = str(route.get("model") or request.model).strip()
            if not selected_provider:
                raise PermissionError("admitted route did not select a ready provider")
            allowed = {provider.casefold() for provider in request.available_providers}
            if selected_provider.casefold() not in allowed:
                raise PermissionError("admitted route selected a provider outside the server allowlist")
            if not request.allow_provider_fallback and selected_provider.casefold() != request.provider.casefold():
                raise PermissionError("provider fallback was not authorized")

            context = ExecutionContext(
                request_id=request.request_id,
                principal_id=request.principal_id,
                provider=selected_provider,
                model=selected_model,
                route=dict(route),
            )
            raw = provider_execute(context)
            measured = measure(raw, context)
            if not isinstance(measured, MeasuredExecution):
                raise TypeError("provider measurement must return MeasuredExecution")

            value = measured.value
            if isinstance(value, dict):
                returned_provider = str(value.get("provider") or context.provider).strip()
                returned_model = str(value.get("model") or context.model).strip()
                if returned_provider.casefold() != context.provider.casefold():
                    raise ValueError("provider result identity does not match the admitted route")
                if returned_model != context.model:
                    raise ValueError("provider result model does not match the admitted route")
                normalized_value = {**value, "provider": context.provider, "model": context.model}
            else:
                normalized_value = {
                    "text": str(value) if value is not None else "",
                    "provider": context.provider,
                    "model": context.model,
                }
            text = normalized_value.get("text")
            if not isinstance(text, str) or not text.strip():
                raise ValueError("provider result text is required")

            return MeasuredExecution(
                normalized_value,
                measured.usage,
                measured.cost,
                measured.currency,
            )

        return self.control_plane.execute(
            request_id=request.request_id,
            principal_id=request.principal_id,
            objective=request.objective,
            usage=request.estimated_usage,
            estimated_cost=request.estimated_cost,
            currency=request.currency,
            executor=run,
            scopes=request.scopes,
            principal_type=request.principal_type,
            idempotency_key=request.idempotency_key,
            # When provider fallback is not explicitly authorized, constrain
            # the canonical router to the requested provider. The selected Agent
            # may prefer another provider, but that preference must not silently
            # override the operation's provider choice.
            available_providers=(
                request.available_providers
                if request.allow_provider_fallback
                else (request.provider,)
            ),
            requested_agent=request.requested_agent,
            allow_fallback=request.allow_agent_fallback,
        )

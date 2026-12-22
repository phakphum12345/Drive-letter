from __future__ import annotations

from decimal import Decimal
import os
import unittest
from unittest.mock import patch

from admission import AdmissionStatus
from budgets import BudgetLimit
from execution_contract import MeasuredExecution
from policy import PolicyEffect, PolicyRule
from controlled_router import GovernedRoute
from resource_control_plane import ResourceControlPlane
from resource_control_provider import ProviderControlRequest, ProviderResourceControlAdapter
from resource_governance import Entitlement, Limit, QuotaDimension, Usage, Window


def _adapter() -> ProviderResourceControlAdapter:
    os.environ.setdefault("RESEARCH_OS_API_KEY_PEPPER", "test-provider-resource-control-pepper")
    plane = ResourceControlPlane()
    plane.register_principal(
        "user-1",
        Entitlement(
            "pro",
            scopes=frozenset({"agent:run", "agent:analyze"}),
            limits=(Limit(QuotaDimension.REQUESTS, Window.HOUR, 10),),
            max_concurrency=2,
        ),
        BudgetLimit("USD", Decimal("10.00")),
    )
    plane.add_policy_rule(
        PolicyRule(
            rule_id="provider-agent-run",
            effect=PolicyEffect.ALLOW,
            required_scopes=frozenset({"agent:run"}),
            principal_types=frozenset({"user", "service"}),
        )
    )
    return ProviderResourceControlAdapter(plane)


def _request(
    request_id: str,
    *,
    scopes: frozenset[str] = frozenset({"agent:run"}),
    principal_type: str = "user",
    available_providers: tuple[str, ...] = ("local",),
    requested_agent: str | None = None,
    allow_provider_fallback: bool = False,
    allow_agent_fallback: bool = False,
) -> ProviderControlRequest:
    return ProviderControlRequest(
        request_id=request_id,
        principal_id="user-1",
        objective="answer",
        provider="local",
        model="test-model",
        estimated_usage=Usage(requests=1, tokens=10),
        estimated_cost=Decimal("0.10"),
        currency="usd",
        scopes=scopes,
        idempotency_key=f"idempotency-{request_id}",
        principal_type=principal_type,
        available_providers=available_providers,
        requested_agent=requested_agent,
        allow_provider_fallback=allow_provider_fallback,
        allow_agent_fallback=allow_agent_fallback,
    )


class ProviderResourceControlTests(unittest.TestCase):
    def test_provider_requires_measured_execution(self) -> None:
        adapter = _adapter()
        request = _request("provider-1")

        with self.assertRaisesRegex(TypeError, "MeasuredExecution"):
            adapter.execute(
                request,
                provider_execute=lambda context: "raw-result",
                measure=lambda raw, context: raw,
            )
        self.assertEqual(adapter.control_plane.ledger(), ())
        reservation = next(iter(adapter.control_plane.admission._reservations.values()))
        self.assertEqual(reservation.status, AdmissionStatus.RELEASED)

    def test_provider_measured_execution_is_committed(self) -> None:
        adapter = _adapter()
        request = _request("provider-2", requested_agent="research")
        measured = MeasuredExecution(
            value={"text": "answer"},
            usage=Usage(requests=1, tokens=8),
            cost=Decimal("0.08"),
            currency="USD",
        )
        observed = {}

        def provider_execute(context):
            observed["context"] = context
            return {"text": "answer"}

        result = adapter.execute(
            request,
            provider_execute=provider_execute,
            measure=lambda raw, context: measured,
        )

        self.assertEqual(result.text, "answer")
        self.assertEqual(result.provider, "local")
        self.assertEqual(result.model, "test-model")
        self.assertEqual(result.usage.tokens, 8)
        self.assertEqual(result.cost, Decimal("0.08"))
        self.assertEqual(result.currency, "USD")
        self.assertEqual(len(adapter.control_plane.ledger()), 1)
        self.assertEqual(observed["context"].provider, "local")
        self.assertEqual(observed["context"].model, "test-model")
        self.assertEqual(observed["context"].principal_id, "user-1")
        self.assertEqual(observed["context"].route["agent"]["agent_id"], "research")
        self.assertEqual(
            set(observed["context"].__dataclass_fields__),
            {"request_id", "principal_id", "provider", "model", "route"},
        )

    def test_measurement_failure_releases_reservation(self) -> None:
        adapter = _adapter()
        request = _request("provider-3")

        with self.assertRaisesRegex(TypeError, "MeasuredExecution"):
            adapter.execute(
                request,
                provider_execute=lambda context: "raw-result",
                measure=lambda raw, context: object(),
            )

        self.assertEqual(adapter.control_plane.ledger(), ())
        reservation = next(iter(adapter.control_plane.admission._reservations.values()))
        self.assertEqual(reservation.status, AdmissionStatus.RELEASED)

    def test_scopes_principal_type_idempotency_and_provider_allowlist_are_forwarded(self) -> None:
        adapter = _adapter()
        request = _request(
            "provider-4",
            scopes=frozenset({"agent:run", "agent:analyze"}),
            principal_type="service",
            requested_agent="research",
        )
        original_route = adapter.control_plane.route
        captured = {}

        def capture_route(**kwargs):
            captured.update(kwargs)
            return original_route(**kwargs)

        with patch.object(adapter.control_plane, "route", side_effect=capture_route):
            result = adapter.execute(
                request,
                provider_execute=lambda context: "answer",
                measure=lambda raw, context: MeasuredExecution(
                    raw,
                    Usage(requests=1, tokens=2),
                    Decimal("0.01"),
                    "USD",
                ),
            )

        self.assertEqual(result.admission.decision.value, "allow")
        self.assertEqual(captured["scopes"], frozenset({"agent:run", "agent:analyze"}))
        self.assertEqual(captured["principal_type"], "service")
        self.assertEqual(captured["idempotency_key"], "idempotency-provider-4")
        self.assertEqual(captured["available_providers"], ("local",))
        self.assertEqual(captured["requested_agent"], "research")
        self.assertFalse(captured["allow_fallback"])

    def test_requested_provider_is_pinned_when_provider_fallback_is_disabled(self) -> None:
        adapter = _adapter()
        request = _request(
            "provider-pin-requested",
            available_providers=("local", "openai-compatible"),
            requested_agent="developer",
            allow_provider_fallback=False,
        )
        original_route = adapter.control_plane.route
        captured = {}
        observed = {}

        def capture_route(**kwargs):
            captured.update(kwargs)
            return original_route(**kwargs)

        def provider_execute(context):
            observed["context"] = context
            return {"text": "answer"}

        with patch.object(adapter.control_plane, "route", side_effect=capture_route):
            result = adapter.execute(
                request,
                provider_execute=provider_execute,
                measure=lambda raw, context: MeasuredExecution(
                    {"text": "answer"},
                    Usage(requests=1, tokens=1),
                    Decimal("0"),
                    "USD",
                ),
            )

        self.assertEqual(captured["available_providers"], ("local",))
        self.assertEqual(observed["context"].provider, "local")
        self.assertEqual(result.provider, "local")

    def test_agent_fallback_is_separate_from_provider_fallback(self) -> None:
        adapter = _adapter()
        request = _request(
            "provider-agent-fallback",
            requested_agent="developer",
            allow_agent_fallback=True,
            allow_provider_fallback=False,
        )
        original_route = adapter.control_plane.route
        captured = {}

        def capture_route(**kwargs):
            captured.update(kwargs)
            return original_route(**kwargs)

        with patch.object(adapter.control_plane, "route", side_effect=capture_route):
            adapter.execute(
                request,
                provider_execute=lambda context: {"text": "answer"},
                measure=lambda raw, context: MeasuredExecution(
                    raw,
                    Usage(requests=1, tokens=1),
                    Decimal("0"),
                    "USD",
                ),
            )

        self.assertTrue(captured["allow_fallback"])
        self.assertFalse(request.allow_provider_fallback)

    def test_unentitled_scope_is_denied_before_provider_invocation(self) -> None:
        adapter = _adapter()
        request = _request("provider-5", scopes=frozenset({"admin:write"}))
        calls = []

        result = adapter.execute(
            request,
            provider_execute=lambda context: calls.append(context),
            measure=lambda raw, context: MeasuredExecution(
                raw,
                Usage(requests=1, tokens=1),
                Decimal("0"),
                "USD",
            ),
        )

        self.assertEqual(result.admission.decision.value, "deny")
        self.assertEqual(result.admission.reason, "scope_not_entitled")
        self.assertEqual(calls, [])
        self.assertEqual(adapter.control_plane.ledger(), ())

    def test_provider_outside_server_allowlist_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "included in the allowed provider list"):
            _request("provider-6", available_providers=("other-provider",))

    def test_missing_router_provider_selection_fails_closed(self) -> None:
        adapter = _adapter()
        request = _request("provider-route-unselected")
        original_route = adapter.control_plane.router.route

        def omit_provider_selection(*args, **kwargs):
            governed = original_route(*args, **kwargs)
            route = {**governed.route, "provider": None}
            return GovernedRoute(governed.admission, route)

        calls = []
        with patch.object(adapter.control_plane.router, "route", side_effect=omit_provider_selection):
            with self.assertRaisesRegex(PermissionError, "did not select a ready provider"):
                adapter.execute(
                    request,
                    provider_execute=lambda context: calls.append(context),
                    measure=lambda raw, context: MeasuredExecution(
                        {"text": "answer"},
                        Usage(requests=1, tokens=1),
                        Decimal("0"),
                        "USD",
                    ),
                )

        self.assertEqual(calls, [])
        self.assertEqual(adapter.control_plane.ledger(), ())
        reservation = next(iter(adapter.control_plane.admission._reservations.values()))
        self.assertEqual(reservation.status, AdmissionStatus.RELEASED)

    def test_provider_fallback_is_denied_without_explicit_consent(self) -> None:
        adapter = _adapter()
        request = _request(
            "provider-fallback-denied",
            available_providers=("local", "other-provider"),
            allow_provider_fallback=False,
        )
        original_route = adapter.control_plane.router.route

        def select_other_provider(*args, **kwargs):
            governed = original_route(*args, **kwargs)
            route = {**governed.route, "provider": "other-provider", "model": "other-model"}
            return GovernedRoute(governed.admission, route)

        calls = []
        with patch.object(adapter.control_plane.router, "route", side_effect=select_other_provider):
            with self.assertRaisesRegex(PermissionError, "provider fallback was not authorized"):
                adapter.execute(
                    request,
                    provider_execute=lambda context: calls.append(context),
                    measure=lambda raw, context: MeasuredExecution(
                        {"text": "answer"},
                        Usage(requests=1, tokens=1),
                        Decimal("0"),
                        "USD",
                    ),
                )

        self.assertEqual(calls, [])
        self.assertEqual(adapter.control_plane.ledger(), ())
        reservation = next(iter(adapter.control_plane.admission._reservations.values()))
        self.assertEqual(reservation.status, AdmissionStatus.RELEASED)

    def test_provider_fallback_requires_allowlist_and_explicit_consent(self) -> None:
        adapter = _adapter()
        request = _request(
            "provider-fallback-allowed",
            available_providers=("local", "other-provider"),
            allow_provider_fallback=True,
        )
        original_route = adapter.control_plane.router.route

        def select_other_provider(*args, **kwargs):
            governed = original_route(*args, **kwargs)
            route = {**governed.route, "provider": "other-provider", "model": "other-model"}
            return GovernedRoute(governed.admission, route)

        observed = {}

        def fallback_execute(context):
            observed["context"] = context
            return {"text": "answer"}

        with patch.object(adapter.control_plane.router, "route", side_effect=select_other_provider):
            result = adapter.execute(
                request,
                provider_execute=fallback_execute,
                measure=lambda raw, context: MeasuredExecution(
                    {"text": "fallback answer", "provider": context.provider, "model": context.model},
                    Usage(requests=1, tokens=1),
                    Decimal("0"),
                    "USD",
                ),
            )

        self.assertEqual(observed["context"].provider, "other-provider")
        self.assertEqual(result.provider, "other-provider")
        self.assertEqual(result.model, "other-model")
        self.assertEqual(result.text, "fallback answer")

    def test_provider_result_identity_must_match_admitted_route(self) -> None:
        adapter = _adapter()
        request = _request("provider-7")

        with self.assertRaisesRegex(ValueError, "does not match the admitted route"):
            adapter.execute(
                request,
                provider_execute=lambda context: {"text": "answer"},
                measure=lambda raw, context: MeasuredExecution(
                    {"text": "answer", "provider": "other-provider", "model": context.model},
                    Usage(requests=1, tokens=2),
                    Decimal("0.01"),
                    "USD",
                ),
            )
        self.assertEqual(adapter.control_plane.ledger(), ())
        reservation = next(iter(adapter.control_plane.admission._reservations.values()))
        self.assertEqual(reservation.status, AdmissionStatus.RELEASED)

    def test_request_requires_server_derived_provider_allowlist(self) -> None:
        with self.assertRaisesRegex(ValueError, "server-derived available_providers is required"):
            ProviderControlRequest(
                request_id="provider-allowlist-missing",
                principal_id="user-1",
                objective="answer",
                provider="local",
                model="test-model",
                estimated_usage=Usage(requests=1, tokens=1),
                estimated_cost=Decimal("0"),
                currency="USD",
                scopes=frozenset({"agent:run"}),
                idempotency_key="idempotency-provider-allowlist-missing",
                available_providers=(),
            )

    def test_request_requires_scope_and_idempotency_identity(self) -> None:
        with self.assertRaisesRegex(ValueError, "at least one operation scope"):
            _request("provider-8", scopes=frozenset())

        with self.assertRaisesRegex(ValueError, "idempotency_key is required"):
            ProviderControlRequest(
                request_id="provider-9",
                principal_id="user-1",
                objective="answer",
                provider="local",
                model="test-model",
                estimated_usage=Usage(requests=1, tokens=1),
                estimated_cost=Decimal("0"),
                currency="USD",
                scopes=frozenset({"agent:run"}),
                idempotency_key="",
                available_providers=("local",),
            )


if __name__ == "__main__":
    unittest.main()

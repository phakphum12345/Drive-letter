#!/usr/bin/env python3
"""Secret-safe provider readiness checks for Research OS."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class ProviderReadiness:
    provider: str
    ready: bool
    missing: list[str]
    endpoint_configured: bool
    model_configured: bool


REQUIREMENTS = {
    "mock": (),
    "openai-compatible": (
        "RESEARCH_OS_OPENAI_API_KEY",
        "RESEARCH_OS_OPENAI_ENDPOINT",
        "RESEARCH_OS_OPENAI_MODEL",
    ),
    "local": ("RESEARCH_OS_OPENAI_ENDPOINT", "RESEARCH_OS_OPENAI_MODEL"),
    "anthropic": ("RESEARCH_OS_ANTHROPIC_API_KEY", "RESEARCH_OS_ANTHROPIC_MODEL"),
    "gemini": ("RESEARCH_OS_GEMINI_API_KEY", "RESEARCH_OS_GEMINI_MODEL"),
}


def _cloud_runtime() -> bool:
    return (
        os.getenv("RENDER", "").strip().casefold() == "true"
        or os.getenv("RESEARCH_OS_RUNTIME_MODE", "").strip().casefold() == "cloud"
    )


def inspect_provider(provider: str) -> dict[str, object]:
    selected = provider.lower()
    if selected not in REQUIREMENTS:
        raise ValueError(f"unsupported provider: {selected}")
    missing = [name for name in REQUIREMENTS[selected] if not os.getenv(name)]
    if selected == "mock" and _cloud_runtime():
        missing.append("mock provider is test-only and disabled in cloud mode")
    if selected == "local":
        missing = []
        if not (os.getenv("OLLAMA_BASE_URL") or os.getenv("RESEARCH_OS_OPENAI_ENDPOINT")):
            missing.append("OLLAMA_BASE_URL or RESEARCH_OS_OPENAI_ENDPOINT")
        if not (os.getenv("OLLAMA_MODEL") or os.getenv("RESEARCH_OS_OPENAI_MODEL")):
            missing.append("OLLAMA_MODEL or RESEARCH_OS_OPENAI_MODEL")
    if selected == "gemini":
        missing = []
        if not (os.getenv("RESEARCH_OS_GEMINI_API_KEY") or os.getenv("GEMINI_API_KEY")):
            missing.append("GEMINI_API_KEY or RESEARCH_OS_GEMINI_API_KEY")
        if not os.getenv("RESEARCH_OS_GEMINI_MODEL"):
            missing.append("RESEARCH_OS_GEMINI_MODEL")
    if selected == "openai-compatible":
        endpoint_key, model_key = "RESEARCH_OS_OPENAI_ENDPOINT", "RESEARCH_OS_OPENAI_MODEL"
    elif selected == "local":
        endpoint_key, model_key = "OLLAMA_BASE_URL", "OLLAMA_MODEL"
    elif selected == "anthropic":
        endpoint_key, model_key = "RESEARCH_OS_ANTHROPIC_ENDPOINT", "RESEARCH_OS_ANTHROPIC_MODEL"
    elif selected == "gemini":
        endpoint_key, model_key = "RESEARCH_OS_GEMINI_ENDPOINT_TEMPLATE", "RESEARCH_OS_GEMINI_MODEL"
    else:
        endpoint_key = model_key = ""
    result = ProviderReadiness(
        provider=selected,
        ready=not missing,
        missing=missing,
        endpoint_configured=True if selected in {"mock", "gemini"} else bool(os.getenv(endpoint_key) or (selected == "local" and os.getenv("RESEARCH_OS_OPENAI_ENDPOINT"))),
        model_configured=True if selected == "mock" else bool(os.getenv(model_key) or (selected == "local" and os.getenv("RESEARCH_OS_OPENAI_MODEL"))),
    )
    return asdict(result)


def inspect_all() -> dict[str, object]:
    providers = [inspect_provider(name) for name in REQUIREMENTS]
    return {
        "active": os.getenv("RESEARCH_OS_PROVIDER", "mock"),
        "providers": providers,
        "safe": True,
        "note": "Secret values are never returned.",
    }


def main() -> int:
    report = inspect_all()
    active = str(report["active"]).strip().lower()
    active_status = next(
        (item for item in report["providers"] if item["provider"] == active),
        None,
    )
    # Configuration readiness is not a live health check. Keep that distinction
    # explicit so configured credentials/endpoints are never reported as a
    # successful provider connection or inference.
    report["active_provider_connected"] = None
    report["active_provider_health"] = "not_checked"
    report["active_provider_ready"] = bool(active_status and active_status["ready"])
    if active_status is None:
        report["error"] = "unsupported_active_provider"
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if active_status["ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

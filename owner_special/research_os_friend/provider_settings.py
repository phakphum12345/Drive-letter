from __future__ import annotations

import ctypes
import json
import os
import urllib.error
import urllib.request
from ctypes import wintypes
from dataclasses import asdict, dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Protocol
from urllib.parse import quote, urlparse

from .providers import MockProvider, ProviderResult


class SecretStore(Protocol):
    backend: str
    def read(self) -> str | None: ...
    def write(self, value: str) -> None: ...


class MemorySecretStore:
    backend = "memory-test"

    def __init__(self) -> None:
        self._value: str | None = None

    def read(self) -> str | None:
        return self._value

    def write(self, value: str) -> None:
        self._value = value


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


class WindowsDpapiSecretStore:
    """Windows-native DPAPI machine-scoped encrypted secret storage."""

    backend = "windows-dpapi-machine"
    CRYPTPROTECT_LOCAL_MACHINE = 0x4

    def __init__(self, path: Path) -> None:
        if os.name != "nt":
            raise RuntimeError("Windows DPAPI is available only on Windows")
        self.path = Path(path).resolve()
        self._crypt32 = ctypes.WinDLL("Crypt32.dll", use_last_error=True)
        self._kernel32 = ctypes.WinDLL("Kernel32.dll", use_last_error=True)
        self._kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        self._kernel32.LocalFree.restype = ctypes.c_void_p

    @staticmethod
    def _blob(data: bytes) -> tuple[_DataBlob, object]:
        buffer = ctypes.create_string_buffer(data)
        return _DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte))), buffer

    def write(self, value: str) -> None:
        source, keepalive = self._blob(value.encode("utf-8"))
        protected = _DataBlob()
        ok = self._crypt32.CryptProtectData(
            ctypes.byref(source), "Research OS Owner Special", None, None, None,
            self.CRYPTPROTECT_LOCAL_MACHINE, ctypes.byref(protected),
        )
        if not ok:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            encrypted = ctypes.string_at(protected.pbData, protected.cbData)
        finally:
            self._kernel32.LocalFree(protected.pbData)
            del keepalive
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        temporary.write_bytes(encrypted)
        os.replace(temporary, self.path)

    def read(self) -> str | None:
        if not self.path.is_file():
            return None
        source, keepalive = self._blob(self.path.read_bytes())
        plain = _DataBlob()
        ok = self._crypt32.CryptUnprotectData(
            ctypes.byref(source), None, None, None, None, 0, ctypes.byref(plain)
        )
        if not ok:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            return ctypes.string_at(plain.pbData, plain.cbData).decode("utf-8")
        finally:
            self._kernel32.LocalFree(plain.pbData)
            del keepalive


@dataclass(frozen=True)
class ProviderConfig:
    enabled: bool = False
    base_url: str = ""
    model: str = ""


class ProviderSettingsStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path).resolve()

    def load(self) -> ProviderConfig:
        if not self.path.is_file():
            return ProviderConfig()
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        return ProviderConfig(bool(payload.get("enabled", False)), str(payload.get("base_url", "")), str(payload.get("model", "")))

    def save(self, config: ProviderConfig) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        temporary.write_text(json.dumps(asdict(config), sort_keys=True, indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, self.path)


class JsonTransport(Protocol):
    def get_json(self, url: str, *, headers: dict[str, str], timeout: float) -> dict[str, object]: ...
    def post_json(self, url: str, *, headers: dict[str, str], payload: dict[str, object], timeout: float) -> dict[str, object]: ...


class UrllibJsonTransport:
    @staticmethod
    def _open(request: urllib.request.Request, timeout: float) -> dict[str, object]:
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                decoded = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"provider HTTP {exc.code}: {body[:300]}") from exc
        if not isinstance(decoded, dict):
            raise RuntimeError("provider response must be a JSON object")
        return decoded

    def get_json(self, url: str, *, headers: dict[str, str], timeout: float) -> dict[str, object]:
        return self._open(urllib.request.Request(url, headers=headers, method="GET"), timeout)

    def post_json(self, url: str, *, headers: dict[str, str], payload: dict[str, object], timeout: float) -> dict[str, object]:
        body = json.dumps(payload).encode("utf-8")
        return self._open(urllib.request.Request(url, data=body, headers={**headers, "Content-Type": "application/json"}, method="POST"), timeout)


@dataclass
class OpenAICompatibleProvider:
    base_url: str
    model: str
    api_key: str
    transport: JsonTransport
    timeout: float = field(default_factory=lambda: float(os.getenv("RESEARCH_OS_PROVIDER_TIMEOUT", "120")))
    name: str = "openai-compatible"
    local: bool = False

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    @staticmethod
    def _decimal_env(name: str) -> Decimal | None:
        raw = os.getenv(name, "").strip()
        if not raw:
            return None
        try:
            value = Decimal(raw)
        except InvalidOperation as exc:
            raise ValueError(f"{name} must be a decimal") from exc
        if value.is_nan() or value.is_infinite() or value < Decimal("0"):
            raise ValueError(f"{name} must be finite and non-negative")
        return value

    def _measurement(self, payload: dict[str, object]) -> tuple[dict[str, int], Decimal | None]:
        raw_usage = payload.get("usage")
        if self.local:
            if not isinstance(raw_usage, dict):
                raise ValueError("local provider response is missing authoritative token usage")

            recognized = ("prompt_tokens", "completion_tokens", "total_tokens")
            present = [name for name in recognized if name in raw_usage]
            if not present:
                raise ValueError("local provider response is missing authoritative token usage")

            def strict_count(name: str) -> int:
                value = raw_usage[name]
                if type(value) is not int:
                    raise ValueError(f"provider usage {name} must be an integer")
                if value < 0:
                    raise ValueError(f"provider usage {name} cannot be negative")
                return value

            values = {name: strict_count(name) for name in present}
            if "total_tokens" in values:
                total_tokens = values["total_tokens"]
                if "prompt_tokens" in values and "completion_tokens" in values:
                    if total_tokens != values["prompt_tokens"] + values["completion_tokens"]:
                        raise ValueError("provider usage total_tokens does not match prompt_tokens + completion_tokens")
            else:
                if "prompt_tokens" not in values or "completion_tokens" not in values:
                    raise ValueError("local provider usage requires total_tokens or both prompt_tokens and completion_tokens")
                total_tokens = values["prompt_tokens"] + values["completion_tokens"]

            # Local inference has no external API charge, but token usage must
            # still be authoritative before it enters Resource Control.
            return {"requests": 1, "tokens": total_tokens}, Decimal("0")

        if not isinstance(raw_usage, dict):
            return {}, None

        def count(name: str) -> int:
            value = raw_usage.get(name, 0)
            if isinstance(value, bool):
                raise ValueError(f"provider usage {name} must be an integer")
            try:
                parsed = int(value)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"provider usage {name} must be an integer") from exc
            if parsed < 0:
                raise ValueError(f"provider usage {name} cannot be negative")
            return parsed

        prompt_tokens = count("prompt_tokens")
        completion_tokens = count("completion_tokens")
        total_tokens = count("total_tokens") or prompt_tokens + completion_tokens
        usage = {"requests": 1, "tokens": total_tokens}

        resource_control = payload.get("resource_control")
        if isinstance(resource_control, dict) and resource_control.get("actual_cost") is not None:
            try:
                cost = Decimal(str(resource_control["actual_cost"]))
            except (InvalidOperation, ValueError) as exc:
                raise ValueError("provider resource-control actual_cost must be a decimal") from exc
            if cost.is_nan() or cost.is_infinite() or cost < Decimal("0"):
                raise ValueError("provider resource-control actual_cost must be finite and non-negative")
            return usage, cost

        input_rate = self._decimal_env("RESEARCH_OS_PROVIDER_INPUT_USD_PER_1M_TOKENS")
        output_rate = self._decimal_env("RESEARCH_OS_PROVIDER_OUTPUT_USD_PER_1M_TOKENS")
        if input_rate is None or output_rate is None:
            return usage, None
        cost = (Decimal(prompt_tokens) * input_rate + Decimal(completion_tokens) * output_rate) / Decimal(1_000_000)
        return usage, cost

    def test_connection(self) -> dict[str, object]:
        payload = self.transport.get_json(
            f"{self.base_url.rstrip('/')}/models",
            headers=self._headers(),
            timeout=self.timeout,
        )
        models = payload.get("data", []) or []
        if not isinstance(models, list):
            raise RuntimeError("provider model catalog is invalid")
        model_ids = {
            str(item.get("id", "")).strip()
            for item in models
            if isinstance(item, dict)
        }
        if self.local and self.model not in model_ids:
            raise RuntimeError("configured Ollama model is not available")
        return {
            "connected": True,
            "provider": self.name,
            "model": self.model,
            "models_visible": len(models),
        }

    def complete(self, *, prompt: str, context: tuple[str, ...]) -> ProviderResult:
        messages: list[dict[str, str]] = []
        if context:
            messages.append({"role": "system", "content": "Owner context:\n" + "\n".join(context[-12:])})
        messages.append({"role": "user", "content": prompt})
        payload = self.transport.post_json(
            f"{self.base_url.rstrip('/')}/chat/completions",
            headers=self._headers(),
            payload={"model": self.model, "messages": messages},
            timeout=self.timeout,
        )
        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices:
            raise RuntimeError("provider response has no choices")
        first = choices[0]
        if not isinstance(first, dict) or not isinstance(first.get("message"), dict):
            raise RuntimeError("provider response has no message")
        content = first["message"].get("content")
        if not isinstance(content, str) or not content.strip():
            raise RuntimeError("provider response content is empty")
        usage, cost = self._measurement(payload)
        resource_control = payload.get("resource_control")
        currency = "USD"
        if isinstance(resource_control, dict) and resource_control.get("currency"):
            currency = str(resource_control["currency"]).strip().upper()
        return ProviderResult(
            text=content,
            usage=usage,
            actual_cost=cost,
            currency=currency,
            raw={"usage": payload.get("usage", {}), "model": payload.get("model", self.model), "resource_control": resource_control or {}},
        )


class ProviderManager:
    def __init__(self, data_root: Path, owner_id: str, *, secret_store: SecretStore | None = None, transport: JsonTransport | None = None) -> None:
        owner_root = Path(data_root).resolve() / "owners" / owner_id / "provider"
        self.settings = ProviderSettingsStore(owner_root / "settings.json")
        self.secret_store = secret_store or (WindowsDpapiSecretStore(owner_root / "provider-key.dpapi") if os.name == "nt" else MemorySecretStore())
        self.transport = transport or UrllibJsonTransport()

    @staticmethod
    def _validate(base_url: str, model: str) -> tuple[str, str]:
        normalized_url = base_url.strip().rstrip("/")
        parsed = urlparse(normalized_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("base_url must be an http(s) URL")
        normalized_model = model.strip()
        if not normalized_model or len(normalized_model) > 200:
            raise ValueError("model is required")
        return normalized_url, normalized_model

    def configure(self, *, base_url: str, model: str, api_key: str | None = None, enabled: bool = True) -> dict[str, object]:
        normalized_url, normalized_model = self._validate(base_url, model)
        if api_key is not None and api_key.strip():
            self.secret_store.write(api_key.strip())
        if enabled and not self.secret_store.read():
            raise ValueError("api_key is required before enabling provider")
        self.settings.save(ProviderConfig(bool(enabled), normalized_url, normalized_model))
        return self.safe_status()

    def provider(self) -> OpenAICompatibleProvider | None:
        config = self.settings.load()
        key = self.secret_store.read()
        if not config.enabled or not key or not config.base_url or not config.model:
            return None
        host = (urlparse(config.base_url).hostname or "").lower()
        return OpenAICompatibleProvider(config.base_url, config.model, key, self.transport, local=host in {"127.0.0.1", "localhost", "::1"})

    def test(self) -> dict[str, object]:
        provider = self.provider()
        if provider is None:
            return {**self.safe_status(), "connected": False, "error": "provider_not_ready"}
        try:
            return {**self.safe_status(), **provider.test_connection()}
        except Exception as exc:
            return {**self.safe_status(), "connected": False, "error": type(exc).__name__}

    def safe_status(self) -> dict[str, object]:
        config = self.settings.load()
        return {
            "provider": "openai-compatible",
            "enabled": config.enabled,
            "base_url": config.base_url,
            "model": config.model,
            "credential_present": bool(self.secret_store.read()),
            "secret_backend": self.secret_store.backend,
            "secret_exposed": False,
        }


class GeminiProvider:
    """Native Gemini GenerateContent adapter for the canonical Friend runtime."""

    name = "gemini"

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        endpoint_template: str = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        transport: JsonTransport | None = None,
        timeout: float = 30.0,
    ) -> None:
        if not api_key.strip():
            raise ValueError("Gemini API credential is required")
        if not model.strip():
            raise ValueError("Gemini model is required")
        self.api_key = api_key.strip()
        self.model = model.strip()
        self.endpoint_template = endpoint_template
        self.transport = transport or UrllibJsonTransport()
        self.timeout = timeout

    def test_connection(self) -> dict[str, object]:
        endpoint = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            + quote(self.model, safe="")
        )
        self.transport.get_json(
            endpoint,
            headers={"Accept": "application/json", "x-goog-api-key": self.api_key},
            timeout=self.timeout,
        )
        return {"connected": True, "provider": self.name, "model": self.model}

    def complete(self, *, prompt: str, context: tuple[str, ...]) -> ProviderResult:
        combined = prompt
        if context:
            combined = "Owner context:\n" + "\n".join(context[-12:]) + "\n\n" + prompt
        endpoint = self.endpoint_template.format(model=quote(self.model, safe=""))
        payload = {"contents": [{"parts": [{"text": combined}]}]}
        raw = self.transport.post_json(
            endpoint,
            headers={"Accept": "application/json", "x-goog-api-key": self.api_key},
            payload=payload,
            timeout=self.timeout,
        )
        candidates = raw.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            raise RuntimeError("Gemini response contains no candidates")
        first = candidates[0]
        content = first.get("content") if isinstance(first, dict) else None
        parts = content.get("parts") if isinstance(content, dict) else None
        answer = "\n".join(
            str(part.get("text", ""))
            for part in (parts if isinstance(parts, list) else [])
            if isinstance(part, dict) and isinstance(part.get("text"), str)
        ).strip()
        if not answer:
            raise RuntimeError("Gemini response contains no text")

        usage_metadata = raw.get("usageMetadata")
        if not isinstance(usage_metadata, dict):
            return ProviderResult(
                text=answer,
                usage={"requests": 1},
                actual_cost=None,
                raw={"model": raw.get("modelVersion", self.model), "usage_metadata_available": False},
            )

        def token_count(field: str) -> int:
            value = usage_metadata.get(field, 0)
            if isinstance(value, bool):
                raise ValueError(f"Gemini usage {field} must be an integer")
            parsed = int(value)
            if parsed < 0:
                raise ValueError(f"Gemini usage {field} cannot be negative")
            return parsed

        prompt_tokens = token_count("promptTokenCount") + token_count("toolUsePromptTokenCount")
        cached_tokens = token_count("cachedContentTokenCount")
        output_tokens = token_count("candidatesTokenCount") + token_count("thoughtsTokenCount")
        total_tokens = token_count("totalTokenCount") or prompt_tokens + output_tokens

        input_rate = OpenAICompatibleProvider._decimal_env("RESEARCH_OS_GEMINI_INPUT_USD_PER_1M_TOKENS")
        output_rate = OpenAICompatibleProvider._decimal_env("RESEARCH_OS_GEMINI_OUTPUT_USD_PER_1M_TOKENS")
        if self.model == "gemini-3-flash-preview":
            input_rate = input_rate if input_rate is not None else Decimal("0.50")
            output_rate = output_rate if output_rate is not None else Decimal("3.00")

        # Cached input has a distinct price. Do not understate cost if caching is
        # enabled later until its rate is explicitly configured.
        cost = None
        if cached_tokens == 0 and input_rate is not None and output_rate is not None:
            cost = (
                Decimal(prompt_tokens) * input_rate
                + Decimal(output_tokens) * output_rate
            ) / Decimal(1_000_000)

        cost_basis = (
            "published_standard_token_rates"
            if cost is not None
            else ("cached_input_rate_unconfigured" if cached_tokens else "token_rates_unconfigured")
        )
        return ProviderResult(
            text=answer,
            usage={"requests": 1, "tokens": total_tokens},
            actual_cost=cost,
            currency="USD",
            raw={
                "model": raw.get("modelVersion", self.model),
                "cost_basis": cost_basis,
                "input_usd_per_1m_tokens": str(input_rate) if input_rate is not None else None,
                "output_usd_per_1m_tokens": str(output_rate) if output_rate is not None else None,
                "usage_metadata": {
                    "prompt_tokens": prompt_tokens,
                    "cached_tokens": cached_tokens,
                    "output_tokens": output_tokens,
                    "total_tokens": total_tokens,
                },
            },
        )


def build_environment_provider():
    """Build exactly the selected provider; never append an implicit mock fallback."""
    selected = os.getenv("RESEARCH_OS_PROVIDER", "mock").strip().lower()
    if selected == "mock":
        return MockProvider()
    if selected in {"local", "ollama"}:
        return OpenAICompatibleProvider(
            base_url=os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434/v1").strip(),
            model=os.getenv("OLLAMA_MODEL", "llama3.2:3b").strip(),
            api_key=os.getenv("OLLAMA_API_KEY", "").strip(),
            transport=UrllibJsonTransport(),
            name="ollama-local",
            local=True,
        )
    if selected == "gemini":
        api_key = os.getenv("RESEARCH_OS_GEMINI_API_KEY") or os.getenv("GEMINI_API_KEY") or ""
        if not api_key.strip():
            raise RuntimeError("Gemini provider selected but its API credential is not configured")
        return GeminiProvider(
            api_key=api_key,
            model=os.getenv("RESEARCH_OS_GEMINI_MODEL", "gemini-3-flash-preview").strip(),
            endpoint_template=os.getenv(
                "RESEARCH_OS_GEMINI_ENDPOINT_TEMPLATE",
                "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            ).strip(),
        )
    if selected in {"openai", "openai-compatible"}:
        api_key = os.getenv("OPENAI_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("OpenAI-compatible provider selected but OPENAI_API_KEY is not configured")
        return OpenAICompatibleProvider(
            base_url=os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").strip(),
            model=os.getenv("OPENAI_MODEL", "gpt-5-mini").strip(),
            api_key=api_key,
            transport=UrllibJsonTransport(),
        )
    raise ValueError(f"unsupported RESEARCH_OS_PROVIDER: {selected}")


def build_cloud_fallback_provider():
    """Build an opt-in Gemini fallback for Local Mode; disabled by default.

    The endpoint is intentionally fixed to Google's HTTPS API so a configured
    API key cannot be forwarded to an arbitrary endpoint from environment data.
    """
    enabled = os.getenv("RESEARCH_OS_CLOUD_FALLBACK_ENABLED", "").strip().lower()
    selected = os.getenv("RESEARCH_OS_PROVIDER", "mock").strip().lower()
    if enabled != "true" or selected not in {"local", "ollama"}:
        return None
    api_key = os.getenv("RESEARCH_OS_GEMINI_API_KEY") or os.getenv("GEMINI_API_KEY") or ""
    if not api_key.strip():
        return None
    return GeminiProvider(
        api_key=api_key,
        model=os.getenv("RESEARCH_OS_GEMINI_MODEL", "gemini-3-flash-preview").strip(),
        endpoint_template="https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
    )

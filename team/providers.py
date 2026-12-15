from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request

from .models import estimate_tokens

# Model selection, in priority order:
#   1. OpenAI compatible endpoint from the environment
#      (TEAM_MODEL_BASE_URL, TEAM_MODEL_API_KEY, TEAM_MODEL_NAME).
#   2. Local Ollama auto detection at TEAM_OLLAMA_BASE_URL
#      (default http://127.0.0.1:11434). TEAM_OLLAMA_MODEL overrides
#      the picked model, TEAM_OLLAMA_DISABLE=1 turns detection off.
#   3. Deterministic template mode. Outputs are labelled as template
#      mode everywhere, never presented as model output.
# TEAM_MODEL_MODE=template forces template mode (used by acceptance).
# API keys are read from the environment only. They are never logged,
# never stored, and never written into artifacts or error messages.


class ProviderError(Exception):
    """A real model call failed. Message never contains the API key."""


class TemplateProvider:
    """Deterministic template mode. Full system runs with no key, no network."""

    name = "template"
    model = "template-mode"
    source = "template"
    is_real = False
    cost_per_1k_tokens = 0.0

    def __init__(self, detail: str = ""):
        self.detail = detail or (
            "No model configured. Start Ollama locally, or set "
            "TEAM_MODEL_BASE_URL and TEAM_MODEL_NAME.")

    def status(self) -> dict:
        return {"mode": "template", "provider": self.name,
                "model": self.model, "source": self.source,
                "detail": self.detail}

    def complete(self, prompt: str, system: str = "") -> dict:
        text = (
            "Template mode response. No model is connected, so agent "
            "outputs come from code and templates, not from a model. "
            f"Prompt received with {len(prompt)} characters."
        )
        return {
            "text": text,
            "provider": self.name,
            "model": self.model,
            "input_tokens": estimate_tokens(system + prompt),
            "output_tokens": estimate_tokens(text),
            "usage_estimated": True,
        }


# Backwards compatible name. Older code and tests import MockProvider.
MockProvider = TemplateProvider


class OpenAICompatibleProvider:
    """Real generation through any OpenAI compatible chat endpoint.

    Works with hosted endpoints and with local servers, including
    Ollama's OpenAI compatible API at http://127.0.0.1:11434/v1.
    """

    name = "openai-compatible"
    is_real = True

    def __init__(self, base_url: str, model: str, api_key: str = "",
                 cost_per_1k_tokens: float = 0.0, timeout_s: float = 120.0,
                 source: str = "env", name: str | None = None):
        self.base_url = (base_url or "").rstrip("/")
        self.model = model or ""
        self._api_key = api_key or ""
        self.cost_per_1k_tokens = float(cost_per_1k_tokens or 0)
        self.timeout_s = float(timeout_s or 120)
        self.source = source
        if name:
            self.name = name
        if not self.base_url or not self.model:
            raise ValueError("base_url and model are required")

    @classmethod
    def from_env(cls) -> "OpenAICompatibleProvider":
        return cls(
            base_url=os.environ.get("TEAM_MODEL_BASE_URL", ""),
            model=os.environ.get("TEAM_MODEL_NAME", ""),
            api_key=os.environ.get("TEAM_MODEL_API_KEY", ""),
            cost_per_1k_tokens=float(
                os.environ.get("TEAM_MODEL_COST_PER_1K", "0") or 0),
            timeout_s=float(os.environ.get("TEAM_MODEL_TIMEOUT_S", "120") or 120),
            source="env",
        )

    def status(self) -> dict:
        where = "Ollama on this machine" if self.source == "ollama" \
            else "OpenAI compatible endpoint from environment"
        return {"mode": "model", "provider": self.name,
                "model": self.model, "source": self.source,
                "detail": f"{self.model} via {where}"}

    def complete(self, prompt: str, system: str = "") -> dict:
        body = json.dumps({
            "model": self.model,
            "messages": [
                {"role": "system",
                 "content": system or "You are a helpful agent."},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.4,
        }).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        req = urllib.request.Request(
            self.base_url + "/chat/completions",
            data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            raise ProviderError(
                f"model endpoint returned HTTP {e.code} for model "
                f"{self.model}") from None
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise ProviderError(
                f"model endpoint unreachable ({type(e).__name__})") from None
        except (ValueError, UnicodeDecodeError):
            raise ProviderError("model endpoint returned invalid JSON") from None
        try:
            text = data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError):
            raise ProviderError(
                "model endpoint response had no message content") from None
        usage = data.get("usage") or {}
        reported_in = usage.get("prompt_tokens")
        reported_out = usage.get("completion_tokens")
        estimated = reported_in is None or reported_out is None
        return {
            "text": text.strip(),
            "provider": self.name,
            "model": self.model,
            "input_tokens": int(reported_in
                                if reported_in is not None
                                else estimate_tokens(system + prompt)),
            "output_tokens": int(reported_out
                                 if reported_out is not None
                                 else estimate_tokens(text)),
            "usage_estimated": estimated,
        }


# Preference order when Ollama has several models installed. Chat and
# instruction models first, embedding models never.
_OLLAMA_PREFERENCE = ("qwen", "llama", "mistral", "gemma", "phi",
                      "deepseek", "command", "aya")


def _pick_ollama_model(names: list) -> str:
    usable = [n for n in names if n and "embed" not in n.lower()]
    for prefix in _OLLAMA_PREFERENCE:
        for name in usable:
            if name.lower().startswith(prefix):
                return name
    return usable[0] if usable else ""


_ollama_cache: dict = {"at": 0.0, "provider": None}


def detect_ollama(timeout_s: float = 2.0):
    """Return a provider for a reachable local Ollama, else None.

    Detection is cached briefly so the chat status line and run start
    do not probe the port on every request.
    """
    if os.environ.get("TEAM_OLLAMA_DISABLE") == "1":
        return None
    now = time.time()
    if now - _ollama_cache["at"] < 15:
        return _ollama_cache["provider"]
    base = os.environ.get(
        "TEAM_OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
    provider = None
    try:
        req = urllib.request.Request(base + "/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        names = [m.get("name", "") for m in data.get("models", [])]
        override = os.environ.get("TEAM_OLLAMA_MODEL", "").strip()
        model = override or _pick_ollama_model(names)
        if model:
            provider = OpenAICompatibleProvider(
                base_url=base + "/v1", model=model, api_key="",
                cost_per_1k_tokens=0.0,
                timeout_s=float(
                    os.environ.get("TEAM_MODEL_TIMEOUT_S", "300") or 300),
                source="ollama", name="ollama")
    except Exception:  # noqa: BLE001, unreachable Ollama means fall through
        provider = None
    _ollama_cache["at"] = now
    _ollama_cache["provider"] = provider
    return provider


def get_provider():
    """Pick the best available provider. Never raises for missing config."""
    if os.environ.get("TEAM_MODEL_MODE", "").lower() == "template":
        return TemplateProvider("Template mode forced by TEAM_MODEL_MODE.")
    if os.environ.get("TEAM_MODEL_BASE_URL"):
        if os.environ.get("TEAM_MODEL_NAME"):
            return OpenAICompatibleProvider.from_env()
        # Incomplete env config: say so, then still try Ollama.
        ollama = detect_ollama()
        if ollama:
            return ollama
        return TemplateProvider(
            "TEAM_MODEL_BASE_URL is set but TEAM_MODEL_NAME is missing, "
            "and no local Ollama was found.")
    ollama = detect_ollama()
    if ollama:
        return ollama
    return TemplateProvider()


def model_status() -> dict:
    return get_provider().status()

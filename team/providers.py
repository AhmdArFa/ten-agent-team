from __future__ import annotations

import json
import os
import urllib.request

from .models import estimate_tokens


class MockProvider:
    """Deterministic provider. Full system runs with no key and no network."""

    name = "mock"
    model = "mock-deterministic"
    cost_per_1k_tokens = 0.0

    def complete(self, prompt: str, system: str = "") -> dict:
        text = (
            "Mock provider response. "
            f"Prompt received with {len(prompt)} characters. "
            "Structured work is produced by agent code and tools, not invented here."
        )
        return {
            "text": text,
            "provider": self.name,
            "model": self.model,
            "input_tokens": estimate_tokens(system + prompt),
            "output_tokens": estimate_tokens(text),
        }


class OpenAICompatibleProvider:
    """Adapter for any OpenAI compatible endpoint, including local models.

    Configured only through environment variables:
    TEAM_MODEL_BASE_URL, TEAM_MODEL_API_KEY, TEAM_MODEL_NAME,
    TEAM_MODEL_COST_PER_1K (optional, default 0).
    The key is never logged and never stored.
    """

    name = "openai-compatible"

    def __init__(self):
        self.base_url = os.environ.get("TEAM_MODEL_BASE_URL", "").rstrip("/")
        self.api_key = os.environ.get("TEAM_MODEL_API_KEY", "")
        self.model = os.environ.get("TEAM_MODEL_NAME", "")
        self.cost_per_1k_tokens = float(os.environ.get("TEAM_MODEL_COST_PER_1K", "0") or 0)
        if not self.base_url or not self.model:
            raise ValueError(
                "TEAM_MODEL_BASE_URL and TEAM_MODEL_NAME must be set for the real provider"
            )

    def complete(self, prompt: str, system: str = "") -> dict:
        body = json.dumps(
            {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system or "You are a helpful agent."},
                    {"role": "user", "content": prompt},
                ],
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            self.base_url + "/chat/completions",
            data=body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        text = data["choices"][0]["message"]["content"]
        usage = data.get("usage") or {}
        return {
            "text": text,
            "provider": self.name,
            "model": self.model,
            "input_tokens": int(usage.get("prompt_tokens") or estimate_tokens(system + prompt)),
            "output_tokens": int(usage.get("completion_tokens") or estimate_tokens(text)),
        }


def get_provider():
    if os.environ.get("TEAM_MODEL_BASE_URL"):
        return OpenAICompatibleProvider()
    return MockProvider()

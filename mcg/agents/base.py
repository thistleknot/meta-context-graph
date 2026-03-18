"""LLM provider abstraction and base agent class.

Provider selection via environment variables:
  MCG_LLM_PROVIDER=anthropic  (default)  uses anthropic SDK
  MCG_LLM_PROVIDER=openai               uses openai SDK (covers Copilot proxy)
  MCG_BASE_URL=http://127.0.0.1:8069/v1  override base URL (Copilot proxy default)
  MCG_API_KEY=dummy-key                  override API key
  MCG_MODEL=gpt-4.1                      override model
"""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from typing import Any

from mcg import config


# ---------------------------------------------------------------------------
# LLM Provider protocol + implementations
# ---------------------------------------------------------------------------

class LLMProvider(ABC):
    """Minimal interface every provider must satisfy."""

    @abstractmethod
    def complete(
        self,
        system: str,
        user: str,
        *,
        json_mode: bool = True,
        max_tokens: int = 4096,
    ) -> str:
        """Return the raw text response from the model."""


class AnthropicProvider(LLMProvider):
    """Uses the official Anthropic SDK."""

    def __init__(self, model: str = config.MODEL) -> None:
        try:
            import anthropic as _ant
        except ImportError as exc:
            raise ImportError(
                "Install the 'anthropic' package: pip install anthropic"
            ) from exc
        self._client = _ant.Anthropic()
        self._model = model

    def complete(
        self,
        system: str,
        user: str,
        *,
        json_mode: bool = True,
        max_tokens: int = 4096,
    ) -> str:
        response = self._client.messages.create(
            model=self._model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": user}],
        )
        return response.content[0].text


class OpenAICompatibleProvider(LLMProvider):
    """OpenAI-compatible endpoint — works with:
      - OpenAI API
      - Copilot proxy (http://127.0.0.1:8069/v1, api_key='dummy-key')
      - Azure OpenAI
      - Local Ollama
    """

    def __init__(
        self,
        model: str = config.MODEL,
        base_url: str = config.OPENAI_BASE_URL,
        api_key: str = config.OPENAI_API_KEY,
    ) -> None:
        try:
            import openai as _oai
        except ImportError as exc:
            raise ImportError(
                "Install the 'openai' package: pip install openai"
            ) from exc
        self._client = _oai.OpenAI(api_key=api_key, base_url=base_url)
        self._model = model

    def complete(
        self,
        system: str,
        user: str,
        *,
        json_mode: bool = True,
        max_tokens: int = 4096,
    ) -> str:
        kwargs: dict[str, Any] = {
            "model": self._model,
            "max_tokens": max_tokens,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        response = self._client.chat.completions.create(**kwargs)
        return response.choices[0].message.content or ""


def build_provider() -> LLMProvider:
    """Factory: reads MCG_LLM_PROVIDER env var and returns the right provider."""
    if config.LLM_PROVIDER == "openai":
        return OpenAICompatibleProvider()
    return AnthropicProvider()


# ---------------------------------------------------------------------------
# JSON extraction helper
# ---------------------------------------------------------------------------

def _extract_json(text: str) -> dict:
    """Extract the first JSON object from a text response (handles markdown fences)."""
    # Strip ```json ... ``` fences
    text = re.sub(r"```(?:json)?\s*", "", text).strip().rstrip("`")
    # Find outermost braces
    start = text.find("{")
    if start == -1:
        raise ValueError(f"No JSON object found in response:\n{text[:500]}")
    depth = 0
    for i, ch in enumerate(text[start:], start):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return json.loads(text[start : i + 1])
    raise ValueError(f"Malformed JSON in response:\n{text[:500]}")


# ---------------------------------------------------------------------------
# BaseAgent
# ---------------------------------------------------------------------------

class BaseAgent:
    """Shared LLM call + JSON parse + retry logic for all specialist agents."""

    name: str = "base"

    def __init__(self, provider: LLMProvider | None = None) -> None:
        self._llm = provider or build_provider()

    def _call(
        self,
        system_prompt: str,
        user_content: str,
        *,
        max_retries: int = config.MAX_RETRIES,
    ) -> dict:
        """Call the LLM and parse the JSON response, retrying on parse failure."""
        last_error: Exception | None = None
        for attempt in range(max_retries + 1):
            try:
                raw = self._llm.complete(system_prompt, user_content, json_mode=True)
                return _extract_json(raw)
            except (ValueError, json.JSONDecodeError) as exc:
                last_error = exc
                if attempt < max_retries:
                    # Inject the parse error into the next attempt
                    user_content = (
                        f"{user_content}\n\n"
                        f"[PARSE ERROR on attempt {attempt + 1}: {exc}. "
                        f"Respond with valid JSON only.]"
                    )
        raise RuntimeError(
            f"[{self.name}] Failed to get valid JSON after {max_retries + 1} attempts: "
            f"{last_error}"
        ) from last_error

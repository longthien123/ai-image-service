"""LLM client for any OpenAI-compatible /chat/completions endpoint (Viettel AI, vLLM, ...).

Plain httpx instead of the `openai` + `instructor` stack: fewer dependencies,
and it works with providers that only partially follow the OpenAI schema.
Structured output is requested via `response_format` when supported and
always validated locally (see `jsonutil.parse_model`).
"""

from __future__ import annotations

import logging
import random
import time
from dataclasses import dataclass
from typing import Protocol

import httpx

from .observability import call_model

logger = logging.getLogger("chatbot_core.llm")


@dataclass
class LLMResult:
    text: str
    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None


class LLMError(RuntimeError):
    pass


class LLMClient(Protocol):
    model: str

    def chat(self, messages: list[dict], *, json_mode: bool = False, max_tokens: int | None = None,
             temperature: float | None = None, step: str = "chat") -> LLMResult: ...


class OpenAICompatibleClient:
    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str,
        *,
        provider: str = "viettel",
        timeout: float = 30.0,
        max_retries: int = 2,
        max_tokens: int = 1024,
        temperature: float = 0.0,
        json_mode_supported: bool = True,
        auth_header: str = "Authorization",
        auth_prefix: str = "Bearer ",
        extra_headers: dict[str, str] | None = None,
        extra_body: dict | None = None,
        transport: httpx.BaseTransport | None = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.provider = provider
        self.max_retries = max_retries
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.json_mode_supported = json_mode_supported
        self.extra_body = extra_body or {}
        self.backoff_seconds = 0.5
        headers = {auth_header: f"{auth_prefix}{api_key}", **(extra_headers or {})}
        self._client = httpx.Client(timeout=timeout, headers=headers, transport=transport)

    def _post(self, body: dict) -> dict:
        last: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                resp = self._client.post(f"{self.base_url}/chat/completions", json=body)
                if resp.status_code in (429, 500, 502, 503, 504) and attempt < self.max_retries:
                    raise LLMError(f"retryable status {resp.status_code}")
                resp.raise_for_status()
                return resp.json()
            except (httpx.TransportError, LLMError) as exc:
                last = exc
                if attempt >= self.max_retries:
                    break
                time.sleep(min(4.0, self.backoff_seconds * 2**attempt) + random.random() * 0.2 * self.backoff_seconds)
            except httpx.HTTPStatusError as exc:
                raise LLMError(f"LLM HTTP {exc.response.status_code}") from exc
        raise LLMError(f"LLM unavailable: {type(last).__name__}") from last

    def chat(self, messages: list[dict], *, json_mode: bool = False, max_tokens: int | None = None,
             temperature: float | None = None, step: str = "chat") -> LLMResult:
        body = {
            "model": self.model,
            "messages": messages,
            "max_tokens": max_tokens or self.max_tokens,
            "temperature": self.temperature if temperature is None else temperature,
            **self.extra_body,
        }
        if json_mode and self.json_mode_supported:
            body["response_format"] = {"type": "json_object"}

        def invoke() -> LLMResult:
            data = self._post(body)
            try:
                text = data["choices"][0]["message"]["content"] or ""
            except (KeyError, IndexError, TypeError) as exc:
                raise LLMError("Malformed LLM response") from exc
            usage = data.get("usage") or {}
            return LLMResult(
                text=text,
                model=str(data.get("model") or self.model),
                input_tokens=usage.get("prompt_tokens"),
                output_tokens=usage.get("completion_tokens"),
            )

        return call_model(invoke, model=self.model, provider=self.provider, workflow_step=step)

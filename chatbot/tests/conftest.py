"""Shared fixtures: a pipeline wired with fakes (no network, no models)."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from chatbot_core.config import load_config
from chatbot_core.embeddings import HashingEmbedder
from chatbot_core.factory import build_pipeline, ingest
from chatbot_core.guardrails import InjectionDetector
from chatbot_core.llm import LLMError, LLMResult

ROOT = Path(__file__).resolve().parents[1]
MODELS = Path(os.environ.get("MODELS_DIR", ROOT / "models"))


class FakeLLM:
    """Scripted LLM: `handler(step, messages) -> str`; records every call."""

    model = "fake-model"

    def __init__(self, handler):
        self.handler = handler
        self.calls: list[tuple[str, list[dict]]] = []

    def chat(self, messages, *, json_mode=False, max_tokens=None, temperature=None, step="chat"):
        self.calls.append((step, messages))
        out = self.handler(step, messages)
        if isinstance(out, Exception):
            raise out
        return LLMResult(text=out, model=self.model, input_tokens=10, output_tokens=5)

    def steps(self) -> list[str]:
        return [s for s, _ in self.calls]


def chunk_ids_in_prompt(messages: list[dict]) -> list[str]:
    import re

    return re.findall(r"^\[([^\]]+)\]", messages[-1]["content"], re.MULTILINE)


@pytest.fixture
def config(monkeypatch):
    for key in ("STORE_BACKEND", "CACHE_BACKEND", "RATELIMIT_BACKEND"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("LLM_BASE_URL", "http://fake")
    monkeypatch.setenv("LLM_MODEL", "fake-model")
    cfg = load_config(ROOT / "project" / "project.yaml")
    cfg.embedding.provider = "hashing"
    cfg.ratelimit.cooldown_seconds = 0
    cfg.ratelimit.per_minute = 1000
    # Hashing embeddings are not semantic: route by keywords / fake LLM in tests.
    cfg.router.docs_threshold = 0.99
    cfg.router.docs_floor = 0.99
    return cfg


@pytest.fixture
def make_pipeline(config):
    def _make(handler, **overrides):
        for section, values in overrides.items():
            for k, v in values.items():
                setattr(getattr(config, section), k, v)
        llm = FakeLLM(handler)
        pipeline = build_pipeline(config, llm=llm, embedder=HashingEmbedder(384), detector=InjectionDetector(None))
        ingest(pipeline)
        return pipeline, llm

    return _make


def docs_answer(text: str, source_index: int = 0, claim: str | None = None):
    """Handler: route=docs, answer with one claim citing the N-th retrieved chunk."""

    def handler(step, messages):
        if step == "route":
            return json.dumps({"route": "docs"})
        if step.startswith("grounded_answer"):
            ids = chunk_ids_in_prompt(messages)
            return json.dumps({"answer": text, "claims": [{"text": claim or text, "sources": [ids[source_index]]}]},
                              ensure_ascii=False)
        raise AssertionError(step)

    return handler


__all__ = ["FakeLLM", "LLMError", "docs_answer", "chunk_ids_in_prompt", "MODELS", "ROOT"]

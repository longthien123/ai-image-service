"""The request pipeline: every safety layer in a fixed order.

  rate limit -> input guard -> embed question -> semantic cache
  -> router -> (docs: hybrid retrieval -> grounded draft -> claim validation)
               (legal: model knowledge + disclaimer)
               (out_of_scope: fixed message)
  -> output guard -> cache store -> telemetry
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

import numpy as np

from .cache import AnswerCache, CacheScope, user_scope_for
from .config import AppConfig
from .contracts import ChatResponse, GuardrailAction, ResponseStatus, Route, TokenUsage
from .embeddings import Embedder
from .grounding import ABSTAIN_MESSAGE, ClaimValidator, generate_draft
from .guardrails import InputGuard, OutputGuard
from .legal import answer_legal
from .llm import LLMClient
from .observability import collect_usage, record_cache, record_fallback, record_guardrail, record_request, span, telemetry_context
from .ratelimit import RateLimiter
from .retrieval import HybridRetriever, VectorStore
from .router import Router

logger = logging.getLogger("chatbot_core.pipeline")

PROMPT_VERSION = "v1"


@dataclass
class Components:
    config: AppConfig
    llm: LLMClient
    embedder: Embedder
    store: VectorStore
    retriever: HybridRetriever
    input_guard: InputGuard
    output_guard: OutputGuard
    validator: ClaimValidator
    router: Router
    cache: AnswerCache
    limiter: RateLimiter | None


class ChatPipeline:
    def __init__(self, c: Components):
        self.c = c
        cfg = c.config
        self.docs_prompt = c.output_guard.protect(cfg.prompt("docs_system"))
        self.legal_prompt = c.output_guard.protect(cfg.prompt("legal_system"))

    # ---- public -------------------------------------------------------
    def ask(self, question: str, *, user_id: str | None = None, session_id: str | None = None,
            client_id: str | None = None) -> ChatResponse:
        started = time.perf_counter()
        with telemetry_context(surface=self.c.config.project.id, user_id=user_id, session_id=session_id), \
                collect_usage() as totals, span("chatbot.ask") as s:
            response = self._ask(question, user_id=user_id, client_id=client_id or user_id or session_id)
            latency = int((time.perf_counter() - started) * 1000)
            usage = None
            if totals.input_tokens or totals.output_tokens:
                usage = TokenUsage(input_tokens=totals.input_tokens, output_tokens=totals.output_tokens)
            response = response.model_copy(update={"latency_ms": latency, "usage": usage})
            s.set_attribute("app.ai.status", response.status.value)
            s.set_attribute("app.ai.route", response.route.value if response.route else "none")
            record_request(response.route.value if response.route else None, response.status.value, latency)
            return response

    # ---- steps --------------------------------------------------------
    def _ask(self, question: str, *, user_id: str | None, client_id: str | None) -> ChatResponse:
        cfg = self.c.config
        if self.c.limiter is not None:
            allowed, msg = self.c.limiter.check(client_id or "anonymous")
            if not allowed:
                return ChatResponse(status=ResponseStatus.RATE_LIMITED, answer=msg or "", reason="rate_limited")

        guard = self.c.input_guard.check(question)
        record_guardrail("input", guard.action.value, guard.detectors)
        if guard.action == GuardrailAction.BLOCK:
            return ChatResponse(status=ResponseStatus.BLOCKED, answer=guard.reason or "", reason=",".join(guard.detectors))
        had_pii = guard.action == GuardrailAction.SANITIZED
        q = guard.sanitized_text if had_pii else question.strip()

        try:
            qvec = self.c.retriever.embed_query(q)
        except Exception as exc:  # noqa: BLE001
            logger.warning("query embedding failed: %s", type(exc).__name__)
            qvec = None

        # Router first (cheap), so the cache scope includes the route.
        best = None
        if qvec is not None:
            try:
                hits = self.c.store.search(qvec, 1)
                best = hits[0][1] if hits else None
            except Exception as exc:  # noqa: BLE001
                logger.warning("store search failed: %s", type(exc).__name__)
        try:
            route, why = self.c.router.route(q, best)
        except Exception as exc:  # noqa: BLE001
            record_fallback(type(exc).__name__)
            return self._fallback("router")
        logger.info("route=%s reason=%s", route.value, why)

        if route == Route.OUT_OF_SCOPE:
            return ChatResponse(status=ResponseStatus.OUT_OF_SCOPE, route=route, answer=cfg.project.out_of_scope_message,
                                reason=why)

        scope = self._scope(route, user_id) if (qvec is not None and not had_pii) else None
        if scope is not None:
            hit = self.c.cache.lookup(scope, q, qvec)
            if hit:
                record_cache(f"hit_{hit['cache_match']}")
                cached = ChatResponse.model_validate(hit["answer_data"])
                return cached.model_copy(update={"cache": hit["cache_match"]})
            record_cache("miss")

        try:
            if route == Route.DOCS:
                response = self._answer_docs(q, qvec)
            else:
                response = answer_legal(self.c.llm, self.legal_prompt, q)
        except Exception as exc:  # noqa: BLE001
            logger.warning("generation failed: %s", type(exc).__name__)
            record_fallback(type(exc).__name__)
            return self._fallback(type(exc).__name__)

        response = self._guard_output(response)
        if response.status == ResponseStatus.GENERAL_KNOWLEDGE:
            response = response.model_copy(update={"disclaimer": cfg.project.legal_disclaimer})
        elif response.status == ResponseStatus.GROUNDED and cfg.project.docs_disclaimer:
            response = response.model_copy(update={"disclaimer": cfg.project.docs_disclaimer})

        if scope is not None and response.status in (ResponseStatus.GROUNDED, ResponseStatus.GENERAL_KNOWLEDGE):
            ttl = cfg.cache.ttl_docs_seconds if route == Route.DOCS else cfg.cache.ttl_legal_seconds
            if self.c.cache.store(scope, q, qvec, response.model_dump(mode="json", exclude={"usage"}), ttl):
                record_cache("store")
        return response

    def _answer_docs(self, q: str, qvec: np.ndarray | None) -> ChatResponse:
        chunks = self.c.retriever.retrieve(q, qvec)
        if not chunks:
            return ChatResponse(status=ResponseStatus.ABSTAINED, route=Route.DOCS, answer=ABSTAIN_MESSAGE,
                                reason="no_chunks")
        draft = generate_draft(self.c.llm, self.docs_prompt, q, chunks)
        return self.c.validator.validate(draft, chunks)

    def _guard_output(self, response: ChatResponse) -> ChatResponse:
        if not response.answer:
            return response
        verdict = self.c.output_guard.check(response.answer)
        record_guardrail("output", verdict.action.value, verdict.detectors)
        if verdict.action == GuardrailAction.BLOCK:
            return ChatResponse(status=ResponseStatus.BLOCKED, route=response.route, answer=verdict.reason or "",
                                reason=",".join(verdict.detectors))
        if verdict.action == GuardrailAction.SANITIZED:
            claims = [c.model_copy(update={"text": self.c.output_guard.check(c.text).sanitized_text or c.text})
                      for c in response.claims]
            return response.model_copy(update={"answer": verdict.sanitized_text, "claims": claims})
        return response

    def _scope(self, route: Route, user_id: str | None) -> CacheScope | None:
        cfg = self.c.config
        user_scope = user_scope_for(user_id, cfg.cache.hmac_secret, cfg.cache.user_scoped)
        if user_scope is None:
            return None
        source_hash = self.c.store.corpus_hash() if route == Route.DOCS else "legal-knowledge"
        return CacheScope(
            namespace=cfg.project.id,
            route=route.value,
            source_hash=source_hash,
            prompt_scope=PROMPT_VERSION,
            model_scope=f"{cfg.llm.provider}:{cfg.llm.model}",
            embedding_scope=self.c.embedder.name,
            user_scope=user_scope,
        )

    def _fallback(self, reason: str) -> ChatResponse:
        return ChatResponse(status=ResponseStatus.FALLBACK, answer=self.c.config.project.fallback_message, reason=reason)


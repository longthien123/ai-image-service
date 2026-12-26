"""Build a ready-to-use ChatPipeline from an AppConfig."""

from __future__ import annotations

import logging
from pathlib import Path

from .cache import InMemoryCache, NullCache, ValkeySemanticCache
from .config import AppConfig
from .embeddings import E5OnnxEmbedder, Embedder, HashingEmbedder, OpenAICompatibleEmbedder
from .grounding import ClaimValidator, GroundingMode
from .guardrails import InjectionDetector, InputGuard, OnnxInjectionClassifier, OutputGuard
from .ingest import IngestReport, ingest_directory
from .llm import LLMClient, OpenAICompatibleClient
from .observability import configure_pricing
from .pipeline import ChatPipeline, Components
from .ratelimit import RateLimiter
from .retrieval import HybridRetriever, InMemoryStore, PgVectorStore, VectorStore
from .router import Router

logger = logging.getLogger("chatbot_core.factory")


def build_embedder(cfg: AppConfig) -> Embedder:
    e = cfg.embedding
    if e.provider == "hashing":
        return HashingEmbedder(e.dim)
    if e.provider == "api":
        return OpenAICompatibleEmbedder(e.base_url, e.model, e.api_key, e.dim,
                                        query_prefix=e.query_prefix, passage_prefix=e.passage_prefix)
    return E5OnnxEmbedder(str(cfg.resolve(e.model_dir)), onnx_file=e.onnx_file)


def build_detector(cfg: AppConfig) -> InjectionDetector:
    g = cfg.guardrails
    classifier = None
    if g.injection_model_dir:
        model_dir = cfg.resolve(g.injection_model_dir)
        try:
            classifier = OnnxInjectionClassifier(str(model_dir))
        except Exception as exc:  # noqa: BLE001
            if g.require_model:
                raise
            logger.warning("Injection model not loaded (%s): rules-only mode", type(exc).__name__)
    return InjectionDetector(classifier, threshold=g.injection_threshold, require_model=g.require_model,
                             model_languages=g.injection_model_languages)


def build_llm(cfg: AppConfig) -> LLMClient:
    l = cfg.llm
    if not (l.base_url and l.model):
        raise ValueError("llm.base_url and llm.model must be set (LLM_BASE_URL / LLM_MODEL)")
    if l.pricing:
        configure_pricing({l.model: l.pricing})
    return OpenAICompatibleClient(
        l.base_url, l.model, l.api_key, provider=l.provider, timeout=l.timeout_seconds, max_retries=l.max_retries,
        max_tokens=l.max_tokens, temperature=l.temperature, json_mode_supported=l.json_mode,
        auth_header=l.auth_header, auth_prefix=l.auth_prefix, extra_headers=l.extra_headers, extra_body=l.extra_body,
    )


def build_store(cfg: AppConfig, dim: int) -> VectorStore:
    if cfg.store.backend == "pgvector":
        return PgVectorStore(cfg.store.dsn, cfg.store.table, dim)
    return InMemoryStore()


def _valkey(url: str):
    import valkey

    return valkey.Valkey.from_url(url, socket_timeout=2.0, socket_connect_timeout=2.0)


def build_pipeline(cfg: AppConfig, *, llm: LLMClient | None = None, embedder: Embedder | None = None,
                   detector: InjectionDetector | None = None, store: VectorStore | None = None) -> ChatPipeline:
    embedder = embedder or build_embedder(cfg)
    detector = detector or build_detector(cfg)
    llm = llm or build_llm(cfg)
    store = store or build_store(cfg, embedder.dim)

    if cfg.cache.backend == "valkey":
        cache = ValkeySemanticCache(_valkey(cfg.cache.url), index_name=cfg.cache.index_name,
                                    key_prefix=cfg.cache.key_prefix, dim=embedder.dim,
                                    max_distance=cfg.cache.max_distance)
        cache.ensure_index()
    elif cfg.cache.backend == "memory":
        cache = InMemoryCache(max_distance=cfg.cache.max_distance)
    else:
        cache = NullCache()

    limiter = None
    if cfg.ratelimit.backend != "none":
        client = _valkey(cfg.cache.url) if cfg.ratelimit.backend == "valkey" else None
        limiter = RateLimiter(client, per_minute=cfg.ratelimit.per_minute,
                              cooldown_seconds=cfg.ratelimit.cooldown_seconds,
                              fail_open=cfg.ratelimit.fail_open, key_prefix=cfg.project.id)

    output_guard = OutputGuard([cfg.prompt("docs_system"), cfg.prompt("legal_system")])
    components = Components(
        config=cfg,
        llm=llm,
        embedder=embedder,
        store=store,
        retriever=HybridRetriever(store, embedder, top_k=cfg.retrieval.top_k,
                                  dense_candidates=cfg.retrieval.dense_candidates),
        input_guard=InputGuard(detector, max_chars=cfg.guardrails.max_input_chars),
        output_guard=output_guard,
        validator=ClaimValidator(embedder, GroundingMode(cfg.grounding.mode),
                                 semantic_threshold=cfg.grounding.semantic_threshold,
                                 overlap_threshold=cfg.grounding.overlap_threshold),
        router=Router(llm, cfg.prompt("router_system"), docs_threshold=cfg.router.docs_threshold,
                      docs_floor=cfg.router.docs_floor, use_llm=cfg.router.use_llm,
                      doc_keywords=cfg.project.doc_keywords),
        cache=cache,
        limiter=limiter,
    )
    return ChatPipeline(components)


def ingest(pipeline: ChatPipeline, directory: str | Path | None = None) -> IngestReport:
    cfg = pipeline.c.config
    return ingest_directory(
        directory or cfg.resolve(cfg.documents.dir), pipeline.c.store, pipeline.c.embedder,
        pipeline.c.input_guard.detector, cfg.retrieval.chunk_max_chars, cfg.retrieval.chunk_overlap,
    )

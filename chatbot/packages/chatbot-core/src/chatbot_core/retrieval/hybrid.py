"""Hybrid retrieval: dense (vector store) + BM25, fused with RRF and adaptive-k.

Algorithm ported from techx_ai_common.retrieval; generalised from reviews to
document chunks and switched to the Vietnamese tokenizer.
"""

from __future__ import annotations

import logging
import threading
from statistics import fmean, pstdev

import numpy as np
from rank_bm25 import BM25Okapi

from ..contracts import Chunk, RetrievedChunk
from ..embeddings import Embedder
from ..observability import span
from ..text import tokenize
from .store import VectorStore

logger = logging.getLogger("chatbot_core.retrieval")

RRF_K = 60.0
MIN_DYNAMIC_K = 2


def estimate_adaptive_k(scores: list[float], max_k: int, min_k: int = MIN_DYNAMIC_K) -> int:
    """Keep more evidence unless a clear score gap shows a focused question."""
    upper = min(max_k, len(scores))
    if upper <= min_k:
        return upper
    ordered = sorted(scores, reverse=True)[:upper]
    gaps = [ordered[i] - ordered[i + 1] for i in range(len(ordered) - 1)]
    largest = max(gaps)
    if largest <= fmean(gaps) + pstdev(gaps) + 1e-6:
        return upper
    return min(upper, max(min_k, gaps.index(largest) + 1))


class HybridRetriever:
    def __init__(self, store: VectorStore, embedder: Embedder, top_k: int = 5, dense_candidates: int = 30):
        self.store = store
        self.embedder = embedder
        self.top_k = top_k
        self.dense_candidates = dense_candidates
        self._lock = threading.Lock()
        self._bm25_hash: str | None = None
        self._bm25: BM25Okapi | None = None
        self._bm25_chunks: list[Chunk] = []

    def _bm25_index(self) -> tuple[BM25Okapi | None, list[Chunk]]:
        current = self.store.corpus_hash()
        with self._lock:
            if self._bm25_hash != current:
                chunks = self.store.all_chunks()
                corpus = [tokenize(f"{c.title} {c.section} {c.text}") for c in chunks]
                self._bm25 = BM25Okapi(corpus) if chunks else None
                self._bm25_chunks = chunks
                self._bm25_hash = current
            return self._bm25, self._bm25_chunks

    def embed_query(self, question: str) -> np.ndarray:
        return self.embedder.encode([question], "query")[0]

    def retrieve(self, question: str, query_vec: np.ndarray | None = None) -> list[RetrievedChunk]:
        with span("retrieval documents") as s:
            result = self._retrieve(question, query_vec)
            s.set_attribute("app.ai.retrieval.result_count", len(result))
            return result

    def _retrieve(self, question: str, query_vec: np.ndarray | None) -> list[RetrievedChunk]:
        dense: dict[str, tuple[Chunk, float]] = {}
        try:
            vec = query_vec if query_vec is not None else self.embed_query(question)
            for chunk, score in self.store.search(vec, self.dense_candidates):
                dense[chunk.chunk_id] = (chunk, score)
        except Exception as exc:  # noqa: BLE001
            logger.warning("retrieval_mode=bm25_only dense_error=%s", type(exc).__name__)

        sparse: dict[str, tuple[Chunk, float]] = {}
        try:
            bm25, chunks = self._bm25_index()
            tokens = tokenize(question)
            if bm25 is not None and tokens:
                scores = bm25.get_scores(tokens)
                for idx in np.argsort(-scores)[: self.dense_candidates]:
                    if scores[idx] > 0:
                        sparse[chunks[idx].chunk_id] = (chunks[idx], float(scores[idx]))
        except Exception as exc:  # noqa: BLE001
            logger.warning("retrieval_mode=dense_only bm25_error=%s", type(exc).__name__)

        if not dense and not sparse:
            return []

        def ranks(table: dict[str, tuple[Chunk, float]]) -> dict[str, int]:
            ordered = sorted(table.items(), key=lambda kv: (-kv[1][1], kv[0]))
            return {cid: r for r, (cid, _) in enumerate(ordered, 1)}

        dense_ranks, sparse_ranks = ranks(dense), ranks(sparse)
        ids = set(dense) | set(sparse)
        fused = []
        for cid in ids:
            score = sum(1.0 / (RRF_K + r[cid]) for r in (dense_ranks, sparse_ranks) if cid in r)
            chunk = (dense.get(cid) or sparse.get(cid))[0]
            fused.append((cid, score, chunk))
        fused.sort(key=lambda x: (-x[1], x[0]))

        basis = [s for _, s in sorted(dense.values(), key=lambda v: -v[1])] or [s for _, s in sorted(sparse.values(), key=lambda v: -v[1])]
        k = estimate_adaptive_k(basis, self.top_k)
        logger.info("retrieval dense=%d bm25=%d adaptive_k=%d", len(dense), len(sparse), k)
        return [
            RetrievedChunk(chunk=chunk, score=score, dense_score=dense[cid][1] if cid in dense else None)
            for cid, score, chunk in fused[:k]
        ]

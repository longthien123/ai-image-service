"""Route a question to: project documents (RAG), general legal knowledge, or out of scope.

1. Embedding similarity to the project's documents. A strong match goes to
   DOCS without an extra model call.
2. Otherwise ask the LLM to classify (cheap JSON call).
3. If the LLM fails, fall back to keyword heuristics.
"""

from __future__ import annotations

import logging

from .contracts import Route
from .jsonutil import extract_json_object
from .llm import LLMClient
from .text import normalize, strip_accents

logger = logging.getLogger("chatbot_core.router")

LEGAL_HINTS = [
    "luat", "nghi dinh", "thong tu", "phap luat", "phap ly", "hop dong", "boi thuong", "xu phat", "muc phat",
    "quyen", "nghia vu", "toa an", "khoi kien", "tranh chap", "hinh su", "dan su", "lao dong", "thua ke",
    "ly hon", "dat dai", "thue", "bao hiem xa hoi", "giay phep", "vi pham", "trach nhiem phap ly", "hien phap",
]


class Router:
    def __init__(self, llm: LLMClient | None, system_prompt: str, docs_threshold: float = 0.88,
                 docs_floor: float = 0.85, use_llm: bool = True, doc_keywords: list[str] | None = None):
        self.llm = llm
        self.system_prompt = system_prompt
        self.docs_threshold = docs_threshold
        self.docs_floor = docs_floor
        self.use_llm = use_llm and llm is not None
        self.doc_keywords = [strip_accents(normalize(k)) for k in (doc_keywords or [])]

    def route(self, question: str, best_doc_score: float | None) -> tuple[Route, str]:
        """Returns (route, reason)."""
        if best_doc_score is not None and best_doc_score >= self.docs_threshold:
            return Route.DOCS, f"doc_similarity={best_doc_score:.3f}"
        if self.use_llm:
            try:
                result = self.llm.chat(
                    [{"role": "system", "content": self.system_prompt}, {"role": "user", "content": question}],
                    json_mode=True, max_tokens=20, step="route",
                )
                label = str(extract_json_object(result.text).get("route", "")).strip().lower()
                if label in {r.value for r in Route}:
                    return Route(label), "llm"
            except Exception as exc:  # noqa: BLE001
                logger.warning("router llm failed: %s (heuristics)", type(exc).__name__)
        return self._heuristic(question, best_doc_score)

    def _heuristic(self, question: str, best_doc_score: float | None) -> tuple[Route, str]:
        folded = strip_accents(normalize(question))
        if any(k and k in folded for k in self.doc_keywords):
            return Route.DOCS, "keyword_docs"
        if best_doc_score is not None and best_doc_score >= self.docs_floor:
            return Route.DOCS, f"doc_similarity_floor={best_doc_score:.3f}"
        if any(h in folded for h in LEGAL_HINTS):
            return Route.LEGAL, "keyword_legal"
        return Route.OUT_OF_SCOPE, "heuristic"

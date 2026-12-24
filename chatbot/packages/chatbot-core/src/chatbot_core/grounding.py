"""Grounded answer generation + claim validation for the project's own documents.

Ported from techx_ai_common.grounding (review summaries) and generalised to
document chunks. Validation layers, in order, for every claim:
  1. citation  - every cited source id must be one of the retrieved chunks;
  2. numbers   - a number in the claim must appear in a cited chunk
                 (fees, deadlines, percentages must never be invented);
  3. support   - semantic similarity (embedder) OR lexical overlap with the
                 cited chunks must pass a threshold. With multilingual-e5-small
                 true and false paraphrases of a chunk score close together
                 (~0.86 vs ~0.85 on the sample docs), so the semantic bar is
                 high and lexical overlap carries most of the decision.
The final answer is rebuilt from surviving claims only; model text that did
not survive validation is never shown.
"""

from __future__ import annotations

import logging
from enum import Enum

import numpy as np

from .contracts import ChatResponse, Citation, GroundedClaim, GroundedDraft, ResponseStatus, RetrievedChunk, Route
from .embeddings import Embedder
from .jsonutil import parse_model
from .llm import LLMClient
from .text import extract_numbers, tokenize

logger = logging.getLogger("chatbot_core.grounding")

ABSTAIN_MESSAGE = "Tài liệu hiện có chưa đủ thông tin để trả lời câu hỏi này."


class GroundingMode(str, Enum):
    SEMANTIC = "semantic"
    LEXICAL = "lexical"
    HYBRID = "hybrid"


def build_docs_prompt(question: str, chunks: list[RetrievedChunk]) -> str:
    lines = []
    for rc in chunks:
        c = rc.chunk
        header = " > ".join(x for x in (c.title, c.section) if x)
        lines.append(f"[{c.chunk_id}] ({header})\n{c.text}")
    return (
        f"Câu hỏi của người dùng: {question}\n\n"
        "Tài liệu (mỗi đoạn có mã nguồn trong ngoặc vuông):\n\n" + "\n\n".join(lines) +
        "\n\nChỉ dùng các đoạn tài liệu trên để trả lời. Trả về đúng một JSON object."
    )


def generate_draft(llm: LLMClient, system_prompt: str, question: str, chunks: list[RetrievedChunk]) -> GroundedDraft:
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": build_docs_prompt(question, chunks)},
    ]
    result = llm.chat(messages, json_mode=True, step="grounded_answer")
    try:
        return parse_model(result.text, GroundedDraft)
    except Exception:
        logger.info("grounded draft invalid JSON; retrying once")
        messages += [
            {"role": "assistant", "content": result.text[:2000]},
            {"role": "user", "content": 'Đầu ra chưa đúng định dạng. Chỉ trả về JSON: {"answer": "...", "claims": [{"text": "...", "sources": ["mã"]}]}'},
        ]
        return parse_model(llm.chat(messages, json_mode=True, step="grounded_answer_retry").text, GroundedDraft)


class ClaimValidator:
    def __init__(self, embedder: Embedder | None, mode: GroundingMode = GroundingMode.HYBRID,
                 semantic_threshold: float = 0.88, overlap_threshold: float = 0.6):
        self.embedder = embedder
        self.mode = mode if embedder is not None else GroundingMode.LEXICAL
        self.semantic_threshold = semantic_threshold
        self.overlap_threshold = overlap_threshold

    def _semantic_ok(self, claim: str, sources: list[str]) -> bool:
        vecs = self.embedder.encode([claim] + sources, "passage")
        return float(np.max(vecs[1:] @ vecs[0])) >= self.semantic_threshold

    def _lexical_ok(self, claim: str, cited: list[str]) -> bool:
        """Share of the claim's content syllables that appear in the cited chunks."""
        claim_tokens = [t for t in tokenize(claim) if "_" not in t]
        if not claim_tokens:
            return False
        cited_tokens: set[str] = set()
        for text in cited:
            cited_tokens |= set(tokenize(text))
        return sum(1 for t in claim_tokens if t in cited_tokens) / len(claim_tokens) >= self.overlap_threshold

    def validate_claim(self, claim: GroundedClaim, by_id: dict[str, str]) -> bool:
        if not all(s in by_id for s in claim.sources):
            logger.info("drop claim: unknown source id")
            return False
        cited = [by_id[s] for s in claim.sources]
        claim_numbers = extract_numbers(claim.text)
        if claim_numbers:
            source_numbers = set().union(*(extract_numbers(t) for t in cited))
            if not claim_numbers.issubset(source_numbers):
                logger.info("drop claim: number not in sources")
                return False
        sem_ok = lex_ok = False
        if self.mode in (GroundingMode.SEMANTIC, GroundingMode.HYBRID):
            try:
                sem_ok = self._semantic_ok(claim.text, cited)
            except Exception as exc:  # noqa: BLE001
                logger.warning("semantic grounding check failed: %s", type(exc).__name__)
            if self.mode == GroundingMode.SEMANTIC:
                return sem_ok
        if self.mode in (GroundingMode.LEXICAL, GroundingMode.HYBRID) and not sem_ok:
            lex_ok = self._lexical_ok(claim.text, cited)
        return sem_ok or lex_ok

    def validate(self, draft: GroundedDraft, chunks: list[RetrievedChunk]) -> ChatResponse:
        by_id = {rc.chunk.chunk_id: rc.chunk.text for rc in chunks}
        surviving = [c for c in draft.claims if self.validate_claim(c, by_id)]
        if not surviving:
            return ChatResponse(status=ResponseStatus.ABSTAINED, route=Route.DOCS, reason=ABSTAIN_MESSAGE, answer=ABSTAIN_MESSAGE)
        chunk_map = {rc.chunk.chunk_id: rc.chunk for rc in chunks}
        cited_ids: list[str] = []
        for claim in surviving:
            for s in claim.sources:
                if s not in cited_ids:
                    cited_ids.append(s)
        citations = [
            Citation(
                source_id=cid,
                doc_id=chunk_map[cid].doc_id,
                title=chunk_map[cid].title,
                section=chunk_map[cid].section,
                quote=chunk_map[cid].text[:300],
            )
            for cid in cited_ids
        ]
        return ChatResponse(
            status=ResponseStatus.GROUNDED,
            route=Route.DOCS,
            answer=" ".join(c.text for c in surviving),
            claims=surviving,
            citations=citations,
            verified=True,
        )

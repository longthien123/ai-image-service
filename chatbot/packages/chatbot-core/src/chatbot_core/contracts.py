"""Data contracts shared by every layer of the chatbot.

Ported from techx_ai_common.contracts and generalised from "product reviews"
to "document chunks" so the same shapes work for any knowledge base.
"""

from __future__ import annotations

from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class GuardrailAction(str, Enum):
    ALLOW = "ALLOW"
    SANITIZED = "SANITIZED"
    BLOCK = "BLOCK"


class GuardrailResult(ContractModel):
    action: GuardrailAction
    reason: Optional[str] = None
    sanitized_text: Optional[str] = None
    detectors: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check(self) -> "GuardrailResult":
        if self.action == GuardrailAction.BLOCK and not self.reason:
            raise ValueError("A blocked guardrail result must include a reason")
        if self.action == GuardrailAction.SANITIZED and self.sanitized_text is None:
            raise ValueError("A sanitized guardrail result must include sanitized_text")
        return self


class Route(str, Enum):
    DOCS = "docs"            # question about the project's own documents -> RAG
    LEGAL = "legal"          # general legal question -> model knowledge
    OUT_OF_SCOPE = "out_of_scope"


class ResponseStatus(str, Enum):
    GROUNDED = "GROUNDED"                    # every claim cites a project document
    GENERAL_KNOWLEDGE = "GENERAL_KNOWLEDGE"  # legal answer from model knowledge, not verified
    ABSTAINED = "ABSTAINED"                  # not enough evidence
    BLOCKED = "BLOCKED"                      # guardrail blocked input or output
    OUT_OF_SCOPE = "OUT_OF_SCOPE"
    RATE_LIMITED = "RATE_LIMITED"
    FALLBACK = "FALLBACK"                    # model / downstream failure


class Chunk(ContractModel):
    """One retrievable piece of a project document."""

    chunk_id: str = Field(min_length=1)
    doc_id: str = Field(min_length=1)
    title: str = ""
    section: str = ""
    text: str = Field(min_length=1)
    version: str = ""
    source_path: str = ""


class RetrievedChunk(ContractModel):
    chunk: Chunk
    score: float = 0.0
    dense_score: Optional[float] = None


class GroundedClaim(ContractModel):
    text: str = Field(min_length=1)
    sources: list[str] = Field(min_length=1)

    @model_validator(mode="after")
    def _check_sources(self) -> "GroundedClaim":
        if any(not s.strip() for s in self.sources):
            raise ValueError("Claim source ids cannot be blank")
        if len(self.sources) != len(set(self.sources)):
            raise ValueError("Claim source ids must be unique")
        return self


class GroundedDraft(ContractModel):
    answer: str = ""
    claims: list[GroundedClaim] = Field(default_factory=list)


class LegalReference(ContractModel):
    document: str = Field(min_length=1)
    article: str = ""


class LegalDraft(ContractModel):
    answer: str = ""
    references: list[LegalReference] = Field(default_factory=list)
    confidence: str = "low"
    needs_lawyer: bool = False


class Citation(ContractModel):
    source_id: str
    doc_id: str = ""
    title: str = ""
    section: str = ""
    quote: str = ""


class TokenUsage(ContractModel):
    """Tokens reported by the LLM provider, summed over every model call made for one question."""

    input_tokens: int = 0
    output_tokens: int = 0


class ChatResponse(ContractModel):
    status: ResponseStatus
    route: Optional[Route] = None
    answer: str = ""
    claims: list[GroundedClaim] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    legal_references: list[LegalReference] = Field(default_factory=list)
    verified: bool = False
    disclaimer: str = ""
    reason: Optional[str] = None
    cache: Optional[str] = None  # exact | semantic | None
    latency_ms: Optional[int] = None
    usage: Optional[TokenUsage] = None  # None when no model call reported usage (cache hit, blocked, ...)


__all__ = [
    "ChatResponse",
    "Chunk",
    "Citation",
    "GroundedClaim",
    "GroundedDraft",
    "GuardrailAction",
    "GuardrailResult",
    "LegalDraft",
    "LegalReference",
    "ResponseStatus",
    "RetrievedChunk",
    "Route",
]

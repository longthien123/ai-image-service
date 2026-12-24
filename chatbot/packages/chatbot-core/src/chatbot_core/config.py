"""Project configuration (project.yaml) with ${ENV} / ${ENV:-default} substitution.

Everything a new project needs to change lives here: names, documents folder,
LLM endpoint, thresholds, limits. Secrets stay in environment variables.
"""

from __future__ import annotations

import os
import re
from importlib import resources
from pathlib import Path
from typing import Any, Literal, Optional

import yaml
from pydantic import BaseModel, ConfigDict, Field

_ENV_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")


def _expand(value: Any) -> Any:
    if isinstance(value, str):
        return _ENV_RE.sub(lambda m: os.environ.get(m.group(1), m.group(2) or ""), value)
    if isinstance(value, dict):
        return {k: _expand(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_expand(v) for v in value]
    return value


class _Cfg(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProjectCfg(_Cfg):
    id: str = "default"
    assistant_name: str = "Trợ lý ảo"
    organization: str = "Công ty"
    doc_topics: str = "hướng dẫn sử dụng, điều khoản sử dụng, chính sách, trách nhiệm pháp lý"
    doc_keywords: list[str] = Field(default_factory=list)
    legal_disclaimer: str = (
        "Thông tin pháp luật chỉ mang tính tham khảo, chưa được đối chiếu với văn bản gốc và "
        "không thay thế tư vấn của luật sư."
    )
    docs_disclaimer: str = ""
    out_of_scope_message: str = (
        "Xin lỗi, mình chỉ hỗ trợ câu hỏi về dịch vụ, điều khoản sử dụng và thông tin pháp luật chung."
    )
    fallback_message: str = "Hệ thống đang bận, vui lòng thử lại sau ít phút."


class LLMCfg(_Cfg):
    provider: str = "viettel"
    base_url: str = ""
    model: str = ""
    api_key: str = ""
    timeout_seconds: float = 30.0
    max_retries: int = 2
    max_tokens: int = 1024
    temperature: float = 0.0
    json_mode: bool = True
    auth_header: str = "Authorization"
    auth_prefix: str = "Bearer "
    extra_headers: dict[str, str] = Field(default_factory=dict)
    extra_body: dict[str, Any] = Field(default_factory=dict)
    pricing: Optional[dict[str, Any]] = None  # {input_per_million, output_per_million, currency}


class EmbeddingCfg(_Cfg):
    provider: Literal["e5-onnx", "api", "hashing"] = "e5-onnx"
    model_dir: str = "/models/multilingual-e5-small"
    onnx_file: Optional[str] = None
    dim: int = 384
    base_url: str = ""
    model: str = ""
    api_key: str = ""
    query_prefix: str = ""
    passage_prefix: str = ""


class GuardrailsCfg(_Cfg):
    injection_model_dir: Optional[str] = "/models/deberta-v3-base-prompt-injection-v2"
    injection_threshold: float = 0.5
    injection_model_languages: Literal["en", "all"] = "en"  # deberta is English-only
    require_model: bool = False
    max_input_chars: int = 2000


class RetrievalCfg(_Cfg):
    top_k: int = 5
    dense_candidates: int = 30
    chunk_max_chars: int = 1200
    chunk_overlap: int = 150


class GroundingCfg(_Cfg):
    mode: Literal["semantic", "lexical", "hybrid"] = "hybrid"
    semantic_threshold: float = 0.88
    overlap_threshold: float = 0.6


class RouterCfg(_Cfg):
    use_llm: bool = True
    docs_threshold: float = 0.88   # e5 cosine; calibrated on the sample docs
    docs_floor: float = 0.85


class StoreCfg(_Cfg):
    backend: Literal["memory", "pgvector"] = "memory"
    dsn: str = ""
    table: str = "chatbot_chunks"


class CacheCfg(_Cfg):
    backend: Literal["none", "memory", "valkey"] = "memory"
    url: str = "redis://localhost:6379/0"
    index_name: str = "chatbot_answer_idx"
    key_prefix: str = "chatbot:answer:"
    ttl_docs_seconds: int = 3600
    ttl_legal_seconds: int = 600
    max_distance: float = 0.08
    user_scoped: bool = False
    hmac_secret: str = "change-me"


class RateLimitCfg(_Cfg):
    backend: Literal["memory", "valkey", "none"] = "memory"
    per_minute: int = 10
    cooldown_seconds: float = 2.0
    fail_open: bool = True


class DocumentsCfg(_Cfg):
    dir: str = "./docs"
    auto_ingest: bool = True


class PromptsCfg(_Cfg):
    docs_system: Optional[str] = None
    legal_system: Optional[str] = None
    router_system: Optional[str] = None


class AppConfig(_Cfg):
    project: ProjectCfg = Field(default_factory=ProjectCfg)
    llm: LLMCfg = Field(default_factory=LLMCfg)
    embedding: EmbeddingCfg = Field(default_factory=EmbeddingCfg)
    guardrails: GuardrailsCfg = Field(default_factory=GuardrailsCfg)
    retrieval: RetrievalCfg = Field(default_factory=RetrievalCfg)
    grounding: GroundingCfg = Field(default_factory=GroundingCfg)
    router: RouterCfg = Field(default_factory=RouterCfg)
    store: StoreCfg = Field(default_factory=StoreCfg)
    cache: CacheCfg = Field(default_factory=CacheCfg)
    ratelimit: RateLimitCfg = Field(default_factory=RateLimitCfg)
    documents: DocumentsCfg = Field(default_factory=DocumentsCfg)
    prompts: PromptsCfg = Field(default_factory=PromptsCfg)
    base_dir: str = "."

    def resolve(self, path: str) -> Path:
        p = Path(path)
        return p if p.is_absolute() else Path(self.base_dir) / p

    def prompt(self, name: Literal["docs_system", "legal_system", "router_system"]) -> str:
        custom = getattr(self.prompts, name)
        if custom:
            text = self.resolve(custom).read_text(encoding="utf-8")
        else:
            text = resources.files("chatbot_core.prompts").joinpath(f"{name}.md").read_text(encoding="utf-8")
        for key, value in (
            ("{assistant_name}", self.project.assistant_name),
            ("{organization}", self.project.organization),
            ("{doc_topics}", self.project.doc_topics),
        ):
            text = text.replace(key, value)
        return text


def load_config(path: str | Path) -> AppConfig:
    p = Path(path)
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    data = _expand(data)
    data.setdefault("base_dir", str(p.parent.resolve()))
    return AppConfig.model_validate(data)

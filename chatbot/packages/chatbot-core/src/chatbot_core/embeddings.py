"""Embedding providers.

Default: intfloat/multilingual-e5-small through ONNX Runtime (384 dims, good
Vietnamese coverage, CPU friendly). E5 needs the "query: " / "passage: "
prefixes - they are added here so callers never forget them.
"""

from __future__ import annotations

import hashlib
import logging
from typing import Literal, Protocol

import httpx
import numpy as np

from .text import tokenize

logger = logging.getLogger("chatbot_core.embeddings")

Kind = Literal["query", "passage"]


class Embedder(Protocol):
    name: str
    dim: int

    def encode(self, texts: list[str], kind: Kind) -> np.ndarray:
        """L2-normalised float32 matrix of shape (len(texts), dim)."""


def _l2(matrix: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return (matrix / norms).astype(np.float32)


class E5OnnxEmbedder:
    def __init__(self, model_dir: str, onnx_file: str | None = None, batch_size: int = 16, max_length: int = 512):
        from .onnx_model import OnnxModel

        self.model = OnnxModel(model_dir, onnx_file=onnx_file, max_length=max_length)
        self.dim = int(self.model.config.get("hidden_size", 384))
        self.name = f"e5-onnx:{self.model.dir.parent.name or self.model.dir.name}"
        self.batch_size = batch_size

    def encode(self, texts: list[str], kind: Kind) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        prefix = "query: " if kind == "query" else "passage: "
        rows = []
        for i in range(0, len(texts), self.batch_size):
            batch = [prefix + t for t in texts[i : i + self.batch_size]]
            hidden, mask = self.model.run(batch)
            m = mask[..., None].astype(np.float32)
            pooled = (hidden * m).sum(axis=1) / np.clip(m.sum(axis=1), 1e-9, None)
            rows.append(pooled)
        return _l2(np.vstack(rows))


class OpenAICompatibleEmbedder:
    """For providers that expose POST {base_url}/embeddings (e.g. a Viettel embedding API)."""

    def __init__(self, base_url: str, model: str, api_key: str, dim: int, timeout: float = 15.0,
                 query_prefix: str = "", passage_prefix: str = "", headers: dict[str, str] | None = None):
        self.base_url = base_url.rstrip("/")
        self.model_name = model
        self.name = f"api:{model}"
        self.dim = dim
        self.query_prefix = query_prefix
        self.passage_prefix = passage_prefix
        self._client = httpx.Client(
            timeout=timeout, headers={"Authorization": f"Bearer {api_key}", **(headers or {})}
        )

    def encode(self, texts: list[str], kind: Kind) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        prefix = self.query_prefix if kind == "query" else self.passage_prefix
        resp = self._client.post(
            f"{self.base_url}/embeddings", json={"model": self.model_name, "input": [prefix + t for t in texts]}
        )
        resp.raise_for_status()
        data = sorted(resp.json()["data"], key=lambda d: d["index"])
        matrix = np.asarray([d["embedding"] for d in data], dtype=np.float32)
        if matrix.shape[1] != self.dim:
            raise ValueError(f"Embedding dim {matrix.shape[1]} != configured {self.dim}")
        return _l2(matrix)


class HashingEmbedder:
    """Deterministic bag-of-tokens embedder for tests and offline dev. Not semantic."""

    def __init__(self, dim: int = 384):
        self.dim = dim
        self.name = f"hashing:{dim}"

    def encode(self, texts: list[str], kind: Kind) -> np.ndarray:
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for row, text in enumerate(texts):
            for token in tokenize(text):
                h = int.from_bytes(hashlib.blake2b(token.encode(), digest_size=8).digest(), "little")
                out[row, h % self.dim] += 1.0 if (h >> 63) == 0 else -1.0
        return _l2(out)

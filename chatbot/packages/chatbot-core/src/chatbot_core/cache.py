"""Hybrid semantic answer cache: exact key, then filtered vector KNN.

Ported from techx_ai_common.semantic_cache. Changes:
- scope is generic (namespace/route/source_hash/...) instead of product_id;
- user scope is optional: answers built only from shared documents or general
  legal knowledge can be shared across users (`user_scoped=False`), which
  raises the hit rate; inputs that contained PII are never cached;
- the query embedding is passed in (computed once per request);
- the Valkey index is created by the app, so no bootstrap container is needed.
Fail-open everywhere: a cache problem never breaks a request.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import threading
import time
from dataclasses import asdict, dataclass
from typing import Any, Protocol

import numpy as np

from .text import normalize

logger = logging.getLogger("chatbot_core.cache")

_TAG_ESCAPE_RE = re.compile(r"([,.<>{}\[\]\"':;!@#$%^&*()\-+=~|/\\ ])")
SCOPE_FIELDS = ("namespace", "route", "user_scope", "source_hash", "prompt_scope", "model_scope", "embedding_scope")


def _escape_tag(value: str) -> str:
    return _TAG_ESCAPE_RE.sub(r"\\\1", value)


@dataclass(frozen=True)
class CacheScope:
    namespace: str
    route: str
    source_hash: str
    prompt_scope: str
    model_scope: str
    embedding_scope: str
    user_scope: str = "shared"

    def key(self, question: str, prefix: str) -> str:
        payload = {**asdict(self), "question_hash": hashlib.sha256(normalize(question).encode()).hexdigest()}
        return prefix + hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def user_scope_for(user_id: str | None, secret: str, user_scoped: bool) -> str | None:
    """'shared' when answers are not personalised; HMAC(user) when they are; None -> bypass."""
    if not user_scoped:
        return "shared"
    if not user_id or user_id.strip().lower() in ("anonymous", "none", "null"):
        return None
    return hmac.new(secret.encode(), user_id.encode(), hashlib.sha256).hexdigest()


class AnswerCache(Protocol):
    def lookup(self, scope: CacheScope, question: str, vector: np.ndarray) -> dict[str, Any] | None: ...
    def store(self, scope: CacheScope, question: str, vector: np.ndarray, payload: dict, ttl_seconds: int) -> bool: ...
    def ping(self) -> bool: ...


class NullCache:
    def lookup(self, scope, question, vector):
        return None

    def store(self, scope, question, vector, payload, ttl_seconds):
        return False

    def ping(self) -> bool:
        return True


class InMemoryCache:
    def __init__(self, max_distance: float = 0.12, max_entries: int = 5000):
        self.max_distance = max_distance
        self.max_entries = max_entries
        self._lock = threading.Lock()
        self._items: dict[str, tuple[CacheScope, np.ndarray, dict, float]] = {}

    def lookup(self, scope, question, vector):
        now = time.time()
        key = scope.key(question, "mem:")
        with self._lock:
            item = self._items.get(key)
            if item and item[3] > now:
                return {"answer_data": item[2], "cache_match": "exact", "cache_distance": 0.0}
            best, best_dist = None, 2.0
            for s, vec, payload, exp in self._items.values():
                if s != scope or exp <= now:
                    continue
                dist = 1.0 - float(np.dot(vec, vector))
                if dist < best_dist:
                    best, best_dist = payload, dist
            if best is not None and best_dist <= self.max_distance:
                return {"answer_data": best, "cache_match": "semantic", "cache_distance": best_dist}
        return None

    def store(self, scope, question, vector, payload, ttl_seconds):
        with self._lock:
            if len(self._items) >= self.max_entries:
                self._items.pop(next(iter(self._items)))
            self._items[scope.key(question, "mem:")] = (scope, np.asarray(vector, dtype=np.float32), payload, time.time() + ttl_seconds)
        return True

    def ping(self) -> bool:
        return True


class ValkeySemanticCache:
    def __init__(self, client, *, index_name: str, key_prefix: str, dim: int, max_distance: float = 0.12):
        self.client = client
        self.index_name = index_name
        self.key_prefix = key_prefix
        self.dim = dim
        self.max_distance = max_distance

    def ensure_index(self) -> bool:
        try:
            existing = {x.decode() if isinstance(x, bytes) else str(x) for x in self.client.execute_command("FT._LIST")}
            if self.index_name in existing:
                return True
            schema: list[Any] = []
            for field in ("kind", *SCOPE_FIELDS):
                schema += [field, "TAG"]
            schema += ["embedding", "VECTOR", "HNSW", "6", "TYPE", "FLOAT32", "DIM", str(self.dim), "DISTANCE_METRIC", "COSINE"]
            self.client.execute_command("FT.CREATE", self.index_name, "ON", "HASH", "PREFIX", "1", self.key_prefix, "SCHEMA", *schema)
            logger.info("Created Valkey vector index %s (dim=%d)", self.index_name, self.dim)
            return True
        except Exception as exc:  # noqa: BLE001
            logger.warning("Valkey index setup failed (cache disabled until it works): %s", type(exc).__name__)
            return False

    def lookup(self, scope, question, vector):
        try:
            key = scope.key(question, self.key_prefix)
            record = self.client.hgetall(key)
            if record and record.get(b"source_hash", b"").decode() == scope.source_hash:
                return {"answer_data": json.loads(record[b"answer_json"]), "cache_match": "exact", "cache_distance": 0.0}
            filters = " ".join(f"@{f}:{{{_escape_tag(str(getattr(scope, f)))}}}" for f in SCOPE_FIELDS)
            query = f"({filters})=>[KNN 1 @embedding $vec AS dist]"
            raw = self.client.execute_command(
                "FT.SEARCH", self.index_name, query, "PARAMS", "2", "vec",
                np.asarray(vector, dtype=np.float32).tobytes(), "LIMIT", "0", "1", "DIALECT", "2",
            )
            if not raw or raw[0] == 0:
                return None
            fields = raw[2]
            data = {fields[i]: fields[i + 1] for i in range(0, len(fields), 2)}
            distance = float(data.get(b"dist", b"1.0"))
            if distance > self.max_distance or b"answer_json" not in data:
                return None
            return {"answer_data": json.loads(data[b"answer_json"]), "cache_match": "semantic", "cache_distance": distance}
        except Exception as exc:  # noqa: BLE001
            logger.debug("cache lookup failed (fail-open): %s", type(exc).__name__)
            return None

    def store(self, scope, question, vector, payload, ttl_seconds):
        try:
            key = scope.key(question, self.key_prefix)
            record = {
                "kind": "answer",
                **{f: str(getattr(scope, f)) for f in SCOPE_FIELDS},
                "answer_json": json.dumps(payload, ensure_ascii=False, default=str),
                "embedding": np.asarray(vector, dtype=np.float32).tobytes(),
                "created_at": str(int(time.time())),
            }
            pipe = self.client.pipeline()
            pipe.hset(key, mapping=record)
            pipe.expire(key, ttl_seconds)
            pipe.execute()
            return True
        except Exception as exc:  # noqa: BLE001
            logger.debug("cache store failed (fail-open): %s", type(exc).__name__)
            return False

    def ping(self) -> bool:
        try:
            return bool(self.client.ping())
        except Exception:  # noqa: BLE001
            return False

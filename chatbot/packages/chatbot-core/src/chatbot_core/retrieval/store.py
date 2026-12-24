"""Vector stores for document chunks: in-memory (dev/tests) and Postgres + pgvector."""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from typing import Protocol

import numpy as np

from ..contracts import Chunk
from ..text import normalize

logger = logging.getLogger("chatbot_core.store")


def corpus_hash(chunks: list[Chunk]) -> str:
    """Changes whenever any chunk text/version changes -> invalidates the answer cache."""
    rows = sorted(f"{c.chunk_id}|{c.version}|{normalize(c.text)}" for c in chunks)
    return hashlib.sha256("\n".join(rows).encode("utf-8")).hexdigest()


class VectorStore(Protocol):
    def replace_all(self, chunks: list[Chunk], embeddings: np.ndarray) -> None: ...
    def all_chunks(self) -> list[Chunk]: ...
    def search(self, query: np.ndarray, k: int) -> list[tuple[Chunk, float]]: ...
    def corpus_hash(self) -> str: ...
    def ping(self) -> bool: ...


class InMemoryStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._chunks: list[Chunk] = []
        self._matrix = np.zeros((0, 1), dtype=np.float32)
        self._hash = corpus_hash([])

    def replace_all(self, chunks: list[Chunk], embeddings: np.ndarray) -> None:
        with self._lock:
            self._chunks = list(chunks)
            self._matrix = np.asarray(embeddings, dtype=np.float32)
            self._hash = corpus_hash(self._chunks)

    def all_chunks(self) -> list[Chunk]:
        return list(self._chunks)

    def search(self, query: np.ndarray, k: int) -> list[tuple[Chunk, float]]:
        with self._lock:
            if not self._chunks:
                return []
            scores = self._matrix @ np.asarray(query, dtype=np.float32)
            order = np.argsort(-scores)[:k]
            return [(self._chunks[i], float(scores[i])) for i in order]

    def corpus_hash(self) -> str:
        return self._hash

    def ping(self) -> bool:
        return True


class PgVectorStore:
    """Postgres + pgvector. Table is created on first use; one table per project."""

    def __init__(self, dsn: str, table: str, dim: int):
        if not table.replace("_", "").isalnum():
            raise ValueError("table name must be alphanumeric/underscore")
        self.dsn = dsn
        self.table = table
        self.dim = dim
        self._hash_cache: str | None = None
        self._chunks_cache: list[Chunk] | None = None
        self._ensure_schema()

    def _connect(self):
        import psycopg
        from pgvector.psycopg import register_vector

        conn = psycopg.connect(self.dsn, autocommit=True)
        register_vector(conn)
        return conn

    def _ensure_schema(self) -> None:
        import psycopg

        with psycopg.connect(self.dsn, autocommit=True) as conn:
            conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        with self._connect() as conn:
            conn.execute(
                f"""CREATE TABLE IF NOT EXISTS {self.table} (
                    chunk_id TEXT PRIMARY KEY,
                    doc_id TEXT NOT NULL,
                    payload JSONB NOT NULL,
                    embedding vector({self.dim}) NOT NULL
                )"""
            )
            conn.execute(
                f"CREATE TABLE IF NOT EXISTS {self.table}_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
            )

    def replace_all(self, chunks: list[Chunk], embeddings: np.ndarray) -> None:
        with self._connect() as conn, conn.transaction():
            conn.execute(f"DELETE FROM {self.table}")
            with conn.cursor() as cur:
                cur.executemany(
                    f"INSERT INTO {self.table} (chunk_id, doc_id, payload, embedding) VALUES (%s, %s, %s, %s)",
                    [
                        (c.chunk_id, c.doc_id, json.dumps(c.model_dump(), ensure_ascii=False), np.asarray(e, dtype=np.float32))
                        for c, e in zip(chunks, embeddings)
                    ],
                )
            h = corpus_hash(chunks)
            conn.execute(
                f"INSERT INTO {self.table}_meta (key, value) VALUES ('corpus_hash', %s) "
                "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
                (h,),
            )
        self._hash_cache = h
        self._chunks_cache = list(chunks)

    def all_chunks(self) -> list[Chunk]:
        current = self.corpus_hash()
        if self._chunks_cache is None or self._hash_cache != current:
            with self._connect() as conn:
                rows = conn.execute(f"SELECT payload FROM {self.table} ORDER BY chunk_id").fetchall()
            self._chunks_cache = [Chunk.model_validate(r[0]) for r in rows]
            self._hash_cache = current
        return list(self._chunks_cache)

    def search(self, query: np.ndarray, k: int) -> list[tuple[Chunk, float]]:
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT payload, 1 - (embedding <=> %s) AS score FROM {self.table} ORDER BY embedding <=> %s LIMIT %s",
                (np.asarray(query, dtype=np.float32), np.asarray(query, dtype=np.float32), k),
            ).fetchall()
        return [(Chunk.model_validate(r[0]), float(r[1])) for r in rows]

    def corpus_hash(self) -> str:
        with self._connect() as conn:
            row = conn.execute(f"SELECT value FROM {self.table}_meta WHERE key = 'corpus_hash'").fetchone()
        return row[0] if row else corpus_hash([])

    def ping(self) -> bool:
        try:
            with self._connect() as conn:
                conn.execute("SELECT 1")
            return True
        except Exception:  # noqa: BLE001
            return False

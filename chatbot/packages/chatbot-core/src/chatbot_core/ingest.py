"""Load project documents, split them into chunks and index them.

Supported: .md .txt .html (built in), .pdf .docx (extra `docs`).
Optional front matter at the top of .md/.txt files:

    ---
    title: Điều khoản sử dụng
    version: 2026-01-01
    ---

Chunks follow the document structure: Markdown headings and Vietnamese legal
headings ("Chương", "Mục", "Điều"). Long sections are split by paragraph with
a small overlap. Chunk ids are stable: "<doc_id>#<n>".
"""

from __future__ import annotations

import hashlib
import html
import logging
import os
import re
import unicodedata
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path

import numpy as np

from .contracts import Chunk
from .embeddings import Embedder
from .guardrails import InjectionDetector, sanitize_document_text
from .retrieval.store import VectorStore
from .text import nfc, strip_accents

logger = logging.getLogger("chatbot_core.ingest")

SUPPORTED = {".md", ".markdown", ".txt", ".html", ".htm", ".pdf", ".docx"}
_HEADING_RE = re.compile(
    r"^(?:#{1,6}\s+.+|(?:Chương|CHƯƠNG|Mục|MỤC|Điều|ĐIỀU|Phần|PHẦN)\s+[\dIVXLC]+[.:]?.*)$"
)


@dataclass
class Document:
    doc_id: str
    title: str
    text: str
    version: str = ""
    source_path: str = ""
    meta: dict = field(default_factory=dict)


class _HTMLText(HTMLParser):
    BLOCK = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section", "article"}

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1
        if tag in self.BLOCK:
            self.parts.append("\n")
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self.parts.append("#" * int(tag[1]) + " ")

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._skip:
            self._skip -= 1
        if tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def slugify(value: str) -> str:
    value = strip_accents(unicodedata.normalize("NFC", value)).lower()
    return re.sub(r"[^a-z0-9]+", "-", value).strip("-") or "doc"


def _front_matter(text: str) -> tuple[dict, str]:
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            meta = {}
            for line in text[3:end].strip().splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    meta[k.strip().lower()] = v.strip().strip('"')
            return meta, text[end + 4 :].lstrip("\n")
    return {}, text


def load_document(path: Path) -> Document:
    suffix = path.suffix.lower()
    if suffix in (".md", ".markdown", ".txt"):
        raw = path.read_text(encoding="utf-8")
    elif suffix in (".html", ".htm"):
        parser = _HTMLText()
        parser.feed(path.read_text(encoding="utf-8"))
        raw = html.unescape("".join(parser.parts))
    elif suffix == ".pdf":
        from pypdf import PdfReader

        raw = "\n\n".join(page.extract_text() or "" for page in PdfReader(str(path)).pages)
    elif suffix == ".docx":
        import docx

        d = docx.Document(str(path))
        lines = []
        for p in d.paragraphs:
            style = (p.style.name or "").lower() if p.style is not None else ""
            if style.startswith("heading") and p.text.strip():
                level = re.sub(r"\D", "", style) or "2"
                lines.append("#" * min(6, int(level)) + " " + p.text.strip())
            else:
                lines.append(p.text)
        raw = "\n".join(lines)
    else:
        raise ValueError(f"Unsupported file type: {path}")
    meta, body = _front_matter(nfc(raw))
    title = meta.get("title") or next(
        (ln.lstrip("# ").strip() for ln in body.splitlines() if ln.startswith("#")), path.stem
    )
    return Document(
        doc_id=meta.get("id") or slugify(path.stem),
        title=title,
        text=body,
        version=meta.get("version", ""),
        source_path=path.name,
        meta=meta,
    )


def _split_long(text: str, max_chars: int, overlap: int) -> list[str]:
    if len(text) <= max_chars:
        return [text]
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    pieces: list[str] = []
    current = ""
    for p in paragraphs:
        while len(p) > max_chars:  # very long paragraph: split on sentences
            cut = p.rfind(". ", 0, max_chars)
            cut = cut + 1 if cut > max_chars // 2 else max_chars
            pieces.append((current + "\n\n" + p[:cut]).strip() if current else p[:cut].strip())
            current = ""
            p = p[cut:].strip()
        if current and len(current) + len(p) + 2 > max_chars:
            pieces.append(current)
            current = current[-overlap:] if overlap else ""
            current = (current + "\n\n" + p).strip() if current else p
        else:
            current = (current + "\n\n" + p).strip() if current else p
    if current:
        pieces.append(current)
    return pieces


def chunk_document(doc: Document, max_chars: int = 1200, overlap: int = 150) -> list[Chunk]:
    sections: list[tuple[str, list[str]]] = [("", [])]
    for line in doc.text.splitlines():
        stripped = line.strip()
        if stripped and _HEADING_RE.match(stripped):
            heading = stripped.lstrip("#").strip()
            if heading == doc.title and not any(s[1] for s in sections):
                continue
            sections.append((heading, []))
        else:
            sections[-1][1].append(line)
    chunks: list[Chunk] = []
    for heading, lines in sections:
        body = "\n".join(lines).strip()
        if not body:
            continue
        for piece in _split_long(body, max_chars, overlap):
            chunks.append(
                Chunk(
                    chunk_id=f"{doc.doc_id}#{len(chunks) + 1}",
                    doc_id=doc.doc_id,
                    title=doc.title,
                    section=heading,
                    text=piece,
                    version=doc.version,
                    source_path=doc.source_path,
                )
            )
    return chunks


@dataclass
class IngestReport:
    documents: int = 0
    chunks: int = 0
    dropped_chunks: int = 0
    redacted_chunks: int = 0
    corpus_hash: str = ""
    files: list[str] = field(default_factory=list)


def encode_passages_cached(embedder: Embedder, texts: list[str]) -> np.ndarray:
    """Embed passages, reusing vectors from CHATBOT_EMBED_CACHE (.npz) when set.

    The cache is keyed by sha256 of the exact passage text, so a changed chunk is re-embedded.
    It is written only when CHATBOT_EMBED_CACHE_WRITE=1 (e.g. at image build time); at run time
    the file is read-only, which suits AWS Lambda, where init must finish within 10 seconds.
    """
    cache_path = os.environ.get("CHATBOT_EMBED_CACHE", "").strip()
    if not cache_path or not texts:
        return embedder.encode(texts, "passage")
    keys = [hashlib.sha256(t.encode("utf-8")).hexdigest() for t in texts]
    cached: dict[str, np.ndarray] = {}
    path = Path(cache_path)
    if path.is_file():
        try:
            with np.load(path, allow_pickle=False) as data:
                cached = dict(zip(data["keys"].tolist(), data["vectors"]))
        except Exception as exc:  # noqa: BLE001
            logger.warning("embedding cache unreadable (%s), re-embedding", type(exc).__name__)
    missing = [i for i, k in enumerate(keys) if k not in cached]
    if missing:
        fresh = embedder.encode([texts[i] for i in missing], "passage")
        for i, vec in zip(missing, fresh):
            cached[keys[i]] = np.asarray(vec, dtype=np.float32)
        if os.environ.get("CHATBOT_EMBED_CACHE_WRITE", "").lower() in ("1", "true", "yes"):
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("wb") as fh:
                np.savez(fh, keys=np.array(keys), vectors=np.stack([cached[k] for k in keys]))
    logger.info("embedding cache: %d reused, %d embedded", len(texts) - len(missing), len(missing))
    return np.stack([cached[k] for k in keys]).astype(np.float32)


def ingest_directory(directory: str | Path, store: VectorStore, embedder: Embedder, detector: InjectionDetector,
                     max_chars: int = 1200, overlap: int = 150) -> IngestReport:
    root = Path(directory)
    report = IngestReport()
    all_chunks: list[Chunk] = []
    for path in sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in SUPPORTED):
        try:
            doc = load_document(path)
        except Exception as exc:  # noqa: BLE001
            logger.warning("skip %s: %s", path.name, exc)
            continue
        report.documents += 1
        report.files.append(path.name)
        for chunk in chunk_document(doc, max_chars, overlap):
            clean, flags = sanitize_document_text(chunk.text, detector)
            if clean is None:
                report.dropped_chunks += 1
                logger.warning("dropped chunk %s (possible injection in document)", chunk.chunk_id)
                continue
            if flags:
                report.redacted_chunks += 1
            all_chunks.append(chunk.model_copy(update={"text": clean}))
    ids = [c.chunk_id for c in all_chunks]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate chunk ids: two files resolve to the same doc_id")
    embeddings = encode_passages_cached(embedder, [f"{c.title}. {c.section}. {c.text}" for c in all_chunks])
    store.replace_all(all_chunks, embeddings)
    report.chunks = len(all_chunks)
    report.corpus_hash = store.corpus_hash()
    logger.info("ingested docs=%d chunks=%d dropped=%d", report.documents, report.chunks, report.dropped_chunks)
    return report

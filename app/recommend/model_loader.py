"""Chọn nguồn mô hình (thư mục local hoặc Hugging Face) và nạp SentenceTransformer."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Optional, Tuple

logger = logging.getLogger("ai-recommend-service")

MAX_SEQ_LENGTH = 512


def resolve_model_source(model_name: str, model_path: Optional[str]) -> str:
    """Trả về thư mục local nếu hợp lệ (chạy offline), ngược lại trả về tên mô hình trên Hugging Face."""
    if model_path and model_path.strip():
        candidate = Path(model_path.strip())
        if candidate.is_dir() and ((candidate / "modules.json").is_file() or (candidate / "config.json").is_file()):
            return str(candidate)
        logger.info("Không thấy mô hình hợp lệ tại %s, chuyển sang tải từ Hugging Face", candidate)
    return model_name


def load_model(model_name: str, model_path: Optional[str] = None) -> Tuple[Any, str, int]:
    """Nạp SentenceTransformer trên CPU. Cache Hugging Face nằm ở biến môi trường HF_HOME.

    Trả về (model, nguồn đã dùng, số chiều vector).
    """
    # Import trễ để test (dùng mô hình giả) không cần cài torch / sentence-transformers.
    from sentence_transformers import SentenceTransformer

    source = resolve_model_source(model_name, model_path)
    model = SentenceTransformer(source, device="cpu")
    model.max_seq_length = MAX_SEQ_LENGTH
    dimension = int(model.get_sentence_embedding_dimension())
    logger.info("Embedding model ready: model=%s source=%s dimension=%d", model_name, source, dimension)
    return model, source, dimension

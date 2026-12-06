"""Hàm thuần: ghép văn bản sản phẩm và chuyển thành vector đã chuẩn hóa."""

from __future__ import annotations

from typing import Any, List, Optional

import numpy as np

# Mô hình E5 yêu cầu tiền tố; dùng "query: " cho mọi văn bản vì ta so sánh sản phẩm với sản phẩm (đối xứng).
QUERY_PREFIX = "query: "


def build_product_text(
    name: Optional[str],
    brand: Optional[str],
    description: Optional[str],
    max_chars: int,
) -> str:
    """Ghép "tên. thương_hiệu. mô_tả[:max_chars]", bỏ qua phần rỗng."""
    parts: List[str] = []
    for value in (name, brand):
        if value and value.strip():
            parts.append(value.strip())
    desc = (description or "").strip()
    if desc and max_chars > 0:
        parts.append(desc[:max_chars])
    return ". ".join(parts)


def encode_texts(model: Any, texts: List[str]) -> np.ndarray:
    """Thêm tiền tố "query: ", encode và chuẩn hóa L2. Trả về mảng float32 (n, số_chiều)."""
    if not texts:
        dim = int(model.get_sentence_embedding_dimension())
        return np.zeros((0, dim), dtype=np.float32)
    prefixed = [QUERY_PREFIX + t for t in texts]
    vectors = model.encode(
        prefixed,
        normalize_embeddings=True,
        convert_to_numpy=True,
        batch_size=32,
        show_progress_bar=False,
    )
    vectors = np.asarray(vectors, dtype=np.float32)
    if vectors.ndim == 1:
        vectors = vectors.reshape(1, -1)
    # Chuẩn hóa lại cho chắc (an toàn với sai số), tránh chia cho 0.
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return (vectors / norms).astype(np.float32)

"""Test dùng mô hình giả: không cần torch hay tải mô hình thật."""

from __future__ import annotations

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.recommend import main
from app.recommend.embedder import QUERY_PREFIX, build_product_text, encode_texts

DIM = 384


class FakeModel:
    """Giả lập SentenceTransformer: vector xác định theo nội dung văn bản, ghi lại đầu vào."""

    def __init__(self) -> None:
        self.calls = []

    def get_sentence_embedding_dimension(self) -> int:
        return DIM

    def encode(self, texts, normalize_embeddings=False, convert_to_numpy=True, **_kwargs):
        self.calls.append(list(texts))
        out = np.zeros((len(texts), DIM), dtype=np.float32)
        for row, text in enumerate(texts):
            for col, ch in enumerate(text.encode("utf-8")[:DIM]):
                out[row, col] = (ch % 7) + 1.0
        if normalize_embeddings:
            out = out / np.linalg.norm(out, axis=1, keepdims=True)
        return out


# ------------------------------------------------------------------ build_product_text


def test_build_product_text_skips_empty_parts():
    assert build_product_text("Đồng hồ Omega", "  ", "Máy cơ", 100) == "Đồng hồ Omega. Máy cơ"
    assert build_product_text(None, "Omega", None, 100) == "Omega"
    assert build_product_text("", None, "   ", 100) == ""


def test_build_product_text_truncates_description_only():
    text = build_product_text("Tên", "Hãng", "abcdefghij", 4)
    assert text == "Tên. Hãng. abcd"


# ------------------------------------------------------------------ encode_texts


def test_encode_texts_adds_prefix_and_normalizes():
    model = FakeModel()
    vectors = encode_texts(model, ["Rolex Submariner", "Bình gốm Chu Đậu"])

    assert model.calls == [[QUERY_PREFIX + "Rolex Submariner", QUERY_PREFIX + "Bình gốm Chu Đậu"]]
    assert vectors.shape == (2, DIM)
    assert vectors.dtype == np.float32
    assert np.allclose(np.linalg.norm(vectors, axis=1), 1.0, atol=1e-5)


def test_encode_texts_empty_returns_zero_rows():
    assert encode_texts(FakeModel(), []).shape == (0, DIM)


# ------------------------------------------------------------------ API


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setitem(main.state, "model", None)
    monkeypatch.setitem(main.state, "dimension", None)
    monkeypatch.setitem(main.state, "max_batch", 3)
    monkeypatch.setitem(main.state, "max_text_chars", 1500)
    # Không dùng "with TestClient(...)" để lifespan (nạp mô hình thật) không chạy.
    return TestClient(main.app)


def _items(n):
    return [{"id": i, "name": f"Sản phẩm {i}", "brand": "Omega", "description": "Mô tả"} for i in range(1, n + 1)]


def test_embed_rejects_empty_list(client):
    resp = client.post("/embed", json={"items": []})
    assert resp.status_code == 400


def test_embed_rejects_batch_over_limit(client):
    resp = client.post("/embed", json={"items": _items(4)})
    assert resp.status_code == 400
    assert "AI_MAX_BATCH" in resp.json()["detail"]


def test_embed_rejects_items_without_text(client, monkeypatch):
    monkeypatch.setitem(main.state, "model", FakeModel())
    resp = client.post("/embed", json={"items": [{"id": 7, "name": " ", "brand": None, "description": ""}]})
    assert resp.status_code == 400
    assert "7" in resp.json()["detail"]


def test_embed_returns_503_when_model_not_loaded(client):
    assert client.post("/embed", json={"items": _items(1)}).status_code == 503
    assert client.get("/health").status_code == 503


def test_embed_returns_normalized_vectors(client, monkeypatch):
    monkeypatch.setitem(main.state, "model", FakeModel())
    monkeypatch.setitem(main.state, "dimension", DIM)

    resp = client.post("/embed", json={"items": _items(2)})
    assert resp.status_code == 200
    body = resp.json()
    assert body["model"] == main.state["model_name"]
    assert body["dimension"] == DIM
    assert [i["id"] for i in body["items"]] == [1, 2]
    for item in body["items"]:
        assert len(item["embedding"]) == DIM
        assert abs(np.linalg.norm(item["embedding"]) - 1.0) < 1e-3

    health = client.get("/health").json()
    assert health == {"status": "ok", "modelLoaded": True, "model": main.state["model_name"], "dimension": DIM}

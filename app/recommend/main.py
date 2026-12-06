"""AuctionHub AI Recommend: sinh vector nội dung sản phẩm cho tính năng "Phiên tương tự"."""

from __future__ import annotations

from contextlib import asynccontextmanager
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from app.recommend.embedder import build_product_text, encode_texts
from app.recommend.model_loader import load_model

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("ai-recommend-service")

# File .env riêng của chức năng recommend: app/recommend/.env
SERVICE_ROOT = Path(__file__).resolve().parent


def _load_dotenv_if_present() -> None:
    env_file = SERVICE_ROOT / ".env"
    if not env_file.is_file():
        return
    for raw_line in env_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, value)


_load_dotenv_if_present()

DEFAULT_MODEL = "intfloat/multilingual-e5-small"

state: Dict[str, Any] = {
    "model": None,
    "model_name": os.getenv("AI_EMB_MODEL", DEFAULT_MODEL),
    "dimension": None,
    "max_text_chars": int(os.getenv("AI_MAX_TEXT_CHARS", "1500")),
    "max_batch": int(os.getenv("AI_MAX_BATCH", "64")),
}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    model, _source, dimension = load_model(state["model_name"], os.getenv("AI_EMB_MODEL_PATH"))
    state["model"] = model
    state["dimension"] = dimension
    yield
    state["model"] = None


app = FastAPI(title="AuctionHub AI Recommend", version="1.0.0", lifespan=lifespan)


class EmbedItem(BaseModel):
    id: int
    name: Optional[str] = None
    brand: Optional[str] = None
    description: Optional[str] = None


class EmbedRequest(BaseModel):
    items: List[EmbedItem] = []


@app.get("/health")
def health() -> Dict[str, Any]:
    if state.get("model") is None:
        raise HTTPException(status_code=503, detail="Model not ready")
    return {
        "status": "ok",
        "modelLoaded": True,
        "model": state["model_name"],
        "dimension": state["dimension"],
    }


@app.post("/embed")
def embed(payload: EmbedRequest) -> Dict[str, Any]:
    items = payload.items or []
    max_batch = int(state["max_batch"])
    if not items:
        raise HTTPException(status_code=400, detail="items must not be empty")
    if len(items) > max_batch:
        raise HTTPException(status_code=400, detail=f"items exceeds AI_MAX_BATCH={max_batch}")

    max_chars = int(state["max_text_chars"])
    texts = [build_product_text(i.name, i.brand, i.description, max_chars) for i in items]
    empty_ids = [i.id for i, t in zip(items, texts) if not t]
    if empty_ids:
        raise HTTPException(status_code=400, detail=f"name, brand and description are all empty for ids {empty_ids}")

    model = state.get("model")
    if model is None:
        raise HTTPException(status_code=503, detail="AI model is not loaded")

    vectors = encode_texts(model, texts)
    return {
        "model": state["model_name"],
        "dimension": int(vectors.shape[1]),
        "items": [
            {"id": item.id, "embedding": [round(float(v), 6) for v in vector]}
            for item, vector in zip(items, vectors)
        ],
    }

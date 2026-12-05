from contextlib import asynccontextmanager
import logging
import os
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, File, HTTPException, UploadFile
import onnxruntime as ort
from pydantic import BaseModel, HttpUrl

from app.model_loader import ensure_model_file, load_preprocess_config
from app.predictor import compute_fake_probability, preprocess_image

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("ai-image-service")

SERVICE_ROOT = Path(__file__).resolve().parent.parent
LOCAL_ONNX_DIR = SERVICE_ROOT.parent / "onnx"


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


def _resolve_default_path(env_key: str, filename: str, docker_default: str) -> str:
    configured = os.getenv(env_key)
    if configured and configured.strip():
        return configured.strip()
    local_candidate = LOCAL_ONNX_DIR / filename
    if local_candidate.is_file():
        return str(local_candidate)
    return docker_default


_load_dotenv_if_present()

MAX_IMAGE_BYTES = 15 * 1024 * 1024

state: dict[str, Any] = {
    "session": None,
    "input_name": None,
    "config": {},
    "threshold": float(os.getenv("AI_THRESHOLD", "0.85")),
}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    model_path = _resolve_default_path(
        "AI_MODEL_PATH",
        "legacy_xception_ai_detector.onnx",
        "/app/models/legacy_xception_ai_detector.onnx",
    )
    config_path = _resolve_default_path(
        "AI_PREPROCESS_CONFIG_PATH",
        "preprocess_config.json",
        "/app/models/preprocess_config.json",
    )
    model_url = os.getenv("AI_MODEL_URL")
    auth_token = os.getenv("AI_MODEL_AUTH_TOKEN")

    resolved_model = ensure_model_file(model_path, model_url=model_url, auth_token=auth_token)
    config = load_preprocess_config(config_path)

    session = ort.InferenceSession(str(resolved_model), providers=["CPUExecutionProvider"])
    input_meta = session.get_inputs()[0]
    logger.info(
        "ONNX InferenceSession ready: input=%s shape=%s threshold=%.2f",
        input_meta.name,
        input_meta.shape,
        state["threshold"],
    )
    state["session"] = session
    state["input_name"] = input_meta.name
    state["config"] = config
    yield
    state["session"] = None


app = FastAPI(title="AuctionHub AI Image Detector", version="1.0.0", lifespan=lifespan)


class PredictUrlRequest(BaseModel):
    imageUrl: HttpUrl


def _run_inference(image_bytes: bytes) -> dict[str, Any]:
    session: ort.InferenceSession | None = state.get("session")
    input_name: str | None = state.get("input_name")
    if session is None or input_name is None:
        raise HTTPException(status_code=503, detail="AI model is not loaded")

    if len(image_bytes) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=400, detail="Image exceeds 15MB limit")

    try:
        tensor = preprocess_image(image_bytes, state["config"])
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid image content: {exc}") from exc

    outputs = session.run(None, {input_name: tensor})
    fake_prob = compute_fake_probability(outputs[0])
    threshold = float(state["threshold"])
    is_ai = fake_prob >= threshold

    return {
        "isAiGenerated": is_ai,
        "fakeProbability": round(fake_prob, 6),
        "threshold": threshold,
        "label": "Fake(AI)" if is_ai else "Real",
        "modelVersion": state["config"].get("model_version", "legacy_xception_v1.0"),
    }


@app.get("/health")
def health() -> dict[str, Any]:
    session = state.get("session")
    if session is None:
        raise HTTPException(status_code=503, detail="Model not ready")
    return {
        "status": "ok",
        "modelLoaded": True,
        "modelVersion": state["config"].get("model_version", "legacy_xception_v1.0"),
        "threshold": state["threshold"],
    }


@app.post("/predict")
async def predict_file(file: UploadFile = File(...)) -> dict[str, Any]:
    image_bytes = await file.read()
    if not image_bytes:
        raise HTTPException(status_code=400, detail="Uploaded file is empty")
    return _run_inference(image_bytes)


@app.post("/predict-url")
async def predict_url(payload: PredictUrlRequest) -> dict[str, Any]:
    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=10.0) as client:
            resp = await client.get(str(payload.imageUrl))
            resp.raise_for_status()
            image_bytes = resp.content
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Failed to fetch imageUrl: {exc}") from exc
    return _run_inference(image_bytes)

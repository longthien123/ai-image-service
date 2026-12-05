import json
import logging
import os
from pathlib import Path
from typing import Any

import httpx

logger = logging.getLogger(__name__)

DEFAULT_PREPROCESS_CONFIG: dict[str, Any] = {
    "model_name": "legacy_xception",
    "model_version": "legacy_xception_v1.0",
    "input_size": 299,
    "resize_shorter_side": 341,
    "interpolation": "bicubic",
    "mean": [0.5, 0.5, 0.5],
    "std": [0.5, 0.5, 0.5],
}


def load_preprocess_config(config_path: str) -> dict[str, Any]:
    path = Path(config_path)
    if path.is_file():
        with path.open("r", encoding="utf-8") as fh:
            loaded = json.load(fh)
        merged = {**DEFAULT_PREPROCESS_CONFIG, **loaded}
        logger.info("Loaded preprocess config from %s (model=%s)", path, merged.get("model_version"))
        return merged

    logger.warning("Preprocess config not found at %s, using defaults", path)
    return dict(DEFAULT_PREPROCESS_CONFIG)


def ensure_model_file(
    model_path: str,
    model_url: str | None = None,
    auth_token: str | None = None,
    min_bytes: int = 1024 * 1024,
) -> Path:
    target = Path(model_path)
    if target.is_file() and target.stat().st_size >= min_bytes:
        logger.info("Using local ONNX model at %s (%d bytes)", target, target.stat().st_size)
        return target

    if not model_url or not model_url.strip():
        raise FileNotFoundError(
            f"ONNX model not found at '{target}' and AI_MODEL_URL is not configured."
        )

    url = model_url.strip()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_suffix(target.suffix + ".tmp")

    headers: dict[str, str] = {"Accept": "application/octet-stream"}
    if auth_token and auth_token.strip():
        headers["Authorization"] = f"Bearer {auth_token.strip()}"

    logger.info("Downloading ONNX model from %s -> %s", url, target)
    try:
        with httpx.Client(follow_redirects=True, timeout=180.0) as client:
            with client.stream("GET", url, headers=headers) as response:
                response.raise_for_status()
                content_type = (response.headers.get("content-type") or "").lower()
                if "text/html" in content_type:
                    raise RuntimeError(
                        f"Expected binary ONNX model from {url} but received HTML ({content_type}). "
                        "Check that the GitHub Release asset URL is a direct download link."
                    )
                with tmp_path.open("wb") as out:
                    for chunk in response.iter_bytes(chunk_size=1024 * 1024):
                        if chunk:
                            out.write(chunk)

        size = tmp_path.stat().st_size
        if size < min_bytes:
            raise RuntimeError(
                f"Downloaded model file from {url} is unexpectedly small ({size} bytes)."
            )
        os.replace(tmp_path, target)
        logger.info("Downloaded ONNX model successfully (%d bytes)", size)
        return target
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise

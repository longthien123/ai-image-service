from io import BytesIO
import math
from typing import Any

import numpy as np
from PIL import Image, ImageOps


_RESAMPLING_MAP = {
    "bicubic": Image.Resampling.BICUBIC,
    "bilinear": Image.Resampling.BILINEAR,
    "lanczos": Image.Resampling.LANCZOS,
    "nearest": Image.Resampling.NEAREST,
}


def preprocess_image(image_bytes: bytes, config: dict[str, Any]) -> np.ndarray:
    if not image_bytes:
        raise ValueError("Empty image payload")

    with Image.open(BytesIO(image_bytes)) as img:
        img = ImageOps.exif_transpose(img).convert("RGB")

        resize_shorter = int(config.get("resize_shorter_side", 341))
        input_size = int(config.get("input_size", 299))
        interp_name = str(config.get("interpolation", "bicubic")).lower()
        resampling = _RESAMPLING_MAP.get(interp_name, Image.Resampling.BICUBIC)

        width, height = img.size
        if width <= 0 or height <= 0:
            raise ValueError("Invalid image dimensions")

        if width <= height:
            new_w = resize_shorter
            new_h = max(input_size, round(height * (resize_shorter / width)))
        else:
            new_h = resize_shorter
            new_w = max(input_size, round(width * (resize_shorter / height)))

        if (new_w, new_h) != (width, height):
            img = img.resize((new_w, new_h), resample=resampling)

        left = max(0, (new_w - input_size) // 2)
        top = max(0, (new_h - input_size) // 2)
        img = img.crop((left, top, left + input_size, top + input_size))

        arr = np.asarray(img, dtype=np.float32) / 255.0

    mean = np.asarray(config.get("mean", [0.5, 0.5, 0.5]), dtype=np.float32)
    std = np.asarray(config.get("std", [0.5, 0.5, 0.5]), dtype=np.float32)
    arr = (arr - mean) / std
    arr = np.transpose(arr, (2, 0, 1))  # HWC -> CHW (PyTorch NCHW)
    return np.expand_dims(arr, axis=0).astype(np.float32)


def compute_fake_probability(raw_output: np.ndarray) -> float:
    flat = np.asarray(raw_output, dtype=np.float64).reshape(-1)
    if flat.size == 0:
        raise ValueError("Model returned empty output")
    if flat.size == 1:
        logit = float(flat[0])
        logit = max(-60.0, min(60.0, logit))
        return 1.0 / (1.0 + math.exp(-logit))

    # 2-class logits: [Real, Fake(AI)]
    logits = flat[:2] - np.max(flat[:2])
    exp_vals = np.exp(logits)
    return float(exp_vals[1] / np.sum(exp_vals))

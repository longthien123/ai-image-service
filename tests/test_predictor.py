from io import BytesIO
import numpy as np
from PIL import Image
import pytest

from app.model_loader import DEFAULT_PREPROCESS_CONFIG, ensure_model_file
from app.predictor import compute_fake_probability, preprocess_image


def _make_png_bytes(width: int = 640, height: int = 480) -> bytes:
    img = Image.new("RGB", (width, height), color=(255, 128, 0))
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_preprocess_image_returns_pytorch_nchw_tensor():
    tensor = preprocess_image(_make_png_bytes(800, 500), DEFAULT_PREPROCESS_CONFIG)
    assert tensor.shape == (1, 3, 299, 299)
    assert tensor.dtype == np.float32
    assert float(tensor.min()) >= -1.01
    assert float(tensor.max()) <= 1.01


def test_compute_fake_probability_sigmoid_and_softmax():
    assert abs(compute_fake_probability(np.array([[0.0]])) - 0.5) < 1e-6
    assert compute_fake_probability(np.array([[2.0]])) > 0.85
    assert compute_fake_probability(np.array([[-2.0]])) < 0.15
    assert compute_fake_probability(np.array([[0.0, 3.0]])) > 0.90


def test_ensure_model_file_uses_existing_file(tmp_path):
    model = tmp_path / "detector.onnx"
    model.write_bytes(b"x" * 2048)
    resolved = ensure_model_file(str(model), min_bytes=1024)
    assert resolved == model


def test_ensure_model_file_raises_when_missing_without_url(tmp_path):
    missing = tmp_path / "missing.onnx"
    with pytest.raises(FileNotFoundError):
        ensure_model_file(str(missing), model_url=None)

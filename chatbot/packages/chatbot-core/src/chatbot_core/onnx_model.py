"""Thin ONNX Runtime + HF `tokenizers` wrapper (no torch, no transformers).

Used by the embedding model and the prompt-injection classifier. A model
directory must contain `tokenizer.json` and one `.onnx` file (either directly
or under `onnx/`).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import numpy as np

logger = logging.getLogger("chatbot_core.onnx")


def resolve_model_dir(path: str | Path) -> Path:
    p = Path(path)
    if (p / "onnx" / "tokenizer.json").exists():
        return p / "onnx"
    return p


class OnnxModel:
    def __init__(self, model_dir: str | Path, onnx_file: str | None = None, max_length: int = 512, threads: int = 0):
        import onnxruntime as ort
        from tokenizers import Tokenizer

        self.dir = resolve_model_dir(model_dir)
        if onnx_file is None:
            candidates = sorted(self.dir.glob("*.onnx"))
            if not candidates:
                raise FileNotFoundError(f"No .onnx file in {self.dir}")
            onnx_file = candidates[0].name
        self.tokenizer = Tokenizer.from_file(str(self.dir / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=max_length)
        pad_id = self.tokenizer.token_to_id("<pad>")
        if pad_id is None:
            pad_id = self.tokenizer.token_to_id("[PAD]") or 0
        self.tokenizer.enable_padding(pad_id=pad_id)

        opts = ort.SessionOptions()
        if threads:
            opts.intra_op_num_threads = threads
        self.session = ort.InferenceSession(str(self.dir / onnx_file), opts, providers=["CPUExecutionProvider"])
        self.input_names = {i.name for i in self.session.get_inputs()}
        config_path = self.dir / "config.json"
        self.config = json.loads(config_path.read_text(encoding="utf-8")) if config_path.exists() else {}
        logger.info("Loaded ONNX model %s/%s", self.dir, onnx_file)

    def run(self, texts: list[str]) -> tuple[np.ndarray, np.ndarray]:
        """Returns (first model output, attention_mask)."""
        encodings = self.tokenizer.encode_batch(texts)
        ids = np.asarray([e.ids for e in encodings], dtype=np.int64)
        mask = np.asarray([e.attention_mask for e in encodings], dtype=np.int64)
        feeds = {"input_ids": ids, "attention_mask": mask}
        if "token_type_ids" in self.input_names:
            feeds["token_type_ids"] = np.zeros_like(ids)
        feeds = {k: v for k, v in feeds.items() if k in self.input_names}
        output = self.session.run(None, feeds)[0]
        return output, mask

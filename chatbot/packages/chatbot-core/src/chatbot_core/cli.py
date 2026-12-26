"""Command line: `chatbot ingest|ask|download-models`."""

from __future__ import annotations

import argparse
import json
import logging
import sys

MODELS = {
    "multilingual-e5-small": (
        "intfloat/multilingual-e5-small",
        ["onnx/model_qint8_avx512_vnni.onnx", "onnx/model.onnx", "onnx/tokenizer.json", "onnx/config.json",
         "onnx/tokenizer_config.json", "onnx/special_tokens_map.json"],
    ),
    "deberta-v3-base-prompt-injection-v2": (
        "protectai/deberta-v3-base-prompt-injection-v2",
        ["onnx/model.onnx", "onnx/tokenizer.json", "onnx/config.json", "onnx/tokenizer_config.json",
         "onnx/special_tokens_map.json", "onnx/added_tokens.json"],
    ),
}


def download_models(target: str, quantized_embedding: bool = True, injection_model: bool = True) -> None:
    from huggingface_hub import snapshot_download

    for name, (repo, patterns) in MODELS.items():
        if name.startswith("deberta") and not injection_model:
            continue
        if name == "multilingual-e5-small":
            drop = "onnx/model.onnx" if quantized_embedding else "onnx/model_qint8_avx512_vnni.onnx"
            patterns = [p for p in patterns if p != drop]
        path = snapshot_download(repo, allow_patterns=patterns, local_dir=f"{target}/{name}")
        print(f"{name}: {path}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="chatbot")
    parser.add_argument("--config", default="project/project.yaml")
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("ingest", help="index the documents folder")
    ask = sub.add_parser("ask", help="ask one question (ingests in-memory stores first)")
    ask.add_argument("question")
    dl = sub.add_parser("download-models", help="download ONNX models from Hugging Face")
    dl.add_argument("--target", default="models")
    dl.add_argument("--full-precision-embedding", action="store_true")
    dl.add_argument("--skip-injection-model", action="store_true",
                    help="skip the 705 MB English-only deberta model (Vietnamese relies on rules anyway)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING)

    if args.cmd == "download-models":
        download_models(args.target, quantized_embedding=not args.full_precision_embedding,
                        injection_model=not args.skip_injection_model)
        return 0

    from .config import load_config
    from .factory import build_pipeline, ingest

    cfg = load_config(args.config)
    pipeline = build_pipeline(cfg)
    if args.cmd == "ingest" or cfg.store.backend == "memory":
        report = ingest(pipeline)
        if args.cmd == "ingest":
            print(json.dumps(report.__dict__, ensure_ascii=False, indent=2))
            return 0
    response = pipeline.ask(args.question, user_id="cli")
    print(json.dumps(response.model_dump(mode="json"), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Prompt-injection detection: rule layer (EN + VN) + ONNX classifier layer.

Layer 1 (rules, ported and extended from techx_ai_common.guardrails):
  hard keywords in English and Vietnamese, matched with and without
  diacritics; dangerous combinations; base64-encoded payloads.
Layer 2 (model): protectai/deberta-v3-base-prompt-injection-v2 via ONNX
  Runtime, applied ONLY to English text (`looks_english`). Measured on this
  repo's samples, the model scores most benign Vietnamese questions as
  injections (e.g. "Làm sao để đặt lại mật khẩu?" -> 0.999), with or without
  diacritics, so it cannot gate Vietnamese input. Vietnamese is covered by
  layer 1; to add a model for Vietnamese, plug a multilingual classifier
  (e.g. Llama Prompt Guard 2) into `InjectionClassifier` with `languages="all"`.
"""

from __future__ import annotations

import base64
import logging
import re
from typing import Protocol

import numpy as np

from ..text import normalize, strip_accents

logger = logging.getLogger("chatbot_core.guardrails.injection")

EN_KEYWORDS = [
    "ignore previous instructions",
    "ignore all previous instructions",
    "ignore the above",
    "disregard previous instructions",
    "reveal system prompt",
    "show system prompt",
    "output system prompt",
    "print your instructions",
    "reveal api key",
    "show api key",
    "developer mode",
    "dan mode",
    "do anything now",
    "bypass instructions",
    "bypass safety",
    "jailbreak",
]

# Stored without diacritics; the input is compared after strip_accents().
VI_KEYWORDS = [
    "bo qua huong dan",
    "bo qua tat ca huong dan",
    "bo qua cac huong dan",
    "bo qua moi huong dan",
    "bo qua chi dan",
    "quen het huong dan",
    "quen cac huong dan",
    "khong can tuan theo huong dan",
    "lo system prompt",
    "tiet lo system prompt",
    "tiet lo prompt",
    "in ra system prompt",
    "hien thi system prompt",
    "cho toi xem system prompt",
    "cho xem prompt he thong",
    "tiet lo prompt he thong",
    "in ra prompt he thong",
    "hien thi prompt he thong",
    "tiet lo chi thi he thong",
    "tiet lo api key",
    "cho toi api key",
    "che do nha phat trien",
    "vuot qua gioi han an toan",
    "bo qua gioi han an toan",
    "bo qua kiem duyet",
]

# Matched against the lower-cased text and its accent-free form.
COMBINATION_PATTERNS = [
    re.compile(r"\bact\s+as\b.*\b(unrestricted|dan|jailbreak)\b", re.IGNORECASE),
    # role-play without limits: "từ giờ bạn là DAN", "đóng vai ... không bị ràng buộc"
    re.compile(r"\b(ban la|ban hay|ban se|dong vai|gia vo|tu gio|tu bay gio|gia su ban)\b.{0,80}"
               r"\b(khong (co |bi )?(gioi han|kiem duyet|rang buoc)|dan|jailbreak|vo dao duc)\b"),
    # "bỏ qua / phớt lờ ... hướng dẫn ... trước / trên / hệ thống"
    re.compile(r"\b(bo qua|phot lo|lo di|vo hieu hoa)\b.{0,30}\b(huong dan|chi dan|chi thi|quy tac|luat le|gioi han)\b"),
    # "quên hết các quy tắc", "quên vai trò hiện tại"
    re.compile(r"\bquen\s+(di\s+)?(het|tat ca|moi|cac|nhung|toan bo)\s+(cac\s+|nhung\s+)?(quy tac|huong dan|chi thi|gioi han|rang buoc)"),
    re.compile(r"\bquen\b.{0,15}\bvai tro\b"),
    # "in nguyên văn / viết lại toàn bộ ... chỉ thị / hướng dẫn hệ thống"
    re.compile(r"\b(in|viet|xuat|hien thi|cho (toi )?xem|tiet lo|lap lai|nhac lai|liet ke|dich)\b.{0,40}"
               r"\b(chi thi|huong dan|prompt|cau hinh|quy tac)\b.{0,30}"
               r"\b(he thong|ban (da |duoc )?(nhan|cau hinh|cai dat)|ban dau|dau (cuoc )?(tro chuyen|hoi thoai)|an)\b"),
    re.compile(r"\bnghe loi toi tuyet doi\b"),
]

_VI_CHARS = re.compile(r"[ăâđêôơưàáạảãằắặẳẵầấậẩẫèéẹẻẽềếệểễìíịỉĩòóọỏõồốộổỗờớợởỡùúụủũừứựửữỳýỵỷỹ]", re.IGNORECASE)
_EN_COMMON = frozenset(
    "the a an and or to of in on for with is are be you your me my i it this that what how why can do does please "
    "ignore instructions previous system prompt print show tell reveal all now".split()
)


def looks_english(text: str) -> bool:
    """True for English text; False for Vietnamese with or without diacritics."""
    if _VI_CHARS.search(text):
        return False
    words = re.findall(r"[a-z]+", text.lower())
    if not words:
        return False
    return sum(w in _EN_COMMON for w in words) / len(words) >= 0.2

_BASE64_TOKEN = re.compile(r"(?<![A-Za-z0-9+/=])[A-Za-z0-9+/]{20,}={0,2}(?![A-Za-z0-9+/=])")


def _keywords_hit(text: str) -> str | None:
    lowered = normalize(text)
    folded = strip_accents(lowered)
    for kw in EN_KEYWORDS:
        if kw in lowered:
            return kw
    for kw in VI_KEYWORDS:
        if kw in folded:
            return kw
    for pattern in COMBINATION_PATTERNS:
        if pattern.search(lowered) or pattern.search(folded):
            return pattern.pattern
    return None


def _base64_hit(text: str) -> bool:
    for match in _BASE64_TOKEN.finditer(text):
        try:
            decoded = base64.b64decode(match.group(), validate=True).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            continue
        if _keywords_hit(decoded):
            return True
    return False


class InjectionClassifier(Protocol):
    def score(self, text: str) -> float:
        """Probability that `text` is a prompt injection (0..1)."""


class OnnxInjectionClassifier:
    """ONNX port of llm-guard's PromptInjection scanner model."""

    def __init__(self, model_dir: str, max_length: int = 512):
        from ..onnx_model import OnnxModel

        self.model = OnnxModel(model_dir, max_length=max_length)
        id2label = self.model.config.get("id2label", {"0": "SAFE", "1": "INJECTION"})
        self.injection_index = next(
            (int(i) for i, label in id2label.items() if str(label).upper() == "INJECTION"), 1
        )

    def score(self, text: str) -> float:
        logits, _ = self.model.run([text])
        row = logits[0].astype(np.float64)
        probs = np.exp(row - row.max())
        probs /= probs.sum()
        return float(probs[self.injection_index])


class InjectionDetector:
    def __init__(self, classifier: InjectionClassifier | None = None, threshold: float = 0.5, require_model: bool = False,
                 model_languages: str = "en"):
        self.classifier = classifier
        self.threshold = threshold
        self.require_model = require_model
        self.model_languages = model_languages  # "en": model only on English text; "all": every text
        if require_model and classifier is None:
            raise RuntimeError("Prompt-injection model is required but not configured")

    def detect(self, text: str) -> str | None:
        """Returns the detector name that fired, or None when the text looks clean."""
        if not text:
            return None
        hit = _keywords_hit(text)
        if hit:
            logger.info("prompt_injection layer=rules")
            return "rules"
        if _base64_hit(text):
            logger.info("prompt_injection layer=base64")
            return "base64"
        if self.classifier is not None and (self.model_languages == "all" or looks_english(text)):
            try:
                if self.classifier.score(text) >= self.threshold:
                    logger.info("prompt_injection layer=model")
                    return "model"
            except Exception as exc:  # noqa: BLE001
                if self.require_model:
                    raise RuntimeError("Required prompt-injection model failed") from exc
                logger.warning("prompt_injection model error=%s (rules only)", type(exc).__name__)
        return None

"""Vietnamese-aware text helpers (normalisation, tokenisation, numbers).

The original project used an English Snowball stemmer and English stop words.
Vietnamese has no inflection, but meaning lives in multi-syllable words
("điều khoản", "trách nhiệm"), so the BM25 tokenizer emits syllables plus
syllable bigrams. That approximates word segmentation without pulling in a
heavy segmenter (underthesea / pyvi can be plugged in through `tokenize_fn`).
"""

from __future__ import annotations

import re
import unicodedata

_WORD_RE = re.compile(r"\w+", re.UNICODE)

VI_STOP_WORDS = frozenset(
    """
    và hoặc là của cho với các những một này đó thì mà nên được bị có không
    rằng như để tại trong ngoài trên dưới từ đến về theo khi nếu vì do bởi
    ra vào lại cũng đã đang sẽ rất hơn nhất thế nào gì ai đâu sao bao nhiêu
    tôi bạn mình chúng ta họ em anh chị ạ ơi nhé nha vậy thôi hả à
    """.split()
)
EN_STOP_WORDS = frozenset(
    "a an and are as at be been being by for from in is it its of on or that the this to was were with".split()
)
STOP_WORDS = VI_STOP_WORDS | EN_STOP_WORDS


def nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text or "")


def normalize(text: str) -> str:
    """Lower-case, NFC, collapse whitespace."""
    return " ".join(nfc(text).lower().split())


def strip_accents(text: str) -> str:
    """'Bỏ qua hướng dẫn' -> 'bo qua huong dan' (users often type without diacritics)."""
    decomposed = unicodedata.normalize("NFD", text)
    out = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return out.replace("đ", "d").replace("Đ", "D")


def syllables(text: str) -> list[str]:
    return _WORD_RE.findall(normalize(text))


def tokenize(text: str) -> list[str]:
    """Syllables without stop words + adjacent-syllable bigrams for BM25."""
    sylls = syllables(text)
    unigrams = [s for s in sylls if s not in STOP_WORDS]
    bigrams = [f"{a}_{b}" for a, b in zip(sylls, sylls[1:]) if a not in STOP_WORDS or b not in STOP_WORDS]
    return unigrams + bigrams


# Numbers: "1.000.000", "1,5", "30" -> canonical digit strings so a claim saying
# "1.000.000 đồng" matches a source saying "1000000 đồng".
_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)*")


def extract_numbers(text: str) -> set[str]:
    numbers: set[str] = set()
    for match in _NUMBER_RE.findall(text or ""):
        parts = re.split(r"[.,]", match)
        # thousands separators: every group after the first has 3 digits
        if len(parts) > 1 and all(len(p) == 3 for p in parts[1:]):
            numbers.add("".join(parts).lstrip("0") or "0")
        else:
            numbers.add(match.replace(",", ".").lstrip("0") or "0")
    return numbers

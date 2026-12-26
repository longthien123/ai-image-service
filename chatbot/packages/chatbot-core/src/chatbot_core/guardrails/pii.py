"""Vietnamese PII detection and redaction (regex, no spaCy / Presidio).

Replaces the English Presidio + en_core_web_lg setup of the source project.
Covers: email, Vietnamese phone numbers, CCCD (12 digits) / CMND (9 digits),
payment cards (Luhn-checked) and bank account numbers introduced by a keyword.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

REDACTED = "[ĐÃ ẨN]"

EMAIL_RE = re.compile(r"[A-Za-z0-9_.+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
# +84 / 84 / 0 followed by a mobile/landline prefix and 8-9 digits, separators allowed.
PHONE_RE = re.compile(r"(?<!\d)(?:\+?84|0)[\s.-]?(?:[235789]\d)(?:[\s.-]?\d){7,8}(?!\d)")
CARD_RE = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")
CCCD_RE = re.compile(r"(?<!\d)0\d{11}(?!\d)")            # CCCD: 12 digits, starts with province code 0xx
CMND_RE = re.compile(r"(?i)(?:cmnd|chứng minh(?: nhân dân)?|cmt)\D{0,15}(\d{9})(?!\d)")
BANK_ACCOUNT_RE = re.compile(
    r"(?i)(?:stk|số tài khoản|so tai khoan|tài khoản ngân hàng|tai khoan ngan hang|account(?: number)?)\D{0,15}(\d[\d .-]{5,20}\d)"
)


def _luhn_ok(digits: str) -> bool:
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d *= 2
            if d > 9:
                d -= 9
        total += d
        alt = not alt
    return total % 10 == 0


@dataclass
class PiiResult:
    text: str
    entities: list[str]


def redact_pii(text: str) -> PiiResult:
    if not text:
        return PiiResult(text, [])
    entities: list[str] = []
    out = text

    def _sub(pattern: re.Pattern, label: str, group: int = 0, check=None) -> None:
        nonlocal out

        def repl(m: re.Match) -> str:
            value = m.group(group)
            if check and not check(value):
                return m.group(0)
            entities.append(label)
            return m.group(0).replace(value, REDACTED)

        out = pattern.sub(repl, out)

    _sub(EMAIL_RE, "EMAIL")
    _sub(BANK_ACCOUNT_RE, "BANK_ACCOUNT", group=1)
    _sub(CMND_RE, "CMND", group=1)
    _sub(CARD_RE, "CARD", check=lambda v: _luhn_ok(re.sub(r"\D", "", v)) and 13 <= len(re.sub(r"\D", "", v)) <= 19)
    _sub(CCCD_RE, "CCCD")
    _sub(PHONE_RE, "PHONE")
    return PiiResult(out, sorted(set(entities)))


def contains_pii(text: str) -> bool:
    return bool(redact_pii(text).entities)

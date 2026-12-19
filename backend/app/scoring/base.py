"""채점기 공통 타입과 텍스트 유틸리티."""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class ScoreResult:
    score: float | None
    reason: str = ""
    skipped: bool = False
    details: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def skip(cls, reason: str, **details: Any) -> "ScoreResult":
        return cls(score=None, reason=reason, skipped=True, details=details)


@dataclass(slots=True)
class ScoreContext:
    output: str
    expected: str | None
    inputs: dict[str, Any]
    criteria: dict[str, Any]
    prompt: str
    judge: dict[str, Any]
    params: dict[str, Any]


_WS_RE = re.compile(r"\s+")
_PUNCT_RE = re.compile(r"[\W_]+", re.UNICODE)
_FENCE_RE = re.compile(r"```(?:json|JSON)?\s*\n?(.*?)```", re.DOTALL)


def normalize(text: str | None) -> str:
    """공백/대소문자/유니코드 정규화."""
    if text is None:
        return ""
    text = unicodedata.normalize("NFKC", str(text))
    return _WS_RE.sub(" ", text).strip().casefold()


def strip_punct(text: str | None) -> str:
    """공백과 구두점을 모두 제거한 비교용 문자열."""
    return _PUNCT_RE.sub("", normalize(text))


def char_bigrams(text: str | None) -> list[str]:
    s = strip_punct(text)
    if len(s) < 2:
        return [s] if s else []
    return [s[i : i + 2] for i in range(len(s) - 1)]


def bigram_f1(a: str | None, b: str | None) -> float:
    """문자 바이그램 F1 (한국어 친화적 유사도)."""
    from collections import Counter

    ca, cb = Counter(char_bigrams(a)), Counter(char_bigrams(b))
    if not ca and not cb:
        return 1.0
    if not ca or not cb:
        return 0.0
    overlap = sum((ca & cb).values())
    if overlap == 0:
        return 0.0
    p = overlap / sum(ca.values())
    r = overlap / sum(cb.values())
    return 2 * p * r / (p + r)


def tokenize_words(text: str | None) -> list[str]:
    return [t for t in re.split(r"[\W_]+", normalize(text)) if t]


def as_list(value: Any) -> list[str]:
    """문자열(쉼표/줄바꿈 구분) 또는 리스트를 문자열 리스트로."""
    if value is None:
        return []
    if isinstance(value, str):
        parts = re.split(r"[\n,]", value)
    elif isinstance(value, (list, tuple, set)):
        parts = [str(v) for v in value]
    else:
        parts = [str(value)]
    return [p.strip() for p in parts if p and p.strip()]


def to_float(value: Any, default: float | None = None) -> float | None:
    if value is None or value == "":
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def to_bool(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y", "on", "예"}
    return bool(value)


def extract_json(text: str | None) -> tuple[Any, str]:
    """출력에서 JSON 을 관대하게 추출한다.

    반환: (값, 방식) — 방식은 "pure" | "fenced" | "embedded" | "none".
    """
    if text is None:
        return None, "none"
    raw = str(text).strip()
    if not raw:
        return None, "none"
    try:
        return json.loads(raw), "pure"
    except (ValueError, TypeError):
        pass
    for m in _FENCE_RE.finditer(raw):
        try:
            return json.loads(m.group(1).strip()), "fenced"
        except ValueError:
            continue
    decoder = json.JSONDecoder()
    for i, ch in enumerate(raw):
        if ch in "{[":
            try:
                value, _ = decoder.raw_decode(raw[i:])
                return value, "embedded"
            except ValueError:
                continue
    return None, "none"

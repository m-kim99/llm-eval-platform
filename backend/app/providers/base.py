"""LLM 프로바이더 공통 인터페이스."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class CompletionRequest:
    model: str
    prompt: str
    system: str = ""
    max_tokens: int = 1024
    temperature: float | None = None
    # mock 프로바이더가 시뮬레이션에 쓰는 힌트(정답/채점 기준). 실제 프로바이더는 무시한다.
    hints: dict[str, Any] = field(default_factory=dict)
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class CompletionResponse:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: float = 0.0
    finish_reason: str | None = None
    model: str | None = None


class ProviderError(Exception):
    """프로바이더 호출 실패. retryable=True 이면 실행 엔진이 지수 백오프로 재시도한다."""

    def __init__(self, message: str, *, retryable: bool = False, status_code: int | None = None):
        super().__init__(message)
        self.retryable = retryable
        self.status_code = status_code


class LLMProvider(ABC):
    name: str = "base"
    label: str = "Base"
    description: str = ""

    @abstractmethod
    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        ...

    def is_configured(self) -> bool:
        return True

    def suggested_models(self) -> list[str]:
        return []

    async def aclose(self) -> None:  # pragma: no cover - 기본은 정리할 것이 없음
        return None


def estimate_tokens(text: str) -> int:
    """토크나이저 없이 쓰는 대략적인 토큰 수(한글 ≈ 1.5자/토큰, 영문 ≈ 4자/토큰)."""
    if not text:
        return 0
    hangul = sum(1 for ch in text if "\uac00" <= ch <= "\ud7a3")
    other = len(text) - hangul
    return max(1, round(hangul / 1.5 + other / 4))

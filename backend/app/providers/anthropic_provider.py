"""Anthropic Claude 프로바이더 (공식 `anthropic` Python SDK 사용)."""

from __future__ import annotations

import time
from typing import Any

from .base import CompletionRequest, CompletionResponse, LLMProvider, ProviderError

try:  # SDK 가 없어도 나머지 기능은 동작하도록 선택적 의존성으로 둔다
    import anthropic
except ImportError:  # pragma: no cover
    anthropic = None  # type: ignore[assignment]


class AnthropicProvider(LLMProvider):
    name = "anthropic"
    label = "Anthropic Claude"
    description = "Anthropic Messages API (ANTHROPIC_API_KEY 필요)"

    def __init__(
        self, *, api_key: str | None, base_url: str | None, timeout_s: float, models: list[str] | None = None
    ):
        self.api_key = api_key
        self._models = models or []
        self._client: Any = None
        if anthropic is not None and api_key:
            kwargs: dict[str, Any] = {"api_key": api_key, "timeout": timeout_s, "max_retries": 0}
            if base_url:
                kwargs["base_url"] = base_url
            # 재시도는 실행 엔진이 일관되게 처리하므로 SDK 자체 재시도는 끈다.
            self._client = anthropic.AsyncAnthropic(**kwargs)

    def is_configured(self) -> bool:
        return self._client is not None

    def suggested_models(self) -> list[str]:
        return self._models

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        if anthropic is None:
            raise ProviderError("anthropic 패키지가 설치되지 않았습니다 (pip install anthropic).")
        if self._client is None:
            raise ProviderError("Anthropic: ANTHROPIC_API_KEY 가 설정되지 않았습니다.")

        kwargs: dict[str, Any] = {
            "model": request.model,
            "max_tokens": request.max_tokens,
            "messages": [{"role": "user", "content": request.prompt}],
        }
        if request.system:
            kwargs["system"] = request.system
        effort = request.extra.get("effort")
        if effort:
            kwargs["output_config"] = {"effort": effort}
        # 최신 Claude 모델은 temperature 같은 샘플링 파라미터를 받지 않으므로 보내지 않는다.

        started = time.perf_counter()
        try:
            message = await self._client.messages.create(**kwargs)
        except (anthropic.RateLimitError, anthropic.InternalServerError) as exc:
            raise ProviderError(f"Anthropic: {exc.__class__.__name__}", retryable=True,
                                status_code=getattr(exc, "status_code", None)) from exc
        except (anthropic.APITimeoutError, anthropic.APIConnectionError) as exc:
            raise ProviderError(f"Anthropic: 연결 실패 ({exc.__class__.__name__})", retryable=True) from exc
        except anthropic.APIStatusError as exc:
            retryable = exc.status_code in (408, 409, 429) or exc.status_code >= 500
            raise ProviderError(f"Anthropic: HTTP {exc.status_code} {exc.message}", retryable=retryable,
                                status_code=exc.status_code) from exc
        latency = (time.perf_counter() - started) * 1000

        text = "".join(block.text for block in message.content if getattr(block, "type", "") == "text")
        if message.stop_reason == "refusal" and not text:
            text = "[모델이 응답을 거절했습니다]"
        usage = message.usage
        return CompletionResponse(
            text=text,
            input_tokens=int(getattr(usage, "input_tokens", 0) or 0),
            output_tokens=int(getattr(usage, "output_tokens", 0) or 0),
            latency_ms=latency,
            finish_reason=message.stop_reason,
            model=message.model,
        )

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.close()

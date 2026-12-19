"""OpenAI Chat Completions 호환 프로바이더.

OpenAI 뿐 아니라 같은 API 를 제공하는 Ollama, vLLM, LM Studio, Together, Groq 등에도
base_url 만 바꿔 연결할 수 있다.
"""

from __future__ import annotations

import time

import httpx

from .base import CompletionRequest, CompletionResponse, LLMProvider, ProviderError

RETRYABLE_STATUS = {408, 409, 425, 429, 500, 502, 503, 504, 529}
REASONING_MODEL_PREFIXES = ("o1", "o3", "o4", "gpt-5")


def is_reasoning_model(model: str) -> bool:
    name = model.lower().rsplit("/", 1)[-1]
    return name.startswith(REASONING_MODEL_PREFIXES)


class OpenAICompatibleProvider(LLMProvider):
    def __init__(
        self,
        *,
        name: str,
        label: str,
        base_url: str,
        api_key: str | None,
        timeout_s: float,
        models: list[str] | None = None,
        require_key: bool = True,
        description: str = "",
    ):
        self.name = name
        self.label = label
        self.description = description
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.require_key = require_key
        self._models = models or []
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(timeout_s, connect=10.0))

    def is_configured(self) -> bool:
        return bool(self.api_key) or not self.require_key

    def suggested_models(self) -> list[str]:
        return self._models

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        if not self.is_configured():
            raise ProviderError(f"{self.label}: API 키가 설정되지 않았습니다.", retryable=False)

        messages = []
        if request.system:
            messages.append({"role": "system", "content": request.system})
        messages.append({"role": "user", "content": request.prompt})
        payload: dict = {"model": request.model, "messages": messages}
        if self.name == "openai" and is_reasoning_model(request.model):
            # o-시리즈·gpt-5 계열은 max_tokens 대신 max_completion_tokens 를 쓰고 temperature 를 받지 않는다.
            payload["max_completion_tokens"] = request.max_tokens
        else:
            payload["max_tokens"] = request.max_tokens
            if request.temperature is not None:
                payload["temperature"] = request.temperature

        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        started = time.perf_counter()
        try:
            resp = await self._client.post(f"{self.base_url}/chat/completions", json=payload, headers=headers)
        except httpx.TimeoutException as exc:
            raise ProviderError(f"{self.label}: 요청 시간 초과", retryable=True) from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"{self.label}: 연결 실패 ({exc.__class__.__name__})", retryable=True) from exc
        latency = (time.perf_counter() - started) * 1000

        if resp.status_code >= 400:
            detail = resp.text[:300]
            raise ProviderError(
                f"{self.label}: HTTP {resp.status_code} {detail}",
                retryable=resp.status_code in RETRYABLE_STATUS,
                status_code=resp.status_code,
            )
        try:
            data = resp.json()
            choice = data["choices"][0]
            text = choice["message"].get("content") or ""
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ProviderError(f"{self.label}: 응답 형식을 해석할 수 없습니다.", retryable=False) from exc

        usage = data.get("usage") or {}
        return CompletionResponse(
            text=text,
            input_tokens=int(usage.get("prompt_tokens") or 0),
            output_tokens=int(usage.get("completion_tokens") or 0),
            latency_ms=latency,
            finish_reason=choice.get("finish_reason"),
            model=data.get("model", request.model),
        )

    async def aclose(self) -> None:
        await self._client.aclose()

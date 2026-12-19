"""프로바이더 레지스트리.

설정(get_settings)으로부터 프로바이더를 지연 생성하고 캐시한다.
"""

from __future__ import annotations

from collections.abc import Callable

from app.config import Settings, get_settings
from app.providers.anthropic_provider import AnthropicProvider
from app.providers.base import LLMProvider
from app.providers.mock import MockProvider
from app.providers.openai_compat import OpenAICompatibleProvider

# 생성된 프로바이더 캐시 (이름 → 인스턴스)
_cache: dict[str, LLMProvider] = {}


def _build_mock(s: Settings) -> LLMProvider:
    return MockProvider(latency_scale=s.mock_latency_scale)


def _build_openai(s: Settings) -> LLMProvider:
    models = list(dict.fromkeys([s.default_openai_model, "gpt-4o", "gpt-4.1-mini"]))
    return OpenAICompatibleProvider(
        name="openai",
        label="OpenAI",
        base_url=s.openai_base_url,
        api_key=s.openai_api_key,
        timeout_s=s.request_timeout_s,
        models=models,
        description="OpenAI Chat Completions API (OPENAI_API_KEY 필요)",
    )


def _build_ollama(s: Settings) -> LLMProvider:
    return OpenAICompatibleProvider(
        name="ollama",
        label="Ollama (로컬)",
        base_url=getattr(s, "ollama_base_url", "http://localhost:11434/v1"),
        api_key=None,
        timeout_s=s.request_timeout_s,
        models=["llama3.1", "qwen2.5"],
        require_key=False,
        description="로컬 Ollama 서버의 OpenAI 호환 엔드포인트 (키 불필요)",
    )


def _build_anthropic(s: Settings) -> LLMProvider:
    models = list(dict.fromkeys([s.default_anthropic_model, "claude-haiku-5-5"]))
    return AnthropicProvider(
        api_key=s.anthropic_api_key,
        base_url=s.anthropic_base_url,
        timeout_s=s.request_timeout_s,
        models=models,
    )


# 노출 순서를 유지하는 빌더 표
_BUILDERS: dict[str, Callable[[Settings], LLMProvider]] = {
    "mock": _build_mock,
    "openai": _build_openai,
    "ollama": _build_ollama,
    "anthropic": _build_anthropic,
}


def get_provider(name: str, *, latency_scale: float | None = None) -> LLMProvider:
    """이름으로 프로바이더를 얻는다. latency_scale 을 주면 해당 지연 배율의 새 Mock 을 반환."""
    key = (name or "").strip().lower()
    if key not in _BUILDERS:
        raise ValueError(f"알 수 없는 프로바이더: {name}")
    if key == "mock" and latency_scale is not None:
        return MockProvider(latency_scale=latency_scale)
    provider = _cache.get(key)
    if provider is None:
        provider = _BUILDERS[key](get_settings())
        _cache[key] = provider
    return provider


def list_providers() -> list[dict]:
    """UI 표시용 프로바이더 목록."""
    items: list[dict] = []
    for name in _BUILDERS:
        p = get_provider(name)
        items.append(
            {
                "name": name,
                "label": p.label,
                "description": p.description,
                "configured": bool(p.is_configured()),
                "models": list(p.suggested_models()),
            }
        )
    return items


async def close_all() -> None:
    """캐시된 프로바이더의 HTTP 클라이언트 등을 정리한다."""
    providers = list(_cache.values())
    _cache.clear()
    for p in providers:
        try:
            await p.aclose()
        except Exception:  # pragma: no cover - 종료 시 오류는 무시
            pass


def reset() -> None:
    """캐시를 비운다(테스트용). 비동기 정리는 하지 않는다."""
    _cache.clear()

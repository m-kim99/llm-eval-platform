"""설정 파싱과 OpenAI 추론 모델 파라미터 처리."""

import asyncio
import json

import httpx

from app.config import Settings
from app.providers.base import CompletionRequest
from app.providers.openai_compat import OpenAICompatibleProvider, is_reasoning_model


def test_cors_origins_accepts_comma_and_json(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", "http://a.test, http://b.test")
    assert Settings(_env_file=None).cors_origins == ["http://a.test", "http://b.test"]
    monkeypatch.setenv("CORS_ORIGINS", '["http://c.test"]')
    assert Settings(_env_file=None).cors_origins == ["http://c.test"]


def test_is_reasoning_model():
    assert is_reasoning_model("o3-mini") and is_reasoning_model("gpt-5") and is_reasoning_model("openai/o4-mini")
    assert not is_reasoning_model("gpt-4o-mini")


def _provider(captured):
    def handler(req: httpx.Request):
        captured.append(json.loads(req.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}], "usage": {}})

    p = OpenAICompatibleProvider(name="openai", label="OpenAI", base_url="http://x/v1", api_key="k", timeout_s=5)
    p._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return p


def test_reasoning_model_uses_max_completion_tokens():
    captured: list[dict] = []
    p = _provider(captured)
    asyncio.run(p.complete(CompletionRequest(model="o3-mini", prompt="hi", max_tokens=100, temperature=0.2)))
    asyncio.run(p.complete(CompletionRequest(model="gpt-4o-mini", prompt="hi", max_tokens=100, temperature=0.2)))
    assert captured[0]["max_completion_tokens"] == 100 and "temperature" not in captured[0] and "max_tokens" not in captured[0]
    assert captured[1]["max_tokens"] == 100 and captured[1]["temperature"] == 0.2

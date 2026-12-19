"""프로바이더 단위 테스트: OpenAI 호환(httpx.MockTransport), Anthropic(가짜 클라이언트), Mock."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from app.providers.anthropic_provider import AnthropicProvider
from app.providers.base import CompletionRequest, ProviderError, estimate_tokens
from app.providers.mock import MockProvider, prompt_quality_bonus
from app.providers.openai_compat import OpenAICompatibleProvider
from app.scoring.rules import bigram_f1


# --------------------------------------------------------------------------- OpenAI 호환
def _openai(handler, *, api_key: str | None = "sk-test", require_key: bool = True) -> OpenAICompatibleProvider:
    p = OpenAICompatibleProvider(
        name="openai",
        label="OpenAI",
        base_url="https://api.example.test/v1/",
        api_key=api_key,
        timeout_s=5,
        models=["gpt-x"],
        require_key=require_key,
    )
    p._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return p


def _req(**kw: Any) -> CompletionRequest:
    base = {"model": "gpt-x", "prompt": "안녕?", "system": "도우미", "max_tokens": 64}
    base.update(kw)
    return CompletionRequest(**base)


async def test_openai_success_with_usage_and_payload():
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "model": "gpt-x-2025",
                "choices": [{"message": {"role": "assistant", "content": "반가워요"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 3},
            },
        )

    p = _openai(handler)
    resp = await p.complete(_req(temperature=0.3))
    await p.aclose()

    assert resp.text == "반가워요"
    assert resp.input_tokens == 12 and resp.output_tokens == 3
    assert resp.finish_reason == "stop"
    assert resp.model == "gpt-x-2025"
    assert resp.latency_ms >= 0
    # base_url 의 끝 슬래시는 제거된다
    assert seen["url"] == "https://api.example.test/v1/chat/completions"
    assert seen["auth"] == "Bearer sk-test"
    body = seen["body"]
    assert body["model"] == "gpt-x" and body["max_tokens"] == 64 and body["temperature"] == 0.3
    assert body["messages"] == [
        {"role": "system", "content": "도우미"},
        {"role": "user", "content": "안녕?"},
    ]


async def test_openai_no_system_no_temperature_no_usage():
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        seen["auth"] = request.headers.get("authorization")
        return httpx.Response(200, json={"choices": [{"message": {"content": None}}]})

    p = _openai(handler, api_key=None, require_key=False)
    resp = await p.complete(_req(system=""))
    assert resp.text == ""
    assert resp.input_tokens == 0 and resp.output_tokens == 0
    assert resp.model == "gpt-x"  # 응답에 model 이 없으면 요청 모델
    assert "temperature" not in seen["body"]
    assert [m["role"] for m in seen["body"]["messages"]] == ["user"]
    assert seen["auth"] is None


@pytest.mark.parametrize("status", [429, 503, 500, 529])
async def test_openai_retryable_status(status: int):
    p = _openai(lambda r: httpx.Response(status, text="busy"))
    with pytest.raises(ProviderError) as ei:
        await p.complete(_req())
    assert ei.value.retryable is True
    assert ei.value.status_code == status
    assert str(status) in str(ei.value)


@pytest.mark.parametrize("status", [400, 401, 404])
async def test_openai_non_retryable_status(status: int):
    p = _openai(lambda r: httpx.Response(status, json={"error": {"message": "bad request"}}))
    with pytest.raises(ProviderError) as ei:
        await p.complete(_req())
    assert ei.value.retryable is False
    assert ei.value.status_code == status


async def test_openai_timeout_is_retryable():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    p = _openai(handler)
    with pytest.raises(ProviderError) as ei:
        await p.complete(_req())
    assert ei.value.retryable is True
    assert "시간 초과" in str(ei.value)


async def test_openai_connection_error_is_retryable():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    p = _openai(handler)
    with pytest.raises(ProviderError) as ei:
        await p.complete(_req())
    assert ei.value.retryable is True
    assert "ConnectError" in str(ei.value)


@pytest.mark.parametrize(
    "content",
    [
        b"not json at all",
        b'{"choices": []}',
        b'{"choices": [{"text": "legacy"}]}',
        b'{"foo": 1}',
        b'["list"]',
    ],
)
async def test_openai_malformed_response(content: bytes):
    p = _openai(lambda r: httpx.Response(200, content=content, headers={"content-type": "application/json"}))
    with pytest.raises(ProviderError) as ei:
        await p.complete(_req())
    assert ei.value.retryable is False
    assert "해석" in str(ei.value)


async def test_openai_requires_key():
    called = False

    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover - 호출되면 안 됨
        nonlocal called
        called = True
        return httpx.Response(200, json={})

    p = _openai(handler, api_key=None)
    assert p.is_configured() is False
    with pytest.raises(ProviderError) as ei:
        await p.complete(_req())
    assert ei.value.retryable is False
    assert "API 키" in str(ei.value)
    assert called is False
    assert p.suggested_models() == ["gpt-x"]


# --------------------------------------------------------------------------- Anthropic
class _FakeMessages:
    def __init__(self, result: Any = None, exc: Exception | None = None):
        self.result = result
        self.exc = exc
        self.calls: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if self.exc is not None:
            raise self.exc
        return self.result


class _FakeClient:
    def __init__(self, messages: _FakeMessages):
        self.messages = messages
        self.closed = False

    async def close(self) -> None:
        self.closed = True


def _message(blocks: list[Any], stop_reason: str = "end_turn", usage: Any = None) -> Any:
    return SimpleNamespace(
        content=blocks,
        stop_reason=stop_reason,
        usage=usage if usage is not None else SimpleNamespace(input_tokens=20, output_tokens=7),
        model="claude-test",
    )


def _text(t: str) -> Any:
    return SimpleNamespace(type="text", text=t)


def _anthropic_with(messages: _FakeMessages) -> AnthropicProvider:
    p = AnthropicProvider(api_key=None, base_url=None, timeout_s=5, models=["claude-test"])
    p._client = _FakeClient(messages)
    return p


async def test_anthropic_not_configured_without_key():
    p = AnthropicProvider(api_key=None, base_url=None, timeout_s=5)
    assert p.is_configured() is False
    with pytest.raises(ProviderError) as ei:
        await p.complete(_req(model="claude-test"))
    assert ei.value.retryable is False
    assert "ANTHROPIC_API_KEY" in str(ei.value)


async def test_anthropic_configured_with_key_builds_client():
    p = AnthropicProvider(api_key="sk-ant-test", base_url="http://localhost:1", timeout_s=5, models=["m"])
    try:
        assert p.is_configured() is True
        assert p.suggested_models() == ["m"]
    finally:
        await p.aclose()


async def test_anthropic_success_joins_text_blocks():
    msgs = _FakeMessages(
        _message([_text("안녕"), SimpleNamespace(type="thinking", thinking="..."), _text("하세요")])
    )
    p = _anthropic_with(msgs)
    resp = await p.complete(_req(model="claude-test", temperature=0.9, extra={"effort": "low"}))
    assert resp.text == "안녕하세요"
    assert resp.input_tokens == 20 and resp.output_tokens == 7
    assert resp.finish_reason == "end_turn"
    assert resp.model == "claude-test"
    call = msgs.calls[0]
    assert call["system"] == "도우미"
    assert call["messages"] == [{"role": "user", "content": "안녕?"}]
    assert call["max_tokens"] == 64
    assert call["output_config"] == {"effort": "low"}
    assert "temperature" not in call  # 샘플링 파라미터는 보내지 않는다
    await p.aclose()
    assert p._client.closed is True


async def test_anthropic_no_system_and_missing_usage_fields():
    msgs = _FakeMessages(_message([_text("ok")], usage=SimpleNamespace()))
    p = _anthropic_with(msgs)
    resp = await p.complete(_req(model="claude-test", system=""))
    assert "system" not in msgs.calls[0]
    assert "output_config" not in msgs.calls[0]
    assert resp.input_tokens == 0 and resp.output_tokens == 0


async def test_anthropic_refusal_without_text_gets_placeholder():
    p = _anthropic_with(_FakeMessages(_message([], stop_reason="refusal")))
    resp = await p.complete(_req(model="claude-test"))
    assert resp.finish_reason == "refusal"
    assert "거절" in resp.text


async def test_anthropic_refusal_with_text_keeps_text():
    p = _anthropic_with(_FakeMessages(_message([_text("일부 답변")], stop_reason="refusal")))
    resp = await p.complete(_req(model="claude-test"))
    assert resp.text == "일부 답변"


def _anthropic_errors() -> list[tuple[Exception, bool, int | None]]:
    anthropic = pytest.importorskip("anthropic")
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")

    def resp(code: int) -> httpx.Response:
        return httpx.Response(code, request=req)

    try:
        return [
            (anthropic.RateLimitError("rate", response=resp(429), body=None), True, 429),
            (anthropic.InternalServerError("boom", response=resp(500), body=None), True, 500),
            (anthropic.APITimeoutError(request=req), True, None),
            (anthropic.APIConnectionError(request=req), True, None),
            (anthropic.BadRequestError("bad", response=resp(400), body=None), False, 400),
            (anthropic.AuthenticationError("auth", response=resp(401), body=None), False, 401),
            (anthropic.APIStatusError("overloaded", response=resp(529), body=None), True, 529),
            (anthropic.APIStatusError("conflict", response=resp(409), body=None), True, 409),
        ]
    except TypeError as exc:  # pragma: no cover - SDK 시그니처가 바뀐 경우
        pytest.skip(f"anthropic 예외를 생성할 수 없음: {exc}")


async def test_anthropic_error_mapping():
    for exc, retryable, status in _anthropic_errors():
        p = _anthropic_with(_FakeMessages(exc=exc))
        with pytest.raises(ProviderError) as ei:
            await p.complete(_req(model="claude-test"))
        assert ei.value.retryable is retryable, (type(exc).__name__, ei.value)
        assert ei.value.status_code == status, (type(exc).__name__, ei.value.status_code)
        assert ei.value.__cause__ is exc


# --------------------------------------------------------------------------- Mock
REFERENCE = (
    "환불은 수령 후 7일 이내에 신청할 수 있습니다. 마이페이지의 주문 내역에서 환불 버튼을 누르세요. "
    "환불 금액은 영업일 기준 3일 안에 결제 수단으로 돌아갑니다. 단순 변심의 경우 왕복 배송비가 차감됩니다."
)


def _mock_req(model: str, prompt: str, **kw: Any) -> CompletionRequest:
    hints = kw.pop("hints", {"expected_output": REFERENCE, "criteria": {"must_include": ["환불"]}})
    return CompletionRequest(model=model, prompt=prompt, system="당신은 상담원입니다.", hints=hints, **kw)


async def test_mock_is_deterministic():
    p = MockProvider(latency_scale=0)
    a = await p.complete(_mock_req("mock-medium", "질문 1"))
    b = await p.complete(_mock_req("mock-medium", "질문 1"))
    c = await p.complete(_mock_req("mock-medium", "질문 2"))
    assert a.text == b.text
    assert a.input_tokens == b.input_tokens and a.output_tokens == b.output_tokens
    assert a.finish_reason == "stop"
    # 다른 입력이면 (거의 항상) 다른 출력
    assert c.text and isinstance(c.text, str)


async def test_mock_quality_ordering():
    p = MockProvider(latency_scale=0)

    async def mean_sim(model: str) -> float:
        sims = []
        for i in range(40):
            r = await p.complete(_mock_req(model, f"케이스 {i}: 환불 방법?"))
            sims.append(bigram_f1(r.text, REFERENCE))
        return sum(sims) / len(sims)

    small = await mean_sim("mock-small")
    medium = await mean_sim("mock-medium")
    large = await mean_sim("mock-large")
    assert large > small
    assert large >= medium - 0.02


async def test_mock_max_tokens_truncation():
    p = MockProvider(latency_scale=0)
    full = await p.complete(_mock_req("mock-large", "q", max_tokens=4096))
    assert estimate_tokens(full.text) > 5
    cut = await p.complete(_mock_req("mock-large", "q", max_tokens=5))
    assert cut.finish_reason == "max_tokens"
    assert len(cut.text) < len(full.text)
    assert full.text.startswith(cut.text)


async def test_mock_error_rate():
    p = MockProvider(latency_scale=0)
    with pytest.raises(ProviderError) as ei:
        await p.complete(_mock_req("mock-small", "q", extra={"mock_error_rate": 1.0}))
    assert ei.value.retryable is True and ei.value.status_code == 503

    # 오류율 0.5 면 어떤 시도는 실패, 어떤 시도는 성공한다(시도 번호에 따라 결정적)
    outcomes = []
    for attempt in range(12):
        try:
            await p.complete(_mock_req("mock-small", "q", extra={"mock_error_rate": 0.5, "_attempt": attempt}))
            outcomes.append(True)
        except ProviderError:
            outcomes.append(False)
    assert any(outcomes) and not all(outcomes)
    # 같은 시도 번호는 같은 결과
    again = []
    for attempt in range(12):
        try:
            await p.complete(_mock_req("mock-small", "q", extra={"mock_error_rate": 0.5, "_attempt": attempt}))
            again.append(True)
        except ProviderError:
            again.append(False)
    assert outcomes == again


async def test_mock_json_and_generic_answers():
    p = MockProvider(latency_scale=0)
    ref = json.dumps({"name": "홍길동", "age": 30})
    r = await p.complete(
        CompletionRequest(model="mock-large", prompt="JSON 으로 추출", system="반드시 JSON 만 출력", hints={"expected_output": ref})
    )
    assert "홍길동" in r.text or "{" in r.text

    g = await p.complete(CompletionRequest(model="mock-small", prompt="자유 질문\n마지막 줄"))
    assert "마지막 줄" in g.text

    # 모르는 모델도 해시 기반 프로필로 동작
    u = await p.complete(_mock_req("custom-model-x", "q"))
    assert u.text and u.model == "custom-model-x"


def test_prompt_quality_bonus_caps_and_system_length():
    assert prompt_quality_bonus("", "") == 0
    many = " ".join(["근거", "간결", "정확", "단계", "반드시", "형식", "json", "예시", "모르면", "핵심"])
    assert prompt_quality_bonus("", many) == pytest.approx(0.18)
    assert prompt_quality_bonus("가" * 80, "") == pytest.approx(0.03)


def test_registry_unknown_and_listing():
    from app.providers import registry

    with pytest.raises(ValueError):
        registry.get_provider("nope")
    names = [p["name"] for p in registry.list_providers()]
    assert names[:1] == ["mock"] and {"openai", "anthropic", "ollama"} <= set(names)
    fresh = registry.get_provider("mock", latency_scale=0.0)
    assert isinstance(fresh, MockProvider) and fresh.latency_scale == 0.0
    assert registry.get_provider(" MOCK ") is registry.get_provider("mock")

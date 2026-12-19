"""집계·가격·프로바이더 레지스트리 테스트."""

from __future__ import annotations

import asyncio

import pytest

from app.providers import registry
from app.providers.base import CompletionRequest
from app.services.aggregation import percentile, summarize
from app.services.pricing import cost_usd, pricing_table


def _result(score, passed, *, status="ok", latency=100.0, tags=None, scores=None, cost=0.001):
    return {
        "status": status,
        "overall_score": score,
        "passed": passed,
        "latency_ms": latency,
        "input_tokens": 10,
        "output_tokens": 20,
        "cost_usd": cost,
        "scores": scores or {},
        "tags": tags or [],
    }


def test_percentile():
    assert percentile([], 50) is None
    assert percentile([5], 95) == 5
    assert percentile([1, 2, 3, 4], 50) == pytest.approx(2.5)
    assert percentile([0, 10], 25) == pytest.approx(2.5)


def test_summarize_empty():
    s = summarize([], ["exact"])
    assert s["overall"]["n"] == 0
    assert s["overall"]["mean"] is None
    assert s["overall"]["pass_rate"] == 0.0
    assert s["scorers"]["exact"]["n"] == 0
    assert len(s["histogram"]) == 10
    assert all(b["count"] == 0 for b in s["histogram"])
    assert s["latency"]["max"] is None
    assert s["cost_usd"] == 0
    assert s["by_tag"] == {}


def test_summarize_basic():
    results = [
        _result(1.0, True, latency=100, tags=["환불"],
                scores={"exact": {"type": "exact_match", "score": 1.0, "passed": True, "skipped": False}}),
        _result(0.5, False, latency=200, tags=["환불", "배송"],
                scores={"exact": {"type": "exact_match", "score": 0.0, "passed": False, "skipped": False}}),
        _result(0.25, False, latency=300,
                scores={"exact": {"type": "exact_match", "score": None, "passed": False, "skipped": True}}),
        _result(None, False, status="error", latency=None, cost=0.0),
    ]
    s = summarize(results, ["exact"])
    o = s["overall"]
    assert o["n"] == 4 and o["passed"] == 1 and o["errors"] == 1 and o["failed"] == 2
    assert o["pass_rate"] == 0.25
    assert o["mean"] == round((1.0 + 0.5 + 0.25) / 3, 4)
    assert o["median"] == 0.5
    sc = s["scorers"]["exact"]
    assert sc["type"] == "exact_match" and sc["n"] == 2 and sc["skipped"] == 1
    assert sc["mean"] == 0.5 and sc["pass_rate"] == 0.25
    assert s["latency"]["max"] == 300 and s["latency"]["p50"] == 200
    assert s["tokens"] == {"input": 40, "output": 80}
    assert s["cost_usd"] == pytest.approx(0.003)
    hist = {b["bin"]: b["count"] for b in s["histogram"]}
    assert hist["0.9–1.0"] == 1 and hist["0.5–0.6"] == 1 and hist["0.2–0.3"] == 1
    assert s["by_tag"]["환불"] == {"mean": 0.75, "pass_rate": 0.5, "n": 2}
    assert s["by_tag"]["배송"]["n"] == 1


def test_pricing():
    assert cost_usd("gpt-4o", 1_000_000, 1_000_000) == pytest.approx(12.5)
    assert cost_usd("mock-small", 1000, 500) == pytest.approx((1000 * 0.1 + 500 * 0.4) / 1e6)
    assert cost_usd("unknown-model", 1000, 1000) == 0
    assert cost_usd("mock-judge", 1000, 1000) == 0
    table = pricing_table()
    assert table["claude-sonnet-5-5"] == {"input": 2.0, "output": 10.0}


def test_registry_list_and_unknown():
    registry.reset()
    names = [p["name"] for p in registry.list_providers()]
    assert names == ["mock", "openai", "ollama", "anthropic"]
    mock = next(p for p in registry.list_providers() if p["name"] == "mock")
    assert mock["configured"] is True and mock["models"]
    with pytest.raises(ValueError):
        registry.get_provider("nope")
    assert registry.get_provider("mock") is registry.get_provider("mock")
    asyncio.run(registry.close_all())


def test_registry_mock_completes():
    registry.reset()
    provider = registry.get_provider("mock", latency_scale=0)
    model = provider.suggested_models()[0]
    req = CompletionRequest(
        model=model,
        prompt="환불 규정을 알려주세요.",
        hints={"expected_output": "환불은 7일 이내 가능합니다."},
    )
    resp = asyncio.run(provider.complete(req))
    assert isinstance(resp.text, str) and resp.text
    assert resp.output_tokens >= 0

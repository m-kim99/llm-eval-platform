"""모델별 토큰 가격(USD / 1M 토큰)과 비용 계산."""

from __future__ import annotations

from app.config import get_settings

# 기본 가격표: 모델명 → (입력, 출력) USD per 1M tokens
DEFAULT_PRICING: dict[str, tuple[float, float]] = {
    "mock-small": (0.1, 0.4),
    "mock-medium": (0.5, 1.5),
    "mock-large": (2.0, 8.0),
    "mock-judge": (0.0, 0.0),
    "gpt-4o-mini": (0.15, 0.6),
    "gpt-4o": (2.5, 10.0),
    "gpt-4.1-mini": (0.4, 1.6),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.1, 0.5),
}


def pricing_table() -> dict[str, dict[str, float]]:
    """설정의 덮어쓰기까지 반영한 가격표."""
    table = dict(DEFAULT_PRICING)
    table.update(get_settings().pricing_overrides())
    return {m: {"input": float(i), "output": float(o)} for m, (i, o) in table.items()}


def cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    """토큰 사용량으로 비용(USD)을 계산한다. 모르는 모델은 0."""
    table = pricing_table()
    price = table.get(model)
    if price is None:
        return 0.0
    cost = (max(0, input_tokens or 0) * price["input"] + max(0, output_tokens or 0) * price["output"]) / 1_000_000
    return round(cost, 8)

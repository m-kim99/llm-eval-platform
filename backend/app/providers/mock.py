"""API 키 없이 동작하는 결정적(deterministic) 시뮬레이션 모델.

정답(reference)을 바탕으로 "모델 크기"와 "프롬프트 품질"에 따라 답변을 일부러 망가뜨려
현실적인 점수 분포를 만든다. 같은 입력이면 항상 같은 출력이 나오므로 테스트와 데모에 적합하다.

- 모델 크기: mock-small < mock-medium < mock-large (기본 품질이 다름)
- 프롬프트 품질: 시스템/템플릿에 '근거', '간결', 'JSON', '단계' 같은 명확한 지시가 많을수록 품질 가산
- 실패 흉내: 문장 누락, 핵심어 치환, 사족 추가, JSON 을 설명문/코드블록으로 감싸기, 필드 값 오류
- params.mock_error_rate 로 일시적 오류(재시도 대상)를 주입할 수 있다.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import random
import re
import time
from typing import Any

from .base import CompletionRequest, CompletionResponse, LLMProvider, ProviderError, estimate_tokens

MODEL_PROFILES: dict[str, dict[str, float]] = {
    "mock-small": {"quality": 0.50, "latency_ms": 250, "verbosity": 0.7},
    "mock-medium": {"quality": 0.68, "latency_ms": 520, "verbosity": 0.4},
    "mock-large": {"quality": 0.84, "latency_ms": 950, "verbosity": 0.15},
}

PROMPT_SIGNALS = (
    "근거",
    "간결",
    "정확",
    "단계",
    "반드시",
    "형식",
    "json",
    "예시",
    "모르면",
    "핵심",
    "concise",
    "step",
    "only",
)

FILLERS = (
    "참고로 이 내용은 상황에 따라 달라질 수 있습니다.",
    "추가로 궁금한 점이 있으면 언제든지 문의해 주세요.",
    "일반적으로 많은 분들이 이 부분을 헷갈려 하십니다.",
    "자세한 사항은 담당 부서에 확인하시는 것이 좋습니다.",
)
HALLUCINATIONS = (
    "이 정책은 2019년에 처음 도입되었습니다.",
    "주말에는 처리 시간이 2배로 늘어납니다.",
    "VIP 고객은 별도 수수료가 면제됩니다.",
    "해당 기능은 모바일 앱에서만 사용할 수 있습니다.",
)
SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?。])\s+|\n+")


def _profile(model: str) -> dict[str, float]:
    if model in MODEL_PROFILES:
        return MODEL_PROFILES[model]
    digest = int(hashlib.sha256(model.encode()).hexdigest(), 16)
    return {"quality": 0.55 + (digest % 25) / 100, "latency_ms": 300 + digest % 700, "verbosity": 0.4}


def prompt_quality_bonus(system: str, prompt_template: str) -> float:
    text = f"{system}\n{prompt_template}".lower()
    hits = sum(1 for signal in PROMPT_SIGNALS if signal in text)
    bonus = min(hits * 0.035, 0.18)
    if len(system.strip()) >= 80:
        bonus += 0.03
    return bonus


def _seed(*parts: Any) -> int:
    raw = "\x1f".join(json.dumps(p, ensure_ascii=False, sort_keys=True, default=str) for p in parts)
    return int(hashlib.sha256(raw.encode()).hexdigest()[:16], 16)


def _try_json(text: str | None) -> Any:
    if not text:
        return None
    try:
        value = json.loads(text)
    except (ValueError, TypeError):
        return None
    return value if isinstance(value, dict) else None


class MockProvider(LLMProvider):
    name = "mock"
    label = "Mock (키 불필요)"
    description = "정답을 바탕으로 답변을 시뮬레이션하는 오프라인 모델. 데모·테스트용."

    def __init__(self, latency_scale: float = 1.0):
        self.latency_scale = latency_scale

    def suggested_models(self) -> list[str]:
        return list(MODEL_PROFILES)

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        started = time.perf_counter()
        hints = request.hints or {}
        reference: str | None = hints.get("expected_output")
        criteria: dict[str, Any] = hints.get("criteria") or {}
        template_text = hints.get("template", request.prompt)
        profile = _profile(request.model)
        rng = random.Random(_seed(request.model, request.system, template_text, request.prompt))

        error_rate = float(request.extra.get("mock_error_rate", 0) or 0)
        attempt = int(request.extra.get("_attempt", 0))
        if error_rate and random.Random(_seed("err", request.prompt, attempt)).random() < error_rate:
            raise ProviderError("mock: 일시적인 서버 오류(503) 시뮬레이션", retryable=True, status_code=503)

        quality = profile["quality"] + prompt_quality_bonus(request.system, template_text)
        quality = max(0.05, min(0.98, quality + rng.gauss(0, 0.07)))
        wants_json = "json" in f"{request.system}\n{template_text}".lower()

        ref_json = _try_json(reference)
        if ref_json is not None:
            text = self._json_answer(ref_json, quality, wants_json, rng)
        elif reference:
            text = self._text_answer(reference, criteria, quality, profile["verbosity"], rng)
        else:
            text = self._generic_answer(request.prompt, rng)

        if request.max_tokens and estimate_tokens(text) > request.max_tokens:
            # 실제 모델처럼 max_tokens 에서 잘린다
            ratio = request.max_tokens / max(estimate_tokens(text), 1)
            text = text[: max(1, int(len(text) * ratio))]
            finish = "max_tokens"
        else:
            finish = "stop"

        out_tokens = estimate_tokens(text)
        in_tokens = estimate_tokens(request.system) + estimate_tokens(request.prompt)
        simulated_ms = profile["latency_ms"] * rng.uniform(0.7, 1.4) + out_tokens * 4
        if self.latency_scale > 0:
            await asyncio.sleep(simulated_ms * self.latency_scale / 1000)
        elapsed = (time.perf_counter() - started) * 1000
        return CompletionResponse(
            text=text,
            input_tokens=in_tokens,
            output_tokens=out_tokens,
            latency_ms=max(simulated_ms, elapsed),
            finish_reason=finish,
            model=request.model,
        )

    # ---- 생성 전략 -------------------------------------------------------

    @staticmethod
    def _text_answer(
        reference: str, criteria: dict[str, Any], quality: float, verbosity: float, rng: random.Random
    ) -> str:
        sentences = [s.strip() for s in SENTENCE_SPLIT_RE.split(reference) if s.strip()]
        kept = [s for s in sentences if rng.random() < quality + 0.12] or sentences[:1]

        # 핵심어를 모호한 표현으로 바꾸는 실수
        for keyword in criteria.get("must_include", []) or []:
            if rng.random() > quality + 0.15:
                kept = [s.replace(keyword, "관련 사항") for s in kept]

        if rng.random() > quality + 0.2:
            kept.insert(rng.randrange(len(kept) + 1), rng.choice(HALLUCINATIONS))
        if rng.random() < verbosity * (1.1 - quality):
            kept.append(rng.choice(FILLERS))
        if rng.random() < verbosity * 0.5:
            kept.insert(0, "좋은 질문입니다!")
        for forbidden in criteria.get("must_not_include", []) or []:
            if rng.random() > quality + 0.25:
                kept.append(f"{forbidden} 관련 내용도 참고하세요.")
        return " ".join(kept)

    @staticmethod
    def _json_answer(ref: dict[str, Any], quality: float, wants_json: bool, rng: random.Random) -> str:
        if not wants_json and rng.random() > quality * 0.6:
            parts = [f"{k}: {v}" for k, v in ref.items()]
            return "추출 결과는 다음과 같습니다. " + ", ".join(parts)

        produced: dict[str, Any] = {}
        for key, value in ref.items():
            roll = rng.random()
            if roll < quality + 0.15:
                produced[key] = value
            elif roll < quality + 0.3:
                continue  # 필드 누락
            else:
                produced[key] = None if not isinstance(value, str) else value[: max(1, len(value) // 2)]
        body = json.dumps(produced, ensure_ascii=False)
        wrap = rng.random()
        if wrap > quality + (0.25 if wants_json else 0):
            return f"```json\n{body}\n```"
        if wrap > quality + 0.15:
            return f"요청하신 정보를 추출했습니다.\n{body}"
        return body

    @staticmethod
    def _generic_answer(prompt: str, rng: random.Random) -> str:
        snippet = prompt.strip().splitlines()[-1][:80] if prompt.strip() else "요청"
        return f"'{snippet}'에 대한 답변입니다. " + rng.choice(FILLERS)

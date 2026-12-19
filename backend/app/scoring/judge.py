"""LLM-as-a-judge 채점기. mock 은 결정적 휴리스틱, 그 외는 실제 모델에 채점을 요청한다."""

from __future__ import annotations

import json
import re
from typing import Any

from .base import ScoreContext, ScoreResult, as_list, bigram_f1, extract_json, normalize, strip_punct

DEFAULT_RUBRIC = (
    "1점: 질문과 무관하거나 사실과 다름\n"
    "2점: 일부 관련 있으나 핵심이 빠지거나 오류가 많음\n"
    "3점: 대체로 맞지만 누락·군더더기가 있음\n"
    "4점: 정확하고 유용하며 사소한 아쉬움만 있음\n"
    "5점: 정확하고 완전하며 간결함"
)

FILLER_MARKERS = (
    "참고로",
    "추가로 궁금한",
    "일반적으로 많은 분들",
    "담당 부서에 확인",
    "언제든지 문의",
)

JUDGE_SYSTEM = "당신은 LLM 답변을 엄격하고 공정하게 평가하는 채점관입니다. 반드시 JSON 한 개만 출력하세요."


def _rubric(ctx: ScoreContext) -> str:
    return str(ctx.params.get("rubric") or (ctx.criteria or {}).get("rubric") or DEFAULT_RUBRIC)


def _hit(keyword: str, output: str) -> bool:
    kw = strip_punct(keyword)
    return bool(kw) and (normalize(keyword) in normalize(output) or kw in strip_punct(output))


def heuristic_judge(ctx: ScoreContext) -> ScoreResult:
    """API 키 없이 동작하는 결정적 휴리스틱 채점."""
    output = ctx.output or ""
    notes: list[str] = []
    parts: list[float] = []
    details: dict[str, Any] = {"judge": "mock"}

    if ctx.expected and str(ctx.expected).strip():
        sim = bigram_f1(output, ctx.expected)
        parts.append(sim)
        details["similarity"] = round(sim, 3)
        notes.append(f"기대 답변과의 유사도 {sim:.2f}")

    must = as_list((ctx.criteria or {}).get("must_include"))
    if must:
        found = [k for k in must if _hit(k, output)]
        cov = len(found) / len(must)
        parts.append(cov)
        details["coverage"] = round(cov, 3)
        missing = [k for k in must if k not in found]
        notes.append(f"필수 포함어 {len(found)}/{len(must)}개" + (f" (누락: {', '.join(missing)})" if missing else ""))

    base = sum(parts) / len(parts) if parts else (0.6 if output.strip() else 0.0)
    if not parts:
        notes.append("비교 기준이 없어 기본 점수 적용" if output.strip() else "답변이 비어 있음")

    penalty = 0.0
    banned = as_list((ctx.criteria or {}).get("must_not_include"))
    hits = [k for k in banned if _hit(k, output)]
    if hits:
        penalty += 0.25 * len(hits)
        notes.append(f"금지어 포함: {', '.join(hits)}")
    fillers = [f for f in FILLER_MARKERS if f in output]
    if fillers:
        penalty += 0.05 * len(fillers)
        notes.append(f"군더더기 문장 {len(fillers)}개")
    if ctx.expected and len(output.strip()) > 3 * max(1, len(str(ctx.expected).strip())):
        penalty += 0.15
        notes.append("기대 답변 대비 3배 이상 장황함")

    quality = max(0.0, min(1.0, base - penalty))
    raw = int(round(1 + quality * 4))
    raw = max(1, min(5, raw))
    details.update(raw_score=raw, penalty=round(penalty, 3))
    reason = f"[모의 채점관] {raw}/5점 — " + "; ".join(notes)
    return ScoreResult((raw - 1) / 4, reason, details=details)


def build_judge_prompt(ctx: ScoreContext) -> str:
    inputs = json.dumps(ctx.inputs or {}, ensure_ascii=False, indent=2)
    reference = ctx.expected if ctx.expected else "(없음)"
    return (
        "다음 질문에 대한 AI 답변을 평가 기준에 따라 1~5점으로 채점하세요.\n\n"
        f"## 질문/프롬프트\n{ctx.prompt}\n\n"
        f"## 입력 변수\n{inputs}\n\n"
        f"## 참고 정답\n{reference}\n\n"
        f"## 평가 대상 답변\n{ctx.output}\n\n"
        f"## 평가 기준\n{_rubric(ctx)}\n\n"
        '다음 JSON 형식으로만 답하세요: {"score": 1~5 정수, "reasoning": "한국어로 간단한 근거"}'
    )


_SCORE_RE = re.compile(r'"?score"?\s*[:=]\s*"?([1-5](?:\.\d+)?)')
_LOOSE_RE = re.compile(r"([1-5])\s*(?:점|/\s*5)")


def parse_judge_response(text: str) -> tuple[float, str]:
    value, _ = extract_json(text)
    if isinstance(value, dict) and "score" in value:
        try:
            s = float(value["score"])
            return s, str(value.get("reasoning") or value.get("reason") or "")
        except (TypeError, ValueError):
            pass
    m = _SCORE_RE.search(text or "") or _LOOSE_RE.search(text or "")
    if m:
        return float(m.group(1)), (text or "").strip()[:500]
    raise ValueError(f"채점 응답에서 점수를 찾을 수 없음: {(text or '')[:120]}")


async def llm_judge(ctx: ScoreContext) -> ScoreResult:
    judge = ctx.judge or {}
    provider_name = judge.get("provider") or "mock"
    if provider_name == "mock":
        return heuristic_judge(ctx)

    from app.providers.base import CompletionRequest
    from app.providers.registry import get_provider

    provider = get_provider(provider_name)
    req = CompletionRequest(
        model=judge.get("model") or "",
        prompt=build_judge_prompt(ctx),
        system=JUDGE_SYSTEM,
        max_tokens=512,
        temperature=0.0,
        hints={"judge": True, "expected": ctx.expected, "criteria": ctx.criteria},
    )
    resp = await provider.complete(req)
    raw, reasoning = parse_judge_response(resp.text)
    raw = max(1.0, min(5.0, raw))
    return ScoreResult(
        (raw - 1) / 4,
        f"[{provider_name}] {raw:g}/5점 — {reasoning}",
        details={"judge": provider_name, "model": judge.get("model"), "raw_score": raw,
                 "input_tokens": resp.input_tokens, "output_tokens": resp.output_tokens},
    )

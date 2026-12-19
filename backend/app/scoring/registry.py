"""채점기 레지스트리: 메타데이터 목록, 스펙 검증, 케이스 채점, 종합 점수."""

from __future__ import annotations

import inspect
from typing import Any, Awaitable, Callable

from . import rules
from .base import ScoreContext, ScoreResult, to_bool, to_float
from .judge import llm_judge

Scorer = Callable[[ScoreContext], ScoreResult | Awaitable[ScoreResult]]


def _p(name: str, type_: str, label: str, default: Any = None) -> dict[str, Any]:
    return {"name": name, "type": type_, "label": label, "default": default}


SCORERS: dict[str, dict[str, Any]] = {
    "exact_match": {
        "fn": rules.exact_match, "label": "정확히 일치",
        "description": "공백·대소문자를 정규화한 뒤 기대 답변과 완전히 같은지 확인합니다.",
        "default_threshold": 1.0, "params": [],
    },
    "contains": {
        "fn": rules.contains, "label": "키워드 포함",
        "description": "지정한 키워드(또는 케이스의 필수 포함어)가 답변에 들어 있는지 확인합니다.",
        "default_threshold": 1.0,
        "params": [_p("keywords", "list", "키워드 목록", []), _p("mode", "string", "모드(all/any)", "all"),
                   _p("use_criteria", "boolean", "케이스 기준(must_include)도 사용", False)],
    },
    "not_contains": {
        "fn": rules.not_contains, "label": "금지어 미포함",
        "description": "금지어(또는 케이스의 must_not_include)가 답변에 없어야 통과합니다.",
        "default_threshold": 1.0,
        "params": [_p("keywords", "list", "금지어 목록", []),
                   _p("use_criteria", "boolean", "케이스 기준(must_not_include)도 사용", False)],
    },
    "regex": {
        "fn": rules.regex, "label": "정규식",
        "description": "답변이 정규식 패턴과 일치하는지 확인합니다.",
        "default_threshold": 1.0,
        "params": [_p("pattern", "string", "패턴", ""), _p("ignore_case", "boolean", "대소문자 무시", True)],
    },
    "json_valid": {
        "fn": rules.json_valid, "label": "JSON 형식",
        "description": "답변이 순수 JSON 인지 확인합니다. 코드블록/설명문 속 JSON 은 0.5점.",
        "default_threshold": 1.0,
        "params": [_p("required_keys", "list", "필수 키", [])],
    },
    "json_match": {
        "fn": rules.json_match, "label": "JSON 필드 일치",
        "description": "출력 JSON 의 필드 값을 기대 JSON 과 비교해 일치 비율을 계산합니다.",
        "default_threshold": 0.75,
        "params": [_p("keys", "list", "비교할 키(비우면 전체)", [])],
    },
    "length": {
        "fn": rules.length, "label": "길이 제한",
        "description": "답변 글자 수가 범위 안이면 1점, 벗어나면 선형 감점합니다.",
        "default_threshold": 1.0,
        "params": [_p("min_chars", "number", "최소 글자 수", None), _p("max_chars", "number", "최대 글자 수", None)],
    },
    "similarity": {
        "fn": rules.similarity, "label": "문자 유사도",
        "description": "공백·구두점을 무시한 문자 바이그램 F1 로 기대 답변과의 유사도를 계산합니다.",
        "default_threshold": 0.5, "params": [],
    },
    "rouge_l": {
        "fn": rules.rouge_l, "label": "ROUGE-L",
        "description": "단어 단위 최장 공통 부분수열(LCS) F1 점수입니다.",
        "default_threshold": 0.3, "params": [],
    },
    "llm_judge": {
        "fn": llm_judge, "label": "LLM 채점관",
        "description": "채점 모델이 루브릭에 따라 1~5점으로 평가합니다(0~1로 정규화).",
        "default_threshold": 0.6,
        "params": [_p("rubric", "text", "평가 루브릭", "")],
    },
}


def list_scorers() -> list[dict[str, Any]]:
    return [
        {"type": t, "label": m["label"], "description": m["description"],
         "default_threshold": float(m["default_threshold"]), "params": [dict(p) for p in m["params"]]}
        for t, m in SCORERS.items()
    ]


def validate_specs(specs: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """스펙을 정규화한다. 알 수 없는 타입이면 ValueError."""
    out: list[dict[str, Any]] = []
    used: set[str] = set()
    for raw in specs or []:
        if isinstance(raw, str):
            raw = {"type": raw}
        if not isinstance(raw, dict):
            raise ValueError(f"채점기 스펙 형식이 잘못되었습니다: {raw!r}")
        type_ = str(raw.get("type") or "").strip().lower()
        if type_ not in SCORERS:
            raise ValueError(f"알 수 없는 채점기 유형: {raw.get('type')!r}")
        base_name = str(raw.get("name") or type_).strip() or type_
        name, i = base_name, 2
        while name in used:
            name = f"{base_name}_{i}"
            i += 1
        used.add(name)
        weight = to_float(raw.get("weight"), 1.0)
        threshold = to_float(raw.get("threshold"), SCORERS[type_]["default_threshold"])
        params = raw.get("params") or {}
        if not isinstance(params, dict):
            raise ValueError(f"{name}: params 는 객체여야 합니다")
        out.append({
            "type": type_, "name": name,
            "weight": max(0.0, float(weight if weight is not None else 1.0)),
            "threshold": float(threshold),
            "required": to_bool(raw.get("required", False)),
            "params": dict(params),
        })
    return out


async def score_case(
    specs: list[dict[str, Any]],
    *,
    output: str,
    expected: str | None,
    inputs: dict[str, Any],
    criteria: dict[str, Any],
    prompt: str,
    judge: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    results: dict[str, dict[str, Any]] = {}
    for spec in validate_specs(specs):
        ctx = ScoreContext(
            output=output or "", expected=expected, inputs=inputs or {}, criteria=criteria or {},
            prompt=prompt or "", judge=judge or {}, params=spec["params"],
        )
        try:
            res = SCORERS[spec["type"]]["fn"](ctx)
            if inspect.isawaitable(res):
                res = await res
        except Exception as exc:  # noqa: BLE001 - 채점 실패는 건너뜀 처리
            res = ScoreResult(None, f"채점 오류: {exc}", skipped=True, details={"error": type(exc).__name__})
        score = None if res.skipped or res.score is None else max(0.0, min(1.0, float(res.score)))
        skipped = res.skipped or score is None
        results[spec["name"]] = {
            "type": spec["type"],
            "score": None if skipped else round(score, 4),
            "passed": (not skipped) and score >= spec["threshold"] - 1e-9,
            "reason": res.reason,
            "skipped": skipped,
            "weight": spec["weight"],
            "required": spec["required"],
            "threshold": spec["threshold"],
            "details": res.details,
        }
    return results


def combine(scores: dict[str, dict[str, Any]], pass_threshold: float) -> tuple[float | None, bool]:
    total_w = 0.0
    acc = 0.0
    required_failed = False
    for s in scores.values():
        if s.get("skipped") or s.get("score") is None:
            continue
        w = float(s.get("weight", 1.0) or 0.0)
        acc += w * float(s["score"])
        total_w += w
        if s.get("required") and not s.get("passed"):
            required_failed = True
    if total_w <= 0:
        return None, False
    overall = round(acc / total_w, 4)
    return overall, overall >= pass_threshold - 1e-9 and not required_failed

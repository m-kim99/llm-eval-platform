"""실행 결과 집계: 점수 통계, 채점기별 통계, 지연/토큰/비용, 히스토그램, 태그별 통계."""

from __future__ import annotations

import math
from collections.abc import Iterable
from typing import Any


def _r(value: float | None) -> float | None:
    """소수점 4자리 반올림(None 유지)."""
    if value is None:
        return None
    return round(float(value), 4)


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def percentile(values: Iterable[float], q: float) -> float | None:
    """선형 보간 백분위수. q 는 0~100. 값이 없으면 None."""
    data = sorted(float(v) for v in values if v is not None)
    if not data:
        return None
    if len(data) == 1:
        return data[0]
    q = min(100.0, max(0.0, float(q)))
    pos = (len(data) - 1) * q / 100.0
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return data[lo]
    return data[lo] + (data[hi] - data[lo]) * (pos - lo)


def _histogram(scores: list[float]) -> list[dict[str, Any]]:
    """0~1 점수를 10개 구간으로 센다(1.0 은 마지막 구간)."""
    counts = [0] * 10
    for s in scores:
        idx = min(9, max(0, int(math.floor(float(s) * 10 + 1e-9))))
        counts[idx] += 1
    return [{"bin": f"{i / 10:.1f}–{(i + 1) / 10:.1f}", "count": counts[i]} for i in range(10)]


def summarize(results: list[dict], scorer_names: list[str]) -> dict:
    """케이스 결과 목록을 대시보드용 요약으로 집계한다."""
    results = results or []
    n = len(results)

    overall_scores = [float(r["overall_score"]) for r in results if r.get("overall_score") is not None]
    passed = sum(1 for r in results if r.get("passed"))
    errors = sum(1 for r in results if r.get("status") == "error")
    failed = n - passed - errors if n else 0
    failed = max(0, failed)

    overall = {
        "mean": _r(_mean(overall_scores)),
        "median": _r(percentile(overall_scores, 50)),
        "p25": _r(percentile(overall_scores, 25)),
        "p75": _r(percentile(overall_scores, 75)),
        "pass_rate": _r(passed / n) if n else 0.0,
        "passed": passed,
        "failed": failed,
        "errors": errors,
        "n": n,
    }

    # 채점기별 통계
    scorers: dict[str, dict[str, Any]] = {}
    for name in scorer_names or []:
        vals: list[float] = []
        s_passed = 0
        skipped = 0
        stype: str | None = None
        for r in results:
            entry = (r.get("scores") or {}).get(name)
            if not entry:
                continue
            stype = stype or entry.get("type")
            if entry.get("skipped"):
                skipped += 1
                continue
            if entry.get("score") is not None:
                vals.append(float(entry["score"]))
            if entry.get("passed"):
                s_passed += 1
        scorers[name] = {
            "type": stype,
            "mean": _r(_mean(vals)),
            "pass_rate": _r(s_passed / n) if n else 0.0,
            "n": len(vals),
            "skipped": skipped,
        }

    # 지연 시간(오류 포함, 값이 있는 것만)
    latencies = [float(r["latency_ms"]) for r in results if r.get("latency_ms") is not None]
    latency = {
        "mean": _r(_mean(latencies)),
        "p50": _r(percentile(latencies, 50)),
        "p95": _r(percentile(latencies, 95)),
        "max": _r(max(latencies)) if latencies else None,
    }

    tokens = {
        "input": int(sum(int(r.get("input_tokens") or 0) for r in results)),
        "output": int(sum(int(r.get("output_tokens") or 0) for r in results)),
    }
    total_cost = round(sum(float(r.get("cost_usd") or 0.0) for r in results), 6)

    # 태그별 통계
    tag_groups: dict[str, list[dict]] = {}
    for r in results:
        for tag in r.get("tags") or []:
            tag_groups.setdefault(str(tag), []).append(r)
    by_tag: dict[str, dict[str, Any]] = {}
    for tag in sorted(tag_groups):
        group = tag_groups[tag]
        g_scores = [float(r["overall_score"]) for r in group if r.get("overall_score") is not None]
        by_tag[tag] = {
            "mean": _r(_mean(g_scores)),
            "pass_rate": _r(sum(1 for r in group if r.get("passed")) / len(group)),
            "n": len(group),
        }

    return {
        "overall": overall,
        "scorers": scorers,
        "latency": latency,
        "tokens": tokens,
        "cost_usd": total_cost,
        "histogram": _histogram(overall_scores),
        "by_tag": by_tag,
    }

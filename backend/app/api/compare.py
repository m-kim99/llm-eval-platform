"""실행(Run) 간 결과 비교 API."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.db import get_db
from app.models import Run, RunResult

router = APIRouter(tags=["compare"])

TIE_EPSILON = 0.02
MIN_RUNS = 2
MAX_RUNS = 6


def _parse_ids(raw: str) -> list[int]:
    parts = [p.strip() for p in (raw or "").split(",") if p.strip()]
    try:
        ids = [int(p) for p in parts]
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="run_ids 는 쉼표로 구분된 정수여야 합니다.") from exc
    # 중복 제거 (순서 유지)
    seen: set[int] = set()
    unique = [i for i in ids if not (i in seen or seen.add(i))]
    if not (MIN_RUNS <= len(unique) <= MAX_RUNS):
        raise HTTPException(
            status_code=422,
            detail=f"비교할 실행은 {MIN_RUNS}개 이상 {MAX_RUNS}개 이하로 지정해야 합니다.",
        )
    return unique


def _case_key(result: RunResult) -> str:
    if result.test_case_id is not None:
        return f"tc:{result.test_case_id}"
    inputs = (result.case_snapshot or {}).get("inputs", {})
    try:
        return "in:" + json.dumps(inputs, sort_keys=True, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return "in:" + repr(inputs)


def _cell(result: RunResult) -> dict[str, Any]:
    scores = {}
    for name, val in (result.scores or {}).items():
        scores[name] = val.get("score") if isinstance(val, dict) else val
    return {
        "run_id": result.run_id,
        "result_id": result.id,
        "overall_score": result.overall_score,
        "passed": bool(result.passed),
        "output": result.output,
        "scores": scores,
        "latency_ms": result.latency_ms,
        "status": result.status,
    }


@router.get("/compare")
def compare_runs(
    run_ids: str = Query(..., description="쉼표로 구분된 실행 ID (2~6개, 첫 번째가 기준)"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from app.services.serializers import serialize_run

    ids = _parse_ids(run_ids)
    rows = db.scalars(
        select(Run).where(Run.id.in_(ids)).options(selectinload(Run.results))
    ).all()
    by_id = {r.id: r for r in rows}
    missing = [i for i in ids if i not in by_id]
    if missing:
        raise HTTPException(
            status_code=404,
            detail=f"실행을 찾을 수 없습니다: {', '.join(map(str, missing))}",
        )
    runs = [by_id[i] for i in ids]
    baseline = runs[0]

    # 채점기 이름 합집합 (순서 유지)
    scorer_names: list[str] = []
    for run in runs:
        names: list[str] = list(((run.summary or {}).get("scorers") or {}).keys())
        for res in run.results:
            names.extend((res.scores or {}).keys())
        for n in names:
            if n not in scorer_names:
                scorer_names.append(n)

    # 실행별 케이스 인덱스
    indexed: list[dict[str, RunResult]] = []
    for run in runs:
        idx: dict[str, RunResult] = {}
        for res in sorted(run.results, key=lambda r: (r.position, r.id)):
            idx.setdefault(_case_key(res), res)
        indexed.append(idx)

    # 케이스 순서: 기준 실행 순서 → 이후 다른 실행에만 있는 케이스
    order: list[str] = []
    rep: dict[str, RunResult] = {}
    for idx in indexed:
        for key, res in idx.items():
            if key not in rep:
                rep[key] = res
                order.append(key)

    cases: list[dict[str, Any]] = []
    for key in order:
        r0 = rep[key]
        snap = r0.case_snapshot or {}
        cells: list[dict[str, Any] | None] = []
        for idx in indexed:
            res = idx.get(key)
            cells.append(_cell(res) if res is not None else None)

        base_cell = cells[0]
        last_cell = cells[-1]
        delta = None
        if (
            base_cell is not None
            and last_cell is not None
            and base_cell["overall_score"] is not None
            and last_cell["overall_score"] is not None
        ):
            delta = round(last_cell["overall_score"] - base_cell["overall_score"], 4)
        regression = bool(
            base_cell is not None
            and base_cell["passed"]
            and any(c is not None and not c["passed"] for c in cells[1:])
        )
        cases.append(
            {
                "key": key,
                "test_case_id": r0.test_case_id,
                "inputs": snap.get("inputs", {}),
                "expected_output": snap.get("expected_output"),
                "tags": snap.get("tags", []),
                "cells": cells,
                "delta": delta,
                "regression": regression,
            }
        )

    # 기준 대비 승/무/패
    win_loss: list[dict[str, Any]] = []
    base_idx = indexed[0]
    for run, idx in zip(runs[1:], indexed[1:], strict=True):
        wins = ties = losses = 0
        for key, base_res in base_idx.items():
            other = idx.get(key)
            if other is None:
                continue
            a = base_res.overall_score
            b = other.overall_score
            if a is None and b is None:
                continue
            a = a if a is not None else 0.0
            b = b if b is not None else 0.0
            diff = b - a
            if abs(diff) < TIE_EPSILON:
                ties += 1
            elif diff > 0:
                wins += 1
            else:
                losses += 1
        win_loss.append({"run_id": run.id, "wins": wins, "ties": ties, "losses": losses})

    return {
        "runs": [serialize_run(r) for r in runs],
        "scorer_names": scorer_names,
        "baseline_id": baseline.id,
        "win_loss": win_loss,
        "cases": cases,
    }

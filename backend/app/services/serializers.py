"""API 응답 직렬화 헬퍼."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from app.models import Run, RunResult


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def serialize_run(run: Run, *, detail: bool = False) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": run.id,
        "name": run.name,
        "status": run.status,
        "prompt_name": run.prompt_name,
        "prompt_version_number": run.prompt_version_number,
        "prompt_version_id": run.prompt_version_id,
        "prompt_id": run.prompt_id_snapshot,
        "dataset_name": run.dataset_name,
        "dataset_id": run.dataset_id,
        "provider": run.provider,
        "model": run.model,
        "total_cases": run.total_cases or 0,
        "completed_cases": run.completed_cases or 0,
        "error_cases": run.error_cases or 0,
        "pass_threshold": run.pass_threshold,
        "summary": run.summary or {},
        "tags": list(run.tags or []),
        "notes": run.notes or "",
        "created_at": _iso(run.created_at),
        "started_at": _iso(run.started_at),
        "finished_at": _iso(run.finished_at),
        "error": run.error,
    }
    if detail:
        data["scorers"] = list(run.scorers or [])
        data["params"] = dict(run.params or {})
        data["judge"] = dict(run.judge or {})
    return data


def serialize_result(r: RunResult) -> dict[str, Any]:
    return {
        "id": r.id,
        "position": r.position,
        "test_case_id": r.test_case_id,
        "case_snapshot": r.case_snapshot or {},
        "system_prompt": r.system_prompt or "",
        "rendered_prompt": r.rendered_prompt or "",
        "output": r.output or "",
        "status": r.status,
        "error": r.error,
        "latency_ms": r.latency_ms or 0.0,
        "input_tokens": r.input_tokens or 0,
        "output_tokens": r.output_tokens or 0,
        "cost_usd": r.cost_usd or 0.0,
        "scores": r.scores or {},
        "overall_score": r.overall_score,
        "passed": bool(r.passed),
    }

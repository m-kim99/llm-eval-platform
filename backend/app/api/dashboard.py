"""대시보드 요약 API."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Dataset, Prompt, PromptVersion, Run, RunStatus, TestCase

router = APIRouter(tags=["dashboard"])


def _overall(run: Run) -> dict[str, Any]:
    return ((run.summary or {}).get("overall") or {}) if isinstance(run.summary, dict) else {}


def _latency(run: Run) -> dict[str, Any]:
    return ((run.summary or {}).get("latency") or {}) if isinstance(run.summary, dict) else {}


def _iso(dt) -> str | None:  # noqa: ANN001
    return dt.isoformat() if dt is not None else None


def _mean(values: list[float]) -> float | None:
    vals = [v for v in values if v is not None]
    return round(sum(vals) / len(vals), 4) if vals else None


@router.get("/dashboard")
def dashboard(db: Session = Depends(get_db)) -> dict[str, Any]:
    from app.services.serializers import serialize_run

    def count(model) -> int:  # noqa: ANN001
        return int(db.scalar(select(func.count()).select_from(model)) or 0)

    counts = {
        "prompts": count(Prompt),
        "prompt_versions": count(PromptVersion),
        "datasets": count(Dataset),
        "cases": count(TestCase),
        "runs": count(Run),
        "active_runs": int(
            db.scalar(
                select(func.count()).select_from(Run).where(Run.status.in_(RunStatus.ACTIVE))
            )
            or 0
        ),
    }

    recent = db.scalars(select(Run).order_by(Run.created_at.desc(), Run.id.desc()).limit(8)).all()

    completed = db.scalars(
        select(Run)
        .where(Run.status == RunStatus.COMPLETED)
        .order_by(Run.created_at.desc(), Run.id.desc())
    ).all()  # 최신순

    # 리더보드: (프롬프트, 버전, 모델, 데이터셋) 별 최신 실행
    latest: dict[tuple, Run] = {}
    for run in completed:
        key = (run.prompt_name, run.prompt_version_number, run.model, run.dataset_name)
        latest.setdefault(key, run)
    leaderboard = []
    for run in latest.values():
        ov = _overall(run)
        leaderboard.append(
            {
                "run_id": run.id,
                "prompt_name": run.prompt_name,
                "prompt_version": run.prompt_version_number,
                "model": run.model,
                "dataset_name": run.dataset_name,
                "overall_mean": ov.get("mean"),
                "pass_rate": ov.get("pass_rate"),
                "latency_p50": _latency(run).get("p50"),
                "cost_usd": (run.summary or {}).get("cost_usd"),
                "created_at": _iso(run.created_at),
            }
        )
    leaderboard.sort(
        key=lambda r: (r["overall_mean"] is None, -(r["overall_mean"] or 0.0), -(r["pass_rate"] or 0.0))
    )
    leaderboard = leaderboard[:20]

    trend = []
    for run in reversed(completed[:50]):
        ov = _overall(run)
        trend.append(
            {
                "run_id": run.id,
                "name": run.name,
                "created_at": _iso(run.created_at),
                "overall_mean": ov.get("mean"),
                "pass_rate": ov.get("pass_rate"),
                "model": run.model,
                "prompt_name": run.prompt_name,
                "prompt_version": run.prompt_version_number,
            }
        )

    last20 = completed[:20]
    return {
        "counts": counts,
        "recent_runs": [serialize_run(r) for r in recent],
        "leaderboard": leaderboard,
        "trend": trend,
        "avg_score": _mean([_overall(r).get("mean") for r in last20]),
        "avg_pass_rate": _mean([_overall(r).get("pass_rate") for r in last20]),
    }

"""평가 실행(Run) API."""

from __future__ import annotations

import csv
import io
import json
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.models import Dataset, PromptVersion, Run, RunResult, RunStatus, TestCase
from app.services.serializers import serialize_result, serialize_run

router = APIRouter(tags=["runs"])


class ModelSpec(BaseModel):
    provider: str = Field(min_length=1)
    model: str = Field(min_length=1)


class RunParams(BaseModel):
    model_config = ConfigDict(extra="allow")

    max_tokens: int = Field(default=1024, ge=1, le=200_000)
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)


class RunCreate(BaseModel):
    prompt_version_id: int
    dataset_id: int
    models: list[ModelSpec] = Field(min_length=1, max_length=8)
    scorers: list[dict[str, Any]] = Field(min_length=1)
    judge: ModelSpec | None = None
    params: RunParams = Field(default_factory=RunParams)
    pass_threshold: float = Field(default=0.7, ge=0.0, le=1.0)
    name: str | None = Field(default=None, max_length=300)
    tags: list[str] = Field(default_factory=list)
    notes: str = ""


def _get_run(db: Session, run_id: int) -> Run:
    run = db.get(Run, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="실행을 찾을 수 없습니다")
    return run


def _validate_provider(name: str) -> None:
    from app.providers.registry import get_provider

    try:
        get_provider(name)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc) or f"알 수 없는 프로바이더입니다: {name}") from exc


def _submit(run_ids: list[int]) -> None:
    """이벤트 루프 안(async 엔드포인트)에서 호출해야 한다."""
    from app.services.executor import run_manager

    for rid in run_ids:
        run_manager.submit(rid)


def _is_active(run_id: int) -> bool:
    from app.services.executor import run_manager

    try:
        return bool(run_manager.is_active(run_id))
    except Exception:  # noqa: BLE001
        return False


@router.get("/runs")
def list_runs(
    status: str | None = None,
    prompt_id: int | None = None,
    dataset_id: int | None = None,
    limit: int = Query(default=200, ge=1, le=1000),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    stmt = select(Run)
    if status:
        stmt = stmt.where(Run.status == status)
    if prompt_id is not None:
        stmt = stmt.where(Run.prompt_id_snapshot == prompt_id)
    if dataset_id is not None:
        stmt = stmt.where(Run.dataset_id == dataset_id)
    stmt = stmt.order_by(Run.created_at.desc(), Run.id.desc()).limit(limit)
    return [serialize_run(r) for r in db.scalars(stmt).all()]


@router.post("/runs", status_code=201)
async def create_runs(body: RunCreate, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    version = db.get(PromptVersion, body.prompt_version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="프롬프트 버전을 찾을 수 없습니다")
    dataset = db.get(Dataset, body.dataset_id)
    if dataset is None:
        raise HTTPException(status_code=404, detail="데이터셋을 찾을 수 없습니다")
    case_count = len(db.scalars(select(TestCase.id).where(TestCase.dataset_id == dataset.id)).all())
    if case_count == 0:
        raise HTTPException(status_code=400, detail="데이터셋에 케이스가 없습니다")

    from app.scoring.registry import validate_specs

    try:
        scorers = validate_specs(body.scorers)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    for m in body.models:
        _validate_provider(m.provider)

    settings = get_settings()
    if body.judge is not None:
        _validate_provider(body.judge.provider)
        judge = body.judge.model_dump()
    else:
        judge = {"provider": settings.judge_provider, "model": settings.judge_model}
    if any(s.get("type") == "llm_judge" for s in scorers):
        # Without this every llm_judge score is skipped and the run "completes" with pass_rate 0.
        from app.providers.registry import get_provider

        _validate_provider(judge["provider"])
        if not get_provider(judge["provider"]).is_configured():
            raise HTTPException(
                status_code=422,
                detail=f"심사위원 프로바이더 '{judge['provider']}'가 설정되지 않았습니다(API 키 없음). "
                "키를 설정하거나 mock 심사위원을 선택하세요.",
            )

    prompt_name = version.prompt.name if version.prompt else ""
    params = body.params.model_dump(exclude_none=False)
    runs: list[Run] = []
    for m in body.models:
        default_name = f"{prompt_name} v{version.version} · {m.model}"
        if body.name:
            name = body.name if len(body.models) == 1 else f"{body.name} · {m.model}"
        else:
            name = default_name
        run = Run(
            name=name[:300],
            status=RunStatus.QUEUED,
            prompt_version_id=version.id,
            dataset_id=dataset.id,
            prompt_name=prompt_name,
            prompt_version_number=version.version,
            prompt_id_snapshot=version.prompt_id,
            dataset_name=dataset.name,
            provider=m.provider,
            model=m.model,
            params=dict(params),
            scorers=list(scorers),
            judge=dict(judge),
            pass_threshold=body.pass_threshold,
            tags=list(body.tags),
            notes=body.notes,
            total_cases=case_count,
        )
        db.add(run)
        runs.append(run)
    db.flush()
    db.commit()
    _submit([r.id for r in runs])
    return [serialize_run(r) for r in runs]


@router.get("/runs/{run_id}")
def get_run(run_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    return serialize_run(_get_run(db, run_id), detail=True)


@router.get("/runs/{run_id}/results")
def get_run_results(
    run_id: int,
    only_failed: bool = False,
    only_errors: bool = False,
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    _get_run(db, run_id)
    stmt = select(RunResult).where(RunResult.run_id == run_id)
    if only_failed:
        stmt = stmt.where(RunResult.passed.is_(False))
    if only_errors:
        stmt = stmt.where(RunResult.status == "error")
    stmt = stmt.order_by(RunResult.position, RunResult.id)
    return [serialize_result(r) for r in db.scalars(stmt).all()]


@router.post("/runs/{run_id}/cancel")
async def cancel_run(run_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    run = _get_run(db, run_id)
    if run.status in RunStatus.FINISHED:
        raise HTTPException(status_code=409, detail="이미 종료된 실행입니다")
    from app.services.executor import run_manager

    if _is_active(run_id):
        run_manager.cancel(run_id)
    db.refresh(run)
    if run.status in RunStatus.ACTIVE:
        run.status = RunStatus.CANCELLED
        run.finished_at = datetime.now(UTC)
        if not run.error:
            run.error = "사용자가 실행을 취소했습니다"
        db.commit()
    return serialize_run(run, detail=True)


@router.post("/runs/{run_id}/rerun", status_code=201)
async def rerun(run_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    src = _get_run(db, run_id)
    if src.prompt_version_id is None or src.dataset_id is None:
        raise HTTPException(status_code=409, detail="원본 프롬프트 버전 또는 데이터셋이 삭제되어 다시 실행할 수 없습니다")
    version = db.get(PromptVersion, src.prompt_version_id)
    dataset = db.get(Dataset, src.dataset_id)
    if version is None or dataset is None:
        raise HTTPException(status_code=409, detail="원본 프롬프트 버전 또는 데이터셋이 삭제되어 다시 실행할 수 없습니다")
    case_count = len(db.scalars(select(TestCase.id).where(TestCase.dataset_id == dataset.id)).all())
    if case_count == 0:
        raise HTTPException(status_code=400, detail="데이터셋에 케이스가 없습니다")
    prompt_name = version.prompt.name if version.prompt else src.prompt_name
    run = Run(
        name=src.name,
        status=RunStatus.QUEUED,
        prompt_version_id=version.id,
        dataset_id=dataset.id,
        prompt_name=prompt_name,
        prompt_version_number=version.version,
        prompt_id_snapshot=version.prompt_id,
        dataset_name=dataset.name,
        provider=src.provider,
        model=src.model,
        params=dict(src.params or {}),
        scorers=list(src.scorers or []),
        judge=dict(src.judge or {}),
        pass_threshold=src.pass_threshold,
        tags=list(src.tags or []),
        notes=src.notes or "",
        total_cases=case_count,
    )
    db.add(run)
    db.flush()
    db.commit()
    _submit([run.id])
    return serialize_run(run)


@router.delete("/runs/{run_id}")
async def delete_run(run_id: int, db: Session = Depends(get_db)) -> dict[str, bool]:
    run = _get_run(db, run_id)
    if _is_active(run_id):
        from app.services.executor import run_manager

        run_manager.cancel(run_id)
    db.delete(run)
    db.commit()
    return {"ok": True}


def _fmt(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return value


@router.get("/runs/{run_id}/export.csv")
def export_csv(run_id: int, db: Session = Depends(get_db)) -> Response:
    run = _get_run(db, run_id)
    results = db.scalars(
        select(RunResult).where(RunResult.run_id == run_id).order_by(RunResult.position, RunResult.id)
    ).all()

    scorer_names: list[str] = []
    for spec in run.scorers or []:
        n = spec.get("name") or spec.get("type")
        if n and n not in scorer_names:
            scorer_names.append(str(n))
    for r in results:
        for n in (r.scores or {}).keys():
            if n not in scorer_names:
                scorer_names.append(n)

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "position", "inputs", "expected_output", "output", "status", "error", "overall_score",
            "passed", "latency_ms", "input_tokens", "output_tokens", "cost_usd", *scorer_names,
        ]
    )
    for r in results:
        snap = r.case_snapshot or {}
        scores = r.scores or {}
        row = [
            r.position,
            json.dumps(snap.get("inputs", {}), ensure_ascii=False),
            _fmt(snap.get("expected_output")),
            r.output or "",
            r.status,
            _fmt(r.error),
            _fmt(r.overall_score),
            "true" if r.passed else "false",
            round(r.latency_ms or 0.0, 1),
            r.input_tokens or 0,
            r.output_tokens or 0,
            f"{(r.cost_usd or 0.0):.6f}",
        ]
        for n in scorer_names:
            s = scores.get(n)
            if isinstance(s, dict):
                row.append(_fmt(s.get("score")))
            else:
                row.append(_fmt(s))
        writer.writerow(row)

    content = "\ufeff" + buf.getvalue()
    return Response(
        content=content.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="run-{run_id}.csv"'},
    )

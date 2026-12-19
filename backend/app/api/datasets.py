"""데이터셋 및 테스트 케이스 API."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.db import get_db
from app.models import Dataset, TestCase, utcnow
from app.services.importer import parse_cases

router = APIRouter(tags=["datasets"])

MAX_UPLOAD_BYTES = 10 * 1024 * 1024


def _clean_tags(tags: list[str]) -> list[str]:
    seen: dict[str, None] = {}
    for tag in tags:
        t = str(tag).strip()
        if t:
            seen.setdefault(t, None)
    return list(seen)


class CaseIn(BaseModel):
    inputs: dict[str, Any]
    expected_output: str | None = None
    criteria: dict[str, Any] = Field(default_factory=dict)
    tags: list[str] = Field(default_factory=list)

    @field_validator("inputs")
    @classmethod
    def _inputs(cls, v: dict[str, Any]) -> dict[str, Any]:
        if not v:
            raise ValueError("입력 변수를 하나 이상 지정해 주세요")
        return v


class DatasetCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = ""
    cases: list[CaseIn] | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("이름을 입력해 주세요")
        return v


class DatasetUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    description: str | None = None


def _iso(dt: Any) -> str | None:
    return dt.isoformat() if dt is not None else None


def case_dict(c: TestCase) -> dict[str, Any]:
    return {
        "id": c.id,
        "position": c.position,
        "inputs": c.inputs or {},
        "expected_output": c.expected_output,
        "criteria": c.criteria or {},
        "tags": c.tags or [],
    }


def dataset_detail(d: Dataset) -> dict[str, Any]:
    return {
        "id": d.id,
        "name": d.name,
        "description": d.description or "",
        "created_at": _iso(d.created_at),
        "updated_at": _iso(d.updated_at),
        "cases": [case_dict(c) for c in sorted(d.cases, key=lambda c: (c.position, c.id or 0))],
    }


def _get_dataset(db: Session, dataset_id: int) -> Dataset:
    d = db.get(Dataset, dataset_id, options=[selectinload(Dataset.cases)])
    if d is None:
        raise HTTPException(404, "데이터셋을 찾을 수 없습니다")
    return d


def _get_case(db: Session, case_id: int) -> TestCase:
    c = db.get(TestCase, case_id)
    if c is None:
        raise HTTPException(404, "테스트 케이스를 찾을 수 없습니다")
    return c


def _ensure_unique_name(db: Session, name: str, exclude_id: int | None = None) -> None:
    stmt = select(Dataset.id).where(Dataset.name == name)
    if exclude_id is not None:
        stmt = stmt.where(Dataset.id != exclude_id)
    if db.scalar(stmt) is not None:
        raise HTTPException(409, f"같은 이름의 데이터셋이 이미 있습니다: {name}")


def _next_position(db: Session, dataset_id: int) -> int:
    current = db.scalar(select(func.max(TestCase.position)).where(TestCase.dataset_id == dataset_id))
    return 0 if current is None else current + 1


def _touch(db: Session, dataset_id: int) -> None:
    d = db.get(Dataset, dataset_id)
    if d is not None:
        d.updated_at = utcnow()


def _new_case(dataset_id: int, position: int, data: dict[str, Any]) -> TestCase:
    return TestCase(
        dataset_id=dataset_id,
        position=position,
        inputs=data["inputs"],
        expected_output=data.get("expected_output"),
        criteria=data.get("criteria") or {},
        tags=_clean_tags(data.get("tags") or []),
    )


@router.get("/datasets")
def list_datasets(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    counts = dict(
        db.execute(select(TestCase.dataset_id, func.count(TestCase.id)).group_by(TestCase.dataset_id)).all()
    )
    datasets = db.scalars(select(Dataset).order_by(Dataset.updated_at.desc(), Dataset.id.desc())).all()
    return [
        {
            "id": d.id,
            "name": d.name,
            "description": d.description or "",
            "case_count": counts.get(d.id, 0),
            "updated_at": _iso(d.updated_at),
        }
        for d in datasets
    ]


@router.post("/datasets", status_code=201)
def create_dataset(body: DatasetCreate, db: Session = Depends(get_db)) -> dict[str, Any]:
    _ensure_unique_name(db, body.name)
    now = utcnow()
    d = Dataset(name=body.name, description=body.description, created_at=now, updated_at=now)
    db.add(d)
    db.flush()
    for i, case in enumerate(body.cases or []):
        db.add(_new_case(d.id, i, case.model_dump()))
    db.flush()
    db.refresh(d)
    return dataset_detail(d)


@router.get("/datasets/{dataset_id}")
def get_dataset(dataset_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    return dataset_detail(_get_dataset(db, dataset_id))


@router.patch("/datasets/{dataset_id}")
def update_dataset(dataset_id: int, body: DatasetUpdate, db: Session = Depends(get_db)) -> dict[str, Any]:
    d = _get_dataset(db, dataset_id)
    if body.name is not None:
        name = body.name.strip()
        if not name:
            raise HTTPException(422, "이름을 입력해 주세요")
        _ensure_unique_name(db, name, exclude_id=d.id)
        d.name = name
    if body.description is not None:
        d.description = body.description
    d.updated_at = utcnow()
    db.flush()
    return dataset_detail(d)


@router.delete("/datasets/{dataset_id}")
def delete_dataset(dataset_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    d = _get_dataset(db, dataset_id)
    db.delete(d)
    db.flush()
    return {"ok": True}


@router.post("/datasets/{dataset_id}/cases", status_code=201)
def add_case(dataset_id: int, body: CaseIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    d = _get_dataset(db, dataset_id)
    c = _new_case(d.id, _next_position(db, d.id), body.model_dump())
    db.add(c)
    d.updated_at = utcnow()
    db.flush()
    return case_dict(c)


@router.put("/cases/{case_id}")
def update_case(case_id: int, body: CaseIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    c = _get_case(db, case_id)
    c.inputs = body.inputs
    c.expected_output = body.expected_output
    c.criteria = body.criteria
    c.tags = _clean_tags(body.tags)
    _touch(db, c.dataset_id)
    db.flush()
    return case_dict(c)


@router.delete("/cases/{case_id}")
def delete_case(case_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    c = _get_case(db, case_id)
    dataset_id = c.dataset_id
    db.delete(c)
    _touch(db, dataset_id)
    db.flush()
    return {"ok": True}


@router.post("/datasets/{dataset_id}/import")
async def import_cases(
    dataset_id: int, file: UploadFile = File(...), db: Session = Depends(get_db)
) -> dict[str, Any]:
    d = _get_dataset(db, dataset_id)
    content = await file.read()
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "파일이 너무 큽니다 (최대 10MB)")
    try:
        cases = parse_cases(file.filename or "", content)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    start = _next_position(db, d.id)
    for i, data in enumerate(cases):
        db.add(_new_case(d.id, start + i, data))
    d.updated_at = utcnow()
    db.flush()
    return {"imported": len(cases)}


@router.get("/datasets/{dataset_id}/export")
def export_cases(dataset_id: int, db: Session = Depends(get_db)) -> Response:
    d = _get_dataset(db, dataset_id)
    lines = [
        json.dumps(
            {
                "inputs": c.inputs or {},
                "expected_output": c.expected_output,
                "criteria": c.criteria or {},
                "tags": c.tags or [],
            },
            ensure_ascii=False,
        )
        for c in sorted(d.cases, key=lambda c: (c.position, c.id))
    ]
    body = "\n".join(lines) + ("\n" if lines else "")
    return Response(
        content=body.encode("utf-8"),
        media_type="application/x-ndjson; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="dataset-{d.id}.jsonl"'},
    )

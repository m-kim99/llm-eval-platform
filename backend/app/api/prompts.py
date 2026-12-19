"""프롬프트 및 프롬프트 버전 API."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.db import get_db
from app.models import Prompt, PromptVersion, utcnow
from app.services.templating import extract_variables

router = APIRouter(tags=["prompts"])


def _clean_tags(tags: list[str]) -> list[str]:
    seen: dict[str, None] = {}
    for tag in tags:
        t = str(tag).strip()
        if t:
            seen.setdefault(t, None)
    return list(seen)


class PromptCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = ""
    tags: list[str] = Field(default_factory=list)
    system_prompt: str = ""
    template: str
    notes: str = ""

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("이름을 입력해 주세요")
        return v

    @field_validator("template")
    @classmethod
    def _template(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("템플릿을 입력해 주세요")
        return v


class PromptUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    description: str | None = None
    tags: list[str] | None = None


class VersionCreate(BaseModel):
    system_prompt: str = ""
    template: str
    notes: str = ""

    @field_validator("template")
    @classmethod
    def _template(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("템플릿을 입력해 주세요")
        return v


def _iso(dt: Any) -> str | None:
    return dt.isoformat() if dt is not None else None


def version_dict(v: PromptVersion) -> dict[str, Any]:
    return {
        "id": v.id,
        "version": v.version,
        "system_prompt": v.system_prompt or "",
        "template": v.template,
        "notes": v.notes or "",
        "variables": extract_variables(v.system_prompt or "", v.template or ""),
        "created_at": _iso(v.created_at),
    }


def prompt_detail(p: Prompt) -> dict[str, Any]:
    versions = sorted(p.versions, key=lambda x: x.version, reverse=True)
    return {
        "id": p.id,
        "name": p.name,
        "description": p.description or "",
        "tags": p.tags or [],
        "created_at": _iso(p.created_at),
        "updated_at": _iso(p.updated_at),
        "versions": [version_dict(v) for v in versions],
    }


def _get_prompt(db: Session, prompt_id: int) -> Prompt:
    p = db.get(Prompt, prompt_id, options=[selectinload(Prompt.versions)])
    if p is None:
        raise HTTPException(404, "프롬프트를 찾을 수 없습니다")
    return p


def _ensure_unique_name(db: Session, name: str, exclude_id: int | None = None) -> None:
    stmt = select(Prompt.id).where(Prompt.name == name)
    if exclude_id is not None:
        stmt = stmt.where(Prompt.id != exclude_id)
    if db.scalar(stmt) is not None:
        raise HTTPException(409, f"같은 이름의 프롬프트가 이미 있습니다: {name}")


@router.get("/prompts")
def list_prompts(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    prompts = db.scalars(
        select(Prompt).options(selectinload(Prompt.versions)).order_by(Prompt.updated_at.desc(), Prompt.id.desc())
    ).all()
    out = []
    for p in prompts:
        latest = max(p.versions, key=lambda v: v.version) if p.versions else None
        out.append(
            {
                "id": p.id,
                "name": p.name,
                "description": p.description or "",
                "tags": p.tags or [],
                "latest_version": latest.version if latest else None,
                "version_count": len(p.versions),
                "updated_at": _iso(p.updated_at),
            }
        )
    return out


@router.post("/prompts", status_code=201)
def create_prompt(body: PromptCreate, db: Session = Depends(get_db)) -> dict[str, Any]:
    _ensure_unique_name(db, body.name)
    now = utcnow()
    p = Prompt(
        name=body.name,
        description=body.description,
        tags=_clean_tags(body.tags),
        created_at=now,
        updated_at=now,
    )
    p.versions.append(
        PromptVersion(version=1, system_prompt=body.system_prompt, template=body.template, notes=body.notes)
    )
    db.add(p)
    db.flush()
    db.refresh(p)
    return prompt_detail(p)


@router.get("/prompts/{prompt_id}")
def get_prompt(prompt_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    return prompt_detail(_get_prompt(db, prompt_id))


@router.patch("/prompts/{prompt_id}")
def update_prompt(prompt_id: int, body: PromptUpdate, db: Session = Depends(get_db)) -> dict[str, Any]:
    p = _get_prompt(db, prompt_id)
    if body.name is not None:
        name = body.name.strip()
        if not name:
            raise HTTPException(422, "이름을 입력해 주세요")
        _ensure_unique_name(db, name, exclude_id=p.id)
        p.name = name
    if body.description is not None:
        p.description = body.description
    if body.tags is not None:
        p.tags = _clean_tags(body.tags)
    p.updated_at = utcnow()
    db.flush()
    return prompt_detail(p)


@router.delete("/prompts/{prompt_id}")
def delete_prompt(prompt_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    p = _get_prompt(db, prompt_id)
    db.delete(p)
    db.flush()
    return {"ok": True}


@router.post("/prompts/{prompt_id}/versions", status_code=201)
def create_version(prompt_id: int, body: VersionCreate, db: Session = Depends(get_db)) -> dict[str, Any]:
    p = _get_prompt(db, prompt_id)
    current = db.scalar(select(func.max(PromptVersion.version)).where(PromptVersion.prompt_id == p.id)) or 0
    v = PromptVersion(
        prompt_id=p.id,
        version=current + 1,
        system_prompt=body.system_prompt,
        template=body.template,
        notes=body.notes,
    )
    db.add(v)
    p.updated_at = utcnow()
    db.flush()
    db.refresh(v)
    return version_dict(v)


@router.get("/prompt-versions/{version_id}")
def get_version(version_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    v = db.get(PromptVersion, version_id)
    if v is None:
        raise HTTPException(404, "프롬프트 버전을 찾을 수 없습니다")
    data = version_dict(v)
    data["prompt_id"] = v.prompt_id
    data["prompt_name"] = v.prompt.name if v.prompt else ""
    return data

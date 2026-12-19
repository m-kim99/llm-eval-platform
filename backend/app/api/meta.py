"""메타 정보 / 헬스체크 API."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from app.config import get_settings

router = APIRouter(tags=["meta"])


@router.get("/meta")
def get_meta() -> dict[str, Any]:
    from app.providers.registry import list_providers
    from app.scoring.registry import list_scorers
    from app.services.pricing import pricing_table

    settings = get_settings()
    return {
        "providers": list_providers(),
        "scorers": list_scorers(),
        "judge": {"provider": settings.judge_provider, "model": settings.judge_model},
        "pricing": pricing_table(),
        "version": "1.0.0",
    }


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}

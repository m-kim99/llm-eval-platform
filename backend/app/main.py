"""FastAPI 애플리케이션 진입점."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select

from . import db
from .config import get_settings

logger = logging.getLogger("app")


def _setup_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )
    logging.getLogger("app").setLevel(getattr(logging, level.upper(), logging.INFO))


def _db_has_prompts() -> bool:
    from .models import Prompt

    with db.session_scope() as session:
        return session.execute(select(Prompt.id).limit(1)).first() is not None


@asynccontextmanager
async def lifespan(app: FastAPI):
    from .providers.registry import close_all
    from .services.executor import run_manager

    settings = get_settings()
    db.create_all()
    try:
        run_manager.recover_interrupted()
    except Exception:  # pragma: no cover - 복구 실패가 기동을 막지 않도록
        logger.exception("중단된 실행 복구 중 오류")

    if settings.seed_demo:
        try:
            if not _db_has_prompts():
                from .services import seed

                logger.info("데모 데이터를 생성합니다…")
                counts = await seed.seed_demo()
                logger.info("데모 데이터 생성 완료: %s", counts)
        except Exception:
            logger.exception("데모 데이터 생성 실패 (서버는 계속 실행됩니다)")

    yield

    try:
        await run_manager.shutdown()
    except Exception:  # pragma: no cover
        logger.exception("실행 관리자 종료 중 오류")
    try:
        await close_all()
    except Exception:  # pragma: no cover
        logger.exception("프로바이더 종료 중 오류")


def create_app() -> FastAPI:
    settings = get_settings()
    _setup_logging(settings.log_level)

    app = FastAPI(
        title=settings.app_name,
        version="1.0.0",
        description="프롬프트 버전별 LLM 답변을 자동 채점하고 비교하는 평가 플랫폼",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(ValueError)
    async def _value_error_handler(_request: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": str(exc)})

    @app.exception_handler(Exception)
    async def _generic_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.error("처리되지 않은 예외: %s %s", request.method, request.url.path, exc_info=exc)
        return JSONResponse(status_code=500, content={"detail": "서버 내부 오류"})

    from .api import compare, dashboard, datasets, meta, prompts, runs

    for module in (meta, prompts, datasets, runs, compare, dashboard):
        app.include_router(module.router, prefix="/api")

    _mount_frontend(app, Path(settings.frontend_dist))
    return app


def _mount_frontend(app: FastAPI, dist: Path) -> None:
    index = dist / "index.html"
    if not index.is_file():

        @app.get("/", include_in_schema=False)
        async def _root() -> dict:
            return {
                "name": get_settings().app_name,
                "message": "프론트엔드 빌드(frontend/dist)가 없습니다. `npm run build` 후 다시 실행하거나 개발 서버(5173)를 사용하세요.",
                "docs": "/docs",
                "api": "/api",
            }

        return

    assets = dist / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")

    dist_root = dist.resolve()

    @app.get("/{full_path:path}", include_in_schema=False)
    async def _spa(full_path: str):
        if full_path == "api" or full_path.startswith("api/"):
            return JSONResponse(status_code=404, content={"detail": "존재하지 않는 API 경로입니다."})
        if full_path:
            candidate = (dist / full_path).resolve()
            if candidate.is_file() and dist_root in candidate.parents:
                return FileResponse(candidate)
        return FileResponse(index)


app = create_app()

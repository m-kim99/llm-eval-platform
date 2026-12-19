"""애플리케이션 설정.

모든 값은 환경 변수(또는 프로젝트 루트의 `.env`)로 덮어쓸 수 있다.
API 키가 하나도 없어도 `mock` 프로바이더로 전체 기능을 쓸 수 있도록 기본값을 잡았다.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(PROJECT_DIR / ".env"), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "LLM Eval Platform"
    environment: str = Field(default="development", description="development | production | test")
    log_level: str = "INFO"

    # 저장소: 기본은 SQLite 파일. PostgreSQL 등은 SQLAlchemy URL 로 지정.
    database_url: str = f"sqlite:///{(BACKEND_DIR / 'data' / 'eval.db').as_posix()}"

    # 빌드된 프론트엔드(SPA) 경로. 있으면 FastAPI 가 함께 서빙한다.
    frontend_dist: Path = PROJECT_DIR / "frontend" / "dist"
    # 쉼표 구분 문자열과 JSON 배열 둘 다 받는다 (NoDecode 로 원문을 검증기에 넘김)
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:5173", "http://127.0.0.1:5173"]

    # 첫 실행 시 샘플 프롬프트/데이터셋/실행 결과를 넣을지 여부
    seed_demo: bool = True

    # 실행 엔진
    run_concurrency: int = Field(default=4, ge=1, le=64, description="한 실행 안에서 동시에 처리할 케이스 수")
    max_parallel_runs: int = Field(default=3, ge=1, le=32, description="동시에 돌아가는 실행 수")
    request_timeout_s: float = 60.0
    max_retries: int = Field(default=3, ge=0, le=10)
    retry_base_delay_s: float = 0.5

    # Mock 프로바이더: 실제 호출처럼 보이도록 지연을 흉내낸다(0 이면 지연 없음)
    mock_latency_scale: float = Field(default=1.0, ge=0.0, le=10.0)

    # 프로바이더 자격 증명 (없으면 해당 프로바이더는 비활성으로 표시)
    openai_api_key: str | None = None
    openai_base_url: str = "https://api.openai.com/v1"
    anthropic_api_key: str | None = None
    ollama_base_url: str = "http://localhost:11434/v1"
    anthropic_base_url: str | None = None

    # 기본 모델 (UI 의 추천 목록에도 쓰인다)
    default_openai_model: str = "gpt-4o-mini"
    default_anthropic_model: str = "claude-sonnet-5-5"

    # LLM-as-judge 기본값. provider=mock 이면 키 없이 휴리스틱 심사위원이 채점한다.
    judge_provider: str = "mock"
    judge_model: str = "mock-judge"

    # 1M 토큰당 USD 가격. {"모델명": [입력, 출력]} 형태의 JSON. 기본표를 덮어쓴다.
    model_pricing_json: str | None = None

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            if value.strip().startswith("["):
                return json.loads(value)
            return [v.strip() for v in value.split(",") if v.strip()]
        return value

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    def pricing_overrides(self) -> dict[str, tuple[float, float]]:
        if not self.model_pricing_json:
            return {}
        try:
            raw = json.loads(self.model_pricing_json)
            # [입력, 출력] 리스트와 {"input": .., "output": ..} 객체 형식을 모두 허용한다.
            return {
                str(k): (float(v["input"]), float(v["output"])) if isinstance(v, dict) else (float(v[0]), float(v[1]))
                for k, v in raw.items()
            }
        except (ValueError, TypeError, IndexError, KeyError) as exc:  # pragma: no cover - 설정 오류
            raise ValueError("MODEL_PRICING_JSON 형식이 올바르지 않습니다: {\"model\": [input, output]}") from exc


@lru_cache
def get_settings() -> Settings:
    return Settings()

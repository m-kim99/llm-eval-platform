"""테스트 공통 설정: 앱을 import 하기 전에 임시 DB/환경 변수를 지정한다."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

_TMP_DIR = Path(tempfile.mkdtemp(prefix="llm-eval-tests-"))
os.environ.setdefault("DATABASE_URL", f"sqlite:///{(_TMP_DIR / 'session.db').as_posix()}")
os.environ["SEED_DEMO"] = "false"
os.environ["MOCK_LATENCY_SCALE"] = "0"
os.environ["JUDGE_PROVIDER"] = "mock"
os.environ.setdefault("JUDGE_MODEL", "mock-judge")
os.environ.setdefault("FRONTEND_DIST", str(_TMP_DIR / "no-frontend"))

import itertools  # noqa: E402

import pytest  # noqa: E402

from app.config import get_settings  # noqa: E402

get_settings.cache_clear()

_counter = itertools.count()


def fresh_db_url() -> str:
    return f"sqlite:///{(_TMP_DIR / f'test-{next(_counter)}.db').as_posix()}"


@pytest.fixture
def fresh_db() -> str:
    """새 SQLite 파일로 DB 를 다시 초기화한다."""
    from app import db

    url = fresh_db_url()
    db.init_engine(url)
    db.create_all()
    return url


@pytest.fixture
def client(fresh_db):  # noqa: ANN001
    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app()) as test_client:
        yield test_client

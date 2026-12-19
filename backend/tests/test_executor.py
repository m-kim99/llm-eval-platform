"""실행 엔진 통합 테스트 (mock 프로바이더, 임시 SQLite)."""

from __future__ import annotations

import asyncio
import os
import tempfile
from pathlib import Path

_TMP = tempfile.mkdtemp(prefix="eval-exec-")
_DB_URL = f"sqlite:///{Path(_TMP, 'test.db').as_posix()}"
os.environ["DATABASE_URL"] = _DB_URL
os.environ["SEED_DEMO"] = "false"
os.environ["MOCK_LATENCY_SCALE"] = "0"
os.environ["RETRY_BASE_DELAY_S"] = "0.01"

import pytest  # noqa: E402

from app import config, db  # noqa: E402
from app.models import Dataset, Prompt, PromptVersion, Run, RunResult, RunStatus, TestCase  # noqa: E402
from app.services.executor import run_manager  # noqa: E402

SCORERS = [{"type": "similarity", "name": "similarity", "weight": 1, "required": False, "params": {}}]


@pytest.fixture(autouse=True)
def _db():
    config.get_settings.cache_clear()
    db.init_engine(_DB_URL)
    db.create_all()
    yield


_counter = 0


def _make_run(template: str = "{{question}} 에 답하세요.", params: dict | None = None, n_cases: int = 3) -> int:
    global _counter
    _counter += 1
    with db.session_scope() as s:
        prompt = Prompt(name=f"p{_counter}")
        version = PromptVersion(prompt=prompt, version=1, system_prompt="당신은 친절한 도우미입니다.", template=template)
        ds = Dataset(name=f"d{_counter}")
        for i in range(n_cases):
            ds.cases.append(
                TestCase(
                    position=i,
                    inputs={"question": f"{i}+{i} 은?"},
                    expected_output=str(i + i),
                    criteria={},
                    tags=["math"],
                )
            )
        s.add_all([prompt, version, ds])
        s.flush()
        run = Run(
            name=f"run{_counter}",
            prompt_version_id=version.id,
            dataset_id=ds.id,
            provider="mock",
            model="mock-medium",
            params=params or {},
            scorers=SCORERS,
            judge={"provider": "mock", "model": "mock-judge"},
        )
        s.add(run)
        s.flush()
        return run.id


def _load(run_id: int) -> tuple[Run, list[RunResult]]:
    with db.session_scope() as s:
        run = s.get(Run, run_id)
        results = list(run.results)
        s.expunge_all()
        return run, results


def test_run_completes_with_results_and_summary():
    run_id = _make_run()
    asyncio.run(run_manager.run_now(run_id))
    run, results = _load(run_id)
    assert run.status == RunStatus.COMPLETED, run.error
    assert run.total_cases == 3 and run.completed_cases == 3 and run.error_cases == 0
    assert len(results) == 3
    assert [r.position for r in results] == [0, 1, 2]
    for r in results:
        assert r.status == "ok"
        assert "similarity" in r.scores
        assert r.rendered_prompt.endswith("에 답하세요.")
        assert r.case_snapshot["tags"] == ["math"]
    assert isinstance(run.summary, dict) and run.summary
    assert run.started_at is not None and run.finished_at is not None


def test_retry_on_transient_errors_completes():
    run_id = _make_run(params={"mock_error_rate": 0.5})
    asyncio.run(run_manager.run_now(run_id))
    run, results = _load(run_id)
    assert run.status == RunStatus.COMPLETED, run.error
    assert len(results) == 3
    assert run.completed_cases == 3


def test_missing_template_variable_marks_error():
    run_id = _make_run(template="{{question}} / {{context}}", n_cases=2)
    asyncio.run(run_manager.run_now(run_id))
    run, results = _load(run_id)
    assert len(results) == 2
    assert all(r.status == "error" and "context" in (r.error or "") for r in results)
    assert run.error_cases == 2
    # 모든 케이스가 실패하면 실행 자체도 실패
    assert run.status == RunStatus.FAILED
    assert "context" in (run.error or "")


def test_recover_interrupted():
    run_id = _make_run()
    with db.session_scope() as s:
        s.get(Run, run_id).status = RunStatus.RUNNING
    assert run_manager.recover_interrupted() >= 1
    run, _ = _load(run_id)
    assert run.status == RunStatus.FAILED and run.error == "서버 재시작으로 중단됨"


def test_submit_and_wait():
    run_id = _make_run()

    async def go():
        run_manager.submit(run_id, simulate_delay=False)
        assert run_manager.is_active(run_id)
        await run_manager.wait(run_id)

    asyncio.run(go())
    run, results = _load(run_id)
    assert run.status == RunStatus.COMPLETED
    assert len(results) == 3

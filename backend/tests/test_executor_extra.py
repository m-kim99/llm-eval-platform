"""실행 엔진 추가 테스트: 취소, 실패 경로, 동시성 제한, 재시도/타임아웃."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from app import db
from app.config import get_settings
from app.models import Dataset, Prompt, PromptVersion, Run, RunResult, RunStatus, TestCase
from app.providers import registry
from app.providers.base import CompletionRequest, CompletionResponse, LLMProvider, ProviderError
from app.services.executor import run_manager

SCORERS = [{"type": "similarity", "name": "similarity", "weight": 1, "required": False, "params": {}}]


class ProbeProvider(LLMProvider):
    """지연·동시성 측정·실패 주입이 가능한 테스트용 프로바이더."""

    name = "probe"
    label = "Probe"

    def __init__(self, delay: float = 0.0, fail: dict[str, list[ProviderError | None]] | None = None):
        self.delay = delay
        self.current = 0
        self.max_seen = 0
        self.calls = 0
        self.fail = fail or {}

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        self.calls += 1
        self.current += 1
        self.max_seen = max(self.max_seen, self.current)
        try:
            if self.delay:
                await asyncio.sleep(self.delay)
            plan = self.fail.get(request.prompt)
            if plan:
                err = plan.pop(0)
                if err is not None:
                    raise err
            return CompletionResponse(
                text=request.hints.get("expected_output") or "ok", input_tokens=10, output_tokens=5, latency_ms=1.0
            )
        finally:
            self.current -= 1


@pytest.fixture
def settings(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "retry_base_delay_s", 0.001)
    monkeypatch.setattr(s, "max_retries", 2)
    monkeypatch.setattr(s, "request_timeout_s", 5.0)
    return s


@pytest.fixture
def probe(monkeypatch, fresh_db, settings):
    holder: dict[str, ProbeProvider] = {"p": ProbeProvider()}
    monkeypatch.setitem(registry._BUILDERS, "probe", lambda _s: holder["p"])
    registry._cache.pop("probe", None)
    yield holder
    registry._cache.pop("probe", None)


_counter = 0


def _make_run(n_cases: int = 4, provider: str = "probe", template: str = "{{question}}") -> int:
    global _counter
    _counter += 1
    with db.session_scope() as s:
        prompt = Prompt(name=f"xp{_counter}")
        version = PromptVersion(prompt=prompt, version=1, system_prompt="", template=template)
        ds = Dataset(name=f"xd{_counter}")
        for i in range(n_cases):
            ds.cases.append(TestCase(position=i, inputs={"question": f"q{i}"}, expected_output=f"answer {i}"))
        s.add_all([prompt, version, ds])
        s.flush()
        run = Run(
            name=f"xr{_counter}",
            prompt_version_id=version.id,
            dataset_id=ds.id,
            provider=provider,
            model="probe-model",
            params={},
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


def _status(run_id: int) -> tuple[str, int]:
    with db.session_scope() as s:
        run = s.get(Run, run_id)
        return run.status, run.completed_cases


# --------------------------------------------------------------------------- 취소
def test_cancel_running_run_keeps_partial_results(probe, settings, monkeypatch):
    monkeypatch.setattr(settings, "run_concurrency", 2)
    probe["p"] = ProbeProvider(delay=0.05)
    run_id = _make_run(n_cases=12)

    async def go():
        run_manager.submit(run_id, simulate_delay=True)
        for _ in range(400):
            status, done = _status(run_id)
            if status == RunStatus.RUNNING and done >= 2:
                break
            await asyncio.sleep(0.01)
        assert run_manager.cancel(run_id) is True
        await run_manager.wait(run_id)
        assert not run_manager.is_active(run_id)

    asyncio.run(go())
    run, results = _load(run_id)
    assert run.status == RunStatus.CANCELLED
    assert run.finished_at is not None
    assert 2 <= len(results) < 12
    assert run.completed_cases == len(results)
    assert run.summary and run.summary["overall"]["mean"] is not None
    # 진행 중이던 케이스는 기록되지 않는다(부분 결과만)
    assert all(r.status == "ok" for r in results)


def test_cancel_queued_run_waiting_for_slot(probe, settings, monkeypatch):
    """전역 슬롯을 기다리던(queued) 실행을 취소해도 대기 상태로 남지 않아야 한다."""
    monkeypatch.setattr(settings, "max_parallel_runs", 1)
    probe["p"] = ProbeProvider(delay=0.05)
    first = _make_run(n_cases=3)
    second = _make_run(n_cases=3)

    async def go():
        run_manager.submit(first, simulate_delay=True)
        run_manager.submit(second, simulate_delay=True)
        await asyncio.sleep(0.02)
        assert _status(second)[0] == RunStatus.QUEUED
        assert run_manager.cancel(second) is True
        await run_manager.wait(second)
        await run_manager.wait(first)

    asyncio.run(go())
    assert _load(first)[0].status == RunStatus.COMPLETED
    run, results = _load(second)
    assert run.status == RunStatus.CANCELLED
    assert run.finished_at is not None
    assert results == []


def test_cancel_without_task_marks_db_cancelled(probe):
    run_id = _make_run(n_cases=1)
    assert run_manager.cancel(run_id) is True
    run, _ = _load(run_id)
    assert run.status == RunStatus.CANCELLED and run.finished_at is not None
    # 이미 종료된 실행은 취소할 수 없다
    assert run_manager.cancel(run_id) is False
    assert run_manager.cancel(987654) is False


def test_finished_run_is_not_reexecuted(probe):
    run_id = _make_run(n_cases=2)
    asyncio.run(run_manager.run_now(run_id))
    calls = probe["p"].calls
    asyncio.run(run_manager.run_now(run_id))
    assert probe["p"].calls == calls


def test_rerun_replaces_old_results(probe):
    run_id = _make_run(n_cases=3)
    asyncio.run(run_manager.run_now(run_id))
    with db.session_scope() as s:
        s.get(Run, run_id).status = RunStatus.QUEUED
    asyncio.run(run_manager.run_now(run_id))
    run, results = _load(run_id)
    assert run.status == RunStatus.COMPLETED
    assert len(results) == 3 and run.completed_cases == 3


# --------------------------------------------------------------------------- 실패 경로
def test_unknown_provider_fails_run(fresh_db, settings):
    run_id = _make_run(provider="does-not-exist")
    asyncio.run(run_manager.run_now(run_id))
    run, results = _load(run_id)
    assert run.status == RunStatus.FAILED
    assert "does-not-exist" in (run.error or "")
    assert results == [] and run.finished_at is not None


def test_deleted_prompt_version_fails_run(probe):
    run_id = _make_run()
    with db.session_scope() as s:
        run = s.get(Run, run_id)
        s.delete(s.get(PromptVersion, run.prompt_version_id))
    with db.session_scope() as s:
        assert s.get(Run, run_id).prompt_version_id is None
    asyncio.run(run_manager.run_now(run_id))
    run, _ = _load(run_id)
    assert run.status == RunStatus.FAILED
    assert "프롬프트 버전" in (run.error or "")
    assert probe["p"].calls == 0


def test_deleted_dataset_fails_run(probe):
    run_id = _make_run()
    with db.session_scope() as s:
        run = s.get(Run, run_id)
        s.delete(s.get(Dataset, run.dataset_id))
    asyncio.run(run_manager.run_now(run_id))
    run, _ = _load(run_id)
    assert run.status == RunStatus.FAILED
    assert "데이터셋" in (run.error or "")


def test_missing_run_is_noop(fresh_db):
    asyncio.run(run_manager.run_now(424242))  # 예외 없이 끝나야 한다


def test_partial_errors_complete_run(probe):
    probe["p"] = ProbeProvider(fail={"q1": [ProviderError("bad request", retryable=False, status_code=400)]})
    run_id = _make_run(n_cases=3)
    asyncio.run(run_manager.run_now(run_id))
    run, results = _load(run_id)
    assert run.status == RunStatus.COMPLETED
    assert run.error_cases == 1 and run.completed_cases == 3
    bad = next(r for r in results if r.rendered_prompt == "q1")
    assert bad.status == "error" and "bad request" in bad.error and bad.passed is False
    assert "재시도" not in bad.error  # 재시도 불가 오류는 바로 실패
    assert run.summary["overall"]["errors"] == 1


def test_retry_then_success_and_exhaustion(probe, settings):
    transient = lambda: ProviderError("503", retryable=True, status_code=503)  # noqa: E731
    probe["p"] = ProbeProvider(
        fail={
            "q0": [transient(), transient(), None],  # 2회 실패 후 성공 (max_retries=2)
            "q1": [transient(), transient(), transient()],  # 3회 모두 실패
        }
    )
    run_id = _make_run(n_cases=2)
    asyncio.run(run_manager.run_now(run_id))
    run, results = _load(run_id)
    by_prompt = {r.rendered_prompt: r for r in results}
    assert by_prompt["q0"].status == "ok"
    assert by_prompt["q1"].status == "error"
    assert "재시도 2회 후 실패" in by_prompt["q1"].error
    assert probe["p"].calls == 6
    assert run.status == RunStatus.COMPLETED


def test_request_timeout_is_retried_then_fails(probe, settings, monkeypatch):
    monkeypatch.setattr(settings, "request_timeout_s", 0.02)
    monkeypatch.setattr(settings, "max_retries", 1)
    probe["p"] = ProbeProvider(delay=0.5)
    run_id = _make_run(n_cases=1)
    asyncio.run(run_manager.run_now(run_id))
    run, results = _load(run_id)
    assert run.status == RunStatus.FAILED
    assert "시간 초과" in results[0].error
    assert probe["p"].calls == 2


def test_scorer_crash_marks_case_error(probe, monkeypatch):
    from app.scoring import registry as scoring_registry

    async def boom(*_a: Any, **_k: Any):
        raise RuntimeError("scorer exploded")

    monkeypatch.setattr(scoring_registry, "score_case", boom)
    run_id = _make_run(n_cases=2)
    asyncio.run(run_manager.run_now(run_id))
    run, results = _load(run_id)
    assert all(r.status == "error" and "채점 오류" in r.error for r in results)
    assert run.status == RunStatus.FAILED


# --------------------------------------------------------------------------- 동시성
def test_case_concurrency_limit_respected(probe, settings, monkeypatch):
    monkeypatch.setattr(settings, "run_concurrency", 2)
    probe["p"] = ProbeProvider(delay=0.02)
    run_id = _make_run(n_cases=8)
    asyncio.run(run_manager.run_now(run_id))
    assert probe["p"].max_seen == 2
    assert _load(run_id)[0].status == RunStatus.COMPLETED


def test_parallel_runs_limit_respected(probe, settings, monkeypatch):
    monkeypatch.setattr(settings, "run_concurrency", 1)
    monkeypatch.setattr(settings, "max_parallel_runs", 2)
    probe["p"] = ProbeProvider(delay=0.02)
    ids = [_make_run(n_cases=3) for _ in range(4)]

    async def go():
        for rid in ids:
            run_manager.submit(rid, simulate_delay=True)
        for rid in ids:
            await run_manager.wait(rid)

    asyncio.run(go())
    assert probe["p"].max_seen == 2
    assert all(_load(rid)[0].status == RunStatus.COMPLETED for rid in ids)


def test_submit_is_idempotent_while_active(probe):
    probe["p"] = ProbeProvider(delay=0.02)
    run_id = _make_run(n_cases=2)

    async def go():
        run_manager.submit(run_id)
        task = run_manager._tasks[run_id]
        run_manager.submit(run_id)
        assert run_manager._tasks[run_id] is task
        await run_manager.wait(run_id)

    asyncio.run(go())
    assert probe["p"].calls == 2


def test_shutdown_cancels_active_runs(probe):
    probe["p"] = ProbeProvider(delay=0.2)
    run_id = _make_run(n_cases=4)

    async def go():
        run_manager.submit(run_id)
        await asyncio.sleep(0.02)
        await run_manager.shutdown()

    asyncio.run(go())
    run, _ = _load(run_id)
    assert run.status == RunStatus.CANCELLED

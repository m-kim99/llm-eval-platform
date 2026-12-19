"""실행(Run) 엔진.

- 실행 하나 = 프롬프트 버전 × 데이터셋 전체 케이스.
- 실행 간 동시성은 전역 세마포어(`max_parallel_runs`), 실행 내 케이스 동시성은 `run_concurrency` 로 제한한다.
- 케이스마다 결과를 바로 저장하고 진행률(completed_cases)을 원자적으로 올리므로
  UI 는 폴링만으로 실시간 진행 상황을 볼 수 있다.
- 어떤 경우에도 실행이 `running` 상태로 남지 않도록 종료 상태를 반드시 기록한다.
"""

from __future__ import annotations

import asyncio
import logging
import random
import time
from typing import Any

from sqlalchemy import select, update

from ..config import get_settings
from ..db import session_scope
from ..models import PromptVersion, Run, RunResult, RunStatus, TestCase, utcnow
from ..providers.base import CompletionRequest, CompletionResponse, ProviderError
from . import templating

logger = logging.getLogger(__name__)

RESTART_ERROR = "서버 재시작으로 중단됨"


class _RunAbort(Exception):
    """실행 자체를 시작할 수 없는 경우(프롬프트 버전 삭제 등)."""


def _scorer_names(scorers: list[dict[str, Any]]) -> list[str]:
    names: list[str] = []
    for spec in scorers or []:
        name = spec.get("name") or spec.get("type")
        if name and name not in names:
            names.append(str(name))
    return names


def _result_to_dict(r: RunResult) -> dict[str, Any]:
    return {
        "status": r.status,
        "overall_score": r.overall_score,
        "passed": r.passed,
        "latency_ms": r.latency_ms,
        "input_tokens": r.input_tokens,
        "output_tokens": r.output_tokens,
        "cost_usd": r.cost_usd,
        "scores": r.scores or {},
        "tags": (r.case_snapshot or {}).get("tags") or [],
    }


class RunManager:
    def __init__(self) -> None:
        self._tasks: dict[int, asyncio.Task[None]] = {}
        self._run_semaphore: asyncio.Semaphore | None = None
        self._sem_loop: asyncio.AbstractEventLoop | None = None

    # ------------------------------------------------------------------ 공개 API
    def _semaphore(self) -> asyncio.Semaphore:
        loop = asyncio.get_running_loop()
        if self._run_semaphore is None or self._sem_loop is not loop:
            self._run_semaphore = asyncio.Semaphore(get_settings().max_parallel_runs)
            self._sem_loop = loop
        return self._run_semaphore

    def submit(self, run_id: int, *, simulate_delay: bool = True) -> None:
        """실행을 백그라운드 작업으로 예약한다(이벤트 루프 안에서 호출)."""
        if self.is_active(run_id):
            return
        task = asyncio.get_running_loop().create_task(
            self._guarded(run_id, simulate_delay), name=f"run-{run_id}"
        )
        self._tasks[run_id] = task
        task.add_done_callback(lambda t, rid=run_id: self._on_done(rid, t))

    def _on_done(self, run_id: int, task: asyncio.Task[None]) -> None:
        if self._tasks.get(run_id) is task:
            self._tasks.pop(run_id, None)
        if not task.cancelled() and task.exception() is not None:  # pragma: no cover - 방어
            logger.error("실행 %s 작업이 예외로 종료: %s", run_id, task.exception())

    def cancel(self, run_id: int) -> bool:
        task = self._tasks.get(run_id)
        if task is not None and not task.done():
            task.cancel()
            return True
        # 작업은 없는데 DB 상 대기 중이면 바로 취소 처리
        with session_scope() as s:
            run = s.get(Run, run_id)
            if run is not None and run.status in RunStatus.ACTIVE:
                run.status = RunStatus.CANCELLED
                run.finished_at = utcnow()
                return True
        return False

    async def wait(self, run_id: int) -> None:
        task = self._tasks.get(run_id)
        if task is not None:
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                if not task.cancelled():
                    raise

    def is_active(self, run_id: int) -> bool:
        task = self._tasks.get(run_id)
        return task is not None and not task.done()

    async def shutdown(self) -> None:
        tasks = [t for t in self._tasks.values() if not t.done()]
        for t in tasks:
            t.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._tasks.clear()

    def recover_interrupted(self) -> int:
        """재시작 시 대기/실행 중으로 남은 실행을 실패 처리한다."""
        with session_scope() as s:
            runs = s.scalars(select(Run).where(Run.status.in_(RunStatus.ACTIVE))).all()
            for run in runs:
                run.status = RunStatus.FAILED
                run.error = RESTART_ERROR
                run.finished_at = utcnow()
            return len(runs)

    async def run_now(self, run_id: int, simulate_delay: bool = False) -> None:
        """현재 코루틴에서 바로 실행한다(시드/테스트용)."""
        await self._execute(run_id, simulate_delay)

    # ------------------------------------------------------------------ 내부
    async def _guarded(self, run_id: int, simulate_delay: bool) -> None:
        try:
            async with self._semaphore():
                await self._execute(run_id, simulate_delay)
        except asyncio.CancelledError:
            # 슬롯을 기다리다(queued) 취소되면 _execute 가 돌지 않으므로 여기서 종료 상태를 기록한다.
            self._mark_cancelled_if_active(run_id)
            raise

    def _mark_cancelled_if_active(self, run_id: int) -> None:
        try:
            with session_scope() as s:
                run = s.get(Run, run_id)
                if run is not None and run.status in RunStatus.ACTIVE:
                    run.status = RunStatus.CANCELLED
                    run.finished_at = utcnow()
        except Exception:  # pragma: no cover - 방어
            logger.exception("실행 %s 취소 상태 기록 실패", run_id)

    async def _execute(self, run_id: int, simulate_delay: bool) -> None:
        settings = get_settings()
        scorer_names: list[str] = []
        try:
            with session_scope() as s:
                run = s.get(Run, run_id)
                if run is None:
                    raise _RunAbort(f"실행 {run_id} 을(를) 찾을 수 없습니다")
                if run.status in RunStatus.FINISHED:
                    return
                run.status = RunStatus.RUNNING
                run.started_at = utcnow()
                run.error = None
                scorer_names = _scorer_names(run.scorers)
                version = s.get(PromptVersion, run.prompt_version_id) if run.prompt_version_id else None
                if version is None:
                    raise _RunAbort("프롬프트 버전이 삭제되어 실행할 수 없습니다")
                if run.dataset_id is None:
                    raise _RunAbort("데이터셋이 삭제되어 실행할 수 없습니다")
                cases = s.scalars(
                    select(TestCase)
                    .where(TestCase.dataset_id == run.dataset_id)
                    .order_by(TestCase.position, TestCase.id)
                ).all()
                run.total_cases = len(cases)
                run.completed_cases = 0
                run.error_cases = 0
                ctx = {
                    "provider": run.provider,
                    "model": run.model,
                    "params": dict(run.params or {}),
                    "scorers": list(run.scorers or []),
                    "judge": dict(run.judge or {})
                    or {"provider": settings.judge_provider, "model": settings.judge_model},
                    "pass_threshold": run.pass_threshold,
                    "system_prompt": version.system_prompt or "",
                    "template": version.template or "",
                }
                case_data = [
                    {
                        "id": c.id,
                        "position": idx,
                        "inputs": dict(c.inputs or {}),
                        "expected_output": c.expected_output,
                        "criteria": dict(c.criteria or {}),
                        "tags": list(c.tags or []),
                    }
                    for idx, c in enumerate(cases)
                ]
            # 기존 결과(재실행 대비) 제거
            with session_scope() as s:
                for old in s.scalars(select(RunResult).where(RunResult.run_id == run_id)).all():
                    s.delete(old)

            from ..providers.registry import get_provider

            provider = get_provider(ctx["provider"], latency_scale=None if simulate_delay else 0.0)
            case_sem = asyncio.Semaphore(settings.run_concurrency)

            async def one(case: dict[str, Any]) -> None:
                async with case_sem:
                    await self._run_case(run_id, provider, ctx, case, simulate_delay)

            await asyncio.gather(*(one(c) for c in case_data))
            self._finalize(run_id, scorer_names, RunStatus.COMPLETED)
        except asyncio.CancelledError:
            self._finalize(run_id, scorer_names, RunStatus.CANCELLED)
            raise
        except _RunAbort as exc:
            self._finalize(run_id, scorer_names, RunStatus.FAILED, str(exc))
        except Exception as exc:  # noqa: BLE001 - 어떤 경우에도 running 으로 남기지 않는다
            logger.exception("실행 %s 실패", run_id)
            self._finalize(run_id, scorer_names, RunStatus.FAILED, f"실행 중 오류: {exc}")

    async def _call_with_retry(
        self, provider: Any, request_kwargs: dict[str, Any], params: dict[str, Any], simulate_delay: bool
    ) -> CompletionResponse:
        settings = get_settings()
        attempt = 0
        while True:
            req = CompletionRequest(**request_kwargs, extra={**params, "_attempt": attempt})
            try:
                return await asyncio.wait_for(provider.complete(req), timeout=settings.request_timeout_s)
            except TimeoutError as exc:
                err: ProviderError = ProviderError(
                    f"응답 시간 초과({settings.request_timeout_s:g}초)", retryable=True
                )
                err.__cause__ = exc
            except ProviderError as exc:
                err = exc
            if not err.retryable or attempt >= settings.max_retries:
                if attempt:
                    raise ProviderError(f"{err} (재시도 {attempt}회 후 실패)", retryable=False) from err
                raise err
            delay = settings.retry_base_delay_s * (2**attempt)
            delay += random.uniform(0, delay * 0.25)
            if not simulate_delay:
                delay = min(delay, 0.05)
            await asyncio.sleep(delay)
            attempt += 1

    async def _run_case(
        self, run_id: int, provider: Any, ctx: dict[str, Any], case: dict[str, Any], simulate_delay: bool
    ) -> None:
        from ..scoring.registry import combine, score_case
        from .pricing import cost_usd

        params = ctx["params"]
        rendered = ""
        rendered_system = ""
        output = ""
        status = "ok"
        error: str | None = None
        latency_ms = 0.0
        in_tok = out_tok = 0
        cost = 0.0
        scores: dict[str, Any] = {}
        overall: float | None = None
        passed = False

        try:
            rendered_system = templating.render(ctx["system_prompt"], case["inputs"])
            rendered = templating.render(ctx["template"], case["inputs"])
        except templating.TemplateError as exc:
            status, error = "error", str(exc)

        if status == "ok":
            started = time.perf_counter()
            try:
                max_tokens = params.get("max_tokens", 1024)
                resp = await self._call_with_retry(
                    provider,
                    {
                        "model": ctx["model"],
                        "prompt": rendered,
                        "system": rendered_system,
                        "max_tokens": int(max_tokens) if max_tokens else 1024,
                        "temperature": params.get("temperature"),
                        "hints": {
                            "expected_output": case["expected_output"],
                            "criteria": case["criteria"],
                            "template": ctx["template"],
                        },
                    },
                    params,
                    simulate_delay,
                )
                output = resp.text or ""
                latency_ms = resp.latency_ms or (time.perf_counter() - started) * 1000
                in_tok, out_tok = int(resp.input_tokens or 0), int(resp.output_tokens or 0)
                cost = float(cost_usd(ctx["model"], in_tok, out_tok))
            except ProviderError as exc:
                status, error = "error", str(exc)
                latency_ms = (time.perf_counter() - started) * 1000

        if status == "ok":
            try:
                scores = await score_case(
                    ctx["scorers"],
                    output=output,
                    expected=case["expected_output"],
                    inputs=case["inputs"],
                    criteria=case["criteria"],
                    prompt=rendered,
                    judge=ctx["judge"],
                )
                overall, passed = combine(scores, ctx["pass_threshold"])
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                status, error = "error", f"채점 오류: {exc}"

        with session_scope() as s:
            s.add(
                RunResult(
                    run_id=run_id,
                    test_case_id=case["id"],
                    position=case["position"],
                    case_snapshot={
                        "inputs": case["inputs"],
                        "expected_output": case["expected_output"],
                        "criteria": case["criteria"],
                        "tags": case["tags"],
                    },
                    system_prompt=rendered_system,
                    rendered_prompt=rendered,
                    output=output,
                    status=status,
                    error=error,
                    latency_ms=round(latency_ms, 2),
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    cost_usd=cost,
                    scores=scores,
                    overall_score=overall,
                    passed=bool(passed) if status == "ok" else False,
                )
            )
            values: dict[str, Any] = {"completed_cases": Run.completed_cases + 1}
            if status == "error":
                values["error_cases"] = Run.error_cases + 1
            s.execute(update(Run).where(Run.id == run_id).values(**values))

    def _finalize(self, run_id: int, scorer_names: list[str], status: str, error: str | None = None) -> None:
        from .aggregation import summarize

        try:
            with session_scope() as s:
                run = s.get(Run, run_id)
                if run is None:
                    return
                results = s.scalars(
                    select(RunResult).where(RunResult.run_id == run_id).order_by(RunResult.position)
                ).all()
                dicts = [_result_to_dict(r) for r in results]
                names = scorer_names or _scorer_names(run.scorers)
                try:
                    run.summary = summarize(dicts, names) if dicts else {}
                except Exception as exc:  # noqa: BLE001
                    logger.exception("요약 계산 실패")
                    run.summary = {}
                    error = error or f"요약 계산 오류: {exc}"
                if status == RunStatus.COMPLETED and results and all(r.status == "error" for r in results):
                    status = RunStatus.FAILED
                    error = error or next((r.error for r in results if r.error), None) or "모든 케이스 실패"
                run.status = status
                if error is not None or status != RunStatus.CANCELLED:
                    # 취소 시에는 API 가 남긴 취소 사유를 덮어쓰지 않는다
                    run.error = error
                run.finished_at = utcnow()
        except Exception:  # pragma: no cover - 최후 방어: 상태만이라도 기록
            logger.exception("실행 %s 종료 처리 실패", run_id)
            with session_scope() as s:
                s.execute(
                    update(Run)
                    .where(Run.id == run_id)
                    .values(status=RunStatus.FAILED, error=error or "종료 처리 오류", finished_at=utcnow())
                )


run_manager = RunManager()

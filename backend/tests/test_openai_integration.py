"""실제 HTTP 경로 통합 테스트.

진짜 API 키 없이 OpenAI 호환 가짜 서버(uvicorn, 백그라운드 스레드)를 띄우고,
앱의 `openai` / `ollama` 프로바이더가 실제 HTTP 요청으로 답변·채점·재시도·토큰/비용 기록까지
끝까지 동작하는지 API 를 통해 검증한다.
"""

from __future__ import annotations

import socket
import threading
import time
from collections.abc import Iterator
from typing import Any

import pytest
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.scoring.judge import JUDGE_SYSTEM

TEST_KEY = "test-key"
RETRY_MARKER = "RETRY_MARKER_503"
ANSWER_USAGE = {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150}
JUDGE_USAGE = {"prompt_tokens": 300, "completion_tokens": 20, "total_tokens": 320}

CASES = [
    {
        "inputs": {"question": "환불은 어떻게 하나요?"},
        "expected_output": "수령 후 7일 이내에 마이페이지에서 환불 신청을 하시면 됩니다.",
        "criteria": {"must_include": ["환불"]},
        "tags": ["환불"],
    },
    {
        "inputs": {"question": f"배송은 얼마나 걸리나요? {RETRY_MARKER}"},
        "expected_output": "결제 후 영업일 기준 2~3일 내에 배송됩니다.",
        "criteria": {"must_include": ["배송"]},
        "tags": ["배송"],
    },
]
SCORERS = [
    {"type": "similarity", "weight": 1.0, "threshold": 0.3, "params": {}},
    {"type": "llm_judge", "weight": 1.0, "threshold": 0.5, "params": {"rubric": "정확성과 간결성"}},
]


# --------------------------------------------------------------------------- 가짜 서버
class FakeOpenAI:
    """OpenAI Chat Completions 를 흉내 내는 작은 HTTP 서버."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self._failed_once: set[str] = set()
        self._lock = threading.Lock()
        self.app = self._build_app()
        self.port = _free_port()
        self.server = uvicorn.Server(
            uvicorn.Config(self.app, host="127.0.0.1", port=self.port, log_level="warning", lifespan="off")
        )
        self.thread = threading.Thread(target=self.server.run, name="fake-openai", daemon=True)

    # 요청 구분 헬퍼
    @staticmethod
    def is_judge(body: dict[str, Any]) -> bool:
        msgs = body.get("messages") or []
        system = next((m.get("content", "") for m in msgs if m.get("role") == "system"), "")
        user = next((m.get("content", "") for m in msgs if m.get("role") == "user"), "")
        return system == JUDGE_SYSTEM or "## 평가 대상 답변" in user

    def answer_requests(self) -> list[dict[str, Any]]:
        return [r for r in self.requests if r["status"] == 200 and not r["judge"]]

    def judge_requests(self) -> list[dict[str, Any]]:
        return [r for r in self.requests if r["status"] == 200 and r["judge"]]

    def _build_app(self) -> FastAPI:
        app = FastAPI()

        async def handle(request: Request, *, require_key: bool, flavor: str) -> JSONResponse:
            body = await request.json()
            auth = request.headers.get("authorization")
            judge = self.is_judge(body)
            user = next((m.get("content", "") for m in body.get("messages", []) if m.get("role") == "user"), "")
            record: dict[str, Any] = {"flavor": flavor, "auth": auth, "body": body, "judge": judge}

            def done(status: int, payload: dict[str, Any]) -> JSONResponse:
                record["status"] = status
                with self._lock:
                    self.requests.append(record)
                return JSONResponse(payload, status_code=status)

            if require_key and auth != f"Bearer {TEST_KEY}":
                return done(401, {"error": {"message": "Incorrect API key provided", "type": "invalid_request_error"}})

            # 특정 입력은 첫 호출에만 503 → 실행 엔진의 재시도를 확인
            if not judge and RETRY_MARKER in user:
                key = f"{flavor}:{body.get('model')}"
                with self._lock:
                    first = key not in self._failed_once
                    self._failed_once.add(key)
                if first:
                    return done(503, {"error": {"message": "Service Unavailable (fake)", "type": "server_error"}})

            if judge:
                content = '{"score": 4, "reasoning": "가짜 채점관: 대체로 정확함"}'
                usage = JUDGE_USAGE
            else:
                question = user.split("질문:", 1)[-1].strip()
                content = f"[fake:{body.get('model')}] {question} 에 대한 답변입니다."
                usage = ANSWER_USAGE
            return done(
                200,
                {
                    "id": "chatcmpl-fake",
                    "object": "chat.completion",
                    "created": int(time.time()),
                    "model": body.get("model"),
                    "choices": [
                        {"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}
                    ],
                    "usage": usage,
                },
            )

        @app.post("/v1/chat/completions")
        async def openai_chat(request: Request) -> JSONResponse:
            return await handle(request, require_key=True, flavor="openai")

        @app.post("/ollama/v1/chat/completions")
        async def ollama_chat(request: Request) -> JSONResponse:
            return await handle(request, require_key=False, flavor="ollama")

        return app

    def start(self) -> None:
        self.thread.start()
        deadline = time.monotonic() + 10
        while not self.server.started:
            assert self.thread.is_alive(), "가짜 서버 기동 실패"
            assert time.monotonic() < deadline, "가짜 서버가 제시간에 뜨지 않음"
            time.sleep(0.02)

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=5)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def fake_server() -> Iterator[FakeOpenAI]:
    server = FakeOpenAI()
    server.start()
    yield server
    server.stop()


def _reset_providers() -> None:
    from app.config import get_settings
    from app.providers import registry

    get_settings.cache_clear()
    registry.reset()


@pytest.fixture
def fake_env(fake_server: FakeOpenAI, monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeOpenAI]:
    """앱이 가짜 서버를 보도록 환경 변수를 바꾸고, 끝나면 원래대로 돌린다."""
    fake_server.requests.clear()
    fake_server._failed_once.clear()
    base = f"http://127.0.0.1:{fake_server.port}"
    monkeypatch.setenv("OPENAI_API_KEY", TEST_KEY)
    monkeypatch.setenv("OPENAI_BASE_URL", f"{base}/v1")
    monkeypatch.setenv("OLLAMA_BASE_URL", f"{base}/ollama/v1")
    monkeypatch.setenv("RETRY_BASE_DELAY_S", "0.01")
    monkeypatch.setenv("MAX_RETRIES", "3")
    _reset_providers()
    yield fake_server
    monkeypatch.undo()
    _reset_providers()


# --------------------------------------------------------------------------- API 헬퍼
def _setup(client) -> tuple[int, int]:  # noqa: ANN001
    resp = client.post(
        "/api/prompts",
        json={
            "name": "통합 테스트 프롬프트",
            "description": "가짜 OpenAI 서버",
            "tags": ["integration"],
            "system_prompt": "당신은 간결하게 답하는 상담원입니다.",
            "template": "질문: {{question}}",
            "notes": "v1",
        },
    )
    assert resp.status_code in (200, 201), resp.text
    body = resp.json()
    version_id = None
    for key in ("latest_version", "version"):
        if isinstance(body.get(key), dict) and "id" in body[key]:
            version_id = body[key]["id"]
    if version_id is None:
        versions = body.get("versions") or client.get(f"/api/prompts/{body['id']}").json().get("versions", [])
        version_id = max(versions, key=lambda v: v.get("version", 0))["id"]

    resp = client.post("/api/datasets", json={"name": "통합 테스트 데이터셋", "cases": CASES})
    assert resp.status_code in (200, 201), resp.text
    return version_id, resp.json()["id"]


def _create_run(client, version_id: int, ds_id: int, provider: str, model: str) -> int:  # noqa: ANN001
    resp = client.post(
        "/api/runs",
        json={
            "prompt_version_id": version_id,
            "dataset_id": ds_id,
            "models": [{"provider": provider, "model": model}],
            "scorers": SCORERS,
            "judge": {"provider": provider, "model": model},
            "params": {"max_tokens": 256, "temperature": 0.2},
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()[0]["id"]


def _wait(client, run_id: int, timeout: float = 20.0) -> dict[str, Any]:  # noqa: ANN001
    deadline = time.monotonic() + timeout
    while True:
        run = client.get(f"/api/runs/{run_id}").json()
        if run["status"] in ("completed", "failed", "cancelled"):
            return run
        assert time.monotonic() < deadline, f"실행 {run_id} 이 제시간에 끝나지 않음: {run['status']}"
        time.sleep(0.05)


# --------------------------------------------------------------------------- 테스트
def test_meta_reports_openai_configured(fake_env, client):  # noqa: ANN001
    providers = {p["name"]: p for p in client.get("/api/meta").json()["providers"]}
    assert providers["openai"]["configured"] is True
    assert "gpt-4o-mini" in providers["openai"]["models"]
    assert providers["ollama"]["configured"] is True


def test_openai_run_end_to_end(fake_env: FakeOpenAI, client):  # noqa: ANN001
    version_id, ds_id = _setup(client)
    run_id = _create_run(client, version_id, ds_id, "openai", "gpt-4o-mini")
    run = _wait(client, run_id)
    assert run["status"] == "completed", run
    assert run["error_cases"] == 0
    assert run["completed_cases"] == run["total_cases"] == 2

    results = client.get(f"/api/runs/{run_id}/results").json()
    assert len(results) == 2
    expected_cost = (100 * 0.15 + 50 * 0.6) / 1_000_000  # gpt-4o-mini 단가
    for r in results:
        assert r["status"] == "ok", r
        # 답변은 가짜 서버가 만든 것
        assert r["output"].startswith("[fake:gpt-4o-mini]"), r["output"]
        assert r["case_snapshot"]["inputs"]["question"].split(" RETRY")[0] in r["output"]
        # 토큰/비용 기록
        assert r["input_tokens"] == 100 and r["output_tokens"] == 50
        assert r["cost_usd"] == pytest.approx(expected_cost)
        assert r["latency_ms"] > 0
        # 채점: 유사도 + LLM 심사위원(4점 → 0.75)
        sim = r["scores"]["similarity"]
        assert sim["skipped"] is False and 0.0 <= sim["score"] <= 1.0
        judge = r["scores"]["llm_judge"]
        assert judge["skipped"] is False, judge
        assert judge["score"] == pytest.approx(0.75)
        assert judge["passed"] is True
        assert judge["details"]["judge"] == "openai"
        assert judge["details"]["raw_score"] == 4
        assert judge["details"]["input_tokens"] == 300
        assert "가짜 채점관" in judge["reason"]

    # 요청 검증: 인증 헤더, 메시지 구성, 파라미터
    answers = fake_env.answer_requests()
    judges = fake_env.judge_requests()
    assert len(answers) == 2 and len(judges) == 2
    for req in fake_env.requests:
        assert req["flavor"] == "openai"
        assert req["auth"] == f"Bearer {TEST_KEY}"
        assert req["body"]["model"] == "gpt-4o-mini"
    for req in answers:
        msgs = req["body"]["messages"]
        assert msgs[0] == {"role": "system", "content": "당신은 간결하게 답하는 상담원입니다."}
        assert msgs[1]["role"] == "user" and msgs[1]["content"].startswith("질문: ")
        assert req["body"]["max_tokens"] == 256
        assert req["body"]["temperature"] == pytest.approx(0.2)
    for req in judges:
        assert req["body"]["messages"][0]["content"] == JUDGE_SYSTEM
        assert req["body"]["temperature"] == 0.0
        assert "정확성과 간결성" in req["body"]["messages"][1]["content"]  # 루브릭 전달

    # 재시도: 마커 입력은 첫 호출 503 → 재시도 후 성공
    failed = [r for r in fake_env.requests if r["status"] == 503]
    assert len(failed) == 1
    assert RETRY_MARKER in failed[0]["body"]["messages"][-1]["content"]
    retried_ok = [r for r in answers if RETRY_MARKER in r["body"]["messages"][-1]["content"]]
    assert len(retried_ok) == 1

    # 요약에도 비용/토큰이 반영
    summary = run["summary"]
    assert summary["tokens"]["input"] == 200 and summary["tokens"]["output"] == 100
    assert summary["cost_usd"] == pytest.approx(2 * expected_cost, abs=1e-6)


def test_openai_wrong_key_fails_without_retry(fake_env: FakeOpenAI, client, monkeypatch):  # noqa: ANN001
    monkeypatch.setenv("OPENAI_API_KEY", "wrong-key")
    _reset_providers()
    version_id, ds_id = _setup(client)
    run_id = _create_run(client, version_id, ds_id, "openai", "gpt-4o-mini")
    run = _wait(client, run_id)
    assert run["status"] == "failed", run
    assert "401" in (run["error"] or "")
    results = client.get(f"/api/runs/{run_id}/results").json()
    assert all(r["status"] == "error" and "401" in r["error"] for r in results)
    # 401 은 재시도 대상이 아니므로 케이스당 정확히 1번만 호출
    assert len(fake_env.requests) == len(CASES)
    assert all(r["status"] == 401 for r in fake_env.requests)


def test_ollama_run_without_key(fake_env: FakeOpenAI, client):  # noqa: ANN001
    version_id, ds_id = _setup(client)
    run_id = _create_run(client, version_id, ds_id, "ollama", "llama3.1")
    run = _wait(client, run_id)
    assert run["status"] == "completed", run
    assert run["error_cases"] == 0

    results = client.get(f"/api/runs/{run_id}/results").json()
    for r in results:
        assert r["status"] == "ok", r
        assert r["output"].startswith("[fake:llama3.1]")
        assert r["input_tokens"] == 100 and r["output_tokens"] == 50
        assert r["cost_usd"] == 0.0  # 로컬 모델은 단가표에 없음 → 0
        assert r["scores"]["llm_judge"]["score"] == pytest.approx(0.75)
        assert r["scores"]["llm_judge"]["details"]["judge"] == "ollama"

    assert fake_env.requests, "ollama 요청이 가짜 서버에 도달하지 않음"
    for req in fake_env.requests:
        assert req["flavor"] == "ollama"
        assert req["auth"] is None  # 키 없이 호출
    assert len([r for r in fake_env.requests if r["status"] == 503]) == 1
    assert len(fake_env.judge_requests()) == 2

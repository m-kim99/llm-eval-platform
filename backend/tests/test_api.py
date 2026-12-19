"""API 종단 간 테스트 (mock 프로바이더만 사용)."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

import pytest

SCORERS = [
    {"type": "contains", "weight": 1.0, "threshold": 1.0, "params": {"use_criteria": True}},
    {"type": "similarity", "weight": 1.0, "threshold": 0.3, "params": {}},
    {"type": "llm_judge", "weight": 1.0, "threshold": 0.5, "params": {"rubric": "정확성과 간결성을 평가"}},
]

CASES = [
    {
        "inputs": {"question": "환불은 어떻게 하나요?"},
        "expected_output": "수령 후 7일 이내에 마이페이지에서 환불 신청을 하시면 됩니다.",
        "criteria": {"must_include": ["환불"]},
        "tags": ["환불"],
    },
    {
        "inputs": {"question": "배송은 얼마나 걸리나요?"},
        "expected_output": "결제 후 영업일 기준 2~3일 내에 배송됩니다.",
        "criteria": {"must_include": ["배송"]},
        "tags": ["배송"],
    },
    {
        "inputs": {"question": "비밀번호를 잊어버렸어요."},
        "expected_output": "로그인 화면의 비밀번호 찾기에서 이메일 인증 후 재설정할 수 있습니다.",
        "criteria": {"must_include": ["비밀번호"]},
        "tags": ["계정"],
    },
]


def _version_id(client, prompt: dict[str, Any]) -> int:  # noqa: ANN001
    for key in ("latest_version", "version"):
        if isinstance(prompt.get(key), dict) and "id" in prompt[key]:
            return prompt[key]["id"]
    versions = prompt.get("versions")
    if not versions:
        versions = client.get(f"/api/prompts/{prompt['id']}").json().get("versions", [])
    assert versions, prompt
    return max(versions, key=lambda v: v.get("version", 0))["id"]


def _create_prompt(client, name: str = "테스트 프롬프트") -> tuple[int, int]:  # noqa: ANN001
    resp = client.post(
        "/api/prompts",
        json={
            "name": name,
            "description": "테스트용",
            "tags": ["test"],
            "system_prompt": "당신은 친절한 상담원입니다.",
            "template": "질문: {{question}}",
            "notes": "v1",
        },
    )
    assert resp.status_code in (200, 201), resp.text
    body = resp.json()
    return body["id"], _version_id(client, body)


def _create_dataset(client, name: str = "테스트 데이터셋") -> int:  # noqa: ANN001
    resp = client.post("/api/datasets", json={"name": name, "description": "3건", "cases": CASES})
    assert resp.status_code in (200, 201), resp.text
    ds_id = resp.json()["id"]
    detail = client.get(f"/api/datasets/{ds_id}")
    assert detail.status_code == 200
    data = detail.json()
    count = data.get("case_count", len(data.get("cases", [])))
    assert count == 3, data
    return ds_id


def _wait(client, run_id: int, timeout: float = 10.0) -> dict[str, Any]:  # noqa: ANN001
    deadline = time.monotonic() + timeout
    while True:
        run = client.get(f"/api/runs/{run_id}").json()
        if run["status"] in ("completed", "failed", "cancelled"):
            return run
        assert time.monotonic() < deadline, f"실행 {run_id} 이 제시간에 끝나지 않음: {run['status']}"
        time.sleep(0.1)


@pytest.fixture
def finished_runs(client):  # noqa: ANN001
    _, version_id = _create_prompt(client)
    ds_id = _create_dataset(client)
    resp = client.post(
        "/api/runs",
        json={
            "prompt_version_id": version_id,
            "dataset_id": ds_id,
            "models": [
                {"provider": "mock", "model": "mock-small"},
                {"provider": "mock", "model": "mock-large"},
            ],
            "scorers": SCORERS,
        },
    )
    assert resp.status_code == 201, resp.text
    created = resp.json()
    assert len(created) == 2
    runs = [_wait(client, r["id"]) for r in created]
    return runs


def test_run_end_to_end(client, finished_runs):  # noqa: ANN001
    for run in finished_runs:
        assert run["status"] == "completed", run
        assert run["total_cases"] == 3
        assert run["completed_cases"] == 3

        results = client.get(f"/api/runs/{run['id']}/results")
        assert results.status_code == 200
        rows = results.json()
        assert len(rows) == 3
        for row in rows:
            assert row["output"]
            assert row["overall_score"] is not None
            assert 0.0 <= row["overall_score"] <= 1.0
            assert set(row["scores"]) >= {"contains", "similarity", "llm_judge"} or len(row["scores"]) == 3
            assert row["rendered_prompt"].startswith("질문: ")

    run_id = finished_runs[0]["id"]
    csv_resp = client.get(f"/api/runs/{run_id}/export.csv")
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.headers["content-type"]
    lines = csv_resp.content.decode("utf-8-sig").strip().splitlines()
    assert len(lines) >= 4  # 헤더 + 3건


def test_compare_and_dashboard(client, finished_runs):  # noqa: ANN001
    a, b = (r["id"] for r in finished_runs)
    resp = client.get(f"/api/compare?run_ids={a},{b}")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert len(body["runs"]) == 2
    assert body.get("rows") or body.get("cases")

    dash = client.get("/api/dashboard")
    assert dash.status_code == 200
    assert isinstance(dash.json(), dict)

    bad = client.get("/api/compare?run_ids=abc")
    assert bad.status_code in (400, 422)


def test_cancel_finished_conflict(client, finished_runs):  # noqa: ANN001
    resp = client.post(f"/api/runs/{finished_runs[0]['id']}/cancel")
    assert resp.status_code == 409
    assert resp.json()["detail"]


def test_meta_and_health(client):  # noqa: ANN001
    meta = client.get("/api/meta")
    assert meta.status_code == 200
    assert meta.json()
    health = client.get("/api/health")
    assert health.status_code == 200


def test_not_found(client):  # noqa: ANN001
    assert client.get("/api/runs/99999").status_code == 404
    assert client.get("/api/runs/99999/results").status_code == 404
    assert client.get("/api/prompts/99999").status_code == 404
    assert client.get("/api/datasets/99999").status_code == 404
    assert client.post("/api/runs/99999/cancel").status_code == 404


def test_validation_unknown_scorer(client):  # noqa: ANN001
    _, version_id = _create_prompt(client, "검증 프롬프트")
    ds_id = _create_dataset(client, "검증 데이터셋")
    resp = client.post(
        "/api/runs",
        json={
            "prompt_version_id": version_id,
            "dataset_id": ds_id,
            "models": [{"provider": "mock", "model": "mock-small"}],
            "scorers": [{"type": "no_such_scorer"}],
        },
    )
    assert resp.status_code == 422, resp.text

    missing_models = client.post(
        "/api/runs",
        json={"prompt_version_id": version_id, "dataset_id": ds_id, "models": [], "scorers": SCORERS},
    )
    assert missing_models.status_code == 422


def test_dataset_import_jsonl(client):  # noqa: ANN001
    ds_id = _create_dataset(client, "가져오기 데이터셋")
    payload = "\n".join(json.dumps(c, ensure_ascii=False) for c in CASES[:2]).encode("utf-8")
    resp = client.post(
        f"/api/datasets/{ds_id}/import",
        files={"file": ("cases.jsonl", payload, "application/jsonl")},
    )
    assert resp.status_code in (200, 201), resp.text
    data = client.get(f"/api/datasets/{ds_id}").json()
    count = data.get("case_count", len(data.get("cases", [])))
    assert count == 5, data


def test_root_without_frontend(client):  # noqa: ANN001
    resp = client.get("/")
    assert resp.status_code == 200
    assert "docs" in resp.json()


def test_seed_demo(fresh_db):  # noqa: ANN001
    from sqlalchemy import func, select

    from app import db
    from app.models import Prompt, Run
    from app.services import seed

    counts = asyncio.run(seed.seed_demo())
    assert counts["prompts"] >= 3
    assert counts["datasets"] >= 3
    assert counts["runs"] > 0

    with db.session_scope() as session:
        statuses = session.scalars(select(Run.status)).all()
        assert statuses and all(s == "completed" for s in statuses), statuses
        n_prompts = session.scalar(select(func.count(Prompt.id)))

    again = asyncio.run(seed.seed_demo())
    assert again.get("skipped") == 1
    with db.session_scope() as session:
        assert session.scalar(select(func.count(Prompt.id))) == n_prompts

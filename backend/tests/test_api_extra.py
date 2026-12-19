"""API 추가 테스트: CRUD 경계 조건, 실행 필터/결과 필터, 재실행/삭제/취소, 비교, 대시보드, SPA 폴백."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

import pytest

from app.config import get_settings
from app.providers import registry
from app.providers.base import CompletionRequest, CompletionResponse, LLMProvider

SIM = [{"type": "similarity", "weight": 1.0, "threshold": 0.3, "params": {}}]

CASES = [
    {"inputs": {"question": "환불?"}, "expected_output": "7일 이내 환불 가능합니다.", "tags": ["환불"]},
    {"inputs": {"question": "배송?"}, "expected_output": "2~3일 걸립니다.", "tags": ["배송"]},
    {"inputs": {"question": "비밀번호?"}, "expected_output": "비밀번호 찾기를 이용하세요.", "tags": ["계정"]},
]


# --------------------------------------------------------------------------- helpers
def _prompt(client, name: str, template: str = "질문: {{question}}") -> dict[str, Any]:  # noqa: ANN001
    resp = client.post("/api/prompts", json={"name": name, "template": template, "tags": [" a ", "a", "", "b"]})
    assert resp.status_code == 201, resp.text
    return resp.json()


def _dataset(client, name: str, cases: list[dict[str, Any]] | None = None) -> dict[str, Any]:  # noqa: ANN001
    resp = client.post("/api/datasets", json={"name": name, "cases": CASES if cases is None else cases})
    assert resp.status_code == 201, resp.text
    return resp.json()


def _start(client, version_id: int, dataset_id: int, models: list[tuple[str, str]], **extra: Any) -> list[dict]:  # noqa: ANN001
    body = {
        "prompt_version_id": version_id,
        "dataset_id": dataset_id,
        "models": [{"provider": p, "model": m} for p, m in models],
        "scorers": SIM,
        **extra,
    }
    resp = client.post("/api/runs", json=body)
    assert resp.status_code == 201, resp.text
    return resp.json()


def _wait(client, run_id: int, timeout: float = 10.0) -> dict[str, Any]:  # noqa: ANN001
    deadline = time.monotonic() + timeout
    while True:
        run = client.get(f"/api/runs/{run_id}").json()
        if run["status"] in ("completed", "failed", "cancelled"):
            return run
        assert time.monotonic() < deadline, run
        time.sleep(0.02)


class SlowProvider(LLMProvider):
    name = "slow"
    label = "Slow"

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        await asyncio.sleep(0.2)
        return CompletionResponse(text=request.hints.get("expected_output") or "", latency_ms=200)


class NoKeyProvider(LLMProvider):
    name = "nokey"
    label = "No key"

    def is_configured(self) -> bool:
        return False

    async def complete(self, request: CompletionRequest) -> CompletionResponse:  # pragma: no cover
        raise AssertionError("an unconfigured judge must not be called")


@pytest.fixture
def nokey_provider(monkeypatch):
    monkeypatch.setitem(registry._BUILDERS, "nokey", lambda _s: NoKeyProvider())
    registry._cache.pop("nokey", None)
    yield "nokey"
    registry._cache.pop("nokey", None)


@pytest.fixture
def slow_provider(monkeypatch):
    monkeypatch.setitem(registry._BUILDERS, "slow", lambda _s: SlowProvider())
    monkeypatch.setattr(get_settings(), "run_concurrency", 1)
    registry._cache.pop("slow", None)
    yield "slow"
    registry._cache.pop("slow", None)


# --------------------------------------------------------------------------- prompts
def test_prompt_crud_edge_cases(client):  # noqa: ANN001
    p = _prompt(client, "P1")
    assert p["tags"] == ["a", "b"]
    assert p["versions"][0]["version"] == 1 and p["versions"][0]["variables"] == ["question"]

    assert client.post("/api/prompts", json={"name": "P1", "template": "x"}).status_code == 409
    assert client.post("/api/prompts", json={"name": "  P1  ", "template": "x"}).status_code == 409
    assert client.post("/api/prompts", json={"name": "   ", "template": "x"}).status_code == 422
    assert client.post("/api/prompts", json={"name": "P2", "template": "  "}).status_code == 422
    assert client.post("/api/prompts", json={"name": "P2"}).status_code == 422

    _prompt(client, "P2")
    pid = p["id"]
    assert client.patch(f"/api/prompts/{pid}", json={"name": "P2"}).status_code == 409
    assert client.patch(f"/api/prompts/{pid}", json={"name": "  "}).status_code == 422
    # 자기 자신의 이름으로 바꾸는 건 충돌이 아니다
    assert client.patch(f"/api/prompts/{pid}", json={"name": "P1"}).status_code == 200
    patched = client.patch(f"/api/prompts/{pid}", json={"name": " P1-renamed ", "description": "d", "tags": ["x"]})
    assert patched.status_code == 200
    assert patched.json()["name"] == "P1-renamed"
    assert patched.json()["description"] == "d" and patched.json()["tags"] == ["x"]
    assert client.patch("/api/prompts/99999", json={"name": "z"}).status_code == 404

    v2 = client.post(
        f"/api/prompts/{pid}/versions",
        json={"system_prompt": "{{tone}} 톤", "template": "{{question}} / {{context}}", "notes": "n"},
    )
    assert v2.status_code == 201
    assert v2.json()["version"] == 2
    assert v2.json()["variables"] == ["tone", "question", "context"]
    assert client.post(f"/api/prompts/{pid}/versions", json={"template": " "}).status_code == 422
    assert client.post("/api/prompts/99999/versions", json={"template": "x"}).status_code == 404

    detail = client.get(f"/api/prompts/{pid}").json()
    assert [v["version"] for v in detail["versions"]] == [2, 1]
    ver = client.get(f"/api/prompt-versions/{v2.json()['id']}").json()
    assert ver["prompt_id"] == pid and ver["prompt_name"] == "P1-renamed"
    assert client.get("/api/prompt-versions/99999").status_code == 404

    listed = {x["name"]: x for x in client.get("/api/prompts").json()}
    assert listed["P1-renamed"]["latest_version"] == 2 and listed["P1-renamed"]["version_count"] == 2

    assert client.delete(f"/api/prompts/{pid}").json() == {"ok": True}
    assert client.get(f"/api/prompts/{pid}").status_code == 404
    assert client.delete(f"/api/prompts/{pid}").status_code == 404
    assert client.get(f"/api/prompt-versions/{v2.json()['id']}").status_code == 404


# --------------------------------------------------------------------------- datasets
def test_dataset_crud_edge_cases(client):  # noqa: ANN001
    d = _dataset(client, "D1", cases=[])
    did = d["id"]
    assert d["cases"] == []
    assert client.post("/api/datasets", json={"name": "D1"}).status_code == 409
    assert client.post("/api/datasets", json={"name": " "}).status_code == 422
    assert client.post("/api/datasets", json={"name": "D9", "cases": [{"inputs": {}}]}).status_code == 422
    _dataset(client, "D2", cases=[])
    assert client.patch(f"/api/datasets/{did}", json={"name": "D2"}).status_code == 409
    assert client.patch(f"/api/datasets/{did}", json={"name": ""}).status_code == 422
    ok = client.patch(f"/api/datasets/{did}", json={"name": "D1b", "description": "설명"})
    assert ok.status_code == 200 and ok.json()["name"] == "D1b" and ok.json()["description"] == "설명"
    assert client.patch("/api/datasets/99999", json={"name": "x"}).status_code == 404

    c1 = client.post(f"/api/datasets/{did}/cases", json={"inputs": {"q": "1"}, "tags": ["t", " t ", ""]})
    assert c1.status_code == 201 and c1.json()["position"] == 0 and c1.json()["tags"] == ["t"]
    c2 = client.post(f"/api/datasets/{did}/cases", json={"inputs": {"q": "2"}, "expected_output": "b"})
    assert c2.json()["position"] == 1
    assert client.post(f"/api/datasets/{did}/cases", json={"inputs": {}}).status_code == 422
    assert client.post("/api/datasets/99999/cases", json={"inputs": {"q": "1"}}).status_code == 404

    upd = client.put(
        f"/api/cases/{c1.json()['id']}",
        json={"inputs": {"q": "1'"}, "expected_output": "a", "criteria": {"must_include": ["a"]}, "tags": []},
    )
    assert upd.status_code == 200 and upd.json()["inputs"] == {"q": "1'"} and upd.json()["criteria"]
    assert client.put("/api/cases/99999", json={"inputs": {"q": "x"}}).status_code == 404
    assert client.delete(f"/api/cases/{c2.json()['id']}").json() == {"ok": True}
    assert client.delete(f"/api/cases/{c2.json()['id']}").status_code == 404

    # import → 기존 케이스 뒤에 이어 붙는다
    payload = "\n".join(json.dumps({"q": str(i)}) for i in range(3)).encode()
    imp = client.post(f"/api/datasets/{did}/import", files={"file": ("x.jsonl", payload, "application/jsonl")})
    assert imp.status_code == 200 and imp.json() == {"imported": 3}
    detail = client.get(f"/api/datasets/{did}").json()
    assert [c["position"] for c in detail["cases"]] == [0, 1, 2, 3]

    bad = client.post(f"/api/datasets/{did}/import", files={"file": ("x.jsonl", b'{"q": 1}\n{oops', "text/plain")})
    assert bad.status_code == 400 and "2번째 줄" in bad.json()["detail"]
    assert client.post(f"/api/datasets/{did}/import", files={"file": ("x.txt", b"hi", "text/plain")}).status_code == 400
    assert (
        client.post("/api/datasets/99999/import", files={"file": ("x.jsonl", b'{"q":1}', "text/plain")}).status_code
        == 404
    )

    exp = client.get(f"/api/datasets/{did}/export")
    assert exp.status_code == 200 and "ndjson" in exp.headers["content-type"]
    rows = [json.loads(line) for line in exp.text.strip().splitlines()]
    assert len(rows) == 4 and rows[0]["inputs"] == {"q": "1'"}
    # 내보낸 파일을 다시 가져올 수 있어야 한다(왕복)
    d3 = _dataset(client, "D3", cases=[])
    rt = client.post(f"/api/datasets/{d3['id']}/import", files={"file": ("r.jsonl", exp.content, "text/plain")})
    assert rt.json() == {"imported": 4}

    listed = {x["name"]: x for x in client.get("/api/datasets").json()}
    assert listed["D1b"]["case_count"] == 4 and listed["D2"]["case_count"] == 0

    assert client.delete(f"/api/datasets/{did}").json() == {"ok": True}
    assert client.get(f"/api/datasets/{did}").status_code == 404
    assert client.get(f"/api/datasets/{did}/export").status_code == 404


# --------------------------------------------------------------------------- runs
def test_create_run_validation(client):  # noqa: ANN001
    p = _prompt(client, "RV")
    vid = p["versions"][0]["id"]
    empty = _dataset(client, "RV-empty", cases=[])
    full = _dataset(client, "RV-full")
    base = {"prompt_version_id": vid, "dataset_id": full["id"], "models": [{"provider": "mock", "model": "m"}], "scorers": SIM}

    assert client.post("/api/runs", json={**base, "prompt_version_id": 99999}).status_code == 404
    assert client.post("/api/runs", json={**base, "dataset_id": 99999}).status_code == 404
    assert client.post("/api/runs", json={**base, "dataset_id": empty["id"]}).status_code == 400
    bad_provider = client.post("/api/runs", json={**base, "models": [{"provider": "nope", "model": "m"}]})
    assert bad_provider.status_code == 422 and "nope" in bad_provider.json()["detail"]
    bad_judge = client.post("/api/runs", json={**base, "judge": {"provider": "nope", "model": "j"}})
    assert bad_judge.status_code == 422
    assert client.post("/api/runs", json={**base, "scorers": []}).status_code == 422
    assert client.post("/api/runs", json={**base, "pass_threshold": 1.5}).status_code == 422
    assert client.post("/api/runs", json={**base, "params": {"max_tokens": 0}}).status_code == 422

    named = client.post(
        "/api/runs",
        json={**base, "name": "실험", "models": [{"provider": "mock", "model": "mock-small"}, {"provider": "mock", "model": "mock-large"}],
              "params": {"max_tokens": 64, "mock_error_rate": 0}, "judge": {"provider": "mock", "model": "mock-judge"}},
    )
    assert named.status_code == 201
    names = [r["name"] for r in named.json()]
    assert names == ["실험 · mock-small", "실험 · mock-large"]
    detail = client.get(f"/api/runs/{named.json()[0]['id']}").json()
    assert detail["params"]["max_tokens"] == 64 and detail["params"]["mock_error_rate"] == 0
    assert detail["judge"] == {"provider": "mock", "model": "mock-judge"}
    for r in named.json():
        _wait(client, r["id"])


def test_create_run_rejects_unconfigured_judge(client, nokey_provider, monkeypatch):  # noqa: ANN001
    """llm_judge 채점에 키 없는 심사위원을 쓰면 '전부 실패'한 실행 대신 422 로 막는다."""
    p = _prompt(client, "RJ")
    full = _dataset(client, "RJ-full")
    judge_scorer = [{"type": "llm_judge", "weight": 1.0, "threshold": 0.5, "params": {"rubric": "정확성"}}]
    base = {"prompt_version_id": p["versions"][0]["id"], "dataset_id": full["id"],
            "models": [{"provider": "mock", "model": "m"}], "scorers": judge_scorer}

    explicit = client.post("/api/runs", json={**base, "judge": {"provider": nokey_provider, "model": "j"}})
    assert explicit.status_code == 422 and nokey_provider in explicit.json()["detail"]

    # The server default judge (JUDGE_PROVIDER) is checked the same way.
    monkeypatch.setattr(get_settings(), "judge_provider", nokey_provider)
    default = client.post("/api/runs", json=base)
    assert default.status_code == 422 and nokey_provider in default.json()["detail"]
    assert client.get("/api/runs", params={"dataset_id": full["id"]}).json() == []  # nothing was queued

    # Without an llm_judge scorer the judge is never called, so it is not required.
    ok = client.post("/api/runs", json={**base, "scorers": SIM, "judge": {"provider": nokey_provider, "model": "j"}})
    assert ok.status_code == 201
    _wait(client, ok.json()[0]["id"])


def test_run_filters_and_result_filters(client):  # noqa: ANN001
    pa = _prompt(client, "FA")
    pb = _prompt(client, "FB", template="{{question}} / {{missing}}")
    ds = _dataset(client, "F-ds")
    ok_runs = _start(client, pa["versions"][0]["id"], ds["id"], [("mock", "mock-small")])
    bad_runs = _start(client, pb["versions"][0]["id"], ds["id"], [("mock", "mock-small")])
    ok_run = _wait(client, ok_runs[0]["id"])
    bad_run = _wait(client, bad_runs[0]["id"])
    assert ok_run["status"] == "completed" and bad_run["status"] == "failed"

    def ids(qs: str) -> set[int]:
        resp = client.get(f"/api/runs{qs}")
        assert resp.status_code == 200, resp.text
        return {r["id"] for r in resp.json()}

    assert ids("?status=completed") == {ok_run["id"]}
    assert ids("?status=failed") == {bad_run["id"]}
    assert ids("?status=running") == set()
    assert ids(f"?prompt_id={pa['id']}") == {ok_run["id"]}
    assert ids(f"?prompt_id={pb['id']}&status=failed") == {bad_run["id"]}
    assert ids(f"?dataset_id={ds['id']}") == {ok_run["id"], bad_run["id"]}
    assert len(ids("?limit=1")) == 1
    assert client.get("/api/runs?limit=0").status_code == 422

    all_res = client.get(f"/api/runs/{bad_run['id']}/results").json()
    errs = client.get(f"/api/runs/{bad_run['id']}/results?only_errors=true").json()
    failed = client.get(f"/api/runs/{bad_run['id']}/results?only_failed=true").json()
    assert len(all_res) == len(errs) == len(failed) == 3
    assert all(r["status"] == "error" and "missing" in r["error"] for r in errs)

    ok_all = client.get(f"/api/runs/{ok_run['id']}/results").json()
    ok_failed = client.get(f"/api/runs/{ok_run['id']}/results?only_failed=true").json()
    assert client.get(f"/api/runs/{ok_run['id']}/results?only_errors=true").json() == []
    assert {r["id"] for r in ok_failed} == {r["id"] for r in ok_all if not r["passed"]}
    assert [r["position"] for r in ok_all] == [0, 1, 2]

    csv_text = client.get(f"/api/runs/{bad_run['id']}/export.csv").content.decode("utf-8-sig")
    assert "missing" in csv_text and csv_text.splitlines()[0].startswith("position,inputs")
    assert client.get("/api/runs/99999/export.csv").status_code == 404


def test_rerun(client):  # noqa: ANN001
    p = _prompt(client, "RR")
    ds = _dataset(client, "RR-ds")
    src = _wait(client, _start(client, p["versions"][0]["id"], ds["id"], [("mock", "mock-medium")], tags=["t1"])[0]["id"])
    resp = client.post(f"/api/runs/{src['id']}/rerun")
    assert resp.status_code == 201
    new = _wait(client, resp.json()["id"])
    assert new["id"] != src["id"]
    assert new["status"] == "completed" and new["model"] == "mock-medium" and new["tags"] == ["t1"]
    # mock 은 결정적이므로 재실행 점수가 동일하다
    assert new["summary"]["overall"]["mean"] == src["summary"]["overall"]["mean"]
    assert client.post("/api/runs/99999/rerun").status_code == 404

    # 원본 데이터셋 삭제 후 재실행은 409
    client.delete(f"/api/datasets/{ds['id']}")
    gone = client.post(f"/api/runs/{src['id']}/rerun")
    assert gone.status_code == 409
    # 실행 기록 자체는 남아 있다
    assert client.get(f"/api/runs/{src['id']}").json()["dataset_name"] == "RR-ds"


def test_rerun_empty_dataset(client):  # noqa: ANN001
    p = _prompt(client, "RE")
    ds = _dataset(client, "RE-ds")
    src = _wait(client, _start(client, p["versions"][0]["id"], ds["id"], [("mock", "mock-small")])[0]["id"])
    for c in client.get(f"/api/datasets/{ds['id']}").json()["cases"]:
        client.delete(f"/api/cases/{c['id']}")
    assert client.post(f"/api/runs/{src['id']}/rerun").status_code == 400


def test_cancel_active_run_via_api(client, slow_provider):  # noqa: ANN001
    p = _prompt(client, "CA")
    ds = _dataset(client, "CA-ds")
    run = _start(client, p["versions"][0]["id"], ds["id"], [(slow_provider, "slow-1")])[0]
    time.sleep(0.05)
    resp = client.post(f"/api/runs/{run['id']}/cancel")
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "cancelled"
    _wait(client, run["id"])
    time.sleep(0.05)  # 취소된 작업의 종료 처리가 끝날 때까지
    final = client.get(f"/api/runs/{run['id']}").json()
    assert final["status"] == "cancelled"
    assert final["finished_at"] is not None
    assert final["error"] == "사용자가 실행을 취소했습니다"
    assert final["completed_cases"] < 3
    assert client.post(f"/api/runs/{run['id']}/cancel").status_code == 409


def test_delete_active_run(client, slow_provider):  # noqa: ANN001
    p = _prompt(client, "DA")
    ds = _dataset(client, "DA-ds")
    run = _start(client, p["versions"][0]["id"], ds["id"], [(slow_provider, "slow-1")])[0]
    time.sleep(0.05)
    assert client.delete(f"/api/runs/{run['id']}").json() == {"ok": True}
    time.sleep(0.3)  # 취소된 작업이 정리될 시간
    assert client.get(f"/api/runs/{run['id']}").status_code == 404
    assert client.get(f"/api/runs/{run['id']}/results").status_code == 404
    assert client.delete(f"/api/runs/{run['id']}").status_code == 404
    assert run["id"] not in {r["id"] for r in client.get("/api/runs").json()}
    assert client.get("/api/dashboard").json()["counts"]["active_runs"] == 0


# --------------------------------------------------------------------------- compare
def test_compare_three_runs_with_missing_cases(client):  # noqa: ANN001
    p = _prompt(client, "CMP")
    vid = p["versions"][0]["id"]
    ds = _dataset(client, "CMP-ds")
    a = _wait(client, _start(client, vid, ds["id"], [("mock", "mock-small")])[0]["id"])
    # 케이스 하나를 지우고 하나를 추가한 뒤 두 번째 실행
    cases = client.get(f"/api/datasets/{ds['id']}").json()["cases"]
    client.delete(f"/api/cases/{cases[0]['id']}")
    client.post(f"/api/datasets/{ds['id']}/cases", json={"inputs": {"question": "신규?"}, "expected_output": "신규 답"})
    b = _wait(client, _start(client, vid, ds["id"], [("mock", "mock-medium")])[0]["id"])
    c = _wait(client, _start(client, vid, ds["id"], [("mock", "mock-large")])[0]["id"])

    resp = client.get(f"/api/compare?run_ids={a['id']},{b['id']},{c['id']},{a['id']}")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert [r["id"] for r in body["runs"]] == [a["id"], b["id"], c["id"]]  # 중복 제거, 순서 유지
    assert body["baseline_id"] == a["id"]
    assert body["scorer_names"] == ["similarity"]
    assert len(body["cases"]) == 4  # 3(기준) + 1(신규)
    assert [w["run_id"] for w in body["win_loss"]] == [b["id"], c["id"]]
    for w in body["win_loss"]:
        assert w["wins"] + w["ties"] + w["losses"] == 2  # 공통 케이스 수

    first, *_, last = body["cases"]
    # 기준에만 있는(삭제된) 케이스: 이후 실행 셀은 None
    assert first["cells"][0] is not None and first["cells"][1] is None and first["cells"][2] is None
    assert first["delta"] is None
    # 이후 실행에만 있는(신규) 케이스: 기준 셀은 None
    assert last["inputs"] == {"question": "신규?"}
    assert last["cells"][0] is None and last["cells"][1] is not None
    assert last["delta"] is None and last["regression"] is False
    for case in body["cases"]:
        assert len(case["cells"]) == 3
        if case["cells"][0] and case["cells"][2]:
            expected = round(case["cells"][2]["overall_score"] - case["cells"][0]["overall_score"], 4)
            assert case["delta"] == pytest.approx(expected)
            assert set(case["cells"][0]["scores"]) == {"similarity"}

    assert client.get(f"/api/compare?run_ids={a['id']}").status_code == 422
    assert client.get(f"/api/compare?run_ids={a['id']},{a['id']}").status_code == 422
    assert client.get("/api/compare?run_ids=1,2,3,4,5,6,7").status_code == 422
    missing = client.get(f"/api/compare?run_ids={a['id']},99999")
    assert missing.status_code == 404 and "99999" in missing.json()["detail"]
    assert client.get("/api/compare").status_code == 422


# --------------------------------------------------------------------------- dashboard
def test_dashboard_leaderboard_grouping(client):  # noqa: ANN001
    empty = client.get("/api/dashboard").json()
    assert empty["leaderboard"] == [] and empty["trend"] == [] and empty["avg_score"] is None

    p = _prompt(client, "LB")
    vid = p["versions"][0]["id"]
    ds = _dataset(client, "LB-ds")
    first = _start(client, vid, ds["id"], [("mock", "mock-small"), ("mock", "mock-large")])
    for r in first:
        _wait(client, r["id"])
    # 같은 (프롬프트, 버전, 모델, 데이터셋) 조합을 다시 실행 → 리더보드에는 최신 것만
    again = _wait(client, _start(client, vid, ds["id"], [("mock", "mock-small")])[0]["id"])
    # 실패한 실행은 리더보드/추이에 포함되지 않는다
    bad = _prompt(client, "LB-bad", template="{{nope}}")
    _wait(client, _start(client, bad["versions"][0]["id"], ds["id"], [("mock", "mock-small")])[0]["id"])

    dash = client.get("/api/dashboard").json()
    lb = dash["leaderboard"]
    assert len(lb) == 2
    keys = {(r["prompt_name"], r["prompt_version"], r["model"], r["dataset_name"]) for r in lb}
    assert keys == {("LB", 1, "mock-small", "LB-ds"), ("LB", 1, "mock-large", "LB-ds")}
    small = next(r for r in lb if r["model"] == "mock-small")
    assert small["run_id"] == again["id"]
    means = [r["overall_mean"] for r in lb]
    assert means == sorted(means, reverse=True)
    assert len(dash["trend"]) == 3
    assert [t["run_id"] for t in dash["trend"]] == sorted(t["run_id"] for t in dash["trend"])
    assert dash["counts"]["runs"] == 4 and dash["counts"]["prompts"] == 2 and dash["counts"]["cases"] == 3
    assert dash["counts"]["active_runs"] == 0
    assert 0 <= dash["avg_score"] <= 1 and 0 <= dash["avg_pass_rate"] <= 1
    assert len(dash["recent_runs"]) == 4


# --------------------------------------------------------------------------- SPA
@pytest.fixture
def spa_client(fresh_db, tmp_path, monkeypatch):  # noqa: ANN001
    from fastapi.testclient import TestClient

    from app.main import create_app

    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>SPA</title>", encoding="utf-8")
    (dist / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")
    (dist / "favicon.svg").write_text("<svg/>", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("nope", encoding="utf-8")
    monkeypatch.setattr(get_settings(), "frontend_dist", dist)
    with TestClient(create_app()) as c:
        yield c


def test_spa_fallback(spa_client):  # noqa: ANN001
    unknown = spa_client.get("/api/unknown")
    assert unknown.status_code == 404
    assert unknown.headers["content-type"].startswith("application/json")
    assert "detail" in unknown.json()
    assert spa_client.get("/api").status_code == 404
    assert spa_client.get("/api/health").json() == {"status": "ok"}

    for path in ("/", "/runs/12", "/prompts/new"):
        resp = spa_client.get(path)
        assert resp.status_code == 200 and "SPA" in resp.text, path
    assert spa_client.get("/assets/app.js").text == "console.log(1)"
    assert spa_client.get("/favicon.svg").text == "<svg/>"
    # dist 밖의 파일은 노출하지 않는다
    trav = spa_client.get("/..%2Fsecret.txt")
    assert "nope" not in trav.text

"""채점기 단위 테스트."""

import asyncio

import pytest

from app.scoring.judge import parse_judge_response
from app.scoring.registry import combine, list_scorers, score_case, validate_specs

MOCK = {"provider": "mock"}


def run(specs, output, expected=None, criteria=None, inputs=None, judge=MOCK):
    return asyncio.run(
        score_case(specs, output=output, expected=expected, inputs=inputs or {},
                   criteria=criteria or {}, prompt="질문", judge=judge)
    )


def one(type_, output, expected=None, params=None, criteria=None):
    res = run([{"type": type_, "params": params or {}}], output, expected, criteria)
    return res[type_]


def test_list_scorers_metadata():
    items = list_scorers()
    types = {i["type"] for i in items}
    assert {"exact_match", "contains", "not_contains", "regex", "json_valid", "json_match",
            "length", "similarity", "rouge_l", "llm_judge"} <= types
    for i in items:
        assert isinstance(i["default_threshold"], float)
        for p in i["params"]:
            assert p["type"] in {"string", "number", "boolean", "list", "text"}


def test_exact_match():
    assert one("exact_match", "  서울   특별시 ", "서울 특별시")["score"] == 1.0
    assert one("exact_match", "Hello", "hello")["passed"]
    assert one("exact_match", "부산", "서울")["score"] == 0.0
    assert one("exact_match", "부산")["skipped"]


def test_contains_modes():
    r = one("contains", "환불은 7일 이내 가능", params={"keywords": ["환불", "7일", "영수증"]})
    assert r["score"] == pytest.approx(2 / 3) or r["score"] == round(2 / 3, 4)
    assert not r["passed"]
    r = one("contains", "환불 가능", params={"keywords": ["환불", "영수증"], "mode": "any"})
    assert r["score"] == 1.0
    r = one("contains", "환불 가능", criteria={"must_include": ["환불"]})
    assert r["score"] == 1.0
    assert one("contains", "아무거나")["skipped"]


def test_not_contains():
    assert one("not_contains", "정상 답변", params={"keywords": ["모르겠"]})["score"] == 1.0
    r = one("not_contains", "잘 모르겠습니다", criteria={"must_not_include": ["모르겠"]})
    assert r["score"] == 0.0 and not r["passed"]
    assert one("not_contains", "x")["skipped"]


def test_regex():
    assert one("regex", "전화 010-1234-5678", params={"pattern": r"\d{3}-\d{4}-\d{4}"})["score"] == 1.0
    assert one("regex", "없음", criteria={"regex": r"\d+"})["score"] == 0.0
    assert one("regex", "x", params={"pattern": "("})["skipped"]


def test_json_valid():
    assert one("json_valid", '{"a": 1}')["score"] == 1.0
    r = one("json_valid", '결과입니다:\n```json\n{"a": 1}\n```')
    assert r["score"] == 0.5 and r["reason"]
    assert one("json_valid", '설명 {"a": 1} 끝')["score"] == 0.5
    assert one("json_valid", "그냥 텍스트")["score"] == 0.0
    assert one("json_valid", '{"a": 1}', params={"required_keys": ["a", "b"]})["score"] == 0.5


def test_json_match():
    exp = '{"name": "홍길동", "phone": "010-1234-5678", "city": "Seoul", "age": 30}'
    out = '```json\n{"name": "홍길동 ", "phone": "01012345678", "city": "seoul", "age": 31}\n```'
    r = one("json_match", out, exp)
    assert r["score"] == 0.75 and r["passed"]
    r = one("json_match", out, exp, params={"keys": ["name", "phone"]})
    assert r["score"] == 1.0
    assert one("json_match", out, "일반 텍스트")["skipped"]
    assert one("json_match", "텍스트", exp)["score"] == 0.0


def test_length():
    assert one("length", "가" * 50, params={"min_chars": 10, "max_chars": 100})["score"] == 1.0
    assert one("length", "가" * 5, params={"min_chars": 10})["score"] == 0.5
    assert one("length", "가" * 150, params={"max_chars": 100})["score"] == 0.5
    assert one("length", "abc")["skipped"]


def test_similarity_and_rouge():
    s = one("similarity", "환불은 7일 이내에 가능합니다.", "환불은 7일 이내 가능합니다")
    assert s["score"] > 0.7 and s["passed"]
    assert one("similarity", "완전히 다른 문장", "abc xyz")["score"] < 0.2
    assert one("similarity", "x")["skipped"]
    r = one("rouge_l", "the cat sat on the mat", "the cat is on the mat")
    assert 0.6 < r["score"] < 1.0
    assert one("rouge_l", "x")["skipped"]


def test_llm_judge_mock_deterministic():
    crit = {"must_include": ["7일"], "must_not_include": ["VIP"]}
    good = one("llm_judge", "환불은 7일 이내 가능합니다.", "환불은 7일 이내 가능합니다.", criteria=crit)
    bad = one("llm_judge", "VIP 고객은 언제든 가능합니다. 참고로 이 내용은 상황에 따라 달라질 수 있습니다.",
              "환불은 7일 이내 가능합니다.", criteria=crit)
    assert good["score"] == 1.0 and good["passed"]
    assert bad["score"] < good["score"] and not bad["passed"]
    assert "금지어" in bad["reason"]
    again = one("llm_judge", "환불은 7일 이내 가능합니다.", "환불은 7일 이내 가능합니다.", criteria=crit)
    assert again == good


def test_parse_judge_response():
    assert parse_judge_response('{"score": 4, "reasoning": "좋음"}') == (4.0, "좋음")
    assert parse_judge_response('```json\n{"score": 2, "reasoning": "x"}\n```')[0] == 2.0
    assert parse_judge_response("점수: score = 3")[0] == 3.0
    with pytest.raises(ValueError):
        parse_judge_response("모름")


def test_validate_specs_and_errors():
    specs = validate_specs([{"type": "Contains"}, {"type": "contains"}, "exact_match"])
    assert [s["name"] for s in specs] == ["contains", "contains_2", "exact_match"]
    assert specs[0]["threshold"] == 1.0 and specs[0]["weight"] == 1.0
    with pytest.raises(ValueError):
        validate_specs([{"type": "nope"}])
    with pytest.raises(ValueError):
        run([{"type": "nope"}], "x")


def test_scorer_exception_is_skipped():
    res = run([{"type": "llm_judge"}], "답", judge={"provider": "__없는_프로바이더__"})
    r = res["llm_judge"]
    assert r["skipped"] and r["score"] is None and r["reason"].startswith("채점 오류")


def test_combine():
    scores = run(
        [{"type": "exact_match", "weight": 1}, {"type": "contains", "weight": 3, "params": {"keywords": ["a"]}},
         {"type": "similarity"}],
        "a b", "a b",
    )
    overall, passed = combine(scores, 0.7)
    assert overall == 1.0 and passed
    scores = {
        "x": {"score": 1.0, "passed": True, "skipped": False, "weight": 1.0, "required": False},
        "y": {"score": 0.0, "passed": False, "skipped": False, "weight": 1.0, "required": True},
        "z": {"score": None, "passed": False, "skipped": True, "weight": 5.0, "required": True},
    }
    assert combine(scores, 0.4) == (0.5, False)
    scores["y"]["required"] = False
    assert combine(scores, 0.4) == (0.5, True)
    assert combine({"z": scores["z"]}, 0.1) == (None, False)

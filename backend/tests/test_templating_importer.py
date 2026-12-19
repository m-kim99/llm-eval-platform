"""템플릿 렌더링 / 데이터셋 가져오기(파서) / 가격 계산 단위 테스트."""

from __future__ import annotations

import json

import pytest

from app.services import pricing
from app.services.importer import parse_cases
from app.services.templating import TemplateError, extract_variables, render


# --------------------------------------------------------------------------- templating
def test_extract_variables_order_and_dedup():
    assert extract_variables("{{a}} {{ b }} {{a}}", "{{c}}{{b}}") == ["a", "b", "c"]
    assert extract_variables("", None) == []  # type: ignore[arg-type]
    # 유효하지 않은 이름/단일 중괄호는 변수가 아니다
    assert extract_variables("{a} {{1x}} {{ x-y }} {{_ok1}}") == ["_ok1"]


def test_render_basic_and_whitespace():
    assert render("질문: {{ question }} / {{question}}", {"question": "Q"}) == "질문: Q / Q"
    assert render("", {}) == ""
    assert render("변수 없음", {"unused": 1}) == "변수 없음"


def test_render_keeps_json_braces():
    tpl = '다음 형식으로: {"name": "...", "age": 0}\n입력: {{text}}'
    assert render(tpl, {"text": "홍길동 30세"}) == '다음 형식으로: {"name": "...", "age": 0}\n입력: 홍길동 30세'


def test_render_value_types():
    out = render("{{d}}|{{l}}|{{n}}|{{b}}|{{none}}", {"d": {"키": 1}, "l": [1, 2], "n": 3.5, "b": True, "none": None})
    d_part, l_part, n_part, b_part, none_part = out.split("|")
    assert json.loads(d_part) == {"키": 1}
    assert "키" in d_part  # ensure_ascii=False
    assert json.loads(l_part) == [1, 2]
    assert (n_part, b_part, none_part) == ("3.5", "True", "None")


def test_render_missing_variables_reported():
    with pytest.raises(TemplateError) as ei:
        render("{{a}} {{b}} {{c}} {{b}}", {"a": 1})
    assert ei.value.missing == ["b", "c"]
    assert "b" in str(ei.value) and "c" in str(ei.value)
    assert isinstance(ei.value, ValueError)


def test_render_value_with_braces_not_reexpanded():
    assert render("{{a}}", {"a": "{{b}}"}) == "{{b}}"


# --------------------------------------------------------------------------- importer: JSONL
def test_jsonl_basic_and_flat_inputs():
    content = "\n".join(
        [
            json.dumps({"inputs": {"q": "1"}, "expected_output": "a", "tags": "x, y"}),
            "",
            json.dumps({"q": "2", "answer": "b", "must_include": "환불|배송", "id": 7, "position": 3}),
            json.dumps({"question": "3", "expected": {"k": 1}, "criteria": {"rubric": "r"}, "must_not_include": ["x"]}),
        ]
    ).encode()
    cases = parse_cases("data.JSONL", content)
    assert len(cases) == 3
    assert cases[0] == {"inputs": {"q": "1"}, "expected_output": "a", "criteria": {}, "tags": ["x", "y"]}
    assert cases[1]["inputs"] == {"q": "2"}  # id/position/예약 키 제외
    assert cases[1]["expected_output"] == "b"
    assert cases[1]["criteria"] == {"must_include": ["환불", "배송"]}
    assert json.loads(cases[2]["expected_output"]) == {"k": 1}
    assert cases[2]["criteria"] == {"rubric": "r", "must_not_include": ["x"]}


def test_jsonl_numeric_expected_and_ndjson_extension():
    cases = parse_cases("a.ndjson", b'{"q": "x", "expected_output": 42}\n')
    assert cases[0]["expected_output"] == "42"


def test_jsonl_bom_is_ok():
    cases = parse_cases("a.jsonl", '\ufeff{"q": "x"}\n'.encode())
    assert cases[0]["inputs"] == {"q": "x"}


@pytest.mark.parametrize(
    ("content", "needle"),
    [
        (b'{"q": "1"}\n{"q": \n', "2번째 줄"),
        (b'{"q": "1"}\n\n[1, 2]\n', "3번째 줄"),
        (b'{"inputs": "nope"}\n', "'inputs'"),
        (b'{"expected_output": "only"}\n', "입력 변수"),
        (b'{"q": "1", "criteria": [1]}\n', "criteria"),
    ],
)
def test_jsonl_errors_with_line_numbers(content: bytes, needle: str):
    with pytest.raises(ValueError) as ei:
        parse_cases("x.jsonl", content)
    assert needle in str(ei.value)


# --------------------------------------------------------------------------- importer: JSON
def test_json_array_and_cases_object():
    arr = parse_cases("x.json", json.dumps([{"q": "1"}, {"q": "2"}]).encode())
    assert [c["inputs"]["q"] for c in arr] == ["1", "2"]
    obj = parse_cases("x.json", json.dumps({"cases": [{"inputs": {"a": 1}}]}).encode())
    assert obj[0]["inputs"] == {"a": 1}


def test_json_errors():
    with pytest.raises(ValueError, match="2번째 줄"):
        parse_cases("x.json", b'[\n{"q": }\n]')
    with pytest.raises(ValueError, match="배열"):
        parse_cases("x.json", b'{"q": "1"}')
    with pytest.raises(ValueError, match="2번째 케이스"):
        parse_cases("x.json", b'[{"q": "1"}, "str"]')
    with pytest.raises(ValueError, match="가져올 케이스가 없습니다"):
        parse_cases("x.json", b"[]")


# --------------------------------------------------------------------------- importer: CSV
def test_csv_columns_mapping():
    text = (
        "question,context,expected_output,tags,must_include,must_not_include,criteria\n"
        '환불?,문서,7일 이내,"a, b",환불|7일,배송,"{""rubric"": ""정확성""}"\n'
        "\n"
        "배송?,,,,,,\n"
    )
    cases = parse_cases("x.csv", text.encode())
    assert len(cases) == 2
    c0, c1 = cases
    assert c0["inputs"] == {"question": "환불?", "context": "문서"}
    assert c0["expected_output"] == "7일 이내"
    assert c0["tags"] == ["a", "b"]
    assert c0["criteria"] == {"rubric": "정확성", "must_include": ["환불", "7일"], "must_not_include": ["배송"]}
    assert c1["inputs"] == {"question": "배송?", "context": ""}
    assert c1["expected_output"] is None
    assert c1["criteria"] == {} and c1["tags"] == []


def test_csv_answer_alias_and_header_whitespace():
    cases = parse_cases("x.csv", " q , answer \n1,정답\n".encode())
    assert cases[0]["inputs"] == {"q": "1"}
    assert cases[0]["expected_output"] == "정답"


def test_csv_errors():
    with pytest.raises(ValueError, match="3번째 줄"):
        parse_cases("x.csv", b"q,expected\n1,a\n2,b,extra\n")
    with pytest.raises(ValueError, match="criteria"):
        parse_cases("x.csv", b"q,criteria\n1,{bad json}\n")
    with pytest.raises(ValueError, match="입력 변수"):
        parse_cases("x.csv", b"expected_output\nonly\n")
    with pytest.raises(ValueError, match="가져올 케이스가 없습니다"):
        parse_cases("x.csv", b"q,expected\n,\n")


# --------------------------------------------------------------------------- importer: 공통
def test_parse_cases_general_errors():
    with pytest.raises(ValueError, match="비어"):
        parse_cases("x.jsonl", b"   \n")
    with pytest.raises(ValueError, match="지원하지 않는"):
        parse_cases("x.txt", b"hello")
    with pytest.raises(ValueError, match="UTF-8"):
        parse_cases("x.csv", "q\n가".encode("cp949"))


# --------------------------------------------------------------------------- pricing
def test_cost_usd_known_unknown_and_negative():
    assert pricing.cost_usd("mock-large", 1_000_000, 1_000_000) == pytest.approx(10.0)
    assert pricing.cost_usd("gpt-4o-mini", 1000, 500) == pytest.approx((1000 * 0.15 + 500 * 0.6) / 1e6)
    assert pricing.cost_usd("unknown-model", 1000, 1000) == 0.0
    assert pricing.cost_usd("mock-large", -5, None) == 0.0  # type: ignore[arg-type]


def test_pricing_override(monkeypatch):
    from app.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "model_pricing_json", json.dumps({"my-model": [1, 2], "mock-small": [0, 0]}))
    table = pricing.pricing_table()
    assert table["my-model"] == {"input": 1.0, "output": 2.0}
    assert pricing.cost_usd("my-model", 1_000_000, 500_000) == pytest.approx(2.0)
    assert pricing.cost_usd("mock-small", 1_000_000, 1_000_000) == 0.0

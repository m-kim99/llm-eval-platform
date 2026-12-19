"""데이터셋 케이스 가져오기: JSONL / JSON / CSV 파일을 케이스 dict 목록으로 변환한다."""

from __future__ import annotations

import csv
import io
import json
from typing import Any

RESERVED_KEYS = {
    "expected_output",
    "expected",
    "answer",
    "criteria",
    "tags",
    "must_include",
    "must_not_include",
}


def _as_list(value: Any, sep: str) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    return [part.strip() for part in str(value).split(sep) if part.strip()]


def _normalize_item(item: Any, where: str) -> dict[str, Any]:
    if not isinstance(item, dict):
        raise ValueError(f"{where}: 각 케이스는 JSON 객체여야 합니다")

    if "inputs" in item:
        inputs = item["inputs"]
        if not isinstance(inputs, dict):
            raise ValueError(f"{where}: 'inputs' 는 객체여야 합니다")
    else:
        inputs = {k: v for k, v in item.items() if k not in RESERVED_KEYS and k not in {"id", "position"}}
    if not inputs:
        raise ValueError(f"{where}: 입력 변수가 비어 있습니다")

    expected = item.get("expected_output", item.get("expected", item.get("answer")))
    if expected is not None and not isinstance(expected, str):
        expected = json.dumps(expected, ensure_ascii=False) if isinstance(expected, (dict, list)) else str(expected)

    criteria = item.get("criteria") or {}
    if not isinstance(criteria, dict):
        raise ValueError(f"{where}: 'criteria' 는 객체여야 합니다")
    criteria = dict(criteria)
    for key in ("must_include", "must_not_include"):
        if key in item and item[key] not in (None, "", []):
            criteria[key] = _as_list(item[key], "|")

    tags = _as_list(item.get("tags"), ",")
    return {"inputs": inputs, "expected_output": expected, "criteria": criteria, "tags": tags}


def _decode(content: bytes) -> str:
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("파일을 UTF-8 로 읽을 수 없습니다") from exc


def _parse_jsonl(text: str) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{lineno}번째 줄: JSON 형식이 올바르지 않습니다 ({exc.msg})") from exc
        cases.append(_normalize_item(item, f"{lineno}번째 줄"))
    return cases


def _parse_json(text: str) -> list[dict[str, Any]]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{exc.lineno}번째 줄: JSON 형식이 올바르지 않습니다 ({exc.msg})") from exc
    if isinstance(data, dict) and isinstance(data.get("cases"), list):
        data = data["cases"]
    if not isinstance(data, list):
        raise ValueError("JSON 파일은 케이스 배열이거나 {\"cases\": [...]} 형태여야 합니다")
    return [_normalize_item(item, f"{i}번째 케이스") for i, item in enumerate(data, start=1)]


def _parse_csv(text: str) -> list[dict[str, Any]]:
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise ValueError("CSV 헤더가 없습니다")
    fields = [f.strip() for f in reader.fieldnames if f is not None]
    cases: list[dict[str, Any]] = []
    for row in reader:
        lineno = reader.line_num
        if None in row:
            raise ValueError(f"{lineno}번째 줄: 열 개수가 헤더보다 많습니다")
        row = {(k or "").strip(): (v if v is not None else "") for k, v in row.items()}
        if not any(str(v).strip() for v in row.values()):
            continue
        item: dict[str, Any] = {}
        inputs: dict[str, Any] = {}
        for key in fields:
            value = row.get(key, "")
            if key in ("expected_output", "expected", "answer"):
                if value != "":
                    item.setdefault("expected_output", value)
            elif key == "tags":
                item["tags"] = _as_list(value, ",")
            elif key in ("must_include", "must_not_include"):
                item[key] = _as_list(value, "|")
            elif key == "criteria":
                if value.strip():
                    try:
                        item["criteria"] = json.loads(value)
                    except json.JSONDecodeError as exc:
                        raise ValueError(f"{lineno}번째 줄: criteria 열의 JSON 이 올바르지 않습니다") from exc
            elif key:
                inputs[key] = value
        item["inputs"] = inputs
        cases.append(_normalize_item(item, f"{lineno}번째 줄"))
    return cases


def parse_cases(filename: str, content: bytes) -> list[dict[str, Any]]:
    """파일 이름의 확장자에 따라 케이스 목록을 파싱한다. 실패하면 ValueError."""
    name = (filename or "").lower()
    text = _decode(content)
    if not text.strip():
        raise ValueError("파일이 비어 있습니다")
    if name.endswith(".jsonl") or name.endswith(".ndjson"):
        cases = _parse_jsonl(text)
    elif name.endswith(".json"):
        cases = _parse_json(text)
    elif name.endswith(".csv"):
        cases = _parse_csv(text)
    else:
        raise ValueError("지원하지 않는 파일 형식입니다 (.jsonl, .json, .csv 만 가능)")
    if not cases:
        raise ValueError("가져올 케이스가 없습니다")
    return cases

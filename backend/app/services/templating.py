"""`{{ 변수 }}` 형태의 단순하고 예측 가능한 프롬프트 템플릿.

Jinja 같은 범용 템플릿 엔진 대신 직접 구현한 이유:
- 프롬프트 안에 중괄호(JSON 예시 등)가 자주 들어가므로 `{{name}}` 만 치환하는 편이 안전하다.
- 누락된 변수를 조용히 빈 문자열로 바꾸지 않고 명확한 오류로 알려 준다.
"""

from __future__ import annotations

import json
import re
from typing import Any

VARIABLE_RE = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")


class TemplateError(ValueError):
    """템플릿 렌더링 실패 (주로 변수 누락)."""

    def __init__(self, missing: list[str]):
        self.missing = missing
        super().__init__(f"템플릿 변수 누락: {', '.join(missing)}")


def extract_variables(*templates: str) -> list[str]:
    seen: dict[str, None] = {}
    for template in templates:
        for match in VARIABLE_RE.finditer(template or ""):
            seen.setdefault(match.group(1), None)
    return list(seen)


def _to_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, indent=2)
    return str(value)


def render(template: str, variables: dict[str, Any]) -> str:
    missing = [name for name in extract_variables(template) if name not in variables]
    if missing:
        raise TemplateError(missing)
    return VARIABLE_RE.sub(lambda m: _to_text(variables[m.group(1)]), template or "")

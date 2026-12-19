"""규칙 기반 채점기 모음. 각 채점기는 ScoreContext -> ScoreResult."""

from __future__ import annotations

import json
import re
from typing import Any

from .base import (
    ScoreContext,
    ScoreResult,
    as_list,
    bigram_f1,
    extract_json,
    normalize,
    strip_punct,
    to_bool,
    to_float,
    tokenize_words,
)


def exact_match(ctx: ScoreContext) -> ScoreResult:
    if ctx.expected is None or str(ctx.expected).strip() == "":
        return ScoreResult.skip("기대 답변이 없어 건너뜀")
    ok = normalize(ctx.output) == normalize(ctx.expected)
    if not ok and to_bool(ctx.params.get("ignore_punctuation", True)):
        ok = strip_punct(ctx.output) == strip_punct(ctx.expected)
    return ScoreResult(1.0 if ok else 0.0, "기대 답변과 일치" if ok else "기대 답변과 불일치")


def _keywords(ctx: ScoreContext, criteria_key: str) -> list[str]:
    params_kw = as_list(ctx.params.get("keywords"))
    if params_kw and not to_bool(ctx.params.get("use_criteria", False)):
        return params_kw
    crit = as_list((ctx.criteria or {}).get(criteria_key))
    return list(dict.fromkeys(params_kw + crit))


def _found(keyword: str, output: str) -> bool:
    out_n = normalize(output)
    kw_n = normalize(keyword)
    if kw_n and kw_n in out_n:
        return True
    kw_s = strip_punct(keyword)
    return bool(kw_s) and kw_s in strip_punct(output)


def contains(ctx: ScoreContext) -> ScoreResult:
    kws = _keywords(ctx, "must_include")
    if not kws:
        return ScoreResult.skip("확인할 키워드가 없어 건너뜀")
    found = [k for k in kws if _found(k, ctx.output)]
    missing = [k for k in kws if k not in found]
    mode = str(ctx.params.get("mode", "all")).lower()
    if mode == "any":
        score = 1.0 if found else 0.0
    else:
        score = len(found) / len(kws)
    reason = f"키워드 {len(found)}/{len(kws)}개 포함"
    if missing:
        reason += f" (누락: {', '.join(missing)})"
    return ScoreResult(score, reason, details={"found": found, "missing": missing, "mode": mode})


def not_contains(ctx: ScoreContext) -> ScoreResult:
    kws = _keywords(ctx, "must_not_include")
    if not kws:
        return ScoreResult.skip("금지어가 없어 건너뜀")
    hits = [k for k in kws if _found(k, ctx.output)]
    if hits:
        return ScoreResult(0.0, f"금지어 포함: {', '.join(hits)}", details={"hits": hits})
    return ScoreResult(1.0, "금지어 없음", details={"hits": []})


def regex(ctx: ScoreContext) -> ScoreResult:
    pattern = ctx.params.get("pattern") or (ctx.criteria or {}).get("regex")
    if not pattern:
        return ScoreResult.skip("정규식 패턴이 없어 건너뜀")
    flags = re.IGNORECASE if to_bool(ctx.params.get("ignore_case", True)) else 0
    try:
        m = re.search(str(pattern), ctx.output or "", flags | re.MULTILINE)
    except re.error as exc:
        return ScoreResult.skip(f"잘못된 정규식: {exc}")
    if m:
        return ScoreResult(1.0, f"패턴 일치: {m.group(0)[:80]}", details={"match": m.group(0)})
    return ScoreResult(0.0, f"패턴 불일치: {pattern}")


def json_valid(ctx: ScoreContext) -> ScoreResult:
    value, how = extract_json(ctx.output)
    if how == "none":
        return ScoreResult(0.0, "JSON 을 찾을 수 없음", details={"mode": how})
    base = 1.0 if how == "pure" else 0.5
    reason = "순수 JSON" if how == "pure" else (
        "코드블록(```json) 안의 JSON — 순수 JSON 이 아님" if how == "fenced" else "설명문 속에 섞인 JSON — 순수 JSON 이 아님"
    )
    required = as_list(ctx.params.get("required_keys"))
    details: dict[str, Any] = {"mode": how}
    if required:
        present = [k for k in required if isinstance(value, dict) and k in value]
        missing = [k for k in required if k not in present]
        base *= len(present) / len(required)
        details.update(present=present, missing=missing)
        if missing:
            reason += f", 필수 키 누락: {', '.join(missing)}"
    return ScoreResult(base, reason, details=details)


_PHONE_RE = re.compile(r"^[\d\s\-+().]{7,}$")


def _norm_value(v: Any) -> str:
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False, sort_keys=True)
    if isinstance(v, bool):
        return str(v).lower()
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    s = str(v).strip()
    if _PHONE_RE.match(s) and sum(c.isdigit() for c in s) >= 7:
        return re.sub(r"\D", "", s)
    return normalize(s)


def json_match(ctx: ScoreContext) -> ScoreResult:
    exp, _ = extract_json(ctx.expected) if ctx.expected else (None, "none")
    if not isinstance(exp, dict):
        return ScoreResult.skip("기대 답변이 JSON 객체가 아니어서 건너뜀")
    out, how = extract_json(ctx.output)
    keys = as_list(ctx.params.get("keys")) or list(exp.keys())
    if not keys:
        return ScoreResult.skip("비교할 필드가 없어 건너뜀")
    if not isinstance(out, dict):
        return ScoreResult(0.0, "출력에서 JSON 객체를 찾을 수 없음", details={"mode": how})
    matched, mismatched = [], []
    for k in keys:
        if k in out and _norm_value(out[k]) == _norm_value(exp.get(k)):
            matched.append(k)
        else:
            mismatched.append({"key": k, "expected": exp.get(k), "actual": out.get(k)})
    score = len(matched) / len(keys)
    reason = f"필드 {len(matched)}/{len(keys)}개 일치"
    if mismatched:
        reason += f" (불일치: {', '.join(m['key'] for m in mismatched)})"
    return ScoreResult(score, reason, details={"matched": matched, "mismatched": mismatched, "mode": how})


def length(ctx: ScoreContext) -> ScoreResult:
    n = len((ctx.output or "").strip())
    lo = to_float(ctx.params.get("min_chars"))
    hi = to_float(ctx.params.get("max_chars"))
    if lo is None and hi is None:
        return ScoreResult.skip("길이 제한이 설정되지 않아 건너뜀", length=n)
    details = {"length": n, "min_chars": lo, "max_chars": hi}
    if lo is not None and n < lo:
        score = max(0.0, n / lo) if lo > 0 else 1.0
        return ScoreResult(score, f"{n}자 — 최소 {int(lo)}자보다 짧음", details=details)
    if hi is not None and n > hi:
        score = max(0.0, 1 - (n - hi) / hi) if hi > 0 else 0.0
        return ScoreResult(score, f"{n}자 — 최대 {int(hi)}자 초과", details=details)
    return ScoreResult(1.0, f"{n}자 — 허용 범위 내", details=details)


def similarity(ctx: ScoreContext) -> ScoreResult:
    if not ctx.expected or not str(ctx.expected).strip():
        return ScoreResult.skip("기대 답변이 없어 건너뜀")
    s = bigram_f1(ctx.output, ctx.expected)
    return ScoreResult(round(s, 4), f"문자 바이그램 F1 {s:.2f}")


def _lcs(a: list[str], b: list[str]) -> int:
    if not a or not b:
        return 0
    prev = [0] * (len(b) + 1)
    for x in a:
        cur = [0]
        for j, y in enumerate(b):
            cur.append(prev[j] + 1 if x == y else max(prev[j + 1], cur[j]))
        prev = cur
    return prev[-1]


def rouge_l(ctx: ScoreContext) -> ScoreResult:
    if not ctx.expected or not str(ctx.expected).strip():
        return ScoreResult.skip("기대 답변이 없어 건너뜀")
    a, b = tokenize_words(ctx.output), tokenize_words(ctx.expected)
    lcs = _lcs(a, b)
    if lcs == 0:
        return ScoreResult(0.0, "공통 단어 시퀀스 없음", details={"lcs": 0})
    p, r = lcs / len(a), lcs / len(b)
    f = 2 * p * r / (p + r)
    return ScoreResult(round(f, 4), f"ROUGE-L F1 {f:.2f} (P {p:.2f}, R {r:.2f})", details={"lcs": lcs, "precision": p, "recall": r})

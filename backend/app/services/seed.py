"""데모 데이터 생성: 샘플 프롬프트·데이터셋을 넣고 mock 모델로 실행까지 돌린다."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from sqlalchemy import select

from .. import db
from ..config import BACKEND_DIR
from ..models import Dataset, Prompt, PromptVersion, Run, TestCase

logger = logging.getLogger(__name__)

SAMPLE_DIR = BACKEND_DIR / "sample_data"
DEMO_MODELS = ["mock-small", "mock-medium", "mock-large"]


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def _normalize_scorers(specs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    from ..scoring.registry import validate_specs

    result = validate_specs(specs)
    out: list[dict[str, Any]] = []
    for item in result or specs:
        if hasattr(item, "model_dump"):
            out.append(item.model_dump())
        else:
            out.append(dict(item))
    return out


async def seed_demo() -> dict[str, int]:
    """샘플 데이터를 넣고 데모 실행을 수행한다. 이미 프롬프트가 있으면 건너뛴다."""
    from .executor import run_manager

    with db.session_scope() as session:
        if session.execute(select(Prompt.id).limit(1)).first() is not None:
            logger.info("이미 프롬프트가 있어 데모 데이터 생성을 건너뜁니다.")
            return {"prompts": 0, "versions": 0, "datasets": 0, "cases": 0, "runs": 0, "skipped": 1}

    prompts_data = _load_json(SAMPLE_DIR / "prompts.json")
    datasets_data = _load_json(SAMPLE_DIR / "datasets.json")

    counts = {"prompts": 0, "versions": 0, "datasets": 0, "cases": 0, "runs": 0}
    run_ids: list[int] = []

    with db.session_scope() as session:
        prompt_versions: dict[str, list[PromptVersion]] = {}
        prompt_ids: dict[str, int] = {}
        for p in prompts_data:
            prompt = Prompt(name=p["name"], description=p.get("description", ""), tags=list(p.get("tags", [])))
            session.add(prompt)
            session.flush()
            versions: list[PromptVersion] = []
            for idx, v in enumerate(p.get("versions", []), start=1):
                pv = PromptVersion(
                    prompt_id=prompt.id,
                    version=idx,
                    system_prompt=v.get("system_prompt", "") or "",
                    template=v["template"],
                    notes=v.get("notes", "") or "",
                )
                session.add(pv)
                versions.append(pv)
            session.flush()
            prompt_versions[prompt.name] = versions
            prompt_ids[prompt.name] = prompt.id
            counts["prompts"] += 1
            counts["versions"] += len(versions)

        for d in datasets_data:
            dataset = Dataset(name=d["name"], description=d.get("description", ""))
            session.add(dataset)
            session.flush()
            rows = _load_jsonl(SAMPLE_DIR / d["file"]) if d.get("file") else list(d.get("cases", []))
            for pos, row in enumerate(rows):
                session.add(
                    TestCase(
                        dataset_id=dataset.id,
                        position=pos,
                        inputs=row.get("inputs", {}) or {},
                        expected_output=row.get("expected_output"),
                        criteria=row.get("criteria", {}) or {},
                        tags=list(row.get("tags", []) or []),
                    )
                )
            session.flush()
            counts["datasets"] += 1
            counts["cases"] += len(rows)

            prompt_name = d.get("prompt")
            if not prompt_name or prompt_name not in prompt_versions:
                continue
            scorers = _normalize_scorers(d.get("scorers", []))
            for pv in prompt_versions[prompt_name]:
                for model in DEMO_MODELS:
                    run = Run(
                        name=f"{prompt_name} v{pv.version} · {model}",
                        prompt_version_id=pv.id,
                        dataset_id=dataset.id,
                        prompt_name=prompt_name,
                        prompt_version_number=pv.version,
                        prompt_id_snapshot=prompt_ids[prompt_name],
                        dataset_name=dataset.name,
                        provider="mock",
                        model=model,
                        params={"max_tokens": 1024},
                        scorers=scorers,
                        judge={"provider": "mock", "model": "mock-judge"},
                        pass_threshold=0.7,
                        tags=["demo"],
                        total_cases=len(rows),
                    )
                    session.add(run)
                    session.flush()
                    run_ids.append(run.id)

    for run_id in run_ids:
        try:
            await run_manager.run_now(run_id, simulate_delay=False)
            counts["runs"] += 1
        except Exception:
            logger.exception("데모 실행 %s 실패", run_id)

    logger.info("데모 데이터 생성: %s", counts)
    return counts

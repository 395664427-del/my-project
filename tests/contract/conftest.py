"""011 契约测试共用工具：schema 加载、双语断言、租户作用域断言。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from panoptes.contracts import ContractError, assert_bilingual, load_agent_schema, validate_agent_contract

REPO = Path(__file__).resolve().parents[2]
CONTRIB = REPO / "specs/011-agentic-video-platform/contracts"


@pytest.fixture(scope="session")
def contract_dir() -> Path:
    return CONTRIB


@pytest.fixture(scope="session")
def schemas() -> dict[str, dict]:
    return {
        path.name.replace(".schema.json", ""): json.loads(path.read_text(encoding="utf-8"))
        for path in CONTRIB.glob("*.schema.json")
    }


def expect_contract(name: str, payload: dict) -> dict:
    return validate_agent_contract(name, payload, root=CONTRIB)


def expect_bilingual(payload: object) -> None:
    assert_bilingual(payload)


__all__ = [
    "ContractError", "assert_bilingual", "expect_bilingual", "expect_contract",
    "load_agent_schema", "schemas", "contract_dir",
]

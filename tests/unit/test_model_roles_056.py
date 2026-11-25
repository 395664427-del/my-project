"""056 一键化设计：快/强默认建议纯函数（名称启发式=默认值，非能力断言）。"""

from __future__ import annotations

import pytest

from panoptes.platform import modelconfig as mc

pytestmark = pytest.mark.unit


def test_suggest_roles_heuristic_and_fallback():
    ids = ["glm-5.3", "deepseek-v4.1-flash", "doubao-seed-2.1-pro", "kimi-k2.7-code"]
    s = mc.suggest_roles(ids)
    assert s["suggested_fast"] == "deepseek-v4.1-flash"
    assert s["suggested_strong"] == "doubao-seed-2.1-pro"


def test_suggest_roles_no_match_falls_back_to_first():
    s = mc.suggest_roles(["alpha", "beta"])
    assert s == {"suggested_fast": "alpha", "suggested_strong": "alpha"}


def test_suggest_roles_empty_and_blank_safe():
    assert mc.suggest_roles([]) == {"suggested_fast": "", "suggested_strong": ""}
    assert mc.suggest_roles(["", "  "]) == {"suggested_fast": "", "suggested_strong": ""}
    assert mc.suggest_roles(None) == {"suggested_fast": "", "suggested_strong": ""}


def test_suggest_roles_strips_whitespace():
    s = mc.suggest_roles(["  glm-5.3-flash  ", "glm-5.3"])
    assert s["suggested_fast"] == "glm-5.3-flash"
    assert s["suggested_strong"] == "glm-5.3-flash"  # 无 pro/max/plus 匹配=首项


def test_list_models_response_carries_suggestions(monkeypatch):
    class _R:
        status_code = 200
        is_redirect = False
        text = ""

        def json(self):
            return {"data": [{"id": "m-flash"}, {"id": "m-pro"}]}

    monkeypatch.setattr(mc, "validate_endpoint", lambda *a, **k: "")
    monkeypatch.setattr(mc.requests, "get", lambda *a, **k: _R())
    out = mc.list_models("https://gw.example/v1", "sk-fake")
    assert out["ok"] is True
    assert out["suggested_fast"] == "m-flash"
    assert out["suggested_strong"] == "m-pro"

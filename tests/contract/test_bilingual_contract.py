"""011 契约：所有用户可见文本必须 zh/en 双份（宪法 Principle IV）。"""

from __future__ import annotations

import pytest

from conftest import expect_bilingual
from panoptes.agent.recipes import builtin as recipes
from panoptes.contracts import ContractError, assert_bilingual
from panoptes.i18n import strings
from panoptes.packs import loader as packs
from panoptes.platform import messages

pytestmark = pytest.mark.contract


def test_pack_and_recipe_manifests_are_bilingual() -> None:
    for pack_id in packs.available():
        expect_bilingual(packs.load(pack_id).model_dump(mode="json"))
    for recipe in recipes.all_recipes():
        expect_bilingual(recipe.model_dump(mode="json"))


def test_new_error_codes_have_both_languages() -> None:
    from panoptes.agent.errors import all_codes

    missing = []
    for code in all_codes():
        table = messages.ERRORS.get(code)
        if not table or not table.get("zh") or not table.get("en"):
            missing.append(code)
    assert not missing, f"错误码缺少双语：{missing}"


def test_platform_string_audit_still_passes() -> None:
    audit = strings.audit_coverage()
    assert audit["ok"], audit["missing"][:10]
    assert messages.audit()["ok"], messages.audit()["missing"][:10]


def test_missing_translation_is_rejected() -> None:
    with pytest.raises(ContractError) as exc:
        assert_bilingual({"title": {"zh": "只有中文", "en": ""}})
    assert exc.value.code == "bilingual_missing"

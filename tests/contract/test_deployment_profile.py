"""011 契约：五种部署形态声明与能力差异。"""

from __future__ import annotations

import pytest

from panoptes.platform import profiles
from panoptes.platform.config import PlatformSettings

pytestmark = pytest.mark.contract


def test_all_profiles_load_and_declare_limits() -> None:
    catalog = profiles.catalog()
    ids = {item["profile_id"] for item in catalog}
    assert ids == {"cloud", "on_prem", "hybrid", "edge", "air_gapped"}
    for item in catalog:
        assert item["kind"] in profiles.KINDS
        assert item["sync_policy"]
        assert isinstance(item["capabilities"]["allowed_kinds"], list)
        assert item["capabilities"]["allowed_kinds"]
        assert "limits" in item and item["limits"]["zh"] and item["limits"]["en"]


def test_edge_and_air_gapped_are_offline() -> None:
    edge = profiles.load("edge")
    assert edge["offline"] is True
    assert edge["sync_policy"] == "bidirectional_with_conflict_preservation"
    air = profiles.load("air_gapped")
    assert air["offline"] is True
    assert air["sync_policy"] == "manual_signed_bundle"
    assert "llm" in air["capabilities"]["requires_central_for"]


def test_active_profile_falls_back_and_declares_degradation(tmp_path) -> None:
    settings = PlatformSettings(var_dir=tmp_path / "var", deployment_profile="does_not_exist")
    active = profiles.active(settings)
    assert active["profile_id"] == "on_prem"
    assert active.get("degraded") is True
    assert active["degraded_reason"].startswith("profile_not_found:")


def test_profile_fixture_dir_is_repo_local() -> None:
    assert profiles.profiles_dir().is_dir()
    with pytest.raises(profiles.ProfileError):
        profiles.load("missing_profile")

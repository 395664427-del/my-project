"""011 集成：删除任务级联证据/Claim，且跨租户不可见（FR-057/074）。"""

from __future__ import annotations

import pytest

from fixtures.agent import claim, observation
from panoptes.evidence import store
from panoptes.platform import repo
from panoptes.platform.db import Database

pytestmark = pytest.mark.integration


def _tenant(db: Database, name: str) -> tuple[str, str]:
    tenant = repo.create_tenant(db, name)
    user = repo.create_user(
        db, tenant_id=tenant["id"], username=f"u_{tenant['id']}",
        password="Passw0rd-123", role="member")
    return tenant["id"], user["id"]


def test_purge_task_deletes_derived_evidence_only_for_that_task(tmp_path) -> None:
    db = Database(tmp_path / "retention.db")
    tenant_a, user_a = _tenant(db, "A")
    tenant_b, user_b = _tenant(db, "B")
    obs_a = observation(obs_id="obs_aaaaaaaaaaaaaaaa", tenant_id=tenant_a, user_id=user_a)
    obs_b = observation(obs_id="obs_bbbbbbbbbbbbbbbb", tenant_id=tenant_b, user_id=user_b)
    store.create_observation(db, obs_a, task_id="task_a")
    store.create_observation(db, obs_b, task_id="task_b")
    store.create_claim(db, claim(tenant_id=tenant_a, user_id=user_a,
                                 claim_id="claim_aaaaaaaaaaaaaaaa"), task_id="task_a")
    store.create_claim(db, claim(tenant_id=tenant_b, user_id=user_b,
                                 claim_id="claim_bbbbbbbbbbbbbbbb"), task_id="task_b")

    repo.purge_task_content(db, tenant_a, "task_a")
    assert store.get_observation(db, tenant_a, user_a, obs_a.observation_id) is None
    assert store.get_claim(db, tenant_a, user_a, "claim_aaaaaaaaaaaaaaaa") is None
    # 另一租户的数据不受影响
    assert store.get_observation(db, tenant_b, user_b, obs_b.observation_id) is not None
    assert store.get_claim(db, tenant_b, user_b, "claim_bbbbbbbbbbbbbbbb") is not None


def test_retention_profile_is_declared() -> None:
    from panoptes.platform import profiles

    for profile in profiles.catalog():
        assert profile["data_residency"]
        assert profile["sync_policy"]

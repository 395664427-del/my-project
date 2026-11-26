"""NFR-001：感知产物按 tenant/user/task 前缀隔离，清单不写绝对路径。"""

from __future__ import annotations

import json

from panoptes.platform import artifacts


def test_perception_artifact_is_whitelisted_and_tenant_scoped(tmp_path):
    assert "perception.json" in artifacts.ARTIFACTS
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "perception.json").write_text("{}", encoding="utf-8")
    (run_dir / "events.json").write_text("{}", encoding="utf-8")

    a = artifacts.build_manifest(
        run_dir, tenant_id="tenant_a", user_id="user_a", task_id="task_1"
    )
    b = artifacts.build_manifest(
        run_dir, tenant_id="tenant_b", user_id="user_b", task_id="task_1"
    )
    assert "perception.json" in a and "perception.json" in b
    assert a["perception.json"]["key"].startswith("tasks/tenant_a/user_a/task_1/")
    assert b["perception.json"]["key"].startswith("tasks/tenant_b/user_b/task_1/")
    assert a["perception.json"]["key"] != b["perception.json"]["key"]
    payload = json.dumps(a, ensure_ascii=False)
    assert str(tmp_path) not in payload, "产物清单不得泄露绝对路径"

"""对象键的租户边界（US2）：跨前缀一律拒绝，错误不泄露键。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.platform.storage import (  # noqa: E402
    LocalStorage, StorageError, task_key, video_key,
)

pytestmark = pytest.mark.contract


def test_cross_tenant_prefix_is_rejected_everywhere(tmp_path: Path):
    s = LocalStorage(tmp_path / "objects")
    foreign = video_key("t_b", "u_b", "v_1", "a.mp4")
    scope = ("t_a", "u_a")
    for action in (
        lambda: s.put(foreign, b"x", scope=scope),
        lambda: s.head(foreign, scope=scope),
        lambda: s.open_range(foreign, 0, 1, scope=scope),
        lambda: s.delete(foreign, scope=scope),
        lambda: s.list_prefix("videos/t_b/u_b/", scope=scope),
    ):
        with pytest.raises(StorageError) as exc:
            action()
        assert exc.value.code == "not_found"
        assert "t_b" not in str(exc.value)


def test_key_within_scope_is_allowed(tmp_path: Path):
    s = LocalStorage(tmp_path / "objects")
    key = task_key("t_a", "u_a", "task_1", "events.json")
    s.put(key, b"[]", scope=("t_a", "u_a"))
    assert s.head(key, scope=("t_a", "u_a"))["size_bytes"] == 2


def test_path_traversal_cannot_escape_bucket(tmp_path: Path):
    s = LocalStorage(tmp_path / "objects")
    key = "tasks/t_a/u_a/task_1/../../u_b/evil"
    with pytest.raises(StorageError):
        s.put(key, b"x", scope=("t_a", "u_a"))

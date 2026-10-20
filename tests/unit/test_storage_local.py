"""LocalStorage：put/head/range/delete/list 与租户键边界。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.platform.storage import (  # noqa: E402
    LocalStorage, StorageError, key_scoped, safe_name, task_key, video_key,
)

pytestmark = pytest.mark.unit
SCOPE = ("t_a", "u_a")


def test_put_head_range_delete_list(tmp_path: Path):
    s = LocalStorage(tmp_path / "objects")
    key = task_key(*SCOPE, "task_1", "report.md")
    info = s.put(key, b"hello world", content_type="text/markdown", scope=SCOPE)
    assert info["size_bytes"] == 11
    assert len(info["sha256"]) == 64

    head = s.head(key, scope=SCOPE)
    assert head["size_bytes"] == 11
    assert b"".join(s.open_range(key, 0, 4, scope=SCOPE)) == b"hello"
    assert b"".join(s.open_range(key, 6, None, scope=SCOPE)) == b"world"
    assert [o["key"] for o in s.list_prefix("tasks/t_a/u_a/", scope=SCOPE)] == [key]
    assert s.delete(key, scope=SCOPE) is True
    assert s.delete(key, scope=SCOPE) is False
    assert s.head(key, scope=SCOPE) is None


def test_scope_and_traversal_are_rejected(tmp_path: Path):
    s = LocalStorage(tmp_path / "objects")
    with pytest.raises(StorageError):
        s.put(video_key("t_b", "u_b", "v_1", "x.mp4"), b"x", scope=SCOPE)
    with pytest.raises(StorageError):
        s.put("tasks/t_a/u_a/../u_b/evil", b"x", scope=SCOPE)
    with pytest.raises(StorageError):
        s.open_range("tasks/t_a/u_a/x", scope=("t_a", "u_b"))
    assert key_scoped(video_key(*SCOPE, "v_1", "a.mp4"), *SCOPE)
    assert not key_scoped("tasks/t_a/u_b/x", *SCOPE)


def test_safe_name_strips_directories_and_hidden_prefix(tmp_path: Path):
    assert safe_name("../../etc/passwd") == "passwd"
    assert safe_name(".env") == "_env"
    with pytest.raises(StorageError):
        safe_name("..")

"""媒体签名 token：签发/验签/过期/篡改/密钥隔离。"""

from __future__ import annotations

import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.platform.security import issue_media_token, verify_media_token  # noqa: E402
import pytest  # noqa: E402

pytestmark = pytest.mark.unit
SECRET = b"x" * 32


def _token(**over):
    values = {"tenant_id": "t_a", "user_id": "u_a", "task_id": "task_1",
              "kind": "frame", "name": "f_1.jpg", "exp": int(time.time()) + 60}
    values.update(over)
    return issue_media_token(SECRET, **values)


def test_issue_and_verify_roundtrip():
    token = _token()
    data = verify_media_token(SECRET, token)
    assert data and data["t"] == "t_a" and data["k"] == "task_1"
    assert data["kind"] == "frame" and data["n"] == "f_1.jpg"


def test_expired_rejected():
    assert verify_media_token(SECRET, _token(exp=int(time.time()) - 1)) is None


def test_tampered_or_wrong_key_rejected():
    token = _token()
    body, sig = token.rsplit(".", 1)
    assert verify_media_token(SECRET, body + "." + ("0" * len(sig))) is None
    assert verify_media_token(SECRET, body + "x." + sig) is None
    assert verify_media_token(b"y" * 32, token) is None
    assert verify_media_token(SECRET, "not-a-token") is None


def test_token_is_bound_to_user_and_task():
    """token 本身不可跨用：调用方必须比对路径里的 task/kind/name。"""
    data = verify_media_token(SECRET, _token())
    assert data["u"] == "u_a"
    assert data["k"] == "task_1"
    assert data["kind"] == "frame"

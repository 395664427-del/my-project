"""P0-2：检索端口必须按真实索引状态注入（不能永远 None）。

覆盖：
- 无 db / 无索引 → None（skim 会明确说"未建索引"）；
- 索引 ready/stale → 构造 SegmentIndexAdapter；
- 构造失败 → 降级为 None，不阻断勘查。
"""

from __future__ import annotations

from panoptes.agent.loop import service


def test_index_port_is_none_without_db() -> None:
    assert service._index_port(
        None, object(), tenant_id="t", user_id="u", has_index=True) is None


def test_index_port_is_none_without_ready_index() -> None:
    assert service._index_port(
        object(), object(), tenant_id="t", user_id="u", has_index=False) is None


def test_index_port_constructed_when_index_ready(monkeypatch) -> None:
    created: dict[str, object] = {}

    class FakeAdapter:
        def __init__(self, db, *, tenant_id: str, user_id: str, settings) -> None:
            created.update(db=db, tenant_id=tenant_id, user_id=user_id, settings=settings)

    monkeypatch.setattr(
        "panoptes.agent.reasoning.adapters.SegmentIndexAdapter", FakeAdapter
    )
    db, settings = object(), object()
    port = service._index_port(
        db, settings, tenant_id="t1", user_id="u1", has_index=True)
    assert isinstance(port, FakeAdapter)
    assert created == {"db": db, "tenant_id": "t1", "user_id": "u1", "settings": settings}


def test_index_port_degrades_when_adapter_construction_fails(monkeypatch) -> None:
    class Boom:
        def __init__(self, *args, **kwargs) -> None:
            raise RuntimeError("index backend down")

    monkeypatch.setattr(
        "panoptes.agent.reasoning.adapters.SegmentIndexAdapter", Boom
    )
    assert service._index_port(
        object(), object(), tenant_id="t", user_id="u", has_index=True) is None

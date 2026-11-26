"""011 单元：运行事件总线历史重放与实时推送。"""

from __future__ import annotations

import asyncio

from panoptes.platform.events import RunEventBus, sse_format


def test_history_replay_and_live_push() -> None:
    async def run():
        bus = RunEventBus()
        bus.publish("run_1", "run.started", {"level": "A3"})

        async def collect():
            events = []
            async for event in bus.stream("run_1", after_seq=0, heartbeat_s=5.0):
                events.append(event)
                if len(events) == 2:
                    break
            return events

        task = asyncio.create_task(collect())
        await asyncio.sleep(0)
        bus.publish("run_1", "step.finished", {"step_id": "l0"})
        events = await asyncio.wait_for(task, timeout=2.0)
        assert [e["type"] for e in events] == ["run.started", "step.finished"]
        assert events[1]["payload"]["step_id"] == "l0"

    asyncio.run(run())


def test_sse_format_is_spec_shaped() -> None:
    text = sse_format({"seq": 3, "run_id": "run_1", "type": "run.finished",
                       "payload": {"ok": True}})
    assert "id: 3" in text
    assert "event: run.finished" in text
    assert text.startswith("id:") and text.endswith("\n\n")

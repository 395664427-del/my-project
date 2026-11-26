"""运行生命周期事件总线（011 FR-016/052/070）。

**进程内、尽力而为**：单副本开发/演示够用；多副本部署时 SSE 只保证“本进程产生的
事件”，跨副本需要 Redis/NATS，当前未实现——这一点必须如实声明，不能假装
“所有客户端都能收到”。事件同时写入历史，重连时先补发历史再订阅新事件。
"""

from __future__ import annotations

import asyncio
import json
import time
from collections import defaultdict, deque
from typing import AsyncIterator

MAX_EVENTS_PER_RUN = 500


class RunEventBus:
    def __init__(self, *, max_events: int = MAX_EVENTS_PER_RUN) -> None:
        self._history: dict[str, deque[dict]] = defaultdict(lambda: deque(maxlen=max_events))
        self._subscribers: dict[str, list[tuple[asyncio.AbstractEventLoop, asyncio.Queue]]] = defaultdict(list)
        self._seq: dict[str, int] = defaultdict(int)

    def publish(self, run_id: str, event_type: str, payload: dict | None = None) -> dict:
        self._seq[run_id] += 1
        event = {
            "seq": self._seq[run_id],
            "run_id": run_id,
            "type": event_type,
            "payload": payload or {},
            "ts": time.time(),
        }
        self._history[run_id].append(event)
        for loop, queue in list(self._subscribers.get(run_id, [])):
            try:
                loop.call_soon_threadsafe(queue.put_nowait, event)
            except RuntimeError:
                # 订阅方的事件循环已关闭：移除，避免无界增长。
                self._subscribers[run_id] = [
                    item for item in self._subscribers.get(run_id, []) if item[1] is not queue
                ]
        return event

    def history(self, run_id: str) -> list[dict]:
        return list(self._history.get(run_id, []))

    async def stream(self, run_id: str, *, after_seq: int = 0,
                     heartbeat_s: float = 15.0) -> AsyncIterator[dict]:
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue = asyncio.Queue(maxsize=256)
        self._subscribers[run_id].append((loop, queue))
        try:
            for event in self.history(run_id):
                if event["seq"] > after_seq:
                    yield event
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=heartbeat_s)
                except asyncio.TimeoutError:
                    yield {"seq": self._seq.get(run_id, 0), "run_id": run_id,
                           "type": "heartbeat", "payload": {}, "ts": time.time()}
                    continue
                if event["seq"] > after_seq:
                    yield event
        finally:
            self._subscribers[run_id] = [
                item for item in self._subscribers.get(run_id, []) if item[1] is not queue
            ]

    def clear(self, run_id: str) -> None:
        self._history.pop(run_id, None)
        self._seq.pop(run_id, None)


def sse_format(event: dict) -> str:
    return (
        f"id: {event.get('seq', 0)}\n"
        f"event: {event.get('type', 'message')}\n"
        f"data: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"
    )

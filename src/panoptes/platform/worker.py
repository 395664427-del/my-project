"""独立 worker 进程（003 收口，FR-044）。

**为什么要把执行器拆出来**：compose 里 API 与 worker 是两个容器/进程。API 只入队，
worker 用数据库原子领取（PG `FOR UPDATE SKIP LOCKED` / SQLite `BEGIN IMMEDIATE`），
带 60 s 租约与 10 s 心跳。崩溃后租约过期 → 重排（最多 2 次）或如实置失败。

执行核心与开发模式**复用同一个 `TaskRunner`**：不复制"怎么跑引擎、怎么落终态"的判断，
否则两条路径迟早会给出不同结论。
"""

from __future__ import annotations

import os
import signal
import threading
import time

from . import health, repo
from .config import PlatformSettings, get_settings
from .db import Database
from .secrets import SecretBox
from .tasks import TaskRunner, register_runner


class Worker:
    def __init__(self, settings: PlatformSettings | None = None, *, workers: int = 2,
                 worker_id: str | None = None):
        self.settings = settings or get_settings()
        self.settings.ensure_dirs()
        self.db = Database(self.settings.db_target)
        self.box = SecretBox(self.settings.secret_key_path)
        self.worker_id = worker_id or f"worker_{os.getpid()}_{int(time.time())}"
        self.workers = max(1, int(workers))
        self.runner = TaskRunner(self.db, self.settings, self.box, workers=self.workers,
                                 worker_id=self.worker_id, embedded=False)
        register_runner(self.runner)
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []

    def _heartbeat(self) -> None:
        while not self._stop.wait(health.HEARTBEAT_INTERVAL_S):
            try:
                health.heartbeat(self.db, self.worker_id,
                                 meta={"workers": self.workers,
                                       "active": self.runner.active_count(),
                                       "pid": os.getpid()})
            except Exception:  # noqa: BLE001
                pass

    def _maintenance(self) -> None:
        while not self._stop.wait(15):
            try:
                released = repo.release_expired_leases(self.db)
                if released["requeued"] or released["failed"]:
                    repo.audit(self.db, action="lease_recover", actor=self.worker_id,
                               target=",".join(released["requeued"] + released["failed"])[:500],
                               result="ok",
                               detail=f"requeued={len(released['requeued'])} failed={len(released['failed'])}")
            except Exception:  # noqa: BLE001 - 维护循环不能因一次失败退出
                pass

    def _loop(self, index: int) -> None:
        while not self._stop.is_set():
            try:
                task = repo.claim_next_task(
                    self.db, worker_id=self.worker_id, lease_seconds=health.LEASE_SECONDS,
                    default_concurrency=self.settings.tenant_concurrency)
            except Exception:  # noqa: BLE001
                task = None
            if not task:
                self._stop.wait(1.0)
                continue
            self.runner._run(task["id"])  # 同步执行；线程数即并发上限

    def run(self) -> int:
        health.heartbeat(self.db, self.worker_id, meta={"workers": self.workers,
                                                        "pid": os.getpid()})
        for fn in (self._heartbeat, self._maintenance):
            t = threading.Thread(target=fn, name=f"panoptes-{fn.__name__.strip('_')}", daemon=True)
            t.start()
            self._threads.append(t)
        for i in range(self.workers):
            t = threading.Thread(target=self._loop, args=(i,),
                                 name=f"panoptes-worker-{i}", daemon=True)
            t.start()
            self._threads.append(t)

        def _stop(*_args):
            self._stop.set()

        signal.signal(signal.SIGTERM, _stop)
        signal.signal(signal.SIGINT, _stop)
        try:
            while not self._stop.wait(1.0):
                pass
        finally:
            self.runner.shutdown()
        return 0


def main(workers: int = 2) -> int:
    return Worker(workers=workers).run()

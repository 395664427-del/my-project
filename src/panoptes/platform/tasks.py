"""任务队列与执行器（003 FR-016…023）。

**为什么是"子进程 + 线程池"而不是"进程内 import 引擎"**：

1. **凭证隔离**：模型凭证经环境变量传给子进程，子进程结束即消失；进程内调用会把凭证
   留在平台进程的内存里，并可能随异常回溯进入日志。
2. **崩溃隔离**：引擎跑挂（段错误、OOM）不会带走网关进程。
3. **取消与超时**：`terminate()` 是可靠的；进程内线程无法安全中断。

**诚实降级（宪法 Principle V）**：进程被杀/超时/重启，任务一律落到明确终态并带原因，
绝不留在"运行中"假装还在跑。
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import artifacts, repo
from .config import PlatformSettings
from .db import Database, now_iso
from .messages import t_error
from .secrets import SecretBox


class TaskRunner:
    """队列 + 执行。一个平台进程一份（`app.state.runner`）。"""

    def __init__(self, db: Database, settings: PlatformSettings, box: SecretBox, *, workers: int = 1):
        self.db = db
        self.settings = settings
        self.box = box
        self.pool = ThreadPoolExecutor(max_workers=max(1, workers), thread_name_prefix="panoptes-task")
        self._procs: dict[str, subprocess.Popen] = {}
        self._lock = threading.Lock()

    # -- 提交与取消 --------------------------------------------------------
    def submit(self, task_id: str) -> None:
        self.pool.submit(self._run, task_id)

    def request_cancel(self, task_id: str) -> None:
        """排队中 → 直接取消；运行中 → 打标记，由监控循环终止子进程（FR-019）。"""
        repo.update_task(self.db, task_id, cancel_requested=1)
        with self._lock:
            proc = self._procs.get(task_id)
        if proc and proc.poll() is None:
            try:
                proc.send_signal(signal.SIGTERM)
            except OSError:
                pass

    def active_count(self) -> int:
        with self._lock:
            return sum(1 for p in self._procs.values() if p.poll() is None)

    # -- 执行 --------------------------------------------------------------
    def _run(self, task_id: str) -> None:
        """一个任务的全过程。**任何未预期异常都必须变成"明确失败"**：
        线程里的异常不会有人接（future 无人观察），若放任，任务会永远停在"运行中"——
        那正是宪法 Principle V 禁止的"假的运行中"。
        """
        try:
            self._execute(task_id)
        except Exception as exc:  # noqa: BLE001 - 兜底是这里的职责
            repo.update_task(self.db, task_id, status="failed", ended_at=now_iso(),
                             error=f"平台执行器异常：{type(exc).__name__}: {exc}"[:300])
            repo.audit(self.db, action="task_end", target=task_id, result="failed",
                       detail=f"执行器异常：{type(exc).__name__}")

    def _execute(self, task_id: str) -> None:
        task = self.db.one("SELECT * FROM tasks WHERE id = ?", (task_id,))
        if not task:
            return
        task = dict(task)
        if task["cancel_requested"]:
            repo.update_task(self.db, task_id, status="canceled", ended_at=now_iso(),
                             error="在开始执行前被取消")
            return

        video = self.db.one("SELECT * FROM videos WHERE id = ?", (task["video_id"],))
        if not video:
            repo.update_task(self.db, task_id, status="failed", ended_at=now_iso(),
                             error=t_error("task_video_missing", "zh"))
            return
        video = dict(video)
        video_path = (self.settings.var_dir / video["rel_path"]).resolve()

        progress_path = self.settings.progress_dir / f"{task_id}.jsonl"
        progress_path.unlink(missing_ok=True)

        # 配额闸门（FR-006）：**在启动子进程之前**判断，耗尽时零模型调用
        tenant = self.db.one("SELECT * FROM tenants WHERE id = ?", (task["tenant_id"],))
        if tenant and tenant["call_quota"] and tenant["calls_used"] >= tenant["call_quota"]:
            repo.update_task(self.db, task_id, status="failed", ended_at=now_iso(),
                             error=t_error("quota_exceeded", task["lang"]))
            repo.audit(self.db, action="quota_reject", actor=task["user_id"], tenant_id=task["tenant_id"],
                       target=task_id, result="rejected", detail="提交时额度已耗尽")
            return

        run_root = self.settings.runs_dir / task_id
        run_root.mkdir(parents=True, exist_ok=True)

        cmd = [self.settings.engine_python, "-m", "panoptes.cli"]
        if task["mode"] == "analyze":
            cmd += [
                "analyze", str(video_path),
                "--out", str(run_root),
                "--pack", task["pack"],
                "--lang", task["lang"],
                "--strictness", task["strictness"],
                "--progress-file", str(progress_path),
                "--fast-model", task["model_fast"] or "deepseek-v4.1-flash",
                "--strong-model", task["model_strong"] or "glm-5.3-flash",
                "--cache-dir", str(self.settings.var_dir / "engine-cache" / task["tenant_id"]),
            ]
            if task["concern"]:
                cmd += ["--concern", task["concern"]]
        else:
            cmd += [
                "scan", str(video_path),
                "--out", str(run_root),
                "--pack", task["pack"],
                "--lang", task["lang"],
                "--progress-file", str(progress_path),
                # 观影包里记录的播放地址：用仓库相对路径，避免把绝对路径写进产物（FR-051）
                "--video-uri", video["rel_path"],
            ]

        env = dict(os.environ)
        env.pop("PANOPTES_GATEWAY_API_KEY", None)
        env.pop("PANOPTES_GATEWAY_BASE_URL", None)
        if task["mode"] == "analyze":
            resolved = self._resolve_for_task(task)
            if not resolved.configured:
                repo.update_task(self.db, task_id, status="failed", ended_at=now_iso(),
                                 error=f"{resolved.note or ''}（{t_error('model_not_configured', task['lang'])}）")
                return
            env.update(resolved.child_env())
            env["PYTHONIOENCODING"] = "utf-8"
        # 引擎源码路径：平台与引擎可能不在同一个已安装环境里
        src = str(self.settings.repo_root / "src")
        env["PYTHONPATH"] = src + os.pathsep + env.get("PYTHONPATH", "")

        repo.update_task(self.db, task_id, status="running", started_at=now_iso(), error="")
        repo.audit(self.db, action="task_start", actor=task["user_id"], tenant_id=task["tenant_id"],
                   target=task_id, detail=f"mode={task['mode']}")

        timeout = self.settings.engine_timeout_s
        t0 = time.time()
        try:
            with open(run_root / "engine.out", "w", encoding="utf-8") as out_f:
                proc = subprocess.Popen(
                    cmd, cwd=str(self.settings.repo_root), env=env,
                    stdout=out_f, stderr=subprocess.STDOUT, text=True,
                )
            with self._lock:
                self._procs[task_id] = proc

            status, error = "succeeded", ""
            while True:
                rc = proc.poll()
                if rc is not None:
                    break
                if time.time() - t0 > timeout:
                    self._terminate(proc)
                    status, error = "failed", t_error("engine_timeout", task["lang"], seconds=timeout)
                    break
                row = self.db.one("SELECT cancel_requested FROM tasks WHERE id = ?", (task_id,))
                if row and row["cancel_requested"]:
                    self._terminate(proc)
                    status, error = "canceled", "已按请求取消（引擎在阶段边界终止）"
                    break
                time.sleep(0.5)
            else:  # pragma: no cover - while True 只会 break
                rc = None

            if status == "succeeded" and rc not in (0, None):
                # 引擎退出码非 0：把它的可读原因翻出来（EXIT_* 的语义见 001 契约）
                status = "failed"
                error = self._engine_error(run_root, rc, task["lang"])
            elif status == "succeeded" and rc == 0:
                pass
        except Exception as exc:  # 兜底：任何未预期异常都必须变成"明确失败"
            status, error = "failed", f"{type(exc).__name__}: {exc}"[:300]
        finally:
            with self._lock:
                self._procs.pop(task_id, None)

        elapsed = time.time() - t0
        run_dir, pkg = artifacts.find_package(run_root)
        # 产物路径尽量存"仓库相对路径"（可读、可迁移）；数据目录在仓库外时退回绝对路径
        # ——`relative_to` 在跨盘/临时目录场景会抛异常，不能让一个路径格式化把任务搞成失败。
        run_ref = ""
        if run_dir:
            try:
                run_ref = str(run_dir.relative_to(self.settings.repo_root))
            except ValueError:
                run_ref = str(run_dir)
        fields = {"status": status, "error": error, "ended_at": now_iso(), "run_dir": run_ref}
        if pkg:
            budget = pkg.get("budget") or {}
            calls = int(budget.get("calls") or 0)
            fields.update(calls=calls, input_tokens=int(budget.get("input_tokens") or 0),
                          output_tokens=int(budget.get("output_tokens") or 0))
            repo.bump_tenant_calls(self.db, task["tenant_id"], calls)
        # 引擎退出码 3/4（预算耗尽/全部解析失败）**不是**平台层失败：产物仍在、报告仍在，
        # 只是结论受限。此时状态保持 succeeded，把限制留给产物口径与报告去说（宪法 V）。
        if status == "failed" and pkg and rc in (3, 4, 7):
            fields["status"] = "succeeded"
            fields["error"] = f"引擎以受限方式完成（退出码 {rc}）：{error}"
            status = "succeeded"
        repo.update_task(self.db, task_id, **fields)
        repo.audit(self.db, action="task_end", actor=task["user_id"], tenant_id=task["tenant_id"],
                   target=task_id, result=status,
                   detail=f"{task['mode']} 用时 {elapsed:.1f}s" + (f"；{error}" if error else ""))

    # -- 辅助 --------------------------------------------------------------
    def _resolve_for_task(self, task: dict):
        from .modelconfig import resolve

        return resolve(self.db, self.settings, self.box, user_id=task["user_id"],
                       fast_default="deepseek-v4.1-flash", strong_default="glm-5.3-flash")

    @staticmethod
    def _terminate(proc: subprocess.Popen) -> None:
        try:
            proc.terminate()
            proc.wait(timeout=10)
        except (subprocess.TimeoutExpired, OSError):
            try:
                proc.kill()
            except OSError:
                pass

    @staticmethod
    def _engine_error(run_root: Path, rc: int, lang: str) -> str:
        """把引擎的退出码与最后几行输出翻成可读原因（不能只回一个数字）。"""
        tail = ""
        log = run_root / "engine.out"
        if log.exists():
            try:
                lines = [ln for ln in log.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
                tail = " | ".join(lines[-3:])[:400]
            except OSError:
                tail = ""
        meaning = {
            2: "输入视频不可解码",
            3: "预算耗尽（降级链走到底）",
            4: "全部窗口解析失败——不得据此判断「无异常」",
            5: "模型凭证不可用",
            6: "报告措辞红线校验未通过",
            7: "渲染部分失败",
        }.get(rc, f"退出码 {rc}")
        return f"{meaning}；引擎输出尾部：{tail}" if tail else meaning

    def shutdown(self) -> None:
        with self._lock:
            procs = list(self._procs.values())
        for p in procs:
            self._terminate(p)
        self.pool.shutdown(wait=False, cancel_futures=True)


def recover_on_start(db: Database, *, lang: str = "zh") -> int:
    """启动恢复（FR-022）：把上次进程留下的"运行中/排队中"任务**如实**置为失败并说明原因。"""
    return repo.mark_interrupted(db, t_error("restart_interrupted", lang))

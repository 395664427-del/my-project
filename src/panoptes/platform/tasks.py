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

from ..agent.harness.runlog import read_agent_run
from ..llm.calllog import read_calls
from . import artifacts, health, modelconfig, repo
from . import superpod as superpod_index
from .config import DEFAULT_FAST_MODEL, DEFAULT_STRONG_MODEL, PlatformSettings
from .db import Database, now_iso
from .messages import t_error
from .secrets import SecretBox
from .storage import StorageError, make_storage, safe_name

#: 引擎子进程只继承运行所需的系统变量。**不继承 `os.environ` 全量**：
#: 平台进程里有 DB 口令、S3 凭证、管理员引导口令；把它们传给一个会处理用户
#: 视频与模型输出的子进程，等于把平台凭证暴露给最不可信的边界。
#:
#: H3：只读运行配置（非凭证）必须放行，否则 compose 部署里子进程的 var_dir
#: 回退到只读根 /app/var，权重解析/帧缓存全部失效。模型凭证仍按任务经
#: `resolved.child_env()` 显式注入，绝不走本白名单；DB 口令/S3 凭证/管理员
#: 引导口令/备份口令/模型 Key 永不在此列（凭证隔离不放宽）。
#: H3: read-only runtime config (non-credential) must pass through, otherwise the
#: subprocess var_dir falls back to the read-only root /app/var in compose deployments
#: and weight resolution / frame cache break. Model credentials are still injected
#: per-task via `resolved.child_env()`, never via this whitelist; DB passwords, S3
#: credentials, admin bootstrap password, backup passphrase and model keys are NEVER
#: listed here (credential isolation is not relaxed).
_ENV_PASSTHROUGH = (
    "PATH", "HOME", "USER", "LOGNAME", "TMPDIR", "TMP", "TEMP", "TZ",
    "LANG", "LC_ALL", "LC_CTYPE", "PYTHONIOENCODING",
    "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE",
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "ALL_PROXY",
    "http_proxy", "https_proxy", "no_proxy", "all_proxy",
    # 只读 PANOPTES_ 运行配置 / read-only PANOPTES_ runtime config:
    # 数据根（权重/产物/帧缓存解析）、帧缓存目录与开关、权重受控拉取源、
    # 模型端点白名单（与平台 SSRF 口径一致）、引擎内 agent 阶段旋钮、检测权重路径。
    # Data root (weights/artifacts/frame cache), frame cache dir+switch, controlled
    # weight source, model-endpoint allowlist (same SSRF policy as the platform),
    # in-engine agent-stage knobs, detector weight path override.
    "PANOPTES_VAR_DIR", "PANOPTES_FRAME_CACHE_DIR", "PANOPTES_FRAME_CACHE",
    "PANOPTES_SMALLMODEL_URL", "PANOPTES_MODEL_URL_ALLOWED_HOSTS",
    "PANOPTES_AGENT_RUNTIME", "PANOPTES_AGENT_VERIFY_SSL",
    "PANOPTES_AGENT_MAX_ITERATIONS", "PANOPTES_AGENT_TIMEOUT_S",
    "PANOPTES_LOOP_DETECTOR",
)


def child_env() -> dict[str, str]:
    """构造引擎子进程的最小环境变量白名单。"""
    return {name: os.environ[name] for name in _ENV_PASSTHROUGH if name in os.environ}


class TaskRunner:
    """队列 + 执行。一个平台进程一份（`app.state.runner`）。

    开发模式（`PANOPTES_EMBEDDED_WORKER=1`）：进程内线程池 + 子进程引擎，心跳由本进程写。
    compose 模式（=0）：API 进程只入队；独立 `worker.py` 用原子领取 + 租约执行。
    """

    def __init__(self, db: Database, settings: PlatformSettings, box: SecretBox, *,
                 workers: int = 1, worker_id: str | None = None, embedded: bool | None = None):
        self.db = db
        self.settings = settings
        self.box = box
        self.embedded = settings.embedded_worker if embedded is None else bool(embedded)
        self.worker_id = worker_id or f"worker_{os.getpid()}_{int(time.time())}"
        self.pool = ThreadPoolExecutor(max_workers=max(1, workers), thread_name_prefix="panoptes-task")
        self._procs: dict[str, subprocess.Popen] = {}
        self._lock = threading.Lock()
        self._storage = None
        self._stop = threading.Event()
        self._heartbeat_thread = None
        if self.embedded:
            health.heartbeat(db, self.worker_id, meta={"embedded": True, "pid": os.getpid()})
            self._heartbeat_thread = threading.Thread(target=self._heartbeat_loop,
                                                      name="panoptes-heartbeat", daemon=True)
            self._heartbeat_thread.start()

    def _heartbeat_loop(self) -> None:
        while not self._stop.wait(health.HEARTBEAT_INTERVAL_S):
            try:
                health.heartbeat(self.db, self.worker_id,
                                 meta={"embedded": True, "pid": os.getpid(),
                                       "active": self.active_count()})
            except Exception:  # noqa: BLE001 - 心跳失败不应杀死执行线程
                pass

    @property
    def storage(self):
        if self._storage is None:
            self._storage = make_storage(self.settings)
        return self._storage

    # -- 提交与取消 --------------------------------------------------------
    def submit(self, task_id: str) -> None:
        # 独立 worker 模式（compose）下 API 只入队：任务由 worker 用原子领取执行。
        # 若这里仍然直接跑，就会出现"API 进程也执行任务"的双跑。
        if not self.embedded:
            return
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
            # **先取台账再写终态**：引擎可能已经花掉 token 才崩溃，用量不能跟着异常一起丢。
            usage = self._ingest_usage(task_id)
            row = self.db.one("SELECT * FROM tasks WHERE id = ?", (task_id,))
            if row:
                self._finish(dict(row), "failed",
                             f"平台执行器异常：{type(exc).__name__}: {exc}"[:300], **usage)
            repo.audit(self.db, action="task_end", target=task_id, result="failed",
                       detail=f"执行器异常：{type(exc).__name__}")

    def _execute(self, task_id: str) -> None:
        task = self.db.one("SELECT * FROM tasks WHERE id = ?", (task_id,))
        if not task:
            return
        task = dict(task)
        if task["status"] in ("succeeded", "failed", "canceled"):
            return
        if task["cancel_requested"]:
            self._finish(task, "canceled", "在开始执行前被取消")
            return

        video = self.db.one("SELECT * FROM videos WHERE id = ?", (task["video_id"],))
        if not video:
            self._finish(task, "failed", t_error("task_video_missing", task["lang"]))
            return
        video = dict(video)
        media_missing = t_error(
            "task_media_missing" if video.get("media_kind") == "image" else "task_video_missing",
            task["lang"])
        if video.get("deleted_at"):
            self._finish(task, "failed", t_error("video_deleted", task["lang"]))
            return
        try:
            video_path = self._materialize_video(task, video)
        except (StorageError, OSError) as exc:
            self._finish(task, "failed",
                         f"{media_missing}（{type(exc).__name__}）")
            return
        if not video_path:
            self._finish(task, "failed", media_missing)
            return

        progress_path = self.settings.progress_dir / f"{task_id}.jsonl"
        progress_path.unlink(missing_ok=True)

        # 配额闸门（FR-006）：**在启动子进程之前**判断，耗尽时零模型调用
        tenant = self.db.one("SELECT * FROM tenants WHERE id = ?", (task["tenant_id"],))
        if tenant and tenant["call_quota"] and tenant["calls_used"] >= tenant["call_quota"]:
            self._finish(task, "failed", t_error("quota_exceeded", task["lang"]))
            repo.audit(self.db, action="quota_reject", actor=task["user_id"], tenant_id=task["tenant_id"],
                       target=task_id, result="rejected", detail="提交时额度已耗尽")
            return

        run_root = self.settings.runs_dir / task_id
        run_root.mkdir(parents=True, exist_ok=True)

        # 租户级场景包收紧：写成 JSON 文件交给引擎（不把配置塞进环境变量，便于回看）
        override = repo.get_pack_override(self.db, task["tenant_id"], task["pack"])
        pack_args: list[str] = []
        if override and override.get("enabled_types"):
            ov_path = run_root / "pack_overrides.json"
            ov_path.write_text(json.dumps({"enabled_types": override["enabled_types"]},
                                          ensure_ascii=False), encoding="utf-8")
            pack_args = ["--pack-overrides", str(ov_path)]

        call_log_path = run_root / "llm_calls.jsonl"
        cmd = [self.settings.engine_python, "-m", "panoptes.cli"]
        if task["mode"] == "analyze":
            cmd += [
                "analyze", str(video_path),
                "--out", str(run_root),
                "--pack", task["pack"],
                "--lang", task["lang"],
                "--strictness", task["strictness"],
                "--progress-file", str(progress_path),
                "--call-log", str(call_log_path),
                "--agent-log", str(run_root / "agent_run.jsonl"),
                "--fast-model", task["model_fast"] or DEFAULT_FAST_MODEL,
                "--strong-model", task["model_strong"] or DEFAULT_STRONG_MODEL,
                "--cache-dir", str(self.settings.var_dir / "engine-cache" / task["tenant_id"]),
                *pack_args,
            ]
            if task["concern"]:
                cmd += ["--concern", task["concern"]]
        elif task["mode"] == "superpod":
            # 016 视频/大图并行分析：执行面在引擎子进程内并行（不新增平台级子任务）
            try:
                sp_params = json.loads(task.get("params") or "{}")
            except ValueError:
                sp_params = {}
            budget = sp_params.get("budget") or {}
            run_id = superpod_index.run_id_for_task(task_id)
            media_kind = str(sp_params.get("media_kind") or video.get("media_kind") or "video")
            media_kind = "image" if media_kind == "image" else "video"
            run_mode = ("satellite" if media_kind == "image"
                        else str(sp_params.get("superpod_mode") or "scan"))
            args = [
                "superpod", "run", str(video_path),
                "--out", str(run_root),
                "--run-id", run_id,
                "--mode", run_mode,
                "--question", str(sp_params.get("question") or task["concern"] or ""),
                "--deadline-s", str(int(budget.get("deadline_s") or 600)),
                "--budget-calls", str(int(budget.get("max_calls") or 240)),
                "--pack", task["pack"],
                "--lang", task["lang"],
                "--progress-file", str(progress_path),
                "--call-log", str(call_log_path),
                "--cache-dir", str(self.settings.var_dir / "engine-cache" / task["tenant_id"]),
                "--tenant-id", task["tenant_id"],
                "--user-id", task["user_id"],
                "--media-id", task["video_id"],
                "--task-id", task_id,
                "--cancel-file", str(run_root / "superpod" / "cancel.request"),
            ]
            if media_kind == "image":
                args += ["--image", "--image-max-mp",
                         str(float(self.settings.superpod_max_media_mp))]
                detector = str(sp_params.get("detector") or "none")
                if detector not in ("none", "yolox"):
                    detector = "none"
                args += ["--detector", detector]
                if detector == "yolox":
                    model_path = str(sp_params.get("detector_model") or "")
                    if model_path:
                        args += ["--detector-model", model_path]
                    try:
                        detector_conf = float(sp_params.get("detector_conf") or 0.15)
                    except (TypeError, ValueError):
                        detector_conf = 0.15
                    args += ["--detector-conf", str(min(1.0, max(0.01, detector_conf)))]
            else:
                args += ["--granularity", str(sp_params.get("granularity") or "segment")]
            if sp_params.get("vision") is False:
                args += ["--no-vision"]
            if budget.get("max_input_tokens"):
                args += ["--budget-tokens", str(int(budget["max_input_tokens"]))]
            if sp_params.get("frame_justification"):
                fj_path = run_root / "frame_justification.json"
                fj_path.write_text(json.dumps(sp_params["frame_justification"], ensure_ascii=False),
                                   encoding="utf-8")
                args += ["--frame-justification", str(fj_path)]
            if sp_params.get("index_manifest"):
                im_path = run_root / "index_manifest.json"
                im_path.write_text(json.dumps(sp_params["index_manifest"], ensure_ascii=False),
                                   encoding="utf-8")
                args += ["--index-manifest", str(im_path)]
            if sp_params.get("pool_sizes"):
                args += ["--pools", json.dumps(sp_params["pool_sizes"], ensure_ascii=False)]
            if task["model_fast"]:
                args += ["--fast-model", task["model_fast"]]
            cmd += args
        elif task["mode"] == "statistics":
            # 013 交通流统计：确定性管线，零模型调用，不读凭证
            cmd += [
                "stats", str(video_path),
                "--out", str(run_root),
                "--pack", task["pack"],
                "--lang", task["lang"],
                "--progress-file", str(progress_path),
            ]
        elif task["mode"] == "monitoring":
            # 014 区域闯入监测：确定性管线 + 有界列车裁决（网关不可用时诚实降级）
            zones = []
            try:
                params = json.loads(task.get("params") or "{}")
                zones = params.get("zones") or []
            except ValueError:
                zones = []
            if not zones:
                self._finish(task, "failed", "缺少区域定义（zones）——监测任务必须提供区域")
                return
            zones_path = run_root / "zones.json"
            zones_path.write_text(json.dumps(zones, ensure_ascii=False), encoding="utf-8")
            cmd += [
                "zone", str(video_path),
                "--out", str(run_root),
                "--pack", task["pack"],
                "--lang", task["lang"],
                "--zones-json", str(zones_path),
                "--progress-file", str(progress_path),
                "--adjudicate",
            ]
        else:
            cmd += [
                "scan", str(video_path),
                "--out", str(run_root),
                "--pack", task["pack"],
                "--lang", task["lang"],
                "--progress-file", str(progress_path),
                # 观影包里记录的播放地址：用仓库相对路径，避免把绝对路径写进产物（FR-051）
                "--video-uri", video.get("rel_path") or "",
                *pack_args,
            ]

        env = child_env()
        if task["mode"] in ("analyze", "superpod"):
            resolved = self._resolve_for_task(task)
            need_model = True
            if task["mode"] == "superpod":
                try:
                    sp_env = json.loads(task.get("params") or "{}")
                except ValueError:
                    sp_env = {}
                need_model = sp_env.get("vision") is not False
            if task["mode"] == "analyze":
                if not resolved.configured:
                    self._finish(task, "failed",
                                 f"{resolved.note or ''}（{t_error('model_not_configured', task['lang'])}）")
                    return
                blocked = modelconfig.validate_endpoint(resolved.base_url, self.settings, db=self.db)
                if blocked:
                    self._finish(task, "failed",
                                 f"（{t_error(blocked, task['lang'])}）")
                    return
            if resolved.configured and need_model:
                blocked = modelconfig.validate_endpoint(resolved.base_url, self.settings, db=self.db)
                if task["mode"] == "analyze" or not blocked:
                    env.update(resolved.child_env())
            env["PYTHONIOENCODING"] = "utf-8"
            # agent 运行记录的归属（非敏感 id）；导入 DB 时仍以任务行为准。
            env["PANOPTES_TASK_TENANT_ID"] = task["tenant_id"]
            env["PANOPTES_TASK_USER_ID"] = task["user_id"]
            env["PANOPTES_TASK_ID"] = task_id
        # superpod：受理时写运行索引（幂等）；产物仍是事实源
        if task["mode"] == "superpod":
            try:
                superpod_index.ensure_run(self.db, self.settings, task)
            except Exception:  # noqa: BLE001 - 索引失败不阻断执行，收尾时会重试
                pass
        # 引擎源码路径：平台与引擎可能不在同一个已安装环境里
        src = str(self.settings.repo_root / "src")
        env["PYTHONPATH"] = src + os.pathsep + env.get("PYTHONPATH", "")

        repo.update_task(self.db, task_id, status="running",
                         started_at=task.get("started_at") or now_iso(), error="",
                         lease_owner=self.worker_id,
                         lease_until=health.lease_deadline_iso(health.LEASE_SECONDS),
                         heartbeat_at=now_iso())
        repo.audit(self.db, action="task_start", actor=task["user_id"], tenant_id=task["tenant_id"],
                   target=task_id, detail=f"mode={task['mode']} worker={self.worker_id}")

        timeout = self.settings.engine_timeout_s
        t0 = time.time()
        last_beat = t0
        rc = None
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
                if time.time() - last_beat >= 5:
                    # 续租失败 = 租约已被接管：立即停手，不写终态（fencing）。
                    if not repo.renew_lease(self.db, task_id, self.worker_id, health.LEASE_SECONDS):
                        self._terminate(proc)
                        repo.audit(self.db, action="task_lease_lost", tenant_id=task["tenant_id"],
                                   target=task_id, result="failed",
                                   detail="续租失败：租约已被其它 worker 接管")
                        return
                    last_beat = time.time()
                time.sleep(0.5)
            else:  # pragma: no cover - while True 只会 break
                rc = None

            # 取消可能由 `request_cancel` 直接 SIGTERM 引起：退出码会是 -15，
            # 但那是"按请求取消"，不是引擎失败。先看取消标记，再解释退出码。
            row = self.db.one("SELECT cancel_requested FROM tasks WHERE id = ?", (task_id,))
            if status == "succeeded" and row and row["cancel_requested"]:
                status, error = "canceled", "已按请求取消（引擎在阶段边界终止）"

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
        usage = self._ingest_usage(task_id, run_root=run_root)
        fields.update(usage)
        calls = int(usage.get("calls") or 0)
        if not calls and pkg:
            # 旧引擎没有台账：退回观影包的汇总（并如实保留，不把 0 当事实）
            budget = pkg.get("budget") or {}
            calls = int(budget.get("calls") or 0)
            fields.update(calls=calls, input_tokens=int(budget.get("input_tokens") or 0),
                          output_tokens=int(budget.get("output_tokens") or 0))
        if calls:
            # 以台账**覆盖**计数器：失败重试/重复读台账都不会把调用次数翻倍。
            repo.reconcile_tenant_calls(self.db, task["tenant_id"])
        # 引擎退出码 3/4（预算耗尽/全部解析失败）**不是**平台层失败：产物仍在、报告仍在，
        # 只是结论受限。此时状态保持 succeeded，把限制留给产物口径与报告去说（宪法 V）。
        if status == "failed" and pkg and rc in (3, 4, 7):
            fields["status"] = "succeeded"
            fields["error"] = f"引擎以受限方式完成（退出码 {rc}）：{error}"
            status = "succeeded"

        # 运行中超额：**不中止**，只标记并审计（提交时的闸门已经放行，不应把半程工作作废）。
        try:
            tenant_after = self.db.one("SELECT call_quota, calls_used FROM tenants WHERE id = ?",
                                       (task["tenant_id"],))
            if tenant_after and int(tenant_after["call_quota"] or 0) and \
                    int(tenant_after["calls_used"] or 0) > int(tenant_after["call_quota"]):
                repo.mark_quota_overrun(self.db, task_id)
                repo.audit(self.db, action="quota_overrun", tenant_id=task["tenant_id"],
                           user_id=task["user_id"], target=task_id, result="warn",
                           detail=f"calls_used={tenant_after['calls_used']} "
                                  f"quota={tenant_after['call_quota']}（任务未中止）")
        except Exception:  # noqa: BLE001 - 标记失败不应影响任务终态
            pass

        # 产物同步到对象存储：失败只标注、不把任务伪造成失败（产物仍可能从本地取回）。
        try:
            # 引擎实际目录是 `<out>/<video_id>_<frames>/`；同步它的内容，而不是空的外层目录。
            sync = artifacts.sync_to_storage(self.db, self.storage, task, run_dir or run_root)
            fields["storage_prefix"] = sync.get("prefix") or ""
            fields["artifacts_manifest_json"] = json.dumps(sync.get("manifest") or {},
                                                           ensure_ascii=False)
            if not sync.get("ok"):
                note = "部分产物未能写入对象存储：" + "、".join(
                    str(e.get("name")) for e in (sync.get("errors") or []))
                fields["error"] = (fields.get("error") + "；" if fields.get("error") else "") + note
        except Exception as exc:  # noqa: BLE001
            fields["error"] = (fields.get("error") + "；" if fields.get("error") else "") + \
                f"产物同步异常：{type(exc).__name__}"
            repo.audit(self.db, action="artifact_sync", tenant_id=task["tenant_id"],
                       user_id=task["user_id"], target=task_id, result="failed",
                       detail=type(exc).__name__)

        final_status = fields.pop("status")
        final_error = fields.pop("error")
        if not self._finish(task, final_status, final_error, **fields):
            return
        repo.audit(self.db, action="task_end", actor=task["user_id"], tenant_id=task["tenant_id"],
                   target=task_id, result=final_status,
                   detail=f"{task['mode']} 用时 {elapsed:.1f}s"
                          + (f"；{final_error}" if final_error else ""))

        # 004：只写索引 outbox，不同步等 embedding；失败不得改变任务终态。
        if final_status == "succeeded":
            # 012 T012：把事件绑成 Claim（幂等）。失败只审计，不改变任务终态；
            # 但绝不静默——报告页看不到 Claim 时必须能从审计里查到原因。
            try:
                from ..evidence import task_binding

                bound = task_binding.bind_task_events(
                    self.db, tenant_id=task["tenant_id"], user_id=task["user_id"],
                    task_id=task_id, video_id=str(task.get("video_id") or ""),
                    pkg=pkg, run_dir=run_dir)
                repo.audit(self.db, action="task_claims", tenant_id=task["tenant_id"],
                           user_id=task["user_id"], target=task_id, result="ok",
                           detail=f"claims={len(bound['claim_ids'])} "
                                  f"observations={len(bound['observation_ids'])}"
                                  + (f" limits={'; '.join(bound['limitations'][:3])}"
                                     if bound["limitations"] else ""))
            except Exception as exc:  # noqa: BLE001 - Claim 绑定是尽力而为
                repo.audit(self.db, action="task_claims", tenant_id=task["tenant_id"],
                           user_id=task["user_id"], target=task_id, result="failed",
                           detail=type(exc).__name__)
            try:
                from ..retrieval import service as retrieval_service
                indexed_task = dict(task)
                indexed_task.update(fields)
                indexed_task["status"] = "succeeded"
                retrieval_service.enqueue_task(
                    self.db, indexed_task, settings=self.settings
                )
            except Exception as exc:  # noqa: BLE001 - 检索入队是尽力而为
                repo.audit(self.db, action="retrieval_enqueue", tenant_id=task["tenant_id"],
                           user_id=task["user_id"], target=task_id, result="failed",
                           detail=type(exc).__name__)

    # -- 辅助 --------------------------------------------------------------
    def _materialize_video(self, task: dict, video: dict) -> Path | None:
        """本地 staging 缺失时从对象存储落盘（compose 里 api/worker 共享 /data，通常无需下载）。"""
        rel = video.get("rel_path") or ""
        if rel:
            path = (self.settings.var_dir / rel).resolve()
            if path.is_file():
                return path
        key = video.get("storage_key") or ""
        if not key:
            return None
        dest = (self.settings.var_dir / "uploads" / task["tenant_id"] / task["user_id"]
                / video["id"] / safe_name(video.get("name") or "video.mp4"))
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + f".part{os.getpid()}")
        try:
            with open(tmp, "wb") as out:
                for chunk in self.storage.open_range(key, scope=(task["tenant_id"], task["user_id"])):
                    out.write(chunk)
            tmp.replace(dest)
        finally:
            if tmp.exists():
                tmp.unlink(missing_ok=True)
        try:
            rel_path = str(dest.relative_to(self.settings.var_dir))
        except ValueError:
            rel_path = str(dest)
        repo.set_video_path(self.db, video["id"], rel_path)
        video["rel_path"] = rel_path
        return dest

    def _finish(self, task: dict, status: str, error: str, **fields) -> bool:
        """写终态并清租约。独立 worker 模式下带 fencing：租约被接管后不得覆盖。"""
        payload = {"status": status, "error": error, "ended_at": now_iso(), **fields}
        if self.embedded:
            repo.update_task(self.db, task["id"], **payload, lease_owner="",
                             lease_until=None, heartbeat_at=None)
            self._sync_run_record(task, status)
            return True
        if repo.finish_task_if_owner(self.db, task["id"], self.worker_id, **payload):
            self._sync_run_record(task, status)
            return True
        repo.audit(self.db, action="task_lease_lost", tenant_id=task.get("tenant_id", ""),
                   user_id=task.get("user_id", ""), target=task.get("id", ""),
                   result="failed", detail="终态写入被拒绝：租约已不属于本 worker")
        return False

    def _sync_run_record(self, task: dict, status: str) -> None:
        """任务终态同步到 Agent 运行记录（报告页"执行轨迹"读的就是这条记录）。

        不这么做：统计/监测任务没有 A3 计划确认路径，记录会永远停在 running，
        报告页与任务页对同一次执行给出两种状态（2026-10-26 实测故障）。
        失败不影响任务终态本身——记录只是旁证。
        """
        try:
            from ..agent import run_record

            run_record.sync_task_status(
                self.db, tenant_id=str(task.get("tenant_id") or ""),
                user_id=str(task.get("user_id") or ""), task_id=str(task.get("id") or ""),
                status=status)
        except Exception as exc:  # noqa: BLE001 - 记录同步失败不得改写任务终态
            try:
                repo.audit(self.db, action="agent_run_sync_failed",
                           tenant_id=str(task.get("tenant_id") or ""),
                           user_id=str(task.get("user_id") or ""),
                           target=str(task.get("id") or ""), result="failed",
                           detail=f"{type(exc).__name__}: {exc}"[:200])
            except Exception:  # noqa: BLE001 - 审计也不得挡住收尾
                pass
        if task.get("mode") == "superpod":
            # 产物是事实源：收尾时读 summary.json 回填索引；读不到就保留原状态，
            # API 会带 index_stale=true（以产物为准，不静默修补）。
            try:
                superpod_index.sync_from_artifacts(self.db, self.settings, task)
            except Exception:  # noqa: BLE001 - 索引同步失败不改变任务终态
                pass

    def _resolve_for_task(self, task: dict):
        from .modelconfig import resolve

        return resolve(self.db, self.settings, self.box, user_id=task["user_id"],
                       fast_default=DEFAULT_FAST_MODEL, strong_default=DEFAULT_STRONG_MODEL,
                       lang=str(task.get("lang") or "zh"),
                       profile_id=str(task.get("model_profile_id") or ""))

    def _ingest_usage(self, task_id: str, run_root: Path | None = None) -> dict:
        """把引擎台账读入库并返回任务用量字段。

        **失败/崩溃路径也会调用**：台账是逐行追加的，P5 抛异常时前面已经发生的调用
        仍然在文件里。没有台账（旧引擎/scan）时返回空字典，绝不编造 0 之外的数字。
        """
        task = self.db.one("SELECT * FROM tasks WHERE id = ?", (task_id,))
        if not task:
            return {}
        task = dict(task)
        root = run_root or (self.settings.runs_dir / task_id)
        entries = read_calls(root / "llm_calls.jsonl")
        # 002 harness：引擎把 run/step/decision 写成 JSONL；成功、失败、取消都要导入。
        agent_payload = read_agent_run(root / "agent_run.jsonl")
        if agent_payload:
            repo.import_agent_run(
                self.db, tenant_id=task["tenant_id"], user_id=task["user_id"],
                task_id=task_id, payload=agent_payload)
        if not entries:
            return {}
        repo.replace_llm_calls(
            self.db, task_id=task_id, tenant_id=task["tenant_id"], user_id=task["user_id"],
            entries=entries,
        )
        calls = sum(1 for e in entries if not e.get("cached"))
        return {
            "calls": calls,
            "input_tokens": sum(int(e.get("input_tokens") or 0) for e in entries),
            "output_tokens": sum(int(e.get("output_tokens") or 0) for e in entries),
        }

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
        self._stop.set()
        with self._lock:
            procs = list(self._procs.values())
        for p in procs:
            self._terminate(p)
        self.pool.shutdown(wait=False, cancel_futures=True)


def recover_on_start(db: Database, *, lang: str = "zh",
                     settings: PlatformSettings | None = None) -> int:
    """启动恢复（FR-022）：把上次进程留下的"运行中/排队中"任务**如实**置为失败并说明原因。

    007 追加：在置失败前先读一次引擎台账——服务重启时已经发生的模型调用不能清零。
    """
    orphans = [dict(r) for r in db.query(
        "SELECT * FROM tasks WHERE status IN ('running','queued')")]
    if settings:
        for task in orphans:
            entries = read_calls(settings.runs_dir / task["id"] / "llm_calls.jsonl")
            if not entries:
                continue
            repo.replace_llm_calls(
                db, task_id=task["id"], tenant_id=task["tenant_id"], user_id=task["user_id"],
                entries=entries,
            )
            repo.update_task(
                db, task["id"],
                calls=sum(1 for e in entries if not e.get("cached")),
                input_tokens=sum(int(e.get("input_tokens") or 0) for e in entries),
                output_tokens=sum(int(e.get("output_tokens") or 0) for e in entries),
            )
            repo.reconcile_tenant_calls(db, task["tenant_id"])
    return repo.mark_interrupted(db, t_error("restart_interrupted", lang))


# -- 进程内 runner 注册表（033 T150） -------------------------------------
#: 不是第二份队列，只是同一个 `app.state.runner` 的进程内引用：对话里的
#: `run_pipeline` 工具需要把任务入队，而它拿不到 FastAPI 的 `request.app.state`。
_RUNNER: TaskRunner | None = None
_RUNNER_LOCK = threading.Lock()


def register_runner(runner: TaskRunner) -> None:
    """登记本进程的队列（启动时由 app / worker 调用）。"""
    global _RUNNER
    with _RUNNER_LOCK:
        _RUNNER = runner


def get_runner() -> TaskRunner | None:
    """取本进程的队列；没有就返回 None（工具必须如实说"队列不在本进程"）。"""
    with _RUNNER_LOCK:
        return _RUNNER


def clear_runner() -> None:
    global _RUNNER
    with _RUNNER_LOCK:
        _RUNNER = None

"""FastAPI 网关（003）。

分层：本模块只做 HTTP 语义（认证、租户作用域、语言协商、错误形状），
业务分别落在 `repo`（数据）、`modelconfig`（模型）、`tasks`（执行）、`artifacts`（产物解读）。

三条贯穿全文件的纪律：
1. **跨租户一律 404**：越权与不存在必须不可区分（FR-005）；为此所有资源查询都把 tenant_id 写进 SQL。
2. **语言协商在每个响应上生效**：`?lang=` > `Accept-Language` > 用户 > 租户 > 平台默认（FR-032/035）。
3. **错误结构统一**：`{"error":{code,message,request_id,lang}}`（FR-042），消息双语齐备（FR-034）。
"""

from __future__ import annotations

import json
import os
import shutil
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Request, UploadFile
from fastapi.responses import JSONResponse, RedirectResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.staticfiles import StaticFiles

from ..llm.credentials import redact
from . import artifacts, modelconfig, repo, security, vault
from .config import PlatformSettings, get_settings
from .db import Database, now_iso
from .media import range_response
from .messages import audit as messages_audit
from .messages import negotiate_lang, t_error, t_notice
from .secrets import SecretBox, SecretBoxError, mask
from .tasks import TaskRunner, recover_on_start

VERSION = "1.0.0"

#: 状态变更请求必须带的头（防"简单表单"式 CSRF；同源前端在 api.js 里统一带）
CSRF_HEADER = "x-panoptes-client"


# ---------------------------------------------------------------------------
# 错误
# ---------------------------------------------------------------------------
class ApiError(Exception):
    def __init__(self, code: str, status: int = 400, lang: str = "zh", **details):
        super().__init__(code)
        self.code = code
        self.status = status
        self.lang = lang
        self.details = details


@dataclass
class Principal:
    """一次请求的认证主体。"""

    user: dict
    tenant: dict
    via: str                     # token | cookie | api_key
    api_key: dict | None = None

    @property
    def tenant_id(self) -> str:
        return self.tenant["id"]

    @property
    def user_id(self) -> str:
        return self.user["id"]

    @property
    def is_platform_admin(self) -> bool:
        return self.user.get("role") == "platform_admin"


# ---------------------------------------------------------------------------
# 简易限流（FR-007）：每主体每窗口的令牌桶
# ---------------------------------------------------------------------------
class RateLimiter:
    def __init__(self, per_minute: int = 300):
        self.per_minute = per_minute
        self._hits: dict[str, deque] = defaultdict(deque)

    def check(self, bucket: str) -> tuple[bool, int]:
        now = time.time()
        q = self._hits[bucket]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= self.per_minute:
            retry = int(60 - (now - q[0])) + 1
            return False, max(1, retry)
        q.append(now)
        return True, 0


# ---------------------------------------------------------------------------
# 应用工厂
# ---------------------------------------------------------------------------
def create_app(settings: PlatformSettings | None = None) -> FastAPI:
    settings = settings or get_settings()
    settings.ensure_dirs()
    db = Database(settings.db_path)
    box = SecretBox(settings.secret_key_path)

    # 首次启动：建立平台管理员（已存在则不动，绝不重置口令）
    boot = repo.bootstrap_admin(db, username=settings.bootstrap_admin,
                                password=settings.bootstrap_password,
                                tenant_name=settings.bootstrap_tenant)
    interrupted = recover_on_start(db) if boot else 0

    pol = modelconfig.policy(db, settings)
    runner = TaskRunner(db, settings, box, workers=int(pol.get("task_concurrency", 1)))

    app = FastAPI(
        title="九问百目 Panoptes · 平台 API",
        version=VERSION,
        description="视频异常事件分析平台：多租户、任务队列、受权媒体、模型配置（003）",
        docs_url="/api/docs", openapi_url="/api/openapi.json",
    )
    app.state.settings = settings
    app.state.db = db
    app.state.box = box
    app.state.runner = runner
    app.state.limiter = RateLimiter()
    app.state.bootstrap = boot
    app.state.interrupted = interrupted

    # ---- 请求标识 + 统一错误形状 ----------------------------------------
    @app.middleware("http")
    async def _request_id(request: Request, call_next):
        rid = request.headers.get("X-Request-Id") or f"req_{os.urandom(6).hex()}"
        request.state.request_id = rid
        try:
            resp = await call_next(request)
        except ApiError as exc:                       # 中间件里也不放过
            return _error_response(exc, rid)
        except Exception as exc:                      # pragma: no cover - 兜底
            return _error_response(
                ApiError("internal_error", 500, "zh", request_id=rid), rid,
                detail=f"{type(exc).__name__}: {exc}",
            )
        resp.headers["X-Request-Id"] = rid
        return resp

    @app.exception_handler(ApiError)
    async def _api_error_handler(request: Request, exc: ApiError):
        return _error_response(exc, getattr(request.state, "request_id", ""))

    # ---- 认证 ------------------------------------------------------------
    def _bearer(request: Request) -> str:
        raw = request.headers.get("Authorization") or ""
        if raw.lower().startswith("bearer "):
            return raw[7:].strip()
        return ""

    def authenticate(request: Request, *, touch: bool = True) -> Principal:
        token = _bearer(request)
        cookie = request.cookies.get(settings.cookie_name, "")
        if token and security.is_api_key(token):
            row = repo.find_api_key(db, token)
            # 吊销/不存在一律同样处理：不泄露"这把 Key 是否存在"（US3-2）
            if not row or row.get("revoked_at"):
                raise ApiError("unauthenticated", 401, _lang(request))
            user = repo.get_user(db, row["user_id"])
            tenant = repo.get_tenant(db, row["tenant_id"])
            if not user or not tenant or not user.get("enabled") or not tenant.get("enabled"):
                raise ApiError("unauthenticated", 401, _lang(request))
            if touch:
                repo.touch_api_key(db, row["id"])
            return Principal(user=user, tenant=tenant, via="api_key", api_key=row)

        raw = token or cookie
        if not raw:
            raise ApiError("unauthenticated", 401, _lang(request))
        payload = security.decode_token(raw, settings.jwt_secret())
        if not payload:
            raise ApiError("unauthenticated", 401, _lang(request))
        user = repo.get_user(db, str(payload.get("sub", "")))
        if not user or not user.get("enabled"):
            raise ApiError("unauthenticated", 401, _lang(request))
        if int(payload.get("epoch", -1)) != int(user.get("token_epoch", 0)):
            # 改密/停用后签发的旧令牌：立即失效（JWT 本身不可撤销，靠 epoch 收口）
            raise ApiError("unauthenticated", 401, _lang(request))
        tenant = repo.get_tenant(db, user["tenant_id"])
        if not tenant or not tenant.get("enabled"):
            raise ApiError("unauthenticated", 401, _lang(request))
        via = "token" if token else "cookie"
        if via == "cookie" and request.method in ("POST", "PUT", "PATCH", "DELETE"):
            if request.headers.get(CSRF_HEADER) != "web":
                raise ApiError("forbidden", 403, _lang(request))
        return Principal(user=user, tenant=tenant, via=via)

    def optional_principal(request: Request) -> Principal | None:
        try:
            return authenticate(request, touch=False)
        except ApiError:
            return None

    def _lang(request: Request, principal: Principal | None = None) -> str:
        pol_now = modelconfig.policy(db, settings)
        user_lang = principal.user.get("lang") if principal else None
        tenant_lang = principal.tenant.get("default_lang") if principal else None
        lang, _fell_back = negotiate_lang(
            query=request.query_params.get("lang"),
            header=request.headers.get("Accept-Language"),
            user_lang=user_lang, tenant_lang=tenant_lang,
            default=str(pol_now.get("default_lang") or "zh"),
        )
        return lang

    def principal_of(request: Request) -> Principal:
        p = authenticate(request)
        allowed, retry = app.state.limiter.check(f"p:{p.tenant_id}:{p.user_id}")
        if not allowed:
            raise ApiError("rate_limited", 429, _lang(request, p), retry_after=retry)
        return p

    def admin_of(request: Request) -> Principal:
        p = principal_of(request)
        if not p.is_platform_admin:
            raise ApiError("admin_only", 403, _lang(request, p))
        return p

    def audit(request: Request, action: str, *, p: Principal | None = None, target: str = "",
              result: str = "ok", detail: str = "", tenant_id: str = "", user_id: str = "",
              actor: str = "") -> None:
        repo.audit(
            db, action=action,
            actor=(p.user.get("username") if p else actor),
            tenant_id=(p.tenant_id if p else tenant_id),
            user_id=(p.user_id if p else user_id),
            target=target, result=result, detail=detail,
            request_id=getattr(request.state, "request_id", ""),
            ip=(request.client.host if request.client else ""),
        )

    # ---- 语言与视图辅助 ---------------------------------------------------
    def lang_response(request: Request, payload: dict, principal: Principal | None = None,
                      status: int = 200) -> JSONResponse:
        """所有响应回带实际所用语言（FR-035 的"明示"）。"""
        payload = dict(payload)
        payload["lang"] = _lang(request, principal)
        return JSONResponse(payload, status_code=status)

    # =======================================================================
    # 健康与登录态
    # =======================================================================
    @app.get("/api/health")
    async def health(request: Request):
        notes = [
            "平台后端（003）：多租户、任务队列、受权媒体、模型配置。",
            "任务产物来自引擎真实运行；扫描分析（scan）零 token，全流程分析（analyze）会调用模型并产生费用。",
        ]
        if settings.insecure_default_admin():
            notes.insert(0, t_notice("default_admin_password", _lang(request)))
        if app.state.interrupted:
            notes.append(f"启动时把 {app.state.interrupted} 个上次未完成的任务如实标记为失败（服务重启中断）。")
        return {
            "ok": True, "platform": True, "version": VERSION,
            "origin": f"{request.url.scheme}://{request.headers.get('host', request.url.netloc)}",
            "tasks": len(repo.list_tasks(db, "")), "capabilities": [
                "auth", "tenants", "videos", "tasks", "media", "model_config",
                "api_keys", "admin", "i18n",
            ],
            "notes": notes,
            "lang": _lang(request),
        }

    @app.post("/api/auth/register")
    async def register(request: Request):
        body = await _json_body(request)
        lang = _lang(request)
        username = str(body.get("username", "")).strip()
        password = str(body.get("password", ""))
        problem = _username_problem(username) or security.password_problem(password)
        if problem:
            raise ApiError(problem, 400, lang)
        if repo.get_user_by_username(db, username):
            raise ApiError("username_taken", 409, lang)
        invite = str(body.get("invite_code", "")).strip()
        if invite:
            tenant = repo.get_tenant(db, invite)
            if not tenant or not tenant.get("enabled"):
                raise ApiError("invite_invalid", 400, lang)
            role = "member"
        else:
            tenant = repo.create_tenant(db, str(body.get("org") or f"{username} 的工作区"),
                                        default_lang=lang)
            role = "tenant_admin"
        user = repo.create_user(db, tenant_id=tenant["id"], username=username, password=password,
                                display_name=str(body.get("display_name") or username),
                                role=role, lang=str(body.get("lang") or lang))
        audit(request, "register", tenant_id=tenant["id"], user_id=user["id"],
              actor=username, target=username, detail=f"tenant={tenant['name']} role={role}")
        # 注册即登录：省掉"刚注册完还要再登一次"的往返（与 login 用同一套 Cookie 语义）
        payload = _session_payload(settings, user, tenant)
        resp = lang_response(request, payload, status=201)
        _set_session_cookie(resp, settings, payload["token"])
        return resp

    @app.post("/api/auth/login")
    async def login(request: Request):
        body = await _json_body(request)
        lang = _lang(request)
        username = str(body.get("username", "")).strip()
        password = str(body.get("password", ""))
        user = repo.get_user_by_username(db, username)
        if not user or not security.verify_password(password, user["password_hash"]):
            # 失败也审计（US3 与 FR-011 的口径一致：认证失败是可追溯事件）
            audit(request, "login", target=username, result="rejected", detail="凭证错误")
            raise ApiError("bad_credentials", 401, lang)
        if not user["enabled"]:
            audit(request, "login", target=username, result="rejected", detail="账号已停用")
            raise ApiError("user_disabled", 403, lang)
        tenant = repo.get_tenant(db, user["tenant_id"])
        if not tenant or not tenant.get("enabled"):
            raise ApiError("user_disabled", 403, lang)
        repo.touch_login(db, user["id"])
        audit(request, "login", tenant_id=tenant["id"], user_id=user["id"], actor=username,
              target=username, detail="登录成功")
        payload = _session_payload(settings, user, tenant)
        resp = lang_response(request, payload)
        _set_session_cookie(resp, settings, payload["token"])
        return resp

    @app.post("/api/auth/logout")
    async def logout(request: Request):
        resp = lang_response(request, {"ok": True})
        resp.delete_cookie(settings.cookie_name, path="/")
        return resp

    @app.get("/api/auth/session")
    async def session_info(request: Request):
        p = authenticate(request)
        caps = modelconfig.policy(db, settings)
        resolved = modelconfig.resolve(db, settings, box, user_id=p.user_id, lang=_lang(request, p),
                                       fast_default="deepseek-v4.1-flash", strong_default="glm-5.3-flash")
        return lang_response(request, {
            "user": _public_user(p.user), "tenant": _public_tenant(p.tenant), "role": p.user["role"],
            "lang": _lang(request, p),
            "capabilities": {
                "admin": p.is_platform_admin,
                "tenant_admin": p.user["role"] in ("tenant_admin", "platform_admin"),
                "model_source": resolved.source,
                "can_submit": True,
                "allow_user_config": bool(caps.get("allow_user_config")),
                "via": p.via,
            },
        }, p)

    @app.patch("/api/auth/prefs")
    async def update_prefs(request: Request):
        p = principal_of(request)
        body = await _json_body(request)
        lang = str(body.get("lang") or "").strip()
        if lang and lang not in ("zh", "en"):
            raise ApiError("validation_failed", 400, _lang(request, p), detail="lang 只支持 zh / en")
        repo.update_user(db, p.user_id, {"lang": lang} if lang else {})
        audit(request, "prefs_update", p=p, detail=f"lang={lang}")
        return lang_response(request, {"ok": True, "lang": lang or _lang(request, p)}, p)

    # =======================================================================
    # 视频资产
    # =======================================================================
    @app.get("/api/videos")
    async def list_videos(request: Request):
        p = principal_of(request)
        return lang_response(request, {"videos": [_public_video(v) for v in repo.list_videos(db, p.tenant_id)]}, p)

    @app.post("/api/videos")
    async def upload_video(request: Request, file: UploadFile = File(...)):
        p = principal_of(request)
        lang = _lang(request, p)
        pol_now = modelconfig.policy(db, settings)
        limit_mb = int(pol_now.get("max_upload_mb", 512))
        name = Path(file.filename or "video.mp4").name
        if not name:
            raise ApiError("upload_missing", 400, lang)

        tmp_dir = settings.var_dir / "tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        tmp = tmp_dir / f"upload_{os.urandom(8).hex()}_{name}"
        size = 0
        try:
            with open(tmp, "wb") as f:
                while True:
                    chunk = await file.read(1 << 20)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > limit_mb * 1024 * 1024:
                        raise ApiError("upload_too_large", 413, lang, limit_mb=limit_mb)
                    f.write(chunk)
            if size == 0:
                raise ApiError("upload_missing", 400, lang)

            # 素材体检：**解码实测**时长/帧率/分辨率，不可解析的一律不登记为资产（FR-013/014）
            from ..media.probe import VideoProbeError, probe

            try:
                profile = await run_in_threadpool(probe, tmp, count_frames=True)
            except VideoProbeError as exc:
                raise ApiError("video_unreadable", 422, lang, detail=redact(str(exc))[:200])

            video = repo.create_video(
                db, tenant_id=p.tenant_id, user_id=p.user_id, name=name,
                rel_path="",  # 先建记录拿到 id，再把文件搬到最终位置
                size_bytes=size,
                probe={"duration_s": profile.duration_s, "fps": profile.fps, "width": profile.width,
                       "height": profile.height, "n_frames": profile.n_frames},
                notes=list(profile.notes or []),
            )
            rel = Path("uploads") / p.tenant_id / video["id"] / name
            dest = settings.var_dir / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(tmp), str(dest))
            with db.tx() as cur:
                cur.execute("UPDATE videos SET rel_path = ? WHERE id = ?", (str(rel), video["id"]))
            video = repo.get_video(db, p.tenant_id, video["id"]) or video
            audit(request, "video_upload", p=p, target=video["id"],
                  detail=f"{name} {size} bytes {profile.duration_s:.2f}s")
            return lang_response(request, {"video": _public_video(video), "notes": [
                "时长/帧率/分辨率取自 ffprobe 解码实测（不采信容器 duration）。",
            ]}, p, status=201)
        finally:
            if tmp.exists():
                tmp.unlink(missing_ok=True)

    @app.delete("/api/videos/{video_id}")
    async def delete_video(request: Request, video_id: str):
        p = principal_of(request)
        video = repo.get_video(db, p.tenant_id, video_id)
        if not video:
            raise ApiError("not_found", 404, _lang(request, p))
        repo.soft_delete_video(db, p.tenant_id, video_id)
        # 媒体可访问性随删除同步失效（FR-039）：文件与库记录一起失效，避免"已删但地址仍可用"
        path = settings.var_dir / video["rel_path"] if video.get("rel_path") else None
        if path and path.exists():
            path.unlink(missing_ok=True)
        audit(request, "video_delete", p=p, target=video_id, detail=video["name"])
        return lang_response(request, {"ok": True}, p)

    # =======================================================================
    # 任务
    # =======================================================================
    @app.post("/api/tasks")
    async def submit_task(request: Request):
        p = principal_of(request)
        lang = _lang(request, p)
        body = await _json_body(request)
        video = repo.get_video(db, p.tenant_id, str(body.get("video_id", "")))
        if not video:
            raise ApiError("not_found", 404, lang)
        mode = str(body.get("mode") or "scan")
        if mode not in ("scan", "analyze"):
            raise ApiError("validation_failed", 400, lang, detail="mode 只支持 scan / analyze")

        resolved = modelconfig.resolve(db, settings, box, user_id=p.user_id, lang=lang,
                                       fast_default="deepseek-v4.1-flash", strong_default="glm-5.3-flash")
        if mode == "analyze" and not resolved.configured:
            raise ApiError("model_not_configured", 422, lang)

        pol_now = modelconfig.policy(db, settings)
        if p.tenant.get("call_quota"):
            if int(p.tenant.get("calls_used") or 0) >= int(p.tenant["call_quota"]):
                audit(request, "quota_reject", p=p, target=video["id"], result="rejected",
                      detail="租户额度已耗尽")
                raise ApiError("quota_exceeded", 429, lang)

        task = repo.create_task(
            db, tenant_id=p.tenant_id, user_id=p.user_id, video_id=video["id"], mode=mode,
            concern=str(body.get("concern") or "")[:2000], pack=str(body.get("pack") or "traffic"),
            strictness=str(body.get("strictness") or "normal"),
            lang=str(body.get("lang") or lang),
            model_source=resolved.source if mode == "analyze" else "none",
            model_label=resolved.label if mode == "analyze" else "",
            model_fast=(resolved.fast_model if mode == "analyze" else ""),
            model_strong=(resolved.strong_model if mode == "analyze" else ""),
        )
        audit(request, "task_submit", p=p, target=task["id"],
              detail=f"mode={mode} video={video['name']} model={resolved.label or '—'}")
        app.state.runner.submit(task["id"])
        payload = _task_payload(db, settings, task, principal=p, lang=lang)
        return lang_response(request, {"task": payload["summary"] | {"platform": payload["platform"]}}, p, status=202)

    @app.get("/api/tasks")
    async def list_tasks(request: Request):
        p = principal_of(request)
        rows = repo.list_tasks(db, p.tenant_id)
        tasks, notes = [], []
        for row in rows:
            payload = _task_payload(db, settings, row, principal=p, lang=_lang(request, p), light=True)
            tasks.append(payload["summary"] | {"platform": payload["platform"]})
        if not tasks:
            notes.append("本租户还没有任务。到「提交分析」上传一段视频即可：扫描分析零 token，全流程分析会调用模型。")
        return lang_response(request, {"tasks": tasks, "notes": notes,
                                       "generated_at": now_iso()}, p)

    @app.get("/api/tasks/{task_id}")
    async def task_detail(request: Request, task_id: str):
        p = principal_of(request)
        row = repo.get_task(db, p.tenant_id, task_id)
        if not row:
            raise ApiError("not_found", 404, _lang(request, p))
        payload = _task_payload(db, settings, row, principal=p, lang=_lang(request, p))
        detail = payload["detail"]
        detail["platform"] = payload["platform"]
        return lang_response(request, detail, p)

    @app.post("/api/tasks/{task_id}/cancel")
    async def cancel_task(request: Request, task_id: str):
        p = principal_of(request)
        lang = _lang(request, p)
        row = repo.get_task(db, p.tenant_id, task_id)
        if not row:
            raise ApiError("not_found", 404, lang)
        if row["status"] in ("succeeded", "failed", "canceled"):
            raise ApiError("task_not_cancellable", 409, lang, status=row["status"])
        app.state.runner.request_cancel(task_id)
        if row["status"] == "queued":
            repo.update_task(db, task_id, status="canceled", ended_at=now_iso(), error="在开始执行前被取消")
        audit(request, "task_cancel", p=p, target=task_id, detail=f"原状态 {row['status']}")
        fresh = repo.get_task(db, p.tenant_id, task_id) or row
        return lang_response(request, {"ok": True, "status": fresh["status"],
                                       "note": t_error("cancel_requested", lang)}, p)

    @app.get("/api/tasks/{task_id}/artifact/{name}")
    async def get_artifact(request: Request, task_id: str, name: str):
        p = principal_of(request)
        lang = _lang(request, p)
        row = repo.get_task(db, p.tenant_id, task_id)
        if not row:
            raise ApiError("not_found", 404, lang)
        if name not in artifacts.ARTIFACTS:
            raise ApiError("artifact_not_found", 404, lang)
        run_dir = _run_dir(settings, row)
        path = (run_dir / name) if run_dir else None
        if not path or not path.is_file():
            raise ApiError("artifact_not_found", 404, lang)
        return range_response(path, request.headers.get("Range", ""))

    # =======================================================================
    # 受权媒体
    # =======================================================================
    @app.get("/api/media/{task_id}")
    async def media(request: Request, task_id: str):
        p = principal_of(request)
        row = repo.get_task(db, p.tenant_id, task_id)
        if not row:
            raise ApiError("not_found", 404, _lang(request, p))
        video = db.one("SELECT * FROM videos WHERE id = ? AND tenant_id = ?",
                       (row["video_id"], p.tenant_id))
        if not video or video["deleted_at"]:
            raise ApiError("not_found", 404, _lang(request, p))
        path = settings.var_dir / video["rel_path"]
        if not path.is_file():
            raise ApiError("not_found", 404, _lang(request, p))
        return range_response(path, request.headers.get("Range", ""))

    @app.get("/api/media/{task_id}/frames/{name}")
    async def media_frame(request: Request, task_id: str, name: str):
        p = principal_of(request)
        row = repo.get_task(db, p.tenant_id, task_id)
        if not row:
            raise ApiError("not_found", 404, _lang(request, p))
        run_dir = _run_dir(settings, row)
        if not run_dir:
            raise ApiError("not_found", 404, _lang(request, p))
        # 只允许 frames 目录内的文件名（不接受路径分隔符，杜绝穿越）
        if "/" in name or "\\" in name or name.startswith("."):
            raise ApiError("not_found", 404, _lang(request, p))
        path = run_dir / "frames" / name
        if not path.is_file():
            raise ApiError("not_found", 404, _lang(request, p))
        return range_response(path, request.headers.get("Range", ""))

    # =======================================================================
    # 数据面（场景包 / 可观测）
    # =======================================================================
    @app.get("/api/packs")
    async def packs(request: Request):
        p = principal_of(request)
        return lang_response(request, _packs_payload(settings), p)

    @app.get("/api/observability")
    async def observability(request: Request):
        p = principal_of(request)
        runs = []
        for row in repo.list_tasks(db, p.tenant_id):
            run_dir = _run_dir(settings, row)
            if run_dir:
                runs.append((row["id"], run_dir))
        payload = artifacts.observability(runs, scope_label=f"租户「{p.tenant['name']}」的 {len(runs)} 个任务")
        return lang_response(request, payload, p)

    # =======================================================================
    # API Key
    # =======================================================================
    @app.get("/api/keys")
    async def list_keys(request: Request):
        p = principal_of(request)
        return lang_response(request, {"keys": [_public_key(k) for k in repo.list_api_keys(db, p.tenant_id)]}, p)

    @app.post("/api/keys")
    async def create_key(request: Request):
        p = principal_of(request)
        body = await _json_body(request)
        issued = security.new_api_key()
        row = repo.create_api_key(db, tenant_id=p.tenant_id, user_id=p.user_id,
                                  label=str(body.get("label") or "集成方 Key")[:120],
                                  prefix=issued.prefix, digest=issued.digest)
        audit(request, "apikey_create", p=p, target=row["id"], detail=row["label"])
        # 完整密钥**仅此一次**出现在响应里（宪法 Principle VIII）
        return lang_response(request, {
            "key": issued.full, "api_key": _public_key(row),
            "notice": t_notice("askey_issued_once", _lang(request, p)),
        }, p, status=201)

    @app.delete("/api/keys/{key_id}")
    async def revoke_key(request: Request, key_id: str):
        p = principal_of(request)
        row = repo.revoke_api_key(db, p.tenant_id, key_id)
        if not row:
            raise ApiError("not_found", 404, _lang(request, p))
        audit(request, "apikey_revoke", p=p, target=key_id, detail=row["label"])
        return lang_response(request, {"ok": True, "api_key": _public_key(row)}, p)

    # =======================================================================
    # 模型配置（用户侧）
    # =======================================================================
    @app.get("/api/model/presets")
    async def model_presets(request: Request):
        p = principal_of(request)
        return lang_response(request, modelconfig.preset_payload(db, settings), p)

    @app.get("/api/model/config")
    async def model_config_get(request: Request):
        p = principal_of(request)
        lang0 = _lang(request, p)
        resolved = modelconfig.resolve(db, settings, box, user_id=p.user_id, lang=lang0,
                                       fast_default="deepseek-v4.1-flash", strong_default="glm-5.3-flash")
        user_row = repo.get_model_config(db, "user", p.user_id)
        sys_row = repo.get_model_config(db, "system")
        hints = []
        pol_now = modelconfig.policy(db, settings)
        zh = lang0 == "zh"
        if not pol_now.get("allow_user_config", True):
            hints.append("管理员已关闭「用户自配模型」，本账号只能用系统默认。" if zh else
                         "The administrator disabled per-user model config; this account can only use the system default.")
        if user_row and user_row.get("api_key_enc") and not _user_vault(settings, db, box, p.user_id, user_row)["readable"]:
            # 自有配置读不出来时必须**明说**，并讲清当前用的是谁——否则用户会以为"我的配置还在生效"
            hints.insert(0, (
                "⚠️ 你的已存 API Key **无法解密**（平台的加密密钥文件可能已更换或丢失），"
                "本次实际使用的是" + ("系统默认" if resolved.source == "system" else "其它来源" if resolved.source != "none" else "无（请重新填写）")
                + "。请重新填写一次 API Key（可先在下方历史版本里找回上一版）。" if zh else
                "⚠️ Your stored API key **cannot be decrypted** (the platform's encryption key file may have "
                "changed or been lost). This session is using " +
                ("the system default" if resolved.source == "system" else "another source" if resolved.source != "none" else "nothing (please re-enter it)")
                + ". Please enter the key again (you can try restoring a previous revision below)."))
        if resolved.source == "none":
            hints.append("尚未配置任何模型：扫描分析（scan）仍可用（零 token）；全流程分析需要模型。" if zh else
                         "No model configured: scan analysis (zero token) still works; full analysis needs a model.")
        if resolved.note:
            hints.append(resolved.note)
        return lang_response(request, {
            "source": resolved.source,
            "effective": modelconfig.public_view(resolved),
            "user": _masked_config(user_row),
            "system": _masked_config(sys_row),
            "hints": hints,
            "vault": _user_vault(settings, db, box, p.user_id, user_row),
        }, p)

    @app.put("/api/model/config")
    async def model_config_put(request: Request):
        p = principal_of(request)
        lang = _lang(request, p)
        pol_now = modelconfig.policy(db, settings)
        if not pol_now.get("allow_user_config", True):
            raise ApiError("forbidden", 403, lang)
        body = await _json_body(request)
        row = _write_config(db, box, scope="user", owner_id=p.user_id, body=body, lang=lang,
                            keep=repo.get_model_config(db, "user", p.user_id))
        audit(request, "model_config_user", p=p, target=row["id"],
              detail=f"{row['preset']} {row['fast_model']}/{row['strong_model']}")
        return lang_response(request, {"ok": True, "config": _masked_config(row)}, p)

    @app.post("/api/model/config/restore")
    async def model_config_restore(request: Request):
        """把某一历史版本恢复为当前配置（**密文原样回写，平台不解密、不回显**）。

        为什么需要它：密钥只回掩码，用户一旦改错且没留存原值，那颗 Key 就找不回来了。
        历史版本（最多每作用域 10 份）让"改错了"变成可撤销的动作。
        """
        p = principal_of(request)
        lang = _lang(request, p)
        body = await _json_body(request)
        entry_id = str(body.get("history_id") or "")
        entry = repo.get_config_history_entry(db, "user", p.user_id, entry_id)
        if not entry:
            raise ApiError("not_found", 404, lang)
        current = repo.get_model_config(db, "user", p.user_id)
        row = repo.upsert_model_config(
            db, scope="user", owner_id=p.user_id, preset=entry["preset"], label=entry["label"],
            kind=entry["kind"], base_url=entry["base_url"], api_key_enc=entry["api_key_enc"],
            api_key_hint=entry["api_key_hint"], models=list(entry.get("models") or []),
            fast_model=entry["fast_model"], strong_model=entry["strong_model"],
            updated_by=p.user_id,
        )
        audit(request, "model_config_restore", p=p, target=row["id"],
              detail=f"恢复 {entry['saved_at']} 的版本（当前版本已另存为历史）")
        return lang_response(request, {"ok": True, "config": _masked_config(row),
                                       "restored_from": entry["saved_at"],
                                       "previous": _masked_config(current)}, p)

    @app.delete("/api/model/config")
    async def model_config_delete(request: Request):
        p = principal_of(request)
        repo.delete_model_config(db, "user", p.user_id)
        audit(request, "model_config_user_clear", p=p)
        resolved = modelconfig.resolve(db, settings, box, user_id=p.user_id, lang=_lang(request, p),
                                       fast_default="deepseek-v4.1-flash", strong_default="glm-5.3-flash")
        return lang_response(request, {"ok": True, "source": resolved.source}, p)

    @app.post("/api/model/test")
    async def model_test(request: Request):
        p = principal_of(request)
        lang = _lang(request, p)
        body = await _json_body(request)
        cfg = _probe_input(settings, db, box, body, lang=lang, keep=repo.get_model_config(db, "user", p.user_id),
                           fallback_user=p.user_id)
        result = await run_in_threadpool(modelconfig.probe, cfg["base_url"], cfg["api_key"], cfg["model"])
        result["notice"] = t_notice("model_test_costs", lang)
        audit(request, "model_test", p=p, target=cfg.get("preset", ""),
              result="ok" if result.get("ok") else "failed",
              detail=f"{cfg['base_url']} / {cfg['model']}")
        return lang_response(request, result, p)

    @app.get("/api/model/available")
    async def model_available(request: Request):
        p = principal_of(request)
        lang = _lang(request, p)
        q = dict(request.query_params)
        cfg = _probe_input(settings, db, box, q, lang=lang, keep=repo.get_model_config(db, "user", p.user_id),
                           fallback_user=p.user_id, need_model=False)
        result = await run_in_threadpool(modelconfig.list_models, cfg["base_url"], cfg["api_key"])
        return lang_response(request, result, p)

    # =======================================================================
    # 管理员
    # =======================================================================
    @app.get("/api/admin/model")
    async def admin_model_get(request: Request):
        p = admin_of(request)
        pol_now = modelconfig.policy(db, settings)
        local = modelconfig._from_local(settings)
        return lang_response(request, {
            "system": _masked_config(repo.get_model_config(db, "system")),
            "presets": modelconfig.PRESETS,
            "local": {
                "available": bool(local),
                "base_url": local.base_url if local else "",
                "source": local.preset if local else "",
                "note": (local.note if local else "本机未发现可用的 CLI 网关配置（可设 PANOPTES_GATEWAY_BASE_URL / _API_KEY）"),
            },
            "allow_user_config": bool(pol_now.get("allow_user_config")),
            "allow_system_models": bool(pol_now.get("allow_system_models")),
            "insecure_default_admin": settings.insecure_default_admin(),
            "vault": vault.vault_status(settings, db, box),
        }, p)

    @app.post("/api/admin/vault/backup")
    async def admin_vault_backup(request: Request):
        """手动做一次"库 + 加密密钥"的一致性快照（两者必须成对，分开备份等于没备份）。"""
        p = admin_of(request)
        lang = _lang(request, p)
        body = await _json_body(request)
        try:
            info = vault.backup(settings, db, box, note=str(body.get("note") or "管理员手动备份"))
        except OSError as exc:
            raise ApiError("internal_error", 500, lang, request_id="backup")
        audit(request, "vault_backup", p=p, target=info["name"],
              detail=f"{info['files']} 指纹 {info['key_fingerprint']}")
        return lang_response(request, {"ok": True, "backup": info}, p)

    @app.put("/api/admin/model")
    async def admin_model_put(request: Request):
        p = admin_of(request)
        lang = _lang(request, p)
        body = await _json_body(request)
        row = _write_config(db, box, scope="system", owner_id="", body=body, lang=lang,
                            keep=repo.get_model_config(db, "system"), updated_by=p.user_id)
        repo.put_settings(db, {"allow_system_models": True})
        audit(request, "model_config_system", p=p, target=row["id"],
              detail=f"{row['preset']} {row['fast_model']}/{row['strong_model']}")
        return lang_response(request, {"ok": True, "config": _masked_config(row)}, p)

    @app.post("/api/admin/model/import-local")
    async def admin_model_import(request: Request):
        p = admin_of(request)
        lang = _lang(request, p)
        local = modelconfig._from_local(settings)
        if not local:
            raise ApiError("model_unreachable", 422, lang, detail="本机未发现可用的 CLI 网关配置")
        # 预设里的火山模型名与本机网关配套（deepseek-v4.1-flash 快 / glm-5.3-flash 强）
        preset = modelconfig.PRESET_BY_ID.get("huoshan", {})
        models = [m["id"] for m in preset.get("models", [])]
        row = repo.upsert_model_config(
            db, scope="system", owner_id="", preset="huoshan", label=preset.get("label_zh", "火山方舟"),
            kind="openai", base_url=local.base_url, api_key_enc=box.encrypt(local.api_key),
            api_key_hint=mask(local.api_key), models=models,
            fast_model="deepseek-v4.1-flash", strong_model="glm-5.3-flash",
            updated_by=p.user_id,
        )
        audit(request, "model_config_import_local", p=p, target=row["id"],
              detail=f"source={local.preset} base_url={local.base_url}")
        return lang_response(request, {
            "ok": True, "config": _masked_config(row), "note": t_notice("local_gateway_imported", lang),
        }, p)

    @app.post("/api/admin/model/test")
    async def admin_model_test(request: Request):
        p = admin_of(request)
        lang = _lang(request, p)
        body = await _json_body(request)
        cfg = _probe_input(settings, db, box, body, lang=lang, keep=repo.get_model_config(db, "system"))
        result = await run_in_threadpool(modelconfig.probe, cfg["base_url"], cfg["api_key"], cfg["model"])
        result["notice"] = t_notice("model_test_costs", lang)
        audit(request, "model_test_system", p=p, target=cfg.get("preset", ""),
              result="ok" if result.get("ok") else "failed", detail=cfg["base_url"])
        return lang_response(request, result, p)

    @app.get("/api/admin/users")
    async def admin_users(request: Request):
        p = admin_of(request)
        return lang_response(request, {"users": [_public_user(u) for u in repo.list_users(db)]}, p)

    @app.post("/api/admin/users")
    async def admin_create_user(request: Request):
        p = admin_of(request)
        lang = _lang(request, p)
        body = await _json_body(request)
        username = str(body.get("username", "")).strip()
        password = str(body.get("password", ""))
        problem = _username_problem(username) or security.password_problem(password)
        if problem:
            raise ApiError(problem, 400, lang)
        if repo.get_user_by_username(db, username):
            raise ApiError("username_taken", 409, lang)
        # 未指定租户 → 落到管理员自己的租户（可预期，且不会凭空造出租户）
        tenant_id = str(body.get("tenant_id") or p.tenant_id)
        tenant = repo.get_tenant(db, tenant_id)
        if not tenant:
            raise ApiError("tenant_missing", 404, lang)
        role = str(body.get("role") or "member")
        if role not in ("platform_admin", "tenant_admin", "member"):
            raise ApiError("validation_failed", 400, lang, detail="role 取值非法")
        user = repo.create_user(db, tenant_id=tenant_id, username=username, password=password,
                                display_name=str(body.get("display_name") or username),
                                role=role, lang=str(body.get("lang") or ""))
        audit(request, "admin_user_create", p=p, target=user["id"], detail=f"{username} role={role}")
        return lang_response(request, {"user": _public_user(user)}, p, status=201)

    @app.patch("/api/admin/users/{user_id}")
    async def admin_update_user(request: Request, user_id: str):
        p = admin_of(request)
        lang = _lang(request, p)
        target = repo.get_user(db, user_id)
        if not target:
            raise ApiError("not_found", 404, lang)
        body = await _json_body(request)
        patch: dict[str, Any] = {}
        for key in ("display_name", "role", "lang", "enabled", "password"):
            if key in body and body[key] is not None and body[key] != "":
                patch[key] = body[key]
        if "role" in patch and patch["role"] not in ("platform_admin", "tenant_admin", "member"):
            raise ApiError("validation_failed", 400, lang, detail="role 取值非法")
        demoting = patch.get("role") not in (None, "platform_admin") or patch.get("enabled") == 0
        if target["role"] == "platform_admin" and demoting and repo.count_active_platform_admins(db) <= 1:
            raise ApiError("last_admin_protected", 409, lang)
        updated = repo.update_user(db, user_id, patch) or target
        # 安全相关字段不进审计明细（口令永不落审计）
        audit(request, "admin_user_update", p=p, target=user_id,
              detail=",".join(k for k in patch if k != "password") or "无变更")
        return lang_response(request, {"user": _public_user(updated)}, p)

    @app.get("/api/admin/tenants")
    async def admin_tenants(request: Request):
        p = admin_of(request)
        return lang_response(request, {"tenants": [_public_tenant(t) for t in repo.list_tenants(db)]}, p)

    @app.patch("/api/admin/tenants/{tenant_id}")
    async def admin_update_tenant(request: Request, tenant_id: str):
        p = admin_of(request)
        lang = _lang(request, p)
        if not repo.get_tenant(db, tenant_id):
            raise ApiError("tenant_missing", 404, lang)
        body = await _json_body(request)
        patch: dict[str, Any] = {}
        for key in ("name", "default_lang", "call_quota", "enabled"):
            if key in body and body[key] is not None and body[key] != "":
                patch[key] = body[key]
        if "call_quota" in patch:
            try:
                quota = int(patch["call_quota"])
                if quota < 0:
                    raise ValueError
                patch["call_quota"] = quota
            except (TypeError, ValueError):
                raise ApiError("validation_failed", 400, lang, detail="call_quota 必须是非负整数（0 = 不限）")
        if "default_lang" in patch and patch["default_lang"] not in ("zh", "en"):
            raise ApiError("validation_failed", 400, lang, detail="default_lang 只支持 zh / en")
        repo.update_tenant(db, tenant_id, patch)
        audit(request, "admin_tenant_update", p=p, target=tenant_id, detail=",".join(patch) or "无变更")
        return lang_response(request, {"tenant": _public_tenant(repo.get_tenant(db, tenant_id) or {})}, p)

    @app.get("/api/admin/audit")
    async def admin_audit(request: Request):
        p = admin_of(request)
        limit = min(1000, max(1, int(request.query_params.get("limit") or 100)))
        action = request.query_params.get("action") or ""
        return lang_response(request, {
            "entries": repo.list_audit(db, None, limit=limit, action=action),
            "actions": repo.audit_actions(db),
            "note": "审计为追加式记录：平台不提供修改或删除入口（FR-011）。",
        }, p)

    @app.get("/api/admin/settings")
    async def admin_settings_get(request: Request):
        p = admin_of(request)
        return lang_response(request, {"settings": modelconfig.policy(db, settings)}, p)

    @app.patch("/api/admin/settings")
    async def admin_settings_patch(request: Request):
        p = admin_of(request)
        lang = _lang(request, p)
        body = await _json_body(request)
        allowed = {"allow_user_config", "allow_system_models", "allow_local_gateway",
                   "default_lang", "max_upload_mb", "task_concurrency"}
        patch = {k: v for k, v in (body or {}).items() if k in allowed}
        if not patch:
            raise ApiError("settings_invalid", 400, lang, detail="没有可识别的设置项")
        if "default_lang" in patch and patch["default_lang"] not in ("zh", "en"):
            raise ApiError("settings_invalid", 400, lang, detail="default_lang 只支持 zh / en")
        for numeric, low in (("max_upload_mb", 1), ("task_concurrency", 1)):
            if numeric in patch:
                try:
                    value = int(patch[numeric])
                    if value < low:
                        raise ValueError
                    patch[numeric] = value
                except (TypeError, ValueError):
                    raise ApiError("settings_invalid", 400, lang, detail=f"{numeric} 必须 ≥ {low} 的整数")
        repo.put_settings(db, patch)
        audit(request, "admin_settings_update", p=p, detail=json.dumps(patch, ensure_ascii=False))
        return lang_response(request, {"ok": True, "settings": modelconfig.policy(db, settings)}, p)

    # =======================================================================
    # 静态站点（前台）
    # =======================================================================
    web_dir = settings.repo_root / "web"
    docs_dir = settings.repo_root / "docs"
    if web_dir.is_dir():
        app.mount("/web", StaticFiles(directory=str(web_dir), html=True), name="web")
    if docs_dir.is_dir():
        app.mount("/docs", StaticFiles(directory=str(docs_dir)), name="docs")

    @app.get("/")
    async def root():
        return RedirectResponse("/web/index.html")

    @app.on_event("shutdown")
    async def _shutdown():
        app.state.runner.shutdown()

    return app


# ---------------------------------------------------------------------------
# 辅助函数（模块级，便于单测）
# ---------------------------------------------------------------------------
def _error_response(exc: ApiError, request_id: str, detail: str = "") -> JSONResponse:
    payload = {
        "error": {
            "code": exc.code,
            "message": t_error(exc.code, exc.lang, **exc.details),
            "request_id": request_id,
            "lang": exc.lang,
        }
    }
    if detail:
        payload["error"]["detail"] = redact(detail)[:400]
    return JSONResponse(payload, status_code=exc.status, headers={"X-Request-Id": request_id})


async def _json_body(request: Request) -> dict:
    try:
        raw = await request.body()
        if not raw:
            return {}
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def _username_problem(username: str) -> str:
    """账号规则：3–64 位，只允许字母/数字/`_ . - @`。

    允许 `@` 是刻意的：注册页用**工作邮箱**当账号，登录框写的是"账号 / 邮箱"，
    两处同一个标识，用户不必记两个名字。放宽到 `@` 后校验仍然拒绝空格、斜杠、
    引号等一切会污染用户名/审计日志的字符。
    """
    import re

    if not re.fullmatch(r"[A-Za-z0-9_.@\-]{3,64}", username or ""):
        return "validation_failed"
    return ""


def _set_session_cookie(resp: JSONResponse, settings: PlatformSettings, token: str) -> None:
    """会话 Cookie：HttpOnly（防 XSS 窃取）+ SameSite=Lax（跨站写操作不携带）。

    写操作另有一道 `X-Panoptes-Client: web` 头校验（见 `authenticate`），
    两道加起来才够用——单靠 SameSite 挡不住同站的表单型 CSRF，单靠头校验挡不住 XSS 读 Cookie。
    """
    resp.set_cookie(settings.cookie_name, token, httponly=True, samesite="lax",
                    path="/", max_age=int(settings.token_ttl_hours * 3600))


def _session_payload(settings: PlatformSettings, user: dict, tenant: dict) -> dict:
    token, expires = security.issue_token(
        user_id=user["id"], tenant_id=tenant["id"], role=user["role"],
        epoch=int(user.get("token_epoch", 0)), secret=settings.jwt_secret(),
        ttl_hours=settings.token_ttl_hours,
    )
    return {"token": token, "expires_at": expires,
            "user": _public_user(user), "tenant": _public_tenant(tenant)}


def _public_user(user: dict) -> dict:
    out = {k: user.get(k) for k in
           ("id", "tenant_id", "username", "display_name", "role", "lang", "enabled",
            "created_at", "last_login_at")}
    out["tenant_name"] = user.get("tenant_name", "")
    if "task_count" in user:
        out["task_count"] = user["task_count"]
    if user.get("model_source"):
        out["model_source"] = user["model_source"]
    return out


def _public_tenant(tenant: dict) -> dict:
    out = {k: tenant.get(k) for k in
           ("id", "name", "created_at", "default_lang", "call_quota", "calls_used", "enabled")}
    if "user_count" in tenant:
        out["user_count"] = tenant["user_count"]
    if "task_count" in tenant:
        out["task_count"] = tenant["task_count"]
    return out


def _public_key(row: dict) -> dict:
    return {k: row.get(k) for k in
            ("id", "label", "prefix", "created_at", "last_used_at", "revoked_at", "calls")}


def _public_video(video: dict) -> dict:
    return {
        "id": video.get("id"), "name": video.get("name"), "size_bytes": video.get("size_bytes"),
        "duration_s": video.get("duration_s"), "fps": video.get("fps"),
        "width": video.get("width"), "height": video.get("height"),
        "n_frames": video.get("n_frames"), "created_at": video.get("created_at"),
        "task_count": video.get("task_count", 0), "notes": video.get("notes", []),
        "deleted": bool(video.get("deleted_at")),
    }


def _masked_config(row: dict | None) -> dict | None:
    """模型配置的**掩码**视图（永不返回 api_key）。"""
    if not row:
        return None
    return {
        "preset": row.get("preset", ""), "label": row.get("label", ""), "kind": row.get("kind", ""),
        "base_url": row.get("base_url", ""), "api_key_hint": row.get("api_key_hint", ""),
        "models": list(row.get("models") or []), "fast_model": row.get("fast_model", ""),
        "strong_model": row.get("strong_model", ""), "vision": bool(row.get("vision", 1)),
        "updated_at": row.get("updated_at", ""), "enabled": bool(row.get("enabled", 1)),
    }


def _user_vault(settings: PlatformSettings, db: Database, box: SecretBox, user_id: str,
                row: dict | None) -> dict:
    """"我的密钥是怎么存的"——接口只给**事实**，页面照着说清楚（不解释成营销话术）。"""
    readable, readable_reason = True, ""
    if row and row.get("api_key_enc"):
        # 先看密钥文件在不在，再试解密：这样能区分"从未有过密钥文件"与"密钥文件被换过"——
        # 两种原因给用户的下一步不同（前者要重填，后者要重填 + 找回备份）。
        existed = settings.secret_key_path.exists()
        try:
            box.decrypt(row["api_key_enc"])
        except SecretBoxError:
            readable = False
            # 注：`SecretBox` 在密钥文件缺失时会**顺手生成**一个，所以"缺失"只在第一次读得到；
            # 之后同一条配置会报 key_file_changed——这不影响结论（都要重填），只是原因更保守。
            readable_reason = "key_file_missing" if not existed else "key_file_changed"
    owner = repo.get_user(db, user_id) or {}
    actor_id = (row or {}).get("updated_by", "")
    if actor_id == "cli":
        saved_by = "命令行"          # CLI 写入，没有对应账号
    elif actor_id:
        actor = repo.get_user(db, actor_id)
        saved_by = actor.get("username", "") if actor else actor_id
    else:
        saved_by = owner.get("username", "") if row else ""
    return {
        "encrypted": True,
        "scheme": "Fernet(AES-128-CBC+HMAC)",
        "scope": "per-user",
        "key_file": _rel_key_file(settings),
        "key_fingerprint": vault.fingerprint(settings.secret_key_path),
        "saved_at": (row or {}).get("updated_at", ""),
        "saved_by": saved_by,                     # 最后保存者（管理员代改时就是管理员）
        "owner": owner.get("username", ""),       # 这份配置属于谁
        "readable": readable,
        "readable_reason": readable_reason,
        "restore_supported": True,
        "history": repo.list_config_history(db, "user", user_id, limit=10),
    }


def _rel_key_file(settings: PlatformSettings) -> str:
    try:
        return str(settings.secret_key_path.relative_to(settings.var_dir.parent))
    except ValueError:
        return str(settings.secret_key_path)


def _write_config(db: Database, box: SecretBox, *, scope: str, owner_id: str, body: dict,
                  lang: str, keep: dict | None, updated_by: str = "") -> dict:
    """写入模型配置。`api_key` 省略 = 沿用已存值（界面留空即沿用，避免回显密钥）。"""
    preset_id = str(body.get("preset") or "custom")
    preset = modelconfig.PRESET_BY_ID.get(preset_id, {})
    base_url = str(body.get("base_url") or preset.get("base_url") or "").strip()
    kind = str(body.get("kind") or preset.get("kind") or "openai")
    models = body.get("models")
    if models is None:
        models = [m["id"] for m in preset.get("models", [])]
    if isinstance(models, str):
        models = [m.strip() for m in models.replace("\n", ",").split(",") if m.strip()]
    models = [str(m)[:120] for m in (models or [])][:200]
    fast = str(body.get("fast_model") or "").strip()
    strong = str(body.get("strong_model") or "").strip()

    api_key = str(body.get("api_key") or "").strip()
    if api_key:
        api_key_enc, hint = box.encrypt(api_key), mask(api_key)
    elif keep and keep.get("api_key_enc"):
        api_key_enc, hint = keep["api_key_enc"], keep.get("api_key_hint", "")
    else:
        api_key_enc, hint = "", ""

    detail = []
    if not base_url:
        detail.append("base_url 必填（自定义服务商需填到 /v1 为止）")
    if not api_key_enc:
        detail.append("首次配置必须提供 API Key")
    if not fast:
        detail.append("必须指定快通道模型（P1/P2 用它）")
    if not strong:
        detail.append("必须指定强通道模型（P3 连续校验用它）")
    if detail:
        raise ApiError("model_config_invalid", 400, lang, detail="；".join(detail))
    for name in (fast, strong):
        if models and name not in models:
            models = models + [name]      # 手填的模型名自动并入清单，避免"选了但不在列表里"的悖论

    return repo.upsert_model_config(
        db, scope=scope, owner_id=owner_id, preset=preset_id,
        label=str(body.get("label") or preset.get("label_zh") or preset_id),
        kind=kind, base_url=base_url, api_key_enc=api_key_enc, api_key_hint=hint,
        models=models, fast_model=fast, strong_model=strong,
        vision=bool(body.get("vision", True)), updated_by=updated_by,
    )


def _probe_input(settings: PlatformSettings, db: Database, box: SecretBox, body: dict, *,
                 lang: str, keep: dict | None, fallback_user: str = "", need_model: bool = True) -> dict:
    """拼出"要测的那一组参数"：请求里给了就用请求的，没给就回落到已存配置。"""
    preset_id = str(body.get("preset") or (keep or {}).get("preset") or "custom")
    preset = modelconfig.PRESET_BY_ID.get(preset_id, {})
    base_url = str(body.get("base_url") or (keep or {}).get("base_url") or preset.get("base_url") or "").strip()
    api_key = str(body.get("api_key") or "").strip()
    if not api_key and keep and keep.get("api_key_enc"):
        try:
            api_key = box.decrypt(keep["api_key_enc"])
        except SecretBoxError as exc:
            raise ApiError("secret_box_error", 500, lang, detail=str(exc))
    if not api_key and fallback_user:
        resolved = modelconfig.resolve(db, settings, box, user_id=fallback_user,
                                       fast_default="", strong_default="")
        base_url = base_url or resolved.base_url
        api_key = api_key or resolved.api_key
    model = str(body.get("model") or (keep or {}).get("fast_model") or "").strip()
    if need_model and not model:
        raise ApiError("model_config_invalid", 400, lang, detail="请指定要测的模型名")
    return {"preset": preset_id, "base_url": base_url, "api_key": api_key, "model": model}


def _run_dir(settings: PlatformSettings, task: dict) -> Path | None:
    if task.get("run_dir"):
        p = settings.repo_root / task["run_dir"]
        if p.is_dir():
            return p
    root = settings.runs_dir / task["id"]
    found, _pkg = artifacts.find_package(root)
    return found


def _task_payload(db: Database, settings: PlatformSettings, task: dict, *, principal: Principal,
                  lang: str, light: bool = False) -> dict:
    """任务摘要 / 详情（形状与零依赖预览数据面一致；平台另给 `platform` 块）。"""
    enriched = dict(task)
    enriched["owner"] = principal.user.get("username", "")
    enriched["tenant"] = principal.tenant.get("name", "")
    progress = artifacts.progress_of(task, settings.progress_dir)
    queue_position = repo.queued_before(db, principal.tenant_id, task["id"]) if task["status"] == "queued" else 0
    run_dir = _run_dir(settings, task)
    pkg = artifacts._read_json(run_dir / "player_package.json") if run_dir else None
    platform = artifacts.platform_block(enriched, progress=progress, queue_position=queue_position,
                                        text_lang=(pkg or {}).get("lang", ""))
    if not pkg:
        # 还没有产物：**不编造**任何结论口径的数字，只如实给生命周期
        summary = {
            "id": task["id"], "source": "platform", "video": {"name": "", "uri": "", "duration_s": None},
            "scenario_pack": "", "generated_at": task["created_at"], "status": task["status"],
            "status_note": task["error"] or _default_note(task, lang),
            "layers": {}, "stages": artifacts.progress_to_stages(platform["progress"]["stages"]),
            "events": None,
            "cost": {"calls": task.get("calls", 0), "input_tokens": task.get("input_tokens", 0),
                     "calls_budget": 0, "token_budget": 0, "cached_windows": 0, "degradations": 0},
            "windows": 0, "spikes": 0, "stub_generated": False,
            "has": {"package": False, "run_log": False, "events": False, "report": False,
                    "video": True, "annotated": False, "contact_sheet": False, "frames": False},
        }
        video_row = db.one("SELECT name, duration_s, fps, width, height, n_frames FROM videos WHERE id = ?",
                           (task["video_id"],))
        if video_row:
            summary["video"] = {"name": video_row["name"], "uri": "", "duration_s": video_row["duration_s"],
                                "fps": video_row["fps"], "width": video_row["width"],
                                "height": video_row["height"], "n_frames": video_row["n_frames"]}
        detail = None if light else {
            "id": task["id"], "summary": summary, "pkg": None, "run_log": None,
            "events_payload": None, "report": {"md": None}, "video_url": f"/api/media/{task['id']}",
            "generated_at": now_iso(),
            "notes": ["该任务还没有产物（排队中或运行中）；下面显示的是进度与生命周期事实。"],
        }
        return {"summary": summary, "detail": detail, "platform": platform}

    run_log = artifacts._read_json(run_dir / "run_log.json")
    summary = artifacts.summary_from_package(run_dir, pkg, run_log, lang=lang)
    summary["id"] = task["id"]
    # **有产物时以 derive_stages 为准**（它带实测耗时、层映射与并行标记）；
    # 进度文件只是运行期的旁证，绝不能覆盖它——否则阶段条会丢掉耗时，
    # 且把 `"done"` 这样的字符串当对象读（实测踩到：界面静默显示成"待执行"）。
    artifacts.fill_has(summary, run_dir)
    summary["has"]["video"] = True
    if task["status"] == "failed" and not summary["has"]["package"]:
        summary["status"] = "failed"
    if task["status"] in ("queued", "running"):
        summary["status_note"] = _default_note(task, lang)

    if light:
        return {"summary": summary, "detail": None, "platform": platform}

    report_md = None
    rp = run_dir / "report.md"
    if rp.exists():
        report_md = rp.read_text(encoding="utf-8", errors="replace")
    notes: list[str] = []
    if not report_md:
        notes.append("本产物没有报告文件（扫描分析只产出观影包）；报告页会说明这一点。")
    detail = {
        "id": task["id"], "summary": summary, "pkg": pkg, "run_log": run_log,
        "events_payload": artifacts._read_json(run_dir / "events.json"),
        "report": {"md": report_md}, "video_url": f"/api/media/{task['id']}",
        "generated_at": now_iso(), "notes": notes,
    }
    return {"summary": summary, "detail": detail, "platform": platform}


def _default_note(task: dict, lang: str) -> str:
    """生命周期说明（平台自有文案 → 必须双语，FR-034）。`failed` 优先回引擎/平台给的具体原因。"""
    zh = lang != "en"
    status = task.get("status")
    if status == "queued":
        return ("排队中：等待执行位（扫描分析通常几秒到几十秒，全流程分析按分钟计）。" if zh else
                "Queued: waiting for a worker slot (a scan takes seconds, a full analysis takes minutes).")
    if status == "running":
        return ("运行中：正在执行引擎阶段，进度见阶段条。" if zh else
                "Running: the engine is working through its stages; see the stage bar for progress.")
    if status == "canceled":
        return ("已取消：引擎在阶段边界终止，已产生的部分产物保留在任务目录中。" if zh else
                "Canceled: the engine stopped at a stage boundary; partial artifacts remain in the task directory.")
    if status == "failed":
        return task.get("error") or ("任务失败。" if zh else "The task failed.")
    return ""


def _packs_payload(settings: PlatformSettings) -> dict:
    """场景包一览（真值来自引擎的 pack 定义，不在前端复制）——与预览数据面同形状。"""
    try:
        import sys

        src = str(settings.repo_root / "src")
        if src not in sys.path:
            sys.path.insert(0, src)
        from panoptes.scenario import loader

        out = []
        for name in loader.available():
            p = loader.load(name)
            out.append({
                "id": p.id, "version": p.version, "name_zh": p.name_zh, "name_en": p.name_en,
                "description_zh": p.description_zh, "description_en": p.description_en,
                "domain_terms_zh": list(p.domain_terms_zh or []),
                "domain_terms_en": list(p.domain_terms_en or []),
                "anchor_terms": {k: list(v) for k, v in (p.anchor_terms or {}).items()},
                "thresholds": p.thresholds, "prompts": p.prompts, "gt_ref": p.gt_ref,
                "event_types": [
                    {"id": e.id, "name_zh": e.name_zh, "name_en": e.name_en,
                     "guidance_zh": e.guidance_zh, "guidance_en": e.guidance_en,
                     "severity": e.severity, "core_type": e.resolved_core_type, "label": e.label}
                    for e in p.event_types
                ],
                "free_signals": [{"id": s.id, "kind": s.kind, "params": s.params} for s in p.free_signals],
                "measure_criteria": {"gap_zero_tol": p.measure_criteria.gap_zero_tol,
                                     "shrink_ratio": p.measure_criteria.shrink_ratio},
            })
        return {"packs": out, "notes": ["场景包定义来自引擎（panoptes.scenario.loader）；界面只读，不改引擎常量。"]}
    except Exception as exc:
        return {"packs": [], "notes": [f"引擎不可用，读不到场景包：{type(exc).__name__}: {exc}"]}


def messages_coverage() -> dict:
    """供测试与健康检查用的双语完备度。"""
    return messages_audit()

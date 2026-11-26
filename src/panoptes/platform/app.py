"""FastAPI 网关（003）。

分层：本模块只做 HTTP 语义（认证、租户作用域、语言协商、错误形状），
业务分别落在 `repo`（数据）、`modelconfig`（模型）、`tasks`（执行）、`artifacts`（产物解读）。

三条贯穿全文件的纪律：
1. **跨租户一律 404**：越权与不存在必须不可区分（FR-005）；为此所有资源查询都把 tenant_id 写进 SQL。
2. **语言协商在每个响应上生效**：`?lang=` > `Accept-Language` > 用户 > 租户 > 平台默认（FR-032/035）。
3. **错误结构统一**：`{"error":{code,message,request_id,lang}}`（FR-042），消息双语齐备（FR-034）。
"""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import shutil
import tempfile
import time
import zipfile
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import BackgroundTasks, FastAPI, File, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from pydantic import ValidationError
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.staticfiles import StaticFiles

from ..agent import agent_runtime
from ..i18n.langdetect import report_language
from ..llm.credentials import redact
from ..retrieval import service as retrieval_service
from ..retrieval.errors import RetrievalError
from ..retrieval.models import SearchRequest
from . import (artifacts, conversations, health as health_mod,
               idempotency, modelconfig, repo, security, vault)
from .agent_api import mount_agent_api
from .catalog_api import mount_catalog_api
from .film_api import mount_film_api
from .evaluation_api import mount_evaluation_api
from .investigations_api import mount_investigations_api
from .playbooks_api import mount_playbooks_api
from .config import DEFAULT_FAST_MODEL, DEFAULT_STRONG_MODEL, PlatformSettings, get_settings
from .db import Database, now_iso
from .events import RunEventBus
from .media import range_response, spawn_video_recount, storage_range_response
from .messages import audit as messages_audit
from .messages import negotiate_lang, t_error, t_notice
from .secrets import SecretBox, SecretBoxError, mask
from .storage import StorageError, image_key, make_storage, safe_name, video_key
from . import superpod as superpod_index
from .tasks import (TaskRunner, clear_runner, recover_on_start,
                    register_runner)

VERSION = "1.0.0"

#: 016 平台图像入口允许的栅格格式。只接受 Pillow 能解码、且 `geo/raster.py`
#: 能读出尺寸的格式；COG/多波段不做重投影，只按原图切片。
IMAGE_CONTENT_TYPES = {
    ".tif": "image/tiff", ".tiff": "image/tiff",
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".webp": "image/webp", ".bmp": "image/bmp",
}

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
    """令牌桶：`per_minute` 决定持续速率，`burst` 决定瞬时容量。

    `spec` 的默认值是 60/min + burst 10（按 API Key 与租户两个桶同时检查）。
    Web 会话沿用更宽松的 300/min——界面轮询进度是正常行为，不该被集成方的限流误伤。

    配置 `PANOPTES_REDIS_URL` 时用 Redis 原子执行令牌桶，多 API 副本共享同一配额；
    未配置或 Redis 暂不可用时退回进程内字典（单副本可用，多副本会漂移，状态如实暴露）。
    """

    _LUA = """
local data = redis.call('HMGET', KEYS[1], 'tokens', 'ts')
local tokens = tonumber(data[1])
local ts = tonumber(data[2])
local now = tonumber(ARGV[1])
local rate = tonumber(ARGV[2])
local cap = tonumber(ARGV[3])
if not tokens then tokens = cap; ts = now end
tokens = math.min(cap, tokens + (now - ts) * rate / 60.0)
if tokens < 1.0 then
  local need = (1.0 - tokens) * 60.0 / rate
  redis.call('HMSET', KEYS[1], 'tokens', tokens, 'ts', now)
  redis.call('EXPIRE', KEYS[1], 120)
  return {0, math.ceil(need) + 1}
end
tokens = tokens - 1.0
redis.call('HMSET', KEYS[1], 'tokens', tokens, 'ts', now)
redis.call('EXPIRE', KEYS[1], 120)
return {1, 0}
"""

    def __init__(self, per_minute: int = 300, burst: int = 30, redis_url: str = ""):
        self.per_minute = max(1, int(per_minute))
        self.burst = max(1, int(burst))
        self._state: dict[str, tuple[float, float]] = defaultdict(lambda: (float(self.burst), time.time()))
        self._redis = None
        self.backend = "memory"
        if redis_url:
            try:
                import redis  # 延迟导入：未装 redis extra / 单机开发不应因此启动失败

                client = redis.Redis.from_url(
                    redis_url, decode_responses=True, socket_timeout=1.0,
                    socket_connect_timeout=1.0, health_check_interval=30)
                client.ping()
                self._redis = client
                self._script = client.register_script(self._LUA)
                self.backend = "redis"
            except Exception:
                self._redis = None
                self.backend = "memory-fallback"

    def check(self, bucket: str, *, per_minute: int | None = None,
              burst: int | None = None) -> tuple[bool, int]:
        limit = max(1, int(per_minute or self.per_minute))
        capacity = float(max(1, int(burst or self.burst)))
        if self._redis is not None:
            try:
                allowed, retry = self._script(keys=[f"panoptes:rl:{bucket}"],
                                              args=[time.time(), limit, capacity])
                return bool(int(allowed)), int(retry)
            except Exception:
                # Redis 抖动时保底可用；调用方仍受内存桶约束，不会完全裸奔。
                pass
        tokens, last = self._state[bucket]
        now = time.time()
        tokens = min(capacity, tokens + (now - last) * (limit / 60.0))
        if tokens < 1.0:
            need = (1.0 - tokens) * 60.0 / limit
            self._state[bucket] = (tokens, now)
            return False, max(1, int(need) + 1)
        self._state[bucket] = (tokens - 1.0, now)
        return True, 0


class SafeStaticFiles(StaticFiles):
    """只服务前端静态资源；不把源码/README/工具脚本当静态文件发出去。

    `/web` 的目录里同时放着 `server.py`、`README.md` 和 `tools/`。直接挂
    `StaticFiles` 等于把预览数据面的源码也公开；这里按扩展名白名单收口。
    """

    ALLOWED_SUFFIXES = {
        ".html", ".css", ".js", ".map", ".json", ".png", ".jpg", ".jpeg", ".webp",
        ".gif", ".svg", ".ico", ".mp4", ".webm", ".glb", ".gltf", ".bin",
        ".mp3", ".wav", ".woff", ".woff2", ".ttf", ".txt",
    }
    DENIED_PARTS = {"tools", "__pycache__", "server.py", "README.md",
                    "package.json", "package-lock.json", "eslint.config.mjs",
                    ".prettierrc.json"}

    async def get_response(self, path: str, scope):
        parts = {p for p in Path(path).parts if p not in (".",)}
        suffix = Path(path).suffix.lower()
        if not suffix:
            # `/web/` 这类目录请求：显式走 index.html，才能注入 CSP nonce。
            candidate = Path(self.directory) / path / "index.html"
            if candidate.is_file():
                path = str(Path(path) / "index.html")
                suffix = ".html"
        if suffix not in self.ALLOWED_SUFFIXES or parts & self.DENIED_PARTS:
            raise StarletteHTTPException(status_code=404)
        if suffix == ".html":
            # 页面用内联 module 脚本做引导；给每个响应用一次性 nonce，避免为了
            # CSP 引入 'unsafe-inline'（那会让 CSP 对 XSS 基本失效）。
            full = Path(self.directory) / path
            nonce = str((scope.get("state") or {}).get("csp_nonce") or "")
            html = full.read_text(encoding="utf-8")
            if nonce:
                html = html.replace("<script", f'<script nonce="{nonce}"')
            return HTMLResponse(html, headers={"Cache-Control": "no-store"})
        resp = await super().get_response(path, scope)
        if suffix in {".js", ".css"}:
            resp.headers.setdefault("Cache-Control", "no-cache")
        return resp


# ---------------------------------------------------------------------------
# 应用工厂
# ---------------------------------------------------------------------------
def create_app(settings: PlatformSettings | None = None) -> FastAPI:
    settings = settings or get_settings()
    settings.ensure_dirs()
    if settings.environment in ("production", "prod"):
        # 生产 fail-fast：默认引导口令 / 关闭 Cookie Secure / 允许模型端点打内网，
        # 这三件事任何一件都会把"云部署"变成可公开利用的事故，必须在启动时拒绝。
        problems = []
        if settings.insecure_default_admin():
            problems.append("PANOPTES_ADMIN_PASSWORD is using the built-in default")
        if settings.cookie_secure == "never":
            problems.append("PANOPTES_COOKIE_SECURE=never")
        if settings.allow_insecure_model_urls:
            problems.append("PANOPTES_ALLOW_INSECURE_MODEL_URLS=1")
        if settings.allow_local_model_urls:
            problems.append("PANOPTES_ALLOW_LOCAL_MODEL_URLS=1")
        # 056 R8：生产多副本禁止三钥自动生成——副本间无法互相发现，必须 env/KEY_FILE/预存注入。
        if settings.replicas > 1:
            from .config import key_source
            from .secrets import secret_key_source
            missing = [
                name for name, src in (
                    ("jwt", key_source(settings.jwt_key_path, "PANOPTES_JWT_KEY", "PANOPTES_JWT_KEY_FILE")),
                    ("media", key_source(settings.media_key_path, "PANOPTES_MEDIA_KEY", "PANOPTES_MEDIA_KEY_FILE")),
                    ("secret", secret_key_source(settings.secret_key_path)),
                ) if src is None
            ]
            if missing:
                problems.append(
                    "PANOPTES_REPLICAS>1 requires injected/pre-existing keys (auto-generation forbidden): "
                    + ",".join(missing))
        if problems:
            raise RuntimeError("refusing to start in production with unsafe settings: "
                               + "; ".join(problems))
    db = Database(settings.db_target)
    box = SecretBox(settings.secret_key_path)
    try:
        from ..retrieval import repo as retrieval_repo

        retrieval_repo.reset_stale_running_outbox(db)
    except Exception:  # noqa: BLE001 - 索引恢复失败不得阻止平台启动
        pass

    # 首次启动：建立平台管理员（已存在则不动，绝不重置口令）
    boot = repo.bootstrap_admin(db, username=settings.bootstrap_admin,
                                password=settings.bootstrap_password,
                                tenant_name=settings.bootstrap_tenant)
    interrupted = recover_on_start(db, settings=settings) if (
        boot and settings.embedded_worker and settings.resume_leader) else 0

    pol = modelconfig.policy(db, settings)
    runner = TaskRunner(db, settings, box, workers=int(pol.get("task_concurrency", 1)))
    storage = make_storage(settings)

    app = FastAPI(
        title="Video Arts · 平台 API",
        version=VERSION,
        description="视频异常事件分析平台：多租户、任务队列、受权媒体、模型配置（003）",
        docs_url="/api/docs", openapi_url="/api/openapi.json",
    )
    app.state.settings = settings
    app.state.db = db
    app.state.box = box
    app.state.runner = runner
    register_runner(runner)
    app.state.agent_runtime = agent_runtime.PanoptesAgentRuntime(settings)
    app.state.run_events = RunEventBus()
    app.state.storage = storage
    app.state.worker_id = runner.worker_id
    app.state.limiter = RateLimiter(redis_url=settings.redis_url)
    app.state.bootstrap = boot
    app.state.interrupted = interrupted
    # 开发模式（embedded worker）由 API 进程自己写心跳；compose 由独立 worker 写。
    # 独立 worker 模式下 API **不得**代写心跳，否则 ready 会在没有执行器时假装就绪。
    if settings.embedded_worker:
        health_mod.heartbeat(db, app.state.worker_id,
                             meta={"embedded": True, "version": VERSION})

    def _openapi():
        if app.openapi_schema:
            return app.openapi_schema
        from fastapi.openapi.utils import get_openapi

        schema = get_openapi(title=app.title, version=app.version,
                             description=app.description, routes=app.routes)
        # 路径本身带 `/api`（web 既有真值）；servers 同时暴露 `/api` 与 `/api/v1`，
        # 让集成方在文档里能看到稳定别名。相对基址 `/` 保证 Swagger "Try it out" 不重复前缀。
        schema["servers"] = [
            {"url": "/", "description": "relative base (paths already include /api)"},
            {"url": "/api", "description": "web alias"},
            {"url": "/api/v1", "description": "stable public v1 alias"},
        ]
        schema["x-panoptes-api-aliases"] = ["/api", "/api/v1"]
        schema["x-panoptes-api-version"] = 1
        app.openapi_schema = schema
        return schema

    app.openapi = _openapi

    # ---- 请求标识 + /api/v1 别名 + 统一错误形状 --------------------------
    @app.middleware("http")
    async def _request_id(request: Request, call_next):
        rid = request.headers.get("X-Request-Id") or f"req_{os.urandom(6).hex()}"
        request.state.request_id = rid
        request.state.csp_nonce = secrets.token_urlsafe(18)
        original_path = request.scope.get("path", "")
        is_v1 = original_path == "/api/v1" or original_path.startswith("/api/v1/")
        if is_v1:
            # 同一处理器服务两个路径：`/api/v1/tasks` 内部按 `/api/tasks` 路由。
            request.scope["path"] = "/api" + original_path[len("/api/v1"):]
            request.scope["raw_path"] = request.scope["path"].encode("utf-8")
        try:
            resp = await call_next(request)
        except ApiError as exc:                       # 中间件里也不放过
            return _error_response(exc, rid)
        except Exception as exc:                      # pragma: no cover - 兜底
            return _error_response(
                ApiError("internal_error", 500, "zh", request_id=rid), rid,
                detail=redact(f"{type(exc).__name__}: {exc}")[:200],
            )
        resp.headers["X-Request-Id"] = rid
        if original_path.startswith("/api") or original_path == "/api/v1":
            resp.headers["X-Panoptes-Api-Version"] = "1"
        # 应用层安全头：Caddy 之外直连 8080 时也要有第二道防线。
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "no-referrer")
        resp.headers.setdefault("Permissions-Policy",
                                "camera=(), microphone=(), geolocation=()")
        if _request_is_https(request, settings):
            resp.headers.setdefault("Strict-Transport-Security",
                                    "max-age=31536000; includeSubDomains")
        # Swagger UI 依赖 CDN 与内联脚本，给文档单独放行；业务页面走严格 CSP。
        if not original_path.startswith("/api/docs"):
            nonce = getattr(request.state, "csp_nonce", "")
            # 056 M9：loopback 桥仅 paris 演示页需要；业务页 CSP 不再永久放行 loopback。
            connect_extra = (" http://127.0.0.1:8901 http://localhost:8901"
                             if "/paris/" in original_path else "")
            resp.headers.setdefault(
                "Content-Security-Policy",
                "default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; "
                "style-src 'self' 'unsafe-inline'; "
                f"script-src 'self' 'nonce-{nonce}'; connect-src 'self' blob:{connect_extra}; "
                "font-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; "
                "form-action 'self'; object-src 'none'")
        return resp

    @app.exception_handler(ApiError)
    async def _api_error_handler(request: Request, exc: ApiError):
        return _error_response(exc, getattr(request.state, "request_id", ""))

    from starlette.exceptions import HTTPException as StarletteHTTPException

    @app.exception_handler(StarletteHTTPException)
    async def _http_error_handler(request: Request, exc: StarletteHTTPException):
        """未匹配路由/方法不允许也回统一错误形状（FR-042），不泄露框架默认页。"""
        code = "not_found" if exc.status_code == 404 else "validation_failed"
        detail = "" if exc.status_code == 404 else str(exc.detail or "")
        return _error_response(
            ApiError(code, exc.status_code, _lang(request)),
            getattr(request.state, "request_id", ""), detail=detail,
        )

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
                repo.audit(db, action="api_key_auth",
                           target=security.hash_api_key(token)[:12], result="rejected",
                           detail="Key 不存在或已吊销（只记哈希指纹，不记 Key 文本）",
                           request_id=getattr(request.state, "request_id", ""),
                           ip=_client_ip(request, settings))
                raise ApiError("unauthenticated", 401, _lang(request))
            user = repo.get_user(db, row["user_id"])
            tenant = repo.get_tenant(db, row["tenant_id"])
            if not user or not tenant or not user.get("enabled") or not tenant.get("enabled"):
                repo.audit(db, action="api_key_auth",
                           target=security.hash_api_key(token)[:12], result="rejected",
                           detail="Key 归属的用户或租户不可用（只记哈希指纹）",
                           request_id=getattr(request.state, "request_id", ""),
                           ip=_client_ip(request, settings))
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
        limiter = app.state.limiter
        if p.via == "api_key" and p.api_key:
            # 每次 Key 调用都留痕：时间、Key id/前缀、租户、端点、结果、请求标识。
            repo.audit(db, action="api_key_use", tenant_id=p.tenant_id, user_id=p.user_id,
                       actor=p.user.get("username", ""), target=p.api_key["id"],
                       result="ok", detail=f"{request.method} {request.url.path}",
                       request_id=getattr(request.state, "request_id", ""),
                       ip=_client_ip(request, settings))
            # 双桶：Key 桶用于单个集成的公平性，租户桶防止一把 Key 拖垮整个租户。
            key_limit = int(p.api_key.get("rate_limit_per_min") or settings.rate_limit_per_min)
            for bucket, limit in ((f"key:{p.api_key['id']}", key_limit),
                                  (f"tenant:{p.tenant_id}", settings.rate_limit_per_min)):
                allowed, retry = limiter.check(bucket, per_minute=limit,
                                               burst=settings.rate_limit_burst)
                if not allowed:
                    repo.audit(db, action="rate_limit", tenant_id=p.tenant_id,
                               user_id=p.user_id, actor=p.user.get("username", ""),
                               target=p.api_key["id"], result="rejected",
                               detail=f"bucket={bucket.split(':')[0]} limit={limit}/min",
                               request_id=getattr(request.state, "request_id", ""))
                    raise ApiError("rate_limited", 429, _lang(request, p), retry_after=retry)
        else:
            # 媒体/产物/运行只读端点豁免会话限流：报告页与推理工作台一次要拉取多项
            # 证据帧/截图/计划/Trace/事件，300/min 且 burst=60 的会话桶容易打出 429。
            # 这些端点已过鉴权、只读本租户本用户对象，不扩大可枚举面；写路径与 API Key 桶不受影响。
            path = request.url.path
            read_exempt = request.method == "GET" and (
                path.startswith("/api/media/")
                or "/artifact" in path
                or "/observations/" in path
                or "/frames/" in path
                or path.startswith("/api/agent/runs/")
                or path.endswith("/stream")
                or path.endswith("/segments")
                or path.endswith("/memory")
            )
            if not read_exempt:
                allowed, retry = limiter.check(f"p:{p.tenant_id}:{p.user_id}",
                                               per_minute=300, burst=60)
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
            ip=_client_ip(request, settings),
        )

    # ---- 语言与视图辅助 ---------------------------------------------------
    def lang_response(request: Request, payload: dict, principal: Principal | None = None,
                      status: int = 200, headers: dict | None = None) -> JSONResponse:
        """所有响应回带实际所用语言（FR-035 的"明示"）。"""
        payload = dict(payload)
        payload["lang"] = _lang(request, principal)
        return JSONResponse(payload, status_code=status, headers=headers or {})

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
        # 056 M7：限流后端如实暴露——多副本退化进程内会漂移，必须可观测并告警。
        if settings.replicas > 1 and app.state.limiter.backend != "redis":
            notes.append(
                "多副本但限流退化为进程内（Redis 不可用）：跨副本限流会漂移，请配置 PANOPTES_REDIS_URL。"
                if _lang(request) == "zh" else
                "Multi-replica but rate limiting fell back to in-process (Redis unavailable): "
                "cross-replica limits will drift; set PANOPTES_REDIS_URL.")
        return {
            "ok": True, "platform": True, "version": VERSION,
            "origin": f"{request.url.scheme}://{request.headers.get('host', request.url.netloc)}",
            "capabilities": [
                "auth", "tenants", "videos", "tasks", "media", "model_config",
                "model_profiles", "guest_tokens", "token_ledger",
                "api_keys", "admin", "i18n", "retrieval", "email:false",
            ],
            "email": False,
            "rate_limit_backend": app.state.limiter.backend,
            "notes": notes + [
                "邮件通知、邮箱验证与密码找回尚未接入；注册只要求用户名与密码。",
                "Guest tokens / email verification / password recovery are not integrated; registration needs only a username and password.",
            ],
            "lang": _lang(request),
        }

    @app.get("/api/health/live")
    async def health_live():
        return JSONResponse(health_mod.live_payload(VERSION),
                            headers={"X-Panoptes-Api-Version": "1"})

    @app.get("/api/health/ready")
    async def health_ready():
        code, payload = health_mod.ready_payload(
            db, storage, embedded_worker=settings.embedded_worker, version=VERSION)
        return JSONResponse(payload, status_code=code,
                            headers={"X-Panoptes-Api-Version": "1"})

    @app.get("/api/agent/status")
    async def agent_status(request: Request):
        """对话运行时自检：是否真的是 openjiuwen ReAct，以及工具清单/最近失败原因。

        不返回模型端点、密钥或任何用户数据；登录用户可读，便于排障时确认"有没有在跑 agent"。
        """
        p = principal_of(request)
        lang = _lang(request, p)
        status = app.state.agent_runtime.status(
            probe=True, db=app.state.db, tenant_id=p.tenant_id, user_id=p.user_id)
        from ..agent import skills as skills_mod

        skill_catalog = skills_mod.catalog(lang=lang)
        status = {**status, "skills": skill_catalog["skills"],
                  "skills_errors": skill_catalog["errors"]}
        notes = [
            "对话自由提问优先走 openjiuwen ReActAgent；Opsis 目前只把 P2 三选一裁决接入 "
            "harness，P0–P6 其余阶段仍是确定性规则。",
            "运行记录在 agent_runs / agent_steps / agent_decisions；SDK 不可用或运行失败时"
            "回退确定性路径，并在回复元信息里标注原因。",
        ] if lang != "en" else [
            "Free-form chat runs through the openjiuwen ReActAgent. Opsis currently routes only "
            "P2 triage through the harness; the rest of P0–P6 remains deterministic.",
            "Runs are recorded in agent_runs / agent_steps / agent_decisions. If the SDK is "
            "unavailable or a run fails, the reply falls back and states the reason.",
        ]
        return lang_response(request, {"agent": status, "notes": notes}, p)

    @app.post("/api/auth/register")
    async def register(request: Request):
        body = await _json_body(request)
        lang = _lang(request)
        ip = _client_ip(request, settings)
        username = str(body.get("username", "")).strip()
        password = str(body.get("password", ""))

        # 056 US4：注册限流（IP 令牌桶）+ 窗口锁定（DB 审计计数，跨进程有效），克隆登录范式。
        allowed, retry = app.state.limiter.check(
            f"register:ip:{ip}", per_minute=settings.register_rate_per_min,
            burst=settings.register_rate_burst)
        if not allowed:
            audit(request, "register", actor=username, target=username,
                  result="rejected", detail="注册尝试过于频繁（IP 令牌桶）")
            raise ApiError("register_rate_limited", 429, lang, retry_after=retry)
        since = (datetime.now(timezone.utc).astimezone()
                 - timedelta(seconds=settings.register_window_s)).isoformat(timespec="seconds")
        if repo.count_recent_register_failures(db, ip=ip, since_iso=since) >= settings.register_max_failures:
            audit(request, "register", actor=username, target=username,
                  result="rejected", detail="注册失败次数过多，窗口内暂时锁定")
            raise ApiError("register_locked", 429, lang,
                           retry_after=min(settings.register_window_s, 900))

        problem = _username_problem(username) or security.password_problem(password)
        if problem:
            audit(request, "register", actor=username, target=username,
                  result="rejected", detail=problem)
            raise ApiError(problem, 400, lang)
        if repo.get_user_by_username(db, username):
            audit(request, "register", actor=username, target=username,
                  result="rejected", detail="username_taken")
            raise ApiError("username_taken", 409, lang)

        invite = str(body.get("invite_code", "")).strip()
        if invite:
            # 056：邀请凭证令牌（inv_…）原子兑换 → 以凭证 role 加入目标租户。
            # 裸 tenant id 不再是合法邀请码（防越权加入任意租户）。
            cred = repo.find_invite_by_hash(db, security.hash_api_key(invite)) if invite.startswith("inv_") else None
            if not cred or cred.get("used_at") or cred.get("revoked_at"):
                audit(request, "invite_redeem", result="rejected", detail="invalid")
                raise ApiError("invite_invalid", 401, lang)
            tenant = repo.get_tenant(db, cred["tenant_id"])
            if not tenant or not tenant.get("enabled"):
                audit(request, "invite_redeem", result="rejected", detail="tenant_disabled")
                raise ApiError("invite_invalid", 401, lang)
            role = cred.get("role") or "member"
            user = repo.create_user(db, tenant_id=tenant["id"], username=username, password=password,
                                    display_name=str(body.get("display_name") or username),
                                    role=role, lang=str(body.get("lang") or lang))
            redeemed, reason = repo.redeem_invite(db, security.hash_api_key(invite),
                                                  redeemed_user_id=user["id"])
            if not redeemed:
                # 并发竞态：凭证已被他人兑换——中和刚建的孤儿账号，统一 401（不泄露细节）。
                repo.update_user(db, user["id"], {"enabled": 0})
                audit(request, "invite_redeem", result="rejected", detail=reason)
                raise ApiError("invite_invalid", 401, lang)
            audit(request, "invite_redeem", tenant_id=tenant["id"], user_id=user["id"],
                  target=cred["id"], detail=f"role={role}")
        else:
            tenant = repo.create_tenant(db, str(body.get("org") or f"{username} 的工作区"),
                                        default_lang=lang)
            role = "tenant_admin"
            user = repo.create_user(db, tenant_id=tenant["id"], username=username, password=password,
                                    display_name=str(body.get("display_name") or username),
                                    role=role, lang=str(body.get("lang") or lang))
        audit(request, "register", tenant_id=tenant["id"], user_id=user["id"],
              actor=username, target=username,
              detail=f"tenant={tenant['name']} role={role}")
        # 注册即登录：省掉"刚注册完还要再登一次"的往返（与 login 用同一套 Cookie 语义）
        payload = _session_payload(settings, user, tenant)
        resp = lang_response(request, payload, status=201)
        _set_session_cookie(resp, settings, payload["token"],
                            secure=_cookie_secure(request, settings))
        return resp

    @app.post("/api/auth/login")
    async def login(request: Request):
        body = await _json_body(request)
        lang = _lang(request)
        username = str(body.get("username", "")).strip()
        password = str(body.get("password", ""))
        ip = _client_ip(request, settings)

        # 登录是唯一"未认证也能打"的写端点，必须自己限流；否则 scrypt 校验会变成
        # CPU 放大攻击面，弱口令也会被在线爆破。
        allowed, retry = app.state.limiter.check(
            f"login:ip:{ip}", per_minute=settings.login_rate_per_min,
            burst=settings.login_rate_burst)
        if not allowed:
            audit(request, "login", actor=username, target=username, result="rejected",
                  detail="登录尝试过于频繁（IP 令牌桶）")
            raise ApiError("rate_limited", 429, lang, retry_after=retry)

        since = (datetime.now(timezone.utc).astimezone()
                 - timedelta(seconds=settings.login_window_s)).isoformat(timespec="seconds")
        ip_failures, user_failures = repo.count_recent_login_failures(
            db, ip=ip, username=username, since_iso=since)
        if (user_failures >= settings.login_max_failures
                or ip_failures >= max(20, settings.login_max_failures * 5)):
            audit(request, "login", actor=username, target=username, result="rejected",
                  detail="登录失败次数过多，窗口内暂时锁定")
            raise ApiError("rate_limited", 429, lang,
                           retry_after=min(settings.login_window_s, 900))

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
        _set_session_cookie(resp, settings, payload["token"],
                            secure=_cookie_secure(request, settings))
        return resp

    @app.post("/api/auth/guest")
    async def guest_login(request: Request):
        """一次性游客令牌兑换（007）。失败原因**不区分**已用/过期/吊销，避免探测。"""
        body = await _json_body(request)
        lang = _lang(request)
        raw = str(body.get("token") or "").strip()
        if not raw.startswith("pg_"):
            raise ApiError("guest_token_invalid", 401, lang)
        row, reason = repo.redeem_guest_token(db, security.hash_api_key(raw))
        if not row:
            audit(request, "guest_redeem", result="rejected", detail=reason)
            raise ApiError("guest_token_invalid", 401, lang)
        user = repo.get_user(db, row["user_id"])
        tenant = repo.get_tenant(db, row["tenant_id"])
        if not user or not tenant or not user.get("enabled") or not tenant.get("enabled"):
            raise ApiError("guest_token_invalid", 401, lang)
        repo.touch_login(db, user["id"])
        audit(request, "guest_redeem", tenant_id=tenant["id"], user_id=user["id"],
              actor=user["username"], target=row["id"], detail=row.get("label") or "")
        payload = _session_payload(settings, user, tenant)
        payload.update({"guest": True, "guest_label": row.get("label") or "",
                        "notice": t_notice("guest_token_issued_once", lang)})
        resp = lang_response(request, payload)
        _set_session_cookie(resp, settings, payload["token"],
                            secure=_cookie_secure(request, settings))
        return resp

    @app.post("/api/auth/logout")
    async def logout(request: Request):
        resp = lang_response(request, {"ok": True})
        resp.delete_cookie(settings.cookie_name, path="/",
                           secure=_cookie_secure(request, settings))
        return resp

    @app.post("/api/account/password")
    async def account_password(request: Request):
        """056 US4：自助改密。旧口令校验→弱口令拦截→token_epoch+1（旧 JWT 全失效）→
        为调用者重发会话；审计永不记口令物质。"""
        p = principal_of(request)
        lang = _lang(request, p)
        body = await _json_body(request)
        old = str(body.get("old_password", ""))
        new = str(body.get("new_password", ""))
        # 防旧口令在线爆破：password:user:{id} 桶（复用登录限流口径）
        allowed, retry = app.state.limiter.check(
            f"password:user:{p.user['id']}", per_minute=settings.login_rate_per_min,
            burst=settings.login_rate_burst)
        if not allowed:
            raise ApiError("rate_limited", 429, lang, retry_after=retry)
        user = repo.get_user(db, p.user["id"])
        if not user or not security.verify_password(old, user["password_hash"]):
            audit(request, "password_change", tenant_id=user["tenant_id"] if user else "",
                  user_id=p.user["id"], result="rejected", detail="旧口令错误")
            raise ApiError("bad_credentials", 401, lang)
        problem = security.password_problem(new)
        if problem:
            raise ApiError(problem, 422, lang)
        repo.update_user(db, p.user["id"], {"password": new})  # 改密自动 bump_epoch
        audit(request, "password_change", tenant_id=user["tenant_id"], user_id=p.user["id"],
              result="ok", detail="自助改密")
        fresh = repo.get_user(db, p.user["id"])
        tenant = repo.get_tenant(db, user["tenant_id"])
        payload = _session_payload(settings, fresh, tenant)
        payload["notice"] = t_notice("password_changed", lang)
        payload["other_devices_signed_out"] = t_notice("other_devices_signed_out", lang)
        resp = lang_response(request, payload)
        _set_session_cookie(resp, settings, payload["token"],
                            secure=_cookie_secure(request, settings))
        return resp

    @app.get("/api/auth/session")
    async def session_info(request: Request):
        p = authenticate(request)
        caps = modelconfig.policy(db, settings)
        resolved = modelconfig.resolve(db, settings, box, user_id=p.user_id, lang=_lang(request, p),
                                       fast_default=DEFAULT_FAST_MODEL, strong_default=DEFAULT_STRONG_MODEL)
        return lang_response(request, {
            "user": _public_user(p.user), "tenant": _public_tenant(p.tenant), "role": p.user["role"],
            "lang": _lang(request, p),
            "capabilities": {
                "admin": p.is_platform_admin,
                "tenant_admin": p.user["role"] in ("tenant_admin", "platform_admin"),
                "model_source": resolved.source,
                "model_profile_id": resolved.profile_id,
                "vision_verified": resolved.vision_ok,
                "can_submit": True,
                "can_submit_analyze": resolved.configured and resolved.vision_ok,
                "allow_user_config": bool(caps.get("allow_user_config")),
                "email": False,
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
        lang = _lang(request, p)
        media_kind = str(request.query_params.get("media_kind") or "video").strip().lower()
        if media_kind not in ("video", "image"):
            raise ApiError("validation_failed", 400, lang, detail="media_kind")
        videos = repo.list_videos(db, p.tenant_id, p.user_id, media_kind=media_kind)
        return lang_response(request, {"videos": [_public_video(v) for v in videos],
                                       "media_kind": media_kind}, p)

    async def _ingest_video_file(request: Request, p, lang: str, tmp: Path,
                                 name: str, size: int):
        """062：单请求与分片上传共用的入库管线（产物零差异，宪法 VII）。

        配额复检 → sha256(原件) → ffprobe → 对象存储 → 归一化 → staging →
        recount/autobuild → audit。调用方拥有 tmp 的生命周期（finally 清理）。
        返回 (video_row, notes)；失败抛 ApiError，与单请求口径完全一致。
        """
        # 056 US4：存储配额预检（0=不限；软执行，超额拒绝且不删既有数据）。
        quota = int(p.user.get("storage_quota_bytes") or 0)
        if quota > 0:
            used = repo.storage_usage_bytes(db, user_id=p.user_id)
            if used + size > quota:
                audit(request, "quota_reject", p=p, result="rejected",
                      detail=f"used={used} incoming={size} quota={quota}")
                raise ApiError("storage_quota_exceeded", 413, lang)

        # 056 US1：任意容器受理——真实 MIME 由 ffprobe 容器派生（禁写死 video/mp4）。
        from ..media.probe import VideoProbeError, container_mime, probe
        from ..media.normalize import file_sha256, normalize_video

        origin_sha = await run_in_threadpool(file_sha256, tmp)
        try:
            quick = await run_in_threadpool(probe, tmp, count_frames=False)
        except VideoProbeError as exc:
            # 056 LOW：依赖缺失（ffprobe 不在）是服务端问题→503；文件不可读→422。
            if getattr(exc, "dependency_missing", False):
                raise ApiError("probe_dependency_missing", 503, lang, detail=redact(str(exc))[:200])
            raise ApiError("video_unreadable", 422, lang, detail=redact(str(exc))[:200])
        real_mime = container_mime(quick.container, filename=name)

        video_id = security.gen_id("v_")
        key = video_key(p.tenant_id, p.user_id, video_id, name)
        try:
            await run_in_threadpool(
                storage.put, key, tmp, content_type=real_mime,
                scope=(p.tenant_id, p.user_id))
        except StorageError as exc:
            raise ApiError("storage_unavailable", 503, lang, detail=exc.code)

        # 归一化（cv2 经验门 + remux/转码分析副本）；原件从不被修改。
        work_dir = settings.var_dir / "normalized" / p.tenant_id / p.user_id / video_id
        norm = await run_in_threadpool(
            normalize_video, tmp, work_dir=work_dir, origin_sha256=origin_sha)
        if norm.ingest_status == "failed" or norm.output_path is None:
            try:
                storage.delete(key, scope=(p.tenant_id, p.user_id))
            except Exception:  # noqa: BLE001
                pass
            raise ApiError("video_unreadable", 422, lang,
                           detail=redact(norm.reject_reason or "undecodable")[:200])

        analysis_path = norm.output_path
        out_profile = norm.profile or quick
        analysis_key = key
        normalized_key = ""
        if analysis_path != tmp and norm.disposition in ("remuxed", "transcoded_analysis_copy"):
            nkey = video_key(p.tenant_id, p.user_id, video_id, f"analysis_{video_id}.mp4")
            try:
                ninfo = await run_in_threadpool(
                    storage.put, nkey, analysis_path, content_type="video/mp4",
                    scope=(p.tenant_id, p.user_id))
            except StorageError as exc:
                raise ApiError("storage_unavailable", 503, lang, detail=exc.code)
            analysis_key = nkey
            normalized_key = nkey
            repo.upsert_storage_object(
                db, tenant_id=p.tenant_id, user_id=p.user_id,
                kind="analysis_video" if norm.disposition == "transcoded_analysis_copy" else "normalized_video",
                object_key=nkey, size_bytes=analysis_path.stat().st_size,
                sha256=str(ninfo.get("sha256") or ""), content_type="video/mp4",
                video_id=video_id)

        try:
            video = repo.create_video(
                db, tenant_id=p.tenant_id, user_id=p.user_id, name=name,
                rel_path="", video_id=video_id, storage_key=analysis_key,
                sha256=origin_sha,  # 原件哈希恒原件（不可变）
                size_bytes=size,
                probe={"duration_s": out_profile.duration_s, "fps": out_profile.fps,
                       "width": out_profile.width, "height": out_profile.height,
                       "n_frames": out_profile.n_frames},
                notes=list(out_profile.notes or []),
                media_meta={"provenance": norm.provenance},
            )
        except Exception:
            try:
                storage.delete(key, scope=(p.tenant_id, p.user_id))
            except Exception:  # noqa: BLE001
                pass
            raise
        repo.upsert_storage_object(
            db, tenant_id=p.tenant_id, user_id=p.user_id, kind="original_video",
            object_key=key, size_bytes=size, sha256=origin_sha,
            content_type=real_mime, video_id=video_id)
        repo.update_video_ingest(db, p.tenant_id, p.user_id, video_id, {
            "source_container": quick.container, "content_type": real_mime,
            "ingest_status": norm.ingest_status, "normalized_key": normalized_key,
            "analysis_key": analysis_key if analysis_key != key else "",
            "audio_status": str(norm.provenance.get("audio_status") or ""),
        })
        # 本地 staging：分析就绪文件落盘（引擎子进程读；compose api/worker 共享 /data）。
        rel = Path("uploads") / p.tenant_id / p.user_id / video_id / safe_name(name)
        dest = settings.var_dir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        if analysis_path == tmp:
            shutil.move(str(tmp), str(dest))
        else:
            shutil.copy2(str(analysis_path), str(dest))
        repo.set_video_path(db, video_id, str(rel))
        # 056 M2：后台精确计数（不阻塞 201；失败只记日志不写假值）。
        spawn_video_recount(db, tenant_id=p.tenant_id, user_id=p.user_id,
                            video_id=video_id, path=dest)
        video = repo.get_video(db, p.tenant_id, video_id, p.user_id) or video
        # 061 P1：受控后台目录/分段预构建（严格受 PANOPTES_CATALOG_AUTO_BUILD 与 leader 锁门控）。
        try:
            from ..catalog import long_video as catalog_long

            _autobuild_video = dict(video) if video else {"id": video_id, "rel_path": str(rel)}

            def _autobuild_runner() -> dict[str, Any]:
                try:
                    from ..retrieval import segment_service

                    return segment_service.build_index(
                        db, settings,
                        tenant_id=p.tenant_id, user_id=p.user_id, video=_autobuild_video,
                        rebuild=False,
                    )
                except Exception:  # noqa: BLE001
                    return {"status": "failed", "video_id": video_id}

            catalog_long.schedule_catalog_autobuild(
                video_id=video_id,
                settings=settings,
                auto_build=bool(getattr(settings, "catalog_auto_build", False)),
                resume_leader=bool(getattr(settings, "resume_leader", True)),
                build_runner=_autobuild_runner,
                run_async=True,
            )
        except Exception:  # noqa: BLE001 - 后台预构建失败绝不阻塞或失败 201 上传响应
            pass
        audit(request, "video_upload", p=p, target=video_id,
              detail=f"{name} {size}B container={quick.container} disp={norm.disposition} key={key}")
        notes = ([
            "已识别真实容器并归一化为分析就绪媒体；原始文件不可变地存入对象存储（sha256=原件）。",
            "时长/帧率/分辨率取自 ffprobe 实测；精确帧数后台校准。",
        ] if lang != "en" else [
            "Real container detected and normalized to analysis-ready media; the original is stored immutably (sha256=original).",
            "Duration/fps/resolution come from ffprobe; exact frame count is calibrated in the background.",
        ])
        # 056 H6：capability_gap 是诚实终态——原件可播、分析受限声明（不删原件）。
        if norm.ingest_status == "capability_gap":
            limit_note = (getattr(norm, "analysis_limit_zh", "") if lang != "en"
                          else getattr(norm, "analysis_limit_en", ""))
            if limit_note:
                notes.append(limit_note)
        return video, notes

    @app.post("/api/videos")
    async def upload_video(request: Request, file: UploadFile = File(...)):
        p = principal_of(request)
        lang = _lang(request, p)
        pol_now = modelconfig.policy(db, settings)
        limit_mb = int(pol_now.get("max_upload_mb", 4096))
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


            video, notes = await _ingest_video_file(request, p, lang, tmp, name, size)
            return lang_response(request, {"video": _public_video(video), "notes": notes},
                                 p, status=201)
        finally:
            if tmp.exists():
                tmp.unlink(missing_ok=True)

    # ---- 062：分片上传（大文件；contracts/chunked-upload.md）----
    # 状态单一权威 = V38 upload_sessions；分片落磁盘卷（非 tmpfs，不记容器内存）。
    # complete 复用 _ingest_video_file，与单请求上传产物零差异（宪法 VII）。

    def _upload_ttl_cutoff() -> str:
        return (datetime.now(timezone.utc)
                - timedelta(hours=settings.upload_session_ttl_h)
                ).astimezone().isoformat(timespec="seconds")

    def _chunk_dir(sess: dict) -> Path:
        return (settings.var_dir / "tmp" / "chunked" / sess["tenant_id"]
                / sess["user_id"] / sess["id"])

    def _upload_payload(sess: dict) -> dict:
        chunk_size = int(sess["chunk_size"])
        total = int(sess["total_size"])
        total_chunks = (total + chunk_size - 1) // chunk_size
        expires = (datetime.fromisoformat(sess["updated_at"])
                   + timedelta(hours=settings.upload_session_ttl_h))
        return {
            "id": sess["id"], "filename": sess["filename"],
            "total_size": total, "chunk_size": chunk_size,
            "total_chunks": total_chunks,
            "received_chunks": list(sess["received_chunks"]),
            "received_bytes": int(sess["received_bytes"]),
            "status": sess["status"], "video_id": sess.get("video_id") or "",
            "created_at": sess["created_at"], "updated_at": sess["updated_at"],
            "expires_at": expires.isoformat(timespec="seconds"),
        }

    def _upload_session_or_error(p, lang: str, upload_id: str) -> dict:
        sess = repo.get_upload_session(db, tenant_id=p.tenant_id, user_id=p.user_id,
                                       upload_id=upload_id)
        if not sess:
            raise ApiError("not_found", 404, lang)
        if sess["status"] == "expired":
            raise ApiError("upload_session_expired", 410, lang,
                           ttl_h=settings.upload_session_ttl_h)
        if sess["status"] != "uploading":
            # 终态与不存在同形 404（FR-005）。
            raise ApiError("not_found", 404, lang)
        return sess

    def _sweep_expired_uploads(p=None) -> int:
        kwargs = {}
        if p is not None:
            kwargs = {"tenant_id": p.tenant_id, "user_id": p.user_id}
        expired = repo.expire_upload_sessions(db, cutoff_iso=_upload_ttl_cutoff(), **kwargs)
        for sess in expired:
            shutil.rmtree(_chunk_dir(sess), ignore_errors=True)
        return len(expired)

    @app.post("/api/videos/uploads")
    async def upload_init(request: Request):
        p = principal_of(request)
        lang = _lang(request, p)
        body = await _json_body(request)
        name = Path(str(body.get("filename") or "")).name
        if not name:
            raise ApiError("upload_missing", 400, lang)
        try:
            total_size = int(body.get("total_size") or 0)
        except (TypeError, ValueError):
            raise ApiError("validation_failed", 422, lang, detail="total_size")
        if total_size <= 0:
            raise ApiError("validation_failed", 422, lang, detail="total_size")
        pol_now = modelconfig.policy(db, settings)
        limit_mb = int(pol_now.get("max_upload_mb", 4096))
        if total_size > limit_mb * 1024 * 1024:
            raise ApiError("upload_too_large", 413, lang, limit_mb=limit_mb)
        try:
            chunk_mb = int(body.get("chunk_size_mb") or settings.upload_chunk_mb)
        except (TypeError, ValueError):
            raise ApiError("validation_failed", 422, lang, detail="chunk_size_mb")
        chunk_size = min(64, max(4, chunk_mb)) * 1024 * 1024
        # 配额预检：发起即拒，不白传（complete 时复检）。
        quota = int(p.user.get("storage_quota_bytes") or 0)
        if quota > 0:
            used = repo.storage_usage_bytes(db, user_id=p.user_id)
            if used + total_size > quota:
                audit(request, "quota_reject", p=p, result="rejected",
                      detail=f"used={used} incoming={total_size} quota={quota}")
                raise ApiError("storage_quota_exceeded", 413, lang)
        _sweep_expired_uploads(p)
        active = repo.list_active_upload_sessions(db, tenant_id=p.tenant_id, user_id=p.user_id)
        if len(active) >= settings.upload_max_active:
            raise ApiError("too_many_uploads", 429, lang, limit=settings.upload_max_active)
        sess = repo.create_upload_session(db, tenant_id=p.tenant_id, user_id=p.user_id,
                                          filename=name, total_size=total_size,
                                          chunk_size=chunk_size)
        _chunk_dir(sess).mkdir(parents=True, exist_ok=True)
        audit(request, "upload_init", p=p, target=sess["id"],
              detail=f"{name} {total_size}B chunk={chunk_size}")
        return lang_response(request, {"upload": _upload_payload(sess)}, p, status=201)

    @app.put("/api/videos/uploads/{upload_id}/chunks/{index}")
    async def upload_chunk(request: Request, upload_id: str, index: int):
        # 独立限流桶：4GB/8MiB=512 片不被会话桶 300/min 误伤，仍有界（FR-006）。
        p = authenticate(request)
        lang = _lang(request, p)
        allowed, retry = app.state.limiter.check(
            f"up:{p.tenant_id}:{p.user_id}", per_minute=2400, burst=120)
        if not allowed:
            raise ApiError("rate_limited", 429, lang, retry_after=retry)
        sess = _upload_session_or_error(p, lang, upload_id)
        chunk_size = int(sess["chunk_size"])
        total = int(sess["total_size"])
        total_chunks = (total + chunk_size - 1) // chunk_size
        if index < 0 or index >= total_chunks:
            raise ApiError("validation_failed", 422, lang, detail="index")
        expected = min(chunk_size, total - index * chunk_size)
        cdir = _chunk_dir(sess)
        cdir.mkdir(parents=True, exist_ok=True)
        part_tmp = cdir / f"{index:06d}.part.tmp"
        size = 0
        try:
            with open(part_tmp, "wb") as f:
                async for data in request.stream():
                    size += len(data)
                    if size > expected:
                        raise ApiError("chunk_size_mismatch", 422, lang,
                                       expected=expected, actual=size)
                    f.write(data)
            if size != expected:
                raise ApiError("chunk_size_mismatch", 422, lang,
                               expected=expected, actual=size)
            os.replace(part_tmp, cdir / f"{index:06d}.part")
        finally:
            part_tmp.unlink(missing_ok=True)
        sess = repo.mark_upload_chunk(db, tenant_id=p.tenant_id, user_id=p.user_id,
                                      upload_id=upload_id, index=index, size=size)
        return lang_response(request, {
            "received_chunks": sess["received_chunks"],
            "received_bytes": int(sess["received_bytes"]),
            "total_chunks": total_chunks}, p)

    @app.get("/api/videos/uploads/{upload_id}")
    async def upload_status(request: Request, upload_id: str):
        p = principal_of(request)
        lang = _lang(request, p)
        sess = repo.get_upload_session(db, tenant_id=p.tenant_id, user_id=p.user_id,
                                       upload_id=upload_id)
        if not sess:
            raise ApiError("not_found", 404, lang)
        return lang_response(request, {"upload": _upload_payload(sess)}, p)

    @app.post("/api/videos/uploads/{upload_id}/complete")
    async def upload_complete(request: Request, upload_id: str):
        p = principal_of(request)
        lang = _lang(request, p)
        sess = _upload_session_or_error(p, lang, upload_id)
        chunk_size = int(sess["chunk_size"])
        total = int(sess["total_size"])
        total_chunks = (total + chunk_size - 1) // chunk_size
        received = {int(i) for i in sess["received_chunks"]}
        cdir = _chunk_dir(sess)
        missing = []
        for i in range(total_chunks):
            part = cdir / f"{i:06d}.part"
            expected = min(chunk_size, total - i * chunk_size)
            if i not in received or not part.is_file() or part.stat().st_size != expected:
                missing.append(i)
        if missing:
            raise ApiError("chunks_missing", 422, lang, count=len(missing),
                           missing=", ".join(str(i) for i in missing[:20]))
        quota = int(p.user.get("storage_quota_bytes") or 0)
        if quota > 0:
            used = repo.storage_usage_bytes(db, user_id=p.user_id)
            if used + total > quota:
                audit(request, "quota_reject", p=p, result="rejected",
                      detail=f"used={used} incoming={total} quota={quota}")
                raise ApiError("storage_quota_exceeded", 413, lang)
        tmp_dir = settings.var_dir / "tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        tmp = tmp_dir / f"upload_{os.urandom(8).hex()}_{sess['filename']}"
        try:
            # 流式装配（磁盘→磁盘，O(1MB) 内存）；ingest 失败会话保持 uploading 可重试。
            with open(tmp, "wb") as out:
                for i in range(total_chunks):
                    with open(cdir / f"{i:06d}.part", "rb") as part:
                        shutil.copyfileobj(part, out, 1 << 20)
            if tmp.stat().st_size != total:
                raise ApiError("validation_failed", 422, lang,
                               detail="assembled size mismatch")
            video, notes = await _ingest_video_file(request, p, lang, tmp,
                                                    sess["filename"], total)
        finally:
            tmp.unlink(missing_ok=True)
        repo.finish_upload_session(db, tenant_id=p.tenant_id, user_id=p.user_id,
                                   upload_id=upload_id, status="completed",
                                   video_id=video["id"])
        shutil.rmtree(cdir, ignore_errors=True)
        audit(request, "upload_complete", p=p, target=upload_id,
              detail=f"video={video['id']} {total}B")
        return lang_response(request, {"video": _public_video(video), "notes": notes},
                             p, status=201)

    @app.delete("/api/videos/uploads/{upload_id}")
    async def upload_abort(request: Request, upload_id: str):
        p = principal_of(request)
        lang = _lang(request, p)
        sess = _upload_session_or_error(p, lang, upload_id)
        repo.finish_upload_session(db, tenant_id=p.tenant_id, user_id=p.user_id,
                                   upload_id=upload_id, status="aborted")
        shutil.rmtree(_chunk_dir(sess), ignore_errors=True)
        audit(request, "upload_abort", p=p, target=upload_id)
        return lang_response(request, {"ok": True}, p)

    @app.get("/api/videos/{video_id}/ingest")
    async def video_ingest(request: Request, video_id: str):
        """056 US1：入库状态/溯源/时基/错误读取面（双收窄同形 404）。"""
        p = principal_of(request)
        lang = _lang(request, p)
        video = repo.get_video(db, p.tenant_id, video_id, p.user_id)
        if not video:
            raise ApiError("not_found", 404, lang)
        meta = video.get("media_meta") or video.get("media_meta_json") or {}
        if isinstance(meta, str):
            try:
                meta = json.loads(meta)
            except ValueError:
                meta = {}
        prov = meta.get("provenance") if isinstance(meta, dict) else {}
        prov = prov if isinstance(prov, dict) else {}
        return lang_response(request, {
            "video_id": video_id,
            "ingest_status": video.get("ingest_status", ""),
            "content_type": video.get("content_type", ""),
            "source_container": video.get("source_container", ""),
            "audio_status": video.get("audio_status", ""),
            "timebase_id": video.get("timebase_id", ""),
            "provenance": prov,
            "error": prov.get("ingest_error"),
        }, p)

    @app.delete("/api/videos/{video_id}")
    async def delete_video(request: Request, video_id: str):
        p = principal_of(request)
        video = repo.get_video(db, p.tenant_id, video_id, p.user_id)
        if not video:
            raise ApiError("not_found", 404, _lang(request, p))
        repo.soft_delete_video(db, p.tenant_id, video_id, p.user_id)
        # 对象与 DB 行同步失效：删除后旧媒体地址/旧 token 都不再可取（FR-039）。
        for obj in repo.list_storage_objects(db, tenant_id=p.tenant_id, video_id=video_id):
            try:
                storage.delete(obj["object_key"], scope=(p.tenant_id, p.user_id))
            except StorageError:
                pass
            repo.soft_delete_storage_object(db, obj["object_key"])
        if video.get("storage_key"):
            try:
                storage.delete(video["storage_key"], scope=(p.tenant_id, p.user_id))
            except StorageError:
                pass
            repo.soft_delete_storage_object(db, video["storage_key"])
        # 媒体可访问性随删除同步失效（FR-039）：文件与库记录一起失效，避免"已删但地址仍可用"
        path = settings.var_dir / video["rel_path"] if video.get("rel_path") else None
        if path and path.exists():
            path.unlink(missing_ok=True)
        # 004：视觉索引的本地帧与 DB 记录一起失效；对象存储里没有这些派生帧。
        shutil.rmtree(
            settings.var_dir / "library" / p.tenant_id / p.user_id / video_id,
            ignore_errors=True,
        )
        audit(request, "video_delete", p=p, target=video_id, detail=video["name"])
        return lang_response(request, {"ok": True}, p)

    # ---- 004 P2/P3：任意视频入库与受权播放 ------------------------------
    @app.get("/api/videos/{video_id}/stream")
    async def stream_video(request: Request, video_id: str):
        p = principal_of(request)
        lang = _lang(request, p)
        video = repo.get_video(db, p.tenant_id, video_id, p.user_id)
        if not video:
            raise ApiError("not_found", 404, lang)
        return _stream_video(request, video, lang)

    @app.get("/api/videos/{video_id}/frames/{name}")
    async def video_frame(request: Request, video_id: str, name: str):
        p = principal_of(request)
        lang = _lang(request, p)
        video = repo.get_video(db, p.tenant_id, video_id, p.user_id)
        if not video or Path(name).name != name or name.startswith("."):
            raise ApiError("not_found", 404, lang)
        path = (settings.var_dir / "library" / p.tenant_id / p.user_id
                / video_id / "frames" / name)
        if not path.is_file():
            raw_t = name[:-4] if name.endswith(".jpg") else name
            raw_t = raw_t[:-1] if raw_t.endswith("s") else raw_t
            try:
                t_s = float(raw_t)
            except ValueError as exc:
                raise ApiError("not_found", 404, lang) from exc
            duration = float(video.get("duration_s") or 0.0)
            src = settings.var_dir / video["rel_path"] if video.get("rel_path") else None
            if t_s < 0 or (duration > 0 and t_s > duration + 1.0) or not src or not src.is_file():
                raise ApiError("not_found", 404, lang)
            try:
                import subprocess as _sp

                path.parent.mkdir(parents=True, exist_ok=True)
                await run_in_threadpool(
                    _sp.run,
                    ["ffmpeg", "-y", "-v", "error", "-ss", f"{max(0.0, t_s):.3f}",
                     "-i", str(src), "-frames:v", "1", "-vf", "scale=640:-2",
                     "-q:v", "3", str(path)],
                    check=False,
                )
            except Exception:  # noqa: BLE001
                pass
        if not path.is_file():
            raise ApiError("not_found", 404, lang)
        return FileResponse(
            path, media_type="image/jpeg",
            headers={"Cache-Control": "private, max-age=3600"},
        )

    @app.get("/api/videos/{video_id}/hud-boxes")
    async def video_hud_boxes(request: Request, video_id: str):
        p = principal_of(request)
        lang = _lang(request, p)
        video = repo.get_video(db, p.tenant_id, video_id, p.user_id)
        if not video:
            raise ApiError("not_found", 404, lang)
        from ..agent import evidence_visuals

        raw_times = str(request.query_params.get("times") or "").strip()
        parsed_times: list[float] | None = None
        if raw_times:
            parsed_times = []
            for part in raw_times.split(","):
                try:
                    val = float(part.strip())
                except ValueError:
                    continue
                if val >= 0.0:
                    parsed_times.append(val)
        try:
            t_start = (
                float(request.query_params["t_start"])
                if request.query_params.get("t_start") not in (None, "")
                else None
            )
        except ValueError:
            t_start = None
        try:
            t_end = (
                float(request.query_params["t_end"])
                if request.query_params.get("t_end") not in (None, "")
                else None
            )
        except ValueError:
            t_end = None
        try:
            max_frames = int(request.query_params.get("max_frames") or 16)
        except ValueError:
            max_frames = 16
        payload = await run_in_threadpool(
            evidence_visuals.scan_video_hud_boxes,
            settings,
            tenant_id=p.tenant_id,
            user_id=p.user_id,
            video=video,
            times=parsed_times,
            t_start=t_start,
            t_end=t_end,
            max_frames=max(2, min(48, max_frames)),
        )
        return lang_response(request, payload, p)

    def _resolve_run_hud_context(p, run_id: str, explicit_video_id: str = "") -> tuple[dict | None, dict | None, dict]:
        from ..agent import run_record as _rr
        from ..agent.reasoning import execution as _exec

        record = _rr.get(db, p.tenant_id, p.user_id, run_id)
        if not record:
            return None, None, {}
        snap = _exec.latest_snapshot(db, p.tenant_id, p.user_id, run_id) or {}
        answer = snap.get("answer") if isinstance(snap.get("answer"), dict) else {}
        if not answer and record.get("conversation_id"):
            for msg in reversed(repo.messages(db, str(record["conversation_id"]))):
                pl = msg.get("payload") if isinstance(msg.get("payload"), dict) else {}
                if str(pl.get("run_id") or "") == run_id and isinstance(pl.get("answer"), dict):
                    answer = pl["answer"]
                    break
        cand_vid = str(explicit_video_id or "").strip()
        if not cand_vid:
            cand_vid = str((answer.get("hud_tracks") or {}).get("video_id") or "")
        if not cand_vid:
            for item in answer.get("evidence_frames") or []:
                if isinstance(item, dict) and item.get("video_id"):
                    cand_vid = str(item["video_id"])
                    break
        if not cand_vid:
            for cit in answer.get("citations") or []:
                loc = cit.get("locator") if isinstance(cit, dict) and isinstance(cit.get("locator"), dict) else {}
                if loc.get("source_id"):
                    cand_vid = str(loc["source_id"])
                    break
        if not cand_vid and record.get("conversation_id"):
            for msg in reversed(repo.messages(db, str(record["conversation_id"]))):
                pl = msg.get("payload") if isinstance(msg.get("payload"), dict) else {}
                for att in pl.get("attachments") or []:
                    if isinstance(att, dict) and att.get("kind") == "video" and att.get("video_id"):
                        cand_vid = str(att["video_id"])
                        break
                if not cand_vid and pl.get("context_video_id"):
                    cand_vid = str(pl["context_video_id"])
                if cand_vid:
                    break
        video = repo.get_video(db, p.tenant_id, cand_vid, p.user_id) if cand_vid else None
        return record, video, answer

    @app.post("/api/agent/runs/{run_id}/hud-video")
    async def render_agent_run_hud_video(request: Request, run_id: str):
        p = principal_of(request)
        lang = _lang(request, p)
        try:
            raw = await request.json()
            body = raw if isinstance(raw, dict) else {}
        except Exception:  # noqa: BLE001
            body = {}
        record, video, answer = _resolve_run_hud_context(
            p, run_id, str(body.get("video_id") or ""),
        )
        if not record:
            raise ApiError("not_found", 404, lang, detail="run_id")
        if not video or not video.get("rel_path"):
            raise ApiError("not_found", 404, lang, detail="video_id")
        src = settings.var_dir / str(video["rel_path"])
        if not src.is_file():
            raise ApiError("not_found", 404, lang, detail="video_file")

        from ..agent import evidence_visuals
        from ..agent.loop import media_tools

        safe_run = "".join(ch if ch.isalnum() or ch in ("_", "-") else "_" for ch in run_id)[:48]
        out_dir = (settings.var_dir / "library" / p.tenant_id / p.user_id
                   / str(video["id"]) / "hud")
        out_path = out_dir / f"run_{safe_run}.mp4"
        duration = float(video.get("duration_s") or 0.0)
        cov = answer.get("evidence_coverage") if isinstance(answer.get("evidence_coverage"), dict) else {}
        spans = [
            {"t_start": float(w.get("t_start", w.get("start_s", 0.0))),
             "t_end": float(w.get("t_end", w.get("end_s", 0.0)))}
            for w in (cov.get("observed_windows") or [])
            if isinstance(w, dict) and w.get("t_start", w.get("start_s")) is not None
        ]
        if not spans:
            for cit in answer.get("citations") or []:
                loc = cit.get("locator") if isinstance(cit, dict) and isinstance(cit.get("locator"), dict) else {}
                win = loc.get("window") if isinstance(loc.get("window"), dict) else None
                if win and win.get("t_start") is not None:
                    spans.append({"t_start": float(win["t_start"]),
                                  "t_end": float(win.get("t_end") or win["t_start"] + 1.0)})
                elif cit.get("time_s", loc.get("time")) is not None:
                    tc = float(cit.get("time_s", loc.get("time")))
                    spans.append({"t_start": max(0.0, tc - 1.0),
                                  "t_end": min(duration or (tc + 1.0), tc + 1.0)})

        t0 = float(body.get("t0")) if body.get("t0") is not None else (min(s["t_start"] for s in spans) if spans else 0.0)
        t1 = float(body.get("t1")) if body.get("t1") is not None else (max(s["t_end"] for s in spans) if spans else min(duration or 30.0, 30.0))
        if duration > 0 and (t1 - t0) < 1.5:
            t0 = max(0.0, t0 - 1.0)
            t1 = min(duration, max(t0 + 2.0, t1 + 1.0))

        hud_frames = list((answer.get("hud_tracks") or {}).get("frames") or [])
        if not hud_frames:
            scanned = await run_in_threadpool(
                evidence_visuals.scan_video_hud_boxes,
                settings,
                tenant_id=p.tenant_id,
                user_id=p.user_id,
                video=video,
                t_start=t0,
                t_end=t1,
                max_frames=16,
            )
            hud_frames = list(scanned.get("frames") or [])

        if not spans:
            spans = [{"t_start": t0, "t_end": t1}]

        if not bool(body.get("force")) and out_path.is_file() and out_path.stat().st_size > 0:
            return lang_response(request, {
                "ok": True,
                "cached": True,
                "run_id": run_id,
                "video_id": str(video["id"]),
                "hud_video_url": f"/api/agent/runs/{run_id}/hud-video",
                "size_bytes": out_path.stat().st_size,
                "window": [round(t0, 2), round(t1, 2)],
            }, p)

        res = await run_in_threadpool(
            media_tools.render_session_hud,
            src,
            out_dir=out_dir,
            name=f"run_{safe_run}",
            t0=t0,
            t1=t1,
            hud_frames=hud_frames,
            spans=spans,
            width=960,
            render_fps=8,
        )
        if not res.get("ok"):
            return lang_response(request, {
                **res,
                "run_id": run_id,
                "video_id": str(video["id"]),
            }, p, status=422)
        return lang_response(request, {
            **res,
            "run_id": run_id,
            "video_id": str(video["id"]),
            "hud_video_url": f"/api/agent/runs/{run_id}/hud-video",
        }, p)

    @app.get("/api/agent/runs/{run_id}/hud-video")
    async def get_agent_run_hud_video(request: Request, run_id: str):
        p = principal_of(request)
        lang = _lang(request, p)
        record, video, _answer = _resolve_run_hud_context(
            p, run_id, str(request.query_params.get("video_id") or ""),
        )
        if not record or not video:
            raise ApiError("not_found", 404, lang, detail="hud_video")
        safe_run = "".join(ch if ch.isalnum() or ch in ("_", "-") else "_" for ch in run_id)[:48]
        out_path = (settings.var_dir / "library" / p.tenant_id / p.user_id
                    / str(video["id"]) / "hud" / f"run_{safe_run}.mp4")
        if not out_path.is_file() or out_path.stat().st_size <= 0:
            raise ApiError("not_found", 404, lang, detail="hud_video")
        return FileResponse(
            out_path,
            media_type="video/mp4",
            headers={"Cache-Control": "private, max-age=3600"},
        )

    # -- 014：区域闯入监测的区域预设（按 tenant+user+video 隔离，FR-015） ------
    @app.get("/api/videos/{video_id}/zones")
    async def list_zone_presets(request: Request, video_id: str):
        p = principal_of(request)
        lang = _lang(request, p)
        video = repo.get_video(db, p.tenant_id, video_id, p.user_id)
        if not video:
            raise ApiError("not_found", 404, lang)
        presets = repo.list_zone_presets(db, tenant_id=p.tenant_id,
                                         user_id=p.user_id, video_id=video_id)
        return lang_response(request, {"presets": presets}, p)

    @app.post("/api/videos/{video_id}/zones")
    async def create_zone_preset(request: Request, video_id: str):
        p = principal_of(request)
        lang = _lang(request, p)
        video = repo.get_video(db, p.tenant_id, video_id, p.user_id)
        if not video:
            raise ApiError("not_found", 404, lang)
        body = await _json_body(request)
        name = str(body.get("name") or "").strip()
        polygon = body.get("polygon")
        if not name:
            raise ApiError("validation_failed", 422, lang, detail="name")
        if not isinstance(polygon, list) or len(polygon) < 3:
            raise ApiError("validation_failed", 422, lang,
                           detail="polygon 需要 ≥3 个顶点")
        for pt in polygon:
            if (not isinstance(pt, (list, tuple)) or len(pt) != 2
                    or not all(isinstance(v, (int, float)) for v in pt)):
                raise ApiError("validation_failed", 422, lang,
                               detail="polygon 顶点必须是 [x, y] 数值对")
        params = body.get("params") if isinstance(body.get("params"), dict) else {}
        created = repo.create_zone_preset(db, tenant_id=p.tenant_id, user_id=p.user_id,
                                          video_id=video_id, name=name,
                                          polygon=polygon, params=params)
        if not created:
            raise ApiError("already_exists", 409, lang,
                           detail=f"同名区域预设已存在：{name}")
        audit(request, "zone_preset_create", p=p, target=video_id, detail=f"name={name}")
        return lang_response(request, created, p, status=201)

    @app.delete("/api/videos/{video_id}/zones/{preset_id}")
    async def remove_zone_preset(request: Request, video_id: str, preset_id: str):
        p = principal_of(request)
        lang = _lang(request, p)
        removed = repo.delete_zone_preset(db, tenant_id=p.tenant_id, user_id=p.user_id,
                                          preset_id=preset_id)
        if not removed:
            raise ApiError("not_found", 404, lang)
        audit(request, "zone_preset_delete", p=p, target=preset_id)
        return lang_response(request, {"deleted": True}, p)

    @app.post("/api/videos/{video_id}/index")
    async def index_video(request: Request, video_id: str, background: BackgroundTasks):
        p = principal_of(request)
        lang = _lang(request, p)
        if not getattr(settings, "retrieval_enabled", True):
            raise ApiError("search_unavailable", 503, lang, detail="retrieval is disabled")
        video = repo.get_video(db, p.tenant_id, video_id, p.user_id)
        if not video:
            raise ApiError("not_found", 404, lang)
        from ..retrieval.embeddings import get_embedder, supports_images

        try:
            embedder = get_embedder(settings)
        except Exception as exc:  # noqa: BLE001 - 能力缺失必须显式返回，不静默排队
            raise ApiError("search_unavailable", 503, lang, detail=redact(str(exc))[:200]) from exc
        if not supports_images(embedder):
            raise ApiError(
                "unsupported_modality", 400, lang,
                detail="visual encoder is not loaded; video indexing is unavailable",
            )
        outbox_id = retrieval_service.enqueue_video(db, video, settings=settings)
        if not outbox_id:
            raise ApiError("search_unavailable", 503, lang, detail="could not enqueue indexing")

        def _job() -> None:
            # 后台任务使用独立 Database；每个 query 自借连接，不跨线程复用请求连接。
            from ..platform.db import Database as _Database

            worker_db = _Database(settings.db_target)
            retrieval_service.process_video_outbox(
                worker_db, settings=settings, limit=1, video_id=video_id
            )

        background.add_task(_job)
        audit(request, "retrieval_video_index", p=p, target=video_id,
              detail=f"name={video['name']} outbox={outbox_id}")
        return lang_response(request, {
            "video_id": video_id,
            "status": "pending",
            "outbox_id": outbox_id,
            "note": "后台抽帧并编码；用 GET /api/videos/{id}/index 查询进度。",
        }, p, status=202)

    @app.get("/api/videos/{video_id}/index")
    async def video_index_status(request: Request, video_id: str):
        p = principal_of(request)
        lang = _lang(request, p)
        try:
            result = retrieval_service.video_index_status(
                db, settings=settings, tenant_id=p.tenant_id,
                user_id=p.user_id, video_id=video_id,
            )
        except RetrievalError as exc:
            raise ApiError(exc.code, exc.status, lang, detail=exc.detail) from exc
        return lang_response(request, result, p)

    # =======================================================================
    # 任务
    # =======================================================================
    def _submit_task_core(request: Request, p: Principal, body: dict, lang: str,
                          *, idempotent: bool = True) -> tuple[dict, dict, dict]:
        """建任务 + 入队（HTTP 路由与对话消息共用，避免两套提交语义）。

        返回 `(task, video, meta)`；`meta` 标记 `replayed`（同 Key 同体重放）或
        `deduplicated`（无 Key、10 分钟内同指纹）。显式 rerun 传 `idempotent=False`。
        """
        video = repo.get_video(db, p.tenant_id, str(body.get("video_id", "")), p.user_id)
        if not video:
            raise ApiError("not_found", 404, lang)

        raw_key = request.headers.get("Idempotency-Key") if idempotent else None
        problem = idempotency.key_problem(raw_key)
        if problem:
            raise ApiError(problem, 400, lang)
        idem_key = (raw_key or "").strip()
        req_hash = idempotency.fingerprint(body)
        if idem_key:
            record = idempotency.lookup(db, tenant_id=p.tenant_id, user_id=p.user_id, key=idem_key)
            if record:
                if record.get("request_hash") != req_hash:
                    audit(request, "task_idempotent_conflict", p=p, target=record.get("task_id", ""),
                          result="rejected", detail="same key, different request")
                    raise ApiError("idempotency_conflict", 409, lang)
                existing = repo.get_task(db, p.tenant_id, record["task_id"], p.user_id)
                if existing:
                    audit(request, "task_idempotent_replay", p=p, target=existing["id"],
                          detail="same key, same request")
                    return existing, video, {"replayed": True}
        else:
            existing = idempotency.find_dedupe(db, tenant_id=p.tenant_id, user_id=p.user_id,
                                               request_hash=req_hash)
            if existing:
                audit(request, "task_deduplicated", p=p, target=existing["id"],
                      detail="same fingerprint within 10 minutes")
                return existing, video, {"deduplicated": True}

        requested_mode = str(body.get("mode") or "").strip()
        if requested_mode and requested_mode not in ("scan", "analyze", "statistics",
                                                     "monitoring", "superpod"):
            raise ApiError("validation_failed", 400, lang,
                           detail="mode 只支持 scan / analyze / statistics / monitoring / superpod")
        media_kind = str(video.get("media_kind") or "video").strip().lower()
        if media_kind not in ("video", "image"):
            media_kind = "video"
        if media_kind == "image" and requested_mode != "superpod":
            raise ApiError(
                "media_kind_mismatch", 422, lang,
                detail_zh="该媒体是影像，只能提交并行分析（mode=superpod）",
                detail_en="This media is a raster image; it can only be submitted as a parallel analysis (mode=superpod)",
            )

        # 014：区域闯入监测必须携带区域定义（FR-012 诚实失败——缺区域不静默兜底）。
        zones_body = body.get("zones")
        task_params = ""
        superpod_vision = True
        if requested_mode == "monitoring":
            if not isinstance(zones_body, list) or not zones_body:
                raise ApiError("validation_failed", 422, lang,
                               detail="zones（监测任务必须提供区域定义）")
            for z in zones_body:
                poly = (z or {}).get("polygon") or []
                if not isinstance(poly, list) or len(poly) < 3:
                    raise ApiError("validation_failed", 422, lang,
                                   detail="zones.polygon 需要 ≥3 个顶点")
            task_params = json.dumps({"zones": zones_body}, ensure_ascii=False)
        elif requested_mode == "superpod":
            # 016：并行分析参数原样交给引擎（产物里也留一份，便于回看）
            detector = str(body.get("detector") or "none").strip().lower()
            if detector not in ("none", "yolox"):
                raise ApiError("validation_failed", 422, lang, detail="detector")
            try:
                detector_conf = float(body.get("detector_conf") or 0.15)
            except (TypeError, ValueError):
                raise ApiError("validation_failed", 422, lang, detail="detector_conf")
            detector_conf = min(1.0, max(0.01, detector_conf))
            vision = body.get("vision")
            vision = True if vision is None else bool(vision)
            superpod_vision = vision
            task_params = json.dumps({
                "superpod_mode": ("satellite" if media_kind == "image"
                                  else str(body.get("superpod_mode") or "scan")),
                "question": str(body.get("question") or body.get("concern") or "")[:2000],
                "granularity": ("tile" if media_kind == "image"
                                else str(body.get("granularity") or "segment")),
                "budget": body.get("budget") if isinstance(body.get("budget"), dict) else {},
                "frame_justification": body.get("frame_justification"),
                "index_manifest": body.get("index_manifest"),
                "pool_sizes": body.get("pool_sizes"),
                "media_kind": media_kind,
                "detector": detector,
                "detector_conf": detector_conf,
                "detector_model": str(body.get("detector_model") or ""),
                "vision": vision,
            }, ensure_ascii=False)

        profile_id = str(body.get("model_profile_id") or "").strip()
        resolved = modelconfig.resolve(db, settings, box, user_id=p.user_id, lang=lang,
                                       fast_default=DEFAULT_FAST_MODEL, strong_default=DEFAULT_STRONG_MODEL,
                                       profile_id=profile_id)
        # 不指定 mode 时默认走**真正的全流程分析**；只有模型没配置/没过多模态测试
        # 才回落 scan（零 token），避免默认提交必然 422。
        mode = requested_mode or ("analyze" if resolved.configured and resolved.vision_ok else "scan")
        if mode == "analyze" and not resolved.configured:
            raise ApiError("model_not_configured", 422, lang,
                           detail=resolved.note or "model_not_configured")
        if mode == "analyze" and not resolved.vision_ok:
            # 007：模型必须通过带图测试才能进入全流程分析；扫描分析不受影响。
            raise ApiError("model_not_verified", 422, lang)

        if p.tenant.get("call_quota"):
            if int(p.tenant.get("calls_used") or 0) >= int(p.tenant["call_quota"]):
                audit(request, "quota_reject", p=p, target=video["id"], result="rejected",
                      detail="租户额度已耗尽")
                raise ApiError("quota_exceeded", 429, lang)

        concern = str(body.get("concern") or "")[:2000]
        # 报告语言跟用户指令走：中文指令 → 中文报告，英文指令 → 英文报告；
        # 没有指令或无法判定时才回退到请求/界面语言。
        task_lang = report_language(concern, str(body.get("lang") or lang))
        # superpod 与 analyze 共用模型档案；模型缺失时 superpod 仍可跑粗扫（诚实降级），
        # analyze 必须配置齐全（007 的既有闸门）。图像纯确定性扫描（vision=false）不挂模型档案。
        models_ready = (mode == "analyze" and resolved.configured) or (
            mode == "superpod" and resolved.configured and superpod_vision)
        task = repo.create_task(
            db, tenant_id=p.tenant_id, user_id=p.user_id, video_id=video["id"], mode=mode,
            concern=concern, pack=str(body.get("pack")
                                      or ("flow_stats" if mode == "statistics"
                                          else "zone_intrusion" if mode == "monitoring"
                                          else "generic" if mode == "superpod"
                                          else "traffic")),
            strictness=str(body.get("strictness") or "normal"),
            lang=task_lang,
            model_source=resolved.source if models_ready else "none",
            model_label=resolved.label if models_ready else "",
            model_profile_id=(resolved.profile_id if models_ready else ""),
            model_fast=(resolved.fast_model if models_ready else ""),
            model_strong=(resolved.strong_model if models_ready else ""),
            idempotency_key=idem_key, dedupe_hash=(req_hash if idempotent else ""),
            params=task_params,
        )
        if idem_key:
            idempotency.remember(db, tenant_id=p.tenant_id, user_id=p.user_id,
                                 key=idem_key, request_hash=req_hash, task_id=task["id"])
        audit(request, "task_submit", p=p, target=task["id"],
              detail=f"mode={mode} requested={requested_mode or 'default'} "
                     f"video={video['name']} model={resolved.label or '—'}")
        app.state.runner.submit(task["id"])
        return task, video, {"replayed": False, "deduplicated": False}

    @app.post("/api/tasks")
    async def submit_task(request: Request):
        p = principal_of(request)
        lang = _lang(request, p)
        body = await _json_body(request)
        task, _video, meta = _submit_task_core(request, p, body, lang)
        payload = _task_payload(db, settings, task, principal=p, lang=lang)
        headers = {"Idempotency-Replayed": "true" if meta.get("replayed") else "false"}
        if meta.get("deduplicated"):
            headers["X-Panoptes-Deduplicated"] = "true"
        status = 200 if (meta.get("replayed") or meta.get("deduplicated")) else 202
        return lang_response(request, {"task": payload["summary"] | {"platform": payload["platform"]}},
                             p, status=status, headers=headers)

    @app.get("/api/tasks")
    async def list_tasks(request: Request):
        p = principal_of(request)
        rows = repo.list_tasks(db, p.tenant_id, user_id=p.user_id)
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
        row = repo.get_task(db, p.tenant_id, task_id, p.user_id)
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
        row = repo.get_task(db, p.tenant_id, task_id, p.user_id)
        if not row:
            raise ApiError("not_found", 404, lang)
        if row["status"] in ("succeeded", "failed", "canceled"):
            raise ApiError("task_not_cancellable", 409, lang, task_status=row["status"])
        app.state.runner.request_cancel(task_id)
        if row["status"] == "queued":
            repo.update_task(db, task_id, status="canceled", ended_at=now_iso(), error="在开始执行前被取消")
        audit(request, "task_cancel", p=p, target=task_id, detail=f"原状态 {row['status']}")
        fresh = repo.get_task(db, p.tenant_id, task_id, p.user_id) or row
        return lang_response(request, {"ok": True, "status": fresh["status"],
                                       "note": t_error("cancel_requested", lang)}, p)

    @app.post("/api/tasks/{task_id}/rerun")
    async def rerun_task(request: Request, task_id: str):
        """按原任务的视频/场景包/模式再提交一次（不改原任务，产物各自独立）。"""
        p = principal_of(request)
        lang = _lang(request, p)
        row = repo.get_task(db, p.tenant_id, task_id, p.user_id)
        if not row:
            raise ApiError("not_found", 404, lang)
        task, _video, _meta = _submit_task_core(request, p, {
            "video_id": row["video_id"], "mode": row["mode"], "concern": row["concern"],
            "pack": row["pack"], "strictness": row["strictness"], "lang": row["lang"],
            "model_profile_id": row.get("model_profile_id", ""),
        }, lang, idempotent=False)
        audit(request, "task_rerun", p=p, target=task["id"], detail=f"from={task_id}")
        payload = _task_payload(db, settings, task, principal=p, lang=lang)
        return lang_response(request, {"task": payload["summary"] | {"platform": payload["platform"]}}, p, status=202)

    @app.delete("/api/tasks/{task_id}")
    async def delete_task(request: Request, task_id: str):
        """手动删除历史任务：记录对读接口消失，产物/进度/台账/处置一并清理。

        运行中的任务必须先取消：否则引擎会在删除后继续写产物，出现"已删但还在长"的
        不一致。任务行保留为墓碑（隔离与审计可追溯），原文视频不动（它属于资料库）。
        """
        p = principal_of(request)
        lang = _lang(request, p)
        row = repo.get_task(db, p.tenant_id, task_id, p.user_id)
        if not row:
            raise ApiError("not_found", 404, lang)
        if row["status"] in ("queued", "running"):
            raise ApiError("task_active", 409, lang, task_status=row["status"])
        if not repo.soft_delete_task(db, p.tenant_id, task_id, p.user_id):
            raise ApiError("not_found", 404, lang)

        # 任务级内容与磁盘产物：删除后所有直链必须失效（FR-039）。
        repo.purge_task_content(db, p.tenant_id, task_id)
        for obj in repo.list_storage_objects(db, tenant_id=p.tenant_id, task_id=task_id):
            try:
                storage.delete(obj["object_key"], scope=(p.tenant_id, p.user_id))
            except StorageError:
                pass
            repo.soft_delete_storage_object(db, obj["object_key"])
        if row.get("storage_prefix"):
            for obj in storage.list_prefix(row["storage_prefix"], scope=(p.tenant_id, p.user_id)):
                try:
                    storage.delete(obj["key"], scope=(p.tenant_id, p.user_id))
                except StorageError:
                    pass
        (settings.progress_dir / f"{task_id}.jsonl").unlink(missing_ok=True)
        removed = False
        run_root = settings.runs_dir / task_id
        try:
            if run_root.is_dir() and run_root.resolve().parent == settings.runs_dir.resolve():
                shutil.rmtree(run_root)
                removed = True
        except OSError:
            removed = False
        audit(request, "task_delete", p=p, target=task_id,
              detail=f"mode={row['mode']} video={row['video_id']} artifacts={'removed' if removed else 'kept'}")
        return lang_response(request, {
            "ok": True, "task_id": task_id, "artifacts_removed": removed,
            "note_zh": "任务记录与产物已删除；原始视频仍保留在资料库，审计留痕保留。",
            "note_en": "The task and its artifacts were deleted. The source video remains in the library and the audit trail is retained.",
        }, p)

    @app.get("/api/tasks/{task_id}/progress")
    async def task_progress(request: Request, task_id: str):
        """紧凑进度：阶段来自引擎 JSONL；`eta` 恒为 null（平台没有可信的剩余时间模型）。"""
        p = principal_of(request)
        lang = _lang(request, p)
        row = repo.get_task(db, p.tenant_id, task_id, p.user_id)
        if not row:
            raise ApiError("not_found", 404, lang)
        progress = artifacts.progress_of(row, settings.progress_dir)
        stages = artifacts.progress_to_stages(progress.get("stages") or {}, progress)
        status = row["status"]
        if status == "succeeded" or progress.get("ended"):
            percent = 100
        elif stages:
            done = sum(1 for s in stages.values() if s.get("state") in ("done", "skipped"))
            percent = round(100 * done / 7)
        else:
            percent = None
        ts = progress.get("updated_ts") or progress.get("started_ts")
        updated_at = (datetime.fromtimestamp(float(ts)).astimezone().isoformat(timespec="seconds")
                      if ts else (row.get("ended_at") or row.get("started_at") or row.get("created_at")))
        queue_position = repo.queued_before(db, p.tenant_id, task_id) if status == "queued" else 0
        run_dir = _run_dir(settings, row)
        payload = {
            "task_id": task_id, "status": status,
            "stage": progress.get("stage") or "",
            # v1 契约的 `stages` 是扁平状态映射；阶段详情另放 `stage_details`（加法字段）。
            "stages": {k: v.get("state", "") for k, v in stages.items()},
            "stage_details": stages,
            # 执行过程：引擎写的阶段事件（含 facts/decision）与运行中的真实调用汇总。
            "events": progress.get("events") or [],
            "usage": artifacts.task_usage(row, run_dir),
            "stage_usage": artifacts.stage_usage(run_dir),
            "percent": percent,
            "queue_position": queue_position,
            "updated_at": updated_at,
            "note": progress.get("note") or "",
            "eta": None,
            "retry_after_s": 2 if status in ("queued", "running") else None,
        }
        headers = {"Retry-After": "2"} if status in ("queued", "running") else None
        return lang_response(request, payload, p, headers=headers)

    @app.get("/api/superpod/runs")
    async def superpod_list_runs(request: Request):
        p = principal_of(request)
        rows = superpod_index.list_runs(db, p.tenant_id, p.user_id,
                                        limit=int(request.query_params.get("limit") or 50))
        return lang_response(request, {"runs": rows}, p)

    @app.post("/api/superpod/images")
    async def superpod_upload_image(request: Request, file: UploadFile = File(...)):
        """上传卫星/航拍栅格（016 平台图像入口）。

        与视频上传分开：图像只读尺寸/CRS/仿射元数据，不经过 ffprobe；对象键走
        `images/` 前缀，`/api/videos` 默认不返回图像，避免被当成视频播放。
        """
        p = principal_of(request)
        lang = _lang(request, p)
        if not settings.superpod_enabled:
            raise ApiError("superpod_disabled", 409, lang,
                           detail="PANOPTES_SUPERPOD 未启用（默认关闭直到 SP1 出口）")
        name = Path(file.filename or "").name
        if not name:
            raise ApiError("upload_missing", 400, lang)
        suffix = Path(name).suffix.lower()
        content_type = IMAGE_CONTENT_TYPES.get(suffix)
        if not content_type:
            raise ApiError(
                "unsupported_image", 422, lang,
                allowed=sorted(IMAGE_CONTENT_TYPES),
                detail_zh="只接受 GeoTIFF/TIFF/PNG/JPEG/WebP/BMP 栅格",
                detail_en="Only GeoTIFF/TIFF/PNG/JPEG/WebP/BMP rasters are accepted",
            )
        pol_now = modelconfig.policy(db, settings)
        limit_mb = int(pol_now.get("max_upload_mb", 4096))

        tmp_dir = settings.var_dir / "tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        tmp = tmp_dir / f"image_{os.urandom(8).hex()}_{name}"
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

            from ..geo.raster import RasterError, read_raster

            try:
                info = await run_in_threadpool(
                    read_raster, tmp, max_mp=settings.superpod_max_media_mp)
            except RasterError as exc:
                code = "upload_too_large" if exc.code == "media_too_large" else "image_unreadable"
                status = 413 if code == "upload_too_large" else 422
                raise ApiError(code, status, lang,
                               detail_zh=exc.detail_zh, detail_en=exc.detail_en) from exc
            except Exception as exc:  # noqa: BLE001 - 解码库异常不能当“空图”
                raise ApiError("image_unreadable", 422, lang,
                               detail=f"{type(exc).__name__}: {exc}"[:200]) from exc

            media_id = security.gen_id("img_")
            key = image_key(p.tenant_id, p.user_id, media_id, name)
            try:
                stored = await run_in_threadpool(
                    storage.put, key, tmp, content_type=content_type,
                    scope=(p.tenant_id, p.user_id))
            except StorageError as exc:
                raise ApiError("storage_unavailable", 503, lang, detail=exc.code) from exc

            media_meta = {
                "width": info.width, "height": info.height, "bands": info.bands,
                "mode": info.mode, "affine": info.affine, "crs": info.crs,
                "megapixels": info.megapixels,
                "geo_reference": bool(info.affine and info.crs),
            }
            notes = ([
                f"栅格尺寸 {info.width}×{info.height}px、{info.bands} 波段（{info.megapixels}MP）。",
                ("已读取仿射与 CRS，目标坐标会换算为地理坐标。"
                 if media_meta["geo_reference"]
                 else "未读到完整仿射/CRS：结果只输出父图像素坐标，不可与其它影像比较。"),
            ] if lang == "zh" else [
                f"Raster {info.width}×{info.height}px, {info.bands} bands ({info.megapixels}MP).",
                ("Affine and CRS were read; target coordinates are converted to geographic coordinates."
                 if media_meta["geo_reference"]
                 else "Affine/CRS is incomplete: results use parent-pixel coordinates only and are not comparable across images."),
            ])
            try:
                media = repo.create_video(
                    db, tenant_id=p.tenant_id, user_id=p.user_id, name=name,
                    rel_path="", video_id=media_id, storage_key=key,
                    sha256=str(stored.get("sha256") or ""), size_bytes=size,
                    probe={"duration_s": 0, "fps": 0, "width": info.width,
                           "height": info.height, "n_frames": 1},
                    notes=notes, media_kind="image", media_meta=media_meta,
                )
            except Exception:
                try:
                    storage.delete(key, scope=(p.tenant_id, p.user_id))
                except Exception:  # noqa: BLE001
                    pass
                raise
            repo.upsert_storage_object(
                db, tenant_id=p.tenant_id, user_id=p.user_id, kind="original_image",
                object_key=key, size_bytes=size, sha256=str(stored.get("sha256") or ""),
                content_type=content_type, video_id=media_id,
            )
            rel = Path("uploads") / p.tenant_id / p.user_id / media_id / safe_name(name)
            dest = settings.var_dir / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(tmp), str(dest))
            repo.set_video_path(db, media_id, str(rel))
            media = repo.get_video(db, p.tenant_id, media_id, p.user_id) or media
            audit(request, "image_upload", p=p, target=media_id,
                  detail=f"{name} {size} bytes {info.width}x{info.height} key={key}")
            return lang_response(request, {"media": _public_video(media), "notes": notes},
                                 p, status=201)
        finally:
            if tmp.exists():
                tmp.unlink(missing_ok=True)

    @app.post("/api/superpod/runs")
    async def superpod_create_run(request: Request):
        """受理并行分析：202 + 计划摘要；引擎在 S2 写精确 plan.json。"""
        p = principal_of(request)
        lang = _lang(request, p)
        if not settings.superpod_enabled:
            raise ApiError("superpod_disabled", 409, lang,
                           detail="PANOPTES_SUPERPOD 未启用（默认关闭直到 SP1 出口）")
        body = await _json_body(request)
        media_kind = str(body.get("media_kind") or "video").strip().lower()
        if media_kind not in ("video", "image"):
            raise ApiError("validation_failed", 422, lang, detail="media_kind")
        media_id = str(body.get("video_id") or body.get("media_id") or "").strip()
        if not media_id:
            raise ApiError("validation_failed", 422, lang, detail="media_id")
        media = repo.get_video(db, p.tenant_id, media_id, p.user_id)
        if not media:
            raise ApiError("not_found", 404, lang)
        actual_kind = str(media.get("media_kind") or "video").strip().lower()
        if actual_kind != media_kind:
            raise ApiError(
                "media_kind_mismatch", 422, lang,
                detail_zh=f"媒体 {media_id} 是 {actual_kind}，与 media_kind={media_kind} 不一致",
                detail_en=f"Media {media_id} is {actual_kind}, not {media_kind}",
            )

        detector = str(body.get("detector") or "none").strip().lower()
        if detector not in ("none", "yolox"):
            raise ApiError("validation_failed", 422, lang, detail="detector")
        try:
            detector_conf = float(body.get("detector_conf") or 0.15)
        except (TypeError, ValueError):
            raise ApiError("validation_failed", 422, lang, detail="detector_conf")
        detector_conf = min(1.0, max(0.01, detector_conf))
        vision = body.get("vision")
        vision = True if vision is None else bool(vision)
        if media_kind == "image" and detector == "none" and not vision:
            raise ApiError(
                "capability_gap", 422, lang,
                detail_zh="影像分析至少需要批量检测器或视觉模型之一；两者都关等于不扫描",
                detail_en=("Image analysis needs at least a batch detector or the vision model; "
                           "turning both off would not scan anything"),
                alternatives=[{"detector": "yolox"}, {"vision": True}],
            )
        detector_model = ""
        if media_kind == "image" and detector == "yolox":
            detector_model = _yolox_model_path(settings) or ""
            if not detector_model:
                raise ApiError(
                    "capability_gap", 422, lang,
                    detail_zh="YOLOX 权重不在本机（var/models/yolox_s.onnx）；请先 fetch 权重，或改用视觉模型扫描",
                    detail_en=("YOLOX weights are missing (var/models/yolox_s.onnx); fetch them first "
                               "or switch to vision-only scanning"),
                    alternatives=[{"detector": "none", "vision": True},
                                  {"command": "scripts/fetch_smallmodel.sh"}],
                )
        if media_kind == "image" and vision:
            resolved = modelconfig.resolve(db, settings, box, user_id=p.user_id, lang=lang,
                                           fast_default=DEFAULT_FAST_MODEL,
                                           strong_default=DEFAULT_STRONG_MODEL,
                                           profile_id=str(body.get("model_profile_id") or ""))
            if not resolved.configured or not resolved.vision_ok:
                raise ApiError(
                    "capability_gap", 422, lang,
                    detail_zh=("视觉复核需要已配置且通过多模态测试的模型档案；"
                               "也可以关闭视觉、只用批量检测跑确定性扫描"),
                    detail_en=("Visual review needs a configured model profile that passed the "
                               "multimodal test; alternatively turn vision off and run a "
                               "deterministic detector-only scan"),
                    alternatives=[{"vision": False}, {"configure_model": True}],
                )

        if media_kind == "image":
            granularity = "tile"
            superpod_mode = "satellite"
            frame_justification = None
        else:
            granularity = str(body.get("granularity") or "segment")
            if granularity not in ("segment", "3s", "1s", "frame"):
                raise ApiError("validation_failed", 422, lang, detail="granularity")
            if granularity == "frame" and not isinstance(body.get("frame_justification"), dict):
                raise ApiError(
                    "capability_gap", 422, lang,
                    detail_zh=("帧级分析需要子问题、ROI 与 gap 触发器；缺少时可按 segment 粒度执行，"
                               "不会拒绝请求"),
                    detail_en=("Frame-level analysis requires a sub-question, ROI and gap trigger. "
                               "Without them the run can proceed at segment granularity."),
                    alternatives=[{"granularity": "segment"}],
                )
            superpod_mode = str(body.get("mode") or "scan")
            frame_justification = body.get("frame_justification")
        budget_in = body.get("budget") if isinstance(body.get("budget"), dict) else {}
        budget = {
            "max_calls": max(1, int(budget_in.get("max_calls") or 240)),
            "max_input_tokens": (int(budget_in["max_input_tokens"])
                                 if budget_in.get("max_input_tokens") else None),
            "max_usd": (float(budget_in["max_usd"]) if budget_in.get("max_usd") is not None else None),
            "deadline_s": max(1, int(budget_in.get("deadline_s") or 600)),
        }
        image_tiles = 0
        if media_kind == "image":
            image_tiles = _image_tile_count(media)
        payload = {
            "video_id": media_id,
            "mode": "superpod",
            "lang": body.get("lang") or "",
            "concern": str(body.get("question") or "")[:2000],
            "pack": body.get("pack") or "generic",
            "model_profile_id": body.get("model_profile_id") or "",
            "question": str(body.get("question") or "")[:2000],
            "granularity": granularity,
            "budget": budget,
            "superpod_mode": superpod_mode,
            "frame_justification": frame_justification,
            "index_manifest": body.get("index_manifest"),
            "pool_sizes": body.get("pool_sizes"),
            "detector": detector,
            "detector_conf": detector_conf,
            "detector_model": detector_model,
            "vision": vision,
        }
        task, video, meta = _submit_task_core(request, p, payload, lang)
        run = superpod_index.ensure_run(db, settings, task)
        run_id = run["run_id"]
        summary = superpod_index.read_artifact(settings, task["id"], "summary.json") or {}
        if media_kind == "image":
            estimate_calls = (min(image_tiles, budget["max_calls"])
                              if vision and detector == "none" else 0)
        else:
            estimate_calls = 0 if payload["superpod_mode"] == "scan" else min(
                3, budget["max_calls"])
        possible = (["detector_unverified", "unavailable"] if media_kind == "image"
                    else ["downgraded_fps", "skipped_l2", "skipped_l3"])
        payload_out = {
            "run_id": run_id, "task_id": task["id"], "status": run.get("status") or "queued",
            "mode": payload["superpod_mode"], "granularity": granularity,
            "media_kind": media_kind, "media_id": media_id,
            "detector": detector, "vision": vision,
            "pools": {
                "perception_workers": settings.superpod_perception_workers or None,
                "vision_workers": settings.superpod_vision_workers,
                "detail_zh": "0/缺省 = min(8, cpu)；队列 2× 池大小",
                "detail_en": "0/default = min(8, cpu); queue is 2× pool size",
            },
            "estimated": {
                "calls": estimate_calls,
                "input_tokens": estimate_calls * 12 * 250,
                "usd": None,
                "wall_s": None,
                "tiles": image_tiles or None,
                "coverage_pct": (100.0 if media_kind == "image"
                                 else 100.0 if payload["superpod_mode"] == "scan" else None),
                "note_zh": ("受理预估；tile 数与精确成本在引擎 S2 写入 plan.json"
                            if media_kind == "image" else
                            "受理预估；精确计划与成本在引擎 S2 写入 plan.json"),
                "note_en": ("Admission estimate only; the tile count and exact cost are written "
                            "to plan.json at S2" if media_kind == "image" else
                            "Admission estimate only; the exact plan/cost is written to plan.json at S2"),
            },
            "possible_degradations": possible,
            "replayed": bool(meta.get("replayed")),
            "plan": summary.get("plan_hash"),
        }
        audit(request, "superpod_run_create", p=p, target=run_id,
              detail=(f"task={task['id']} media={media_kind} mode={payload['superpod_mode']} "
                      f"granularity={granularity} detector={detector} vision={vision}"))
        return lang_response(request, payload_out, p, status=202)

    def _superpod_run_or_404(p, run_id: str, lang: str) -> dict:
        run = superpod_index.get_run(db, p.tenant_id, p.user_id, run_id)
        if not run:
            raise ApiError("not_found", 404, lang)
        return run

    @app.get("/api/superpod/runs/{run_id}")
    async def superpod_run_detail(request: Request, run_id: str):
        p = principal_of(request)
        lang = _lang(request, p)
        run = _superpod_run_or_404(p, run_id, lang)
        task = repo.get_task(db, p.tenant_id, superpod_index.task_id_for_run(run_id), p.user_id)
        summary = superpod_index.read_artifact(settings, superpod_index.task_id_for_run(run_id), "summary.json")
        task_id = superpod_index.task_id_for_run(run_id)
        claims = superpod_index.read_artifact(settings, task_id, "claims.json") or {}
        payload = {
            "run": run, "summary": summary,
            "task": {"id": task["id"], "status": task["status"]} if task else None,
            "claims": claims.get("claims") or [],
            "conflicts": superpod_index.read_artifact(settings, task_id, "conflicts.jsonl") or [],
            "detections": superpod_index.read_artifact(settings, task_id, "detections.json"),
            "tiles": superpod_index.read_artifact(settings, task_id, "tiles.jsonl") or [],
            "index_stale": superpod_index.index_stale(settings, run),
        }
        return lang_response(request, payload, p)

    @app.get("/api/superpod/runs/{run_id}/tasks")
    async def superpod_run_tasks(request: Request, run_id: str):
        p = principal_of(request)
        lang = _lang(request, p)
        run = _superpod_run_or_404(p, run_id, lang)
        rows = superpod_index.read_artifact(settings, superpod_index.task_id_for_run(run_id), "tasks.jsonl") or []
        limit = max(1, min(200, int(request.query_params.get("limit") or 100)))
        offset = max(0, int(request.query_params.get("offset") or 0))
        pool = (superpod_index.read_artifact(settings, superpod_index.task_id_for_run(run_id), "costs.json")
                or {}).get("pool_metrics") or {}
        return lang_response(request, {
            "run_id": run["run_id"], "total": len(rows), "offset": offset,
            "tasks": rows[offset:offset + limit], "pool": pool,
        }, p)

    @app.get("/api/superpod/runs/{run_id}/coverage")
    async def superpod_run_coverage(request: Request, run_id: str):
        p = principal_of(request)
        lang = _lang(request, p)
        run = _superpod_run_or_404(p, run_id, lang)
        coverage = superpod_index.read_artifact(settings, superpod_index.task_id_for_run(run_id),
                                                "coverage.json") or {}
        group_by = str(request.query_params.get("group_by") or "")
        if group_by in ("camera", "scope"):
            key = f"by_{group_by}"
            return lang_response(request, {"run_id": run["run_id"], key:
                                           coverage.get(key) or {}}, p)
        return lang_response(request, {"run_id": run["run_id"], "coverage": coverage}, p)

    @app.get("/api/superpod/runs/{run_id}/baseline")
    async def superpod_run_baseline(request: Request, run_id: str):
        p = principal_of(request)
        lang = _lang(request, p)
        run = _superpod_run_or_404(p, run_id, lang)
        rows = superpod_index.list_baselines(db, run["run_id"])
        if not rows:
            raise ApiError(
                "baseline_missing", 404, lang,
                detail_zh="尚未登记同预算基线：不能据此宣称加速；请先跑 `panoptes superpod baseline`",
                detail_en=("No same-budget baseline is registered, so no speed-up may be claimed; "
                           "run `panoptes superpod baseline` first"),
                gap_kind="baseline_not_registered",
            )
        return lang_response(request, {"run_id": run["run_id"], "baselines": rows}, p)

    @app.post("/api/superpod/runs/{run_id}/cancel")
    async def superpod_cancel(request: Request, run_id: str):
        p = principal_of(request)
        lang = _lang(request, p)
        run = _superpod_run_or_404(p, run_id, lang)
        task_id = superpod_index.task_id_for_run(run_id)
        task = repo.get_task(db, p.tenant_id, task_id, p.user_id)
        if not task:
            raise ApiError("not_found", 404, lang)
        if task["status"] in ("succeeded", "failed", "canceled"):
            return lang_response(request, {"ok": True, "status": run.get("status"),
                                           "note_zh": "运行已结束", "note_en": "Run already finished"},
                                 p)
        app.state.runner.request_cancel(task_id)
        superpod_index.request_cancel(settings, task_id)
        if task["status"] == "queued":
            repo.update_task(db, task_id, status="canceled", ended_at=now_iso(),
                             error="在开始执行前被取消")
        audit(request, "superpod_cancel", p=p, target=run_id, detail=f"原状态 {task['status']}")
        return lang_response(request, {"ok": True, "status": "cancelling",
                                       "note_zh": "已请求取消：停止派发新节点，在飞调用保留并计费",
                                       "note_en": ("Cancellation requested: no new tasks are dispatched; "
                                                   "in-flight calls finish and are billed")},
                             p, status=202)

    @app.get("/api/superpod/capabilities")
    async def superpod_capabilities(request: Request):
        p = principal_of(request)
        from ..agent.superpod.workers.registry import default_registry

        registry = default_registry()
        model = modelconfig.resolve(db, settings, box, user_id=p.user_id,
                                    lang=_lang(request, p),
                                    fast_default=DEFAULT_FAST_MODEL,
                                    strong_default=DEFAULT_STRONG_MODEL)
        return lang_response(request, superpod_index.capabilities_payload(
            workers=registry.describe(vision_available=bool(model.configured and model.vision_ok)),
            batching_supported=False,
            max_media_mp=settings.superpod_max_media_mp,
            media={
                "video": True, "image": True,
                "formats": sorted(IMAGE_CONTENT_TYPES),
                "max_media_mp": settings.superpod_max_media_mp,
                "upload": "/api/superpod/images",
                "detail_zh": "图像入口已开放：上传栅格后按 tile 扫描；不做重投影",
                "detail_en": ("Image input is open: upload a raster and scan it tile by tile; "
                              "no reprojection"),
            },
            detectors=[
                {"id": "none", "available": True,
                 "detail_zh": "不跑批量检测；开启视觉时由视觉模型抽样扫描 tile",
                 "detail_en": "No batch detector; with vision on, the vision model samples tiles"},
                {"id": "yolox", "available": bool(_yolox_model_path(settings)),
                 "model_id": "yolox_s_coco", "domain_match": False,
                 "detail_zh": ("COCO 街景模型；只用于链路验证，命中不等于卫星目标，"
                               "结果会标 detector_unverified"),
                 "detail_en": ("COCO street-scene model; pipeline validation only. Hits are not "
                               "satellite targets and runs are marked detector_unverified")},
            ]), p)

    @app.get("/api/usage")
    async def usage(request: Request):
        """用量：以 `llm_calls` 逐笔台账为准；计数器不一致时在 `notes` 里说明。"""
        p = principal_of(request)
        lang = _lang(request, p)
        now = datetime.now().astimezone()
        raw_to = request.query_params.get("to")
        raw_from = request.query_params.get("from")
        try:
            to = datetime.fromisoformat(raw_to).astimezone() if raw_to else now
            frm = datetime.fromisoformat(raw_from).astimezone() if raw_from else to - timedelta(days=7)
        except ValueError:
            raise ApiError("validation_failed", 400, lang, detail="from/to 必须是 ISO-8601")
        if to <= frm:
            raise ApiError("validation_failed", 400, lang, detail="to 必须晚于 from")
        if (to - frm) > timedelta(days=90):
            raise ApiError("validation_failed", 400, lang, detail="查询范围最大 90 天")

        tenant_id = request.query_params.get("tenant_id") or p.tenant_id
        user_id: str | None = p.user_id
        if tenant_id != p.tenant_id:
            if not p.is_platform_admin:
                raise ApiError("not_found", 404, lang)
            user_id = None
        tenant = repo.get_tenant(db, tenant_id) or p.tenant
        agg = repo.usage_between(db, tenant_id=tenant_id, user_id=user_id,
                                 from_iso=frm.isoformat(timespec="seconds"),
                                 to_iso=to.isoformat(timespec="seconds"))
        quota = int(tenant.get("call_quota") or 0)
        used = int(tenant.get("calls_used") or 0)
        notes = []
        ledger_total = repo.tenant_call_total(db, tenant_id)
        if quota and used != ledger_total:
            notes.append(
                f"计数器 calls_used={used} 与逐笔台账 {ledger_total} 不一致；以上数字以台账为准。"
                if lang == "zh" else
                f"The counter calls_used={used} differs from the per-call ledger ({ledger_total}); "
                "the ledger is authoritative.")
        if not agg["calls"]["total"]:
            notes.append("该时间范围内没有模型调用（scan 不产生调用）。" if lang == "zh"
                         else "No model calls in this range (scan makes none).")
        return lang_response(request, {
            "from": frm.isoformat(timespec="seconds"),
            "to": to.isoformat(timespec="seconds"),
            "scope": {"tenant_id": tenant_id, "user_id": user_id or ""},
            **agg,
            "quota": {"call_quota": quota, "calls_used": used,
                      "remaining": (max(0, quota - used) if quota else None)},
            "generated_at": now.isoformat(timespec="seconds"),
            "notes": notes,
        }, p)

    @app.get("/api/tasks/{task_id}/calls")
    async def task_calls(request: Request, task_id: str):
        """逐笔模型调用台账（007）：每一笔 token、时延、缓存与错误都可追溯。"""
        p = principal_of(request)
        lang = _lang(request, p)
        row = repo.get_task(db, p.tenant_id, task_id, p.user_id)
        if not row:
            raise ApiError("not_found", 404, lang)
        calls = repo.list_llm_calls(db, task_id)
        live_source = False
        if row["status"] in ("queued", "running"):
            # 运行中数据库还没有逐笔记录（入库发生在任务结束/失败收口时）。
            # 直接读引擎正在追加的 JSONL，界面才能看到"现在跑到第几笔、花了多少 token"；
            # 读不到就退回数据库并明确说明，绝不用空表冒充"没有调用"。
            run_dir = _run_dir(settings, row)
            live_rows = artifacts.read_calls(artifacts._calls_path(run_dir)) if run_dir else []
            if live_rows:
                calls = [dict(c, live=True) for c in live_rows]
                live_source = True
        live = sum(1 for c in calls if not c.get("cached"))
        totals = {
            "calls": live,
            "cached": sum(1 for c in calls if c.get("cached")),
            "failed": sum(1 for c in calls if not c.get("ok")),
            "input_tokens": sum(int(c.get("input_tokens") or 0) for c in calls),
            "output_tokens": sum(int(c.get("output_tokens") or 0) for c in calls),
        }
        complete = True
        note = ""
        if row["status"] in ("running", "queued"):
            complete = False
            note = ("任务仍在运行：以下调用直接读取引擎正在追加的台账，会随每次调用增长。"
                    if live_source else
                    "任务仍在运行：引擎台账尚不可读或还没有发生调用；当前不是最终统计。")
        elif row["status"] in ("failed", "canceled"):
            complete = False
            note = ("引擎未留下可读台账：本次任务可能在建连前就失败，或台账文件不可写。"
                    if not calls else
                    "任务失败/取消：以下为失败前已记录的调用，台账可能不完整。")
        elif row["mode"] == "scan":
            note = "扫描分析只跑免费信号，不产生模型调用。"
        return lang_response(request, {
            "calls": calls, "totals": totals, "complete": complete,
            "note": note, "task_status": row["status"],
        }, p)

    def _artifact_response(request: Request, row: dict, name: str, lang: str) -> Response:
        """产物下载：清单优先（对象存储），本地 scratch 作为回退。

        清单里有记录但对象缺失 → `storage_object_missing`，不能伪装成"产物不存在"。
        """
        if name not in artifacts.ARTIFACTS and not name.startswith("frames/"):
            raise ApiError("artifact_not_found", 404, lang)
        entry = artifacts.manifest_of(row).get(name)
        if entry:
            try:
                return storage_range_response(
                    storage, entry["key"], request.headers.get("Range", ""),
                    content_type=artifacts.guess_type(Path(name)),
                    scope=(row["tenant_id"], row["user_id"]),
                )
            except StorageError as exc:
                if exc.code == "not_found":
                    raise ApiError("storage_object_missing", 404, lang)
                raise ApiError("storage_unavailable", 503, lang)
        run_dir = _run_dir(settings, row)
        path = (run_dir / name) if run_dir else None
        if not path or not path.is_file():
            raise ApiError("artifact_not_found", 404, lang)
        return range_response(path, request.headers.get("Range", ""))

    @app.get("/api/tasks/{task_id}/artifact/{name}")
    async def get_artifact(request: Request, task_id: str, name: str):
        p = principal_of(request)
        lang = _lang(request, p)
        row = repo.get_task(db, p.tenant_id, task_id, p.user_id)
        if not row:
            raise ApiError("not_found", 404, lang)
        return _artifact_response(request, row, name, lang)

    # =======================================================================
    # 对话式主控台（005 S2/S3）
    # =======================================================================
    def _conversation_status(conv: dict) -> dict:
        """会话列表要显示"进行中/已完成"：取最后一条 turn 的任务状态。"""
        rows = repo.list_messages(db, conv["id"], limit=200)
        task_id = next((m.get("task_id") for m in reversed(rows) if m.get("task_id")), "")
        preview = next((m.get("text") for m in reversed(rows) if m.get("text")), "")
        status = ""
        if task_id:
            status = repo.task_status(db, conv["tenant_id"], task_id, conv["user_id"])
        else:
            exec_status = next((str((m.get("payload") or {}).get("execution_status") or "")
                                for m in reversed(rows)
                                if (m.get("payload") or {}).get("run_id")), "")
            if exec_status in ("queued", "running", "cancelling", "awaiting_confirmation", "waiting_index"):
                status = "queued" if exec_status == "queued" else "running"
            elif exec_status in ("completed", "degraded"):
                status = "succeeded"
            elif exec_status == "failed":
                status = "failed"
            elif exec_status == "cancelled":
                status = "canceled"
        return {
            "id": conv["id"], "title": conv["title"], "created_at": conv["created_at"],
            "updated_at": conv["updated_at"], "task_id": task_id, "task_status": status,
            "preview": preview[:80],
        }

    @app.get("/api/conversations")
    async def list_conversations(request: Request):
        p = principal_of(request)
        convs = repo.list_conversations(db, p.tenant_id, p.user_id)
        return lang_response(request, {"conversations": [_conversation_status(c) for c in convs]}, p)

    @app.post("/api/conversations")
    async def create_conversation(request: Request):
        p = principal_of(request)
        body = await _json_body(request)
        conv = repo.create_conversation(db, tenant_id=p.tenant_id, user_id=p.user_id,
                                        title=str(body.get("title") or "")[:120])
        return lang_response(request, {"conversation": _conversation_status(conv)}, p, status=201)

    @app.get("/api/conversations/{conv_id}")
    async def get_conversation(request: Request, conv_id: str):
        p = principal_of(request)
        lang = _lang(request, p)
        conv = repo.get_conversation(db, p.tenant_id, p.user_id, conv_id)
        if not conv:
            raise ApiError("not_found", 404, lang)
        raw = repo.list_messages(db, conv_id)
        expanded = conversations.expand_messages(db, settings, raw, lang)
        running = False
        for m in raw:
            if m.get("task_id"):
                if repo.task_status(db, p.tenant_id, m["task_id"], p.user_id) in ("queued", "running"):
                    running = True
            elif (m.get("payload") or {}).get("execution_status") in (
                "queued", "running", "cancelling", "awaiting_confirmation", "waiting_index"
            ):
                running = True
        return lang_response(request, {
            "conversation": _conversation_status(conv),
            "messages": expanded,
            "running": running,
        }, p)

    @app.patch("/api/conversations/{conv_id}")
    async def patch_conversation(request: Request, conv_id: str):
        p = principal_of(request)
        lang = _lang(request, p)
        conv = repo.get_conversation(db, p.tenant_id, p.user_id, conv_id)
        if not conv:
            raise ApiError("not_found", 404, lang)
        body = await _json_body(request)
        repo.update_conversation(db, conv_id, {k: body[k] for k in ("title", "archived") if k in body})
        fresh = repo.get_conversation(db, p.tenant_id, p.user_id, conv_id) or conv
        return lang_response(request, {"conversation": _conversation_status(fresh)}, p)

    @app.delete("/api/conversations/{conv_id}")
    async def delete_conversation(request: Request, conv_id: str):
        """删除会话及全部消息；任务不改动（仍归「历史记录」管理）。"""
        p = principal_of(request)
        lang = _lang(request, p)
        conv = repo.get_conversation(db, p.tenant_id, p.user_id, conv_id)
        if not conv:
            raise ApiError("not_found", 404, lang)
        if not repo.delete_conversation(db, p.tenant_id, p.user_id, conv_id):
            raise ApiError("not_found", 404, lang)
        audit(request, "conversation_delete", p=p, target=conv_id,
              detail=conv.get("title") or "")
        return lang_response(request, {"ok": True, "conversation_id": conv_id}, p)

    @app.post("/api/conversations/{conv_id}/messages")
    async def post_message(request: Request, conv_id: str):
        p = principal_of(request)
        lang = _lang(request, p)
        conv = repo.get_conversation(db, p.tenant_id, p.user_id, conv_id)
        if not conv:
            raise ApiError("not_found", 404, lang)
        body = await _json_body(request)
        text = str(body.get("text") or "").strip()
        if len(text) > 4000:
            # 自由对话会把文本发给模型计费；不设上限等于把"一条消息"变成任意大的账单。
            raise ApiError("validation_failed", 422, lang,
                           detail="消息过长（最多 4000 字符）" if lang == "zh"
                           else "Message is too long (4000 characters max)")
        video_id = str(body.get("video_id") or "")
        attachments: list[dict] = []
        video = repo.get_video(db, p.tenant_id, video_id, p.user_id) if video_id else None
        if video_id and not video:
            raise ApiError("not_found", 404, lang, detail="video_id")
        if video:
            attachments.append({
                "kind": "video", "video_id": video["id"], "name": video["name"],
                "duration_s": video.get("duration_s"), "size_bytes": video.get("size_bytes"),
                "fps": video.get("fps"), "width": video.get("width"), "height": video.get("height"),
            })
        if not text and not video:
            raise ApiError("validation_failed", 400, lang, detail="消息不能为空")

        user_msg = repo.add_message(
            db, conversation_id=conv_id, tenant_id=p.tenant_id, user_id=p.user_id,
            role="user", kind="attachment" if video else "text", text=text,
            payload={"attachments": attachments},
        )
        new_messages: list[dict] = [{
            "id": user_msg["id"], "role": "user", "kind": user_msg["kind"],
            "created_at": user_msg["created_at"], "text": text,
            "task_id": "", "payload": user_msg["payload"],
        }]

        task = None
        if video:
            task, _video, _meta = _submit_task_core(request, p, {
                "video_id": video["id"],
                "mode": str(body.get("mode") or ""),
                "concern": text or str(body.get("concern") or ""),
                "pack": str(body.get("pack") or "traffic"),
                "strictness": str(body.get("strictness") or "normal"),
                "lang": lang,
                "model_profile_id": str(body.get("model_profile_id") or ""),
            }, lang)
            turn = repo.add_message(
                db, conversation_id=conv_id, tenant_id=p.tenant_id, user_id=p.user_id,
                role="assistant", kind="turn", text="", task_id=task["id"],
                payload={"video_name": video["name"], "mode": task["mode"]},
            )
            new_messages.extend(conversations.turn_messages(db, settings, turn, lang))
            if not conv.get("title"):
                title = (text[:40] if text else video["name"]) or "新会话"
                repo.touch_conversation(db, conv_id, title=title)
            else:
                repo.touch_conversation(db, conv_id)
        else:
            # 自由提问/闲聊走 openjiuwen ReAct（失败才回退单次回答）；进度、导出、处置等
            # 确定性动作在编排器内部先行短路。放到线程池：模型/工具调用是阻塞 IO。
            ctx = body.get("context") if isinstance(body.get("context"), dict) else {}
            profile_id = str(body.get("model_profile_id") or "")

            def chat(**kw):
                return agent_runtime.answer_with_fallback(
                    app.state.agent_runtime, db, settings, box,
                    user_id=p.user_id, tenant_id=p.tenant_id,
                    profile_id=profile_id, lang=lang, context=ctx,
                    conversation_id=conv_id, **kw)

            replies = await run_in_threadpool(
                conversations.reply_without_task,
                db, settings, text, p.tenant_id, ctx, lang,
                conv_id, user_msg["id"], chat, p.user_id,
            )
            for reply in replies:
                stored = repo.add_message(
                    db, conversation_id=conv_id, tenant_id=p.tenant_id, user_id=p.user_id,
                    role="assistant", kind="reply", text=reply["text"], payload=reply["payload"],
                )
                new_messages.append({
                    "id": stored["id"], "role": "assistant", "kind": "reply",
                    "created_at": stored["created_at"], "text": reply["text"],
                    "task_id": "", "payload": reply["payload"],
                })
            # 没有附件的会话也要有可读标题（否则左栏只能显示一长串预览）
            if not conv.get("title") and text:
                repo.touch_conversation(db, conv_id, title=text[:40])
            else:
                repo.touch_conversation(db, conv_id)

        chat_meta = next((m["payload"].get("chat") or {} for m in new_messages
                          if m.get("role") == "assistant" and m.get("payload", {}).get("chat")), {})
        tool_names = ",".join(str(t.get("tool") or "") for t in (chat_meta.get("tool_trace") or []))
        audit(request, "chat_message", p=p, target=conv_id,
              detail=(f"video={video['name'] if video else '—'} task={task['id'] if task else '—'}"
                      + (f" engine={chat_meta.get('engine', '')}"
                         f" model={chat_meta.get('model', '')}"
                         f" tokens={chat_meta.get('input_tokens', 0)}/{chat_meta.get('output_tokens', 0)}"
                         + (f" tools={tool_names}" if tool_names else "")
                         if chat_meta else "")))
        fresh = repo.get_conversation(db, p.tenant_id, p.user_id, conv_id) or conv
        return lang_response(request, {
            "conversation": _conversation_status(fresh),
            "messages": new_messages,
            "task_id": task["id"] if task else "",
        }, p, status=201)

    @app.post("/api/conversations/{conv_id}/messages/{message_id}/answer")
    async def answer_message(request: Request, conv_id: str, message_id: str):
        p = principal_of(request)
        lang = _lang(request, p)
        conv = repo.get_conversation(db, p.tenant_id, p.user_id, conv_id)
        if not conv:
            raise ApiError("not_found", 404, lang)
        body = await _json_body(request)
        option = str(body.get("option") or "")
        task_id = str(body.get("task_id") or "")
        event_id = str(body.get("event_id") or "")
        if option in conversations.DISPOSITION_ACTIONS:
            task = repo.get_task(db, p.tenant_id, task_id, p.user_id)
            if not task:
                raise ApiError("not_found", 404, lang)
            run_dir = _run_dir(settings, task)
            pkg = artifacts._read_json(run_dir / "player_package.json") if run_dir else None
            valid = {e.get("event_id") for e in ((pkg or {}).get("events") or [])}
            if event_id not in valid:
                raise ApiError("not_found", 404, lang, detail="event_id")
            disp = repo.upsert_disposition(
                db, tenant_id=p.tenant_id, task_id=task_id, event_id=event_id,
                action=option, note=str(body.get("note") or ""),
                actor=p.user.get("username", ""), user_id=p.user_id,
            )
            audit(request, "event_disposition", p=p, target=f"{task_id}/{event_id}",
                  detail=f"action={option}")
            label = conversations.disposition_label(option, lang)
            stored = repo.add_message(
                db, conversation_id=conv_id, tenant_id=p.tenant_id, user_id=p.user_id,
                role="assistant", kind="reply",
                text=conversations.t("disposition_done", lang, label=label),
                payload={"i18n": {
                    "zh": conversations.t("disposition_done", "zh", label=label),
                    "en": conversations.t("disposition_done", "en", label=label),
                }, "disposition": disp},
            )
            return lang_response(request, {"ok": True, "disposition": disp, "message": {
                "id": stored["id"], "role": "assistant", "kind": "reply",
                "created_at": stored["created_at"], "text": stored["text"],
                "payload": stored["payload"],
            }}, p)
        if option == "export":
            task = repo.get_task(db, p.tenant_id, task_id, p.user_id)
            if not task:
                raise ApiError("not_found", 404, lang)
            return lang_response(request, {"ok": True, "action": "download",
                                           "href": f"/api/tasks/{task_id}/export/evidence"}, p)
        if option in ("upload_video", "browse_library"):
            return lang_response(request, {"ok": True, "action": option}, p)
        raise ApiError("validation_failed", 400, lang, detail="option")

    # ---- 事件聚合与处置 ----------------------------------------------------
    @app.get("/api/events")
    async def list_events(request: Request):
        p = principal_of(request)
        lang = _lang(request, p)
        out = []
        for task in repo.list_tasks(db, p.tenant_id, limit=80, user_id=p.user_id):
            run_dir = _run_dir(settings, task)
            pkg = artifacts._read_json(run_dir / "player_package.json") if run_dir else None
            if not pkg:
                continue
            video = repo.video_name(db, task["video_id"])
            for ev in conversations.event_cards(db, settings, task, pkg, lang):
                ev["task_created_at"] = task["created_at"]
                ev["video_name"] = video
                ev["task_mode"] = task["mode"]
                out.append(ev)
        return lang_response(request, {"events": out, "generated_at": now_iso()}, p)

    # ---- 检索（004）--------------------------------------------------------
    @app.post("/api/search")
    async def search(request: Request):
        p = principal_of(request)
        lang = _lang(request, p)
        body = await _json_body(request)
        if not body:
            raise ApiError("validation_failed", 400, lang, detail="body")
        # 租户身份只从认证主体取；正文里出现一律拒绝，避免越权探测。
        if "tenant_id" in body or "user_id" in body:
            raise ApiError("tenant_in_body", 400, lang)
        try:
            req = SearchRequest.model_validate(body)
        except ValidationError as exc:
            detail = "; ".join(
                f"{'.'.join(str(x) for x in err.get('loc') or [])}: {err.get('msg')}"
                for err in (exc.errors()[:3])
            )
            raise ApiError("validation_failed", 400, lang, detail=detail) from exc
        try:
            result = retrieval_service.search(
                db, settings=settings, tenant_id=p.tenant_id,
                user_id=p.user_id, lang=lang, request=req,
            )
        except RetrievalError as exc:
            raise ApiError(exc.code, exc.status, lang, detail=exc.detail) from exc
        return lang_response(request, result, p)

    @app.get("/api/index/space")
    async def index_space(request: Request):
        p = principal_of(request)
        lang = _lang(request, p)
        try:
            result = retrieval_service.space_view(
                db, settings=settings, tenant_id=p.tenant_id, user_id=p.user_id,
            )
        except RetrievalError as exc:
            raise ApiError(exc.code, exc.status, lang, detail=exc.detail) from exc
        return lang_response(request, result, p)

    @app.post("/api/search/space")
    async def search_space(request: Request):
        p = principal_of(request)
        lang = _lang(request, p)
        body = await _json_body(request)
        if not body:
            raise ApiError("validation_failed", 400, lang, detail="body")
        if "tenant_id" in body or "user_id" in body:
            raise ApiError("tenant_in_body", 400, lang)
        try:
            req = SearchRequest.model_validate(body)
        except ValidationError as exc:
            detail = "; ".join(
                f"{'.'.join(str(x) for x in err.get('loc') or [])}: {err.get('msg')}"
                for err in (exc.errors()[:3])
            )
            raise ApiError("validation_failed", 400, lang, detail=detail) from exc
        try:
            result = retrieval_service.space_query(
                db, settings=settings, tenant_id=p.tenant_id,
                user_id=p.user_id, lang=lang, request=req,
            )
        except RetrievalError as exc:
            raise ApiError(exc.code, exc.status, lang, detail=exc.detail) from exc
        return lang_response(request, result, p)

    @app.get("/api/search/capabilities")
    async def search_capabilities(request: Request):
        p = principal_of(request)
        lang = _lang(request, p)
        try:
            result = retrieval_service.capabilities(
                db, settings=settings, tenant_id=p.tenant_id
            )
        except RetrievalError as exc:
            raise ApiError(exc.code, exc.status, lang, detail=exc.detail) from exc
        return lang_response(request, result, p)

    # =======================================================================
    # 029 客户版能力目录（只读、按部署形态过滤）
    # =======================================================================
    @app.get("/api/capabilities/catalog")
    async def capabilities_catalog(request: Request):
        p = principal_of(request)
        lang = _lang(request, p)
        deployment = str(request.query_params.get("deployment") or "central").strip().lower()
        if deployment not in ("central", "edge"):
            raise ApiError("validation_failed", 400, lang, detail="deployment")
        from ..capabilities.catalog import build_catalog
        from ..capabilities.registry import build_registry

        catalog = build_catalog(build_registry(settings), deployment=deployment)
        return lang_response(request, catalog, p)

    @app.get("/api/capabilities/coverage")
    async def capabilities_coverage(request: Request):
        p = principal_of(request)
        lang = _lang(request, p)
        deployment = str(request.query_params.get("deployment") or "central").strip().lower()
        if deployment not in ("central", "edge"):
            raise ApiError("validation_failed", 400, lang, detail="deployment")
        from ..capabilities.catalog import coverage
        from ..capabilities.registry import build_registry

        return lang_response(request, coverage(build_registry(settings),
                                              deployment=deployment), p)

    @app.get("/api/index/status")
    async def index_status(request: Request):
        p = principal_of(request)
        lang = _lang(request, p)
        task_id = str(request.query_params.get("task_id") or "").strip()
        if not task_id:
            raise ApiError("validation_failed", 400, lang, detail="task_id")
        try:
            result = retrieval_service.index_status(
                db, settings=settings, tenant_id=p.tenant_id,
                user_id=p.user_id, task_id=task_id,
            )
        except RetrievalError as exc:
            raise ApiError(exc.code, exc.status, lang, detail=exc.detail) from exc
        return lang_response(request, result, p)

    @app.post("/api/tasks/{task_id}/events/{event_id}/disposition")
    async def set_disposition(request: Request, task_id: str, event_id: str):
        p = principal_of(request)
        lang = _lang(request, p)
        task = repo.get_task(db, p.tenant_id, task_id, p.user_id)
        if not task:
            raise ApiError("not_found", 404, lang)
        body = await _json_body(request)
        action = str(body.get("action") or "")
        if action not in conversations.DISPOSITION_ACTIONS:
            raise ApiError("validation_failed", 400, lang, detail="action")
        run_dir = _run_dir(settings, task)
        pkg = artifacts._read_json(run_dir / "player_package.json") if run_dir else None
        valid = {e.get("event_id") for e in ((pkg or {}).get("events") or [])}
        if event_id not in valid:
            raise ApiError("not_found", 404, lang, detail="event_id")
        disp = repo.upsert_disposition(
            db, tenant_id=p.tenant_id, task_id=task_id, event_id=event_id, action=action,
            note=str(body.get("note") or ""), actor=p.user.get("username", ""), user_id=p.user_id,
        )
        audit(request, "event_disposition", p=p, target=f"{task_id}/{event_id}", detail=f"action={action}")
        return lang_response(request, {"ok": True, "disposition": disp}, p)

    @app.post("/api/tasks/{task_id}/report/append")
    async def append_report(request: Request, task_id: str):
        p = principal_of(request)
        lang = _lang(request, p)
        task = repo.get_task(db, p.tenant_id, task_id, p.user_id)
        if not task:
            raise ApiError("not_found", 404, lang)
        body = await _json_body(request)
        kind = str(body.get("kind") or "table")
        if kind != "table":
            raise ApiError("validation_failed", 400, lang, detail="kind")
        payload = body.get("payload") or {}
        if not isinstance(payload, dict) or not payload.get("rows"):
            raise ApiError("validation_failed", 400, lang, detail="payload")
        row = repo.add_report_append(
            db, tenant_id=p.tenant_id, task_id=task_id, kind=kind,
            title=str(body.get("title") or "候选事件对比"), payload=payload,
            created_by=p.user.get("username", ""),
        )
        audit(request, "report_append", p=p, target=task_id, detail=f"rows={len(payload.get('rows') or [])}")
        return lang_response(request, {"ok": True, "append": row}, p, status=201)

    @app.get("/api/tasks/{task_id}/export/evidence")
    async def export_evidence(request: Request, task_id: str):
        p = principal_of(request)
        lang = _lang(request, p)
        task = repo.get_task(db, p.tenant_id, task_id, p.user_id)
        if not task:
            raise ApiError("not_found", 404, lang)
        run_dir = _run_dir(settings, task)
        if not run_dir:
            raise ApiError("artifact_not_found", 404, lang)

        def _build() -> Path:
            fd, name = tempfile.mkstemp(prefix=f"evidence_{task_id}_", suffix=".zip")
            os.close(fd)
            out = Path(name)
            keep = ["player_package.json", "report.md", "report.html",
                    "report.zh.md", "report.zh.html", "report.en.md", "report.en.html",
                    "events.json", "run_log.json",
                    "video_annotated.mp4", "contact_sheet.jpg"]
            with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
                for relname in keep:
                    f = run_dir / relname
                    if f.is_file():
                        zf.write(f, arcname=relname)
                frames = run_dir / "frames"
                if frames.is_dir():
                    for f in sorted(frames.iterdir()):
                        if f.is_file() and f.suffix.lower() in (".jpg", ".jpeg", ".png"):
                            zf.write(f, arcname=f"frames/{f.name}")
            return out

        path = await run_in_threadpool(_build)
        audit(request, "evidence_export", p=p, target=task_id,
              detail=f"{path.stat().st_size} bytes")
        return FileResponse(
            path, media_type="application/zip",
            filename=f"panoptes_evidence_{task_id}.zip",
            background=BackgroundTask(lambda: path.unlink(missing_ok=True)),
        )

    # =======================================================================
    # 受权媒体
    # =======================================================================
    def _token_or_principal(request: Request, task_id: str, *, kind: str, name: str,
                            lang: str) -> dict:
        """短时 token 或会话二选一；两者都失败一律 404（不区分原因）。"""
        token = request.query_params.get("token") or ""
        if token:
            data = security.verify_media_token(settings.media_secret(), token)
            if (not data or data.get("k") != task_id or data.get("kind") != kind
                    or (name and data.get("n") != name)):
                raise ApiError("media_token_invalid", 404, lang)
            row = repo.get_task(db, str(data.get("t") or ""), task_id, str(data.get("u") or ""))
            if not row:
                raise ApiError("media_token_invalid", 404, lang)
            return row
        try:
            p = principal_of(request)
        except ApiError as exc:
            # 契约 §6.1：媒体面未认证与不存在同形（404），不暴露"这里有没有东西"。
            if exc.code == "unauthenticated":
                raise ApiError("not_found", 404, lang)
            raise
        row = repo.get_task(db, p.tenant_id, task_id, p.user_id)
        if not row:
            raise ApiError("not_found", 404, lang)
        return row

    def _stream_video(request: Request, row: dict, lang: str) -> Response:
        # 任务媒体行用 `video_id`；库视频行本身就用 `id`。两种入口共用同一流式实现。
        video_id = str(row.get("video_id") or row.get("id") or "")
        video = repo.get_video(db, row["tenant_id"], video_id, row["user_id"])
        if not video:
            raise ApiError("not_found", 404, lang)
        key = video.get("storage_key") or ""
        if key:
            try:
                return storage_range_response(
                    storage, key, request.headers.get("Range", ""),
                    content_type=video.get("content_type") or "video/mp4",
                    scope=(video["tenant_id"], video["user_id"]),
                )
            except StorageError as exc:
                raise ApiError("storage_object_missing" if exc.code == "not_found"
                               else "storage_unavailable", 404 if exc.code == "not_found" else 503, lang)
        path = settings.var_dir / video["rel_path"] if video.get("rel_path") else None
        if not path or not path.is_file():
            raise ApiError("not_found", 404, lang)
        return range_response(path, request.headers.get("Range", ""))

    @app.get("/api/media/{task_id}")
    async def media(request: Request, task_id: str):
        lang = _lang(request)
        row = _token_or_principal(request, task_id, kind="original", name="", lang=lang)
        return _stream_video(request, row, lang)

    @app.get("/api/media/{task_id}/frames/{name}")
    async def media_frame(request: Request, task_id: str, name: str):
        lang = _lang(request)
        row = _token_or_principal(request, task_id, kind="frame", name=name, lang=lang)
        if "/" in name or "\\" in name or name.startswith("."):
            raise ApiError("not_found", 404, lang)
        return _artifact_response(request, row, f"frames/{name}", lang)

    @app.get("/api/media/{task_id}/artifact/{name}")
    async def media_artifact(request: Request, task_id: str, name: str):
        lang = _lang(request)
        if name not in ("video_annotated.mp4", "contact_sheet.jpg"):
            raise ApiError("not_found", 404, lang)
        kind = "annotated" if name == "video_annotated.mp4" else "contact_sheet"
        row = _token_or_principal(request, task_id, kind=kind, name=name, lang=lang)
        return _artifact_response(request, row, name, lang)

    @app.post("/api/tasks/{task_id}/media-token")
    async def media_token(request: Request, task_id: str):
        """签发短时、绑定单对象单用途的媒体 token（默认 600s，最大 3600s）。"""
        p = principal_of(request)
        lang = _lang(request, p)
        row = repo.get_task(db, p.tenant_id, task_id, p.user_id)
        if not row:
            raise ApiError("not_found", 404, lang)
        body = await _json_body(request)
        kind = str(body.get("kind") or "original")
        name = str(body.get("name") or "")
        if kind not in ("original", "annotated", "contact_sheet", "frame"):
            raise ApiError("validation_failed", 400, lang, detail="kind")
        if kind == "original":
            name = ""
            video = repo.get_video(db, p.tenant_id, row["video_id"], p.user_id)
            if not video:
                raise ApiError("not_found", 404, lang)
            url = f"/api/media/{task_id}?token={{token}}"
        elif kind in ("annotated", "contact_sheet"):
            name = "video_annotated.mp4" if kind == "annotated" else "contact_sheet.jpg"
            url = f"/api/media/{task_id}/artifact/{name}?token={{token}}"
        else:
            if not name or "/" in name or "\\" in name or name.startswith("."):
                raise ApiError("validation_failed", 400, lang, detail="name")
            url = f"/api/media/{task_id}/frames/{name}?token={{token}}"
        if kind != "original":
            local = _run_dir(settings, row)
            exists = name in artifacts.manifest_of(row) or bool(local and (local / name).is_file())
            if not exists:
                raise ApiError("artifact_not_found", 404, lang)
        try:
            ttl = int(body.get("ttl_s") or 600)
        except (TypeError, ValueError):
            raise ApiError("validation_failed", 400, lang, detail="ttl_s")
        if ttl < 1 or ttl > 3600:
            raise ApiError("validation_failed", 400, lang, detail="ttl_s 必须在 1–3600 之间")
        exp = int(time.time()) + ttl
        token = security.issue_media_token(
            settings.media_secret(), tenant_id=p.tenant_id, user_id=p.user_id,
            task_id=task_id, kind=kind, name=name, exp=exp,
        )
        audit(request, "media_token_issue", p=p, target=f"{task_id}/{kind}/{name or 'original'}",
              detail=f"ttl={ttl}s")
        return lang_response(request, {
            "url": url.replace("{token}", token),
            "kind": kind,
            "expires_at": datetime.fromtimestamp(exp).astimezone().isoformat(timespec="seconds"),
            "ttl_s": ttl,
            "task_id": task_id,
        }, p, status=201)

    # =======================================================================
    # 数据面（场景包 / 可观测）
    # =======================================================================
    @app.get("/api/packs")
    async def packs(request: Request):
        p = principal_of(request)
        can_write = p.user.get("role") in ("tenant_admin", "platform_admin")
        return lang_response(request, _packs_payload(settings, db=db, tenant_id=p.tenant_id,
                                                     can_write=can_write), p)

    @app.patch("/api/packs/{pack_id}")
    async def patch_pack(request: Request, pack_id: str):
        p = principal_of(request)
        lang = _lang(request, p)
        if p.user.get("role") not in ("tenant_admin", "platform_admin"):
            raise ApiError("forbidden", 403, lang)
        body = await _json_body(request)
        enabled = body.get("enabled_types")
        if not isinstance(enabled, list) or not enabled:
            raise ApiError("validation_failed", 400, lang, detail="enabled_types 不能为空")
        try:
            import sys

            src = str(settings.repo_root / "src")
            if src not in sys.path:
                sys.path.insert(0, src)
            from panoptes.scenario import loader

            pack = loader.load(pack_id)
        except Exception as exc:
            raise ApiError("not_found", 404, lang, detail=f"{type(exc).__name__}: {exc}")
        valid = {e.id for e in pack.event_types}
        unknown = sorted(set(map(str, enabled)) - valid)
        if unknown:
            raise ApiError("validation_failed", 400, lang, detail=f"未知事件类型：{unknown}")
        repo.put_pack_override(db, tenant_id=p.tenant_id, pack=pack.id,
                               enabled_types=[str(x) for x in enabled],
                               updated_by=p.user.get("username", ""))
        audit(request, "pack_update", p=p, target=pack.id,
              detail=f"enabled_types={','.join(map(str, enabled))}")
        return lang_response(request, _packs_payload(settings, db=db, tenant_id=p.tenant_id,
                                                     can_write=True), p)

    @app.get("/api/observability")
    async def observability(request: Request):
        p = principal_of(request)
        runs = []
        for row in repo.list_tasks(db, p.tenant_id, user_id=p.user_id):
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
        return lang_response(request, {"keys": [_public_key(k) for k in repo.list_api_keys(db, p.tenant_id, p.user_id)]}, p)

    @app.post("/api/keys")
    async def create_key(request: Request):
        p = principal_of(request)
        body = await _json_body(request)
        issued = security.new_api_key()
        try:
            per_min = max(0, int(body.get("rate_limit_per_min") or 0))
        except (TypeError, ValueError):
            raise ApiError("validation_failed", 400, _lang(request, p), detail="rate_limit_per_min")
        row = repo.create_api_key(db, tenant_id=p.tenant_id, user_id=p.user_id,
                                  label=str(body.get("label") or "集成方 Key")[:120],
                                  prefix=issued.prefix, digest=issued.digest,
                                  rate_limit_per_min=per_min or settings.rate_limit_per_min)
        audit(request, "apikey_create", p=p, target=row["id"], detail=row["label"])
        # 完整密钥**仅此一次**出现在响应里（宪法 Principle VIII）
        return lang_response(request, {
            "key": issued.full, "api_key": _public_key(row),
            "notice": t_notice("askey_issued_once", _lang(request, p)),
        }, p, status=201)

    @app.delete("/api/keys/{key_id}")
    async def revoke_key(request: Request, key_id: str):
        p = principal_of(request)
        row = repo.revoke_api_key(db, p.tenant_id, key_id, p.user_id)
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

    # ---- 多模型档案（007）-------------------------------------------------
    MAX_PROFILES = 50

    def _scope_of(p: Principal, scope: str, lang: str) -> tuple[str, str]:
        scope = (scope or "user").strip()
        if scope == "system":
            if not p.is_platform_admin:
                raise ApiError("not_found", 404, lang)
            return "system", ""
        if scope != "user":
            raise ApiError("validation_failed", 400, lang, detail="scope 只支持 user / system")
        return "user", p.user_id

    def _profile_for(p: Principal, profile_id: str, lang: str) -> dict:
        row = repo.get_model_profile(db, profile_id)
        if not row:
            raise ApiError("not_found", 404, lang)
        if row.get("scope") == "system":
            if not p.is_platform_admin:
                raise ApiError("not_found", 404, lang)
        elif row.get("owner_id") != p.user_id:
            raise ApiError("not_found", 404, lang)
        return row

    def _save_profile(p: Principal, body: dict, lang: str, *, existing: dict | None = None,
                      scope: str = "user") -> dict:
        preset_id = str(body.get("preset") or (existing or {}).get("preset") or "custom")
        preset = modelconfig.PRESET_BY_ID.get(preset_id, {})
        base_url = str(body.get("base_url") or (existing or {}).get("base_url")
                       or preset.get("base_url") or "").strip()
        kind = str(body.get("kind") or preset.get("kind") or "openai")
        models = body.get("models")
        if models is None:
            models = list((existing or {}).get("models") or [m["id"] for m in preset.get("models", [])])
        if isinstance(models, str):
            models = [m.strip() for m in models.replace("\n", ",").split(",") if m.strip()]
        models = [str(m)[:120] for m in (models or [])][:200]
        fast = str(body.get("fast_model") or (existing or {}).get("fast_model") or "").strip()
        strong = str(body.get("strong_model") or (existing or {}).get("strong_model") or "").strip()
        # 自动配置：只填 URL+Key（模型列表由前端自动拉取或此处省略）时，快/强默认取
        # 列表首个模型——"输入 url 就能用"，不再要求手工指定快/强（仍可显式覆盖）。
        fast = fast or (models[0] if models else "")
        strong = strong or fast
        name = str(body.get("name") or (existing or {}).get("name")
                   or preset.get("label_zh") or preset_id).strip()[:80]

        api_key = str(body.get("api_key") or "").strip()
        if api_key:
            api_key_enc, hint = box.encrypt(api_key), mask(api_key)
        elif existing:
            api_key_enc, hint = existing.get("api_key_enc", ""), existing.get("api_key_hint", "")
        else:
            api_key_enc, hint = "", ""

        problems = []
        if not base_url:
            problems.append("base_url 必填" if lang == "zh" else "base_url is required")
        if not api_key_enc:
            problems.append("首次配置必须提供 API Key" if lang == "zh" else "an API key is required for a new profile")
        if not fast:
            problems.append("必须指定快通道模型" if lang == "zh" else "fast_model is required")
        if not strong:
            problems.append("必须指定强通道模型" if lang == "zh" else "strong_model is required")
        if problems:
            raise ApiError("model_config_invalid", 400, lang, detail="；".join(problems))
        # 056 SSRF 收口：保存即校验端点（与 resolve 使用闸同口径），不让内网/元数据 URL 入库。
        blocked = modelconfig.validate_endpoint(base_url, settings, db)
        if blocked:
            raise ApiError(blocked, 400, lang)
        for m in (fast, strong):
            if m not in models:
                models.append(m)

        owner_id = "" if scope == "system" else p.user_id
        return repo.save_model_profile(
            db, profile_id=(existing or {}).get("id", ""), scope=scope, owner_id=owner_id,
            name=name, preset=preset_id,
            label=str(body.get("label") or preset.get("label_zh") or preset_id),
            kind=kind, base_url=base_url, api_key_enc=api_key_enc, api_key_hint=hint,
            models=models, fast_model=fast, strong_model=strong,
            vision=bool(body.get("vision", True)), updated_by=p.user_id,
        )

    @app.get("/api/model/profiles")
    async def model_profiles_get(request: Request):
        p = principal_of(request)
        lang = _lang(request, p)
        scope, owner_id = _scope_of(p, request.query_params.get("scope") or "user", lang)
        profiles = repo.list_model_profiles(db, scope, owner_id)
        active = repo.get_default_model_profile(db, scope, owner_id)
        system_profile = None
        if scope == "user":
            system_profile = modelconfig.public_profile(
                repo.get_default_model_profile(db, "system", ""))
        selected = str(request.query_params.get("profile_id") or "").strip()
        resolved = modelconfig.resolve(
            db, settings, box, user_id=p.user_id, lang=lang,
            fast_default=DEFAULT_FAST_MODEL, strong_default=DEFAULT_STRONG_MODEL,
            profile_id=selected)
        return lang_response(request, {
            "scope": scope,
            "profiles": [modelconfig.public_profile(r) for r in profiles],
            "active_id": (active or {}).get("id", ""),
            "system_profile": system_profile,
            "gate": {
                "require_vision_test": True,
                "can_submit_analyze": bool(resolved.configured and resolved.vision_ok),
                "resolved": modelconfig.public_view(resolved),
            },
            "limits": {"max_profiles": MAX_PROFILES},
            "allow_user_config": bool(modelconfig.policy(db, settings).get("allow_user_config", True)),
        }, p)

    @app.post("/api/model/profiles")
    async def model_profile_create(request: Request):
        p = principal_of(request)
        lang = _lang(request, p)
        body = await _json_body(request)
        scope, _owner = _scope_of(p, str(body.get("scope") or request.query_params.get("scope") or "user"), lang)
        if scope == "user" and not modelconfig.policy(db, settings).get("allow_user_config", True):
            raise ApiError("forbidden", 403, lang)
        if scope == "user" and len(repo.list_model_profiles(db, "user", p.user_id)) >= MAX_PROFILES:
            raise ApiError("model_profile_limit", 422, lang, limit=MAX_PROFILES)
        row = _save_profile(p, body, lang, scope=scope)
        audit(request, "model_profile_create", p=p, target=row.get("id", ""),
              detail=f"{scope} {row.get('preset')} {row.get('fast_model')}/{row.get('strong_model')}")
        return lang_response(request, {
            "profile": modelconfig.public_profile(row),
            "notice": t_notice("model_profile_unverified", lang),
        }, p, status=201)

    @app.put("/api/model/profiles/{profile_id}")
    async def model_profile_update(request: Request, profile_id: str):
        p = principal_of(request)
        lang = _lang(request, p)
        existing = _profile_for(p, profile_id, lang)
        if existing.get("scope") == "user" and not modelconfig.policy(db, settings).get("allow_user_config", True):
            raise ApiError("forbidden", 403, lang)
        body = await _json_body(request)
        row = _save_profile(p, body, lang, existing=existing, scope=existing.get("scope", "user"))
        audit(request, "model_profile_update", p=p, target=profile_id,
              detail=f"{row.get('preset')} {row.get('fast_model')}/{row.get('strong_model')}")
        notice = "model_profile_tested" if modelconfig.profile_verified(row) else "model_profile_unverified"
        return lang_response(request, {"profile": modelconfig.public_profile(row),
                                       "notice": t_notice(notice, lang)}, p)

    @app.delete("/api/model/profiles/{profile_id}")
    async def model_profile_delete(request: Request, profile_id: str):
        p = principal_of(request)
        lang = _lang(request, p)
        existing = _profile_for(p, profile_id, lang)
        repo.delete_model_profile(db, existing["id"])
        audit(request, "model_profile_delete", p=p, target=profile_id,
              detail=f"{existing.get('name') or existing.get('label') or profile_id}")
        scope = existing.get("scope", "user")
        owner = "" if scope == "system" else p.user_id
        active = repo.get_default_model_profile(db, scope, owner)
        return lang_response(request, {"ok": True, "active_id": (active or {}).get("id", ""),
                                       "note": "删除默认档案后不会自动信任其它未验证档案；请先测试再激活。"
                                       if lang == "zh" else
                                       "Deleting the default profile does not auto-trust another unverified one; test one before activating."}, p)

    @app.post("/api/model/profiles/{profile_id}/test")
    async def model_profile_test(request: Request, profile_id: str):
        p = principal_of(request)
        lang = _lang(request, p)
        row = _profile_for(p, profile_id, lang)
        try:
            api_key = box.decrypt(row.get("api_key_enc", ""))
        except SecretBoxError as exc:
            raise ApiError("secret_box_error", 500, lang, detail=str(exc))
        result = await run_in_threadpool(
            modelconfig.probe_profile, row.get("base_url", ""), api_key,
            [row.get("fast_model", ""), row.get("strong_model", "")], settings=settings,
            db=db, profile_id=row["id"])
        updated = repo.mark_model_profile_tested(
            db, row["id"], vision_ok=bool(result.get("vision_ok")),
            tested_models=[m.get("model", "") for m in result.get("models", [])],
            fingerprint=modelconfig.profile_fingerprint(row),
        ) or row
        if result.get("ok"):
            result["notice"] = t_notice("model_profile_tested", lang)
        audit(request, "model_profile_test", p=p, target=profile_id,
              result="ok" if result.get("ok") else "failed",
              detail=f"{row.get('base_url')} / {row.get('fast_model')},{row.get('strong_model')}")
        return lang_response(request, {**result, "profile": modelconfig.public_profile(updated)}, p)

    @app.post("/api/model/profiles/{profile_id}/activate")
    async def model_profile_activate(request: Request, profile_id: str):
        p = principal_of(request)
        lang = _lang(request, p)
        row = _profile_for(p, profile_id, lang)
        if not modelconfig.profile_verified(row):
            raise ApiError("model_not_verified", 409, lang)
        updated = repo.set_default_model_profile(db, profile_id) or row
        audit(request, "model_profile_activate", p=p, target=profile_id,
              detail=f"{updated.get('name') or updated.get('label') or profile_id}")
        return lang_response(request, {"ok": True, "profile": modelconfig.public_profile(updated),
                                       "active_id": profile_id}, p)

    @app.get("/api/model/config")
    async def model_config_get(request: Request):
        p = principal_of(request)
        lang0 = _lang(request, p)
        resolved = modelconfig.resolve(db, settings, box, user_id=p.user_id, lang=lang0,
                                       fast_default=DEFAULT_FAST_MODEL, strong_default=DEFAULT_STRONG_MODEL)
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
            "profiles": [modelconfig.public_profile(r) for r in repo.list_model_profiles(db, "user", p.user_id)],
            "active_id": (user_row or {}).get("id", ""),
            "system_default": modelconfig.public_profile(repo.get_default_model_profile(db, "system", "")),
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
                                       fast_default=DEFAULT_FAST_MODEL, strong_default=DEFAULT_STRONG_MODEL)
        return lang_response(request, {"ok": True, "source": resolved.source}, p)

    @app.post("/api/model/test")
    async def model_test(request: Request):
        p = principal_of(request)
        lang = _lang(request, p)
        body = await _json_body(request)
        cfg = _probe_input(settings, db, box, body, lang=lang, keep=repo.get_model_config(db, "user", p.user_id),
                           fallback_user=p.user_id)
        result = await run_in_threadpool(modelconfig.probe, cfg["base_url"], cfg["api_key"],
                                         cfg["model"], settings=settings, db=db)
        result["notice"] = t_notice("model_test_costs", lang)
        audit(request, "model_test", p=p, target=cfg.get("preset", ""),
              result="ok" if result.get("ok") else "failed",
              detail=f"{cfg['base_url']} / {cfg['model']}")
        return lang_response(request, result, p)

    @app.post("/api/model/doctor")
    async def model_doctor(request: Request):
        """056 一键连接诊断：DNS→SSRF→网关凭证/可达→模型清单，逐步双语判定+处置。"""
        p = principal_of(request)
        lang = _lang(request, p)
        body = await _json_body(request)
        cfg = _probe_input(settings, db, box, body, lang=lang, keep=repo.get_model_config(db, "user", p.user_id),
                           fallback_user=p.user_id, need_model=False)
        raw_models = body.get("models")
        models = [str(m) for m in raw_models if str(m).strip()] if isinstance(raw_models, list) else []
        if not models and cfg.get("model"):
            models = [cfg["model"]]
        result = await run_in_threadpool(modelconfig.diagnose, cfg["base_url"], cfg["api_key"],
                                         models, settings, db)
        audit(request, "model_doctor", p=p, target=cfg.get("preset", ""),
              result="ok" if result.get("ok") else "failed", detail=cfg["base_url"])
        return lang_response(request, result, p)

    @app.get("/api/model/available")
    async def model_available(request: Request):
        p = principal_of(request)
        lang = _lang(request, p)
        q = dict(request.query_params)
        keep = repo.get_model_config(db, "user", p.user_id)
        # 档案表单的自动拉取：带 profile_id 时用该档案的已存密钥（编辑留空 = 沿用），
        # 鉴权与档案读写同口径（system 仅管理员，user 仅属主）。
        profile_id = str(q.get("profile_id") or "").strip()
        if profile_id:
            keep = _profile_for(p, profile_id, lang)
        cfg = _probe_input(settings, db, box, q, lang=lang, keep=keep,
                           fallback_user=p.user_id, need_model=False)
        result = await run_in_threadpool(modelconfig.list_models, cfg["base_url"],
                                         cfg["api_key"], settings=settings, db=db)
        return lang_response(request, result, p)

    @app.get("/api/model/catalog")
    async def model_catalog_get(request: Request):
        """具体模型目录（DSH 式选模型）：各可用档案 × 网关实时 /models，短缓存。"""
        from . import model_catalog
        p = principal_of(request)
        lang = _lang(request, p)
        data = await run_in_threadpool(model_catalog.catalog, db, settings, box,
                                       user_id=p.user_id, lang=lang)
        return lang_response(request, data, p)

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
            "profiles": [modelconfig.public_profile(r) for r in repo.list_model_profiles(db, "system", "")],
            "active_id": (repo.get_default_model_profile(db, "system", "") or {}).get("id", ""),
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
            info = vault.backup(settings, db, box, note=str(body.get("note") or "管理员手动备份"),
                                storage=storage)
        except OSError:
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
        # 056 US3：网关无关——按 host 匹配预设；未知网关 → custom + 空 fast/strong（不猜模型名）。
        preset_id = modelconfig.match_preset_by_host(local.base_url)
        preset = modelconfig.PRESET_BY_ID.get(preset_id, {})
        pm = preset.get("models", [])
        models = [m["id"] for m in pm]
        fast = next((m["id"] for m in pm if m.get("tier") == "fast"), "")
        strong = next((m["id"] for m in pm if m.get("tier") == "strong"), "")
        row = repo.upsert_model_config(
            db, scope="system", owner_id="", preset=preset_id,
            label=preset.get("label_zh", "自定义网关"),
            kind="openai", base_url=local.base_url, api_key_enc=box.encrypt(local.api_key),
            api_key_hint=mask(local.api_key), models=models,
            fast_model=fast, strong_model=strong,
            updated_by=p.user_id,
        )
        audit(request, "model_config_import_local", p=p, target=row["id"],
              detail=f"source={local.preset} preset={preset_id} base_url={local.base_url}")
        note = t_notice("local_gateway_imported", lang)
        if preset_id == "custom":
            note += ("（未知网关：已建自定义档案，模型名留空，请在「模型与接入」拉取并测试。）"
                     if lang != "en" else
                     " (Unknown gateway: created a custom profile with empty model names; fetch and test in Models & Access.)")
        return lang_response(request, {
            "ok": True, "config": _masked_config(row), "note": note,
        }, p)

    @app.post("/api/admin/model/test")
    async def admin_model_test(request: Request):
        p = admin_of(request)
        lang = _lang(request, p)
        body = await _json_body(request)
        cfg = _probe_input(settings, db, box, body, lang=lang, keep=repo.get_model_config(db, "system"))
        result = await run_in_threadpool(modelconfig.probe, cfg["base_url"], cfg["api_key"],
                                         cfg["model"], settings=settings, db=db)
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
        # 056 US4：每用户配额键（非负整数，0=不限）
        for key in ("storage_quota_bytes", "max_running_tasks"):
            if key in body and body[key] is not None and body[key] != "":
                try:
                    val = int(body[key])
                except (TypeError, ValueError):
                    raise ApiError("validation_failed", 400, lang, detail=f"{key} 须为整数")
                if val < 0:
                    raise ApiError("validation_failed", 400, lang, detail=f"{key} 不能为负")
                patch[key] = val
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

    # ---- 游客一次性令牌（007）---------------------------------------------
    def _guest_status(row: dict) -> str:
        if row.get("revoked_at"):
            return "revoked"
        if row.get("used_at"):
            return "used"
        try:
            if datetime.fromisoformat(str(row.get("expires_at") or "")) <= datetime.now().astimezone():
                return "expired"
        except ValueError:
            return "expired"
        return "active"

    def _public_guest(row: dict, *, login_url: str = "") -> dict:
        return {
            "id": row.get("id", ""), "label": row.get("label", ""),
            "username": row.get("username", ""), "tenant_id": row.get("tenant_id", ""),
            "tenant_name": row.get("tenant_name", ""),
            "created_by": row.get("created_by", ""), "created_at": row.get("created_at", ""),
            "expires_at": row.get("expires_at", ""), "used_at": row.get("used_at"),
            "revoked_at": row.get("revoked_at"), "status": _guest_status(row),
            "login_url": login_url,
        }

    @app.get("/api/admin/guest-tokens")
    async def admin_guest_tokens(request: Request):
        p = admin_of(request)
        return lang_response(request, {
            "tokens": [_public_guest(r) for r in repo.list_guest_tokens(db)],
            "note": "游客令牌只存哈希，完整值仅签发时出现一次；每枚令牌对应独立工作区。",
        }, p)

    @app.post("/api/admin/guest-tokens")
    async def admin_guest_token_create(request: Request):
        p = admin_of(request)
        lang = _lang(request, p)
        body = await _json_body(request)
        label = str(body.get("label") or "").strip()[:80] or "访客"
        try:
            ttl_hours = int(body.get("ttl_hours") or 24)
        except (TypeError, ValueError):
            raise ApiError("guest_token_ttl_invalid", 400, lang)
        if ttl_hours < 1 or ttl_hours > 168:
            raise ApiError("guest_token_ttl_invalid", 400, lang)
        suffix = secrets.token_hex(4)
        tenant = repo.create_tenant(db, f"游客工作区 · {label} · {suffix}", default_lang=lang)
        username = f"guest_{suffix}"
        user = repo.create_user(
            db, tenant_id=tenant["id"], username=username,
            password=secrets.token_urlsafe(24), display_name=label,
            role="member", lang=lang,
        )
        full = f"pg_{secrets.token_urlsafe(32)}"
        expires = (datetime.now().astimezone() + timedelta(hours=ttl_hours)).isoformat(timespec="seconds")
        row = repo.create_guest_token(
            db, token_hash=security.hash_api_key(full), label=label,
            tenant_id=tenant["id"], user_id=user["id"], created_by=p.user["username"],
            expires_at=expires,
        )
        login_url = f"/web/login.html?guest={full}"
        audit(request, "guest_token_issue", p=p, target=row["id"],
              detail=f"label={label} ttl={ttl_hours}h tenant={tenant['id']}")
        return lang_response(request, ({
            "ok": True, "token": full, "login_url": login_url,
            "guest": _public_guest(row, login_url=login_url),
            "notice": t_notice("guest_token_issued_once", lang),
        }), p, status=201)

    @app.post("/api/admin/guest-tokens/{token_id}/revoke")
    async def admin_guest_token_revoke(request: Request, token_id: str):
        p = admin_of(request)
        lang = _lang(request, p)
        row = repo.revoke_guest_token(db, token_id)
        if not row:
            raise ApiError("not_found", 404, lang)
        audit(request, "guest_token_revoke", p=p, target=token_id,
              detail=row.get("label") or "")
        return lang_response(request, {"ok": True, "guest": _public_guest(row)}, p)

    # ---- 邀请凭证（056 US4 / FR-023）----------------------------------------
    def _invite_status(row: dict) -> str:
        if row.get("revoked_at"):
            return "revoked"
        if row.get("used_at"):
            return "used"
        exp = row.get("expires_at")
        if exp:
            try:
                if datetime.fromisoformat(str(exp)) <= datetime.now().astimezone():
                    return "expired"
            except ValueError:
                return "expired"
        return "active"

    def _public_invite(row: dict) -> dict:
        return {
            "id": row.get("id", ""), "label": row.get("label", ""),
            "tenant_id": row.get("tenant_id", ""), "role": row.get("role", "member"),
            "created_by": row.get("created_by", ""), "created_at": row.get("created_at", ""),
            "expires_at": row.get("expires_at"), "used_at": row.get("used_at"),
            "revoked_at": row.get("revoked_at"), "redeemed_user_id": row.get("redeemed_user_id"),
            "status": _invite_status(row),
        }

    @app.get("/api/admin/invites")
    async def admin_invites(request: Request):
        p = admin_of(request)
        return lang_response(request, {
            "invites": [_public_invite(r) for r in repo.list_invites(db)],
            "note": "邀请凭证只存哈希，完整令牌仅签发时出现一次；只能成功兑换一次。",
        }, p)

    @app.post("/api/admin/invites")
    async def admin_invite_create(request: Request):
        p = admin_of(request)
        lang = _lang(request, p)
        body = await _json_body(request)
        tenant_id = str(body.get("tenant_id") or p.tenant_id)
        tenant = repo.get_tenant(db, tenant_id)
        if not tenant:
            raise ApiError("tenant_missing", 404, lang)
        role = str(body.get("role") or "member")
        if role not in ("member", "tenant_admin"):
            raise ApiError("validation_failed", 400, lang,
                           detail="role 取值非法（邀请不可授予 platform_admin）")
        label = str(body.get("label") or "").strip()[:80]
        try:
            ttl_hours = int(body.get("expires_hours") or 24)
        except (TypeError, ValueError):
            raise ApiError("guest_token_ttl_invalid", 400, lang)
        if ttl_hours < 1 or ttl_hours > 168:
            raise ApiError("guest_token_ttl_invalid", 400, lang)
        full = f"inv_{secrets.token_urlsafe(32)}"
        expires = (datetime.now().astimezone() + timedelta(hours=ttl_hours)).isoformat(timespec="seconds")
        row = repo.create_invite(db, token_hash=security.hash_api_key(full), tenant_id=tenant_id,
                                 role=role, label=label, created_by=p.user["username"],
                                 expires_at=expires)
        audit(request, "invite_issue", p=p, target=row["id"],
              detail=f"role={role} ttl={ttl_hours}h tenant={tenant_id}")
        return lang_response(request, {
            "ok": True, "token": full, "invite": _public_invite(row),
            "notice": t_notice("invite_issued_once", lang),
        }, p, status=201)

    @app.post("/api/admin/invites/{invite_id}/revoke")
    async def admin_invite_revoke(request: Request, invite_id: str):
        p = admin_of(request)
        lang = _lang(request, p)
        row = repo.revoke_invite(db, invite_id)
        if not row:
            raise ApiError("not_found", 404, lang)
        audit(request, "invite_revoke", p=p, target=invite_id, detail=row.get("label") or "")
        return lang_response(request, {"ok": True, "invite": _public_invite(row)}, p)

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
        for key in ("name", "default_lang", "call_quota", "enabled", "max_running_tasks",
                    "retention_days", "video_retention_days"):
            if key in body and body[key] is not None and body[key] != "":
                patch[key] = body[key]
        for numeric, low, high in (("call_quota", 0, None), ("max_running_tasks", 0, 100),
                                   ("retention_days", 0, 3650), ("video_retention_days", 0, 3650)):
            if numeric in patch:
                try:
                    value = int(patch[numeric])
                    if value < low or (high is not None and value > high):
                        raise ValueError
                    patch[numeric] = value
                except (TypeError, ValueError):
                    hint = ("0 = 不限" if numeric in ("call_quota", "max_running_tasks")
                            else "0 = 不自动清理")
                    raise ApiError("validation_failed", 400, lang,
                                   detail=f"{numeric} 必须是非负整数（{hint}）")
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
                   "default_lang", "max_upload_mb", "task_concurrency",
                   "rate_limit_per_min", "rate_limit_burst", "tenant_concurrency",
                   "retention_days", "video_retention_days", "model_url_allowed_hosts",
                   "model_catalog_meta"}
        patch = {k: v for k, v in (body or {}).items() if k in allowed}
        if not patch:
            raise ApiError("settings_invalid", 400, lang, detail="没有可识别的设置项")
        if "model_catalog_meta" in patch:
            # 具体模型显示元数据覆盖（JSON 对象）：数据驱动，加模型/改显示名不改代码。
            raw = patch["model_catalog_meta"]
            try:
                data = json.loads(raw) if isinstance(raw, str) else raw
                if not isinstance(data, dict) or not all(isinstance(v, dict) for v in data.values()):
                    raise ValueError("model_catalog_meta must be a JSON object of objects")
                patch["model_catalog_meta"] = json.dumps(data, ensure_ascii=False)
            except (ValueError, TypeError) as exc:
                raise ApiError("settings_invalid", 422, lang, detail=str(exc))
        if "model_url_allowed_hosts" in patch:
            # 056 US3：白名单 UI 可配，免重启生效（validate_endpoint 每调用读 DB）。
            try:
                patch["model_url_allowed_hosts"] = modelconfig.normalize_allowed_hosts(
                    patch["model_url_allowed_hosts"])
            except ValueError as exc:
                raise ApiError("invalid_allowed_hosts", 422, lang, detail=str(exc))
        if "default_lang" in patch and patch["default_lang"] not in ("zh", "en"):
            raise ApiError("settings_invalid", 400, lang, detail="default_lang 只支持 zh / en")
        for numeric, low in (("max_upload_mb", 1), ("task_concurrency", 1),
                             ("rate_limit_per_min", 1), ("rate_limit_burst", 1),
                             ("tenant_concurrency", 1),
                             ("retention_days", 0), ("video_retention_days", 0)):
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
    # 011 统一 Agent 入口（意图/计划/证据/运行记录/能力清单）
    # =======================================================================
    mount_agent_api(
        app, settings=settings, db=db, box=box, principal_of=principal_of,
        lang_response=lang_response, lang_of=_lang, audit=audit, api_error=ApiError,
        submit_task=_submit_task_core, run_in_threadpool=run_in_threadpool,
    )

    # 032 勘查循环（估算 / 受理 / 查询 / 取答案 / 取消）
    mount_investigations_api(
        app, settings=settings, db=db, principal_of=principal_of,
        lang_response=lang_response, lang_of=_lang, audit=audit, api_error=ApiError,
        box=box,
    )

    # 055 US4 区域元数据（相机组 / 拓扑 / 时钟标定 / 墙钟时间线 / 案卷只读）
    from .regions_api import mount_regions_api

    mount_regions_api(
        app, settings=settings, db=db, principal_of=principal_of,
        lang_response=lang_response, lang_of=_lang, audit=audit, api_error=ApiError,
    )

    from .capabilities_api import mount_capabilities_api

    mount_capabilities_api(
        app, principal_of=principal_of, lang_response=lang_response,
        lang_of=_lang, api_error=ApiError,
    )

    # 运行时翻译（兜底通道：双语主路径是"产物层原生双语"）
    from .translate_api import mount_translate_api

    mount_translate_api(
        app, settings=settings, db=db, box=box, principal_of=principal_of,
        lang_response=lang_response, lang_of=_lang, api_error=ApiError,
        audit=audit, run_in_threadpool=run_in_threadpool,
    )

    # 043 独立评测（默认真实执行 BLOCKED；只接受显式离线假执行）
    mount_evaluation_api(
        app, settings=settings, db=db, principal_of=principal_of,
        lang_response=lang_response, lang_of=_lang, audit=audit, api_error=ApiError,
    )

    # 030 场景 Playbook（读接口 / validate / dry-run；写接口未实现）
    mount_playbooks_api(
        app, settings=settings, db=db, principal_of=principal_of,
        lang_response=lang_response, lang_of=_lang, audit=audit, api_error=ApiError,
    )

    # 033 BUILD 目录（只读：覆盖与质量；不触发 BUILD）
    mount_catalog_api(
        app, settings=settings, db=db, principal_of=principal_of,
        lang_response=lang_response, lang_of=_lang, api_error=ApiError,
    )

    # 040 电影叙事索引（提交 BUILD / 查询索引 / 取消）
    mount_film_api(
        app, settings=settings, db=db, principal_of=principal_of,
        lang_response=lang_response, lang_of=_lang, audit=audit, api_error=ApiError,
    )

    # =======================================================================
    # 静态站点（前台）
    # =======================================================================
    web_dir = settings.repo_root / "web"
    docs_dir = settings.repo_root / "docs"
    if web_dir.is_dir():
        app.mount("/web", SafeStaticFiles(directory=str(web_dir), html=True), name="web")
    # 内部方案/审计文档不是产品面；默认不挂载，需要时显式打开。
    if docs_dir.is_dir() and settings.expose_internal_docs:
        app.mount("/docs", StaticFiles(directory=str(docs_dir)), name="docs")

    @app.get("/")
    async def root():
        return RedirectResponse("/web/index.html")

    @app.on_event("startup")
    async def _resume_reasoning_runs():
        """Resume only persisted non-terminal runs; completed snapshots are never replayed."""
        from ..agent.reasoning import execution

        app.state.reasoning_jobs = set()
        # 056 US5：多副本仅 leader 副本恢复 pending run，非 leader 诚实跳过（防重复恢复）。
        if not settings.resume_leader:
            return
        for item in execution.pending_runs(db):
            job = asyncio.create_task(asyncio.to_thread(
                execution.execute, db, settings, box, tenant_id=item["tenant_id"],
                user_id=item["user_id"], run_id=item["run_id"]))
            app.state.reasoning_jobs.add(job)
            job.add_done_callback(app.state.reasoning_jobs.discard)

    @app.on_event("shutdown")
    async def _shutdown():
        for job in list(getattr(app.state, "reasoning_jobs", set())):
            if not job.done():
                job.cancel()
        app.state.runner.shutdown()
        clear_runner()
        app.state.agent_runtime.shutdown()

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
    public = {key: value for key, value in exc.details.items()
              if key not in ("retry_after", "detail", "detail_zh", "detail_en")}
    if public:
        # 结构化缺口（capability_gap 的 alternatives 等）必须可读，不能只剩一句文案。
        payload["error"]["details"] = public
    if exc.details.get("detail_zh"):
        payload["error"]["detail_zh"] = redact(str(exc.details["detail_zh"]))[:600]
    if exc.details.get("detail_en"):
        payload["error"]["detail_en"] = redact(str(exc.details["detail_en"]))[:600]
    headers = {"X-Request-Id": request_id}
    if exc.details.get("retry_after"):
        headers["Retry-After"] = str(int(exc.details["retry_after"]))
    return JSONResponse(payload, status_code=exc.status, headers=headers)


async def _json_body(request: Request) -> dict:
    try:
        raw = await request.body()
        if not raw:
            return {}
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def _client_ip(request: Request, settings: PlatformSettings) -> str:
    """真实客户端 IP：只在显式信任反代时读取 X-Forwarded-For。

    直连部署如果无条件信任该头，任何人都能伪造来源绕过登录限流；compose 的 Caddy
    会设置 `PANOPTES_TRUST_PROXY_HEADERS=1`。
    """
    if settings.trust_proxy_headers:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            # 056 LOW 收口：取**最右**一跳（受信反代追加的连接 IP），而非最左项——
            # 多级代理/CDN 下最左项可被客户端伪造以轮换绕过登录/注册 IP 桶。
            # 口径：单个受信反代（Caddy/ELB）追加真实连接 IP；如前置多级代理需按
            # 可信跳数另行配置（此处不无条件信任整条链）。
            return forwarded.split(",")[-1].strip()[:64]
    return (request.client.host if request.client else "") or ""


def _request_is_https(request: Request, settings: PlatformSettings) -> bool:
    if settings.trust_proxy_headers:
        proto = request.headers.get("x-forwarded-proto", "")
        if proto:
            return proto.split(",", 1)[0].strip().lower() == "https"
    return request.url.scheme == "https"


def _username_problem(username: str) -> str:
    """账号规则：3–64 位，只允许字母/数字/`_ . - @`。

    允许 `@` 是刻意的：用户名与邮箱都可以作为账号（同一标识用于登录与审计）。
    007 起注册只要求用户名+密码，不再把邮箱设为必填；`@` 仍被接受，
    但空格、斜杠、引号等会污染用户名/审计日志的字符一律拒绝。
    """
    import re

    if not re.fullmatch(r"[A-Za-z0-9_.@\-]{3,64}", username or ""):
        return "validation_failed"
    return ""


def _cookie_secure(request: Request, settings: PlatformSettings) -> bool:
    mode = (settings.cookie_secure or "auto").strip().lower()
    if mode == "always":
        return True
    if mode == "never":
        return False
    return _request_is_https(request, settings)


def _set_session_cookie(resp: JSONResponse, settings: PlatformSettings, token: str,
                        *, secure: bool = False) -> None:
    """会话 Cookie：HttpOnly（防 XSS 窃取）+ SameSite=Lax（跨站写操作不携带）。

    HTTPS 下必须加 `Secure`（`auto` 会依据反代的 `X-Forwarded-Proto` 判断）；
    直连 HTTP 加 Secure 会让浏览器直接丢弃 Cookie，因此只在确认为 HTTPS 时设置。
    写操作另有一道 `X-Panoptes-Client: web` 头校验（见 `authenticate`），
    两道加起来才够用——单靠 SameSite 挡不住同站的表单型 CSRF，单靠头校验挡不住 XSS 读 Cookie。
    """
    resp.set_cookie(settings.cookie_name, token, httponly=True, samesite="lax",
                    secure=bool(secure), path="/",
                    max_age=int(settings.token_ttl_hours * 3600))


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
            "created_at", "last_login_at", "storage_quota_bytes", "max_running_tasks")}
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
            ("id", "label", "prefix", "created_at", "last_used_at", "revoked_at", "calls",
             "rate_limit_per_min")}


def _yolox_model_path(settings: PlatformSettings) -> str:
    """可用的 YOLOX 权重（绝对路径）；没有就返回空串，让受理端给出具体缺口。

    只检查平台可见的 `var/models` 与仓库内路径；实际推理在引擎子进程，路径以绝对
    路径传入，避免 `PANOPTES_VAR_DIR` 未透传时引擎找不到权重。
    """
    for candidate in (settings.var_dir / "models" / "yolox_s.onnx",
                      settings.repo_root / "var" / "models" / "yolox_s.onnx"):
        if candidate.is_file():
            return str(candidate)
    return ""


def _image_tile_count(media: dict) -> int:
    """按引擎同一套 tile 参数估算切片数（不读文件，只用已登记的尺寸）。"""
    try:
        width = int(media.get("width") or 0)
        height = int(media.get("height") or 0)
        if width <= 0 or height <= 0:
            return 0
        from ..agent.superpod.sat import SAT_OVERLAP_RATIO, SAT_TILE
        from ..geo.tiling import tile_grid

        return len(tile_grid(width, height, tile_size=SAT_TILE,
                             overlap_ratio=SAT_OVERLAP_RATIO))
    except Exception:  # noqa: BLE001 - 估算失败不能阻断受理
        return 0


def _public_video(video: dict) -> dict:
    media_meta = video.get("media_meta")
    if media_meta is None:
        raw = video.get("media_meta_json") or "{}"
        try:
            media_meta = json.loads(raw) if isinstance(raw, str) else (raw or {})
        except ValueError:
            media_meta = {}
    return {
        "id": video.get("id"), "name": video.get("name"), "size_bytes": video.get("size_bytes"),
        "duration_s": video.get("duration_s"), "fps": video.get("fps"),
        "width": video.get("width"), "height": video.get("height"),
        "n_frames": video.get("n_frames"), "created_at": video.get("created_at"),
        "task_count": video.get("task_count", 0), "notes": video.get("notes", []),
        "camera_id": video.get("camera_id", ""), "site_id": video.get("site_id", ""),
        "capture_time": video.get("capture_time", ""), "timezone": video.get("timezone", ""),
        "media_kind": video.get("media_kind") or "video",
        "media_meta": media_meta if isinstance(media_meta, dict) else {},
        "content_type": video.get("content_type", ""),
        "source_container": video.get("source_container", ""),
        "ingest_status": video.get("ingest_status", ""),
        "audio_status": video.get("audio_status", ""),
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
    # 运行中目录已存在但还没有 player_package.json：返回目录本身，让实时台账可读。
    return found or (root if root.is_dir() else None)


def _task_payload(db: Database, settings: PlatformSettings, task: dict, *, principal: Principal,
                  lang: str, light: bool = False) -> dict:
    """任务摘要 / 详情（形状与零依赖预览数据面一致；平台另给 `platform` 块）。"""
    enriched = dict(task)
    enriched["owner"] = principal.user.get("username", "")
    enriched["tenant"] = principal.tenant.get("name", "")
    progress = artifacts.progress_of(task, settings.progress_dir)
    queue_position = repo.queued_before(db, principal.tenant_id, task["id"]) if task["status"] == "queued" else 0
    run_dir = _run_dir(settings, task)
    manifest = artifacts.manifest_of(task)
    langs = artifacts.report_langs(run_dir)
    pkg = artifacts._read_json(run_dir / "player_package.json") if run_dir else None
    usage = artifacts.task_usage(enriched, run_dir)
    plan = (pkg or {}).get("plan") or progress.get("plan") or {}
    platform = artifacts.platform_block(
        enriched, progress=progress, queue_position=queue_position,
        text_lang=(pkg or {}).get("lang", ""), usage=usage,
        plan=plan, stage_usage=artifacts.stage_usage(run_dir), report_langs=langs,
    )
    if not pkg:
        # 还没有产物：**不编造**任何结论口径的数字，只如实给生命周期
        summary = {
            "id": task["id"], "source": "platform", "video": {"name": "", "uri": "", "duration_s": None},
            "scenario_pack": "", "generated_at": task["created_at"], "status": task["status"],
            "status_note": task["error"] or _default_note(task, lang),
            "layers": {},
            # 统计/监测型任务走确定性台账管线：阶段集合由进度文件决定（scan→ledger→crops→report→hud），
            # 不是 P0–P6（否则跑完的任务会显示成"七步全待执行"）。
            "stages": (artifacts.flow_stages(task.get("mode", ""), progress)
                       if artifacts.is_flow_mode(task.get("mode", ""))
                       else artifacts.progress_to_stages(platform["progress"]["stages"],
                                                         platform["progress"])),
            "events": None,
            "cost": {"calls": usage.get("calls", 0), "input_tokens": usage.get("input_tokens", 0),
                     "output_tokens": usage.get("output_tokens", 0),
                     "calls_budget": 0, "token_budget": 0,
                     "cached_windows": usage.get("cached") or 0, "degradations": 0},
            "windows": 0, "spikes": 0, "stub_generated": False,
            "has": {"package": False, "run_log": False, "events": False, "report": False,
                    "video": True, "annotated": False, "contact_sheet": False, "frames": False},
            "report_langs": langs,
            "storage_synced": bool(task.get("storage_prefix")) and bool(manifest),
            "attempts": int(task.get("attempts") or 0),
        }
        video_row = repo.video_fields(db, task["video_id"])
        if video_row:
            summary["video"] = {"name": video_row["name"], "uri": "", "duration_s": video_row["duration_s"],
                                "fps": video_row["fps"], "width": video_row["width"],
                                "height": video_row["height"], "n_frames": video_row["n_frames"]}
        detail = None if light else {
            "id": task["id"], "summary": summary, "pkg": None, "run_log": None,
            "events_payload": None,
            # 形状与"有产物"分支保持一致：md 为 None 是事实（还没有报告），
            # langs 仍据实列出盘上已有的语言版本，不按"应该有什么"编造。
            "report": {"md": None, "langs": langs, "lang": ""},
            "video_url": f"/api/media/{task['id']}",
            "generated_at": now_iso(),
            "notes": ["该任务还没有产物（排队中或运行中）；下面显示的是进度与生命周期事实。"],
        }
        return {"summary": summary, "detail": detail, "platform": platform}

    run_log = artifacts._read_json(run_dir / "run_log.json")
    summary = artifacts.summary_from_package(run_dir, pkg, run_log, lang=lang,
                                             mode=task.get("mode", ""), progress=progress)
    summary["id"] = task["id"]
    # **有产物时以 derive_stages 为准**（它带实测耗时、层映射与并行标记）；
    # 进度文件只是运行期的旁证，绝不能覆盖它——否则阶段条会丢掉耗时，
    # 且把 `"done"` 这样的字符串当对象读（实测踩到：界面静默显示成"待执行"）。
    artifacts.fill_has(summary, run_dir)
    summary["has"]["video"] = True
    # 对象清单是"对象存储里有什么"的真值；本地 scratch 可能已被清理。
    for flag, artifact_name in (("report", "report.md"), ("events", "events.json"),
                                ("annotated", "video_annotated.mp4"),
                                ("contact_sheet", "contact_sheet.jpg"),
                                ("run_log", "run_log.json")):
        if artifact_name in manifest:
            summary["has"][flag] = True
    if any(k.startswith("frames/") for k in manifest):
        summary["has"]["frames"] = True
    summary["report_langs"] = langs
    summary["storage_synced"] = bool(task.get("storage_prefix")) and bool(manifest)
    summary["attempts"] = int(task.get("attempts") or 0)
    if task["status"] == "failed" and not summary["has"]["package"]:
        summary["status"] = "failed"
    if task["status"] in ("queued", "running"):
        summary["status_note"] = _default_note(task, lang)

    if light:
        return {"summary": summary, "detail": None, "platform": platform}

    report_md = None
    report_lang = ""
    if run_dir:
        # 产物一次跑出中英两版（report.zh.md / report.en.md）；界面语言决定读哪一版，
        # 缺失时回退产物语言版（report.md）。**不翻译**：译文只作兜底，见 /api/translate。
        artifact_lang = str((pkg or {}).get("lang") or "")
        candidates = [run_dir / f"report.{lang}.md"]
        if artifact_lang and artifact_lang != lang:
            candidates.append(run_dir / f"report.{artifact_lang}.md")
        candidates.append(run_dir / "report.md")
        for cand in candidates:
            if not cand.is_file():
                continue
            report_md = cand.read_text(encoding="utf-8", errors="replace")
            report_lang = cand.stem.replace("report.", "") if cand.name != "report.md" else artifact_lang
            break
    notes: list[str] = []
    if not report_md:
        notes.append("本产物没有报告文件（扫描分析只产出观影包）；报告页会说明这一点。")
    detail = {
        "id": task["id"], "summary": summary, "pkg": pkg, "run_log": run_log,
        "events_payload": artifacts._read_json(run_dir / "events.json"),
        "report": {"md": report_md, "langs": langs, "lang": report_lang},
        "video_url": f"/api/media/{task['id']}",
        "generated_at": now_iso(), "notes": notes,
        # 处置结论与报告追加块是**平台数据**（引擎产物里没有），单独并列给出
        "dispositions": repo.list_dispositions(db, principal.tenant_id, task["id"]),
        "report_additions": repo.list_report_appends(db, principal.tenant_id, task["id"]),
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


def _packs_payload(settings: PlatformSettings, *, db: Database | None = None,
                   tenant_id: str = "", can_write: bool = False) -> dict:
    """场景包一览（真值来自引擎的 pack 定义，不在前端复制）——与预览数据面同形状。

    `enabled_types` 是**租户级覆盖**：不改引擎常量，只决定这个租户的新任务纳入哪些事件类型。
    参数仍然只读：引擎 schema 没有声明范围/单位的字段，界面就不编造。
    """
    try:
        import sys

        src = str(settings.repo_root / "src")
        if src not in sys.path:
            sys.path.insert(0, src)
        from panoptes.scenario import loader

        out = []
        for name in loader.available():
            p = loader.load(name)
            ov = repo.get_pack_override(db, tenant_id, p.id) if db and tenant_id else None
            enabled = set(ov["enabled_types"]) if ov else {e.id for e in p.event_types}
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
                     "severity": e.severity, "core_type": e.resolved_core_type, "label": e.label,
                     "enabled": e.id in enabled}
                    for e in p.event_types
                ],
                "enabled_types": sorted(enabled),
                "has_override": bool(ov),
                "override_meta": ({"updated_at": ov.get("updated_at", ""),
                                   "updated_by": ov.get("updated_by", "")} if ov else None),
                "free_signals": [{"id": s.id, "kind": s.kind, "params": s.params} for s in p.free_signals],
                "measure_criteria": {"gap_zero_tol": p.measure_criteria.gap_zero_tol,
                                     "shrink_ratio": p.measure_criteria.shrink_ratio},
                "params": [
                    {"key": k, "value": v, "unit": "", "editable": False, "source": "engine threshold"}
                    for k, v in sorted((p.thresholds or {}).items())
                ] + [
                    {"key": "measure.gap_zero_tol", "value": p.measure_criteria.gap_zero_tol,
                     "unit": "px", "editable": False, "source": "measure criteria"},
                    {"key": "measure.shrink_ratio", "value": p.measure_criteria.shrink_ratio,
                     "unit": "", "editable": False, "source": "measure criteria"},
                ],
            })
        audit_rows = repo.list_audit(db, tenant_id, limit=20, action="pack_update") if db and tenant_id else []
        return {
            "packs": out,
            "can_write": can_write,
            "audit": [{"ts": a["ts"], "actor": a["actor"], "detail": a["detail"]} for a in audit_rows],
            "notes": [
                "场景包定义来自引擎（panoptes.scenario.loader）；参数只读，事件类型启停按租户保存。",
                "启停只影响**新提交**的任务；进行中的任务仍用提交时的包配置。",
            ],
        }
    except Exception as exc:
        return {"packs": [], "can_write": can_write, "audit": [],
                "notes": [f"引擎不可用，读不到场景包：{type(exc).__name__}: {exc}"]}


def messages_coverage() -> dict:
    """供测试与健康检查用的双语完备度。"""
    return messages_audit()

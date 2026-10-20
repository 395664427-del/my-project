"""平台运行配置（003）。

**所有可调参数都从环境变量来**（FR-046：改阈值不改代码）。此处只给"本地开发可用"的默认值。
凭证类只经环境变量注入内存（FR-045），本模块**不读取任何凭证文件**——本机 CLI 网关的读取
仍收拢在引擎的 `panoptes.llm.credentials` 单点里（管理员在页面上点「读取本机配置」时才走那条路）。
"""

from __future__ import annotations

import base64
import os
import secrets
import sys
from dataclasses import dataclass, field
from pathlib import Path


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "") or default)
    except ValueError:
        return default


def repo_root() -> Path:
    """仓库根（`src/panoptes/platform/config.py` 往上四级）。"""
    return Path(__file__).resolve().parents[3]


@dataclass
class PlatformSettings:
    """平台进程的全部运行参数。"""

    repo_root: Path = field(default_factory=repo_root)
    var_dir: Path = field(default_factory=lambda: Path(os.environ.get("PANOPTES_VAR_DIR") or (repo_root() / "var")))

    # -- 服务 --
    host: str = field(default_factory=lambda: os.environ.get("PANOPTES_HOST", "127.0.0.1"))
    port: int = field(default_factory=lambda: _env_int("PANOPTES_PORT", 18898))

    # -- 关系库（003 收口）：默认 SQLite（开发/测试）；compose 走 PostgreSQL --
    #: `postgresql://user:pass@host:5432/db`；空 = `var/platform.db`（SQLite WAL）。
    db_url: str = field(default_factory=lambda: os.environ.get("PANOPTES_DB_URL", "").strip())

    # -- 对象存储（003 收口）：local（开发/测试）| s3（MinIO/S3/OSS）--
    storage_backend: str = field(default_factory=lambda: os.environ.get("PANOPTES_STORAGE_BACKEND", "local").strip().lower())
    s3_endpoint: str = field(default_factory=lambda: os.environ.get("PANOPTES_S3_ENDPOINT", "").strip())
    s3_bucket: str = field(default_factory=lambda: os.environ.get("PANOPTES_S3_BUCKET", "panoptes").strip())
    s3_access_key: str = field(default_factory=lambda: os.environ.get("PANOPTES_S3_ACCESS_KEY", "").strip())
    s3_secret_key: str = field(default_factory=lambda: os.environ.get("PANOPTES_S3_SECRET_KEY", "").strip())
    s3_region: str = field(default_factory=lambda: os.environ.get("PANOPTES_S3_REGION", "us-east-1").strip())
    s3_secure: bool = field(default_factory=lambda: _env_bool("PANOPTES_S3_SECURE", False))
    s3_path_style: bool = field(default_factory=lambda: _env_bool("PANOPTES_S3_PATH_STYLE", True))

    # -- 限流 / 并发 / 保留（FR-046：全部环境变量可调）--
    rate_limit_per_min: int = field(default_factory=lambda: max(1, _env_int("PANOPTES_RATE_LIMIT_PER_MIN", 60)))
    rate_limit_burst: int = field(default_factory=lambda: max(1, _env_int("PANOPTES_RATE_LIMIT_BURST", 10)))
    #: 多 API 副本共享令牌桶；空 = 进程内内存（单副本）。compose 默认接 Redis。
    redis_url: str = field(default_factory=lambda: os.environ.get("PANOPTES_REDIS_URL", "").strip())
    tenant_concurrency: int = field(default_factory=lambda: max(1, _env_int("PANOPTES_TENANT_CONCURRENCY", 2)))
    #: 0 = 不自动清理（保持现有行为）；正数 = 终态任务保留天数
    retention_days: int = field(default_factory=lambda: max(0, _env_int("PANOPTES_RETENTION_DAYS", 0)))
    video_retention_days: int = field(default_factory=lambda: max(0, _env_int("PANOPTES_VIDEO_RETENTION_DAYS", 0)))

    # -- 执行模式：1 = 进程内 worker（开发）；0 = 独立 worker 进程（compose）--
    embedded_worker: bool = field(default_factory=lambda: _env_bool("PANOPTES_EMBEDDED_WORKER", True))
    #: 任务结束后是否保留本地 scratch（对象存储成为真值后可由 GC 清理）
    keep_local_artifacts: bool = field(default_factory=lambda: _env_bool("PANOPTES_KEEP_LOCAL_ARTIFACTS", True))

    # -- 令牌 / 会话 Cookie --
    token_ttl_hours: int = field(default_factory=lambda: _env_int("PANOPTES_TOKEN_TTL_HOURS", 72))
    cookie_name: str = "panoptes_session"
    #: auto = 请求是 HTTPS（含反代 X-Forwarded-Proto）时加 Secure；always/never 供特殊部署强制。
    cookie_secure: str = field(default_factory=lambda: (os.environ.get(
        "PANOPTES_COOKIE_SECURE", "auto").strip().lower() or "auto"))

    # -- 登录暴力破解防护 --
    #: 同一 IP 每分钟最多尝试次数（令牌桶，先于口令校验）。
    login_rate_per_min: int = field(default_factory=lambda: max(1, _env_int(
        "PANOPTES_LOGIN_RATE_PER_MIN", 20)))
    login_rate_burst: int = field(default_factory=lambda: max(1, _env_int(
        "PANOPTES_LOGIN_RATE_BURST", 10)))
    #: 同一账号在窗口内的失败次数上限；达到后即使口令正确也暂时拒绝（DB 审计计数，跨进程有效）。
    login_max_failures: int = field(default_factory=lambda: max(1, _env_int(
        "PANOPTES_LOGIN_MAX_FAILURES", 8)))
    login_window_s: int = field(default_factory=lambda: max(60, _env_int(
        "PANOPTES_LOGIN_WINDOW_S", 900)))

    # -- 模型端点安全 --
    #: 生产必须为 0：只允许 HTTPS 模型端点（自签名内网网关可显式打开）。
    allow_insecure_model_urls: bool = field(default_factory=lambda: _env_bool(
        "PANOPTES_ALLOW_INSECURE_MODEL_URLS", True))
    #: 生产必须为 0：拒绝指向 localhost/私网/链路本地的模型端点（SSRF 防护）。
    allow_local_model_urls: bool = field(default_factory=lambda: _env_bool(
        "PANOPTES_ALLOW_LOCAL_MODEL_URLS", True))
    #: 逗号分隔的域名后缀白名单；为空 = 允许任意公网域名（仍做私网/IP 检查）。
    model_url_allowed_hosts: str = field(default_factory=lambda: os.environ.get(
        "PANOPTES_MODEL_URL_ALLOWED_HOSTS", "").strip())

    # -- 运行时环境标识（production 会启用默认口令/不安全配置的 fail-fast）--
    environment: str = field(default_factory=lambda: (os.environ.get(
        "PANOPTES_ENV", "development").strip().lower() or "development"))
    #: 只有确认请求来自可信反代（compose 的 Caddy）时才信任 X-Forwarded-For/Proto；
    #: 直连暴露时打开它会让客户端伪造来源 IP/协议。
    trust_proxy_headers: bool = field(default_factory=lambda: _env_bool(
        "PANOPTES_TRUST_PROXY_HEADERS", False))
    #: 是否公开 `/docs` 内部文档；默认关闭，生产只保留 OpenAPI（`/api/docs`）。
    expose_internal_docs: bool = field(default_factory=lambda: _env_bool(
        "PANOPTES_EXPOSE_INTERNAL_DOCS", False))

    # -- 上传与执行 --
    max_upload_mb: int = field(default_factory=lambda: _env_int("PANOPTES_MAX_UPLOAD_MB", 512))
    task_concurrency: int = field(default_factory=lambda: max(1, _env_int("PANOPTES_TASK_CONCURRENCY", 1)))
    engine_timeout_s: int = field(default_factory=lambda: _env_int("PANOPTES_ENGINE_TIMEOUT_S", 3600))

    # -- 模型策略（FR-046；管理员页可改，改在库里，这里的值是"库中无记录时的初始值"）--
    allow_user_config: bool = field(default_factory=lambda: _env_bool("PANOPTES_ALLOW_USER_CONFIG", True))
    allow_system_models: bool = field(default_factory=lambda: _env_bool("PANOPTES_ALLOW_SYSTEM_MODELS", True))
    allow_local_gateway: bool = field(default_factory=lambda: _env_bool("PANOPTES_ALLOW_LOCAL_GATEWAY", True))

    # -- 平台网关（可选；仅经环境变量注入，不落库）--
    gateway_base_url: str = field(default_factory=lambda: os.environ.get("PANOPTES_GATEWAY_BASE_URL", "").strip())
    gateway_api_key: str = field(default_factory=lambda: os.environ.get("PANOPTES_GATEWAY_API_KEY", "").strip())

    # -- openjiuwen ReAct 对话运行时 --
    # auto = SDK 可用就走 ReAct，不可用如实回退单次回答；off = 完全关闭（测试/离线部署）。
    agent_runtime: str = field(default_factory=lambda: os.environ.get(
        "PANOPTES_AGENT_RUNTIME", "auto").strip().lower() or "auto")
    agent_max_iterations: int = field(default_factory=lambda: max(1, _env_int(
        "PANOPTES_AGENT_MAX_ITERATIONS", 6)))
    agent_timeout_s: int = field(default_factory=lambda: max(5, _env_int(
        "PANOPTES_AGENT_TIMEOUT_S", 40)))
    agent_concurrency: int = field(default_factory=lambda: max(1, _env_int(
        "PANOPTES_AGENT_CONCURRENCY", 2)))
    #: 默认校验模型网关 TLS 证书；仅在明确的自签名内网网关场景下才允许关闭。
    agent_verify_ssl: bool = field(default_factory=lambda: _env_bool(
        "PANOPTES_AGENT_VERIFY_SSL", True))

    # -- 引导管理员 --
    #: 用户名/口令默认值**仅用于本机首次引导**；生产部署必须用环境变量覆盖。
    #: 库中已存在该用户后，这两个值不再有任何作用（不会重置口令）。
    bootstrap_admin: str = field(default_factory=lambda: os.environ.get("PANOPTES_ADMIN_USER", "jamespang"))
    bootstrap_password: str = field(default_factory=lambda: os.environ.get("PANOPTES_ADMIN_PASSWORD", "Nimei1234"))
    bootstrap_tenant: str = field(default_factory=lambda: os.environ.get("PANOPTES_ADMIN_TENANT", "九问百目"))

    #: 引擎解释器：默认用当前解释器（平台与引擎同一个 venv）
    engine_python: str = field(default_factory=lambda: os.environ.get("PANOPTES_ENGINE_PYTHON", sys.executable))

    default_lang: str = field(default_factory=lambda: os.environ.get("PANOPTES_DEFAULT_LANG", "zh"))

    # -- 派生路径 --
    @property
    def db_target(self) -> Path | str:
        """`Database` 的连接目标：`PANOPTES_DB_URL` 优先，否则本地 SQLite 文件。"""
        return self.db_url or self.db_path

    @property
    def db_path(self) -> Path:
        return self.var_dir / "platform.db"

    @property
    def secret_key_path(self) -> Path:
        """**凭证加密密钥**（用户/系统自配的模型 API Key 用它加密）。"""
        return self.var_dir / "secret.key"

    @property
    def jwt_key_path(self) -> Path:
        """**会话签名密钥**。

        刻意与凭证加密密钥**分开**（密钥分离）：两者混用会带来一个很难查的耦合——
        运维为了轮换凭证加密密钥而替换文件时，所有人的登录态会一起失效；
        反过来，会话密钥泄露也等于凭证泄露。分开之后各自轮换互不影响，
        而且"换凭证密钥"这件事**不会**把用户踢下线。
        """
        return self.var_dir / "jwt.key"

    @property
    def uploads_dir(self) -> Path:
        return self.var_dir / "uploads"

    @property
    def objects_dir(self) -> Path:
        """LocalStorage 的对象根（`var/objects/`；S3 模式不使用）。"""
        return self.var_dir / "objects"

    @property
    def media_key_path(self) -> Path:
        """**媒体签名密钥**（短时媒体 token 的 HMAC）。

        与会话密钥 `jwt.key`、凭证密钥 `secret.key` 三者分离：轮换任何一个都不牵连其余两个。
        媒体链接是"可撤销的短时授权"，而 JWT 是登录态、secret.key 是静态加密——
        混用会把三种泄露面焊在一起。
        """
        return self.var_dir / "media.key"

    @property
    def runs_dir(self) -> Path:
        return self.var_dir / "tasks"

    @property
    def progress_dir(self) -> Path:
        return self.var_dir / "progress"

    def ensure_dirs(self) -> None:
        for d in (self.var_dir, self.uploads_dir, self.runs_dir, self.progress_dir, self.objects_dir):
            d.mkdir(parents=True, exist_ok=True)

    def _load_or_create_key(self, path: Path) -> bytes:
        """读取/生成独立的 32 字节密钥（base64 文本、0600）。

        **为什么存 base64 文本**：密钥是随机字节，直接落盘再读回时任何"顺手 strip 一下"
        都会改变它（尾部恰好是空白字节时），导致"签发的令牌自己验不过"。
        编码成文本就没有这个歧义（实测踩到过：登录成功、下一个请求 401）。
        """
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            raw = path.read_text(encoding="ascii").strip()
            if raw:
                return base64.b64decode(raw)
        raw = secrets.token_bytes(32)
        # 先建成 0600 再写内容，避免"写完了才改权限"的窗口
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="ascii") as f:
            f.write(base64.b64encode(raw).decode("ascii"))
        return raw

    # -- 密钥 --
    def jwt_secret(self) -> bytes:
        """JWT 签名密钥：由 `var/jwt.key` 派生，不存在则生成（0600）。

        不硬编码、不进仓库：签名密钥一旦泄露，任何人都能伪造任意租户的令牌。
        """
        return self._load_or_create_key(self.jwt_key_path)

    def media_secret(self) -> bytes:
        """媒体签名密钥（`var/media.key`）。独立于 jwt/secret 两把密钥。"""
        return self._load_or_create_key(self.media_key_path)

    def insecure_default_admin(self) -> bool:
        """是否仍在用默认引导口令（用于在界面上如实提示，而不是假装安全）。"""
        return self.bootstrap_password == "Nimei1234" and not os.environ.get("PANOPTES_ADMIN_PASSWORD")


_settings: PlatformSettings | None = None


def get_settings(refresh: bool = False) -> PlatformSettings:
    global _settings
    if _settings is None or refresh:
        _settings = PlatformSettings()
        _settings.ensure_dirs()
    return _settings

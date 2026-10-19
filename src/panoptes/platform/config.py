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
    port: int = field(default_factory=lambda: _env_int("PANOPTES_PORT", 8080))

    # -- 令牌 --
    token_ttl_hours: int = field(default_factory=lambda: _env_int("PANOPTES_TOKEN_TTL_HOURS", 72))
    cookie_name: str = "panoptes_session"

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
    def runs_dir(self) -> Path:
        return self.var_dir / "tasks"

    @property
    def progress_dir(self) -> Path:
        return self.var_dir / "progress"

    def ensure_dirs(self) -> None:
        for d in (self.var_dir, self.uploads_dir, self.runs_dir, self.progress_dir):
            d.mkdir(parents=True, exist_ok=True)

    # -- 密钥 --
    def jwt_secret(self) -> bytes:
        """JWT 签名密钥：由 `var/jwt.key` 派生，不存在则生成（0600）。

        不硬编码、不进仓库：签名密钥一旦泄露，任何人都能伪造任意租户的令牌。

        **为什么存 base64 文本**：密钥是随机字节，直接落盘再读回时任何"顺手 strip 一下"
        都会改变它（尾部恰好是空白字节时），导致"签发的令牌自己验不过"。
        编码成文本就没有这个歧义（实测踩到过：登录成功、下一个请求 401）。
        """
        path = self.jwt_key_path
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

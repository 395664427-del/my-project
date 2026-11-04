"""模型配置：预设目录 + 有效配置解析 + 连通性自测（003 §7，本次新增的运营面）。

**设计取舍（"尽可能简单，但用户可以自行配置"）**：

- 管理员配一次**系统默认**，所有用户零配置即可提交分析（这是默认路径）；
- 用户想用自己的模型时，只需填一屏：选预设 → 自动带出 base_url → 填 API Key → 选快/强模型；
- 解析优先级固定为 **用户自有 > 系统默认 > 本机网关(环境变量/CLI 配置) > 未配置**，
  并由服务端唯一实现（前台只显示 `source`，不重复一遍判断逻辑）。

**诚实边界**：预设里的模型清单是**默认值**，不是"该账号一定可用"的承诺——账号可用模型取决于
自己的开通情况，所以界面上有「拉取可用模型」（打网关的 `/models`）。同理，连通性自测只证明
"这个端点接受这次调用"，不证明模型在真实素材上的表现。
"""

from __future__ import annotations

import base64
import hashlib
import io
import ipaddress
import json
import socket
import time
from dataclasses import dataclass, field
from urllib.parse import urlparse

import requests

from ..llm.credentials import CredentialError, get_gateway, redact
from .config import PlatformSettings
from .db import Database
from . import repo
from .secrets import SecretBox, SecretBoxError


# ---------------------------------------------------------------------------
# 模型端点安全（SSRF 防护）
# ---------------------------------------------------------------------------
def _blocked_ip(raw: str) -> bool:
    """私网 / 环回 / 链路本地 / 云元数据 / 保留地址一律视为不可访问。"""
    try:
        ip = ipaddress.ip_address(raw.split("%", 1)[0])
    except ValueError:
        return True
    return bool(
        ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast
        or ip.is_reserved or ip.is_unspecified
    )


def validate_endpoint(base_url: str, settings: PlatformSettings | None = None) -> str:
    """校验用户/管理员填写的模型端点，返回错误码（空串 = 通过）。

    这是 **SSRF 的第一道闸**：模型 URL 是用户可控输入，云上直连内网/元数据服务会把
    平台变成跳板。规则：
    - 只允许 http(s)，且生产（`PANOPTES_ALLOW_INSECURE_MODEL_URLS=0`）只允许 https；
    - 禁止 URL 内嵌账号口令；
    - 解析后的**所有**地址都不得是私网/环回/链路本地/保留地址
      （生产用 `PANOPTES_ALLOW_LOCAL_MODEL_URLS=0` 强制）；
    - 可选域名后缀白名单（`PANOPTES_MODEL_URL_ALLOWED_HOSTS`）；
    - 调用方禁用重定向，避免 302 绕过本检查。
    """
    try:
        parsed = urlparse(str(base_url or "").strip())
    except ValueError:
        return "model_url_blocked"
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return "model_url_blocked"
    if parsed.username or parsed.password:
        return "model_url_blocked"
    allow_http = True if settings is None else bool(settings.allow_insecure_model_urls)
    allow_local = True if settings is None else bool(settings.allow_local_model_urls)
    if parsed.scheme == "http" and not allow_http:
        return "model_url_blocked"
    host = parsed.hostname.strip().lower().rstrip(".")
    if not host:
        return "model_url_blocked"
    allowed = []
    if settings is not None:
        allowed = [h.strip().lower().lstrip(".") for h in
                   str(settings.model_url_allowed_hosts or "").split(",") if h.strip()]
    allowlisted = bool(allowed) and any(host == h or host.endswith("." + h) for h in allowed)
    if allowed and not allowlisted:
        return "model_url_blocked"
    if allowlisted:
        # 运维显式白名单：信任该主机（专属网关/本地代理常把域名解析到保留网段，
        # 例如 198.18.0.0/15 的代理 fake-IP）。白名单是操作者的明确决定，
        # 不再被后续的私网/保留地址判断推翻；协议与账号口令检查仍然生效。
        return ""

    # 先按字面量判断（localhost / IP 字面量），再做 DNS 解析；解析失败交给请求层报
    # `model_unreachable`，不把"域名暂时解析不了"误报成安全拦截。
    if host == "localhost" and not allow_local:
        return "model_url_blocked"
    try:
        literal = ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        literal = None
    if literal is not None:
        if _blocked_ip(str(literal)) and not (literal.is_loopback and allow_local):
            return "model_url_blocked"
        return ""
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80),
                                   type=socket.SOCK_STREAM)
    except OSError:
        return ""
    for info in infos:
        addr = str(info[4][0])
        if _blocked_ip(addr):
            # 环回只在显式允许本地端点时放行（本地开发/测试）。
            try:
                is_loop = ipaddress.ip_address(addr.split("%", 1)[0]).is_loopback
            except ValueError:
                is_loop = False
            if not (is_loop and allow_local):
                return "model_url_blocked"
    return ""


# ---------------------------------------------------------------------------
# 预设目录（可覆盖：都只是默认值）
# ---------------------------------------------------------------------------
def _m(mid: str, label_zh: str, label_en: str, *, vision: bool = True, tier: str = "") -> dict:
    return {"id": mid, "label_zh": label_zh, "label_en": label_en, "vision": vision, "tier": tier}


PRESETS: list[dict] = [
    {
        "id": "huoshan",
        "label_zh": "火山方舟（火山云）",
        "label_en": "Volcano Ark",
        "kind": "openai",
        "base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "needs_api_key": True,
        "models": [
            _m("deepseek-v4.1-flash", "DeepSeek V4.1 Flash（快）", "DeepSeek V4.1 Flash (fast)", tier="fast"),
            _m("glm-5.3-flash", "GLM 5.3 Flash（强）", "GLM 5.3 Flash (strong)", tier="strong"),
            _m("glm-5.3", "GLM 5.3", "GLM 5.3"),
            _m("doubao-seed-2.1-pro", "豆包 Seed 2.1 Pro", "Doubao Seed 2.1 Pro"),
            _m("kimi-k2.7-code", "Kimi K2.7 Code", "Kimi K2.7 Code"),
            _m("qwen3.7-max", "Qwen3.7 Max", "Qwen3.7 Max"),
        ],
        "notes_zh": "API Key 在火山方舟控制台签发。若你的账号走专属网关（…volceapi.com/v1），可直接选下面的「火山方舟 · 专属网关」预设；也可用「读取本机 Kimi Code CLI 配置」自动带出。",
        "notes_en": "Issue an API key in the Volcano Ark console. If your account uses a dedicated gateway (…volceapi.com/v1), pick the “Volcano Ark · Dedicated gateway” preset below, or use “Import local Kimi Code CLI config”.",
    },
    {
        # 本部署的火山云专属网关；换网关只改这里的 base_url（用户仍可在表单里改）。
        "id": "huoshan-gateway",
        "label_zh": "火山方舟 · 专属网关",
        "label_en": "Volcano Ark · Dedicated gateway",
        "kind": "openai",
        "base_url": "https://st8tp3ajl0df3n8b8l8qu.apigateway-cn-beijing.volceapi.com/v1",
        "needs_api_key": True,
        "models": [
            _m("deepseek-v4.1-flash", "DeepSeek V4.1 Flash（快）", "DeepSeek V4.1 Flash (fast)", tier="fast"),
            _m("glm-5.3-flash", "GLM 5.3 Flash（强）", "GLM 5.3 Flash (strong)", tier="strong"),
            _m("glm-5.3", "GLM 5.3", "GLM 5.3"),
            _m("doubao-seed-2.1-pro", "豆包 Seed 2.1 Pro", "Doubao Seed 2.1 Pro"),
            _m("kimi-k2.7-code", "Kimi K2.7 Code", "Kimi K2.7 Code"),
            _m("qwen3.7-max", "Qwen3.7 Max", "Qwen3.7 Max"),
        ],
        "notes_zh": "本平台使用的火山云专属网关（API Gateway）。API Key 使用该网关注发的 Key；模型清单是默认值，实际可用模型以网关为准，可用「拉取可用模型」核对。",
        "notes_en": "Dedicated Volcano Cloud API Gateway used by this deployment. Use an API key issued for this gateway; model names are defaults — confirm with “Fetch available models”.",
    },
    {
        "id": "kimi-code",
        "label_zh": "Kimi Code CLI 托管后端",
        "label_en": "Kimi Code CLI (managed)",
        "kind": "openai",
        "base_url": "https://api.kimi.com/coding/v1",
        "needs_api_key": True,
        "models": [
            _m("kimi-for-coding", "Kimi for Coding", "Kimi for Coding"),
            _m("kimi-for-coding-highspeed", "Kimi for Coding 高速", "Kimi for Coding (high-speed)"),
            _m("k3", "K3", "K3"),
        ],
        "notes_zh": "走 Kimi Code CLI 的托管后端。平台**不读取**本机 CLI 的 OAuth 令牌（那是 CLI 的私有凭证），此处需要你填一把该后端可用的 API Key。",
        "notes_en": "Uses the Kimi Code CLI managed backend. The platform does NOT read the local CLI's OAuth token (that is the CLI's private credential) — provide an API key for this backend here.",
    },
    {
        "id": "deepseek",
        "label_zh": "DeepSeek 开放平台",
        "label_en": "DeepSeek Platform",
        "kind": "openai",
        "base_url": "https://api.deepseek.com/v1",
        "needs_api_key": True,
        "models": [
            _m("deepseek-chat", "DeepSeek Chat（纯文本）", "DeepSeek Chat (text only)", vision=False),
            _m("deepseek-reasoner", "DeepSeek Reasoner（纯文本）", "DeepSeek Reasoner (text only)", vision=False),
        ],
        "notes_zh": "注意：该平台的对话模型**不支持图像输入**，而本平台的分析依赖多模态；填在这儿只用于文本类实验，提交分析会因缺少视觉能力而失败。",
        "notes_en": "Note: these chat models do not accept image input, while this platform's analysis needs multimodal capability. Use them for text experiments only; analysis tasks will fail for lack of vision.",
    },
    {
        "id": "zhipu",
        "label_zh": "智谱 GLM",
        "label_en": "Zhipu GLM",
        "kind": "openai",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "needs_api_key": True,
        "models": [
            _m("glm-5.3-flash", "GLM 5.3 Flash", "GLM 5.3 Flash"),
            _m("glm-5.3", "GLM 5.3", "GLM 5.3"),
            _m("glm-5.2", "GLM 5.2", "GLM 5.2"),
        ],
        "notes_zh": "模型清单是常见默认值；实际可用模型以你账号开通情况为准，可用「拉取可用模型」核对。",
        "notes_en": "The model list is a common default; what your account can actually use is decided by your subscription — verify with “Fetch available models”.",
    },
    {
        "id": "dashscope",
        "label_zh": "阿里云百炼",
        "label_en": "Alibaba Bailian",
        "kind": "openai",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "needs_api_key": True,
        "models": [
            _m("qwen3.7-max", "Qwen3.7 Max", "Qwen3.7 Max"),
            _m("qwen3.8-flash", "Qwen3.8 Flash", "Qwen3.8 Flash"),
        ],
        "notes_zh": "同上：模型清单为默认值，请以账号实际开通为准。",
        "notes_en": "Same as above: defaults only, confirm against your account.",
    },
    {
        "id": "custom",
        "label_zh": "自定义（OpenAI 兼容）",
        "label_en": "Custom (OpenAI-compatible)",
        "kind": "openai",
        "base_url": "",
        "needs_api_key": True,
        "models": [],
        "notes_zh": "任何 OpenAI 兼容端点：填 base_url（到 /v1 为止）、API Key 与模型名。必须支持图像输入（chat/completions + image_url）。",
        "notes_en": "Any OpenAI-compatible endpoint: fill base_url (up to /v1), API key and model names. It must accept image_url content in chat/completions.",
    },
]

PRESET_BY_ID = {p["id"]: p for p in PRESETS}


def preset_payload(db: Database, settings: PlatformSettings) -> dict:
    """`GET /api/model/presets` 的载荷（含两个开关，用户页据此决定表单可用性）。"""
    return {
        "presets": [
            {k: v for k, v in p.items()} for p in PRESETS
        ],
        "allow_user_config": policy(db, settings)["allow_user_config"],
        "allow_system_models": policy(db, settings)["allow_system_models"],
        "configured": bool(repo.get_model_config(db, "system")) or bool(settings.gateway_base_url),
    }


# ---------------------------------------------------------------------------
# 运行策略（开关；管理员可改，库里的值覆盖环境默认）
# ---------------------------------------------------------------------------
_POLICY_DEFAULTS = {
    "allow_user_config": True,
    "allow_system_models": True,
    "allow_local_gateway": True,
    "default_lang": "zh",
    "max_upload_mb": 512,
    "task_concurrency": 1,
}


def policy(db: Database, settings: PlatformSettings) -> dict:
    """生效策略 = 环境默认 ← 库中覆盖。"""
    out = dict(_POLICY_DEFAULTS)
    out["allow_user_config"] = settings.allow_user_config
    out["allow_system_models"] = settings.allow_system_models
    out["allow_local_gateway"] = settings.allow_local_gateway
    out["default_lang"] = settings.default_lang
    out["max_upload_mb"] = settings.max_upload_mb
    out["task_concurrency"] = settings.task_concurrency
    out.update(repo.get_settings_map(db))
    return out


# ---------------------------------------------------------------------------
# 有效配置解析
# ---------------------------------------------------------------------------
@dataclass
class Resolved:
    """一次任务实际要用的模型端点（`api_key` 只在内存里，永不回给接口）。"""

    source: str = "none"          # user | system | local | none
    profile_id: str = ""
    preset: str = ""
    label: str = ""
    kind: str = "openai"
    base_url: str = ""
    api_key: str = ""
    api_key_hint: str = ""
    models: list[str] = field(default_factory=list)
    fast_model: str = ""
    strong_model: str = ""
    vision: bool = True
    vision_ok: bool = False
    tested_at: str = ""
    note: str = ""

    @property
    def configured(self) -> bool:
        return self.source != "none"

    def child_env(self) -> dict[str, str]:
        """交给引擎子进程的环境变量（`llm/credentials.py` 的第一优先级来源）。"""
        if not (self.base_url and self.api_key):
            return {}
        return {"PANOPTES_GATEWAY_BASE_URL": self.base_url, "PANOPTES_GATEWAY_API_KEY": self.api_key}


def _from_row(row: dict, box: SecretBox, source: str) -> Resolved:
    try:
        key = box.decrypt(row.get("api_key_enc", ""))
    except SecretBoxError as exc:
        # 解密失败必须显式失败：用空 key 去调模型只会得到一个看起来像模型故障的错误
        return Resolved(source="none", note=str(exc))
    return Resolved(
        source=source, profile_id=row.get("id", ""), preset=row.get("preset", ""),
        label=row.get("label", "") or row.get("preset", ""),
        kind=row.get("kind", "openai"), base_url=row.get("base_url", ""), api_key=key,
        api_key_hint=row.get("api_key_hint", ""), models=list(row.get("models") or []),
        fast_model=row.get("fast_model", ""), strong_model=row.get("strong_model", ""),
        vision=bool(row.get("vision", 1)), vision_ok=profile_verified(row),
        tested_at=row.get("tested_at", "") or "",
    )


def _from_local(settings: PlatformSettings, lang: str = "zh") -> Resolved | None:
    """本机网关：环境变量优先，其次本机 Kimi Code CLI 配置（经引擎的凭证单点）。

    **不回显任何密钥字符**（连后 4 位也不回）：这是宿主环境/本机 CLI 的凭证，
    而本函数的调用方可能只是普通成员——给一个后缀就是在给爆破线索。用户自配的密钥才回掩码，
    因为那本来就是他自己填的。
    """
    if settings.gateway_base_url and settings.gateway_api_key:
        return Resolved(
            source="local", preset="env",
            label="平台环境变量注入" if lang == "zh" else "Injected via platform env vars",
            kind="openai", base_url=settings.gateway_base_url, api_key=settings.gateway_api_key,
            api_key_hint="",
            fast_model="", strong_model="",
            note=("来自进程环境变量 PANOPTES_GATEWAY_BASE_URL / _API_KEY（仅运行时注入内存，不落库）"
                  if lang == "zh" else
                  "From the process environment (PANOPTES_GATEWAY_BASE_URL / _API_KEY), injected at runtime only"),
        )
    try:
        gw = get_gateway()
    except CredentialError:
        return None
    return Resolved(
        source="local", preset="local-cli",
        label="本机 CLI 网关" if lang == "zh" else "Local CLI gateway",
        kind="openai", base_url=gw.base_url, api_key=gw.api_key, api_key_hint="",
        fast_model="", strong_model="",
        note=(f"来自本机配置 {gw.source}；平台不回显它的任何字符，只有管理员点「读取本机配置」时才加密写入平台库"
              if lang == "zh" else
              f"From the local config {gw.source}; the platform never echoes any of it — only the administrator's "
              f"“Import local config” action stores it (encrypted)"),
    )


def resolve(db: Database, settings: PlatformSettings, box: SecretBox, *, user_id: str,
            fast_default: str, strong_default: str, lang: str = "zh",
            profile_id: str = "") -> Resolved:
    """解析某用户这次要用的模型端点。

    优先级：**显式指定的档案** > 用户默认档案 > 系统默认档案 > 本机网关 > 未配置。
    显式指定的档案不可用时**不回退**（用户明确选了它，静默换模型会让任务归因错误）。
    """
    pol = policy(db, settings)

    if profile_id:
        row = repo.get_model_profile(db, profile_id)
        allowed = bool(row) and row.get("enabled") and (
            (row.get("scope") == "user" and row.get("owner_id") == user_id)
            or (row.get("scope") == "system" and pol.get("allow_system_models", True))
        )
        if not allowed:
            return Resolved(
                source="none",
                note=("指定的模型档案不存在、已停用或不属于当前账号" if lang == "zh"
                      else "The selected model profile is missing, disabled, or not owned by this account"),
            )
        r = _from_row(row, box, "user" if row.get("scope") == "user" else "system")
        if not (r.base_url and r.api_key):
            return Resolved(
                source="none",
                note=("指定的模型档案缺少端点或密钥（可能无法解密），请重新保存" if lang == "zh"
                      else "The selected profile has no endpoint/key (or the key cannot be decrypted); save it again"),
            )
        r.fast_model = r.fast_model or fast_default
        r.strong_model = r.strong_model or strong_default
        return r

    if pol.get("allow_user_config", True):
        row = repo.get_default_model_profile(db, "user", user_id)
        if row and row.get("enabled"):
            r = _from_row(row, box, "user")
            if r.base_url and r.api_key:
                r.fast_model = r.fast_model or fast_default
                r.strong_model = r.strong_model or strong_default
                return r

    if pol.get("allow_system_models", True):
        row = repo.get_default_model_profile(db, "system", "")
        if row and row.get("enabled"):
            r = _from_row(row, box, "system")
            if r.base_url and r.api_key:
                r.fast_model = r.fast_model or fast_default
                r.strong_model = r.strong_model or strong_default
                return r

    if pol.get("allow_local_gateway", True):
        r = _from_local(settings, lang)
        if r:
            r.fast_model = r.fast_model or fast_default
            r.strong_model = r.strong_model or strong_default
            return r

    return Resolved(
        source="none",
        note=("用户未配置、系统未配置、本机网关也不可用" if lang == "zh"
              else "Nothing configured: no user config, no system default, no local gateway"),
    )


def profile_fingerprint(row: dict) -> str:
    """验证指纹：端点 + 快/强模型 + 模型清单 + 密钥密文。

    只哈希、不回显；任何一项变了，旧测试结果自动失效。
    """
    raw = "\n".join([
        str(row.get("base_url") or ""),
        str(row.get("fast_model") or ""),
        str(row.get("strong_model") or ""),
        json.dumps(list(row.get("models") or []), ensure_ascii=False),
        str(row.get("api_key_enc") or ""),
    ])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def profile_verified(row: dict) -> bool:
    """内容与测试指纹一致才算已验证；防止"测完又改配置"留下假验证。"""
    return bool(row.get("vision_ok")) and row.get("tested_fingerprint") == profile_fingerprint(row)


def public_profile(row: dict | None) -> dict | None:
    if not row:
        return None
    return {
        "id": row.get("id", ""), "scope": row.get("scope", ""), "name": row.get("name", ""),
        "preset": row.get("preset", ""), "label": row.get("label", ""), "kind": row.get("kind", "openai"),
        "base_url": row.get("base_url", ""), "api_key_hint": row.get("api_key_hint", ""),
        "models": list(row.get("models") or []), "fast_model": row.get("fast_model", ""),
        "strong_model": row.get("strong_model", ""), "vision": bool(row.get("vision", 1)),
        "vision_ok": profile_verified(row), "tested_at": row.get("tested_at", "") or "",
        "tested_models": list(row.get("tested_models") or []),
        "is_default": bool(row.get("is_default", 0)), "enabled": bool(row.get("enabled", 1)),
        "created_at": row.get("created_at", ""), "updated_at": row.get("updated_at", ""),
    }


def public_view(r: Resolved) -> dict:
    """给接口的**掩码**视图（永不包含 api_key）。"""
    return {
        "source": r.source, "profile_id": r.profile_id, "preset": r.preset, "label": r.label,
        "kind": r.kind, "base_url": r.base_url, "api_key_hint": r.api_key_hint,
        "models": list(r.models), "fast_model": r.fast_model, "strong_model": r.strong_model,
        "vision": r.vision, "vision_ok": r.vision_ok, "tested_at": r.tested_at,
        "configured": r.configured, "note": r.note,
    }


# ---------------------------------------------------------------------------
# 连通性自测
# ---------------------------------------------------------------------------
#: 已知不接受 `thinking` 字段的模型名（进程内记忆，避免每次自测都白试一次）
_REJECTS_THINKING_RE = set()


def _mentions_thinking(text: str) -> bool:
    low = text.lower()
    return any(h in text or h in low for h in ("思考", "thinking", "reasoning_effort"))
def _probe_jpeg() -> str:
    """一张合成测试图（96×96、白底红圆），base64。

    为什么不拿真实监控帧：自测要能在**没有任何视频素材**时可用，且不能把用户的业务画面
    发到一个刚填进来的、尚未验证的端点上。
    """
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (96, 96), (255, 255, 255))
    ImageDraw.Draw(img).ellipse((16, 16, 80, 80), fill=(220, 30, 30))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=80)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _post_chat(base_url: str, api_key: str, model: str, *, with_image: bool,
               timeout: float = 60.0, max_tokens: int = 512,
               settings: PlatformSettings | None = None) -> tuple[bool, str, str, float, bool]:
    """返回 `(ok, detail, error, latency_s, thinking_only)`。

    三处都是实测校准出来的：
    - **输出预算 512 而不是 16**：`glm-5.3-flash` 这类"始终思考"的模型会把小预算全花在
      reasoning 上、正文为空——那是预算问题，不是故障；报成故障会把可用模型说成不可用；
    - **`thinking` 字段按模型决定要不要带**：该模型对 `{"type":"disabled"}` 直接 400（错误码 1210）；
    - **正文为空但 reasoning 非空 → 仍算连通**，但把"仅思考"如实标出来，不假装拿到了回答。
    """
    url = base_url.rstrip("/") + "/chat/completions"
    blocked = validate_endpoint(base_url, settings)
    if blocked:
        return False, blocked, "endpoint rejected by SSRF policy", 0.0, False
    content: list[dict] = []
    if with_image:
        content.append({"type": "image_url",
                        "image_url": {"url": f"data:image/jpeg;base64,{_probe_jpeg()}"}})
    content.append({"type": "text", "text": "这张图里主要是什么颜色？只回答颜色。" if with_image else "回答 OK"})
    body = {"model": model, "messages": [{"role": "user", "content": content}],
            "max_tokens": max_tokens, "temperature": 0.0}
    if model not in _REJECTS_THINKING_RE:
        body["thinking"] = {"type": "disabled"}
    t0 = time.time()
    try:
        resp = requests.post(url, json=body, timeout=timeout,
                             headers={"Authorization": f"Bearer {api_key}"},
                             allow_redirects=False)
    except requests.exceptions.RequestException as exc:
        return False, "model_unreachable", redact(str(exc))[:200], time.time() - t0, False
    latency = time.time() - t0
    if resp.is_redirect:
        return False, "model_url_blocked", "endpoint returned a redirect", latency, False
    if resp.status_code in (401, 403):
        return False, "model_auth_failed", f"HTTP {resp.status_code}", latency, False
    if resp.status_code == 400 and "thinking" in body and _mentions_thinking(resp.text or ""):
        # 该模型"始终思考"、不接受关闭开关：去掉字段立即重试，并记住这个模型
        _REJECTS_THINKING_RE.add(model)
        return _post_chat(base_url, api_key, model, with_image=with_image, timeout=timeout,
                          max_tokens=max_tokens, settings=settings)
    if resp.status_code >= 400:
        return (False, "http_error", f"HTTP {resp.status_code}: {redact(resp.text or '')[:300]}",
                latency, False)
    try:
        choice = (resp.json().get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        text = (msg.get("content") or "").strip()
        reasoning = (msg.get("reasoning_content") or "").strip()
    except ValueError:
        return False, "http_error", "响应体不是 JSON", latency, False
    if text:
        return True, text[:120], "", latency, False
    if reasoning:
        return True, f"（仅思考无正文）{reasoning[-120:]}", "", latency, True
    return False, "http_error", "返回内容为空", latency, False


def probe(base_url: str, api_key: str, model: str,
          settings: PlatformSettings | None = None) -> dict:
    """对给定端点做一次真实极小调用，并给出**可据以行动**的结论。

    先按多模态发；若失败再退回纯文本，用来区分"凭证/网络问题"与"该模型不支持图像"——
    这两种失败的处置完全不同，混成一个"测试失败"等于把诊断责任推给用户。
    """
    if not base_url or not model:
        return {"ok": False, "error_code": "model_config_invalid", "error": "base_url 与模型名必填"}
    if not api_key:
        return {"ok": False, "error_code": "model_auth_failed", "error": "缺少 API Key"}
    blocked = validate_endpoint(base_url, settings)
    if blocked:
        return {"ok": False, "error_code": blocked,
                "error": "该端点指向本机/私网/非 HTTPS 地址，已被平台安全策略拒绝。"}

    ok, detail, err, latency, thinking_only = _post_chat(
        base_url, api_key, model, with_image=True, settings=settings)
    if ok:
        note = ("已发送一张合成测试图并收到回复：该端点接受图像输入。"
                "此测试不评估模型在真实素材上的判定质量。")
        if thinking_only:
            note += "（该模型始终思考，本次正文在 reasoning 字段里——连通与视觉通过，但请留意单次输出预算。）"
        return {"ok": True, "latency_ms": int(latency * 1000), "model": model, "reply": detail,
                "probe": "vision", "thinking_only": thinking_only, "note": note}
    if detail in ("model_auth_failed", "model_unreachable"):
        return {"ok": False, "error_code": detail, "error": err, "latency_ms": int(latency * 1000)}

    # 多模态失败：再试一次纯文本，以分离"缺视觉"与"别的错"
    ok2, detail2, err2, latency2, _ = _post_chat(
        base_url, api_key, model, with_image=False, settings=settings)
    if ok2:
        return {
            "ok": False, "error_code": "model_vision_missing", "latency_ms": int(latency2 * 1000),
            "error": f"纯文本调用成功，带图调用失败（{detail}）",
            "note": "该端点可用，但这个模型不接受图像输入；本平台的分析依赖多模态，请换一个视觉模型。",
        }
    return {"ok": False, "error_code": "model_test_failed", "latency_ms": int(latency2 * 1000),
            "error": f"带图：{detail}；纯文本：{detail2}（{err2}）"}


def list_models(base_url: str, api_key: str,
                settings: PlatformSettings | None = None) -> dict:
    """尽力拉取网关的模型清单（`GET {base_url}/models`）。不支持就明说，不假装。"""
    if not base_url:
        return {"ok": False, "supported": False, "models": [], "note": "缺少 base_url"}
    blocked = validate_endpoint(base_url, settings)
    if blocked:
        return {"ok": False, "supported": False, "models": [], "error_code": blocked,
                "note": "该端点指向本机/私网/非 HTTPS 地址，已被平台安全策略拒绝。"}
    url = base_url.rstrip("/") + "/models"
    try:
        resp = requests.get(url, timeout=20.0, headers={"Authorization": f"Bearer {api_key}"},
                            allow_redirects=False)
    except requests.exceptions.RequestException as exc:
        return {"ok": False, "supported": False, "models": [],
                "note": f"无法连接：{redact(str(exc))[:160]}"}
    if resp.is_redirect:
        return {"ok": False, "supported": False, "models": [], "error_code": "model_url_blocked",
                "note": "网关返回重定向；为避免 SSRF 绕过，平台不跟随重定向。"}
    if resp.status_code in (401, 403):
        return {"ok": False, "supported": True, "models": [], "error_code": "model_auth_failed",
                "note": f"网关拒绝了凭证（HTTP {resp.status_code}）"}
    if resp.status_code in (404, 405, 501):
        return {"ok": False, "supported": False, "models": [],
                "note": f"该网关不支持 /models（HTTP {resp.status_code}），请手工填写模型名"}
    if resp.status_code >= 400:
        return {"ok": False, "supported": True, "models": [],
                "note": f"HTTP {resp.status_code}: {redact(resp.text or '')[:200]}"}
    try:
        data = resp.json()
    except ValueError:
        return {"ok": False, "supported": False, "models": [], "note": "响应体不是 JSON"}
    items = data.get("data") if isinstance(data, dict) else data
    ids = []
    for it in items or []:
        if isinstance(it, dict) and it.get("id"):
            ids.append(str(it["id"]))
        elif isinstance(it, str):
            ids.append(it)
    return {"ok": True, "supported": True, "models": sorted(set(ids)), "note": ""}


def probe_profile(base_url: str, api_key: str, models: list[str],
                  settings: PlatformSettings | None = None) -> dict:
    """档案测试：对快/强模型分别发起带图调用（同模型去重）。

    为什么不是只测一个：快/强可能来自不同模型，只测快的会让 P3 的强模型带着
    "没验证过"进入真实分析。全部通过才返回 `vision_ok=true`。
    """
    ordered: list[str] = []
    for m in models:
        name = str(m or "").strip()
        if name and name not in ordered:
            ordered.append(name)
    if not ordered:
        return {"ok": False, "vision_ok": False, "models": [],
                "error_code": "model_config_invalid", "error": "档案没有可测试的模型名"}
    results = []
    for name in ordered:
        r = probe(base_url, api_key, name, settings=settings)
        results.append({"model": name, **r})
    ok = all(r.get("ok") and r.get("probe") == "vision" for r in results)
    failed = [r for r in results if not (r.get("ok") and r.get("probe") == "vision")]
    note = ("全部模型通过带图测试。" if ok else "至少一个模型未通过带图测试；该档案不能用于全流程分析。")
    return {
        "ok": ok, "vision_ok": ok, "tested_at": _now(),
        "models": results,
        "error_code": "" if ok else (failed[0].get("error_code") or "model_vision_missing"),
        "note": note,
    }


def _now() -> str:
    from datetime import datetime

    return datetime.now().astimezone().isoformat(timespec="seconds")

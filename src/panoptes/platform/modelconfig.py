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
import re
import socket
import time
from contextvars import ContextVar
from dataclasses import dataclass, field
from urllib.parse import urlparse

import requests

from ..llm.credentials import (CredentialError, clear_gateway_capabilities,
                               get_gateway, redact, set_gateway_capabilities)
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


#: SSRF 域名白名单的设置键（settings KV 单一事实源，056 FR-017）。
ALLOWED_HOSTS_SETTING = "model_url_allowed_hosts"


def validate_endpoint(base_url: str, settings: PlatformSettings | None = None,
                      db: Database | None = None) -> str:
    """校验用户/管理员填写的模型端点，返回错误码（空串 = 通过）。

    这是 **SSRF 的第一道闸**：模型 URL 是用户可控输入，云上直连内网/元数据服务会把
    平台变成跳板。规则：
    - 只允许 http(s)，且生产（`PANOPTES_ALLOW_INSECURE_MODEL_URLS=0`）只允许 https；
    - 禁止 URL 内嵌账号口令；
    - 解析后的**所有**地址都不得是私网/环回/链路本地/保留地址
      （生产用 `PANOPTES_ALLOW_LOCAL_MODEL_URLS=0` 强制）；
    - 可选域名后缀白名单：传 `db` 时**每次调用**读 settings 表的
      `model_url_allowed_hosts` 覆盖值（056 T031/R3）——API 进程、独立 worker、
      ReAct 运行时免重启一致生效；DB 键缺失（或库暂不可读）回退 env 引导值
      `PANOPTES_MODEL_URL_ALLOWED_HOSTS`；不传 db 保持 env 行为。
      DB 显式空值 = 任意公网域名放行（私网/环回拒绝纪律不放宽）；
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
    hosts_raw = None
    if db is not None:
        try:
            db_map = repo.get_settings_map(db)
        except Exception:
            # 库暂不可读时回退 env 引导默认（与「DB 键缺失」同口径），
            # 不把安全闸变成裸异常；DB 恢复后下一次调用即读到覆盖值。
            db_map = {}
        if ALLOWED_HOSTS_SETTING in db_map:
            hosts_raw = db_map.get(ALLOWED_HOSTS_SETTING)
    if hosts_raw is None and settings is not None:
        hosts_raw = settings.model_url_allowed_hosts
    allowed = []
    if hosts_raw is not None:
        allowed = [h.strip().lower().lstrip(".") for h in
                   str(hosts_raw or "").split(",") if h.strip()]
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
# 白名单文本校验（管理台 PATCH 的单一事实源，056 T031 → T032 接线）
# ---------------------------------------------------------------------------
_HOSTNAME_RE = re.compile(r"[a-z0-9]([a-z0-9\-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9\-]*[a-z0-9])?)*")

#: 公共后缀 / 过宽条目护栏（H4 安全 LOW 项；**精选小字典，不是完整 PSL**）。
#: 白名单命中会跳过私网 IP 检查——把 "com"/"com.cn" 填进白名单等于给整个顶级域
#: 开私网豁免后门（管理员误填即可让所有 .com 绕过 SSRF 私网判断）。
#: 具体的私有 DNS 主机名（如 "intranet-gw"，056 既有契约）仍合法：它只匹配
#: 该主机及其子域，不是无界公共后缀。环境引导值（env）不经本函数，属运维可信输入。
_BROAD_ALLOWLIST_ENTRIES = frozenset({
    # 常见顶级域 / 单标签公共后缀
    "com", "net", "org", "cn", "io", "dev", "app", "ai", "co", "uk", "us", "jp",
    "de", "fr", "ru", "br", "in", "info", "biz", "xyz", "top", "site", "online",
    "cloud", "tech", "store", "shop", "vip", "club", "fun", "space", "website",
    "live", "life", "world", "today", "news", "media", "group", "team", "work",
    "ltd", "inc", "company", "gov", "edu", "mil", "int", "arpa", "me", "tv",
    "cc", "ws", "name", "mobi", "asia", "pro", "tel", "travel", "jobs", "cat",
    # 泛化过宽的单标签词（整 zone 豁免同样不可接受）
    "internal", "local", "lan", "home", "corp", "intranet", "private",
    "test", "example", "invalid",
    # 多级公共后缀
    "com.cn", "net.cn", "org.cn", "gov.cn", "edu.cn", "ac.cn",
    "co.uk", "org.uk", "ac.uk", "gov.uk", "co.jp", "or.jp", "ne.jp",
    "com.au", "net.au", "org.au", "com.br", "com.hk", "com.tw", "com.sg",
    "co.kr", "co.in", "co.za", "com.mx", "com.tr", "com.sa",
})


def normalize_allowed_hosts(raw: object) -> str:
    """校验并归一化管理台填写的白名单文本（契约 model-access-api §1）。

    输入逗号分隔主机名列表，输出小写主机名逗号串（去重、保序）。规则：
    - 每项必须是纯主机名：禁 scheme/path/端口/通配符/空白/口令字符；
    - **拒绝 IP 字面量与 localhost**：白名单命中会跳过私网 IP 检查，
      放行 IP 字面量等于给元数据/私网地址开 UI 后门（安全纪律不放宽）；
    - **拒绝公共后缀/过宽条目**（"com"/"internal"/"com.cn" 等，双语提示）：
      它们会匹配无界主机集合，让私网检查被整域绕过；具体网关域名才合法；
    - 空输入返回 ""（语义 = 任意公网域名放行；私网/环回拒绝仍生效，
      UI 修改为空值时必须给双语安全提示）。
    非法输入抛 `ValueError`（消息带非法项，供处理器映射 422 `invalid_allowed_hosts`）。
    """
    text = str(raw or "").strip()
    if not text:
        return ""
    out: list[str] = []
    for token in text.split(","):
        h = token.strip().lower().rstrip(".")
        if not h:
            continue
        if (any(c in h for c in ":/*?#@[] \t") or "://" in h
                or h == "localhost" or h.endswith(".localhost")):
            raise ValueError(f"invalid host entry: {token.strip()!r}")
        try:
            ipaddress.ip_address(h.split("%", 1)[0])
        except ValueError:
            pass
        else:
            raise ValueError(f"IP literal not allowed in allowlist: {token.strip()!r}")
        if not _HOSTNAME_RE.fullmatch(h):
            raise ValueError(f"invalid host entry: {token.strip()!r}")
        if h in _BROAD_ALLOWLIST_ENTRIES:
            raise ValueError(
                f"白名单条目过宽（公共后缀/顶级域/泛化词）：{token.strip()!r}，请填写具体网关域名"
                f" / allowlist entry too broad (public suffix/TLD/generic label): {token.strip()!r}; "
                f"use the specific gateway hostname")
        if h not in out:
            out.append(h)
    return ",".join(out)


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
        # 056 T031：华为云 MaaS（OpenAI 兼容）。base_url 与模型 ID **待华为官方文档核实**
        # （research U1）——不猜：留空由管理员保存后填写端点、用「拉取可用模型」取模型名
        # 并带图测试。预设是默认值，不是可用性承诺（与 custom 同口径，零处理器改动）。
        "id": "huawei-maas",
        "label_zh": "华为云 MaaS（OpenAI 兼容）",
        "label_en": "Huawei Cloud MaaS (OpenAI-compatible)",
        "kind": "openai",
        "base_url": "",
        "needs_api_key": True,
        "models": [],
        "notes_zh": "base_url 与模型 ID 待华为云官方文档核实（不猜默认值）：保存后请填写 OpenAI 兼容端点，"
                    "用「拉取可用模型」获取模型名并带图测试。预设是默认值，不是可用性承诺。",
        "notes_en": "base_url and model IDs are pending verification against Huawei Cloud's official docs "
                    "(no guessed defaults): after saving, fill in the OpenAI-compatible endpoint, use "
                    "“Fetch available models” to obtain model names, and run the vision test. "
                    "Defaults, not availability promises.",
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


def match_preset_by_host(base_url: str) -> str:
    """import-local 的预设匹配（056 T031/T032，网关无关，FR-018）。

    按本机网关的**主机名**匹配预设 base_url 的主机（精确或子域）；只看主机、
    忽略路径，专属网关路径与预设不同也能命中。无匹配 → `"custom"`：
    处理器应配**空 fast/strong**，要求管理员拉取/测试，不为未知网关猜厂商模型名
    （诚实降级）。匹配不依赖任何厂商特征片段。
    """
    try:
        host = (urlparse(str(base_url or "").strip()).hostname or "").strip().lower().rstrip(".")
    except ValueError:
        return "custom"
    if not host:
        return "custom"
    for p in PRESETS:
        purl = str(p.get("base_url") or "")
        if not purl:
            continue
        try:
            phost = (urlparse(purl).hostname or "").strip().lower().rstrip(".")
        except ValueError:
            continue
        if phost and (host == phost or host.endswith("." + phost)):
            return p["id"]
    return "custom"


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
    "max_upload_mb": 4096,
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
#: 请求级"具体模型"覆盖（DSH 式选模型）：聊天入口把用户选中的模型 ID 发布到这里，
#: 本轮所有 resolve()（对话/取证/ReAct/后台受理）统一用它替换快/强模型。
#: 与 capabilities 的 contextvar 同一模式：请求边界显式 set（含空值），不跨请求残留；
#: Starlette BackgroundTask / run_in_threadpool 都在同一上下文里执行，异步轮次同样生效。
#: 全流程分析任务在独立 worker 进程里按档案快/强执行，不消费本覆盖（界面如实说明）。
_MODEL_OVERRIDE: ContextVar[str] = ContextVar("panoptes_model_override", default="")


def normalize_model_id(raw: object) -> str:
    """模型 ID 归一化：去首尾空白；含空白/控制字符或超 120 字符一律视为非法（返回 ""）。"""
    text = str(raw or "").strip()
    if not text or len(text) > 120 or any(c.isspace() or ord(c) < 32 for c in text):
        return ""
    return text


def set_model_override(model: str) -> None:
    """聊天入口在请求边界调用（哪怕空值也要调，清掉上一轮残留）。"""
    _MODEL_OVERRIDE.set(normalize_model_id(model))


def current_model_override() -> str:
    return _MODEL_OVERRIDE.get()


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
    #: 档案能力先验（H4，supports_thinking / supports_reasoning_effort）；
    #: 本机网关无档案学习 → 空（运行时 auto 探测）。非凭证，可进子进程环境。
    capabilities: dict = field(default_factory=dict)

    @property
    def configured(self) -> bool:
        return self.source != "none"

    def child_env(self) -> dict[str, str]:
        """交给引擎子进程的环境变量（`llm/credentials.py` 的第一优先级来源）。

        能力先验（非凭证）一并注入：子进程里 `get_gateway()` 构造的 Gateway
        自动带上它，worker 全路径无需改调用方即消费档案能力（H4）。
        """
        if not (self.base_url and self.api_key):
            return {}
        env = {"PANOPTES_GATEWAY_BASE_URL": self.base_url, "PANOPTES_GATEWAY_API_KEY": self.api_key}
        if self.capabilities:
            env["PANOPTES_GATEWAY_CAPABILITIES"] = json.dumps(self.capabilities, ensure_ascii=False)
        return env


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


def _ssrf_gate(r: Resolved, db: Database, settings: PlatformSettings, lang: str,
               caps_row: dict | None = None) -> Resolved:
    """通用 SSRF 闸：resolve() 的**每个可用出口**都必须经过这里（H4 安全收口）。

    聊天（agent/core.py）、ReAct（agent_runtime）、worker（tasks.py）全部经 resolve()
    解析端点，因此在这一处加闸即覆盖所有生产路径，**无需编辑任何冻结/并发调用方**。
    校验单点是 `validate_endpoint`（https-only / 私网 / 环回 / 链路本地 / 元数据 /
    DB 白名单覆盖，纪律不放宽）。被拦 → `source="none"` + 双语原因；
    **不改 resolve 的优先级语义**（显式档案被拦同样不回退）。

    通过时若给了 `caps_row`（档案行），顺带把档案能力发布到 credentials 的 contextvar
    （H4 能力闭环）：冻结调用方随后构造的 `Gateway(base_url=…)` 在 base_url 匹配时
    自动取走（守卫 + 用后即清）。安全闸与能力发布分开判断：被拦的档案绝不发布能力。
    """
    blocked = validate_endpoint(r.base_url, settings, db)
    if blocked:
        return Resolved(
            source="none",
            note=("模型端点被平台安全策略拒绝（model_url_blocked：非 HTTPS / 私网 / 环回 / 白名单未命中）。"
                  "请改用公网 HTTPS 端点，或联系管理员调整模型 URL 白名单。"
                  if lang == "zh" else
                  "Model endpoint rejected by platform security policy (model_url_blocked: non-HTTPS / "
                  "private / loopback / allowlist miss). Use a public HTTPS endpoint, or ask an "
                  "administrator to adjust the model URL allowlist."),
        )
    if caps_row is not None:
        r.capabilities = profile_capabilities(caps_row)
        set_gateway_capabilities(r.base_url, r.capabilities)
    return r


def resolve(db: Database, settings: PlatformSettings, box: SecretBox, *, user_id: str,
            fast_default: str, strong_default: str, lang: str = "zh",
            profile_id: str = "", model_override: str = "") -> Resolved:
    """解析某用户这次要用的模型端点（含"具体模型"覆盖）。

    优先级：**显式指定的档案** > 用户默认档案 > 系统默认档案 > 本机网关 > 未配置。
    显式指定的档案不可用时**不回退**（用户明确选了它，静默换模型会让任务归因错误）。

    `model_override`（或请求级 contextvar，见 `set_model_override`）非空时，把快/强
    模型统一替换成用户选中的具体模型——DSH 式"选模型而不是选厂商"。覆盖只改模型名，
    不改端点/密钥/SSRF 闸；未配置（source=none）时覆盖无处附着，保持原样。
    """
    r = _resolve_base(db, settings, box, user_id=user_id, fast_default=fast_default,
                      strong_default=strong_default, lang=lang, profile_id=profile_id)
    override = normalize_model_id(model_override) or normalize_model_id(_MODEL_OVERRIDE.get())
    if override and r.configured:
        r.fast_model = override
        r.strong_model = override
        if override not in r.models:
            r.models = [*r.models, override]
    return r


def _resolve_base(db: Database, settings: PlatformSettings, box: SecretBox, *, user_id: str,
                  fast_default: str, strong_default: str, lang: str = "zh",
                  profile_id: str = "") -> Resolved:
    """档案/网关解析本体（不含具体模型覆盖）。

    每个可用出口都经 `_ssrf_gate`（SSRF 通用闸）；被拦的端点返回 `source="none"`，
    与"未配置"同形，调用方无需新增分支。能力先验经 contextvar 发布（H4）。
    """
    # 上一轮解析发布的能力不得残留到本轮（用后即清的另一半：解析周期边界）。
    clear_gateway_capabilities()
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
        return _ssrf_gate(r, db, settings, lang, caps_row=row)

    if pol.get("allow_user_config", True):
        row = repo.get_default_model_profile(db, "user", user_id)
        if row and row.get("enabled"):
            r = _from_row(row, box, "user")
            if r.base_url and r.api_key:
                r.fast_model = r.fast_model or fast_default
                r.strong_model = r.strong_model or strong_default
                return _ssrf_gate(r, db, settings, lang, caps_row=row)

    if pol.get("allow_system_models", True):
        row = repo.get_default_model_profile(db, "system", "")
        if row and row.get("enabled"):
            r = _from_row(row, box, "system")
            if r.base_url and r.api_key:
                r.fast_model = r.fast_model or fast_default
                r.strong_model = r.strong_model or strong_default
                return _ssrf_gate(r, db, settings, lang, caps_row=row)

    if pol.get("allow_local_gateway", True):
        r = _from_local(settings, lang)
        if r:
            r.fast_model = r.fast_model or fast_default
            r.strong_model = r.strong_model or strong_default
            # 本机网关没有档案学习记录：不发布能力（运行时 auto 探测，宁缺毋假）。
            return _ssrf_gate(r, db, settings, lang)

    return Resolved(
        source="none",
        note=("用户未配置、系统未配置、本机网关也不可用" if lang == "zh"
              else "Nothing configured: no user config, no system default, no local gateway"),
    )


def profile_fingerprint(row: dict) -> str:
    """验证指纹：端点 + 快/强模型 + 模型清单 + 密钥密文。

    只哈希、不回显；任何一项变了，旧测试结果自动失效。
    **capabilities_json 刻意不入指纹**（056 R4）：thinking 能力学习不是配置变更，
    不得使已通过的视觉测试失效。
    """
    raw = "\n".join([
        str(row.get("base_url") or ""),
        str(row.get("fast_model") or ""),
        str(row.get("strong_model") or ""),
        json.dumps(list(row.get("models") or []), ensure_ascii=False),
        str(row.get("api_key_enc") or ""),
    ])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def profile_capabilities(row: dict | None) -> dict:
    """读档案能力映射（056 T031，V36 `capabilities_json`）。

    缺省 `{"supports_thinking":"auto","supports_reasoning_effort":False}`；
    非法/损坏 JSON 与非法枚举一律回退缺省（能力声明宁缺毋假）。
    """
    raw = (row or {}).get("capabilities_json") or "{}"
    try:
        data = json.loads(raw) if isinstance(raw, str) else dict(raw)
    except (ValueError, TypeError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    thinking = str(data.get("supports_thinking") or "auto").strip().lower()
    return {
        "supports_thinking": thinking if thinking in ("auto", "yes", "no") else "auto",
        "supports_reasoning_effort": bool(data.get("supports_reasoning_effort", False)),
    }


def persist_profile_capabilities(db: Database, profile_id: str, capabilities: dict) -> dict:
    """把 thinking 能力学习结果持久化到 `model_profiles.capabilities_json`（056 T031）。

    合并语义：
    - `supports_thinking` 仅当新值是确定学习结果（yes/no）时覆盖；
      "auto"（未知）保留既有值——无关失败不得抹掉既有学习；
    - `supports_reasoning_effort` 保留既有声明，除非显式给出；
    - **不触碰** vision_ok / tested_at / tested_fingerprint / updated_at：
      能力不入指纹，学习不使视觉测试失效（R4），也不是一次配置编辑。
    repo.py 暂无该列写入口（056 分工冻结），此处经 db.tx() 直写该列。
    返回合并后的能力映射；档案不存在返回 {}（诚实 no-op）。
    """
    row = repo.get_model_profile(db, profile_id)
    if not row:
        return {}
    merged = profile_capabilities(row)
    caps = capabilities or {}
    new_thinking = str(caps.get("supports_thinking") or "").strip().lower()
    if new_thinking in ("yes", "no"):
        merged["supports_thinking"] = new_thinking
    if "supports_reasoning_effort" in caps:
        merged["supports_reasoning_effort"] = bool(caps["supports_reasoning_effort"])
    with db.tx() as cur:
        cur.execute("UPDATE model_profiles SET capabilities_json=? WHERE id=?",
                    (json.dumps(merged, ensure_ascii=False), profile_id))
    return merged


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
        "capabilities": profile_capabilities(row),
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
        "capabilities": dict(r.capabilities),
    }


# ---------------------------------------------------------------------------
# 连通性自测
# ---------------------------------------------------------------------------
#: 已知不接受 `thinking` 字段的端点+模型（进程内记忆，避免每次自测都白试一次）。
#: 键含 base_url：同名模型在不同网关可能异构，跨网关误记会把学习结果持久化错。
_REJECTS_THINKING_RE: set[tuple[str, str]] = set()


def _mentions_thinking(text: str) -> bool:
    low = text.lower()
    return any(h in text or h in low for h in ("思考", "thinking", "reasoning_effort"))


def _merge_thinking_states(*states: str) -> str:
    """合并多次探测的学习结果：拒绝是实证（发生过匹配 400），优先于接受；都无证据 → auto。"""
    if any(s == "no" for s in states):
        return "no"
    if any(s == "yes" for s in states):
        return "yes"
    return "auto"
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
               settings: PlatformSettings | None = None,
               db: Database | None = None) -> tuple[bool, str, str, float, bool, str]:
    """返回 `(ok, detail, error, latency_s, thinking_only, thinking_state)`。

    三处都是实测校准出来的：
    - **输出预算 512 而不是 16**：`glm-5.3-flash` 这类"始终思考"的模型会把小预算全花在
      reasoning 上、正文为空——那是预算问题，不是故障；报成故障会把可用模型说成不可用；
    - **`thinking` 字段按模型决定要不要带**：该模型对 `{"type":"disabled"}` 直接 400（错误码 1210）；
    - **正文为空但 reasoning 非空 → 仍算连通**，但把"仅思考"如实标出来，不假装拿到了回答。

    `thinking_state` 是 thinking 能力学习结果（056 T031/R4）：
    - "yes"：实际发送了 thinking 且网关接受（2xx）；
    - "no"：实际发送了 thinking 且收到文案匹配的 400（或该端点+模型此前已实测拒绝）；
    - ""：无证据（鉴权/网络/其它错误）——不得从无关失败猜测能力。
    """
    url = base_url.rstrip("/") + "/chat/completions"
    blocked = validate_endpoint(base_url, settings, db)
    if blocked:
        return False, blocked, "endpoint rejected by SSRF policy", 0.0, False, ""
    content: list[dict] = []
    if with_image:
        content.append({"type": "image_url",
                        "image_url": {"url": f"data:image/jpeg;base64,{_probe_jpeg()}"}})
    content.append({"type": "text", "text": "这张图里主要是什么颜色？只回答颜色。" if with_image else "回答 OK"})
    body = {"model": model, "messages": [{"role": "user", "content": content}],
            "max_tokens": max_tokens, "temperature": 0.0}
    mem_key = (base_url.rstrip("/"), model)
    sent_thinking = mem_key not in _REJECTS_THINKING_RE
    if sent_thinking:
        body["thinking"] = {"type": "disabled"}
    t0 = time.time()
    try:
        resp = requests.post(url, json=body, timeout=timeout,
                             headers={"Authorization": f"Bearer {api_key}"},
                             allow_redirects=False)
    except requests.exceptions.RequestException as exc:
        return False, "model_unreachable", redact(str(exc))[:200], time.time() - t0, False, ""
    latency = time.time() - t0
    if resp.is_redirect:
        return False, "model_url_blocked", "endpoint returned a redirect", latency, False, ""
    if resp.status_code in (401, 403):
        return False, "model_auth_failed", f"HTTP {resp.status_code}", latency, False, ""
    if resp.status_code == 400 and sent_thinking and _mentions_thinking(resp.text or ""):
        # 该模型"始终思考"、不接受关闭开关：去掉字段立即重试，并记住这个端点+模型。
        # 拒绝真实发生过 → 学习结果就是 "no"（与重试是否成功无关）。
        _REJECTS_THINKING_RE.add(mem_key)
        ok, detail, err, lat, thinking_only, _state = _post_chat(
            base_url, api_key, model, with_image=with_image, timeout=timeout,
            max_tokens=max_tokens, settings=settings, db=db)
        return ok, detail, err, lat, thinking_only, "no"
    if resp.status_code >= 400:
        return (False, "http_error", f"HTTP {resp.status_code}: {redact(resp.text or '')[:300]}",
                latency, False, "")
    # 2xx：发过 thinking 即被网关接受 → "yes"；没发（已学到拒绝）→ 维持 "no"。
    state = "yes" if sent_thinking else "no"
    try:
        choice = (resp.json().get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        text = (msg.get("content") or "").strip()
        reasoning = (msg.get("reasoning_content") or "").strip()
    except ValueError:
        return False, "http_error", "响应体不是 JSON", latency, False, state
    if text:
        return True, text[:120], "", latency, False, state
    if reasoning:
        return True, f"（仅思考无正文）{reasoning[-120:]}", "", latency, True, state
    return False, "http_error", "返回内容为空", latency, False, state


def dns_verdict(base_url: str) -> dict:
    """解析端点域名并分类（056 诊断根因化）：公网 / 保留段 fake-IP / 私网 / 解析失败。

    本机 DNS 代理（fake-IP 模式）会把公网域名解析到 198.18.0.0/15 保留段；
    SSRF 门按策略拦截保留地址——**端点本身可能是好的公网网关**。诊断必须把
    这两种情形分开，否则用户只看到"调用失败"，无从行动。
    """
    host = (urlparse(str(base_url or "").strip()).hostname or "").strip().lower().rstrip(".")
    if not host:
        return {"class": "missing", "ips": [], "host": host}
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError as exc:
        return {"class": "dns_fail", "ips": [], "host": host, "detail": str(exc)[:120]}
    ips = sorted({i[4][0] for i in infos})
    fake_net = ipaddress.ip_network("198.18.0.0/15")
    addrs = []
    for ip in ips:
        try:
            addrs.append(ipaddress.ip_address(ip))
        except ValueError:
            continue
    if any(a in fake_net for a in addrs):
        cls = "reserved_fake_ip"
    elif addrs and all(a.is_private or a.is_loopback or a.is_link_local or a.is_reserved
                       for a in addrs):
        cls = "private"
    elif addrs and any(a.is_private or a.is_loopback or a.is_link_local or a.is_reserved
                       for a in addrs):
        cls = "mixed"
    else:
        cls = "public"
    return {"class": cls, "ips": ips, "host": host}


def explain_block(base_url: str, settings: PlatformSettings | None = None,
                  db: Database | None = None) -> dict:
    """model_url_blocked 的双语根因 + 处置（加法字段，不改既有错误码契约）。"""
    parsed = urlparse(str(base_url or "").strip())
    allow_http = True if settings is None else bool(settings.allow_insecure_model_urls)
    if parsed.scheme == "http" and not allow_http:
        zh, en = ("生产模式只允许 HTTPS 模型端点。", "Production only allows HTTPS model endpoints.")
        rz = "把网关地址改为 https://…（或仅开发环境显式 PANOPTES_ALLOW_INSECURE_MODEL_URLS=1）。"
        re_ = "Use an https:// gateway URL (or dev-only PANOPTES_ALLOW_INSECURE_MODEL_URLS=1)."
    elif parsed.username or parsed.password:
        zh, en = ("URL 内嵌了账号口令，安全策略拒绝。", "URL embeds credentials; refused by policy.")
        rz, re_ = ("把凭证移到 API Key 输入框，不要写进 URL。",
                   "Move credentials to the API Key field, never into the URL.")
    else:
        v = dns_verdict(base_url)
        if v["class"] == "reserved_fake_ip":
            ips = ", ".join(v["ips"][:3])
            zh = (f"域名被本机 DNS 代理解析到保留段 {ips}（fake-IP）：端点本身是公网网关，"
                  "但安全闸看到保留地址按策略拦截。容器与宿主同口径。")
            en = (f"The local DNS proxy resolves this domain to reserved range {ips} (fake-IP): "
                  "the endpoint is a public gateway, but the SSRF gate blocks reserved addresses.")
            rz = ("把该域名加入模型端点白名单（管理台免重启，或 PANOPTES_MODEL_URL_ALLOWED_HOSTS），"
                  "或修正本机/容器 DNS 使其解析真实 IP。")
            re_ = ("Allowlist this host (admin UI, no restart, or PANOPTES_MODEL_URL_ALLOWED_HOSTS), "
                   "or fix host/container DNS to resolve the real IP.")
        elif v["class"] in ("private", "mixed"):
            zh = "端点解析到私网/环回/保留地址：云上直连内网会把平台变成跳板，策略拒绝。"
            en = "Endpoint resolves to private/loopback/reserved addresses; refused (SSRF pivot risk)."
            rz = "改用公网 HTTPS 网关；确需本地端点仅限开发环境显式放宽（生产不推荐）。"
            re_ = "Use a public HTTPS gateway; local endpoints only via explicit dev-only relaxation."
        elif v["class"] == "dns_fail":
            zh = f"域名解析失败：{v.get('detail', '')}"
            en = f"DNS resolution failed: {v.get('detail', '')}"
            rz = "检查域名拼写与本机/容器 DNS；离线环境需可达的解析或 hosts 钉扎。"
            re_ = "Check spelling and host/container DNS; offline needs reachable resolver or hosts pin."
        else:
            zh = "端点被安全策略拒绝（协议/凭证/重定向之一）。"
            en = "Endpoint refused by security policy (scheme/credentials/redirect)."
            rz = "使用公网 HTTPS、不带内嵌凭证、不返回重定向的网关地址。"
            re_ = "Use a public HTTPS gateway without embedded credentials or redirects."
    return {"root_cause_zh": zh, "root_cause_en": en, "remedy_zh": rz, "remedy_en": re_,
            "dns": dns_verdict(base_url)}


def diagnose(base_url: str, api_key: str, models: list[str] | None = None,
             settings: PlatformSettings | None = None, db: Database | None = None) -> dict:
    """一键连接诊断（056）：DNS → SSRF 闸 → 网关凭证/可达 → 模型清单，逐步判定。

    只读、最多一次真实 HTTP（GET /models）；每步给双语结论 + 处置。
    失败不伪装成功；依赖步骤在上游失败时 skip 并说明。
    """
    models = [str(m).strip() for m in (models or []) if str(m).strip()]
    steps: list[dict] = []

    def add(sid, status, zh, en, rz="", re_=""):
        steps.append({"id": sid, "status": status, "zh": zh, "en": en,
                      "remedy_zh": rz, "remedy_en": re_})

    v = dns_verdict(base_url)
    if v["class"] == "public":
        add("dns", "ok", f"域名解析到公网地址：{', '.join(v['ips'][:3])}",
            f"Domain resolves to public addresses: {', '.join(v['ips'][:3])}")
    elif v["class"] == "reserved_fake_ip":
        ex = explain_block(base_url, settings, db)
        add("dns", "warn", ex["root_cause_zh"], ex["root_cause_en"],
            ex["remedy_zh"], ex["remedy_en"])
    elif v["class"] == "missing":
        add("dns", "fail", "缺少网关地址。", "Missing gateway base_url.",
            "填写 base_url。", "Fill in base_url.")
    else:
        ex = explain_block(base_url, settings, db)
        add("dns", "fail", ex["root_cause_zh"], ex["root_cause_en"],
            ex["remedy_zh"], ex["remedy_en"])

    blocked = validate_endpoint(base_url, settings, db)
    if not blocked:
        add("ssrf", "ok", "安全闸放行（协议/凭证/地址族/白名单均过）。",
            "Security gate passed (scheme/credentials/address family/allowlist).")
    else:
        ex = explain_block(base_url, settings, db)
        add("ssrf", "fail", ex["root_cause_zh"], ex["root_cause_en"],
            ex["remedy_zh"], ex["remedy_en"])

    if blocked or not base_url:
        add("gateway", "skip", "上游失败，未发起网关请求。", "Upstream failed; no gateway request made.")
        add("models", "skip", "上游失败，未核对模型清单。", "Upstream failed; model list not checked.")
    else:
        lm = list_models(base_url, api_key, settings=settings, db=db)
        if lm.get("ok"):
            add("gateway", "ok", f"网关可达且凭证被接受（/models 返回 {len(lm.get('models', []))} 个模型）。",
                f"Gateway reachable and credentials accepted (/models returned {len(lm.get('models', []))} models).")
        elif lm.get("error_code") == "model_auth_failed":
            add("gateway", "fail", lm.get("note", "网关拒绝凭证。"),
                "Gateway rejected the credentials (HTTP 401/403).",
                "核对 Key 是否属于该网关、是否过期；保存后接口不回显，必要时重新粘贴。",
                "Verify the Key belongs to this gateway and is not expired; saved keys are never echoed, re-paste if needed.")
        elif not lm.get("supported"):
            add("gateway", "warn", lm.get("note", "网关不支持 /models。"),
                lm.get("note", "Gateway does not support /models."),
                "手工填写模型名；用「测试连通性」做真实极小调用验证。",
                "Enter model names manually; verify with a real minimal call via Test connectivity.")
        else:
            add("gateway", "fail", lm.get("note", "网关请求失败。"),
                lm.get("note", "Gateway request failed."),
                "检查网络/DNS/代理；域名解析到保留段时见 DNS 步处置。",
                "Check network/DNS/proxy; if the domain resolves to reserved range see the DNS step remedy.")
        if not lm.get("ok"):
            add("models", "skip", "网关步未通过，未核对模型清单。", "Gateway step not ok; model list not checked.")
        elif not models:
            add("models", "skip", "未指定要核对的模型名。", "No model names supplied to check.")
        else:
            missing = [m for m in models if m not in lm.get("models", [])]
            if missing:
                add("models", "warn", f"清单中未见：{', '.join(missing)}",
                    f"Not in gateway list: {', '.join(missing)}",
                    "网关可能不公开全部模型；用「测试连通性」对该模型做真实调用确认。",
                    "Gateway may not list all models; confirm with a real call via Test connectivity.")
            else:
                add("models", "ok", f"所需模型均在网关清单：{', '.join(models)}",
                    f"All requested models present: {', '.join(models)}")
    ok = all(s["status"] != "fail" for s in steps)
    return {"ok": ok, "steps": steps, "dns": v}


def probe(base_url: str, api_key: str, model: str,
          settings: PlatformSettings | None = None,
          db: Database | None = None) -> dict:
    """对给定端点做一次真实极小调用，并给出**可据以行动**的结论。

    先按多模态发；若失败再退回纯文本，用来区分"凭证/网络问题"与"该模型不支持图像"——
    这两种失败的处置完全不同，混成一个"测试失败"等于把诊断责任推给用户。

    响应加法 `capabilities`（056 T031）：本次测试的 thinking 能力学习结果
    （`supports_thinking ∈ auto/yes/no`）；档案级聚合与持久化在 `probe_profile`。
    """
    if not base_url or not model:
        return {"ok": False, "error_code": "model_config_invalid", "error": "base_url 与模型名必填",
                "capabilities": {"supports_thinking": "auto"}}
    if not api_key:
        return {"ok": False, "error_code": "model_auth_failed", "error": "缺少 API Key",
                "capabilities": {"supports_thinking": "auto"}}
    blocked = validate_endpoint(base_url, settings, db)
    if blocked:
        ex = explain_block(base_url, settings, db)
        return {"ok": False, "error_code": blocked,
                "error": "该端点指向本机/私网/非 HTTPS 地址，已被平台安全策略拒绝。",
                "root_cause_zh": ex["root_cause_zh"], "root_cause_en": ex["root_cause_en"],
                "remedy_zh": ex["remedy_zh"], "remedy_en": ex["remedy_en"],
                "capabilities": {"supports_thinking": "auto"}}

    ok, detail, err, latency, thinking_only, state1 = _post_chat(
        base_url, api_key, model, with_image=True, settings=settings, db=db)
    if ok:
        note = ("已发送一张合成测试图并收到回复：该端点接受图像输入。"
                "此测试不评估模型在真实素材上的判定质量。")
        if thinking_only:
            note += "（该模型始终思考，本次正文在 reasoning 字段里——连通与视觉通过，但请留意单次输出预算。）"
        return {"ok": True, "latency_ms": int(latency * 1000), "model": model, "reply": detail,
                "probe": "vision", "thinking_only": thinking_only, "note": note,
                "capabilities": {"supports_thinking": state1 or "auto"}}
    if detail in ("model_auth_failed", "model_unreachable"):
        remedy = (
            ("核对 Key 是否属于该网关、是否过期；保存后接口不回显，必要时重新粘贴。",
             "Verify the Key belongs to this gateway and is not expired; saved keys are never echoed, re-paste if needed.")
            if detail == "model_auth_failed" else
            ("检查网络/DNS/代理；域名被本机 DNS 代理解析到保留段时，把该域名加入白名单或修正 DNS。",
             "Check network/DNS/proxy; if the local DNS proxy resolves the domain to a reserved range, allowlist the host or fix DNS."))
        return {"ok": False, "error_code": detail, "error": err, "latency_ms": int(latency * 1000),
                "remedy_zh": remedy[0], "remedy_en": remedy[1],
                "capabilities": {"supports_thinking": state1 or "auto"}}

    # 多模态失败：再试一次纯文本，以分离"缺视觉"与"别的错"
    ok2, detail2, err2, latency2, _, state2 = _post_chat(
        base_url, api_key, model, with_image=False, settings=settings, db=db)
    state = _merge_thinking_states(state1, state2)
    if ok2:
        return {
            "ok": False, "error_code": "model_vision_missing", "latency_ms": int(latency2 * 1000),
            "error": f"纯文本调用成功，带图调用失败（{detail}）",
            "note": "该端点可用，但这个模型不接受图像输入；本平台的分析依赖多模态，请换一个视觉模型。",
            "capabilities": {"supports_thinking": state},
        }
    return {"ok": False, "error_code": "model_test_failed", "latency_ms": int(latency2 * 1000),
            "error": f"带图：{detail}；纯文本：{detail2}（{err2}）",
            "capabilities": {"supports_thinking": state}}


def suggest_roles(ids: list[str]) -> dict:
    """快/强模型默认建议（056 一键化设计）：名称启发式，**只是默认值不是能力断言**。

    快=含 flash/lite/mini/haiku 之首项；强=含 pro/max/plus 之首项；无匹配=列表首项。
    视觉/thinking 能力不靠名字猜——由保存后的真实带图测试学习（profile_verified）。
    """
    clean = [str(i).strip() for i in (ids or []) if str(i).strip()]
    if not clean:
        return {"suggested_fast": "", "suggested_strong": ""}
    low = [i.lower() for i in clean]

    def pick(words):
        for w in words:
            for i, name in zip(clean, low, strict=True):
                if w in name:
                    return i
        return ""

    fast = pick(("flash", "lite", "mini", "haiku")) or clean[0]
    strong = pick(("pro", "max", "plus")) or clean[0]
    return {"suggested_fast": fast, "suggested_strong": strong}


def list_models(base_url: str, api_key: str,
                settings: PlatformSettings | None = None,
                db: Database | None = None) -> dict:
    """尽力拉取网关的模型清单（`GET {base_url}/models`）。不支持就明说，不假装。"""
    if not base_url:
        return {"ok": False, "supported": False, "models": [], "note": "缺少 base_url"}
    blocked = validate_endpoint(base_url, settings, db)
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
    return {"ok": True, "supported": True, "models": sorted(set(ids)), "note": "",
            **suggest_roles(ids)}


def probe_profile(base_url: str, api_key: str, models: list[str],
                  settings: PlatformSettings | None = None,
                  db: Database | None = None, profile_id: str = "") -> dict:
    """档案测试：对快/强模型分别发起带图调用（同模型去重）。

    为什么不是只测一个：快/强可能来自不同模型，只测快的会让 P3 的强模型带着
    "没验证过"进入真实分析。全部通过才返回 `vision_ok=true`。

    056 T031：聚合各模型的 thinking 学习结果为档案级能力映射
    （全部拒绝→no；全部接受→yes；混合/未知→auto，交给运行时逐模型探测），
    响应加法 `capabilities` 字段；传 `db`+`profile_id` 时持久化到
    `model_profiles.capabilities_json`（V36）。能力学习不触碰验证指纹（R4）。
    """
    ordered: list[str] = []
    for m in models:
        name = str(m or "").strip()
        if name and name not in ordered:
            ordered.append(name)
    if not ordered:
        return {"ok": False, "vision_ok": False, "models": [],
                "error_code": "model_config_invalid", "error": "档案没有可测试的模型名",
                "capabilities": {"supports_thinking": "auto", "supports_reasoning_effort": False}}
    results = []
    for name in ordered:
        r = probe(base_url, api_key, name, settings=settings, db=db)
        results.append({"model": name, **r})
    ok = all(r.get("ok") and r.get("probe") == "vision" for r in results)
    failed = [r for r in results if not (r.get("ok") and r.get("probe") == "vision")]
    states = [(r.get("capabilities") or {}).get("supports_thinking", "auto") for r in results]
    known = [s for s in states if s in ("yes", "no")]
    if known and all(s == "no" for s in known):
        agg = "no"
    elif known and all(s == "yes" for s in known):
        agg = "yes"
    else:
        agg = "auto"
    caps: dict = {"supports_thinking": agg}
    if db is not None and profile_id:
        # 持久化返回合并后的档案能力；档案不存在时返回 {}（诚实 no-op），
        # 此时响应仍带上本次实测学到的能力，不假装"没学到"。
        caps = persist_profile_capabilities(db, profile_id, caps) or caps
    note = ("全部模型通过带图测试。" if ok else "至少一个模型未通过带图测试；该档案不能用于全流程分析。")
    return {
        "ok": ok, "vision_ok": ok, "tested_at": _now(),
        "models": results,
        "capabilities": caps,
        "error_code": "" if ok else (failed[0].get("error_code") or "model_vision_missing"),
        "note": note,
    }


def _now() -> str:
    from datetime import datetime

    return datetime.now().astimezone().isoformat(timespec="seconds")

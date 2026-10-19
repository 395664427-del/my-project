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
import io
import time
from dataclasses import dataclass, field

import requests

from ..llm.credentials import CredentialError, get_gateway, redact
from .config import PlatformSettings
from .db import Database
from . import repo
from .secrets import SecretBox, SecretBoxError, mask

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
        "notes_zh": "API Key 在火山方舟控制台签发。若你的账号走专属网关（…volceapi.com/v1），把 base_url 改成网关地址即可；也可用「读取本机 Kimi Code CLI 配置」自动带出。",
        "notes_en": "Issue an API key in the Volcano Ark console. If your account uses a dedicated gateway (…volceapi.com/v1), replace base_url with it, or use “Import local Kimi Code CLI config”.",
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
        source=source, preset=row.get("preset", ""), label=row.get("label", "") or row.get("preset", ""),
        kind=row.get("kind", "openai"), base_url=row.get("base_url", ""), api_key=key,
        api_key_hint=row.get("api_key_hint", ""), models=list(row.get("models") or []),
        fast_model=row.get("fast_model", ""), strong_model=row.get("strong_model", ""),
        vision=bool(row.get("vision", 1)),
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
            fast_default: str, strong_default: str, lang: str = "zh") -> Resolved:
    """解析某用户这次要用的模型端点（优先级见模块 docstring）。

    `lang` 只影响**说明文字**的语言（FR-034：面向用户的文案必须双语齐备）。
    """
    pol = policy(db, settings)

    row = repo.get_model_config(db, "user", user_id)
    if row and row.get("enabled") and pol.get("allow_user_config", True):
        r = _from_row(row, box, "user")
        if r.base_url and r.api_key:
            r.fast_model = r.fast_model or fast_default
            r.strong_model = r.strong_model or strong_default
            return r

    row = repo.get_model_config(db, "system")
    if row and row.get("enabled") and pol.get("allow_system_models", True):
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


def public_view(r: Resolved) -> dict:
    """给接口的**掩码**视图（永不包含 api_key）。"""
    return {
        "source": r.source, "preset": r.preset, "label": r.label, "kind": r.kind,
        "base_url": r.base_url, "api_key_hint": r.api_key_hint, "models": list(r.models),
        "fast_model": r.fast_model, "strong_model": r.strong_model, "vision": r.vision,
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
               timeout: float = 60.0, max_tokens: int = 512) -> tuple[bool, str, str, float, bool]:
    """返回 `(ok, detail, error, latency_s, thinking_only)`。

    三处都是实测校准出来的：
    - **输出预算 512 而不是 16**：`glm-5.3-flash` 这类"始终思考"的模型会把小预算全花在
      reasoning 上、正文为空——那是预算问题，不是故障；报成故障会把可用模型说成不可用；
    - **`thinking` 字段按模型决定要不要带**：该模型对 `{"type":"disabled"}` 直接 400（错误码 1210）；
    - **正文为空但 reasoning 非空 → 仍算连通**，但把"仅思考"如实标出来，不假装拿到了回答。
    """
    url = base_url.rstrip("/") + "/chat/completions"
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
                             headers={"Authorization": f"Bearer {api_key}"})
    except requests.exceptions.RequestException as exc:
        return False, "model_unreachable", redact(str(exc))[:200], time.time() - t0, False
    latency = time.time() - t0
    if resp.status_code in (401, 403):
        return False, "model_auth_failed", f"HTTP {resp.status_code}", latency, False
    if resp.status_code == 400 and "thinking" in body and _mentions_thinking(resp.text or ""):
        # 该模型"始终思考"、不接受关闭开关：去掉字段立即重试，并记住这个模型
        _REJECTS_THINKING_RE.add(model)
        return _post_chat(base_url, api_key, model, with_image=with_image, timeout=timeout,
                          max_tokens=max_tokens)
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


def probe(base_url: str, api_key: str, model: str) -> dict:
    """对给定端点做一次真实极小调用，并给出**可据以行动**的结论。

    先按多模态发；若失败再退回纯文本，用来区分"凭证/网络问题"与"该模型不支持图像"——
    这两种失败的处置完全不同，混成一个"测试失败"等于把诊断责任推给用户。
    """
    if not base_url or not model:
        return {"ok": False, "error_code": "model_config_invalid", "error": "base_url 与模型名必填"}
    if not api_key:
        return {"ok": False, "error_code": "model_auth_failed", "error": "缺少 API Key"}

    ok, detail, err, latency, thinking_only = _post_chat(base_url, api_key, model, with_image=True)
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
    ok2, detail2, err2, latency2, _ = _post_chat(base_url, api_key, model, with_image=False)
    if ok2:
        return {
            "ok": False, "error_code": "model_vision_missing", "latency_ms": int(latency2 * 1000),
            "error": f"纯文本调用成功，带图调用失败（{detail}）",
            "note": "该端点可用，但这个模型不接受图像输入；本平台的分析依赖多模态，请换一个视觉模型。",
        }
    return {"ok": False, "error_code": "model_test_failed", "latency_ms": int(latency2 * 1000),
            "error": f"带图：{detail}；纯文本：{detail2}（{err2}）"}


def list_models(base_url: str, api_key: str) -> dict:
    """尽力拉取网关的模型清单（`GET {base_url}/models`）。不支持就明说，不假装。"""
    if not base_url:
        return {"ok": False, "supported": False, "models": [], "note": "缺少 base_url"}
    url = base_url.rstrip("/") + "/models"
    try:
        resp = requests.get(url, timeout=20.0, headers={"Authorization": f"Bearer {api_key}"})
    except requests.exceptions.RequestException as exc:
        return {"ok": False, "supported": False, "models": [],
                "note": f"无法连接：{redact(str(exc))[:160]}"}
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

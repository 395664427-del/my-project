"""具体模型目录（DSH 式"选模型而不是选厂商"）。

**单一事实源**：某个端点能选哪些模型，由网关 `GET {base_url}/models` 的实时列表决定
（短缓存，避免每次开页都打网关）；网关不支持 /models 时回落到档案自存的模型清单，
并如实标注 `source=profile`。显示元数据（双语名/视觉/上下文声明）来自数据文件
`model_catalog.json` + 管理设置 `model_catalog_meta` 覆盖——**换网关、加模型都不改代码**。

诚实边界：
- 元数据里的 `vision` 是**声明**（预设/实测/管理员填写），`null` = 未验证，界面不得宣称支持视觉；
- 档案未过多模态测试（`verified=false`）时，条目仍列出但前端应提示"先测试"；
- 拉取失败不假装成功：notes 里给出服务端原文。
"""

from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime
from pathlib import Path

from . import modelconfig, repo
from .config import PlatformSettings
from .db import Database
from .secrets import SecretBox, SecretBoxError

_META_FILE = Path(__file__).with_name("model_catalog.json")
_CACHE_TTL_S = 300.0
#: key = (base_url, sha256(api_key)[:16]) → (过期时刻, list_models 结果)
_FETCH_CACHE: dict[tuple[str, str], tuple[float, dict]] = {}

#: 路由前缀 → 双语路由名（与 DSH 的"GLM 5.3（腾讯路由）"同口径）。
_ROUTE_LABELS: dict[str, tuple[str, str]] = {
    "baidu": ("百度路由", "Baidu route"),
    "dashscope": ("通义路由", "DashScope route"),
    "tencent": ("腾讯路由", "Tencent route"),
    "volcengine": ("火山路由", "Volcengine route"),
    "zhipu": ("智谱路由", "Zhipu route"),
    "moonshot": ("Moonshot 路由", "Moonshot route"),
}


def _meta_defaults() -> dict:
    try:
        data = json.loads(_META_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, dict)} if isinstance(data, dict) else {}


def meta_map(db: Database) -> dict:
    """显示元数据 = 数据文件默认 ← 管理设置 `model_catalog_meta`（JSON 对象）覆盖。"""
    merged = _meta_defaults()
    raw = repo.get_settings_map(db).get("model_catalog_meta")
    if raw:
        try:
            override = json.loads(raw) if isinstance(raw, str) else raw
        except (ValueError, TypeError):
            override = None
        if isinstance(override, dict):
            for mid, item in override.items():
                if isinstance(item, dict):
                    base = dict(merged.get(str(mid)) or {})
                    base.update(item)
                    merged[str(mid)] = base
    return merged


def _fetch_models(base_url: str, api_key: str, settings: PlatformSettings,
                  db: Database) -> dict:
    key = (base_url.rstrip("/"), hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:16])
    now = time.monotonic()
    hit = _FETCH_CACHE.get(key)
    if hit and hit[0] > now:
        return hit[1]
    result = modelconfig.list_models(base_url, api_key, settings=settings, db=db)
    _FETCH_CACHE[key] = (now + _CACHE_TTL_S, result)
    return result


def _pretty_id(mid: str) -> str:
    """没有元数据时的兜底显示名：首字母大写、连字符转空格（不改 ID 本身）。"""
    return " ".join(part.capitalize() for part in mid.replace("-", " ").split()) or mid


def entry_meta(mid: str, meta: dict) -> dict:
    """取一个模型 ID 的显示元数据。

    完整 ID（含 `route/base`）的条目优先——允许按路由单独声明能力/备注；
    否则路由条目继承 base 的声明并加路由后缀。`vision=null` = 未验证。
    """
    full = dict(meta.get(mid) or {})
    route, _, base_id = mid.partition("/")
    if full:
        base = full
        label_zh = base.get("label_zh") or _pretty_id(mid)
        label_en = base.get("label_en") or _pretty_id(mid)
    elif base_id and route in _ROUTE_LABELS:
        base = dict(meta.get(base_id) or {})
        rz, re_ = _ROUTE_LABELS[route]
        label_zh = f"{base.get('label_zh') or _pretty_id(base_id)}（{rz}）"
        label_en = f"{base.get('label_en') or _pretty_id(base_id)} ({re_})"
    else:
        base = dict(meta.get(mid) or {})
        label_zh = base.get("label_zh") or _pretty_id(mid)
        label_en = base.get("label_en") or _pretty_id(mid)
    vision = base.get("vision")
    context = base.get("context")
    return {
        "label_zh": label_zh,
        "label_en": label_en,
        "vision": vision if isinstance(vision, bool) else None,
        "context": context if isinstance(context, int) and context > 0 else None,
        "tier": str(base.get("tier") or ""),
        "note_zh": str(base.get("note_zh") or ""),
        "note_en": str(base.get("note_en") or ""),
        "vision_probed_at": str(base.get("vision_probed_at") or ""),
    }


def catalog(db: Database, settings: PlatformSettings, box: SecretBox, *,
            user_id: str, lang: str = "zh") -> dict:
    """当前用户可选的具体模型清单：每个可用档案 × 该端点的模型列表。

    同一模型在不同档案（网关/路由）下是**不同条目**——与 DSH 的路由式列表同口径。
    没有任何档案但本机网关可用时，以 `profile_id=""` 列本机网关的模型（选择后只传
    `model`，resolve 会落到本机网关 + 覆盖）。
    """
    pol = modelconfig.policy(db, settings)
    rows: list[dict] = []
    if pol.get("allow_user_config", True):
        rows.extend(r for r in repo.list_model_profiles(db, "user", user_id) if r.get("enabled"))
    if pol.get("allow_system_models", True):
        sys_row = repo.get_default_model_profile(db, "system", "")
        if sys_row and sys_row.get("enabled") and not any(r["id"] == sys_row["id"] for r in rows):
            rows.append(sys_row)

    meta = meta_map(db)
    entries: list[dict] = []
    notes: list[str] = []

    def add_row(row: dict, profile_id: str, provider: str) -> None:
        try:
            api_key = box.decrypt(row.get("api_key_enc", ""))
        except SecretBoxError:
            notes.append(f"{provider}: 密钥无法解密，跳过" if lang == "zh"
                         else f"{provider}: key cannot be decrypted, skipped")
            return
        base_url = str(row.get("base_url") or "")
        if not (base_url and api_key):
            return
        fetched = _fetch_models(base_url, api_key, settings, db)
        ok = bool(fetched.get("ok"))
        ids = list(fetched.get("models") or []) if ok else list(row.get("models") or [])
        if not ok and fetched.get("note"):
            notes.append(f"{provider}: {fetched['note']}")
        verified = modelconfig.profile_verified(row)
        for mid in ids:
            mid = str(mid)
            if not mid:
                continue
            entries.append({
                "id": mid,
                "profile_id": profile_id,
                "provider": provider,
                "verified": verified,
                "source": "gateway" if ok else "profile",
                "fast": mid == row.get("fast_model"),
                "strong": mid == row.get("strong_model"),
                **entry_meta(mid, meta),
            })

    for row in rows:
        add_row(row, row["id"], str(row.get("name") or row.get("label") or row.get("preset") or row["id"]))

    if not rows and pol.get("allow_local_gateway", True):
        local = modelconfig._from_local(settings, lang)
        if local and local.base_url and local.api_key:
            fetched = _fetch_models(local.base_url, local.api_key, settings, db)
            if fetched.get("ok"):
                for mid in fetched.get("models") or []:
                    entries.append({"id": str(mid), "profile_id": "", "provider": local.label,
                                    "verified": False, "source": "gateway",
                                    "fast": False, "strong": False, **entry_meta(str(mid), meta)})
            elif fetched.get("note"):
                notes.append(f"{local.label}: {fetched['note']}")

    return {
        "entries": entries,
        "notes": notes,
        "cache_ttl_s": int(_CACHE_TTL_S),
        "fetched_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }

"""场景适配门禁：先认场景，再决定用哪个场景包。

背景（2026-11-01 实测）：铁路 19s 视频走 A3，场景包仍是 `traffic`，报告写成
「机动车—行人近距冲突」，把铁轨上的行人算成机动车冲突。根因不是模型不行，
而是**没有任何一步检查"这个包适不适合这个场景"**。

这里只做一件事：用 2–3 帧问一次闭集问题，判定视频属于哪类场景；
结论缓存在 `videos.media_meta_json.scene_probe`，同一条视频只判一次。

不解包、不做事件定性、不参与测量——它只是给"要不要用这个场景包"提供依据。
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

DOMAINS = ("road_traffic", "rail_transit", "indoor_public", "other")

DOMAIN_LABEL = {
    "road_traffic": ("道路交通（机动车/非机动车/行人混合路面）", "road traffic"),
    "rail_transit": ("铁路/轨道（铁轨、站台、列车）", "railway / rail transit"),
    "indoor_public": ("室内公共场所（站厅、商场、通道）", "indoor public space"),
    "other": ("其他场景（水域、工地、野外等）", "other"),
}

# 场景包能处理的场景类型。不在集合里的 -> 明确拒绝，而不是硬跑。
PACK_DOMAINS: dict[str, set[str]] = {
    "traffic": {"road_traffic"},
    "road_debris": {"road_traffic"},
    "wrong_way": {"road_traffic"},
    # 统计只数人和车，站厅/铁路也能数
    "flow_stats": {"road_traffic", "rail_transit", "indoor_public"},
    # 区域监测是通用几何判据，任何固定机位都能用
    "zone_intrusion": set(DOMAINS),
    # 铁路轨道侵入：只用于铁路/轨道场景
    "rail_intrusion": {"rail_transit"},
}

_QUESTION = (
    "这是一段监控视频的抽样帧。只判断场景类型，四选一：\n"
    "A 道路交通（机动车道、路口、高速）\n"
    "B 铁路/轨道（铁轨、列车、站台）\n"
    "C 室内公共场所（站厅、商场、通道、地下空间）\n"
    "D 其他（水域、工地、野外等）\n"
    "只输出一个字母：A、B、C 或 D。不要输出任何其他字符。"
)

_LETTER = {"A": "road_traffic", "B": "rail_transit", "C": "indoor_public", "D": "other"}


def cached(settings, db, tenant_id: str, user_id: str, video: dict) -> dict | None:
    """读缓存；没有就返回 None（不写库）。"""
    meta = video.get("media_meta_json") or {}
    if isinstance(meta, str):
        try:
            meta = json.loads(meta)
        except (TypeError, ValueError):
            meta = {}
    hit = (meta or {}).get("scene_probe")
    return hit if isinstance(hit, dict) and hit.get("domain") in DOMAINS else None


def _save(db, tenant_id: str, user_id: str, video: dict, payload: dict) -> None:
    meta = video.get("media_meta_json") or {}
    if isinstance(meta, str):
        try:
            meta = json.loads(meta)
        except (TypeError, ValueError):
            meta = {}
    meta = dict(meta or {})
    meta["scene_probe"] = payload
    try:
        with db.tx() as cur:
            cur.execute(
                "UPDATE videos SET media_meta_json = ? WHERE id = ? AND tenant_id = ? AND user_id = ?",
                (json.dumps(meta, ensure_ascii=False), str(video.get("id") or ""),
                 tenant_id, user_id),
            )
    except Exception:  # noqa: BLE001 - 缓存写失败不影响判定结果
        pass


def probe(settings, resolved, db, *, tenant_id: str, user_id: str, video: dict,
          lang: str = "zh") -> dict | None:
    """抽 3 帧问一次场景类型；成功返回 {domain, label, confidence, evidence}，失败返回 None。

    失败（没模型/没视频/解析不出）一律返回 None——调用方据此**放行**，
    因为"判不出来"不等于"不适用"，不能拿没证据的判断去拦用户。
    """
    from ..media import frames as frames_mod
    from ..llm.client import LLMClient, RunConfig
    from ..llm.credentials import Gateway
    from .core import _video_path  # 复用同一套路径解析

    if not (resolved and getattr(resolved, "configured", False)
            and getattr(resolved, "vision_ok", False)):
        return None
    path = _video_path(settings, video)
    if path is None:
        return None
    duration = float(video.get("duration_s") or 0.0)
    if duration <= 0:
        return None
    try:
        extracted = frames_mod.extract(
            path, 0.0, duration, fps=min(3.0 / duration, 1.0), width=640,
            dedup=True, max_frames=3, ssim_target_range=(1, 3), triple_only=False)
    except Exception:  # noqa: BLE001
        return None
    payload = list(extracted.b64_jpegs or [])
    if not payload:
        return None
    model = getattr(resolved, "fast_model", "") or getattr(resolved, "strong_model", "")
    if not model:
        return None
    client = LLMClient(
        Gateway(base_url=resolved.base_url, api_key=resolved.api_key, source=resolved.source),
        RunConfig(lang=lang, timeout_s=45.0, max_retries=0, fast_model=model, strong_model=model),
    )
    try:
        result = client.call_vision(payload, _QUESTION, model=model, max_tokens=80, timeout=45.0)
    except Exception:  # noqa: BLE001
        return None
    if not getattr(result, "ok", False):
        return None
    text = str(getattr(result, "text", "") or "").strip()
    domain = ""
    for ch in text[:8]:
        if ch.upper() in _LETTER:
            domain = _LETTER[ch.upper()]
            break
    if not domain:
        return None
    zh, en = DOMAIN_LABEL[domain]
    hit = {
        "domain": domain,
        "label_zh": zh,
        "label_en": en,
        "evidence": text[:120],
        "sampled_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "model": model,
    }
    _save(db, tenant_id, user_id, video, hit)
    return hit


def fit(pack_id: str, domain: str) -> bool:
    """场景包是否适配该场景；未知包按"不限制"处理（不误拦）。"""
    allowed = PACK_DOMAINS.get(str(pack_id or ""))
    if allowed is None:
        return True
    return str(domain or "") in allowed


def generic_fallback(probe: dict) -> dict:
    """场景包不适配时的降级（T153 / FR-094）：不拒绝用户，改走通用观察。

    返回结构直接进 plan 的 `scene_guard` 字段，并给提交层一个**不产生领域结论**
    的任务参数（`mode=scan`）。措辞必须说明"未使用领域判据"，不能假装分析过。
    """
    domain = str((probe or {}).get("domain") or "other")
    label_zh, label_en = DOMAIN_LABEL.get(domain, ("其他场景", "other"))
    return {
        "fit": False,
        "domain": domain,
        "label_zh": label_zh,
        "label_en": label_en,
        "evidence": str((probe or {}).get("evidence") or ""),
        "used_domain_criteria": False,
        "task": {"mode": "scan", "pack": "generic"},
        "note": {
            "zh": (f"该视频判定为「{label_zh}」，当前场景包不适用。本次**未使用领域判据**，"
                   "改为通用扫描观察；需要领域结论请换用对应场景包。"),
            "en": (f"This video looks like {label_en}, so the selected scenario pack does not "
                   "apply. **No domain criteria were used**: this run falls back to a generic "
                   "scan. Choose a matching pack for domain conclusions."),
        },
    }

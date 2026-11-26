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

from ..scenario.packs._domains import DOMAINS, DOMAIN_LABEL, PACK_DOMAINS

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
        # 052 D8b：只读闭集探测给一次瞬时错误重试（5xx/429）；判定失败仍一律放行
        #（"判不出来"≠"不适用"），不改变 scene_guard 的语义。
        RunConfig(lang=lang, timeout_s=45.0, max_retries=1, fast_model=model, strong_model=model),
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


def monitoring_reroute(pack_id: str, domain: str, width: int, height: int) -> dict | None:
    from ..scenario.packs._reroutes import monitoring_reroute as declared

    return declared(pack_id, domain, width, height)


def scene_context(probe: dict, pack_id: str = "") -> dict:
    """Describe a scene-pack mismatch without mapping the scene to an executor.

    043 T064 removes the old fixed ``generic_fallback`` that returned
    ``task.mode=scan/pack=generic``.  A scene probe is knowledge about the media,
    not permission to choose a pipeline.  This function therefore returns only the
    observed scene, a structured capability gap and candidate contexts; it never
    returns a task mode, pack override, tool sequence or executor id.  The same
    ReAct loop (or the caller waiting for a matching pack) decides what to do next.
    """

    domain = str((probe or {}).get("domain") or "other")
    label_zh, label_en = DOMAIN_LABEL.get(domain, ("其他场景", "other"))
    candidates = sorted(
        candidate for candidate, allowed in PACK_DOMAINS.items()
        if domain in allowed and candidate != str(pack_id or "")
    )
    gap_zh = (
        f"该视频判定为「{label_zh}」，而所选场景包「{pack_id or 'unknown'}」不适用。"
        "这是能力/场景缺口，不是执行失败，也不存在场景到执行器的固定映射；"
        "本次未使用任何领域判据。"
    )
    gap_en = (
        f"The video looks like {label_en}, while the selected pack "
        f"“{pack_id or 'unknown'}” does not apply. This is a scene/capability gap, "
        "not an execution failure, and there is no fixed scene-to-executor mapping; "
        "no domain criteria were used."
    )
    return {
        "fit": False,
        "domain": domain,
        "label_zh": label_zh,
        "label_en": label_en,
        "evidence": str((probe or {}).get("evidence") or ""),
        "used_domain_criteria": False,
        "capability_gap": {
            "code": "capability_gap",
            "kind": "scene_pack_mismatch",
            "observed_domain": domain,
            "selected_pack": str(pack_id or ""),
            "detail_zh": gap_zh,
            "detail_en": gap_en,
        },
        "tool_context": {
            "scene": domain,
            "candidate_packs": candidates,
            "selection": "same_react_decides",
            "executor_mapping": None,
        },
        "note": {"zh": gap_zh, "en": gap_en},
    }

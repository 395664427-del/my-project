"""`panoptes doctor agent`（P1）：把静默降级打成可诊断的缺口。

**为什么**：当前最伤的失败不是"报错"，而是"看起来跑通了、其实走的是浅路径"——
模型 URL 被 SSRF 拦后 ReAct 静默回退、无索引时深推理被关、权重没拉取时检测诚实降级、
harness 检索桩永远 `service_unavailable`。这些在日志里都不显眼，却会让"已经写好的路径"
看起来像方案不行。

本模块只做**只读诊断**：不下载权重、不建索引、不调用付费模型（除非显式 `--probe`），
输出 `ok / degraded / blocked / info` 四态与双语一句说明。`blocked` 会让 CLI 非零退出。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

CHECKS: tuple[str, ...] = (
    "db_schema", "gateway", "endpoint", "vision", "weights",
    "frame_cache", "index", "harness_search", "asr", "investigation",
    "darkroom", "ann_backend",
)


def _check(check_id: str, status: str, zh: str, en: str, evidence: Any = None) -> dict[str, Any]:
    return {"id": check_id, "status": status, "summary_zh": zh, "summary_en": en,
            "evidence": evidence}


def _safe(fn: Callable[[], list[dict[str, Any]]]) -> list[dict[str, Any]]:
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001 - doctor 不能因为单项异常整体失败
        return [_check("internal", "degraded",
                       f"诊断项异常：{type(exc).__name__}",
                       f"check raised {type(exc).__name__}")]


def _check_db(db: Any) -> list[dict[str, Any]]:
    if db is None:
        return [_check("db_schema", "info", "未连接数据库（仅检查配置）",
                       "no database connected (config-only doctor)")]
    from ..platform import migrations

    version = int(migrations._version(db))  # noqa: SLF001 - doctor 就是读水位
    latest = 26
    if version >= latest:
        return [_check("db_schema", "ok", f"数据库 schema {version}（≥ {latest}）",
                       f"database schema {version} (>= {latest})", {"version": version})]
    return [_check("db_schema", "degraded",
                   f"数据库 schema {version}，低于 {latest}：V25/V26 未应用",
                   f"database schema {version} < {latest}; V25/V26 not applied",
                   {"version": version, "expected": latest})]


def _check_gateway(settings: Any) -> list[dict[str, Any]]:
    from ..llm.credentials import CredentialError, get_gateway

    try:
        gateway = get_gateway()
    except CredentialError as exc:
        return [_check("gateway", "blocked", f"模型网关不可用：{exc}",
                       f"model gateway unavailable: {exc}")]
    return [_check("gateway", "ok",
                   f"模型网关已配置：{gateway.base_url}（来源 {gateway.source}；凭证不显示）",
                   f"model gateway configured: {gateway.base_url} (source {gateway.source})",
                   {"source": gateway.source})]


def _check_endpoint(settings: Any) -> list[dict[str, Any]]:
    """SSRF 白名单：这正是 ReAct 静默回退的根因，必须单独可见。"""
    from ..llm.credentials import CredentialError, get_gateway
    from ..platform.modelconfig import validate_endpoint

    try:
        gateway = get_gateway()
    except CredentialError as exc:
        return [_check("endpoint", "blocked", f"无法校验端点：{exc}",
                       f"cannot validate endpoint: {exc}")]
    code = validate_endpoint(gateway.base_url, settings)
    allowed = str(getattr(settings, "model_url_allowed_hosts", "") or "")
    if not code:
        return [_check("endpoint", "ok", "端点通过 SSRF/协议校验",
                       "endpoint passes SSRF/protocol validation",
                       {"allowed_hosts": allowed})]
    return [_check("endpoint", "blocked",
                   f"端点被安全策略拦截（{code}）；如为专属网关，设置 "
                   f"PANOPTES_MODEL_URL_ALLOWED_HOSTS",
                   f"endpoint blocked ({code}); set PANOPTES_MODEL_URL_ALLOWED_HOSTS "
                   f"for a dedicated gateway",
                   {"code": code, "allowed_hosts": allowed})]


def _check_vision(db: Any, settings: Any, box: Any, user_id: str) -> list[dict[str, Any]]:
    if db is None or box is None:
        return [_check("vision", "info", "未连接模型档案，视觉能力未诊断",
                       "no model profile; vision not probed")]
    from ..platform import modelconfig

    resolved = modelconfig.resolve(
        db, settings, box, user_id=user_id,
        fast_default="", strong_default="", lang="zh")
    ok = bool(getattr(resolved, "vision", False) and getattr(resolved, "vision_ok", False))
    if ok:
        return [_check("vision", "ok", "视觉档案可用（可做图文判读）",
                       "vision profile available")]
    return [_check("vision", "degraded",
                   "无可用视觉档案：扫描只能取像素，不能语义判读",
                   "no vision profile: sampling only, no interpretation")]


def _check_weights(var_dir: str | Path) -> list[dict[str, Any]]:
    root = Path(var_dir) / "models"
    onnx = list(root.glob("**/*.onnx")) if root.is_dir() else []
    if onnx:
        return [_check("weights", "ok", f"本机模型权重 {len(onnx)} 个",
                       f"{len(onnx)} local model weight(s)", {"count": len(onnx)})]
    return [_check("weights", "degraded",
                   "未发现本机 ONNX 权重：检测/姿态将诚实降级（先跑 scripts/fetch_smallmodel.sh）",
                   "no local ONNX weights: detection/pose degrade honestly")]


def _check_frame_cache() -> list[dict[str, Any]]:
    from ..media import frame_cache

    stats = frame_cache.stats()
    if not frame_cache.enabled():
        return [_check("frame_cache", "degraded",
                       "帧缓存被关闭：重复抽帧将重复解码",
                       "frame cache disabled: repeated extraction decodes again", stats)]
    return [_check("frame_cache", "ok",
                   f"帧缓存开启：{stats['entries']} 条 / {stats['bytes']} 字节",
                   f"frame cache on: {stats['entries']} entries / {stats['bytes']} bytes",
                   stats)]


def _check_index(db: Any, tenant_id: str, user_id: str, video_id: str) -> list[dict[str, Any]]:
    if db is None or not video_id:
        return [_check("index", "info",
                       "未指定 --video，跳过索引状态检查",
                       "no --video; index status skipped")]
    from ..retrieval import segment_repo

    status = segment_repo.index_status(db, tenant_id, user_id, video_id)
    state = str((status or {}).get("status") or "missing")
    tid = str((status or {}).get("index_version") or "")
    if state == "ready":
        return [_check("index", "ok", f"索引 ready（{tid or 'no version'}）",
                       f"index ready ({tid or 'no version'})", status)]
    return [_check("index", "degraded", f"索引状态 {state}：只能做候选退化/单轮抽帧",
                   f"index status {state}: candidate fallback only", status)]


def _check_harness_search() -> list[dict[str, Any]]:
    from .harness.toolkit import build_skopos_tools
    import json

    payload = json.loads(build_skopos_tools()["search_videos_by_text"]("doctor", 1))
    if payload.get("service") == "unavailable":
        return [_check("harness_search", "degraded",
                       "ReAct 检索工具仍是桩（service_unavailable）：循环不能自主语义检索",
                       "ReAct search tools are stubs: the loop cannot search semantically")]
    return [_check("harness_search", "ok", "ReAct 检索工具已接数据面",
                   "ReAct search tools wired")]


def _check_asr(*, service: Any = None) -> list[dict[str, Any]]:
    """Read backend/version facts without probing media or invoking transcription.

    Configuration is deliberately ``degraded`` rather than ``ok``: the five-real-
    material Gate is separate.  Missing ASR/diarization remains a structured gap.
    """
    from .loop import asr as asr_state
    from .session.audio_tools import audio_capability_status
    from ..capabilities.providers.diarization import diarization_capability_status

    projection = audio_capability_status(service)
    projection["five_states"] = asr_state.five_state_catalog()
    projection["diarization"] = diarization_capability_status()
    available = bool(projection.get("available"))
    audio_state = "speaker_unknown" if available else "backend_missing"
    check = _check(
        "asr",
        str(projection.get("status") or ("degraded" if available else "info")),
        str(projection.get("summary_zh") or asr_state.state_payload(audio_state)["reason"]["zh"]),
        str(projection.get("summary_en") or asr_state.state_payload(audio_state)["reason"]["en"]),
        projection,
    )
    check["audio_state"] = audio_state
    return [check]


def _check_investigation(settings: Any) -> list[dict[str, Any]]:
    enabled = bool(getattr(settings, "investigation_enabled", False))
    mode = str(getattr(settings, "investigation_mode", "") or "legacy")
    if mode not in ("legacy", "shadow", "investigation_only"):
        mode = "legacy"
    legacy_bool = bool(getattr(settings, "investigation_default_mode", False))
    status = "ok" if enabled and mode in ("shadow", "investigation_only") else "info"
    return [_check("investigation", status,
                   f"勘查内核：enabled={enabled} mode={mode}（P0-5 三态，legacy 不接管聊天）",
                   f"investigation kernel: enabled={enabled} mode={mode} "
                   f"(P0-5 three-state; legacy does not take over chat)",
                   {"enabled": enabled, "mode": mode, "legacy_default_flag": legacy_bool})]


def _check_darkroom(settings: Any) -> list[dict[str, Any]]:
    mode = str(getattr(settings, "darkroom_mode", "physical") or "physical").strip().lower()
    if mode not in ("off", "physical", "neural"):
        mode = "physical"
    zh_note = (
        f"数字暗房模式={mode}（物理 L_phys 默认就绪；神经 L_neural 需 GT 门控与本地权重且禁用生物特征模型）"
        if mode != "off"
        else "数字暗房已关闭（PANOPTES_DARKROOM_MODE=off）"
    )
    en_note = (
        f"darkroom_mode={mode} (physical L_phys ready; neural L_neural GT-gated & biometric-prohibited)"
        if mode != "off"
        else "darkroom disabled (PANOPTES_DARKROOM_MODE=off)"
    )
    return [_check("darkroom", "info", zh_note, en_note, {"darkroom_mode": mode})]


def _check_ann_backend(settings: Any, db: Any = None) -> list[dict[str, Any]]:
    from ..retrieval.vector_backend import resolve_ann_backend

    backend = resolve_ann_backend(db, settings=settings)
    pref = str(getattr(settings, "ann_backend", "auto") or "auto")
    return [_check(
        "ann_backend",
        "info",
        f"检索 ANN 后端={backend}（策略={pref}；先按 tenant+user 过滤并全量覆盖 >20k 向量）",
        f"retrieval ANN backend={backend} (policy={pref}; owner-scoped & untruncated >20k)",
        {"backend": backend, "policy": pref},
    )]


#: 诊断项 → 缺失能力名。T-20261110-02：缺什么要印成 `capability_gap`，
#: 而不是让聊天静默退回 A0/浅路径。
CAPABILITY_NAMES: dict[str, tuple[str, str]] = {
    "gateway": ("model_gateway", "模型网关"),
    "endpoint": ("model_endpoint", "模型端点"),
    "vision": ("vision_profile", "视觉档案"),
    "weights": ("local_detector", "本地检测权重"),
    "frame_cache": ("frame_cache", "帧缓存"),
    "index": ("segment_index", "分段索引"),
    "harness_search": ("semantic_search", "语义检索"),
    "asr": ("asr", "语音转写"),
    "db_schema": ("db_schema", "数据库 schema"),
}


def _capability_gaps(checks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    gaps: list[dict[str, Any]] = []
    for item in checks:
        status = str(item.get("status") or "")
        if status not in ("degraded", "blocked"):
            continue
        name, zh = CAPABILITY_NAMES.get(str(item.get("id")), (str(item.get("id")), ""))
        gaps.append({
            "code": f"capability_gap:{name}",
            "capability": name,
            "status": status,
            "zh": f"缺少「{zh}」能力：聊天不会假装已覆盖；请按诊断项修复或用显式降级说明。",
            "en": f"Missing capability '{name}': chat must not silently pretend coverage; "
                  "fix the check or state the degradation explicitly.",
            "check": item.get("id"),
        })
    return gaps


def run(settings: Any, *, db: Any = None, box: Any = None, user_id: str = "",
        tenant_id: str = "", video_id: str = "") -> dict[str, Any]:
    """执行全部只读检查，返回 `{ok, blocking, degraded, checks[]}`。"""
    checks: list[dict[str, Any]] = []
    checks += _safe(lambda: _check_db(db))
    checks += _safe(lambda: _check_gateway(settings))
    checks += _safe(lambda: _check_endpoint(settings))
    checks += _safe(lambda: _check_vision(db, settings, box, user_id))
    checks += _safe(lambda: _check_weights(getattr(settings, "var_dir", "var")))
    checks += _safe(_check_frame_cache)
    checks += _safe(lambda: _check_index(db, tenant_id, user_id, video_id))
    checks += _safe(_check_harness_search)
    checks += _safe(_check_asr)
    checks += _safe(lambda: _check_investigation(settings))
    checks += _safe(lambda: _check_darkroom(settings))
    checks += _safe(lambda: _check_ann_backend(settings, db))
    blocking = sum(1 for c in checks if c["status"] == "blocked")
    degraded = sum(1 for c in checks if c["status"] == "degraded")
    ordered = [next((c for c in checks if c["id"] == key), None) for key in CHECKS]
    real = [c for c in ordered if c is not None] + [c for c in checks if c not in ordered]
    gaps = _capability_gaps(real)
    return {"ok": blocking == 0, "blocking": blocking, "degraded": degraded,
            "checks": real, "capability_gaps": gaps}


def render(report: dict[str, Any], lang: str = "zh") -> str:
    zh = str(lang).lower() != "en"
    marks = {"ok": "✔", "degraded": "⚠️", "blocked": "✘", "info": "·"}
    lines = []
    for item in report["checks"]:
        text = item["summary_zh"] if zh else item["summary_en"]
        lines.append(f"{marks.get(item['status'], '·')} [{item['id']}] {text}")
    for gap in report.get("capability_gaps") or []:
        lines.append((f"   capability_gap: {gap['capability']}（{gap['status']}）"
                      if zh else
                      f"   capability_gap: {gap['capability']} ({gap['status']})"))
    lines.append("")
    if report["blocking"]:
        lines.append(f"存在 {report['blocking']} 个阻断项，{report['degraded']} 个降级项"
                     if zh else
                     f"{report['blocking']} blocking, {report['degraded']} degraded")
    else:
        lines.append(f"无阻断项；{report['degraded']} 个降级项（已如实暴露，不是失败）"
                     if zh else
                     f"no blocking issues; {report['degraded']} degraded (visible, not fatal)")
    return "\n".join(lines)


__all__ = ["CHECKS", "render", "run"]

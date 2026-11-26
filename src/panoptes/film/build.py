"""电影索引 BUILD 编排（040 T014 的免费信号部分）。

本版只跑**零 token 链路**：解码探测 → 镜头切分 → 关键帧 → 场景合并 → 角色（可选）
→ `CO_OCCURS` 关系 → 落库 + 覆盖。场景卡（T022）与幕聚类（T023）不在本函数里，
卡片状态一律 `unreviewed`——**产物里必须如实这么写**，不能因为"表建好了"就说索引完成。

**关系证据是硬门槛**（FR-029 / SC-005）：`CO_OCCURS` 边必须带至少 1 张**能落地**的帧，
取帧顺序见 `co_occurrence_rows`；一张都落不了地的边**不写**，只把条数记进
`coverage_json.relations_skipped_no_evidence`（跳过要可数，不能静默）。

为什么不把整条链做在一个函数里
------------------------------
每段都能单独重跑：镜头切分失败不该让已算好的关键帧白扔；场景合并改阈值时
不该重新解码 92 分钟。因此 stages 各自返回结构化结果，由 `run_build` 顺序驱动，
并把每阶段的产出与耗时写进 `film_indexes.coverage_json` / `cost_json`。
"""

from __future__ import annotations

import time
from bisect import bisect_right
from dataclasses import dataclass, field
from itertools import combinations
from pathlib import Path
from typing import Callable, Iterable

from ..platform.db import Database, now_iso
from ..scenario.packs.film_index import FILM
from ..retrieval import segment_repo
from . import acts as acts_mod
from . import characters as characters_mod
from . import frames as frames_mod
from . import scene_index
from .probe import FilmProfile, Shot, detect_shots, probe_film, shot_stats
from .shot_split import SplitParams, detect_shots_adaptive, min_gap_stats
from .store import FilmStore

STAGES = ("decode", "shots", "scenes", "characters", "cards", "acts", "assemble")

#: FR-025 只允许这三类关系；DDL 的 CHECK 是最后一道闸，这里是第一道。
REL_TYPES = ("CO_OCCURS", "SAME_SHOT", "ADJACENT")

#: 每 N 个镜头检查一次取消（大片上别等到整段跑完才响应）。
CANCEL_CHECK_EVERY_SHOTS = 50


class BuildCancelled(RuntimeError):
    """用户在 BUILD 途中取消（协作取消点命中）。

    **取消不是失败**：已经写入的行保留（不回滚），索引元数据写明
    `cancelled=true / cancelled_at_stage=<stage> / interrupted=true /
    reason=cancelled_by_user`；`status` 只能写 DDL 允许的 `failed`（表没有
    `cancelled` 状态位），但 `reason` 把"取消"与"出错"分开。

    为什么不直接把 status 加一个 `cancelled`：`film_indexes.status` 的 CHECK
    是 M0 已发布的契约，加值要迁移；先用 `failed + reason` 表达，等契约升级再改。
    """

    def __init__(self, stage: str) -> None:
        self.stage = stage
        super().__init__(f"cancelled_by_user at {stage}")


@dataclass
class BuildResult:
    video_id: str
    profile: dict
    shots: int
    scenes: int
    coverage: dict
    cost: dict
    diagnostics: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "video_id": self.video_id,
            "profile": self.profile,
            "shots": self.shots,
            "scenes": self.scenes,
            "coverage": self.coverage,
            "cost": self.cost,
            "diagnostics": self.diagnostics,
            "notes": self.notes,
        }


def _timed(bucket: dict[str, float], name: str, started: float) -> None:
    bucket[name] = round(time.perf_counter() - started, 3)


def run_build(
    db: Database,
    *,
    video_id: str,
    video_path: str | Path,
    tenant_id: str,
    user_id: str,
    params: SplitParams,
    scene_params: dict,
    frame_root: Path | str | None = None,
    adaptive: bool = True,
    shot_split_k: int = 3,
    detector: object | None = None,
    embedder: object | None = None,
    character_params: dict | None = None,
    cancel_check: Callable[[], bool] | None = None,
    acts_enabled: bool = True,
) -> BuildResult:
    """跑一次免费信号 BUILD 并落库；支持**协作取消**（T014 / FR-002）。

    取消语义（与"标记为已取消"区分）
    -------------------------------
    - `cancel_check()` 在每个**阶段边界**、以及每 `CANCEL_CHECK_EVERY_SHOTS` 个镜头处调用；
    - 命中即抛 `BuildCancelled`，**已写入的行不回滚**（每段各自事务：镜头、场景、
      角色/出场、关系）；
    - 取消终态：`status=failed`（DDL 没有 cancelled 值）+ `coverage.cancelled=true /
      cancelled_at_stage=<stage> / interrupted=true / cancel_effective=true /
      reason=cancelled_by_user`；
    - **没有取消时这些字段不出现**——不写 `cancelled=false` 冒充"检查过取消"，
      "没请求过取消"和"请求了但没停下"必须能区分。

    `acts_enabled`：默认开启幕阶段（T023：结构聚类 + 回填 `film_scenes.act_id`）；
    置 False 时 `stage_status.acts=skipped_by_caller`，其余阶段不受影响。
    """
    store = FilmStore(db, tenant_id=tenant_id, user_id=user_id)
    cpu_s: dict[str, float] = {}
    notes: list[str] = []
    completed: list[str] = []
    fingerprint = ""
    version = ""

    def cancelled() -> bool:
        return cancel_check is not None and bool(cancel_check())

    def boundary(stage: str) -> None:
        """阶段边界：登记完成，然后检查取消。"""
        completed.append(stage)
        if cancelled():
            raise BuildCancelled(stage)

    try:
        if cancelled():
            raise BuildCancelled("queued")

        # --- decode ---------------------------------------------------------
        t0 = time.perf_counter()
        profile: FilmProfile = probe_film(video_path)
        _timed(cpu_s, "decode", t0)
        notes.extend(profile.notes)
        fingerprint = f"film@{profile.content_hash[:16] or 'nohash'}"
        boundary("decode")

        # --- shots ----------------------------------------------------------
        t0 = time.perf_counter()
        diagnostics: dict = {}
        if adaptive:
            shots, diag = detect_shots_adaptive(video_path, profile, params=params)
            diagnostics = diag.as_dict()
            notes.extend(diag.notes)
        else:
            shots = detect_shots(video_path, profile, split_k=shot_split_k)
        shot_metrics = min_gap_stats(shots, params.min_gap_s)
        _timed(cpu_s, "shots", t0)
        shot_rows = []
        for position, shot in enumerate(shots, start=1):
            if position % CANCEL_CHECK_EVERY_SHOTS == 0 and cancelled():
                raise BuildCancelled("shots")
            row = shot.as_row(video_id=video_id)
            row["keyframe"] = None
            shot_rows.append(row)
        # 先落镜头（scene_id 空）：取消发生在后续阶段时，这些行要保留
        store.replace_shots(video_id, shot_rows)
        boundary("shots")

        # --- keyframes（场景合并的输入，也算 decode 资产）--------------------
        t0 = time.perf_counter()
        keyframe_fallbacks: list[dict] = []
        keyframe_result = frames_mod.extract_keyframes(
            video_path, shots, video_id, root=frame_root, fallbacks=keyframe_fallbacks)
        keyframes = keyframe_result.frames
        signatures = {
            index: scene_index.keyframe_signature(path) for index, path in keyframes.items()
        }
        _timed(cpu_s, "keyframes", t0)
        boundary("keyframes")

        # --- scenes ---------------------------------------------------------
        t0 = time.perf_counter()
        scenes = scene_index.merge_shots_into_scenes(
            shots, signatures,
            video_id=video_id,
            similarity_quantile=float(scene_params["quantile"]),
            similarity_floor=float(scene_params["floor"]),
            similarity_ceiling=float(scene_params["ceiling"]),
            max_scene_s=float(scene_params["max_scene_s"]),
            gap_break_s=float(scene_params["gap_break_s"]),
        )
        _timed(cpu_s, "scenes", t0)

        # 镜头 → 场景归属：全部归属，不制造 unprocessed（FR-009 只在失败时才有）
        mapping: dict[int, str] = {}
        for scene in scenes:
            for shot_index in scene.shot_indexes:
                mapping[shot_index] = scene.scene_id
        stored_keys = {}
        for shot in shots:
            keyframe = keyframes.get(shot.index)
            stored_keys[shot.index] = _store_frame(keyframe, frame_root) if keyframe else None
        with db.tx() as cur:
            for shot_index, scene_id in mapping.items():
                cur.execute(
                    "UPDATE film_shots SET scene_id = ?"
                    " WHERE tenant_id = ? AND user_id = ? AND video_id = ? AND shot_id = ?",
                    (scene_id, tenant_id, user_id, str(video_id),
                     f"sh_{video_id}_{shot_index:05d}"),
                )
            for shot_index, stored in stored_keys.items():
                if not stored:
                    continue
                cur.execute(
                    "UPDATE film_shots SET keyframe = ?"
                    " WHERE tenant_id = ? AND user_id = ? AND video_id = ? AND shot_id = ?",
                    (stored, tenant_id, user_id, str(video_id),
                     f"sh_{video_id}_{shot_index:05d}"),
                )
        store.replace_scenes(video_id, scene_index.to_store_rows(scenes, video_id=video_id))
        boundary("scenes")

        # --- characters（可选：需要检测器 + 外观嵌入，零 token）---------------
        characters: list[dict] = []
        appearances: list[dict] = []
        low_evidence: list[dict] = []
        if detector is not None and embedder is not None:
            t0 = time.perf_counter()
            shot_scene = dict(mapping)
            shot_times = {s.index: (s.t_start + s.t_end) / 2.0 for s in shots}
            cfg = character_params or {}
            crops = characters_mod.collect_crops(
                keyframes, shot_scene, shot_times=shot_times, detector=detector,
                out_dir=frames_mod.frames_dir(video_id, root=frame_root) / "persons",
            )
            characters_mod.embed_crops(crops, embedder=embedder)
            if crops:
                clusters, low_evidence = characters_mod.cluster_crops(
                    crops,
                    merge_similarity=float(cfg.get("merge_similarity", 0.86)),
                    desc_compat_min=float(cfg.get("desc_compat_min", 0.6)),
                    min_cluster_size=int(cfg.get("min_cluster_size", 5)),
                )
                characters, appearances = characters_mod.character_rows(
                    clusters, video_id=str(video_id))
            else:
                # Zero detected people is a valid BUILD outcome, not a failed BUILD.
                # `cluster_crops` correctly rejects an empty input for direct callers;
                # the orchestrator must not turn a locally valid empty result into a
                # whole-index failure (T157).
                clusters = []
                low_evidence = []
                characters, appearances = [], []
            if characters:
                store.replace_characters(video_id, characters)
                store.replace_appearances(video_id, appearances)
            _timed(cpu_s, "characters", t0)
            notes.append(
                f"角色簇 {len(clusters)} 个 / 裁片 {len(crops)} 张 / "
                f"低证据 {len(low_evidence)} 簇（样本 <{cfg.get('min_cluster_size', 5)}）"
            )
        else:
            notes.append("未提供检测器或嵌入器：角色环节跳过，不产生任何角色结论")
        boundary("characters")

        # --- relations（三类边，证据硬门槛）----------------------------------
        rel_rows: list[dict] = []
        rel_skipped: dict[str, int] = {"co_occurs": 0, "same_shot": 0, "adjacent": 0, "total": 0}
        if characters:
            t0 = time.perf_counter()
            scene_spans = {scene.scene_id: (scene.t_start, scene.t_end) for scene in scenes}
            scene_dir = frames_mod.frames_dir(video_id, root=frame_root) / "scenes"
            scene_frames: dict[str, list[Path]] = {}
            for scene in scenes:
                candidates = [keyframes[i] for i in scene.shot_indexes if keyframes.get(i)]
                candidates.extend(sorted(scene_dir.glob(f"{scene.scene_id}_*.jpg")))
                scene_frames[scene.scene_id] = candidates
            shot_rows_for_rel = [
                {"shot_index": shot.index, "t_start": shot.t_start,
                 "t_end": shot.t_end, "scene_id": mapping.get(shot.index, "")}
                for shot in shots
            ]
            shot_frames = {
                shot.index: ([keyframes[shot.index]] if keyframes.get(shot.index) else [])
                for shot in shots
            }
            rel_rows, rel_skipped = relation_rows(
                appearances, video_id=str(video_id), scenes=scene_spans,
                shots=shot_rows_for_rel, scene_frames=scene_frames,
                shot_frames=shot_frames, frame_root=frame_root)
            store.replace_relations(video_id, rel_rows)
            _timed(cpu_s, "relations", t0)
        boundary("relations")

        # --- acts（幕：结构聚类 + 回填 scene.act_id）--------------------------
        t0 = time.perf_counter()
        act_list = []
        act_version = ""
        if not acts_enabled:
            notes.append("按调用方要求跳过幕阶段（acts_enabled=False）")
        elif len(scenes) >= 2:
            try:
                counts: dict[str, int] = {}
                for item in appearances:
                    scene_key = str(item.get("scene_id") or "")
                    if scene_key:
                        counts[scene_key] = counts.get(scene_key, 0) + 1
                scene_dicts = [{
                    "scene_id": scene.scene_id, "t_start": scene.t_start,
                    "t_end": scene.t_end, "merge_reasons": scene.merge_reasons,
                } for scene in scenes]
                act_list, _matrix = acts_mod.assign_acts(
                    scene_dicts, video_id=str(video_id),
                    act_range=(int(FILM.act_range[0]), int(FILM.act_range[1])),
                    character_counts=counts)
                act_version = acts_mod.version_tag(act_list, video_id=str(video_id))
                segment_repo.delete_level(db, tenant_id, user_id, str(video_id), "act")
                segment_repo.create_segments(
                    db, tenant_id=tenant_id, user_id=user_id, video_id=str(video_id),
                    segments=acts_mod.act_segment_rows(
                        act_list, video_id=str(video_id), version=act_version),
                    duration_s=profile.duration_s, allow_gaps=True,
                )
                # 回填 film_scenes.act_id：值与 temporal_segments.segment_id 完全一致
                store.set_scene_act_ids(
                    str(video_id), acts_mod.parent_map(act_list, video_id=str(video_id)))
                notes.append(f"幕 {len(act_list)} 个（{act_version}）")
            except acts_mod.ActsError as exc:
                notes.append(f"幕聚类跳过：{exc}")
        else:
            notes.append("场景少于 2 个，无法分幕")
        _timed(cpu_s, "acts", t0)
        boundary("acts")

        # --- assemble（分段树）-----------------------------------------------
        t0 = time.perf_counter()
        version = scene_index.new_version_tag()
        # 场景段 id 就是 scene_id（跨版本稳定），重建时必须先清这一层，否则主键冲突
        segment_repo.delete_level(db, tenant_id, user_id, str(video_id), "scene")
        segment_repo.create_segments(
            db, tenant_id=tenant_id, user_id=user_id, video_id=str(video_id),
            segments=scene_index.to_segment_rows(scenes, version=version),
            duration_s=profile.duration_s, allow_gaps=True,
        )
        _timed(cpu_s, "assemble", t0)
        boundary("assemble")
    except BuildCancelled as exc:
        # 取消终态：已经写入的行保留，只写元数据；**不写 ready**
        existing = store.get_index(video_id) or {}
        coverage = dict(existing.get("coverage_json") or {})
        coverage.update(store.coverage_counts(video_id))
        coverage.update({
            "cancelled": True,
            "cancelled_at_stage": exc.stage,
            "cancelled_at": now_iso(),
            "interrupted": True,
            "cancel_effective": True,
            "reason": "cancelled_by_user",
            "stage_status": {**{stage: "done" for stage in completed},
                             "cancelled_at": exc.stage},
        })
        store.upsert_index(
            index_id=str(existing.get("index_id") or f"fix_{video_id}"),
            video_id=str(video_id),
            fingerprint=str(existing.get("fingerprint") or fingerprint or "film@cancelled"),
            status="failed",
            coverage=coverage,
            cost={"cpu_s": cpu_s, "token": {"measured": 0, "estimated": 0},
                  "note": "用户取消：已完成阶段保留，未完成阶段不写"},
        )
        raise

    # --- 覆盖与台账 ---------------------------------------------------------
    coverage = store.coverage_counts(video_id)
    coverage["relations_total"] = len(rel_rows)
    coverage["relations_with_evidence"] = sum(
        1 for row in rel_rows if row.get("evidence_frames"))
    for rel_type in REL_TYPES:
        coverage[f"relations_{rel_type.lower()}"] = sum(
            1 for row in rel_rows if row["rel_type"] == rel_type)
    coverage["relations_skipped_no_evidence"] = int(rel_skipped.get("total", 0))
    coverage["relations_skipped_by_type"] = {
        key: int(rel_skipped.get(key, 0)) for key in ("co_occurs", "same_shot", "adjacent")
    }
    coverage["keyframes_fallback"] = len(keyframe_fallbacks)
    coverage["keyframes_reused"] = int(keyframe_result.reused)
    coverage["keyframes_extracted"] = int(keyframe_result.extracted)
    coverage["keyframes_stitched_from_other"] = int(keyframe_result.stitched_from_other)
    coverage["keyframes_legacy_ignored"] = int(keyframe_result.legacy_ignored)
    coverage["keyframe_cache_version"] = str(keyframe_result.cache_version)
    if keyframe_result.stitched_from_other:
        notes.append(
            f"关键帧复用 {keyframe_result.stitched_from_other} 张来自中点偏差 ≤50ms 的缓存"
            f"（记为 stitched_from_other，不是精确中点帧）")
    if keyframe_fallbacks:
        coverage["keyframes_fallback_samples"] = keyframe_fallbacks[:5]
        notes.append(
            f"关键帧回退 {len(keyframe_fallbacks)} 张（源可能在对应时刻有损坏，"
            f"示例 {keyframe_fallbacks[0]}")
    coverage["acts_total"] = len(act_list)
    coverage["acts_version"] = act_version
    coverage["scenes_with_act"] = sum(
        1 for scene in store.list_scenes(video_id) if str(scene.get("act_id") or "").strip())
    coverage["characters_total"] = len(characters)
    coverage["characters_low_evidence"] = len(low_evidence)
    coverage["shots_adaptive"] = bool(adaptive)
    coverage["shot_target_per_shot"] = float(params.target_s_per_shot)
    coverage["threshold_source"] = str(diagnostics.get("threshold_source") or "")
    coverage["shot_threshold"] = float(diagnostics.get("threshold") or 0.0)
    coverage["shots_total"] = int(shot_metrics["shots_total"])
    coverage["shots_at_min_gap"] = int(shot_metrics["shots_at_min_gap"])
    coverage["shots_at_min_gap_ratio"] = float(shot_metrics["shots_at_min_gap_ratio"])
    coverage["mean_shot_s"] = float(shot_metrics["mean_shot_s"])
    coverage["scene_segments_version"] = version
    coverage["stage_status"] = {stage: "done" for stage in ("decode", "shots", "scenes")}
    coverage["stage_status"].update(
        {"characters": "done" if characters else "skipped_no_models",
         "relations": "done" if characters else "skipped_no_models",
         "cards": "not_implemented",
         "acts": ("done" if act_list else "skipped") if acts_enabled else "skipped_by_caller",
         "assemble": "partial"})
    cost = {"cpu_s": cpu_s, "token": {"measured": 0, "estimated": 0},
            "note": "本版只跑零 token 链路：镜头/场景/关键帧全部本地计算"}

    store.upsert_index(
        index_id=f"fix_{video_id}", video_id=str(video_id), fingerprint=fingerprint,
        status="ready", coverage=coverage, cost=cost,
    )
    return BuildResult(
        video_id=str(video_id),
        profile=profile.as_dict(),
        shots=len(shots),
        scenes=len(scenes),
        coverage=coverage,
        cost=cost,
        diagnostics=diagnostics,
        notes=notes,
    )


def shot_summary(shots: list[Shot]) -> dict:
    return shot_stats(shots)


def _store_frame(path: "Path | str", frame_root: "Path | str | None") -> str:
    """帧路径落库形式：**相对 `var/`**（`frame_root` 的父目录）。

    理由：绝对路径换机就失效，而 `var/` 是唯一的媒体根（AGENTS.md 的约定）。
    无法相对化时退回绝对路径，并在读取侧按绝对路径校验——不静默丢证据。
    """
    if path in (None, ""):
        return ""
    resolved = Path(path)
    if frame_root:
        root = Path(frame_root)
        try:
            return str(resolved.resolve().relative_to(root.resolve().parent))
        except (ValueError, OSError):
            pass
    return str(resolved)


def _frame_exists(stored: str, frame_root: "Path | str | None") -> bool:
    """落地校验：相对路径按 `var/` 解析，绝对路径按原样判定。"""
    if not stored:
        return False
    candidate = Path(stored)
    if candidate.is_absolute():
        return candidate.is_file()
    if frame_root:
        return (Path(frame_root).parent / stored).is_file()
    return candidate.is_file()


def co_occurrence_rows(
    appearances: Iterable[dict],
    *,
    video_id: str,
    scenes: dict[str, tuple[float, float]],
    scene_frames: dict[str, Iterable["Path | str"]] | None = None,
    frame_root: "Path | str | None" = None,
    max_frames: int = 4,
) -> tuple[list[dict], int]:
    """同场景同时出现的两个角色 → 一条 `CO_OCCURS` 边（FR-025 / FR-029）。

    证据是**硬门槛**（FR-029：无证据的关系 MUST NOT 入库）
    ------------------------------------------------------
    每条边至少 1 张**真实存在**的帧，取帧优先级：

    1. 两人在该场景的 `film_appearances.evidence_frames`（角色级证据，最贴近"这两人"）；
    2. 该场景的证据帧（`frames/scenes/<scene_id>_*.jpg`，来自场景卡抽帧）；
    3. 该场景所含镜头的关键帧（`frames/kf_<shot>.jpg`）。

    候选帧逐张做落地校验（`frame_root.parent / path` 必须存在）；**一张都落不了地就
    不写这条边**，并把条数计入返回的 `skipped`（上层写进
    `coverage_json.relations_skipped_no_evidence`——跳过要可数，不能静默）。

    一对角色只留一条边（本轮口径，写死在这里供复核）
    ------------------------------------------------
    - 同一对角色在多个场景共现 → **一条边**；
    - `weight` = 共同出现的**场景数**（不是秒数：采样帧没有连续时长，按秒算会编数）；
    - 证据取共现场景中 weight 最高者（并列取最早），`scene_id` / `start_t` / `end_t`
      都取那个场景——这样"点开边"能落到一个确定的场景与区间；
    - `evidence_frames` 最多 `max_frames` 张，**每张都必须能落地**。

    只生成 `CO_OCCURS`：`SAME_SHOT` / `ADJACENT` 需要镜头级归属与相邻判定，
    尚未接入，此处不生成也不假装生成（FR-025 只允许三类，不是必须三类都有）。
    """
    episodes: dict[tuple[str, str], int] = {}
    pair_scenes: dict[tuple[str, str], list[str]] = {}
    by_scene: dict[str, set[str]] = {}
    for item in appearances:
        character_id = str(item.get("character_id") or "")
        scene_id = str(item.get("scene_id") or "")
        if character_id and scene_id:
            by_scene.setdefault(scene_id, set()).add(character_id)

    for scene_id, characters in by_scene.items():
        ordered = sorted(characters)
        for i, first in enumerate(ordered):
            for second in ordered[i + 1:]:
                pair = (first, second)
                episodes[pair] = episodes.get(pair, 0) + 1
                pair_scenes.setdefault(pair, []).append(scene_id)

    appearance_frames: dict[tuple[str, str], list[str]] = {}
    for item in appearances:
        character_id = str(item.get("character_id") or "")
        scene_id = str(item.get("scene_id") or "")
        # 2026-11-10 起 appearance.evidence_frames 里是**标注框 dict**（含 frame 路径），
        # 不再只是路径字符串；两种形态都要能读——旧库是字符串，新库是 dict。
        frames = [
            str(entry.get("frame") or "") if isinstance(entry, dict) else str(entry)
            for entry in (item.get("evidence_frames") or [])
        ]
        frames = [frame for frame in frames if frame]
        if character_id and scene_id and frames:
            appearance_frames[(scene_id, character_id)] = [
                str(_store_frame(frame, frame_root)) for frame in frames
            ]

    def _ordered_scenes(pair: tuple[str, str]) -> list[str]:
        candidates = pair_scenes.get(pair, [])
        return sorted(candidates, key=lambda sid: (
            float((scenes.get(sid) or (0.0, 0.0))[0]), sid))

    rows: list[dict] = []
    skipped = 0
    for pair in sorted(episodes):
        first, second = pair
        chosen = ""
        chosen_frames: list[str] = []
        for scene_id in _ordered_scenes(pair):
            span = scenes.get(scene_id)
            if span is None:
                continue
            candidates: list[str] = []
            for character_id in pair:
                candidates.extend(appearance_frames.get((scene_id, character_id), []))
            for frame in (scene_frames or {}).get(scene_id, []) or []:
                candidates.append(str(_store_frame(frame, frame_root)))
            existing: list[str] = []
            for frame in candidates:
                if frame and frame not in existing and _frame_exists(frame, frame_root):
                    existing.append(frame)
            if existing:
                chosen, chosen_frames = scene_id, existing[:max(1, int(max_frames))]
                break
        if not chosen:
            skipped += 1
            continue
        start_t, end_t = scenes[chosen]
        rows.append({
            "video_id": video_id,
            "scene_id": chosen,
            "start_t": round(float(start_t), 3),
            "end_t": round(float(end_t), 3),
            "source_id": first,
            "source_type": "Character",
            "target_id": second,
            "target_type": "Character",
            "rel_type": "CO_OCCURS",
            "weight": float(episodes[pair]),
            "evidence_frames": chosen_frames,
            "confidence": None,
        })
    return rows, skipped


def same_shot_rows(
    appearances: Iterable[dict],
    *,
    video_id: str,
    shots: Iterable[dict],
    shot_frames: dict[int, Iterable["Path | str"]] | None = None,
    frame_root: "Path | str | None" = None,
    max_frames: int = 4,
) -> tuple[list[dict], int]:
    """同一**镜头**内不同采样帧出现的两个角色 → 一条 `SAME_SHOT` 边。

    口径（FR-025 / FR-029）
    ----------------------
    - 归属：用出场时刻落在哪个镜头区间来判定（`film_appearances` 只存采样时刻，
      没有 shot_id；采样点就是镜头中点，因此可唯一归属）；
    - `weight` = **共同镜头数**（同一对角色可能在多个镜头里同框）；
    - `scene_id` = 该镜头所属场景（镜头没有场景归属时这条边不成立）；
    - `start_t/end_t` = 该**镜头**区间（不是场景区间）；
    - 证据 = 该镜头的关键帧（`shot_frames`），逐张落地校验；多镜头共现时取最早
      一个有可落地帧的镜头，最多 `max_frames` 张。**一张都落不了地 → 不写边**，
      计入返回的 skipped。

    与 `CO_OCCURS` 的关系：同场景未必同镜头，所以两类边**可以同时存在**，
    它们回答的是不同问题（"在同一个叙事单元"vs"在同一个画面里"）。
    """
    ordered = sorted(
        (dict(shot) for shot in shots if str(shot.get("scene_id") or "").strip()),
        key=lambda shot: (float(shot.get("t_start") or 0.0), int(shot.get("shot_index") or 0)),
    )
    if not ordered:
        return [], 0
    starts = [float(shot["t_start"]) for shot in ordered]
    by_shot: dict[int, set[str]] = {}
    for item in appearances:
        character_id = str(item.get("character_id") or "")
        if not character_id:
            continue
        moment = float(item.get("t_start") or 0.0)
        position = bisect_right(starts, moment) - 1
        if position < 0:
            continue
        shot = ordered[position]
        if not (float(shot["t_start"]) <= moment <= float(shot.get("t_end") or 0.0)):
            continue
        by_shot.setdefault(int(shot["shot_index"]), set()).add(character_id)

    episodes: dict[tuple[str, str], int] = {}
    pair_shots: dict[tuple[str, str], list[int]] = {}
    for shot_index, characters in by_shot.items():
        for pair in combinations(sorted(characters), 2):
            episodes[pair] = episodes.get(pair, 0) + 1
            pair_shots.setdefault(pair, []).append(shot_index)

    shot_by_index = {int(shot["shot_index"]): shot for shot in ordered}
    rows: list[dict] = []
    skipped = 0
    for pair in sorted(episodes):
        chosen: dict | None = None
        chosen_frames: list[str] = []
        for shot_index in sorted(pair_shots[pair],
                                 key=lambda i: float(shot_by_index[i]["t_start"])):
            candidates = (shot_frames or {}).get(shot_index, []) or []
            existing: list[str] = []
            for frame in candidates:
                stored = _store_frame(frame, frame_root)
                if stored and stored not in existing and _frame_exists(stored, frame_root):
                    existing.append(stored)
            if existing:
                chosen = shot_by_index[shot_index]
                chosen_frames = existing[:max(1, int(max_frames))]
                break
        if chosen is None:
            skipped += 1
            continue
        rows.append({
            "video_id": video_id,
            "scene_id": str(chosen.get("scene_id") or ""),
            "start_t": round(float(chosen["t_start"]), 3),
            "end_t": round(float(chosen["t_end"]), 3),
            "source_id": pair[0],
            "source_type": "Character",
            "target_id": pair[1],
            "target_type": "Character",
            "rel_type": "SAME_SHOT",
            "weight": float(episodes[pair]),
            "evidence_frames": chosen_frames,
            "confidence": None,
        })
    return rows, skipped


def adjacent_rows(
    appearances: Iterable[dict],
    *,
    video_id: str,
    scenes: dict[str, tuple[float, float]],
    scene_frames: dict[str, Iterable["Path | str"]] | None = None,
    frame_root: "Path | str | None" = None,
    max_frames: int = 4,
) -> tuple[list[dict], int]:
    """出现在**相邻场景**、且没有任何共现场景的两个角色 → 一条 `ADJACENT` 边。

    口径（FR-025 / FR-029）
    ----------------------
    - **"相邻"= 按 `t_start` 排序后的位置差 1**，不看 scene_id 里编码的序号。
      所以场景行缺失导致编号跳号时，仍按"排序后的前后邻居"判定；接口文档里
      写清这一点，避免"编号 7 与 9 算不算相邻"的歧义；
    - **排除共现**：只要两人在同一场景出现过，就不生成 `ADJACENT`（那是 `CO_OCCURS`
      的语义，重复出边会让图变噪声）；
    - `weight` = 相邻出现的**次数**（一对角色可能在多对相邻场景里前后出现）；
    - `scene_id` = **较晚**那个场景，`start_t/end_t` = 两个场景区间的并集；
    - 证据 = **两个场景各取一张**可落地帧（缺任意一边 → 不写这条边），最多 `max_frames` 张。
    """
    characters_by_scene: dict[str, set[str]] = {}
    for item in appearances:
        character_id = str(item.get("character_id") or "")
        scene_id = str(item.get("scene_id") or "")
        if character_id and scene_id and scene_id in scenes:
            characters_by_scene.setdefault(scene_id, set()).add(character_id)

    order = sorted(scenes, key=lambda sid: (float(scenes[sid][0]), sid))
    common_pairs: set[tuple[str, str]] = set()
    for characters in characters_by_scene.values():
        common_pairs.update(combinations(sorted(characters), 2))

    occurrences: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for early, late in zip(order, order[1:], strict=False):
        for first in sorted(characters_by_scene.get(early, set())):
            for second in sorted(characters_by_scene.get(late, set())):
                if first == second:
                    continue
                pair = tuple(sorted((first, second)))
                if pair in common_pairs:
                    continue
                occurrences.setdefault(pair, []).append((early, late))

    rows: list[dict] = []
    skipped = 0
    for pair in sorted(occurrences):
        chosen: tuple[str, str] | None = None
        chosen_frames: list[str] = []
        for early, late in sorted(occurrences[pair],
                                  key=lambda pair_scenes: float(scenes[pair_scenes[0]][0])):
            early_frame = ""
            for frame in (scene_frames or {}).get(early, []) or []:
                stored = _store_frame(frame, frame_root)
                if stored and _frame_exists(stored, frame_root):
                    early_frame = stored
                    break
            late_frame = ""
            for frame in (scene_frames or {}).get(late, []) or []:
                stored = _store_frame(frame, frame_root)
                if stored and stored != early_frame and _frame_exists(stored, frame_root):
                    late_frame = stored
                    break
            if early_frame and late_frame:
                chosen = (early, late)
                chosen_frames = [early_frame, late_frame][:max(2, int(max_frames))]
                break
        if chosen is None:
            skipped += 1
            continue
        early, late = chosen
        start_t = min(float(scenes[early][0]), float(scenes[late][0]))
        end_t = max(float(scenes[early][1]), float(scenes[late][1]))
        rows.append({
            "video_id": video_id,
            "scene_id": late,
            "start_t": round(start_t, 3),
            "end_t": round(end_t, 3),
            "source_id": pair[0],
            "source_type": "Character",
            "target_id": pair[1],
            "target_type": "Character",
            "rel_type": "ADJACENT",
            "weight": float(len(occurrences[pair])),
            "evidence_frames": chosen_frames,
            "confidence": None,
        })
    return rows, skipped


def relation_rows(
    appearances: Iterable[dict],
    *,
    video_id: str,
    scenes: dict[str, tuple[float, float]],
    shots: Iterable[dict] | None = None,
    scene_frames: dict[str, Iterable["Path | str"]] | None = None,
    shot_frames: dict[int, Iterable["Path | str"]] | None = None,
    frame_root: "Path | str | None" = None,
    max_frames: int = 4,
) -> tuple[list[dict], dict[str, int]]:
    """一次生成三类关系（FR-025），返回 `(rows, skipped_by_type)`。

    `rows` 的顺序固定为 `CO_OCCURS → SAME_SHOT → ADJACENT`（同类内按角色对排序），
    这样重建脚本重复运行得到**同一集合**，便于 diff 与幂等验证。
    """
    materialized = list(appearances)
    co_rows, co_skipped = co_occurrence_rows(
        materialized, video_id=video_id, scenes=scenes, scene_frames=scene_frames,
        frame_root=frame_root, max_frames=max_frames)
    same_rows, same_skipped = same_shot_rows(
        materialized, video_id=video_id, shots=list(shots or []),
        shot_frames=shot_frames, frame_root=frame_root, max_frames=max_frames)
    adjacent, adjacent_skipped = adjacent_rows(
        materialized, video_id=video_id, scenes=scenes, scene_frames=scene_frames,
        frame_root=frame_root, max_frames=max_frames)
    rows = co_rows + same_rows + adjacent
    skipped = {
        "co_occurs": co_skipped,
        "same_shot": same_skipped,
        "adjacent": adjacent_skipped,
        "total": co_skipped + same_skipped + adjacent_skipped,
    }
    return rows, skipped


#: 兼容旧名（T029 之前的调用点）；新代码请用 `co_occurrence_rows`。
_co_occurrence_rows = co_occurrence_rows

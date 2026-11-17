"""电影叙事索引场景包（spec 040，film 型）。

定位：与 traffic/road_debris/wrong_way（事件检测）、flow_stats（013 统计）、
zone_intrusion / rail_intrusion（014 监测）**并列**的叙事索引型包——
把一部长片切成「镜头 → 场景 → 幕」，给逐场景的「谁、什么时候、在哪里、在做什么」
和角色关系图。**不做事件定性**（无事件清单、无 P1/P2 提示词）。

宪法边界自检
------------
- **VII 场景包边界**：全部领域阈值与提示词版本都只在本文件；
  `scenario/schema.py` 只声明形状，`platform/` 与 `pipeline/` 不得出现这些数值。
- **II 免费信号先行**：镜头切分走 ffmpeg 场景分数、角色候选走检测+跟踪+嵌入，
  大模型只做"这一场景在做什么"的语义复核，不用它做计数或身份判定。
- **IV 双语完备**：用户可见文案在 `i18n/strings.py` 的 FILM_* 段，本包只带领域名词。
- **V 诚实降级**：无音频通道是**本包的前提**，不是缺陷——27 部公版片实测字幕轨
  27/27 为 0，因此不得写"我们转写了对白"。

为什么阈值是这几个数
--------------------
- `merge_similarity=0.86` 与 `desc_compat_min=0.6`：双条件合并（外观余弦 **且**
  规则化描述相容），单条达标一律不合并——合成一个角色比留两个更像违规，
  因为 FR-017 明令不得做身份认定，只能给 `descriptive` / `inferred` 命名。
- `min_cluster_size=5`：少于此只记 `low_evidence`，避免把路人甲变成"角色"。
- `act_range=(8,12)`：2 小时片按三幕/五幕都会过粗；幕数在区间内由轮廓系数定，
  **不允许**硬编码一个 k 冒充"叙事结构"。
- `frames_per_scene=4`：允许 3–6；降到 2 帧必须在卡片上声明降级（FR-019）。
"""

from __future__ import annotations

from ..schema import FilmIndexSpec, FreeSignalSpec, ScenarioPack

FILM = FilmIndexSpec(
    shot_split_k=3,
    # 固定阈值已在小城之春 1948 上被证伪（0.3 只切 75 刀、最长 23 分钟），
    # 所以交付走自适应：中位数×k 再夹到下面这个区间。实测该片中位数 0.00182，
    # 阈值落在下限 0.06，切出 227 个镜头（中位 10.0s，最长 279.7s）。
    shot_score_floor=0.06,
    shot_score_ceiling=0.45,
    shot_min_gap_s=0.4,
    shot_gradual_min_frames=3,
    shot_gradual_floor_ratio=0.6,
    # 目标镜头密度（秒/镜头）：叙事片领域先验，不是真值。用来把自适应阈值校准到
    # "整片约 时长/6s 个镜头"；实测它能压住刘三姐的过切（2587→861），而对
    # 小城之春（229）/青春之歌（648）不产生变化（它们的校准阈值低于 floor）。
    shot_target_s_per_shot=6.0,
    # 场景合并：直方图交叠 ≥0.92 视为外观未变；空档 >8s 且外观变才断；
    # 单场景不超过 180s（否则长镜头群会吞掉半部片）。
    scene_similarity_floor=0.60,
    scene_similarity_ceiling=0.95,
    scene_merge_quantile=0.75,
    scene_gap_break_s=8.0,
    scene_max_s=180.0,
    sample_fps=2.0,
    merge_similarity=0.86,
    desc_compat_min=0.6,
    min_cluster_size=5,
    act_range=(8, 12),
    frames_per_scene=4,
    card_prompt="v-film-card@1.0",
    act_prompt="v-film-act@1.0",
    no_audio=True,
)

PACK = ScenarioPack(
    id="film_index",
    version="1.0",
    name_zh="电影叙事索引",
    name_en="Film Narrative Index",
    description_zh=(
        "叙事索引型：长片切成镜头→场景→幕，产出逐场景「时间/地点/在场角色/在做什么」"
        "场景卡与角色关系图（无对白转写、无身份认定、不做情节因果推断）"
    ),
    description_en=(
        "Narrative index: long film split into shots, scenes and acts, yielding "
        "per-scene cards (time/place/present characters/what happens) and a character "
        "relation graph (no dialogue transcription, no identity recognition, no plot "
        "causality inference)"
    ),
    event_types=[],
    # 镜头切分与运动统计都是零 token 的免费信号（宪法 Principle II）。
    free_signals=[
        FreeSignalSpec(
            id="shot_boundary",
            kind="rule",
            description_zh="ffmpeg 场景分数切镜头，纯本地、同输入同输出",
            description_en="Shot cuts from ffmpeg scene scores; local and deterministic",
            params={"split_k": FILM.shot_split_k},
        ),
        FreeSignalSpec(
            id="motion",
            kind="motion_stat",
            description_zh="帧差/运动面积统计，用于挑关键帧，零 token",
            description_en="Frame-difference motion statistics for keyframe picking; zero token",
            params={"sample_fps": FILM.sample_fps},
        ),
        FreeSignalSpec(
            id="appearance_embedding",
            kind="measure",
            description_zh="角色候选外观向量，只用于聚类与相似度，不做身份认定",
            description_en="Appearance vectors for clustering and similarity only; no identity",
            params={"merge_similarity": FILM.merge_similarity},
        ),
    ],
    analysis_mode="film",
    film=FILM,
    # 素材事实见 eval/film_corpus.yaml；主片 小城之春 1948（852×480 / 25fps / 5565s）。
    gt_ref="",
    domain_terms_zh=[
        "镜头", "场景", "幕", "角色", "出场", "关系", "地点", "在场",
        "时间线", "叙事", "推断", "低证据",
    ],
    domain_terms_en=[
        "shot", "scene", "act", "character", "appearance", "relation", "place",
        "present", "timeline", "narrative", "inferred", "low evidence",
    ],
)

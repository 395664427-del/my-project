"""平台运行配置（003）。

**所有可调参数都从环境变量来**（FR-046：改阈值不改代码）。此处只给"本地开发可用"的默认值。
凭证类只经环境变量注入内存（FR-045），本模块**不读取任何凭证文件**——本机 CLI 网关的读取
仍收拢在引擎的 `panoptes.llm.credentials` 单点里（管理员在页面上点「读取本机配置」时才走那条路）。
"""

from __future__ import annotations

import base64
import logging
import os
import secrets
import sys
from dataclasses import dataclass, field
from pathlib import Path

# 056 M4：兜底模型名单一事实源在引擎 panoptes.config，此处再导出供平台各模块导入。
from ..config import DEFAULT_FAST_MODEL as DEFAULT_FAST_MODEL
from ..config import DEFAULT_STRONG_MODEL as DEFAULT_STRONG_MODEL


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


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "") or default)
    except ValueError:
        return default


_LOG = logging.getLogger(__name__)

# 056 M4：DEFAULT_FAST_MODEL / DEFAULT_STRONG_MODEL 已在顶部从引擎 panoptes.config
# 再导出（唯一事实源）；此处不再重复定义，避免两套常量分歧。


def key_source(path: Path, env_name: str, key_file_env: str) -> str | None:
    """056 R8：报告一把密钥的**来源**而绝不生成它。

    优先级 `env > *_KEY_FILE > 预存文件`；返回 ``"env" / "key_file" / "file"``，
    若三者皆无（需要自动生成）返回 ``None``。生产多副本 fail-fast 用它判断
    "会不会被迫自动生成"——副本间无法互相发现密钥，自动生成会让各副本各持一把。
    只读来源，不读/不记密钥值本身（宪法 VIII）。
    """
    if os.environ.get(env_name, "").strip():
        return "env"
    kf = os.environ.get(key_file_env, "").strip()
    if kf and Path(kf).exists():
        return "key_file"
    try:
        if path.exists() and path.read_bytes().strip():
            return "file"
    except OSError:
        return None
    return None


#: 聊天层三态（033 P0-5 / T093）。顺序固定：legacy → shadow → investigation_only。
INVESTIGATION_MODES = ("legacy", "shadow", "investigation_only")


def _investigation_mode() -> str:
    """读三态开关；兼容旧的布尔 `PANOPTES_INVESTIGATION_DEFAULT`。

    旧布尔 true 的语义是"内核先试、失败回退"——这正是 `shadow`，不是
    `investigation_only`。所以兼容映射必须是 true→shadow，避免升级后
    悄悄把回退能力关掉。
    """
    raw = os.environ.get("PANOPTES_INVESTIGATION_MODE", "").strip().lower()
    if raw in INVESTIGATION_MODES:
        return raw
    return "shadow" if _env_bool("PANOPTES_INVESTIGATION_DEFAULT", False) else "legacy"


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
    port: int = field(default_factory=lambda: _env_int("PANOPTES_PORT", 18898))

    # -- 关系库（003 收口）：默认 SQLite（开发/测试）；compose 走 PostgreSQL --
    #: `postgresql://user:pass@host:5432/db`；空 = `var/platform.db`（SQLite WAL）。
    db_url: str = field(default_factory=lambda: os.environ.get("PANOPTES_DB_URL", "").strip())

    # -- 对象存储（003 收口）：local（开发/测试）| s3（MinIO/S3/OSS）--
    storage_backend: str = field(default_factory=lambda: os.environ.get("PANOPTES_STORAGE_BACKEND", "local").strip().lower())
    s3_endpoint: str = field(default_factory=lambda: os.environ.get("PANOPTES_S3_ENDPOINT", "").strip())
    s3_bucket: str = field(default_factory=lambda: os.environ.get("PANOPTES_S3_BUCKET", "panoptes").strip())
    s3_access_key: str = field(default_factory=lambda: os.environ.get("PANOPTES_S3_ACCESS_KEY", "").strip())
    s3_secret_key: str = field(default_factory=lambda: os.environ.get("PANOPTES_S3_SECRET_KEY", "").strip())
    s3_region: str = field(default_factory=lambda: os.environ.get("PANOPTES_S3_REGION", "us-east-1").strip())
    s3_secure: bool = field(default_factory=lambda: _env_bool("PANOPTES_S3_SECURE", False))
    s3_path_style: bool = field(default_factory=lambda: _env_bool("PANOPTES_S3_PATH_STYLE", True))

    # -- 限流 / 并发 / 保留（FR-046：全部环境变量可调）--
    rate_limit_per_min: int = field(default_factory=lambda: max(1, _env_int("PANOPTES_RATE_LIMIT_PER_MIN", 60)))
    rate_limit_burst: int = field(default_factory=lambda: max(1, _env_int("PANOPTES_RATE_LIMIT_BURST", 10)))
    #: 多 API 副本共享令牌桶；空 = 进程内内存（单副本）。compose 默认接 Redis。
    redis_url: str = field(default_factory=lambda: os.environ.get("PANOPTES_REDIS_URL", "").strip())
    #: 租户级任务并发上限（003）。055 T029：区域监测/统计逐源 fan-out 任务同时受
    #: task_concurrency（全局工位）与本值（租户配额）约束，实际并行=min(两者)。
    #: 区域墙钟投影必须计入该排队（effort.project_region_effort 的 platform_queue），
    #: 不得把"并行"说成默认行为。调参只经环境变量显式声明（文档化，非静默）。
    tenant_concurrency: int = field(default_factory=lambda: max(1, _env_int("PANOPTES_TENANT_CONCURRENCY", 2)))
    #: 0 = 不自动清理（保持现有行为）；正数 = 终态任务保留天数
    retention_days: int = field(default_factory=lambda: max(0, _env_int("PANOPTES_RETENTION_DAYS", 0)))
    video_retention_days: int = field(default_factory=lambda: max(0, _env_int("PANOPTES_VIDEO_RETENTION_DAYS", 0)))

    # -- 检索（004）--
    #: 默认开启；关闭时 /api/search 返回 503 search_unavailable，入口显示禁用原因。
    retrieval_enabled: bool = field(default_factory=lambda: _env_bool("PANOPTES_RETRIEVAL_ENABLED", True))
    #: auto = 配置了模型目录就用 SigLIP 2，否则如实降级到 stub；
    #: stub = 确定性词法向量（P0/P1，非语义）；
    #: siglip2 = SigLIP 2 ONNX（legacy 代际）；embeddinggemma2 = EmbeddingGemma 2。
    #: 换型必须显式指定，不随配置推断——避免静默换模型后新旧向量混用。
    retrieval_embedder: str = field(default_factory=lambda: os.environ.get("PANOPTES_RETRIEVAL_EMBEDDER", "auto").strip().lower())
    #: 权重目录；可以指向外置盘（如 /Volumes/HIKSEMI/...）。不可用时构造失败并如实降级。
    retrieval_model_dir: str = field(default_factory=lambda: os.environ.get("PANOPTES_RETRIEVAL_MODEL_DIR", "").strip())
    #: auto = mps > cuda > cpu；显式指定用于复现与排障。
    retrieval_model_device: str = field(default_factory=lambda: os.environ.get("PANOPTES_RETRIEVAL_MODEL_DEVICE", "auto").strip().lower())
    #: 只允许 float32 / bfloat16：官方明确 fp16 会 NaN 或静默劣化（spec FR-037）。
    retrieval_model_dtype: str = field(default_factory=lambda: os.environ.get("PANOPTES_RETRIEVAL_MODEL_DTYPE", "float32").strip().lower())
    #: MRL 截断维度；768 主用，512/256 只用于粗召回，截断后由编码器重新归一化。
    retrieval_mrl_dim: int = field(default_factory=lambda: _env_int("PANOPTES_RETRIEVAL_MRL_DIM", 768))
    retrieval_top_k_max: int = field(default_factory=lambda: max(1, min(100, _env_int("PANOPTES_RETRIEVAL_TOP_K_MAX", 100))))
    retrieval_strong_threshold: float = field(default_factory=lambda: min(1.0, max(0.0, _env_float("PANOPTES_RETRIEVAL_STRONG_THRESHOLD", 0.62))))
    retrieval_weak_threshold: float = field(default_factory=lambda: min(1.0, max(0.0, _env_float("PANOPTES_RETRIEVAL_WEAK_THRESHOLD", 0.30))))
    #: 视觉阈值 0 = 自动：用编码器 profile 里的校准值（没配就退回 SigLIP 的 legacy 值）。
    #: 不同模型余弦分布差一个量级——SigLIP 文本→帧 0.08–0.20，EmbeddingGemma 2 在 0.5 上下；
    #: 写死一个数必然在换型后要么全命中、要么全不命中。显式设 >0 才覆盖。
    retrieval_visual_text_strong: float = field(default_factory=lambda: min(1.0, max(0.0, _env_float("PANOPTES_RETRIEVAL_VISUAL_TEXT_STRONG", 0.0))))
    retrieval_visual_text_weak: float = field(default_factory=lambda: min(1.0, max(0.0, _env_float("PANOPTES_RETRIEVAL_VISUAL_TEXT_WEAK", 0.0))))
    retrieval_visual_query_strong: float = field(default_factory=lambda: min(1.0, max(0.0, _env_float("PANOPTES_RETRIEVAL_VISUAL_QUERY_STRONG", 0.0))))
    retrieval_visual_query_weak: float = field(default_factory=lambda: min(1.0, max(0.0, _env_float("PANOPTES_RETRIEVAL_VISUAL_QUERY_WEAK", 0.0))))
    retrieval_freshness_s: int = field(default_factory=lambda: max(1, _env_int("PANOPTES_RETRIEVAL_FRESHNESS_S", 60)))
    #: 每次检索前最多补多少个历史任务（一次性；补过的任务有 outbox 行，不会重复补）。
    retrieval_backfill_limit: int = field(default_factory=lambda: max(0, _env_int("PANOPTES_RETRIEVAL_BACKFILL_LIMIT", 100)))
    #: 每次检索**同步处理**多少个 outbox 条目；剩余留给后续请求/后台，避免首搜被回填拖住。
    retrieval_backfill_process_limit: int = field(default_factory=lambda: max(1, min(100, _env_int("PANOPTES_RETRIEVAL_BACKFILL_PROCESS_LIMIT", 8))))
    #: 任意视频入库：抽样帧上限与每次查询视频的抽样帧上限。超过上限按时长均匀降采样。
    retrieval_index_max_frames: int = field(default_factory=lambda: max(1, min(2000, _env_int("PANOPTES_RETRIEVAL_INDEX_MAX_FRAMES", 300))))
    #: 单个分析任务最多索引多少张证据帧；防止事件很多的长视频把一次回填拖成几分钟。
    retrieval_task_frame_max: int = field(default_factory=lambda: max(1, min(300, _env_int("PANOPTES_RETRIEVAL_TASK_FRAME_MAX", 60))))
    retrieval_query_frames: int = field(default_factory=lambda: max(1, min(64, _env_int("PANOPTES_RETRIEVAL_QUERY_FRAMES", 16))))
    retrieval_query_image_max_mb: int = field(default_factory=lambda: max(1, min(50, _env_int("PANOPTES_RETRIEVAL_QUERY_IMAGE_MAX_MB", 10))))
    #: 一次视觉检索最多扫描的帧记录数；超过时按 video/time 过滤后截断，并在响应里说明。
    retrieval_visual_scan_limit: int = field(default_factory=lambda: max(100, _env_int("PANOPTES_RETRIEVAL_VISUAL_SCAN_LIMIT", 20000)))

    # -- 执行模式：1 = 进程内 worker（开发）；0 = 独立 worker 进程（compose）--
    embedded_worker: bool = field(default_factory=lambda: _env_bool("PANOPTES_EMBEDDED_WORKER", True))
    #: 任务结束后是否保留本地 scratch（对象存储成为真值后可由 GC 清理）
    keep_local_artifacts: bool = field(default_factory=lambda: _env_bool("PANOPTES_KEEP_LOCAL_ARTIFACTS", True))

    # -- 040 电影叙事索引（film）--
    #: 默认关闭直到 M0 出口；显式开启才接受 mode=film。
    #: **这里只放平台级开关与预算**——镜头切分阈值、合并相似度、簇大小、幕数、
    #: 每场景帧数一律属于场景包资产 `scenario/packs/film_index.py`（宪法 Principle VII）。
    film_enabled: bool = field(default_factory=lambda: _env_bool("PANOPTES_FILM", False))
    #: 一次 BUILD 的模型调用上限（超出即进 verification-failed/degraded，绝不静默放弃）。
    film_budget_calls: int = field(default_factory=lambda: max(0, _env_int(
        "PANOPTES_FILM_BUDGET_CALLS", 240)))
    #: 一次 BUILD 的墙钟上限（分钟）；只作熔断，不是性能承诺。
    film_budget_wall_min: int = field(default_factory=lambda: max(1, _env_int(
        "PANOPTES_FILM_BUDGET_WALL_MIN", 90)))

    # -- 016 视频/大图并行分析（superpod）--
    #: 默认关闭直到 SP1 出口；显式开启才接受 mode=superpod。
    superpod_enabled: bool = field(default_factory=lambda: _env_bool("PANOPTES_SUPERPOD", False))
    #: 确定性感知池（线程 + ffmpeg 子进程 + ONNX）；0 = 自动 min(8, cpu)。
    superpod_perception_workers: int = field(default_factory=lambda: max(
        0, _env_int("PANOPTES_SUPERPOD_PERCEPTION_WORKERS", 0)))
    superpod_vision_workers: int = field(default_factory=lambda: max(
        1, _env_int("PANOPTES_SUPERPOD_VISION_WORKERS", 4)))
    #: 有界队列；0 = 2× 池大小（背压不做无界堆积）。
    superpod_queue_limit: int = field(default_factory=lambda: max(
        0, _env_int("PANOPTES_SUPERPOD_QUEUE_LIMIT", 0)))
    #: 单幅影像像素上限（超过即显式拒绝，不静默降采样）。
    superpod_max_media_mp: float = field(default_factory=lambda: max(
        1.0, _env_float("PANOPTES_SUPERPOD_MAX_MEDIA_MP", 200.0)))

    # -- 令牌 / 会话 Cookie --
    token_ttl_hours: int = field(default_factory=lambda: _env_int("PANOPTES_TOKEN_TTL_HOURS", 72))
    cookie_name: str = "panoptes_session"
    #: auto = 请求是 HTTPS（含反代 X-Forwarded-Proto）时加 Secure；always/never 供特殊部署强制。
    cookie_secure: str = field(default_factory=lambda: (os.environ.get(
        "PANOPTES_COOKIE_SECURE", "auto").strip().lower() or "auto"))

    # -- 登录暴力破解防护 --
    #: 同一 IP 每分钟最多尝试次数（令牌桶，先于口令校验）。
    login_rate_per_min: int = field(default_factory=lambda: max(1, _env_int(
        "PANOPTES_LOGIN_RATE_PER_MIN", 20)))
    login_rate_burst: int = field(default_factory=lambda: max(1, _env_int(
        "PANOPTES_LOGIN_RATE_BURST", 10)))
    #: 同一账号在窗口内的失败次数上限；达到后即使口令正确也暂时拒绝（DB 审计计数，跨进程有效）。
    login_max_failures: int = field(default_factory=lambda: max(1, _env_int(
        "PANOPTES_LOGIN_MAX_FAILURES", 8)))
    login_window_s: int = field(default_factory=lambda: max(60, _env_int(
        "PANOPTES_LOGIN_WINDOW_S", 900)))

    # -- 056 US4：注册滥用防护（克隆登录限流范式）--
    #: 同一 IP 每分钟注册尝试上限（令牌桶）；窗口失败锁定走 DB 审计计数（跨进程有效）。
    register_rate_per_min: int = field(default_factory=lambda: max(1, _env_int(
        "PANOPTES_REGISTER_RATE_PER_MIN", 10)))
    register_rate_burst: int = field(default_factory=lambda: max(1, _env_int(
        "PANOPTES_REGISTER_RATE_BURST", 5)))
    register_max_failures: int = field(default_factory=lambda: max(1, _env_int(
        "PANOPTES_REGISTER_MAX_FAILURES", 8)))
    register_window_s: int = field(default_factory=lambda: max(60, _env_int(
        "PANOPTES_REGISTER_WINDOW_S", 900)))

    # -- 模型端点安全 --
    #: 生产必须为 0：只允许 HTTPS 模型端点（自签名内网网关可显式打开）。
    allow_insecure_model_urls: bool = field(default_factory=lambda: _env_bool(
        "PANOPTES_ALLOW_INSECURE_MODEL_URLS", True))
    #: 生产必须为 0：拒绝指向 localhost/私网/链路本地的模型端点（SSRF 防护）。
    allow_local_model_urls: bool = field(default_factory=lambda: _env_bool(
        "PANOPTES_ALLOW_LOCAL_MODEL_URLS", True))
    #: 逗号分隔的域名后缀白名单；为空 = 允许任意公网域名（仍做私网/IP 检查）。
    model_url_allowed_hosts: str = field(default_factory=lambda: os.environ.get(
        "PANOPTES_MODEL_URL_ALLOWED_HOSTS", "").strip())

    # -- 运行时环境标识（production 会启用默认口令/不安全配置的 fail-fast）--
    environment: str = field(default_factory=lambda: (os.environ.get(
        "PANOPTES_ENV", "development").strip().lower() or "development"))
    #: 只有确认请求来自可信反代（compose 的 Caddy）时才信任 X-Forwarded-For/Proto；
    #: 直连暴露时打开它会让客户端伪造来源 IP/协议。
    trust_proxy_headers: bool = field(default_factory=lambda: _env_bool(
        "PANOPTES_TRUST_PROXY_HEADERS", False))
    #: 是否公开 `/docs` 内部文档；默认关闭，生产只保留 OpenAPI（`/api/docs`）。
    expose_internal_docs: bool = field(default_factory=lambda: _env_bool(
        "PANOPTES_EXPOSE_INTERNAL_DOCS", False))

    # -- 056 多副本部署提示（R8/R9）--
    #: 显式副本数提示（默认 1）。生产 AND >1 ⇒ 三钥必须 env/预存注入，禁自动生成（fail-fast）。
    #: 不做 scale 自动探测：副本间无法互相发现，诚实要求显式声明。
    replicas: int = field(default_factory=lambda: max(1, _env_int("PANOPTES_REPLICAS", 1)))
    #: 启动恢复 leader 提示（R9）：多副本时仅 leader 重放 pending run，避免重复恢复。
    #: 默认 True（单副本即 leader）；US5 接线恢复门控时消费本提示。
    resume_leader: bool = field(default_factory=lambda: _env_bool("PANOPTES_RESUME_LEADER", True))

    # -- 上传与执行 --
    #: 062：单文件上限默认 512→4096 MB。前提（同批落地）：compose 给 api/worker 设
    #: TMPDIR=/data/tmp（UploadFile spool 落磁盘卷，不再记 tmpfs 进容器内存 cgroup），
    #: 否则大文件会先 OOM API 容器（2026-11-26 实测：常驻 1.86GiB/2GiB + tmpfs 记账）。
    max_upload_mb: int = field(default_factory=lambda: _env_int("PANOPTES_MAX_UPLOAD_MB", 4096))
    #: 062：分片上传参数（会话式，contracts/chunked-upload.md）。
    #: 单片默认 8 MiB（钳制 4–64）；会话 TTL 24h；每用户活跃会话上限 4。
    upload_chunk_mb: int = field(default_factory=lambda: max(1, _env_int("PANOPTES_UPLOAD_CHUNK_MB", 8)))
    upload_session_ttl_h: int = field(default_factory=lambda: max(1, _env_int("PANOPTES_UPLOAD_SESSION_TTL_H", 24)))
    upload_max_active: int = field(default_factory=lambda: max(1, _env_int("PANOPTES_UPLOAD_MAX_ACTIVE", 4)))
    #: 062：单轮多视频执行上限 8→16（055 MAX_CHILDREN 语义不变：超出显式"未提交"）。
    #: 这是并发/预算投影参数，不是执行循环分支（宪法 X）。
    max_children: int = field(default_factory=lambda: max(1, _env_int("PANOPTES_MAX_CHILDREN", 16)))
    #: 全局任务工位并发（003）。默认 1 = 平台任务串行排队（诚实基线）。
    #: 055 T029：区域 N 路 fan-out（监测/统计逐源任务）默认按本值排队；
    #: N×30min 基线实跑如需并行，必须显式设置 PANOPTES_TASK_CONCURRENCY 并在
    #: 报告里声明调参（文档化，非静默改默认语义）。进程内 A4 子勘查并发由
    #: effort.max_parallel_children 投影，不走本队列（见 effort.project_region_effort）。
    task_concurrency: int = field(default_factory=lambda: max(1, _env_int("PANOPTES_TASK_CONCURRENCY", 1)))
    engine_timeout_s: int = field(default_factory=lambda: _env_int("PANOPTES_ENGINE_TIMEOUT_S", 3600))

    # -- 模型策略（FR-046；管理员页可改，改在库里，这里的值是"库中无记录时的初始值"）--
    allow_user_config: bool = field(default_factory=lambda: _env_bool("PANOPTES_ALLOW_USER_CONFIG", True))
    allow_system_models: bool = field(default_factory=lambda: _env_bool("PANOPTES_ALLOW_SYSTEM_MODELS", True))
    allow_local_gateway: bool = field(default_factory=lambda: _env_bool("PANOPTES_ALLOW_LOCAL_GATEWAY", True))

    # -- 平台网关（可选；仅经环境变量注入，不落库）--
    gateway_base_url: str = field(default_factory=lambda: os.environ.get("PANOPTES_GATEWAY_BASE_URL", "").strip())
    gateway_api_key: str = field(default_factory=lambda: os.environ.get("PANOPTES_GATEWAY_API_KEY", "").strip())

    # -- openjiuwen ReAct 对话运行时 --
    # auto = SDK 可用就走 ReAct，不可用如实回退单次回答；off = 完全关闭（测试/离线部署）。
    agent_runtime: str = field(default_factory=lambda: os.environ.get(
        "PANOPTES_AGENT_RUNTIME", "auto").strip().lower() or "auto")
    agent_max_iterations: int = field(default_factory=lambda: max(1, _env_int(
        "PANOPTES_AGENT_MAX_ITERATIONS", 20)))
    agent_timeout_s: int = field(default_factory=lambda: max(5, _env_int(
        "PANOPTES_AGENT_TIMEOUT_S", 80)))
    #: 2026-11-17（MINERVA 锚点实测）：有视觉能力的调查轮，墙钟按**视频时长**伸缩
    #: （180s + 1.2×时长），但不超过这个上限。固定墙钟会让长视频必然被砍。
    #: 2026-11-20：600→3600，须覆盖 effort 表 max/long 的 3000s 与 30min 视频的
    #: 时长伸缩目标（180+1.2×1800=2340s），否则翻倍后的墙钟会被旧上限腰斩。
    agent_max_turn_timeout_s: int = field(default_factory=lambda: max(60, _env_int(
        "PANOPTES_AGENT_MAX_TURN_TIMEOUT_S", 3600)))
    agent_concurrency: int = field(default_factory=lambda: max(1, _env_int(
        "PANOPTES_AGENT_CONCURRENCY", 2)))
    #: 028：开放问题（"到底有没有事故"）是否允许 agent 自主粗看→精看。
    #: 旧 A0–A3 契约测试设为 false 保持确定性；生产默认 true。
    agent_open_exploration: bool = field(default_factory=lambda: _env_bool(
        "PANOPTES_AGENT_OPEN_EXPLORATION", True))
    #: 028 补口：ReAct 取证前先出一份工具计划（复杂度 + 顺序），模型可据此调整；
    #: 规划调用失败一律回退启发式（零 token），不影响本轮取证。
    agent_react_plan: bool = field(default_factory=lambda: _env_bool(
        "PANOPTES_AGENT_REACT_PLAN", True))
    #: 深推理前自动补建分段索引（零 token）：没有索引时长视频会退化成 3 个固定窗，
    #: 2026-11-02 实测 455s 视频因此 29 帧看完整片。索引只建一次，失败如实降级。
    agent_deep_auto_index: bool = field(default_factory=lambda: _env_bool(
        "PANOPTES_AGENT_DEEP_AUTO_INDEX", True))
    agent_deep_auto_index_min_s: float = field(default_factory=lambda: max(0.0, _env_float(
        "PANOPTES_AGENT_DEEP_AUTO_INDEX_MIN_S", 60.0)))
    # -- 011 统一 Agent 核心 --
    #: 单次 ReAct/Recipe 的工具调用上限（与墙钟共同构成预算）。2026-11-20 翻倍 12→24。
    agent_max_tool_calls: int = field(default_factory=lambda: max(1, _env_int(
        "PANOPTES_AGENT_MAX_TOOL_CALLS", 24)))
    #: 计划确认令牌有效期；计划范围/成本哈希变化即失效。
    agent_plan_ttl_s: int = field(default_factory=lambda: max(60, _env_int(
        "PANOPTES_AGENT_PLAN_TTL_S", 900)))
    #: 计划预览里“预计成本超过此值必须确认”的阈值（USD）。
    agent_plan_confirm_over_usd: float = field(default_factory=lambda: max(0.0, _env_float(
        "PANOPTES_AGENT_PLAN_CONFIRM_OVER_USD", 0.0)))
    #: A0/A1/A2 的时延目标只用于展示与基准，不改变执行逻辑。
    agent_a0_p95_s: float = field(default_factory=lambda: max(0.1, _env_float(
        "PANOPTES_AGENT_A0_P95_S", 10.0)))
    agent_a1_p95_s: float = field(default_factory=lambda: max(0.1, _env_float(
        "PANOPTES_AGENT_A1_P95_S", 10.0)))
    agent_a2_p95_s: float = field(default_factory=lambda: max(0.1, _env_float(
        "PANOPTES_AGENT_A2_P95_S", 30.0)))
    agent_plan_preview_p95_s: float = field(default_factory=lambda: max(0.1, _env_float(
        "PANOPTES_AGENT_PLAN_PREVIEW_P95_S", 5.0)))
    #: balanced | cost | quality；路由必须记录候选与实际选择。
    agent_routing_policy: str = field(default_factory=lambda: (
        os.environ.get("PANOPTES_AGENT_ROUTING_POLICY", "balanced").strip().lower()
        or "balanced"))
    #: 部署形态：cloud | on_prem | hybrid | edge | air_gapped。
    deployment_profile: str = field(default_factory=lambda: (
        os.environ.get("PANOPTES_DEPLOYMENT_PROFILE", "on_prem").strip().lower()
        or "on_prem"))
    #: confirmed Claim 的最少独立证据数；领域包可声明单证据例外。
    agent_evidence_min: int = field(default_factory=lambda: max(1, _env_int(
        "PANOPTES_AGENT_EVIDENCE_MIN", 2)))
    #: 注入意图/合成提示的历史消息条数上限（防止上下文无限增长）。
    agent_context_messages: int = field(default_factory=lambda: max(1, min(64, _env_int(
        "PANOPTES_AGENT_CONTEXT_MESSAGES", 16))))
    # -- 011 开放接口（默认关闭；安装 interop extra 后由部署方显式开启）--
    mcp_enabled: bool = field(default_factory=lambda: _env_bool("PANOPTES_MCP_ENABLED", False))
    #: 逗号分隔的 MCP 工具 allowlist；空 = 只允许内置只读 + 已确认写工具。
    mcp_tool_allowlist: str = field(default_factory=lambda: os.environ.get(
        "PANOPTES_MCP_TOOL_ALLOWLIST", "").strip())
    a2a_enabled: bool = field(default_factory=lambda: _env_bool("PANOPTES_A2A_ENABLED", False))
    #: A2A Agent Card 的公开基址；空 = 按请求 host 推导。
    a2a_base_url: str = field(default_factory=lambda: os.environ.get(
        "PANOPTES_A2A_BASE_URL", "").strip())
    #: 默认校验模型网关 TLS 证书；仅在明确的自签名内网网关场景下才允许关闭。
    agent_verify_ssl: bool = field(default_factory=lambda: _env_bool(
        "PANOPTES_AGENT_VERIFY_SSL", True))
    # -- 通用工具插件（时间/计算/搜索/抓取）--
    #: 总开关；关闭后 agent 只剩平台只读工具（仍可用）。
    agent_general_tools: bool = field(default_factory=lambda: _env_bool(
        "PANOPTES_AGENT_GENERAL_TOOLS", True))
    #: 联网搜索与抓取分开开关：离线/内网部署可以只留时间与计算。
    agent_web_search: bool = field(default_factory=lambda: _env_bool(
        "PANOPTES_AGENT_WEB_SEARCH", True))
    agent_web_fetch: bool = field(default_factory=lambda: _env_bool(
        "PANOPTES_AGENT_WEB_FETCH", True))
    #: 单次搜索/抓取的网络超时与抓取上限；仍受 harness 总超时约束。
    agent_web_timeout_s: int = field(default_factory=lambda: max(5, _env_int(
        "PANOPTES_AGENT_WEB_TIMEOUT_S", 15)))
    agent_web_max_chars: int = field(default_factory=lambda: max(500, _env_int(
        "PANOPTES_AGENT_WEB_MAX_CHARS", 6000)))
    #: 可选：只允许抓取这些域名后缀（逗号分隔）；空 = 任意公网域名（仍做私网检查）。
    agent_web_allowed_hosts: str = field(default_factory=lambda: os.environ.get(
        "PANOPTES_AGENT_WEB_ALLOWED_HOSTS", "").strip())

    # -- 运行时翻译（兜底通道：双语主路径是"产物层原生双语"，不是事后翻译）--
    #: 总开关；关闭时 `/api/translate` 显式 503 + 原因，界面退回"只显示原文"。
    translation_enabled: bool = field(default_factory=lambda: _env_bool(
        "PANOPTES_TRANSLATION_ENABLED", True))
    #: 默认提供方：gateway（平台已配置模型的独立请求）/ bing / google / none。
    translation_provider: str = field(default_factory=lambda: os.environ.get(
        "PANOPTES_TRANSLATION_PROVIDER", "gateway").strip().lower())
    #: 单次请求的原文上限（UTF-16 code units）；**调用方负责分片**。
    translation_max_text_chars: int = field(default_factory=lambda: max(500, _env_int(
        "PANOPTES_TRANSLATION_MAX_TEXT_CHARS", 4000)))
    #: 单次翻译的墙钟上限（秒）。
    translation_timeout_s: float = field(default_factory=lambda: max(2.0, _env_float(
        "PANOPTES_TRANSLATION_TIMEOUT_S", 20.0)))
    #: 匿名提供方端点的额外允许域名（逗号分隔）；匿名端点仍走 SSRF 私网检查。
    translation_allowed_hosts: str = field(default_factory=lambda: os.environ.get(
        "PANOPTES_TRANSLATION_ALLOWED_HOSTS", "").strip())

    # -- 012 深推理：预算上界（全部环境变量可调；默认值与 research.md D10 一致）--
    #: 深推理总开关；关闭时显式降级为单轮观察，不静默假装“已推理”。
    agent_deep_reasoning: bool = field(default_factory=lambda: _env_bool(
        "PANOPTES_AGENT_DEEP_REASONING", True))
    #: 取证轮数上限；每轮含 locate/observe/link/assess。
    agent_reasoning_rounds: int = field(default_factory=lambda: max(1, _env_int(
        "PANOPTES_AGENT_REASONING_ROUNDS", 3)))
    #: 每轮最多细看几个候选窗口；超过时按打分截断，并在覆盖里声明未看。
    agent_reasoning_windows_per_round: int = field(default_factory=lambda: max(1, _env_int(
        "PANOPTES_AGENT_REASONING_WINDOWS_PER_ROUND", 3)))
    #: 整次推理进入证据的帧数上限。长视频按"轮数 × 每轮窗口 × 每窗帧数"取，
    #: 45 帧只够 1.5 轮（2026-11-02 实测 455s 视频第二轮就见底 → 无法确定）；
    #: 120 帧刚好覆盖 4 轮 × 3 窗 × 10 帧，且视觉调用仍受 12 次上限约束。
    agent_reasoning_max_frames: int = field(default_factory=lambda: max(1, _env_int(
        "PANOPTES_AGENT_REASONING_MAX_FRAMES", 120)))
    #: 视觉模型调用次数上限（一次调用可带多帧）。
    agent_reasoning_max_vision_calls: int = field(default_factory=lambda: max(1, _env_int(
        "PANOPTES_AGENT_REASONING_MAX_VISION_CALLS", 12)))
    #: 输入 token 上限；SDK 不返回用量时保持“未知”，不把 0 当真实用量。
    agent_reasoning_max_input_tokens: int = field(default_factory=lambda: max(1000, _env_int(
        "PANOPTES_AGENT_REASONING_MAX_INPUT_TOKENS", 80000)))
    #: 墙钟上限（秒）；到点后不再开始新一轮。
    agent_reasoning_wall_s: float = field(default_factory=lambda: max(1.0, _env_float(
        "PANOPTES_AGENT_REASONING_WALL_S", 300.0)))
    #: 15–60 分钟视频允许的轮数；帧/调用上限不放大。
    agent_reasoning_long_video_rounds: int = field(default_factory=lambda: max(1, _env_int(
        "PANOPTES_AGENT_REASONING_LONG_VIDEO_ROUNDS", 4)))
    #: 分段索引：扫描帧率、双阈值、段长边界（免费信号参数，改这些要重记版本）。
    agent_segment_scan_fps: float = field(default_factory=lambda: max(0.1, _env_float(
        "PANOPTES_AGENT_SEGMENT_SCAN_FPS", 2.0)))
    agent_segment_threshold_high: float = field(default_factory=lambda: max(0.0, _env_float(
        "PANOPTES_AGENT_SEGMENT_THRESHOLD_HIGH", 0.18)))
    agent_segment_threshold_low: float = field(default_factory=lambda: max(0.0, _env_float(
        "PANOPTES_AGENT_SEGMENT_THRESHOLD_LOW", 0.06)))
    agent_segment_min_s: float = field(default_factory=lambda: max(0.5, _env_float(
        "PANOPTES_AGENT_SEGMENT_MIN_S", 2.0)))
    agent_segment_max_s: float = field(default_factory=lambda: max(5.0, _env_float(
        "PANOPTES_AGENT_SEGMENT_MAX_S", 120.0)))

    #: 单窗帧数（012 的死旋钮修复）：既往 `reasoning/budget.py` 读它但此处没有定义，
    #: 导致永远取常量 10、运维无法调。补齐后与 `agent_reasoning_max_frames` 一起生效。
    agent_reasoning_frames_per_window: int = field(default_factory=lambda: max(1, _env_int(
        "PANOPTES_AGENT_REASONING_FRAMES_PER_WINDOW", 10)))

    # -- 032 勘查循环（AnalystLoop）--
    #: 总开关。关闭时 `/api/agent/chat` 保持既有路径，勘查端点返回 503 与原因。
    investigation_enabled: bool = field(default_factory=lambda: _env_bool(
        "PANOPTES_INVESTIGATION_ENABLED", True))
    #: 是否让勘查循环接管"看画面"类问题（替代 A2 的确定性抽帧）。
    #: **已废弃**：布尔开关只作为 `PANOPTES_INVESTIGATION_MODE` 的兼容写法
    #: （true→shadow / false→legacy）。新代码一律读 `investigation_mode`。
    investigation_default_mode: bool = field(default_factory=lambda: _env_bool(
        "PANOPTES_INVESTIGATION_DEFAULT", False))
    #: 聊天层三态（P0-5 / T093）：
    #: - `legacy`：勘查内核不接管聊天（默认）；
    #: - `shadow`：按采样双跑，失败回退旧路径，并在轨迹里写明原因与真实引擎；
    #: - `investigation_only`：内核接管，失败必须显式降级回答，**禁止静默回退**。
    investigation_mode: str = field(default_factory=_investigation_mode)
    #: shadow 灰度采样比例（0–1）。按 `conversation_id + 文本` 的稳定哈希采样，
    #: 同一句追问在同一会话里结果可复现；默认 1.0 = 每次都先试内核。
    #: 注意 shadow **不是双跑**：内核成功即返回，失败才回退旧路径，所以不存在
    #: 双倍模型成本；采样只用于分批灰度（例如先 0.1 观察质量）。
    investigation_shadow_sample: float = field(default_factory=lambda: min(1.0, max(0.0, _env_float(
        "PANOPTES_INVESTIGATION_SHADOW_SAMPLE", 1.0))))
    #: 聊天长任务转异步作业的阈值（秒）。0 = 关闭；启用时 `investigation_only` +
    #: 单视频且时长 ≥ 阈值 → 立即 202 + 后台作业，消息终态回写（T098）。
    investigation_chat_async_threshold_s: float = field(default_factory=lambda: max(0.0, _env_float(
        "PANOPTES_INVESTIGATION_CHAT_ASYNC_THRESHOLD_S", 0.0)))
    #: 未建档时的时长分流阈值（秒）：不超过直接视觉勘查，超过先建档（FR-069）。
    investigation_index_threshold_s: float = field(default_factory=lambda: max(0.0, _env_float(
        "PANOPTES_INVESTIGATION_INDEX_THRESHOLD_S", 300.0)))
    #: 单轮取证次数硬顶。取代硬编码的 3（`agent_runtime.py:277`），可配置且可被用户覆盖；
    #: T-20261110-02 起默认与 `agent_evidence_calls_cap` 对齐；2026-11-20 翻倍 24→48，
    #: 与 effort 预算表翻倍保持一致，避免长视频细看被旧硬顶腰斩。
    agent_max_evidence_calls: int = field(default_factory=lambda: max(1, _env_int(
        "PANOPTES_AGENT_MAX_EVIDENCE_CALLS", 48)))
    #: T-20261110-02：有视频默认进同一条 Video Agent Loop（不再按题型挑引擎）。
    #: 关闭只用于隔离旧契约测试/离线部署；关闭时明确回退旧档位路径。
    agent_loop_enabled: bool = field(default_factory=lambda: _env_bool(
        "PANOPTES_AGENT_LOOP", True))
    #: T-20261110-02：取证预算 = 视频时长比例 × 用户档位，并有下限保证
    #: 「1 次全片 motion_map + 若干次 scan/zoom」。
    agent_evidence_calls_per_minute: float = field(default_factory=lambda: max(0.1, _env_float(
        "PANOPTES_AGENT_EVIDENCE_CALLS_PER_MINUTE", 32.0)))
    agent_evidence_calls_floor: int = field(default_factory=lambda: max(1, _env_int(
        "PANOPTES_AGENT_EVIDENCE_CALLS_FLOOR", 16)))
    agent_evidence_calls_cap: int = field(default_factory=lambda: max(1, _env_int(
        "PANOPTES_AGENT_EVIDENCE_CALLS_CAP", 48)))
    #: 单次取证的默认帧数（工具可逐次覆盖）。
    agent_evidence_frames: int = field(default_factory=lambda: max(1, _env_int(
        "PANOPTES_AGENT_EVIDENCE_FRAMES", 20)))
    #: 单次取证允许模型申请的最大帧数。这是**载荷与成本**的物理上限（网关 >7MB 会写超时），
    #: 不是"不许看更多"的产品判断——要看更多就多发几次。
    agent_evidence_frames_max: int = field(default_factory=lambda: max(1, _env_int(
        "PANOPTES_AGENT_EVIDENCE_FRAMES_MAX", 48)))
    #: 三档预算预设的 token 额度：fast=快 / standard=标准 / thorough=彻底（FR-045）。
    investigation_budget_tokens: str = field(default_factory=lambda: os.environ.get(
        "PANOPTES_INVESTIGATION_BUDGET_TOKENS",
        "fast=120000,standard=220000,thorough=420000").strip())
    #: 三档共享的其余预算轴默认值（墙钟秒 / 本地算力秒 / 帧数）。
    investigation_budget_wall_s: float = field(default_factory=lambda: max(1.0, _env_float(
        "PANOPTES_INVESTIGATION_BUDGET_WALL_S", 600.0)))
    investigation_budget_cpu_s: float = field(default_factory=lambda: max(0.0, _env_float(
        "PANOPTES_INVESTIGATION_BUDGET_CPU_S", 300.0)))
    investigation_budget_frames: int = field(default_factory=lambda: max(1, _env_int(
        "PANOPTES_INVESTIGATION_BUDGET_FRAMES", 400)))
    #: 进入提示词的视图投影 token 上限；适配 1M 上下文模型同时保留安全软上限（FR-015）。
    investigation_projection_max_tokens: int = field(default_factory=lambda: max(256, _env_int(
        "PANOPTES_INVESTIGATION_PROJECTION_MAX_TOKENS", 120000)))
    #: 软预算触顶比例：到此必须二选一（收尾 / 申请扩张），默认 0.8（FR-046）。
    investigation_budget_warn_ratio: float = field(default_factory=lambda: min(0.95, max(0.5, _env_float(
        "PANOPTES_INVESTIGATION_BUDGET_WARN_RATIO", 0.8))))
    #: 单次勘查最多进入正文的结论数 / 最多复核数（FR-049）。
    investigation_max_findings: int = field(default_factory=lambda: max(1, _env_int(
        "PANOPTES_INVESTIGATION_MAX_FINDINGS", 3)))
    investigation_max_reviews: int = field(default_factory=lambda: max(0, _env_int(
        "PANOPTES_INVESTIGATION_MAX_REVIEWS", 5)))

    # -- 059 视频深度侦查原语、分层记忆与数字暗房开关 --
    #: 关键窗口倒放开关（order="reverse"，默认开启；置 0 显式拒绝并降级正序）。
    enable_reverse_inspect: bool = field(default_factory=lambda: _env_bool(
        "PANOPTES_ENABLE_REVERSE_INSPECT", True))
    #: 数字暗房模式：off | physical | neural（默认 physical；neural 需先过 GT 门控）。
    darkroom_mode: str = field(default_factory=lambda: (
        os.environ.get("PANOPTES_DARKROOM_MODE", "physical").strip().lower()
        if os.environ.get("PANOPTES_DARKROOM_MODE", "physical").strip().lower() in ("off", "physical", "neural")
        else "physical"
    ))
    #: 上传/入库后自动后台冷建档（L0/L1/L2 + 分布式锁）；默认 0（渐进放量可设 1）。
    catalog_auto_build: bool = field(default_factory=lambda: _env_bool(
        "PANOPTES_CATALOG_AUTO_BUILD", False))
    #: ANN 向量检索后端：auto | linear | faiss | pgvector（默认 auto 按方言择优降级）。
    ann_backend: str = field(default_factory=lambda: (
        os.environ.get("PANOPTES_ANN_BACKEND", "auto").strip().lower()
        if os.environ.get("PANOPTES_ANN_BACKEND", "auto").strip().lower() in ("auto", "linear", "faiss", "pgvector")
        else "auto"
    ))
    #: 是否向 TaskPlanningRail 注入只读 [DynamicPlanningHints]（EIG/拟阵/相关折减 SPRT）。
    eig_hints: bool = field(default_factory=lambda: _env_bool(
        "PANOPTES_EIG_HINTS", True))
    #: zoom 无 target_handle 且传 roi+anchor_t 时是否允许零 Token 本地单目标跟踪兜底。
    enable_local_sot_fallback: bool = field(default_factory=lambda: _env_bool(
        "PANOPTES_ENABLE_LOCAL_SOT_FALLBACK", True))

    # -- 引导管理员 --
    #: 用户名/口令默认值**仅用于本机首次引导**；生产部署必须用环境变量覆盖。
    #: 库中已存在该用户后，这两个值不再有任何作用（不会重置口令）。
    bootstrap_admin: str = field(default_factory=lambda: os.environ.get("PANOPTES_ADMIN_USER", "jamespang"))
    bootstrap_password: str = field(default_factory=lambda: os.environ.get("PANOPTES_ADMIN_PASSWORD", "Nimei1234"))
    bootstrap_tenant: str = field(default_factory=lambda: os.environ.get("PANOPTES_ADMIN_TENANT", "Video Arts"))

    #: 引擎解释器：默认用当前解释器（平台与引擎同一个 venv）
    engine_python: str = field(default_factory=lambda: os.environ.get("PANOPTES_ENGINE_PYTHON", sys.executable))

    default_lang: str = field(default_factory=lambda: os.environ.get("PANOPTES_DEFAULT_LANG", "zh"))

    # -- 派生路径 --
    @property
    def db_target(self) -> Path | str:
        """`Database` 的连接目标：`PANOPTES_DB_URL` 优先，否则本地 SQLite 文件。"""
        return self.db_url or self.db_path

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
    def objects_dir(self) -> Path:
        """LocalStorage 的对象根（`var/objects/`；S3 模式不使用）。"""
        return self.var_dir / "objects"

    @property
    def media_key_path(self) -> Path:
        """**媒体签名密钥**（短时媒体 token 的 HMAC）。

        与会话密钥 `jwt.key`、凭证密钥 `secret.key` 三者分离：轮换任何一个都不牵连其余两个。
        媒体链接是"可撤销的短时授权"，而 JWT 是登录态、secret.key 是静态加密——
        混用会把三种泄露面焊在一起。
        """
        return self.var_dir / "media.key"

    @property
    def runs_dir(self) -> Path:
        return self.var_dir / "tasks"

    @property
    def progress_dir(self) -> Path:
        return self.var_dir / "progress"

    def ensure_dirs(self) -> None:
        for d in (self.var_dir, self.uploads_dir, self.runs_dir, self.progress_dir, self.objects_dir):
            d.mkdir(parents=True, exist_ok=True)

    def _load_or_create_key(self, path: Path) -> bytes:
        """读取/生成独立的 32 字节密钥（base64 文本、0600）。

        **为什么存 base64 文本**：密钥是随机字节，直接落盘再读回时任何"顺手 strip 一下"
        都会改变它（尾部恰好是空白字节时），导致"签发的令牌自己验不过"。
        编码成文本就没有这个歧义（实测踩到过：登录成功、下一个请求 401）。
        """
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            raw = path.read_text(encoding="ascii").strip()
            if raw:
                return base64.b64decode(raw)
        raw = secrets.token_bytes(32)
        self._materialize_b64_key(path, raw)
        return raw

    @staticmethod
    def _materialize_b64_key(path: Path, raw: bytes) -> None:
        """把 32 字节密钥以 base64 文本落盘（0600）。env 注入也物化到此，
        保持 vault 备份/成对还原快照三钥文件的口径不变（R8）。"""
        path.parent.mkdir(parents=True, exist_ok=True)
        # 先建成 0600 再写内容，避免"写完了才改权限"的窗口
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="ascii") as f:
            f.write(base64.b64encode(raw).decode("ascii"))

    @staticmethod
    def _decode_b64_32(value: str, source: str) -> bytes:
        try:
            raw = base64.b64decode(value.strip())
        except Exception as exc:
            raise ValueError(f"{source} 不是合法 base64") from exc
        if len(raw) != 32:
            raise ValueError(f"{source} 必须解码为 32 字节（实际 {len(raw)}）")
        return raw

    def _load_key_injected(self, path: Path, env_name: str, key_file_env: str) -> bytes:
        """056 R8：env > *_KEY_FILE > 预存文件/自动生成。env/key_file 命中即物化到
        path（0600）并跳过自动生成；日志只记来源不记值。非法注入值诚实报错，不静默生成。"""
        env_val = os.environ.get(env_name, "").strip()
        if env_val:
            raw = self._decode_b64_32(env_val, env_name)
            self._materialize_b64_key(path, raw)
            _LOG.info("key loaded name=%s source=env", env_name)
            return raw
        kf = os.environ.get(key_file_env, "").strip()
        if kf:
            raw = self._decode_b64_32(Path(kf).read_text(encoding="ascii"), key_file_env)
            self._materialize_b64_key(path, raw)
            _LOG.info("key loaded name=%s source=key_file", key_file_env)
            return raw
        return self._load_or_create_key(path)

    # -- 密钥 --
    def jwt_secret(self) -> bytes:
        """JWT 签名密钥：env/KEY_FILE 注入优先，否则 `var/jwt.key` 派生/生成（0600）。

        不硬编码、不进仓库：签名密钥一旦泄露，任何人都能伪造任意租户的令牌。
        """
        return self._load_key_injected(self.jwt_key_path, "PANOPTES_JWT_KEY", "PANOPTES_JWT_KEY_FILE")

    def media_secret(self) -> bytes:
        """媒体签名密钥（`var/media.key`）。独立于 jwt/secret 两把密钥；注入同 R8。"""
        return self._load_key_injected(self.media_key_path, "PANOPTES_MEDIA_KEY", "PANOPTES_MEDIA_KEY_FILE")

    def insecure_default_admin(self) -> bool:
        """是否仍在用默认引导口令（用于在界面上如实提示，而不是假装安全）。

        056 M6：只比较**值**——bootstrap_password 已读 env，若运维把
        PANOPTES_ADMIN_PASSWORD 显式设成内置默认值，同样判为不安全（堵住
        "显式设默认值即可绕过生产门"的洞）。
        """
        return self.bootstrap_password == "Nimei1234"


def region_queue_projection(settings: PlatformSettings | None = None) -> dict:
    """055 T029：区域任务 fan-out 排队**投影**（只读，不改任何默认语义）。

    监测/统计逐源 fan-out 的实际平台并行 = min(task_concurrency, tenant_concurrency)；
    默认 1/2 ⇒ 串行排队。区域墙钟投影必须计入该排队（FR-011/R3），基线实跑调参
    必须经环境变量显式声明并写进报告（文档化，非静默）。本函数不启动任务、
    不修改配置，只供投影/审计消费。
    """
    task_q = max(1, int(getattr(settings, "task_concurrency", 1) or 1)) if settings is not None else 1
    tenant_q = max(1, int(getattr(settings, "tenant_concurrency", 2) or 2)) if settings is not None else 2
    effective = min(task_q, tenant_q)
    return {
        "task_concurrency": task_q,
        "tenant_concurrency": tenant_q,
        "effective_parallel": effective,
        "serial_by_default": effective == 1,
        "tuning_env": ["PANOPTES_TASK_CONCURRENCY", "PANOPTES_TENANT_CONCURRENCY"],
        "declaration_zh": (
            f"平台任务 fan-out 排队投影：全局工位={task_q}、租户配额={tenant_q}，"
            f"实际并行={effective}"
            + ("（默认串行排队；并行需显式调参并声明）。" if effective == 1
               else "（已显式调参；须在基线报告中声明）。")),
        "declaration_en": (
            f"Platform task fan-out queue projection: workers={task_q}, tenant quota={tenant_q}, "
            f"effective parallel={effective}"
            + (" (serial queuing by default; parallelism requires explicit, declared tuning)."
               if effective == 1 else " (explicitly tuned; must be declared in the baseline report).")),
    }


_settings: PlatformSettings | None = None


def get_settings(refresh: bool = False) -> PlatformSettings:
    global _settings
    if _settings is None or refresh:
        _settings = PlatformSettings()
        _settings.ensure_dirs()
    return _settings

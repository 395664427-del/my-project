# 平台镜像（003 收口；056 T023 升级）。构建上下文是仓库根：
# Platform image (003 baseline; 056 T023 upgrade). Build context = repo root:
#   docker build -f deploy/Dockerfile -t panoptes .
#
# 基础镜像按 digest 固定（多架构 OCI index，含 linux/amd64 与 linux/arm64）。
# Base image pinned by digest (multi-arch OCI index incl. linux/amd64 + linux/arm64).
# digest 于 2026-11-24 经 pull-through 镜像站读取（本机直连 Docker Hub 被重置）；
# 部署前可用 `docker buildx imagetools inspect python:3.12-slim` 复核。
# Digest fetched 2026-11-24 via a pull-through mirror (direct Docker Hub was reset here);
# re-verify with `docker buildx imagetools inspect python:3.12-slim` before deployment.
FROM python:3.12-slim@sha256:37fc60d303cb9294d3718b5b48998a0210bb1c73611c1399ef5eb7964c0536e5

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DEBIAN_FRONTEND=noninteractive \
    PYTHONPATH=/app/src \
    PANOPTES_VAR_DIR=/data

# 构建期 apt 源：默认国内镜像（阿里云，2026-11-26 实测可达）；海外/华为云可覆盖：
#   官方源 --build-arg APT_MIRROR=deb.debian.org；华为云内网 APT_MIRROR=mirrors.huaweicloud.com
# Build-time apt mirror: CN default (Aliyun, reachability verified 2026-11-26). Overseas/Huawei
# overrides: official --build-arg APT_MIRROR=deb.debian.org; Huawei intranet mirrors.huaweicloud.com.
ARG APT_MIRROR=mirrors.aliyun.com
# 构建期 pip 索引（056 T023）：默认国内清华 TUNA；海外可覆盖
#   PIP_INDEX_URL=https://pypi.org/simple；华为云内网可用
#   PIP_INDEX_URL=https://mirrors.huaweicloud.com/repository/pypi/simple
# 依赖仍按 uv.lock 的 sha256 哈希门安装（--require-hashes）：镜像只换来源，不改字节。
# Build-time pip index (056 T023): CN default = Tsinghua TUNA; overseas override
#   PIP_INDEX_URL=https://pypi.org/simple; Huawei intranet mirrors.huaweicloud.com/repository/pypi/simple.
# Deps still install under the uv.lock sha256 hash gate (--require-hashes): mirrors change the
# source, never the bytes.
ARG PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple

# ffmpeg/ffprobe 是引擎与上传体检的硬依赖；libgl1 供 OpenCV；
# postgresql-client 提供 pg_dump/psql；procps 提供 pgrep；curl 用于 compose 健康检查。
# ffmpeg/ffprobe are hard deps of the engine and upload probe; libgl1 for OpenCV;
# postgresql-client provides pg_dump/psql; procps provides pgrep; curl for healthchecks.
RUN sed -i "s|http://deb.debian.org|http://${APT_MIRROR}|g; s|https://deb.debian.org|https://${APT_MIRROR}|g" /etc/apt/sources.list.d/debian.sources \
    && apt-get update && apt-get install -y --no-install-recommends \
        ffmpeg libgl1 libglib2.0-0 postgresql-client procps curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
# M8：依赖经仓库 uv.lock 锁定安装（可复现）。uv export --frozen 从 lock 导出
# 带 sha256 哈希的 requirements（不触网、不改 lock），pip --require-hashes 安装；
# 项目本身 --no-deps 安装（依赖已全部锁定）。uv 版本固定，导出器本身也可复现。
# M8: dependencies installed from the repo uv.lock (reproducible). `uv export --frozen`
# derives a sha256-hashed requirements file from the lock (offline, lock untouched);
# pip installs with --require-hashes; the project itself installs --no-deps (all deps
# already pinned). The uv version is pinned so the exporter is reproducible too.
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
# extras（056 T023）：storage=S3/OBS；agent=openjiuwen ReAct 运行时；redis=多副本共享限流；
# perception=onnxruntime（YOLOX 快路径可用）；retrieval=词法检索 + legacy ONNX 视觉路径。
# **刻意排除 embeddinggemma/torch**（GB 级重依赖）：语义检索经能力目录诚实降级（FR-013），
# 需要时走 services/embed sidecar 或独立镜像层，不进 API 基础镜像。
# Extras (056 T023): storage=S3/OBS; agent=openjiuwen ReAct runtime; redis=shared rate limiting;
# perception=onnxruntime (YOLOX fast path); retrieval=lexical search + legacy ONNX vision.
# embeddinggemma/torch are EXCLUDED on purpose (GB-scale); semantic retrieval degrades honestly
# via the capability catalog (FR-013); use an embed sidecar / separate image layer when needed.
RUN pip install --no-cache-dir --index-url "${PIP_INDEX_URL}" uv==0.13.1 \
    && uv export --frozen --no-dev --no-emit-project \
        --extra storage --extra agent --extra redis --extra perception --extra retrieval \
        --output-file /tmp/requirements.lock.txt \
    && pip install --no-cache-dir --index-url "${PIP_INDEX_URL}" \
        --require-hashes -r /tmp/requirements.lock.txt \
    && pip install --no-cache-dir --no-deps . \
    && rm -f /tmp/requirements.lock.txt

COPY web ./web
COPY scripts ./scripts
# 056 T048 实跑修复（2026-11-25）：运行时要读 specs/*/contracts 的 JSON Schema
# （041 trace-event / 043 tool-invocation / evaluation 等，REPO_ROOT=/app）。
# 此前镜像只 COPY src/web/scripts → 容器内 chat/trace 路径 FileNotFoundError 500。
# specs 全是已提交的非密文档（≈34MB），整体入镜像保证契约引用不再漏。
# T048 live-run fix: runtime reads specs/*/contracts JSON schemas (REPO_ROOT=/app);
# the image previously omitted specs/ -> FileNotFoundError 500 on chat/trace paths.
# specs/ is committed non-secret documentation (~34MB); ship it whole.
COPY specs ./specs
# 056 实跑修复（2026-11-25）：/api/agent/deployment 运行时要读 deploy/profiles/*.yml；
# 镜像此前未 COPY deploy → profiles.active 回退加载也缺文件 → 未捕获 ProfileError 500。
# Runtime reads deploy/profiles/*.yml (/api/agent/deployment); ship them (small, non-secret).
COPY deploy/profiles ./deploy/profiles

RUN useradd --create-home --uid 10001 panoptes \
    && mkdir -p /data \
    && chown -R panoptes:panoptes /app /data
USER panoptes

EXPOSE 8080
# compose 会用 command 覆盖成 migrate / worker；默认起 API。
# compose overrides command for migrate / worker; default runs the API.
CMD ["python", "-m", "panoptes.platform", "serve", "--host", "0.0.0.0", "--port", "8080"]
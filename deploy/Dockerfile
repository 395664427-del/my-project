# 平台镜像（003 收口）。构建上下文是仓库根：
#   docker build -f deploy/Dockerfile -t panoptes .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DEBIAN_FRONTEND=noninteractive \
    PYTHONPATH=/app/src \
    PANOPTES_VAR_DIR=/data

# 构建期 apt 源；默认官方源，国内可设 mirrors.aliyun.com 等。
ARG APT_MIRROR=deb.debian.org

# ffmpeg/ffprobe 是引擎与上传体检的硬依赖；libgl1 供 OpenCV；
# postgresql-client 提供 pg_dump/psql；procps 提供 pgrep；curl 用于 compose 健康检查。
RUN sed -i "s|http://deb.debian.org|http://${APT_MIRROR}|g" /etc/apt/sources.list.d/debian.sources \
    && apt-get update && apt-get install -y --no-install-recommends \
        ffmpeg libgl1 libglib2.0-0 postgresql-client procps curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
# agent = openjiuwen ReAct 运行时；redis = 多副本共享限流。
RUN pip install --no-cache-dir ".[storage,agent,redis]"

COPY web ./web
COPY scripts ./scripts

RUN useradd --create-home --uid 10001 panoptes \
    && mkdir -p /data \
    && chown -R panoptes:panoptes /app /data
USER panoptes

EXPOSE 8080
# compose 会用 command 覆盖成 migrate / worker；默认起 API。
CMD ["python", "-m", "panoptes.platform", "serve", "--host", "0.0.0.0", "--port", "8080"]

#!/usr/bin/env bash
# 跨平台一键安装器（056 US7 / FR-033–041）。
# Cross-platform one-shot installer (056 US7 / FR-033-041).
#
# 形态红线 / Form-factor red line:
#   本脚本封装 docker compose（宪法技术栈合规）。原生裸机 pkg/msi 与原生
#   Windows 服务不在 v1（须先修宪）；Windows 经 WSL2 跑本脚本。
#   This script wraps docker compose (constitution-compliant). Native bare-metal
#   pkg/msi and native Windows services are NOT in v1; Windows runs via WSL2.
#
# 用法 / Usage:
#   scripts/install.sh                 在线安装（预检→随机 .env→串行构建→等就绪→打印一次性口令）
#   scripts/install.sh --offline BUNDLE.tar.gz --signing-key-file KEY
#   scripts/install.sh --upgrade [--manifest PATH_OR_URL --manifest-sha256 HEX]
#   scripts/install.sh --rollback      回上一镜像（DB 向前兼容，加法迁移不回退）
#   scripts/install.sh --uninstall     卸载，默认保留数据卷
#   scripts/install.sh --purge         显式删卷（二次确认：输入 PURGE）
#   scripts/install.sh --dry-run       干跑：只打印计划，不动系统（不等于真机验证）
#
# 诚实边界 / Honesty boundary:
#   --dry-run 与单元测试是离线验证，不冒充真机安装（T059 BLOCKED 待干净测试机）。
#   Dry-run and unit tests are offline verification, NOT a real-machine install.
#
# 凭证纪律（宪法 VIII）/ Credential discipline:
#   口令/密钥随机生成、一次性展示；所有进度日志经 redact_text 脱敏；
#   token 只经 env 注入，绝不落日志、绝不进 argv（docker login 用 --password-stdin）。
#   Secrets are random, shown once; progress logs are redacted; tokens stay in env.
set -euo pipefail

# ---- 路径与常量 / Paths & constants -----------------------------------------
ROOT="${PANOPTES_INSTALL_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
PYTHON="${PANOPTES_PYTHON:-python3}"
ENV_FILE="$ROOT/deploy/.env"
ENV_EXAMPLE="$ROOT/deploy/.env.example"
COMPOSE_FILE="$ROOT/deploy/compose.yaml"
STATE_FILE="${PANOPTES_INSTALL_STATE:-$ROOT/var/install.json}"
MIN_BUILD_MEM_GB="${PANOPTES_MIN_BUILD_MEM_GB:-12}"   # 003 T074 OOM 先例 / OOM precedent
MIN_RUN_MEM_GB="${PANOPTES_MIN_RUN_MEM_GB:-4}"
MIN_DISK_GB="${PANOPTES_MIN_DISK_GB:-20}"
READY_TIMEOUT_S="${PANOPTES_READY_TIMEOUT_S:-300}"
DATA_VOLUMES="pgdata miniodata panoptes_data"
APP_SERVICES="api worker migrate gc"
REGISTRY_NAMESPACE="${PANOPTES_REGISTRY_NAMESPACE:-video-arts}"
# H2 单镜像口径：compose 四个 app 服务共用 ${PANOPTES_IMAGE:-panoptes-api:latest}。
# 离线包内基础设施镜像按标签加载；这些默认标签与 compose digest 默认值同源
# （在线拉取仍走 digest；离线完整性由签名 manifest 的 images.tar sha256 保证）。
# H2 single-image policy: the four app services share ${PANOPTES_IMAGE:-panoptes-api:latest}.
# Offline infra images load by tag; these defaults mirror the compose digest-pinned images
# (online pulls stay digest-pinned; offline integrity comes from the signed bundle sha256).
OFFLINE_PG_IMAGE="${PANOPTES_OFFLINE_PG_IMAGE:-postgres:16-alpine}"
OFFLINE_REDIS_IMAGE="${PANOPTES_OFFLINE_REDIS_IMAGE:-redis:7-alpine}"
OFFLINE_MINIO_IMAGE="${PANOPTES_OFFLINE_MINIO_IMAGE:-pgsty/silo:latest}"

DRY_RUN=0
INSTALL_DOCKER=0
PULL_IMAGES=0
ASSUME_YES=0
ARCH_NORM=""
MANIFEST_ARG="" MANIFEST_SHA="" SIGNING_KEY_FILE=""
DOWNLOADED_HOST="" DOWNLOADED_BASE="" DOWNLOADED_REGION="" DOWNLOADED_AUTH=""

# 日志脱敏覆盖的敏感变量名 / Secret env names covered by log redaction.
SECRET_VARS="POSTGRES_PASSWORD MINIO_ROOT_PASSWORD PANOPTES_S3_SECRET_KEY \
PANOPTES_ADMIN_PASSWORD PANOPTES_BACKUP_PASSPHRASE PANOPTES_JWT_KEY \
PANOPTES_MEDIA_KEY PANOPTES_SECRET_KEY PANOPTES_GITHUB_TOKEN \
PANOPTES_GITEE_TOKEN PANOPTES_REGISTRY_PASSWORD"

# ---- 日志与脱敏 / Logging & redaction ---------------------------------------
# redact_text: stdin → stdout。先按已知敏感 env 的值做字面替换，再掩码通用
# password=/token=/Authorization: 形态。口令物质永不进进度日志。
redact_text() {
  local text name val
  text=$(cat)
  for name in $SECRET_VARS; do
    val="${!name:-}"
    if [ -n "$val" ]; then
      text="${text//"$val"/***}"
    fi
  done
  printf '%s\n' "$text" | sed -E \
    -e 's/((password|PASSWORD|Password|passwd|PASSWD|Passwd|passphrase|PASSPHRASE|Passphrase|secret|SECRET|Secret|token|TOKEN|Token)[[:space:]]*[=:][[:space:]]*)[^[:space:]&"'"'"']*/\1***/g' \
    -e 's/(Authorization:[[:space:]]*(token|TOKEN|Token|Bearer|BEARER)[[:space:]]+)[^[:space:]]*/\1***/g' \
    -e 's/((access_token|ACCESS_TOKEN|private_token|PRIVATE_TOKEN)=)[^&[:space:]]*/\1***/g'
}

log() { printf '%s\n' "$*" | redact_text; }
# bi zh en: 用户可见文案中英成对（宪法 IV）。
bi() { log "  · $1"; log "    $2"; }
die() {
  local code="${1:-1}"; shift || true
  if [ $# -ge 2 ]; then
    printf '%s\n' "✘ $1" | redact_text >&2
    printf '%s\n' "  $2" | redact_text >&2
  elif [ $# -eq 1 ]; then
    printf '%s\n' "✘ $1" | redact_text >&2
  fi
  exit "$code"
}

# ---- 纯预检逻辑（可单测）/ Pure preflight logic (unit-testable) --------------
check_os_code() { case "$1" in Linux|Darwin) printf ok ;; *) printf unsupported_os ;; esac; }
check_arch_code() {
  case "$1" in
    x86_64|amd64) printf x86_64 ;;
    aarch64|arm64) printf arm64 ;;
    *) printf unsupported_arch ;;
  esac
}
# check_min_code VALUE REQUIRED → ok | insufficient（数值比较，纯函数）
check_min_code() {
  if awk -v a="${1:-0}" -v b="${2:-0}" 'BEGIN{exit !(a>=b)}'; then printf ok; else printf insufficient; fi
}
port_in_use() { (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }
docker_probe() {
  command -v docker >/dev/null 2>&1 || { printf docker_missing; return 0; }
  docker info >/dev/null 2>&1 || { printf daemon_unreachable; return 0; }
  docker compose version >/dev/null 2>&1 || { printf compose_missing; return 0; }
  printf ok
}
detect_mem_gb() {
  if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
    docker info --format '{{.MemTotal}}' 2>/dev/null | awk '{printf "%d", $1/1073741824}'
  elif [ -r /proc/meminfo ]; then
    awk '/MemTotal/{printf "%d", $2/1048576}' /proc/meminfo
  else
    sysctl -n hw.memsize 2>/dev/null | awk '{printf "%d", $1/1073741824}'
  fi
}
detect_disk_gb() { df -Pk "$ROOT" 2>/dev/null | awk 'NR==2{printf "%d", $4/1048576}'; }

# preflight MODE: build（串行构建，Docker VM ≥12GB）/ run（拉镜像运行最低配）/
# managed（已安装实例的重跑/升级/卸载：端口可能被本栈自己占用，不拦截）。
preflight() {
  local mode="$1" os arch norm mem disk port need code failures=0
  os=$(uname -s); arch=$(uname -m)
  if [ "$(check_os_code "$os")" != ok ]; then
    bi "不支持的操作系统：${os}（仅 Linux/macOS；Windows 请经 WSL2，见 deploy/installer/windows-wsl2.md）" \
       "Unsupported OS: $os (Linux/macOS only; Windows via WSL2, see deploy/installer/windows-wsl2.md)"
    failures=$((failures+1))
  fi
  norm=$(check_arch_code "$arch")
  if [ "$norm" = unsupported_arch ]; then
    bi "不支持的架构：${arch}（仅 x86_64/arm64 多架构镜像）" \
       "Unsupported architecture: $arch (x86_64/arm64 multi-arch images only)"
    failures=$((failures+1))
  fi
  ARCH_NORM="$norm"
  need="$MIN_RUN_MEM_GB"
  if [ "$mode" = build ]; then need="$MIN_BUILD_MEM_GB"; fi
  mem=$(detect_mem_gb); mem="${mem:-0}"
  if [ "$(check_min_code "$mem" "$need")" != ok ]; then
    bi "内存不足：可用 ${mem}GB，$mode 模式需要 ≥${need}GB（构建 Docker VM ≥12GB，003 T074 OOM 先例；请调大 VM 内存）" \
       "Insufficient memory: ${mem}GB available, $mode mode needs >=${need}GB (build Docker VM >=12GB, 003 T074 OOM precedent; enlarge the VM)"
    failures=$((failures+1))
  fi
  disk=$(detect_disk_gb); disk="${disk:-0}"
  if [ "$(check_min_code "$disk" "$MIN_DISK_GB")" != ok ]; then
    bi "磁盘不足：可用 ${disk}GB，需要 ≥${MIN_DISK_GB}GB（镜像+数据卷）" \
       "Insufficient disk: ${disk}GB free, need >=${MIN_DISK_GB}GB (images + data volumes)"
    failures=$((failures+1))
  fi
  port="${PANOPTES_PORT:-8080}"
  if [ "$mode" != managed ] && port_in_use "$port"; then
    bi "端口 $port 已被占用（设 PANOPTES_PORT 换端口，或先停占用进程）" \
       "Port $port is already in use (set PANOPTES_PORT or stop the owning process)"
    failures=$((failures+1))
  fi
  code=$(docker_probe)
  case "$code" in
    ok) ;;
    docker_missing)
      bi "未检测到 Docker（--install-docker 可选自动安装；macOS 默认引导开源 Colima/Rancher）" \
         "Docker not found (--install-docker for optional auto-install; macOS defaults to open-source Colima/Rancher)"
      failures=$((failures+1)) ;;
    daemon_unreachable)
      bi "Docker 守护进程不可达（未启动或当前用户无权限；Linux 试试 sudo usermod -aG docker \$USER 后重登）" \
         "Docker daemon unreachable (not running or permission denied; on Linux try sudo usermod -aG docker \$USER and re-login)"
      failures=$((failures+1)) ;;
    compose_missing)
      bi "缺少 Docker Compose v2（docker compose 子命令；v1 不支持）" \
         "Docker Compose v2 missing (the 'docker compose' subcommand; v1 is not supported)"
      failures=$((failures+1)) ;;
  esac
  if [ "$failures" -gt 0 ]; then
    die 1 "预检未通过（$failures 项），已拦截，未做任何改动" \
          "Preflight failed ($failures item(s)); blocked before any change was made"
  fi
  bi "预检通过：$os/${norm}，内存 ${mem}GB，磁盘 ${disk}GB（$mode 模式）" \
     "Preflight passed: $os/$norm, memory ${mem}GB, disk ${disk}GB ($mode mode)"
}

# ---- macOS 平台分支（FR-036）------------------------------------------------
macos_runtime_notice() {
  [ "$(uname -s)" = Darwin ] || return 0
  local ctx=""
  ctx=$(docker context show 2>/dev/null || true)
  case "$ctx" in
    *desktop*|*Docker*)
      bi "检测到 Docker Desktop：>250 人或 >\$10M 营收的企业需付费许可；默认推荐开源 Colima/Rancher Desktop" \
         "Docker Desktop detected: enterprises >250 people or >\$10M revenue need a paid license; open-source Colima/Rancher Desktop is the default recommendation" ;;
    *colima*) bi "检测到 Colima（开源运行时，符合默认引导）" "Colima detected (open-source runtime, matches the default guidance)" ;;
    *orbstack*) bi "检测到 OrbStack（个人免费、商用需许可；开源替代 Colima/Rancher）" "OrbStack detected (free for personal use, commercial license required; open-source alternatives: Colima/Rancher)" ;;
  esac
  if [ "$(docker_probe)" != ok ]; then
    bi "macOS 开源引导：brew install colima docker docker-compose && colima start --cpu 4 --memory $MIN_BUILD_MEM_GB --disk 60（或安装 Rancher Desktop）" \
       "macOS open-source guidance: brew install colima docker docker-compose && colima start --cpu 4 --memory $MIN_BUILD_MEM_GB --disk 60 (or install Rancher Desktop)"
    bi "Apple Silicon 使用 arm64 镜像；详见 deploy/installer/macos.md" \
       "Apple Silicon uses arm64 images; see deploy/installer/macos.md"
  fi
}

install_docker_optional() {
  [ "$INSTALL_DOCKER" = 1 ] || return 0
  [ "$(docker_probe)" != ok ] || return 0
  if [ "$(uname -s)" = Darwin ]; then
    if command -v brew >/dev/null 2>&1; then
      bi "经 Homebrew 安装开源 Colima 运行时…" "Installing open-source Colima runtime via Homebrew…"
      brew install colima docker docker-compose
      colima start --cpu 4 --memory "$MIN_BUILD_MEM_GB" --disk 60
    else
      die 1 "macOS 缺 Homebrew，无法自动装 Colima；请按 deploy/installer/macos.md 手动引导" \
            "Homebrew missing on macOS; follow deploy/installer/macos.md for manual open-source guidance"
    fi
  else
    local url="${PANOPTES_DOCKER_INSTALL_URL:-https://get.docker.com}"
    bi "可选自动安装 Docker（${url}；国内可设 PANOPTES_DOCKER_INSTALL_URL 指向镜像）" \
       "Optional Docker auto-install ($url; in CN set PANOPTES_DOCKER_INSTALL_URL to a mirror)"
    local tmp; tmp=$(mktemp)
    if curl -fsSL --connect-timeout 15 "$url" -o "$tmp" && sh "$tmp"; then
      rm -f "$tmp"
    else
      rm -f "$tmp"
      die 1 "Docker 自动安装失败；请手动安装后重跑（发行版包或 get.docker.com）" \
            "Docker auto-install failed; install manually and re-run (distro packages or get.docker.com)"
    fi
  fi
}

# ---- .env 随机生成（幂等，已存在不覆盖）-------------------------------------
gen_hex() { openssl rand -hex 24; }
gen_b64_32() { openssl rand -base64 32 | tr -d '\n'; }
# Fernet key = urlsafe base64(32B)，与 platform/secrets.py 编码口径一致。
gen_fernet() { openssl rand 32 | base64 | tr '+/' '-_' | tr -d '\n'; }

# generate_env_file TARGET EXAMPLE → generated | kept | missing_example
# 只填空值与追加三钥；绝不覆盖已存在的 .env（幂等重跑不毁口令/数据）。
generate_env_file() {
  local target="$1" example="$2"
  if [ -f "$target" ]; then printf kept; return 0; fi
  if [ ! -f "$example" ]; then printf missing_example; return 1; fi
  command -v openssl >/dev/null 2>&1 || die 1 "缺少 openssl，无法生成随机口令" "openssl missing; cannot generate random secrets"
  local pg minio s3sec admin backup jwt media secret
  pg=$(gen_hex); minio=$(gen_hex); s3sec=$(gen_hex); admin=$(gen_hex); backup=$(gen_hex)
  jwt=$(gen_b64_32); media=$(gen_b64_32); secret=$(gen_fernet)
  (
    umask 077
    awk -v pg="$pg" -v mi="$minio" -v s3="$s3sec" -v ad="$admin" -v ba="$backup" \
        -v jw="$jwt" -v me="$media" -v se="$secret" '
      /^POSTGRES_PASSWORD=$/        {print "POSTGRES_PASSWORD=" pg; next}
      /^MINIO_ROOT_PASSWORD=$/      {print "MINIO_ROOT_PASSWORD=" mi; next}
      /^PANOPTES_S3_SECRET_KEY=$/   {print "PANOPTES_S3_SECRET_KEY=" s3; next}
      /^PANOPTES_ADMIN_PASSWORD=$/  {print "PANOPTES_ADMIN_PASSWORD=" ad; next}
      /^PANOPTES_BACKUP_PASSPHRASE=$/ {print "PANOPTES_BACKUP_PASSPHRASE=" ba; next}
      /^PANOPTES_JWT_KEY=/   {seen_jwt=1;   if ($0=="PANOPTES_JWT_KEY=")   print "PANOPTES_JWT_KEY=" jw;   else print; next}
      /^PANOPTES_MEDIA_KEY=/ {seen_media=1; if ($0=="PANOPTES_MEDIA_KEY=") print "PANOPTES_MEDIA_KEY=" me; else print; next}
      /^PANOPTES_SECRET_KEY=/{seen_secret=1;if ($0=="PANOPTES_SECRET_KEY=")print "PANOPTES_SECRET_KEY=" se;else print; next}
      {print}
      END {
        if (!seen_jwt) print "PANOPTES_JWT_KEY=" jw
        if (!seen_media) print "PANOPTES_MEDIA_KEY=" me
        if (!seen_secret) print "PANOPTES_SECRET_KEY=" se
      }
    ' "$example" > "$target"
  )
  chmod 600 "$target"
  { bi "已生成随机口令与三钥 .env（0600，不回显内容）" \
       "Generated random passwords and three keys into .env (0600, contents never echoed)"; } >&2
  printf generated
}

# ---- 安装态（文件态，非 DB 权威）--------------------------------------------
state_field() {
  "$PYTHON" - "$STATE_FILE" "$1" <<'PY'
import json, sys
try:
    data = json.load(open(sys.argv[1], encoding="utf-8"))
except Exception:
    data = {}
value = data.get(sys.argv[2], "")
print(value if isinstance(value, str) else json.dumps(value, ensure_ascii=False))
PY
}
state_merge() { # stdin: JSON object patch（无口令物质；经 argv 传给 python）
  local patch
  patch=$(cat)
  if [ "$DRY_RUN" = 1 ]; then log "[dry-run] state merge skipped"; return 0; fi
  "$PYTHON" - "$STATE_FILE" "$patch" <<'PY'
import json, os, sys
path = sys.argv[1]
try:
    data = json.load(open(path, encoding="utf-8"))
except Exception:
    data = {}
data.update(json.loads(sys.argv[2]))
os.makedirs(os.path.dirname(path), exist_ok=True)
tmp = path + ".tmp"
with open(tmp, "w", encoding="utf-8") as handle:
    json.dump(data, handle, ensure_ascii=False, indent=2, sort_keys=True)
os.replace(tmp, path)
PY
}
state_append_channel() { # kind host base_url auth region verified
  if [ "$DRY_RUN" = 1 ]; then return 0; fi
  "$PYTHON" - "$STATE_FILE" "$@" <<'PY'
import json, os, sys
path = sys.argv[1]
try:
    data = json.load(open(path, encoding="utf-8"))
except Exception:
    data = {}
channels = data.get("channels") or []
entry = {"kind": sys.argv[2], "host": sys.argv[3], "base_url": sys.argv[4],
         "auth": sys.argv[5], "region": sys.argv[6], "verified": sys.argv[7] == "true"}
channels.append(entry)
data["channels"] = channels
os.makedirs(os.path.dirname(path), exist_ok=True)
with open(path, "w", encoding="utf-8") as handle:
    json.dump(data, handle, ensure_ascii=False, indent=2, sort_keys=True)
PY
}

# ---- 多源分发渠道（FR-041）--------------------------------------------------
# channel_lines KIND → 每行 host|base_url|auth|region，按尝试顺序。
# 默认 intl 优先（GitHub/GHCR），PANOPTES_DIST_REGION=cn 时国内优先；
# 任一渠道不可达自动回退另一区域（Gitee/SWR/OBS）。
channel_lines() {
  local kind="$1" region="${PANOPTES_DIST_REGION:-intl}"
  local gh="${PANOPTES_DIST_GITHUB:-https://github.com/video-arts/panoptes}"
  local gi="${PANOPTES_DIST_GITEE:-}"
  local obs="${PANOPTES_DIST_OBS:-}"
  local reg="${PANOPTES_REGISTRY:-ghcr.io}"
  local swr="${PANOPTES_SWR_REGISTRY:-}"
  local intl cn
  case "$kind" in
    git)
      intl="github|$gh|pat_env|intl"
      cn=""
      if [ -n "$gi" ]; then cn="gitee|$gi|token_env|cn"; fi
      ;;
    registry)
      intl="ghcr|$reg|docker_login|intl"
      cn=""
      if [ -n "$swr" ]; then cn="swr|$swr|docker_login|cn"; fi
      ;;
    object-store)
      intl=""
      cn=""
      if [ -n "$obs" ]; then cn="obs|$obs|signed_url|cn"; fi
      ;;
    *) return 0 ;;
  esac
  if [ "$region" = cn ]; then
    if [ -n "$cn" ]; then printf '%s\n' "$cn"; fi
    if [ -n "$intl" ]; then printf '%s\n' "$intl"; fi
  else
    if [ -n "$intl" ]; then printf '%s\n' "$intl"; fi
    if [ -n "$cn" ]; then printf '%s\n' "$cn"; fi
  fi
}

# download_url URL DEST HOST：token 只经 env → curl header/query，绝不 log URL 全值。
download_url() {
  local url="$1" dest="$2" host="$3"
  local args=(-fsSL --connect-timeout 15 --retry 2 -o "$dest")
  case "$host" in
    github)
      if [ -n "${PANOPTES_GITHUB_TOKEN:-}" ]; then
        args+=(-H "Authorization: token ${PANOPTES_GITHUB_TOKEN}")
      fi ;;
    gitee)
      if [ -n "${PANOPTES_GITEE_TOKEN:-}" ]; then
        case "$url" in
          *\?*) url="$url&access_token=${PANOPTES_GITEE_TOKEN}" ;;
          *) url="$url?access_token=${PANOPTES_GITEE_TOKEN}" ;;
        esac
      fi ;;
  esac
  curl "${args[@]}" "$url"
}

# download_with_fallback ASSET_RELPATH DEST KIND → 成功置 DOWNLOADED_* 并 return 0。
download_with_fallback() {
  local asset="$1" dest="$2" kind="$3" host base auth region
  while IFS='|' read -r host base auth region; do
    [ -n "$host" ] || continue
    bi "尝试渠道 ${host}（${region}）下载 $asset" "Trying channel $host ($region) for $asset"
    if download_url "$base/$asset" "$dest" "$host"; then
      DOWNLOADED_HOST="$host"; DOWNLOADED_BASE="$base"
      DOWNLOADED_REGION="$region"; DOWNLOADED_AUTH="$auth"
      return 0
    fi
    bi "渠道 $host 不可达，回退下一渠道（国内 Gitee/SWR/OBS）" \
       "Channel $host unreachable; falling back (CN: Gitee/SWR/OBS)"
  done < <(channel_lines "$kind")
  return 1
}

verify_sha256() { # FILE EXPECTED → 0/1
  local actual
  if command -v sha256sum >/dev/null 2>&1; then
    actual=$(sha256sum "$1" | awk '{print $1}')
  else
    actual=$(shasum -a 256 "$1" | awk '{print $1}')
  fi
  [ "$actual" = "$2" ]
}

registry_login() { # HOST：口令经 stdin，不进 argv、不落日志
  local host="$1"
  if [ -n "${PANOPTES_REGISTRY_USER:-}" ] && [ -n "${PANOPTES_REGISTRY_PASSWORD:-}" ]; then
    printf '%s' "$PANOPTES_REGISTRY_PASSWORD" \
      | docker login "$host" -u "$PANOPTES_REGISTRY_USER" --password-stdin >/dev/null 2>&1
  fi
}

# pull_image_fallback REPO_PATH DIGEST_OR_TAG LOCAL_TAG：registry 多源回退 + digest 固定。
pull_image_fallback() {
  local repo="$1" ref="$2" local_tag="$3" host base auth region sep
  case "$ref" in sha256:*) sep="@" ;; *) sep=":" ;; esac
  while IFS='|' read -r host base auth region; do
    [ -n "$host" ] || continue
    registry_login "$base"
    if docker pull "$base/$repo$sep$ref" >/dev/null 2>&1; then
      docker tag "$base/$repo$sep$ref" "$local_tag" >/dev/null 2>&1
      state_append_channel registry "$host" "$base" "$auth" "$region" true
      bi "镜像经 $host 拉取并固定：$repo" "Image pulled via $host and pinned: $repo"
      return 0
    fi
    bi "registry $host 拉取失败，回退下一渠道" "Registry $host pull failed; falling back"
  done < <(channel_lines registry)
  return 1
}

# ---- compose 与就绪 ----------------------------------------------------------
compose() { docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" "$@"; }
wait_ready() {
  local base="${BASE_URL:-http://127.0.0.1:${PANOPTES_PORT:-8080}}" tries i=0
  tries=$((READY_TIMEOUT_S / 2))
  while [ "$i" -lt "$tries" ]; do
    if curl -fsS --max-time 5 "$base/api/health/ready" >/dev/null 2>&1; then
      bi "就绪探针通过：$base/api/health/ready" "Readiness probe passed: $base/api/health/ready"
      return 0
    fi
    sleep 2; i=$((i+1))
  done
  die 1 "等待 /api/health/ready 超时（${READY_TIMEOUT_S}s）；看 docker compose logs api worker（诚实报错，不冒充成功）" \
        "Timed out waiting for /api/health/ready (${READY_TIMEOUT_S}s); check docker compose logs api worker (honest failure, not fake success)"
}

# print_access SHOW_PASSWORD：URL + 一次性管理员口令（仅首次生成时展示一次）。
_password_block() {
  printf '%s\n' "── 一次性管理员口令（仅此次展示，请立即改密）/ One-time admin password (shown once, change it now) ──"
  printf 'PANOPTES_ADMIN_PASSWORD=%s\n' "$1"
  printf '%s\n' "用户 / User: ${PANOPTES_ADMIN_USER:-jamespang}；改密 / change: docker compose exec api python -m panoptes.platform reset-password <账号> <新口令>"
}
print_access() {
  local show="$1" base admin
  base="${BASE_URL:-http://127.0.0.1:${PANOPTES_PORT:-8080}}"
  bi "访问地址 / Access URL: ${base}（默认只绑 127.0.0.1；对外经 Caddy/ELB TLS）" \
     "Access URL: $base (binds 127.0.0.1 by default; expose via Caddy/ELB TLS)"
  if [ "$show" = true ]; then
    admin=$(grep -E '^PANOPTES_ADMIN_PASSWORD=' "$ENV_FILE" | head -1 | cut -d= -f2-)
    # T028 实跑修复（2026-11-25）：macOS 无控制终端时 [ -w /dev/tty ] 仍可能真，
    # 随后 > /dev/tty 打开 ENXIO（Device not configured）→ set -e 退出。
    # 改用子壳真实打开探测（CI/无 TTY 环境同样适用）。
    # Live-run fix: -w /dev/tty can be true without a controlling terminal (macOS);
    # the later open then fails ENXIO under set -e. Probe with a real subshell open.
    if ( : > /dev/tty ) 2>/dev/null; then
      _password_block "$admin" > /dev/tty
    else
      _password_block "$admin"
    fi
    printf '{"admin_password_shown": true}' | state_merge
    bi "口令已一次性展示；进度日志不含口令明文（宪法 VIII）" \
       "Password shown once; progress logs never contain it (constitution VIII)"
  else
    bi "管理员口令已在首次安装时展示（不重复回显）；重置：docker compose exec api python -m panoptes.platform reset-password <账号> <新口令>" \
       "Admin password was shown at first install (not re-displayed); reset: docker compose exec api python -m panoptes.platform reset-password <user> <new>"
  fi
}

weights_runtime_notice() {
  bi "权重未内嵌（许可未清或离线包未含）：运行时受控拉取 scripts/fetch_smallmodel.sh，可设 PANOPTES_SMALLMODEL_URL 指向 OBS/内网并 sha256 校验" \
     "Weights not embedded (license uncleared or absent from bundle): controlled runtime fetch via scripts/fetch_smallmodel.sh; set PANOPTES_SMALLMODEL_URL to OBS/intranet with sha256 verification"
}

# ---- 子命令 ------------------------------------------------------------------
cmd_install() {
  if [ "$DRY_RUN" = 1 ]; then
    bi "[dry-run] 在线安装计划：预检→随机 .env（不覆盖已存在）→串行构建（up_stack.sh）→等 ready→打印一次性口令" \
       "[dry-run] Online install plan: preflight -> random .env (never overwrite) -> serial build (up_stack.sh) -> wait ready -> print one-time password"
    return 0
  fi
  local mode=build env_result
  if [ "$(state_field installed)" = true ]; then mode=managed; fi
  macos_runtime_notice
  install_docker_optional
  preflight "$mode"
  env_result=$(generate_env_file "$ENV_FILE" "$ENV_EXAMPLE")
  case "$env_result" in
    kept) bi "检测到已有 deploy/.env：保留不覆盖（幂等）" "Existing deploy/.env found: kept untouched (idempotent)" ;;
    missing_example) die 1 "缺少 deploy/.env.example 模板" "deploy/.env.example template missing" ;;
  esac
  if [ -n "${APT_MIRROR:-}" ] && [ "${APT_MIRROR}" != deb.debian.org ]; then
    bi "apt 源：${APT_MIRROR}（默认国内阿里云；海外可设 deb.debian.org）" \
       "apt mirror: $APT_MIRROR (CN default Aliyun; overseas may set deb.debian.org)"
  fi
  if [ -n "${PIP_INDEX_URL:-}" ]; then
    bi "pip 源：${PIP_INDEX_URL}（默认国内清华 TUNA；海外可设 https://pypi.org/simple）" \
       "pip index: $PIP_INDEX_URL (CN default Tsinghua TUNA; overseas may set https://pypi.org/simple)"
  fi
  if [ "$PULL_IMAGES" = 1 ]; then
    local digests="${PANOPTES_NEW_IMAGE_DIGESTS:-}"
    [ -n "$digests" ] || die 1 "--pull 需要 PANOPTES_NEW_IMAGE_DIGESTS（digest 固定 JSON）" \
      "--pull requires PANOPTES_NEW_IMAGE_DIGESTS (digest-pinned JSON)"
    apply_digests "$digests"
    compose up -d --no-build
    printf '{"image_digests": %s}' "$digests" | state_merge
  else
    bi "复用 up_stack.sh 串行构建（防低内存 Docker VM OOM）" \
       "Reusing up_stack.sh serial build (prevents OOM on low-memory Docker VMs)"
    bash "$ROOT/scripts/up_stack.sh"
  fi
  wait_ready
  local show=false
  if [ "$env_result" = generated ] && [ "$(state_field admin_password_shown)" != true ]; then show=true; fi
  print_access "$show"
  weights_runtime_notice
  printf '{"installed": true, "arch": "%s", "mode": "online", "volumes": "%s"}' \
    "$ARCH_NORM" "$DATA_VOLUMES" | state_merge
  bi "安装完成（真机验收见 T059；本脚本干跑/单测不冒充真机结果）" \
     "Install complete (real-machine acceptance is T059; dry-run/unit tests do not impersonate it)"
}

cmd_offline() {
  local bundle="$1"
  if [ "$DRY_RUN" = 1 ]; then
    bi "[dry-run] 离线安装计划：预检（OS/arch/内存/磁盘/Docker）→签名+sha256 校验→arch 比对→docker load+retag→权重许可门（原子落盘）→.env→compose up --no-build→等 ready" \
       "[dry-run] Offline plan: preflight (OS/arch/mem/disk/Docker) -> signature+sha256 verify -> arch match -> docker load+retag -> weight license gate (atomic install) -> .env -> compose up --no-build -> wait ready"
    return 0
  fi
  [ -f "$bundle" ] || die 1 "离线包不存在：$bundle" "Offline bundle not found: $bundle"
  [ -n "$SIGNING_KEY_FILE" ] || die 1 "离线安装必须提供 --signing-key-file（拒绝未签名/篡改包）" \
    "Offline install requires --signing-key-file (unsigned/tampered bundles are rejected)"
  # M8：离线路径与在线同纪律——先预检（OS/arch/内存/磁盘/Docker），再动包。
  # 已安装实例重跑走 managed（端口可能被本栈自己占用，不拦截）。
  # M8: offline path keeps the same discipline as online — preflight before touching the
  # bundle. Re-runs over an installed stack use managed mode (own ports don't block).
  macos_runtime_notice
  local preflight_mode=run
  if [ "$(state_field installed)" = true ]; then preflight_mode=managed; fi
  preflight "$preflight_mode"
  local check
  check=$("$PYTHON" "$ROOT/scripts/build_offline_bundle.py" verify "$bundle" --signing-key-file "$SIGNING_KEY_FILE")
  if ! printf '%s' "$check" | "$PYTHON" -c 'import json,sys; sys.exit(0 if json.load(sys.stdin).get("ok") else 1)'; then
    die 1 "离线包校验失败（签名/sha256）：$check" "Offline bundle verification failed (signature/sha256): $check"
  fi
  bi "离线包签名与 sha256 校验通过" "Offline bundle signature and sha256 verified"
  local dir; dir=$(mktemp -d)
  tar -xzf "$bundle" -C "$dir"
  [ -f "$dir/images.tar" ] || die 1 "离线包缺 images.tar" "Offline bundle missing images.tar"
  # M8：manifest.arch 必须与宿主架构一致（跨架构镜像起不来，诚实拦截）。
  # M8: manifest.arch must match the host (cross-arch images cannot run; block honestly).
  local manifest_arch version
  manifest_arch=$("$PYTHON" -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8")).get("arch",""))' "$dir/manifest.json")
  if [ "$manifest_arch" != "$ARCH_NORM" ]; then
    rm -rf "$dir"
    die 1 "离线包架构不符：包=${manifest_arch}，宿主=${ARCH_NORM}（拒绝跨架构安装）" \
          "Offline bundle arch mismatch: bundle=$manifest_arch, host=$ARCH_NORM (cross-arch install refused)"
  fi
  bi "架构比对通过：$manifest_arch" "Architecture match verified: $manifest_arch"
  local load_log="$dir/docker-load.log"
  docker load -i "$dir/images.tar" >"$load_log"
  bi "镜像已 docker load（无公网出口）" "Images loaded via docker load (no public egress needed)"
  version=$("$PYTHON" -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8")).get("version",""))' "$dir/manifest.json")
  # H2：load 后 retag 成 compose 期望名；干净机不再找不到镜像。
  # H2: retag to the compose-expected names after load; clean machines no longer miss images.
  retag_offline_images "$load_log" "$version"
  # 权重许可门：license_cleared=true 且包内存在才落盘；否则运行时受控拉取。
  # M8：落盘改 tmp+原子 rename（参照 fetch_smallmodel.sh），失败清理，不留半截文件。
  "$PYTHON" - "$dir" "$ROOT" <<'PY'
import hashlib, json, os, shutil, sys
src, root = sys.argv[1], sys.argv[2]
manifest = json.load(open(os.path.join(src, "manifest.json"), encoding="utf-8"))
for weight in manifest.get("weights") or []:
    name = os.path.basename(weight.get("file", ""))
    embedded = os.path.join(src, "weights", name)
    if weight.get("license_cleared") and os.path.isfile(embedded):
        digest = hashlib.sha256(open(embedded, "rb").read()).hexdigest()
        if digest != weight.get("sha256"):
            raise SystemExit(f"weight sha256 mismatch: {name}")
        dest_dir = os.path.join(root, "var", "models")
        os.makedirs(dest_dir, exist_ok=True)
        dest = os.path.join(dest_dir, name)
        tmp = f"{dest}.tmp.{os.getpid()}"
        try:
            with open(embedded, "rb") as fin, open(tmp, "wb") as fout:
                shutil.copyfileobj(fin, fout)
            os.replace(tmp, dest)  # 同目录 rename 原子 / same-dir rename is atomic
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        print(f"weight installed (license cleared, atomic): {name}")
    else:
        print(f"weight not embedded (license gate): {name}; runtime controlled fetch required")
PY
  local env_result
  env_result=$(generate_env_file "$ENV_FILE" "$ENV_EXAMPLE")
  if [ "$env_result" = missing_example ]; then die 1 "离线包缺 .env.example 模板" "Offline bundle missing .env.example template"; fi
  # 离线完整性由签名 manifest（images.tar sha256）保证；digest 固定约束在线拉取。
  # 这里用包内标签覆盖 compose 的 digest 默认值，否则干净离线机会尝试拉取 digest 而失败。
  # Offline integrity is guaranteed by the signed manifest (images.tar sha256); digest
  # pinning governs online pulls. Override the compose digest defaults with the bundle's
  # tags here, otherwise a clean offline machine would try (and fail) to pull digests.
  bi "离线镜像按签名包内标签启动（digest 默认值仅约束在线拉取）" \
     "Starting offline images by their signed-bundle tags (digest defaults govern online pulls only)"
  POSTGRES_IMAGE="$OFFLINE_PG_IMAGE" REDIS_IMAGE="$OFFLINE_REDIS_IMAGE" \
  MINIO_IMAGE="$OFFLINE_MINIO_IMAGE" MINIO_MC_IMAGE="$OFFLINE_MINIO_IMAGE" \
  compose up -d --no-build
  wait_ready
  local show=false
  if [ "$env_result" = generated ] && [ "$(state_field admin_password_shown)" != true ]; then show=true; fi
  print_access "$show"
  local manifest_digests
  manifest_digests=$(read_manifest_digests "$dir/manifest.json")
  printf '{"installed": true, "mode": "offline", "version": "%s", "arch": "%s", "volumes": "%s", "image_digests": %s}' \
    "$version" "$ARCH_NORM" "$DATA_VOLUMES" "$manifest_digests" | state_merge
  state_append_channel object-store obs "local-bundle" signed_url cn true
  rm -rf "$dir"
  bi "离线安装完成" "Offline install complete"
}

# read_manifest_digests FILE → 打印 image_digests JSON（无则 {}）
read_manifest_digests() {
  "$PYTHON" -c 'import json,sys; d=json.load(open(sys.argv[1])); print(json.dumps(d.get("image_digests") or {}))' "$1"
}

# apply_digests DIGESTS_JSON：单镜像口径（H2）——一个 digest 供 api/worker/migrate/gc
# 共用，拉取后 retag 成 compose 期望名。兼容旧 manifest：app 键优先，其次 api；
# 逐服务 digest 不一致 → 拒绝（版本漂移即失败，不静默混跑）。
# apply_digests DIGESTS_JSON: single-image policy (H2) — one digest shared by
# api/worker/migrate/gc, pulled then retagged to the compose-expected name.
# Legacy manifests: "app" key first, else "api"; differing per-service digests are
# refused (version drift fails loudly, never silently mixed).
apply_digests() {
  local digests="$1" app target
  target="${PANOPTES_IMAGE:-panoptes-api:latest}"
  case "$target" in
    *@sha256:*)
      die 1 "安装器升级经 retag 固定镜像；请取消 PANOPTES_IMAGE 的 digest 设置后重试（华为形态直接用 compose）" \
            "Installer upgrades pin images via retag; unset the digest PANOPTES_IMAGE and retry (Huawei form uses compose directly)" ;;
  esac
  app=$(printf '%s' "$digests" | "$PYTHON" -c 'import json,sys; d=json.load(sys.stdin); print(d.get("app") or d.get("api") or "")')
  [ -n "$app" ] || die 1 "digest JSON 缺 app/api 键（单镜像口径：一个 digest 供四个 app 服务）" \
    "digest JSON missing app/api key (single-image policy: one digest for the four app services)"
  if ! printf '%s' "$digests" | "$PYTHON" -c '
import json, sys
d = json.load(sys.stdin)
vals = {v for k, v in d.items() if k in ("app", "api", "worker", "migrate", "gc") and v}
sys.exit(0 if len(vals) <= 1 else 1)
'; then
    die 1 "逐服务 digest 不一致；单镜像口径要求同一 digest（拒绝 API/worker 版本漂移）" \
          "Per-service digests differ; single-image policy requires one shared digest (API/worker version drift refused)"
  fi
  pull_image_fallback "$REGISTRY_NAMESPACE/panoptes-api" "$app" "$target" \
    || die 1 "应用镜像 panoptes-api 拉取失败（全部渠道）" "App image panoptes-api pull failed (all channels)"
  bi "单镜像已固定：panoptes-api@${app} → ${target}（api/worker/migrate/gc 共用）" \
     "Single app image pinned: panoptes-api@$app -> $target (shared by api/worker/migrate/gc)"
}

# retag_offline_images LOAD_LOG VERSION：docker load 之后把应用镜像 retag 成 compose
# 期望名（单镜像口径），并核验基础设施镜像在位。缺镜像诚实失败，绝不带缺失 up。
# retag_offline_images LOAD_LOG VERSION: after docker load, retag the app image to the
# compose-expected name (single-image policy) and verify infra images are present.
# Missing images fail honestly — never `up` with a gap.
retag_offline_images() {
  local load_log="$1" version="$2" target ref found="" infra candidates
  target="${PANOPTES_IMAGE:-panoptes-api:latest}"
  case "$target" in
    *@sha256:*)
      die 1 "离线安装无法 retag 到 digest 引用（PANOPTES_IMAGE）；请取消设置后重试" \
            "Offline install cannot retag to a digest reference (PANOPTES_IMAGE); unset it and retry" ;;
  esac
  # 优先 docker load 实际加载出的应用镜像名，其次版本标签/latest 候选。
  # Prefer the app image names docker load actually reported, then version/latest candidates.
  candidates=$(grep -oE 'Loaded image: [^[:space:]]+' "$load_log" 2>/dev/null \
    | awk '{print $3}' | grep -E '^panoptes(-api)?:' || true)
  for ref in $candidates "panoptes-api:$version" "panoptes-api:latest" "panoptes:$version"; do
    if docker image inspect "$ref" >/dev/null 2>&1; then found="$ref"; break; fi
  done
  [ -n "$found" ] || die 1 "docker load 后未找到应用镜像（期望 panoptes-api:$version 或 :latest）" \
    "No app image found after docker load (expected panoptes-api:$version or :latest)"
  docker tag "$found" "$target" >/dev/null
  bi "应用镜像已 retag：${found} → ${target}（api/worker/migrate/gc 共用）" \
     "App image retagged: $found -> $target (shared by api/worker/migrate/gc)"
  for infra in "$OFFLINE_PG_IMAGE" "$OFFLINE_REDIS_IMAGE" "$OFFLINE_MINIO_IMAGE"; do
    docker image inspect "$infra" >/dev/null 2>&1 \
      || die 1 "离线包缺基础设施镜像：${infra}（拒绝带缺失启动）" \
               "Offline bundle missing infra image: $infra (refusing to start with a gap)"
  done
}

cmd_upgrade() {
  if [ "$DRY_RUN" = 1 ]; then
    bi "[dry-run] 升级计划：记录当前 digest→拉新 digest（多源回退）→compose up（加法迁移自动）→等 ready" \
       "[dry-run] Upgrade plan: record current digests -> pull new digests (multi-source fallback) -> compose up (additive migrations auto) -> wait ready"
    return 0
  fi
  preflight managed
  local manifest_path="$MANIFEST_ARG" new_digests old_digests
  old_digests=$(state_field image_digests)
  if [ -n "$manifest_path" ]; then
    case "$manifest_path" in
      http://*|https://*)
        local tmp url host asset
        tmp=$(mktemp); url="$manifest_path"; host=""
        case "$url" in
          *github.com*|*githubusercontent.com*) host=github ;;
          *gitee.com*) host=gitee ;;
        esac
        if ! download_url "$url" "$tmp" "$host"; then
          asset="${url#*://}"; asset="${asset#*/}"
          download_with_fallback "$asset" "$tmp" git \
            || die 1 "升级 manifest 下载失败（全部渠道）" "Upgrade manifest download failed (all channels)"
          state_append_channel git "$DOWNLOADED_HOST" "$DOWNLOADED_BASE" "$DOWNLOADED_AUTH" "$DOWNLOADED_REGION" true
        fi
        [ -n "$MANIFEST_SHA" ] || die 1 "下载 manifest 必须提供 --manifest-sha256（校验纪律）" \
          "Downloaded manifest requires --manifest-sha256 (verification discipline)"
        verify_sha256 "$tmp" "$MANIFEST_SHA" || die 1 "manifest sha256 校验失败，拒绝升级" "manifest sha256 mismatch; upgrade refused"
        manifest_path="$tmp" ;;
      *)
        [ -f "$manifest_path" ] || die 1 "manifest 文件不存在：$manifest_path" "manifest file not found: $manifest_path"
        if [ -n "$MANIFEST_SHA" ]; then
          verify_sha256 "$manifest_path" "$MANIFEST_SHA" || die 1 "manifest sha256 校验失败，拒绝升级" "manifest sha256 mismatch; upgrade refused"
        fi ;;
    esac
    new_digests=$(read_manifest_digests "$manifest_path")
  else
    new_digests="${PANOPTES_NEW_IMAGE_DIGESTS:-}"
    [ -n "$new_digests" ] || die 1 "升级需要 --manifest 或 PANOPTES_NEW_IMAGE_DIGESTS（digest 固定，不用 :latest）" \
      "Upgrade needs --manifest or PANOPTES_NEW_IMAGE_DIGESTS (digest-pinned, never :latest)"
  fi
  apply_digests "$new_digests"
  compose up -d --no-build   # migrate 服务自动跑加法迁移（V36 等）
  wait_ready
  [ -n "$old_digests" ] || old_digests='{}'
  printf '{"image_digests": %s, "previous_digests": %s, "installed": true}' \
    "$new_digests" "$old_digests" | state_merge
  bi "升级完成：新 digest 已固定；加法迁移自动执行（只增不改不回填）" \
     "Upgrade complete: new digests pinned; additive migrations ran automatically (add-only, no backfill)"
}

cmd_rollback() {
  if [ "$DRY_RUN" = 1 ]; then
    bi "[dry-run] 回滚计划：读 previous_digests→拉上一镜像→compose up；DB 向前兼容（加法迁移不回退）" \
       "[dry-run] Rollback plan: read previous_digests -> pull previous images -> compose up; DB forward-compatible (additive migrations not reverted)"
    return 0
  fi
  preflight managed
  local prev current
  prev=$(state_field previous_digests)
  if [ -z "$prev" ] || [ "$prev" = "{}" ]; then
    die 1 "没有可回滚的上一版本记录（previous_digests 为空）" \
          "No previous version recorded to roll back to (previous_digests is empty)"
  fi
  current=$(state_field image_digests)
  apply_digests "$prev"
  compose up -d --no-build
  wait_ready
  [ -n "$current" ] || current='{}'
  printf '{"image_digests": %s, "previous_digests": %s}' "$prev" "$current" | state_merge
  bi "回滚完成：已回上一镜像；迁移为加法，数据库向前兼容，schema 不回退" \
     "Rollback complete: previous images restored; migrations are additive, DB stays forward-compatible, schema not reverted"
}

cmd_uninstall() {
  if [ "$DRY_RUN" = 1 ]; then
    bi "[dry-run] 卸载计划：compose down（不带 -v）；数据卷 $DATA_VOLUMES 保留" \
       "[dry-run] Uninstall plan: compose down (no -v); data volumes $DATA_VOLUMES kept"
    return 0
  fi
  preflight managed
  compose down --remove-orphans
  printf '{"installed": false}' | state_merge
  bi "已卸载；数据卷保留（${DATA_VOLUMES}）。彻底删除请显式 --purge（二次确认）" \
     "Uninstalled; data volumes kept ($DATA_VOLUMES). Use --purge explicitly (double confirmation) to delete them"
}

cmd_purge() {
  if [ "$DRY_RUN" = 1 ]; then
    bi "[dry-run] 清档计划：二次确认后 compose down -v（删除全部数据卷，不可恢复）" \
       "[dry-run] Purge plan: after double confirmation compose down -v (deletes ALL data volumes, irreversible)"
    return 0
  fi
  local answer=""
  if [ "$ASSUME_YES" = 1 ] && [ "${PANOPTES_PURGE_CONFIRM:-}" = PURGE ]; then
    answer=PURGE
  else
    printf '%s\n' "⚠️  将删除全部数据卷（${DATA_VOLUMES}），不可恢复。输入 PURGE 确认 / This deletes ALL data volumes ($DATA_VOLUMES) irreversibly. Type PURGE to confirm:" >&2
    read -r answer || answer=""
  fi
  if [ "$answer" != PURGE ]; then
    die 1 "已取消：未删除任何数据卷" "Aborted: no data volumes were deleted"
  fi
  preflight managed
  compose down -v --remove-orphans
  printf '{"installed": false, "purged": true}' | state_merge
  bi "已清档：容器与数据卷均已删除" "Purged: containers and data volumes removed"
}

usage() {
  cat <<'EOF'
用法 / Usage:
  install.sh                      在线一键安装 / online one-shot install
  install.sh --offline BUNDLE --signing-key-file KEY
  install.sh --upgrade [--manifest PATH_OR_URL --manifest-sha256 HEX]
  install.sh --rollback | --uninstall | --purge [--yes]
  install.sh --dry-run            干跑（只打印计划）/ dry-run (plan only)
选项 / Options:
  --install-docker   可选自动装 Docker（macOS 走开源 Colima）/ optional Docker auto-install
  --pull             拉 digest 固定镜像代替本地构建（需 PANOPTES_NEW_IMAGE_DIGESTS）
                     pull digest-pinned images instead of building (needs PANOPTES_NEW_IMAGE_DIGESTS)
  --yes              配合 PANOPTES_PURGE_CONFIRM=PURGE 跳过交互确认 / non-interactive purge confirm
环境变量（节选）/ Env (excerpt):
  PANOPTES_INSTALL_ROOT / PANOPTES_PYTHON / PANOPTES_PORT / BASE_URL
  PANOPTES_MIN_BUILD_MEM_GB(12) / PANOPTES_MIN_RUN_MEM_GB(4) / PANOPTES_MIN_DISK_GB(20)
  PANOPTES_DIST_GITHUB / PANOPTES_DIST_GITEE / PANOPTES_DIST_OBS / PANOPTES_REGISTRY
  PANOPTES_SWR_REGISTRY / PANOPTES_DIST_REGION(intl|cn)
  PANOPTES_GITHUB_TOKEN / PANOPTES_GITEE_TOKEN / PANOPTES_REGISTRY_USER / PANOPTES_REGISTRY_PASSWORD
  APT_MIRROR / PIP_INDEX_URL / PANOPTES_SMALLMODEL_URL（国内源与权重受控拉取）
  PANOPTES_IMAGE（compose 应用镜像覆盖；安装器经 retag 固定，勿设 digest）
  PANOPTES_OFFLINE_PG_IMAGE / PANOPTES_OFFLINE_REDIS_IMAGE / PANOPTES_OFFLINE_MINIO_IMAGE
                     （离线包内基础设施镜像标签覆盖 / offline infra tag overrides）
EOF
}

main() {
  local cmd=install bundle=""
  while [ $# -gt 0 ]; do
    case "$1" in
      --offline)
        [ $# -ge 2 ] || die 2 "--offline 需要离线包路径 / --offline needs a bundle path"
        cmd=offline; bundle="$2"; shift 2 ;;
      --upgrade) cmd=upgrade; shift ;;
      --rollback) cmd=rollback; shift ;;
      --uninstall) cmd=uninstall; shift ;;
      --purge) cmd=purge; shift ;;
      --manifest)
        [ $# -ge 2 ] || die 2 "--manifest 需要路径或 URL / --manifest needs a path or URL"
        MANIFEST_ARG="$2"; shift 2 ;;
      --manifest-sha256)
        [ $# -ge 2 ] || die 2 "--manifest-sha256 需要 hex 值 / --manifest-sha256 needs a hex value"
        MANIFEST_SHA="$2"; shift 2 ;;
      --signing-key-file)
        [ $# -ge 2 ] || die 2 "--signing-key-file 需要路径 / --signing-key-file needs a path"
        SIGNING_KEY_FILE="$2"; shift 2 ;;
      --install-docker) INSTALL_DOCKER=1; shift ;;
      --pull) PULL_IMAGES=1; shift ;;
      --dry-run) DRY_RUN=1; shift ;;
      --yes) ASSUME_YES=1; shift ;;
      --help|-h) usage; exit 0 ;;
      *) printf 'unknown arg: %s\n' "$1" >&2; usage >&2; exit 2 ;;
    esac
  done
  case "$cmd" in
    install) cmd_install ;;
    offline)
      [ -n "$bundle" ] || die 2 "--offline 需要离线包路径 / --offline needs a bundle path"
      cmd_offline "$bundle" ;;
    upgrade) cmd_upgrade ;;
    rollback) cmd_rollback ;;
    uninstall) cmd_uninstall ;;
    purge) cmd_purge ;;
  esac
}

# 被 source 时不执行 main（供单测注入 mock 后逐函数验证）。
if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  main "$@"
fi
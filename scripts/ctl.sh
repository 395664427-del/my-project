#!/usr/bin/env bash
# Video Arts 维护命令套件（本地开发形态）：一键启动/停止/状态/管理员口令/诊断/日志。
# Video Arts maintenance suite (local dev form): one-click start/stop/status/admin-password/doctor/logs.
#
# 用法 / Usage:
#   bash scripts/ctl.sh start [--port N]     一键启动前后端（后台；零构建前端由平台同进程伺服）
#   bash scripts/ctl.sh stop                 停止 / stop
#   bash scripts/ctl.sh restart [--port N]   重启 / restart
#   bash scripts/ctl.sh status               运行状态/健康/权重/ffmpeg/磁盘 / status & health
#   bash scripts/ctl.sh passwd [用户名]       交互式重置管理员口令（隐藏输入，不进 argv/日志）
#   bash scripts/ctl.sh passwd --generate    随机强口令，重置后只展示一次 / random strong password
#   bash scripts/ctl.sh doctor               平台自检 + 部署侧诊断（国内镜像可达性/权重/ffmpeg）
#   bash scripts/ctl.sh logs [-n N]          查看启动日志 / tail the start log
#   bash scripts/ctl.sh setup                依赖补齐（委托 quickstart --setup-only）
#   bash scripts/ctl.sh stack up|down|ps|logs  compose 生产栈薄封装（需 deploy/.env + Docker）
#
# 口径 / Boundaries:
#   - 本套件面向 quickstart 装好的本地形态（.venv + SQLite + LocalStorage）。
#     生产 compose 栈请用 scripts/install.sh（安装/升级/回滚）与 stack 子命令。
#     Targets the quickstart local install; production compose uses install.sh / stack.
#   - 前后端一体：前端是零构建静态页（web/），由 FastAPI 平台同进程伺服，
#     「启动前后端」= 启动平台这一个进程。/ Frontend is zero-build static, served by the
#     same FastAPI process — starting "front+back" means starting that one process.
#   - 口令纪律（宪法 VIII）：口令只经隐藏输入/env 注入子进程，绝不进 argv、日志或文件；
#     --generate 的随机口令只展示一次。/ Passwords never enter argv/logs/files.
set -euo pipefail

ROOT="${PANOPTES_CTL_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
VENV="$ROOT/.venv"
PY="$VENV/bin/python"
PORT="${PANOPTES_PORT:-18898}"
PIDFILE="$ROOT/var/panoptes-ctl.pid"
LOGDIR="$ROOT/var/logs"
LOG="$LOGDIR/ctl-platform.log"
READY_TIMEOUT_S="${PANOPTES_CTL_READY_TIMEOUT_S:-90}"

log() { printf '%s\n' "$*"; }
bi() { log "  · $1"; log "    $2"; }
die() {
  local code="${1:-1}"; shift || true
  if [ $# -ge 2 ]; then
    printf '%s\n' "✘ $1" >&2
    printf '%s\n' "  $2" >&2
  elif [ $# -eq 1 ]; then
    printf '%s\n' "✘ $1" >&2
  fi
  exit "$code"
}

# ---- 纯函数（可单测）/ Pure helpers ------------------------------------------
ctl_pid_alive() { [ -n "${1:-}" ] && kill -0 "$1" 2>/dev/null; }
ctl_read_pid() { [ -f "$PIDFILE" ] && cat "$PIDFILE" 2>/dev/null || true; }
ctl_port_in_use() { (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }
# ctl_health_ok PORT → 0/1（平台 /api/health 200）。
ctl_health_ok() {
  "$PY" - "$1" <<'PY' >/dev/null 2>&1
import sys, urllib.request
r = urllib.request.urlopen(f"http://127.0.0.1:{sys.argv[1]}/api/health", timeout=3)
sys.exit(0 if r.status == 200 else 1)
PY
}
# ctl_probe_url URL → ok | unreachable（镜像可达性，8s 上限）。
ctl_probe_url() {
  if curl -s -o /dev/null -m 8 --connect-timeout 5 "$1"; then printf ok; else printf unreachable; fi
}

require_install() {
  [ -x "$PY" ] || die 1 "未找到 .venv：请先运行 bash scripts/quickstart.sh --setup-only" \
                        "No .venv found: run bash scripts/quickstart.sh --setup-only first"
}

usage() { sed -n '2,27p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; }

# ---- start：一键启动前后端 ----------------------------------------------------
cmd_start() {
  while [ $# -gt 0 ]; do
    case "$1" in
      --port) [ $# -ge 2 ] || die 2 "--port 需要数值 / --port needs a number"; PORT="$2"; shift 2 ;;
      *) die 2 "start 未知参数：$1 / unknown start arg: $1" ;;
    esac
  done
  require_install
  local pid fresh=0
  pid="$(ctl_read_pid)"
  if ctl_pid_alive "$pid"; then
    if ctl_health_ok "$PORT"; then
      bi "已在运行（pid=${pid}，端口 ${PORT} 健康）——幂等，不重复启动" \
         "Already running (pid=$pid, port $PORT healthy) — idempotent, not starting twice"
      bi "控制台：http://127.0.0.1:$PORT/web/index.html" "Console: http://127.0.0.1:$PORT/web/index.html"
      return 0
    fi
    die 1 "进程 $pid 存活但端口 $PORT 不健康：请 bash scripts/ctl.sh logs 排查，或 stop 后重启" \
          "Process $pid alive but port $PORT unhealthy: check 'ctl.sh logs', or stop and restart"
  fi
  [ -z "$pid" ] || rm -f "$PIDFILE"   # 陈旧 pidfile / stale pidfile
  if ctl_port_in_use "$PORT"; then
    die 1 "端口 $PORT 已被其他进程占用：--port N 换端口，或先停掉占用进程" \
          "Port $PORT occupied by another process: use --port N or stop it first"
  fi
  [ -f "${PANOPTES_VAR_DIR:-$ROOT/var}/platform.db" ] || fresh=1
  mkdir -p "$LOGDIR"
  bi "启动前后端（同一进程；日志 ${LOG}）" "Starting front+back (one process; log $LOG)"
  # 直接后台化（不用子壳包裹）：$! 即服务进程；stdin/stdout/stderr 全部重定向，
  # 避免后台进程持有调用方管道导致 capture 型父进程永不返回。
  # Direct backgrounding (no wrapper subshell): $! is the server itself; all std fds
  # redirected so the daemon never holds the caller's capture pipes open.
  cd "$ROOT"
  nohup "$PY" -m panoptes.platform serve --host 127.0.0.1 --port "$PORT" >>"$LOG" 2>&1 </dev/null &
  echo $! >"$PIDFILE"
  pid="$(ctl_read_pid)"
  local ready=0 _
  for _ in $(seq 1 "$READY_TIMEOUT_S"); do
    if ctl_health_ok "$PORT"; then ready=1; break; fi
    ctl_pid_alive "$pid" || break
    sleep 1
  done
  if [ "$ready" != 1 ]; then
    tail -n 20 "$LOG" >&2 || true
    kill "$pid" 2>/dev/null || true
    rm -f "$PIDFILE"
    die 1 "平台未在 ${READY_TIMEOUT_S}s 内就绪（上方为日志尾部）" \
          "Platform not ready within ${READY_TIMEOUT_S}s (log tail above)"
  fi
  log "✔ 已启动 / started（pid=${pid}）"
  bi "控制台：http://127.0.0.1:$PORT/web/index.html（前端由平台同进程伺服，无需单独起前端）" \
     "Console: http://127.0.0.1:$PORT/web/index.html (frontend served by the same process)"
  bi "停止：bash scripts/ctl.sh stop；日志：bash scripts/ctl.sh logs" \
     "Stop: bash scripts/ctl.sh stop; logs: bash scripts/ctl.sh logs"
  if [ "$fresh" = 1 ]; then
    bi "⚠️ 全新数据库：管理员 jamespang 使用内置默认口令——请立即运行 bash scripts/ctl.sh passwd --generate 修改" \
       "⚠️ Fresh database: admin 'jamespang' uses the built-in default password — run 'bash scripts/ctl.sh passwd --generate' NOW"
  fi
}

# ---- stop ---------------------------------------------------------------------
cmd_stop() {
  local pid waited=0
  pid="$(ctl_read_pid)"
  if ! ctl_pid_alive "$pid"; then
    rm -f "$PIDFILE"
    bi "未在运行（无存活进程）——幂等" "Not running (no live process) — idempotent"
    return 0
  fi
  kill "$pid" 2>/dev/null || true
  while ctl_pid_alive "$pid" && [ "$waited" -lt 15 ]; do sleep 1; waited=$((waited+1)); done
  if ctl_pid_alive "$pid"; then
    kill -9 "$pid" 2>/dev/null || true
    bi "进程未响应 TERM，已强制停止" "Process ignored TERM; force-killed"
  fi
  rm -f "$PIDFILE"
  log "✔ 已停止 / stopped"
}

# ---- status -------------------------------------------------------------------
cmd_status() {
  local pid code
  pid="$(ctl_read_pid)"
  log "▶ Video Arts 运行状态 / runtime status"
  if [ -x "$PY" ]; then
    bi "安装：.venv（$("$PY" -c 'import sys; print(".".join(map(str, sys.version_info[:2])))')）" \
       "Install: .venv present"
  else
    bi "安装：未找到 .venv（先跑 quickstart）" "Install: no .venv (run quickstart first)"
  fi
  if ctl_pid_alive "$pid"; then
    if ctl_health_ok "$PORT"; then
      bi "进程：运行中（pid=${pid}）；健康：/api/health 200（端口 ${PORT}）" \
         "Process: running (pid=$pid); health: /api/health 200 (port $PORT)"
      bi "控制台：http://127.0.0.1:$PORT/web/index.html" "Console: http://127.0.0.1:$PORT/web/index.html"
    else
      bi "进程：存活（pid=${pid}）但端口 ${PORT} 不健康——看 logs" \
         "Process: alive (pid=$pid) but port $PORT unhealthy — see logs"
      return 1
    fi
  else
    bi "进程：未运行（start 启动）" "Process: not running (use start)"
    return 1
  fi
  [ -f "$ROOT/var/platform.db" ] && bi "数据库：var/platform.db 存在" "Database: var/platform.db present" \
    || bi "数据库：尚未创建（首次启动自动建）" "Database: not created yet (first start creates it)"
  [ -s "$ROOT/var/models/yolox_s.onnx" ] && bi "权重：YOLOX-S 在位" "Weights: YOLOX-S present" \
    || bi "权重：YOLOX-S 缺失（bash scripts/fetch_smallmodel.sh）" "Weights: YOLOX-S missing (fetch_smallmodel.sh)"
  [ -s "$ROOT/var/models/embeddinggemma-2/model.safetensors" ] && bi "权重：EmbeddingGemma-2 在位（语义检索可用）" \
    "Weights: EmbeddingGemma-2 present (semantic search available)" \
    || bi "权重：EmbeddingGemma-2 缺失（语义检索降级为词法；bash scripts/fetch_embedding_model.sh）" \
       "Weights: EmbeddingGemma-2 missing (search degrades to lexical; fetch_embedding_model.sh)"
  command -v ffmpeg >/dev/null 2>&1 && bi "ffmpeg：在位" "ffmpeg: present" \
    || bi "ffmpeg：缺失（上传/分析不可用）" "ffmpeg: missing (upload/analysis unavailable)"
  return 0
}

# ---- passwd：管理员口令（隐藏输入 / 随机生成；不进 argv/日志）-----------------
cmd_passwd() {
  require_install
  local username="${PANOPTES_ADMIN_USER:-jamespang}" generate=0 pw="" pw2=""
  while [ $# -gt 0 ]; do
    case "$1" in
      --generate) generate=1; shift ;;
      -*) die 2 "passwd 未知参数：$1 / unknown passwd arg: $1" ;;
      *) username="$1"; shift ;;
    esac
  done
  if [ "$generate" = 1 ]; then
    pw="$("$PY" -c 'import secrets; print(secrets.token_urlsafe(12))')"
  elif [ -n "${PANOPTES_NEW_PASSWORD:-}" ]; then
    pw="$PANOPTES_NEW_PASSWORD"   # 自动化注入口（env，不进 argv）/ automation via env
  else
    printf '新口令（输入不回显）/ new password (hidden): ' >&2
    read -r -s pw; printf '\n' >&2
    printf '再输一次 / repeat: ' >&2
    read -r -s pw2; printf '\n' >&2
    [ "$pw" = "$pw2" ] || die 1 "两次输入不一致 / passwords do not match"
    [ -n "$pw" ] || die 1 "口令不能为空 / password must not be empty"
  fi
  # 子进程经 env 取口令；强度校验与改密走平台单点（security/repo），并落审计。
  # Child reads the password from env; strength check + update go through the platform's
  # single point (security/repo) with an audit record.
  if PANOPTES_NEW_PASSWORD="$pw" "$PY" - "$username" <<'PY'
import os, sys
from panoptes.platform.config import get_settings
from panoptes.platform.db import Database
from panoptes.platform import repo, security
settings = get_settings()
db = Database(settings.db_target)
user = repo.get_user_by_username(db, sys.argv[1])
if not user:
    print(f"✘ 用户不存在 / no such user: {sys.argv[1]}", file=sys.stderr)
    sys.exit(1)
pw = os.environ.get("PANOPTES_NEW_PASSWORD", "")
problem = security.password_problem(pw)
if problem:
    print(f"✘ {security.password_problem_message(problem, 'zh')}", file=sys.stderr)
    print(f"  {security.password_problem_message(problem, 'en')}", file=sys.stderr)
    sys.exit(1)
repo.update_user(db, user["id"], {"password": pw})
repo.audit(db, action="admin_user_update", actor="ctl", tenant_id=user["tenant_id"],
           target=user["id"], detail="重置口令（ctl 维护命令）")
print("✔ 口令已重置；该用户此前签发的令牌立即失效 / password reset; prior tokens revoked")
PY
  then
    if [ "$generate" = 1 ]; then
      bi "用户 $username 的随机新口令（只展示一次，请立即保存）：$pw" \
         "Random new password for '$username' (shown ONCE, save it now): $pw"
    fi
  else
    die 1 "口令重置失败（见上方原因）" "Password reset failed (see reason above)"
  fi
}

# ---- doctor：平台自检 + 部署侧诊断 --------------------------------------------
cmd_doctor() {
  local fail=0
  log "▶ 部署侧诊断 / deployment-side diagnostics"
  if [ -x "$PY" ]; then
    "$PY" -m panoptes.platform doctor || fail=1
  else
    bi "✘ 未找到 .venv：先跑 bash scripts/quickstart.sh --setup-only" \
       "✘ No .venv: run bash scripts/quickstart.sh --setup-only first"
    fail=1
  fi
  command -v ffmpeg >/dev/null 2>&1 && command -v ffprobe >/dev/null 2>&1 \
    && bi "✔ ffmpeg/ffprobe 在位" "✔ ffmpeg/ffprobe present" \
    || { bi "⚠️ ffmpeg/ffprobe 缺失：上传/分析不可用（macOS brew install ffmpeg；Linux apt-get install ffmpeg，或 quickstart --install-ffmpeg）" \
            "⚠️ ffmpeg/ffprobe missing: upload/analysis unavailable (brew/apt install, or quickstart --install-ffmpeg)"; }
  local pip_index="${PANOPTES_PIP_INDEX_URL:-https://pypi.tuna.tsinghua.edu.cn/simple}"
  local hf="${PANOPTES_HF_ENDPOINT:-${HF_ENDPOINT:-https://hf-mirror.com}}"
  local probe
  probe="$(ctl_probe_url "$pip_index")"
  [ "$probe" = ok ] && bi "✔ pip 镜像可达：$pip_index" "✔ pip mirror reachable: $pip_index" \
    || bi "⚠️ pip 镜像不可达：${pip_index}（换 PANOPTES_PIP_INDEX_URL 或 --official）" \
          "⚠️ pip mirror unreachable: $pip_index (change PANOPTES_PIP_INDEX_URL or --official)"
  probe="$(ctl_probe_url "$hf")"
  [ "$probe" = ok ] && bi "✔ HF 镜像可达：$hf" "✔ HF mirror reachable: $hf" \
    || bi "⚠️ HF 镜像不可达：${hf}（换 PANOPTES_HF_ENDPOINT 或 PANOPTES_MIRROR=off）" \
          "⚠️ HF mirror unreachable: $hf (change PANOPTES_HF_ENDPOINT or PANOPTES_MIRROR=off)"
  probe="$(ctl_probe_url "https://gh-proxy.com/https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_s.onnx")"
  [ "$probe" = ok ] && bi "✔ GitHub 代理可达（gh-proxy，YOLOX 权重）" "✔ GitHub proxy reachable (gh-proxy, YOLOX weight)" \
    || bi "⚠️ gh-proxy 不可达：权重脚本会自动尝试 ghfast/原站；也可设 PANOPTES_SMALLMODEL_URL 指向 OBS/内网" \
          "⚠️ gh-proxy unreachable: fetch script falls back to ghfast/origin; or set PANOPTES_SMALLMODEL_URL to OBS/intranet"
  [ -s "$ROOT/var/models/yolox_s.onnx" ] && bi "✔ YOLOX-S 权重在位" "✔ YOLOX-S weight present" \
    || bi "⚠️ YOLOX-S 权重缺失：bash scripts/fetch_smallmodel.sh" "⚠️ YOLOX-S weight missing: fetch_smallmodel.sh"
  local disk
  disk="$(df -Pk "$ROOT" | awk 'NR==2{printf "%d", $4/1048576}')"
  if [ "${disk:-0}" -ge 10 ]; then
    bi "✔ 磁盘可用 ${disk}GB" "✔ Disk free ${disk}GB"
  else
    bi "⚠️ 磁盘可用 ${disk}GB（<10GB；视频/产物/权重会很快占满）" \
       "⚠️ Disk free ${disk}GB (<10GB; videos/artifacts/weights fill it fast)"
  fi
  if ctl_pid_alive "$(ctl_read_pid)" && ctl_health_ok "$PORT"; then
    bi "✔ 平台运行中且健康（端口 ${PORT}）" "✔ Platform running and healthy (port $PORT)"
  else
    bi "⚠️ 平台未运行或不健康（bash scripts/ctl.sh start）" "⚠️ Platform not running/unhealthy (ctl.sh start)"
  fi
  [ "$fail" = 0 ] || die 1 "平台自检存在失败项（见上方 ✘）" "Platform doctor reported failures (see ✘ above)"
  log "✔ 诊断完成 / diagnostics complete"
}

# ---- logs / setup / stack ------------------------------------------------------
cmd_logs() {
  local n=100
  while [ $# -gt 0 ]; do
    case "$1" in
      -n) [ $# -ge 2 ] || die 2 "-n 需要数值 / -n needs a number"; n="$2"; shift 2 ;;
      *) die 2 "logs 未知参数：$1 / unknown logs arg: $1" ;;
    esac
  done
  [ -f "$LOG" ] || die 1 "无日志文件（尚未用 ctl start 启动过）：$LOG" "No log file yet (never started via ctl start): $LOG"
  tail -n "$n" "$LOG"
}

cmd_setup() { exec bash "$ROOT/scripts/quickstart.sh" --setup-only "$@"; }

cmd_stack() {
  local action="${1:-}"; shift || true
  command -v docker >/dev/null 2>&1 || die 1 "缺 docker：生产栈请先 bash scripts/install.sh --install-docker" \
                                            "docker missing: run bash scripts/install.sh --install-docker first"
  [ -f "$ROOT/deploy/.env" ] || die 1 "缺 deploy/.env：先 bash scripts/install.sh（或 cp deploy/.env.example 填写）" \
                                      "deploy/.env missing: run scripts/install.sh first"
  case "$action" in
    up) exec bash "$ROOT/scripts/up_stack.sh" "$@" ;;
    down|ps|logs) exec docker compose --env-file "$ROOT/deploy/.env" -f "$ROOT/deploy/compose.yaml" "$action" "$@" ;;
    *) die 2 "stack 支持 up|down|ps|logs / stack supports up|down|ps|logs" ;;
  esac
}

main() {
  local cmd="${1:-help}"; shift || true
  case "$cmd" in
    start) cmd_start "$@" ;;
    stop) cmd_stop ;;
    restart) cmd_stop; cmd_start "$@" ;;
    status) cmd_status ;;
    passwd) cmd_passwd "$@" ;;
    doctor) cmd_doctor ;;
    logs) cmd_logs "$@" ;;
    setup) cmd_setup "$@" ;;
    stack) cmd_stack "$@" ;;
    help|--help|-h) usage ;;
    *) printf 'unknown command: %s\n' "$cmd" >&2; usage >&2; exit 2 ;;
  esac
}

# 被 source 时不执行 main（供单测逐函数验证，同 install.sh/quickstart 口径）。
if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  main "$@"
fi
#!/usr/bin/env bash
# 一键本地拉起（开发/体验形态）：拿到代码 → 一条命令 → 浏览器可用。
# One-click local bootstrap (dev/experience form): get the code -> one command -> usable in browser.
#
# 形态边界 / Form-factor boundary:
#   本脚本是 README 既有「venv + python -m panoptes.platform serve」开发路径的一键化，
#   用 SQLite + LocalStorage，不需要 Docker。**生产部署仍走 docker compose**
#   （宪法技术栈约束）：bash scripts/install.sh，见 deploy/installer/README.md。
#   This script one-clicks the documented dev path (venv + platform serve) with SQLite +
#   LocalStorage and NO Docker. Production deployment stays on docker compose
#   (constitution tech-stack rule): bash scripts/install.sh, see deploy/installer/README.md.
#
# 国内镜像默认 / CN mirrors by default:
#   - pip 依赖：清华 TUNA（https://pypi.tuna.tsinghua.edu.cn/simple），uv.lock 导出 +
#     sha256 哈希门安装（镜像只换来源，不改字节）。
#   - HuggingFace 权重：hf-mirror.com；GitHub release：gh-proxy 候选 + 原站兜底。
#   - 海外/镜像故障：--official 或 PANOPTES_MIRROR=off 切回官方源；
#     单项覆盖：PANOPTES_PIP_INDEX_URL / PANOPTES_HF_ENDPOINT / PANOPTES_SMALLMODEL_URL。
#   pip deps via TUNA mirror installed from uv.lock export with sha256 hash gate (mirror
#   changes the source, never the bytes). HF weights via hf-mirror.com; GitHub releases via
#   gh-proxy candidates with the origin as fallback. Use --official / PANOPTES_MIRROR=off
#   overseas or when a mirror is down; per-item overrides listed above.
#
# 用法 / Usage:
#   bash scripts/quickstart.sh                # 装环境+依赖+小模型权重，然后启动平台（前台，Ctrl+C 停止）
#   bash scripts/quickstart.sh --setup-only   # 只装不启动 / install only, do not start
#   bash scripts/quickstart.sh --full         # 全量 extras（含 torch/embeddinggemma，~GB 级下载）
#   bash scripts/quickstart.sh --minimal      # 仅核心依赖（对话/小模型如实降级）
#   bash scripts/quickstart.sh --official     # 官方源（海外）/ official sources (overseas)
#   bash scripts/quickstart.sh --no-models    # 不拉权重 / skip weight downloads
#   bash scripts/quickstart.sh --install-ffmpeg  # 自动装 ffmpeg（Linux apt / macOS brew 国内瓶源）
#   bash scripts/quickstart.sh --dry-run      # 只打印计划，不动系统 / plan only, no changes
#   bash scripts/quickstart.sh --port 18900   # 换端口 / custom port
#
# 诚实边界 / Honesty boundary:
#   权重下载失败不阻断启动——引擎会如实标注「小模型不可用」；ffmpeg 缺失会给出安装指引
#   并继续（上传/分析将不可用，平台可启动）。本脚本不在日志/文件里持久化任何口令：
#   首次启动随机管理员口令只展示一次（宪法 VIII）。
#   Weight-download failures never block startup (the engine honestly marks the small model
#   unavailable); missing ffmpeg prints install guidance and continues. No password is ever
#   persisted: a fresh database gets a random admin password shown exactly once.
set -euo pipefail

ROOT="${PANOPTES_QUICKSTART_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
VENV="$ROOT/.venv"
PORT="${PANOPTES_PORT:-18898}"
MODE=default                    # default | full | minimal
MIRROR="${PANOPTES_MIRROR:-cn}" # cn | off
SETUP_ONLY=0 DRY_RUN=0 NO_MODELS=0 INSTALL_FFMPEG=0
PYTHON_BIN="${PANOPTES_PYTHON:-}"
UV_PIN="0.13.1"                 # 与 deploy/Dockerfile 同版本 / same pin as deploy/Dockerfile

# 镜像常量（2026-11-26 本机实测可达）/ Mirror constants (reachability verified 2026-11-26).
CN_PIP_INDEX="https://pypi.tuna.tsinghua.edu.cn/simple"
CN_HF_ENDPOINT="https://hf-mirror.com"
CN_GH_PROXY="https://gh-proxy.com/"
OFFICIAL_PIP_INDEX="https://pypi.org/simple"
OFFICIAL_HF_ENDPOINT="https://huggingface.co"

# ---- 日志（双语，宪法 IV）/ Bilingual logging -------------------------------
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

# ---- 纯函数（可单测）/ Pure helpers (unit-testable) --------------------------
# qs_pip_index：显式覆盖 > 镜像模式。/ Explicit override > mirror mode.
qs_pip_index() {
  if [ -n "${PANOPTES_PIP_INDEX_URL:-}" ]; then printf '%s' "$PANOPTES_PIP_INDEX_URL"; return; fi
  if [ "$MIRROR" = cn ]; then printf '%s' "$CN_PIP_INDEX"; else printf '%s' "$OFFICIAL_PIP_INDEX"; fi
}
# qs_hf_endpoint：显式覆盖（PANOPTES_HF_ENDPOINT > HF_ENDPOINT）> 镜像模式。
qs_hf_endpoint() {
  if [ -n "${PANOPTES_HF_ENDPOINT:-}" ]; then printf '%s' "$PANOPTES_HF_ENDPOINT"; return; fi
  if [ -n "${HF_ENDPOINT:-}" ]; then printf '%s' "$HF_ENDPOINT"; return; fi
  if [ "$MIRROR" = cn ]; then printf '%s' "$CN_HF_ENDPOINT"; else printf '%s' "$OFFICIAL_HF_ENDPOINT"; fi
}
# qs_extras：安装档位 → uv extra 列表。/ Install tier -> uv extras.
qs_extras() {
  case "$MODE" in
    minimal) printf '' ;;
    full) printf 'agent perception retrieval storage redis embeddinggemma interop' ;;
    *) printf 'agent perception retrieval' ;;
  esac
}
# qs_py_ok VERSION → ok | insufficient（>=3.11）。
qs_py_ok() {
  local v="${1:-}"
  case "$v" in
    *[!0-9.]*|'') printf insufficient; return ;;
  esac
  awk -v v="$v" 'BEGIN{split(v,a,"."); if (a[1]>3 || (a[1]==3 && a[2]>=11)) print "ok"; else print "insufficient"}'
}
qs_port_in_use() { (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }

usage() {
  sed -n '2,33p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
}

# ---- 主流程 / Main flow ------------------------------------------------------
main() {
  while [ $# -gt 0 ]; do
    case "$1" in
      --setup-only) SETUP_ONLY=1; shift ;;
      --full) MODE=full; shift ;;
      --minimal) MODE=minimal; shift ;;
      --official) MIRROR=off; shift ;;
      --no-models) NO_MODELS=1; shift ;;
      --install-ffmpeg) INSTALL_FFMPEG=1; shift ;;
      --dry-run) DRY_RUN=1; shift ;;
      --port) [ $# -ge 2 ] || die 2 "--port 需要数值 / --port needs a number"; PORT="$2"; shift 2 ;;
      --python) [ $# -ge 2 ] || die 2 "--python 需要路径 / --python needs a path"; PYTHON_BIN="$2"; shift 2 ;;
      --help|-h) usage; exit 0 ;;
      *) printf 'unknown arg: %s\n' "$1" >&2; usage >&2; exit 2 ;;
    esac
  done
  case "$PORT" in *[!0-9]*|'') die 2 "端口非法：$PORT / invalid port: $PORT" ;; esac
  case "$MIRROR" in cn|off) ;; *) die 2 "PANOPTES_MIRROR 只能是 cn|off / must be cn|off" ;; esac

  local INDEX HF_BASE EXTRAS
  INDEX="$(qs_pip_index)"
  HF_BASE="$(qs_hf_endpoint)"
  EXTRAS="$(qs_extras)"

  log "▶ Video Arts 一键本地拉起 / one-click local bootstrap"
  bi "形态：本地开发（SQLite + LocalStorage，无 Docker）；生产部署请用 scripts/install.sh（compose）" \
     "Form: local dev (SQLite + LocalStorage, no Docker); production uses scripts/install.sh (compose)"
  if [ "$MIRROR" = cn ]; then
    bi "镜像：国内默认（pip=${INDEX}；HF=${HF_BASE}；GitHub 走 gh-proxy 候选）" \
       "Mirrors: CN defaults (pip=$INDEX; HF=$HF_BASE; GitHub via gh-proxy candidates)"
  else
    bi "镜像：官方源（--official / PANOPTES_MIRROR=off；pip=${INDEX}；HF=${HF_BASE}）" \
       "Mirrors: official sources (--official / PANOPTES_MIRROR=off; pip=${INDEX}; HF=${HF_BASE})"
  fi
  bi "依赖档位：${MODE}（extras：${EXTRAS:-无/none}）；端口：$PORT" \
     "Dependency tier: $MODE (extras: ${EXTRAS:-none}); port: $PORT"

  # ---- 预检 / Preflight ------------------------------------------------------
  local OS FFMPEG_OK=1
  OS="$(uname -s)"
  case "$OS" in
    Linux|Darwin) ;;
    *) die 1 "不支持的操作系统：${OS}（Windows 请在 WSL2 内运行，见 deploy/installer/windows-wsl2.md）" \
            "Unsupported OS: $OS (on Windows run inside WSL2, see deploy/installer/windows-wsl2.md)" ;;
  esac
  command -v curl >/dev/null 2>&1 || bi "⚠️ 缺 curl：权重下载将跳过（依赖安装不受影响）" \
                                        "⚠️ curl missing: weight downloads will be skipped (deps unaffected)"
  if ! command -v ffmpeg >/dev/null 2>&1 || ! command -v ffprobe >/dev/null 2>&1; then
    FFMPEG_OK=0
    if [ "$INSTALL_FFMPEG" = 1 ]; then
      # 系统依赖也走国内：Linux 用宿主 apt 源（华为云 ECS 默认已是内网镜像）；
      # macOS brew 瓶源切清华 TUNA（实测可达）。/ System deps stay CN too: Linux uses the
      # host apt sources (Huawei ECS defaults to intranet mirrors); macOS brew bottles via TUNA.
      bi "自动安装 ffmpeg（--install-ffmpeg）" "Auto-installing ffmpeg (--install-ffmpeg)"
      if [ "$OS" = Linux ] && command -v apt-get >/dev/null 2>&1; then
        local SUDO=""
        [ "$(id -u)" = 0 ] || SUDO="sudo"
        $SUDO apt-get update && $SUDO apt-get install -y ffmpeg || true
      elif [ "$OS" = Darwin ] && command -v brew >/dev/null 2>&1; then
        if [ "$MIRROR" = cn ]; then
          export HOMEBREW_BOTTLE_DOMAIN="${HOMEBREW_BOTTLE_DOMAIN:-https://mirrors.tuna.tsinghua.edu.cn/homebrew-bottles}"
        fi
        brew install ffmpeg || true
      else
        bi "⚠️ 未找到 apt-get/brew：请手动安装 ffmpeg" "⚠️ No apt-get/brew found: install ffmpeg manually"
      fi
      if command -v ffmpeg >/dev/null 2>&1 && command -v ffprobe >/dev/null 2>&1; then
        FFMPEG_OK=1
        bi "✔ ffmpeg 安装成功" "✔ ffmpeg installed"
      fi
    fi
    if [ "$FFMPEG_OK" != 1 ]; then
      bi "⚠️ 缺 ffmpeg/ffprobe：平台可启动，但视频上传/分析不可用。安装：macOS `brew install ffmpeg`；Debian/Ubuntu `sudo apt-get install -y ffmpeg`；或加 --install-ffmpeg 自动装" \
         "⚠️ ffmpeg/ffprobe missing: platform starts but upload/analysis will not work. Install: macOS 'brew install ffmpeg'; Debian/Ubuntu 'sudo apt-get install -y ffmpeg'; or pass --install-ffmpeg"
    fi
  fi
  if [ "$MODE" = full ] && [ "$OS" = Linux ]; then
    bi "⚠️ --full 含 torch：Linux 默认 wheel 捆绑 CUDA 运行库（合计数 GB，国内镜像可下但很大）。CUDA 不是必装项——默认档位零 torch/CUDA；纯 CPU 推理不受影响，只是多占磁盘" \
       "⚠️ --full includes torch: the default Linux wheel bundles CUDA runtime libs (several GB total; CN mirrors carry them but it is large). CUDA is NOT required — the default tier has zero torch/CUDA; CPU-only inference is unaffected, it just costs disk"
  fi

  if [ "$DRY_RUN" = 1 ]; then
    bi "[dry-run] 计划：1) 准备 .venv（Python ≥3.11，优先 uv --python 3.13）2) uv export --frozen 导出哈希锁定依赖 → 从 $INDEX 安装 3) 可编辑安装本项目 4) 拉取 YOLOX-S 权重（sha256 门）$([ "$MODE" = full ] && printf ' + EmbeddingGemma-2（~1.5GB）')$([ "$INSTALL_FFMPEG" = 1 ] && printf ' + 自动安装 ffmpeg') 5) 首次启动生成随机管理员口令（只展示一次）6) 启动并轮询 /api/health" \
       "[dry-run] plan: 1) prepare .venv (Python >=3.11, prefer uv --python 3.13) 2) uv export --frozen hashed requirements -> install from $INDEX 3) editable-install this project 4) fetch YOLOX-S weights (sha256 gate)$([ "$MODE" = full ] && printf ' + EmbeddingGemma-2 (~1.5GB)')$([ "$INSTALL_FFMPEG" = 1 ] && printf ' + auto-install ffmpeg') 5) random admin password on first start (shown once) 6) start and poll /api/health"
    bi "[dry-run] 未做任何变更 / no changes made" "dry-run complete"
    exit 0
  fi

  # ---- 1. Python 与 venv -----------------------------------------------------
  local PY="" V cand
  if [ -x "$VENV/bin/python" ]; then
    V="$("$VENV/bin/python" -c 'import sys; print(".".join(map(str, sys.version_info[:2])))' 2>/dev/null || true)"
    if [ "$(qs_py_ok "$V")" = ok ]; then
      PY="$VENV/bin/python"
      bi "复用已有 .venv（Python ${V}）" "Reusing existing .venv (Python $V)"
    else
      die 1 "已有 .venv 的 Python 版本过低（$V < 3.11）：请删除 .venv 后重跑" \
            "Existing .venv Python too old ($V < 3.11): remove .venv and re-run"
    fi
  else
    if [ -n "$PYTHON_BIN" ]; then
      V="$("$PYTHON_BIN" -c 'import sys; print(".".join(map(str, sys.version_info[:2])))' 2>/dev/null || true)"
      [ "$(qs_py_ok "$V")" = ok ] || die 1 "--python 指定的解释器版本不足（$V < 3.11）" "--python interpreter too old ($V < 3.11)"
      "$PYTHON_BIN" -m venv "$VENV"
    elif command -v uv >/dev/null 2>&1; then
      # uv 托管 Python 3.13（README 推荐档）；国内经 gh-proxy 拉 python-build-standalone。
      # uv-managed Python 3.13 (README-recommended); CN downloads go through gh-proxy.
      if [ "$MIRROR" = cn ] && [ -z "${UV_PYTHON_INSTALL_MIRROR:-}" ]; then
        export UV_PYTHON_INSTALL_MIRROR="${CN_GH_PROXY}https://github.com/astral-sh/python-build-standalone/releases/download"
      fi
      bi "用 uv 创建 .venv（Python 3.13；本机缺 3.13 时自动下载）" \
         "Creating .venv via uv (Python 3.13; auto-download if absent locally)"
      uv venv "$VENV" --python 3.13 >/dev/null
    else
      for cand in python3.13 python3.12 python3.11 python3; do
        command -v "$cand" >/dev/null 2>&1 || continue
        V="$("$cand" -c 'import sys; print(".".join(map(str, sys.version_info[:2])))' 2>/dev/null || true)"
        if [ "$(qs_py_ok "$V")" = ok ]; then
          "$cand" -m venv "$VENV"
          break
        fi
      done
      [ -x "$VENV/bin/python" ] || die 1 "找不到 Python ≥3.11：请安装 Python 3.13（或 uv）后重跑" \
                                          "No Python >=3.11 found: install Python 3.13 (or uv) and re-run"
    fi
    PY="$VENV/bin/python"
  fi

  # ---- 2. 依赖（uv.lock 哈希锁定 + 镜像源）-----------------------------------
  # 与 deploy/Dockerfile M8 同口径：uv export --frozen 导出带 sha256 的 requirements，
  # pip/uv 从镜像安装并 --require-hashes——镜像只换来源，字节必须与锁一致。
  # Same discipline as Dockerfile M8: export hashed requirements from uv.lock, install from
  # the mirror with --require-hashes — the mirror changes the source, bytes must match the lock.
  local UV="" REQ EXPORT_ARGS e
  if command -v uv >/dev/null 2>&1; then
    UV="$(command -v uv)"
  elif [ -x "$VENV/bin/uv" ]; then
    UV="$VENV/bin/uv"
  else
    if ! "$PY" -m pip --version >/dev/null 2>&1; then
      "$PY" -m ensurepip >/dev/null 2>&1 || true
    fi
    if "$PY" -m pip --version >/dev/null 2>&1; then
      bi "引导安装 uv==${UV_PIN}（来自 ${INDEX}）" "Bootstrapping uv==$UV_PIN (from $INDEX)"
      "$PY" -m pip install --quiet --index-url "$INDEX" "uv==$UV_PIN"
      UV="$VENV/bin/uv"
    fi
  fi
  [ -n "$UV" ] || die 1 "无法获得 uv：请手动安装（pip install uv）后重跑" "Cannot obtain uv: install it manually (pip install uv) and re-run"

  mkdir -p "$ROOT/var"
  REQ="$ROOT/var/quickstart-requirements.txt"
  EXPORT_ARGS=(export --frozen --no-dev --no-emit-project --python "$PY" --output-file "$REQ")
  if [ "$MODE" = full ]; then
    EXPORT_ARGS+=(--all-extras)
  else
    for e in $EXTRAS; do EXPORT_ARGS+=(--extra "$e"); done
  fi
  bi "导出锁定依赖（uv export --frozen，不触网）" "Exporting locked requirements (uv export --frozen, offline)"
  (cd "$ROOT" && "$UV" "${EXPORT_ARGS[@]}" >/dev/null)

  bi "安装依赖（${INDEX}，sha256 哈希门；首次约数分钟）" \
     "Installing dependencies ($INDEX, sha256 hash gate; first run takes a few minutes)"
  "$UV" pip install --python "$PY" --index-url "$INDEX" --require-hashes -r "$REQ" >/dev/null
  bi "可编辑安装本项目（panoptes）" "Editable-installing this project (panoptes)"
  "$UV" pip install --python "$PY" --index-url "$INDEX" --no-deps -e "$ROOT" >/dev/null

  # ---- 3. 模型权重（国内镜像默认；失败如实降级，不阻断）----------------------
  export PANOPTES_MIRROR="$MIRROR"
  export HF_ENDPOINT="$HF_BASE"
  if [ "$NO_MODELS" = 1 ]; then
    bi "跳过权重下载（--no-models）" "Skipping weight downloads (--no-models)"
  else
    bi "拉取 YOLOX-S ONNX（~35MB，sha256 门；许可状态=待审查，见脚本头部）" \
       "Fetching YOLOX-S ONNX (~35MB, sha256 gate; license=pending review, see script header)"
    if ! bash "$ROOT/scripts/fetch_smallmodel.sh"; then
      bi "⚠️ 小模型权重下载失败：平台仍可启动，检测/测量能力将如实标注不可用；可稍后重试 bash scripts/fetch_smallmodel.sh" \
         "⚠️ Small-model download failed: platform still starts; detection/measurement honestly marked unavailable; retry later with bash scripts/fetch_smallmodel.sh"
    fi
    if [ "$MODE" = full ]; then
      bi "拉取 EmbeddingGemma-2（~1.5GB，Apache-2.0，hf-mirror 默认）——语义检索需要" \
         "Fetching EmbeddingGemma-2 (~1.5GB, Apache-2.0, hf-mirror default) — needed for semantic search"
      if ! bash "$ROOT/scripts/fetch_embedding_model.sh"; then
        bi "⚠️ EmbeddingGemma-2 下载失败：语义检索将如实降级为词法检索；可稍后重试 bash scripts/fetch_embedding_model.sh" \
           "⚠️ EmbeddingGemma-2 download failed: semantic search honestly degrades to lexical; retry later with bash scripts/fetch_embedding_model.sh"
      fi
    fi
  fi

  # ---- 4. 首次启动的一次性管理员口令（宪法 VIII：不持久化、只展示一次）-------
  local ADMIN_PW=""
  if [ -z "${PANOPTES_ADMIN_PASSWORD:-}" ] && [ ! -f "${PANOPTES_VAR_DIR:-$ROOT/var}/platform.db" ]; then
    ADMIN_PW="$("$PY" -c 'import secrets; print(secrets.token_urlsafe(12))')"
    export PANOPTES_ADMIN_PASSWORD="$ADMIN_PW"
  fi

  if [ "$SETUP_ONLY" = 1 ]; then
    log "✔ 安装完成 / setup complete"
    bi "启动：.venv/bin/python -m panoptes.platform serve --port $PORT" \
       "Start: .venv/bin/python -m panoptes.platform serve --port $PORT"
    if [ -n "$ADMIN_PW" ]; then
      bi "首次启动将创建管理员 jamespang，随机口令（只展示一次，请自行保存）：$ADMIN_PW" \
         "First start creates admin 'jamespang' with a random password (shown once, save it yourself): $ADMIN_PW"
    fi
    exit 0
  fi

  # ---- 5. 启动并验证就绪 -----------------------------------------------------
  if qs_port_in_use "$PORT"; then
    die 1 "端口 $PORT 已被占用：换端口（--port N）或先停掉占用进程" \
          "Port $PORT already in use: pick another (--port N) or stop the occupying process"
  fi
  bi "启动平台：http://127.0.0.1:$PORT/web/index.html（Ctrl+C 停止）" \
     "Starting platform: http://127.0.0.1:$PORT/web/index.html (Ctrl+C to stop)"
  cd "$ROOT"
  "$PY" -m panoptes.platform serve --host 127.0.0.1 --port "$PORT" &
  local SERVER_PID=$! READY=0 _
  trap 'kill "$SERVER_PID" 2>/dev/null || true' INT TERM

  for _ in $(seq 1 90); do
    if "$PY" - "$PORT" <<'PY' >/dev/null 2>&1
import sys, urllib.request
r = urllib.request.urlopen(f"http://127.0.0.1:{sys.argv[1]}/api/health", timeout=2)
sys.exit(0 if r.status == 200 else 1)
PY
    then READY=1; break; fi
    if ! kill -0 "$SERVER_PID" 2>/dev/null; then break; fi
    sleep 1
  done

  if [ "$READY" != 1 ]; then
    kill "$SERVER_PID" 2>/dev/null || true
    die 1 "平台未在 90s 内就绪（日志见上方输出）：请检查端口/依赖后重跑" \
          "Platform not ready within 90s (see logs above): check port/deps and re-run"
  fi

  log "✔ 平台已就绪 / platform is ready"
  bi "控制台：http://127.0.0.1:$PORT/web/index.html" "Console: http://127.0.0.1:$PORT/web/index.html"
  if [ -n "$ADMIN_PW" ]; then
    bi "管理员账号：jamespang　随机口令（只展示一次，请立即保存）：$ADMIN_PW" \
       "Admin account: jamespang  random password (shown ONCE, save it now): $ADMIN_PW"
  else
    bi "使用已有管理员账号登录（口令不在此展示；重置：.venv/bin/python -m panoptes.platform reset-password <账号> <新口令>）" \
       "Log in with your existing admin account (password not shown here; reset: .venv/bin/python -m panoptes.platform reset-password <user> <new>)"
  fi
  bi "下一步：在控制台「模型与接入」配置模型网关 URL + API Key（运行时加密入库，绝不写进代码/日志）" \
     "Next: configure the model gateway URL + API key in the console 'Models & Access' (encrypted at runtime, never in code/logs)"
  [ "$FFMPEG_OK" = 1 ] || bi "⚠️ ffmpeg 仍缺失：上传/分析不可用（安装指引见上方）" "⚠️ ffmpeg still missing: upload/analysis unavailable (see guidance above)"
  bi "数据在 var/（gitignore）；生产部署：bash scripts/install.sh（compose）；镜像开关与排障：deploy/installer/local-dev.md" \
     "Data lives in var/ (gitignored); production: bash scripts/install.sh (compose); mirror switches & troubleshooting: deploy/installer/local-dev.md"

  wait "$SERVER_PID"
}

# 被 source 时不执行 main（供单测注入 mock 后逐函数验证，同 install.sh 口径）。
# Sourcing does not run main (unit tests source it and call pure helpers), same as install.sh.
if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  main "$@"
fi
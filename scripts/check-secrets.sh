#!/usr/bin/env bash
# 密钥字面量扫描（宪法 Principle VIII / SC-011）。
#
# 目标：仓库里不能出现"看起来像真凭证"的字面量。它不判断凭证是否有效，
# 只做**可执行的最低门槛**：任何命中都必须由人解释，或者写进明确允许的示例/夹具。
#
# 允许的例外（由人显式标注，不是按文件名一刀切）：
#   - 行内含 fake / dummy / example / placeholder / 测试占位 字样
#   - `.env.example`、`*.md` 中的 <占位符> 形式
# 其余一律非 0。
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT" || exit 2

EXCLUDES=(
  --exclude=.env
  --exclude-dir=.git
  --exclude-dir=.venv
  --exclude-dir=node_modules
  --exclude-dir=__pycache__
  --exclude-dir=var
  --exclude-dir=.pytest_cache
  --exclude-dir=.eval-cache
  --exclude-dir=.eval-cache-demo
  --exclude-dir=references
  --exclude-dir=dist
  --exclude-dir=build
)

PATTERNS=(
  'pk_[A-Za-z0-9_-]{20,}'
  'sk-[A-Za-z0-9]{20,}'
  'AKIA[0-9A-Z]{16}'
  'BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY'
  'secret_key[[:space:]]*=[[:space:]]*["'"'"'][A-Za-z0-9/+_-]{8,}'
)

ALLOW_RE='fake|dummy|example|placeholder|占位|REPLACE|CHANGEME|xxxxxxxx'

hits=0
for pat in "${PATTERNS[@]}"; do
  while IFS= read -r line; do
    [ -z "$line" ] && continue
    if printf '%s\n' "$line" | grep -Eqi "$ALLOW_RE"; then
      continue
    fi
    # `.env.example` 里的 <...> 占位符不是秘密
    if printf '%s\n' "$line" | grep -Eq '<[^>]+>'; then
      continue
    fi
    printf '✘ %s\n' "$line"
    hits=$((hits + 1))
  done < <(grep -rInE "${EXCLUDES[@]}" --binary-files=without-match "$pat" . 2>/dev/null)
done

if [ "$hits" -gt 0 ]; then
  echo "✘ 发现 $hits 处疑似密钥字面量。请改为环境变量/占位符，或在同一行标注 fake/example。" >&2
  exit 1
fi

echo "✔ 密钥扫描通过：0 命中"
exit 0

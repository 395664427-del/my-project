#!/usr/bin/env bash
# 030 流程图验证脚本：结构 / 体积 / 中文 / mermaid 错误文本 / 逐图重渲染退出码
#
# 用法：bash specs/030-scenario-playbook/design/flows/verify.sh
# 退出码 0 表示全部通过；任何一项 FAIL 都以非 0 退出。
#
# 两个口径说明：
# 1) `grep -c "<text"` 按“包含 <text 的行数”计，mermaid 输出常压成一行；
#    因此这里同时给出按出现次数统计（grep -o | wc -l），两者都必须 > 0。
# 2) “无 error 文本”不能直接 grep 字节：mermaid 每条 SVG 都会注入一整段
#    未使用的 `.error-icon / .error-text` CSS 规则。这里只查
#    (a) 可见文本（<text> 与 <foreignObject> 内）是否含 error / Syntax error / Parse error；
#    (b) 是否真的渲染出 class="error-icon|error-text" 的元素（mermaid 失败时才有）。

set -uo pipefail

FLOWS_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$FLOWS_DIR"

CONFIG="mermaid-config.json"
CSS="archify-light.css"
PPTR="puppeteer-config.json"
BG="#F6F7FA"

FAIL=0
pass() { printf 'PASS  %s\n' "$1"; }
fail() { printf 'FAIL  %s\n' "$1"; FAIL=$((FAIL + 1)); }

echo "### 0. 文件计数"
mmd_n=$(ls -1 ./*.mmd 2>/dev/null | wc -l | tr -d ' ')
svg_n=$(ls -1 ./*.svg 2>/dev/null | wc -l | tr -d ' ')
png_n=$(ls -1 ./*.png 2>/dev/null | wc -l | tr -d ' ')
[ "$mmd_n" = "13" ] && pass "mmd 数量 = 13" || fail "mmd 数量 = $mmd_n（期望 13）"
[ "$svg_n" = "13" ] && pass "svg 数量 = 13" || fail "svg 数量 = $svg_n（期望 13）"
[ "$png_n" = "13" ] && pass "png 数量 = 13" || fail "png 数量 = $png_n（期望 13）"

echo
echo "### 1. 逐图结构检查（体积 / <text> / 中文 / 错误文本）"
for mmd in ./*.mmd; do
  base="${mmd%.mmd}"
  name="$(basename "$base")"
  svg="${base}.svg"
  png="${base}.png"

  if [ ! -f "$svg" ]; then fail "$name: 缺 svg"; continue; fi
  if [ ! -f "$png" ]; then fail "$name: 缺 png"; continue; fi

  size=$(wc -c < "$svg" | tr -d ' ')
  [ "$size" -gt 5120 ] && pass "$name.svg 体积 ${size}B > 5KB" || fail "$name.svg 体积 ${size}B ≤ 5KB"

  text_lines=$(grep -c "<text" "$svg" 2>/dev/null || true)
  text_hits=$(grep -o "<text" "$svg" | wc -l | tr -d ' ')
  [ "${text_lines:-0}" -gt 0 ] && [ "$text_hits" -gt 0 ] \
    && pass "$name.svg <text> 行=${text_lines} 出现=${text_hits}" \
    || fail "$name.svg 无 <text> 元素"

  cjk=$(python3 - "$svg" <<'PY'
import re, sys
s = open(sys.argv[1], encoding="utf-8", errors="replace").read()
print(len(re.findall(r"[\u4e00-\u9fff]", s)))
PY
)
  [ "${cjk:-0}" -gt 0 ] && pass "$name.svg 中文字符 ${cjk} 个" || fail "$name.svg 无中文"

  bad=$(python3 - "$svg" <<'PY'
import re, sys
s = open(sys.argv[1], encoding="utf-8", errors="replace").read()
visible = "\n".join(re.findall(r"<text[^>]*>(.*?)</text>", s, re.S))
visible += "\n".join(re.findall(r"<foreignObject.*?</foreignObject>", s, re.S))
plain = re.sub(r"<[^>]+>", " ", visible)
hits = []
for pat in (r"Syntax error", r"Parse error", r"\berror\b"):
    if re.search(pat, plain, re.I):
        hits.append("可见文本:" + pat)
if re.search(r'class="error-(icon|text)"', s):
    hits.append("error 元素")
print(",".join(hits))
PY
)
  [ -z "$bad" ] && pass "$name.svg 无错误文本（仅 mermaid 模板 CSS 含 .error-icon）" \
    || fail "$name.svg 命中错误文本特征：$bad"
done

echo
echo "### 2. 逐图 mmdc 重渲染（退出码必须为 0）"
tmpdir="$(mktemp -d)"
for mmd in ./*.mmd; do
  base="${mmd%.mmd}"
  name="$(basename "$base")"
  if mmdc -i "$mmd" -o "$tmpdir/${name}.svg" -c "$CONFIG" -C "$CSS" -p "$PPTR" -b "$BG" >/dev/null 2>&1; then
    pass "$name mmdc 退出码 0（svg）"
  else
    fail "$name mmdc 渲染失败"
  fi
  if mmdc -i "$mmd" -o "$tmpdir/${name}.png" -c "$CONFIG" -C "$CSS" -p "$PPTR" -b "$BG" -w 2400 -s 2 >/dev/null 2>&1; then
    pass "$name mmdc 退出码 0（png）"
  else
    fail "$name mmdc PNG 渲染失败"
  fi
done
rm -rf "$tmpdir"

echo
echo "### 3. PNG / SVG 尺寸"
python3 - <<'PY'
import glob, struct

def png_size(path):
    with open(path, "rb") as f:
        head = f.read(24)
    if head[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    return struct.unpack(">II", head[16:24])

for p in sorted(glob.glob("*.png")):
    w, h = png_size(p)
    print(f"{p}: {w}x{h}")
PY

echo
echo "### 4. flows.html 自包含检查（内联 SVG / 零外链）"
HTML="../flows.html"
if [ -f "$HTML" ]; then
  svg_inline=$(grep -o "<svg" "$HTML" | wc -l | tr -d ' ')
  [ "$svg_inline" = "13" ] && pass "flows.html 内联 <svg> 数 = 13" || fail "flows.html 内联 <svg> 数 = $svg_inline（期望 13）"
  ext=$(grep -oE "https?://[^\"' )<]+" "$HTML" | grep -vE "w3\.org|github\.com/tt-a1i/archify" || true)
  [ -z "$ext" ] && pass "flows.html 无外部资源 URL" || fail "flows.html 存在外链：$ext"
  script_src=$(grep -oiE "<script[^>]+src=" "$HTML" || true)
  [ -z "$script_src" ] && pass "flows.html 无外部脚本" || fail "flows.html 引用外部脚本"
else
  fail "缺 design/flows.html"
fi

echo
if [ "$FAIL" -eq 0 ]; then
  echo "RESULT: ALL PASS"
  exit 0
else
  echo "RESULT: ${FAIL} FAIL"
  exit 1
fi

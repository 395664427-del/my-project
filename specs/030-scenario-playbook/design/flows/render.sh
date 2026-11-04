#!/usr/bin/env bash
# 030 流程图重渲染脚本：13 张图各出 .svg + .png
#
# 用法：bash specs/030-scenario-playbook/design/flows/render.sh
# 依赖：mermaid CLI（mmdc 11.16.0）与一个可用的 Chromium。
#
# 本机说明（诚实记录）：mmdc 自带 puppeteer 缓存里没有 chrome-headless-shell，
# 因此用 -p puppeteer-config.json 指向本机已安装的 Google Chrome；
# 换机器时改 puppeteer-config.json 的 executablePath，或先跑
# `npx puppeteer browsers install chrome-headless-shell` 后去掉 -p。
# -c / -C / -b / -w / -s 与任务约定的命令一致。

set -euo pipefail

FLOWS_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$FLOWS_DIR"

CONFIG="mermaid-config.json"
CSS="archify-light.css"
PPTR="puppeteer-config.json"
BG="#F6F7FA"

for mmd in *.mmd; do
  base="${mmd%.mmd}"
  echo "==> ${base}"
  mmdc -i "$mmd" -o "${base}.svg" -c "$CONFIG" -C "$CSS" -p "$PPTR" -b "$BG"
  mmdc -i "$mmd" -o "${base}.png" -c "$CONFIG" -C "$CSS" -p "$PPTR" -b "$BG" -w 2400 -s 2
done

echo "done: $(ls -1 *.svg | wc -l | tr -d ' ') svg / $(ls -1 *.png | wc -l | tr -d ' ') png"

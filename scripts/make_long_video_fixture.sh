#!/usr/bin/env bash
# 032 长视频测试夹具生成器（T008）
#
# **这不是证据素材**。它只用来验证"2 小时视频会不会把账本撑爆、时间基准对不对、
# 作业能不能续跑"，画面内容是合成的色块与时间码。任何准确率/召回结论都不许
# 拿它当依据（宪法 V / 项目长期纪律）。
#
# 用法：
#   scripts/make_long_video_fixture.sh --out var/fixtures/long_20m.mp4
#   scripts/make_long_video_fixture.sh --duration 7200 --size 640x360 --fps 10
#
# 为什么带 drawtext 时间码：证据指针一旦错位（帧号 ↔ 秒），肉眼只能靠读画面上的
# 时间码才能发现。合成夹具在这里比真实素材更好用。

set -euo pipefail

OUT="var/fixtures/long_20m.mp4"
DURATION=1200
SIZE="640x360"
FPS=10
FORCE=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --out) OUT="${2:?--out 需要路径}"; shift 2 ;;
    --duration) DURATION="${2:?--duration 需要秒数}"; shift 2 ;;
    --size) SIZE="${2:?--size 需要 WxH}"; shift 2 ;;
    --fps) FPS="${2:?--fps 需要整数}"; shift 2 ;;
    --force) FORCE=1; shift ;;
    -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
    *) echo "未知参数: $1" >&2; exit 2 ;;
  esac
done

command -v ffmpeg >/dev/null 2>&1 || { echo "需要 ffmpeg（brew install ffmpeg）" >&2; exit 2; }

if [[ -f "$OUT" && "$FORCE" -eq 0 ]]; then
  echo "已存在，跳过（加 --force 覆盖）: ${OUT}" >&2
  exit 0
fi

mkdir -p "$(dirname "$OUT")"

# 画面：移动色块（制造帧差，让运动信号有东西可看）+ 左上角时间码（校验时间基准）。
# 时间码依赖 drawtext 滤镜（libfreetype）；缺这个编译选项时自动降级为不带时间码，
# 并明确告知——不静默省略，否则排查时间基准时会误判。
VF=""
if ffmpeg -hide_banner -filters 2>/dev/null | grep -q " drawtext "; then
  VF="drawtext=text='%{pts\\:hms}':x=8:y=8:fontsize=18:fontcolor=white:box=1:boxcolor=black@0.5"
else
  echo "提示：当前 ffmpeg 未编入 drawtext，夹具不含时间码（不影响结构验证）" >&2
fi

# 编码：crf 34 + 低帧率，保证 2 小时也能塞进几十 MB，便于本机反复跑。
if [[ -n "$VF" ]]; then
  ffmpeg -hide_banner -loglevel error -y \
    -f lavfi -i "testsrc2=size=${SIZE}:rate=${FPS}" \
    -t "$DURATION" -vf "$VF" \
    -c:v libx264 -preset veryfast -crf 34 -pix_fmt yuv420p -g $((FPS * 5)) \
    -movflags +faststart "$OUT"
else
  ffmpeg -hide_banner -loglevel error -y \
    -f lavfi -i "testsrc2=size=${SIZE}:rate=${FPS}" \
    -t "$DURATION" \
    -c:v libx264 -preset veryfast -crf 34 -pix_fmt yuv420p -g $((FPS * 5)) \
    -movflags +faststart "$OUT"
fi

BYTES=$(wc -c < "$OUT" | tr -d ' ')
echo "已生成 ${OUT}（${DURATION}s / ${SIZE} / ${FPS}fps / ${BYTES} bytes）"
echo "提醒：这是结构夹具，不是证据素材；不得用于任何准确率结论。"

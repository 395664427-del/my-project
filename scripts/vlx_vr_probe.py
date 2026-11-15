"""VLX-VR 对照探针（需要 OM_API_KEY；不要把 key 写进仓库/聊天）。

OmAI 文档：POST {OM_API_ENDPOINT}/os/v2/chat/completions，OpenAI 风格 messages，
视频只接受公网 `video_url.url`，SSE 返回 reasoning_content + content。

用法：
    OM_API_KEY=... OM_API_ENDPOINT=https://api.om-agent.cn \
      .venv/bin/python scripts/vlx_vr_probe.py --video-url https://.../clip.mp4 \
        --question "这段视频里发生了什么？"

这只是**对照参考**：把同一视频/同一问题交给 VLX-VR，保存原始回答；不参与本仓库
的评分，也不把厂商输出当事实。
"""

from __future__ import annotations

import argparse
import json
import os
import time
import urllib.request
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description="VLX-VR 单题探针")
    parser.add_argument("--video-url", required=True)
    parser.add_argument("--question", required=True)
    parser.add_argument("--out", default="")
    parser.add_argument("--timeout", type=float, default=300.0)
    args = parser.parse_args()
    key = os.environ.get("OM_API_KEY", "").strip()
    endpoint = os.environ.get("OM_API_ENDPOINT", "").strip().rstrip("/")
    if not key or not endpoint:
        print("missing OM_API_KEY / OM_API_ENDPOINT (set them in the environment)")
        return 2
    body = json.dumps({
        "model": "vlx-vr",
        "messages": [{
            "role": "user",
            "content": [
                {"type": "video_url", "video_url": {"url": args.video_url}},
                {"type": "text", "text": args.question},
            ],
        }],
        "thinking": True,
        "reasoning_effort": "medium",
        "stream": True,
    }).encode("utf-8")
    request = urllib.request.Request(
        f"{endpoint}/os/v2/chat/completions", data=body,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                 "Accept": "text/event-stream"})
    started = time.time()
    reasoning: list[str] = []
    answer: list[str] = []
    with urllib.request.urlopen(request, timeout=args.timeout) as response:
        for raw in response:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                break
            try:
                chunk = json.loads(payload)
            except ValueError:
                continue
            delta = (chunk.get("choices") or [{}])[0].get("delta") or {}
            if delta.get("reasoning_content"):
                reasoning.append(str(delta["reasoning_content"]))
            if delta.get("content"):
                answer.append(str(delta["content"]))
    result = {"video_url": args.video_url, "question": args.question,
              "elapsed_s": round(time.time() - started, 1),
              "reasoning": "".join(reasoning), "answer": "".join(answer)}
    if args.out:
        Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=2),
                                  encoding="utf-8")
    print(json.dumps({"elapsed_s": result["elapsed_s"],
                      "answer": result["answer"][:2000],
                      "reasoning_chars": len(result["reasoning"])},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

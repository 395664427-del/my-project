"""集成测试夹具：合成视频 + 桩模型客户端。

**为什么用桩客户端**：管线端到端验证不应消耗真实 token——那既不可重复，
也会在没有明确授权时产生费用。桩客户端按提示词类型返回**录制形态的响应**，
覆盖结构化 JSON、两行判定、截断、解析失败等分支。
真实模型的效果验证（种子集回归）是独立步骤，见 `eval/harness/`。

合成视频用 ffmpeg 的 `testsrc`/`drawbox` 生成，内容完全确定：
- 画面右侧有一个方块在指定时刻从静止开始向右移动后骤停（制造"冲击型转折"），
  使 L4 的位移/间隙测量有真实可测的信号，而不是靠桩数据伪造。
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

FIXTURE_DURATION_S = 12.0
FIXTURE_FPS = 20
FIXTURE_SIZE = "320x240"


@pytest.fixture(scope="session")
def synthetic_video(tmp_path_factory) -> str:
    """合成一段 12s 的确定性测试视频（方块先静止、6s 后右移、8s 后骤停）。

    刻意**不用 `drawtext`**：homebrew 版 ffmpeg 常因缺 libfreetype 而没有该滤镜
    （本机实测 `No such filter: 'drawtext'`）。帧内时间戳在管线里由 PIL 烧录
    （见 `media/frames.py`），不依赖 ffmpeg 滤镜，正是为了避开这类环境差异。
    """
    out = tmp_path_factory.mktemp("fixtures") / "synthetic_traffic.mp4"
    x_expr = "if(lt(t,6),40,if(lt(t,8),40+(t-6)*60,160))"
    vf = (
        f"color=c=0x202020:s={FIXTURE_SIZE}:r={FIXTURE_FPS}:d={FIXTURE_DURATION_S},"
        f"drawbox=x=20:y=100:w=60:h=50:color=0x909090:t=fill,"
        f"drawbox=x='{x_expr}':y=60:w=70:h=60:color=0xf0f0f0:t=fill"
    )
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-f", "lavfi", "-i", vf,
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-g", "20", str(out),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        pytest.skip(f"ffmpeg 无法生成合成视频：{proc.stderr[:200]}")
    return str(out)


class StubLLMClient:
    """桩模型客户端：接口与 `LLMClient` 一致，但不发起网络请求。

    行为按提示词内容分派：
    - 含"快速审核员"（V-sweep 两行判定）→ 返回"有异常"（或 `always_miss` 时"无异常"）；
    - 含"聚焦审问"（V-gap 结构化）→ 返回 contact + 锚定实体；
    - 含"过程审核员"（V-track）→ 返回 biography + contact；
    - 其它 → 返回 normal。

    `always_miss=True` 的用途：**阴性对照/假阳率基线**那条路径只有在"存在未命中窗"
    时才走得到（宪法 Principle VI）。默认行为是全判有异常，于是"没有未命中窗"→
    没有阴性对照→基线缺失，这条路径永远测不到。用这个变体把它测起来。
    """

    def __init__(
        self, *, hit_center_s: float = 7.0, truncated_every: int = 0, always_miss: bool = False
    ):
        self.hit_center_s = hit_center_s
        self.truncated_every = truncated_every
        self.always_miss = always_miss
        self.calls: list[dict] = []
        self.concurrency_seen: list[int] = []
        self.max_concurrent = 0
        self._inflight = 0

    # -- 与真实客户端一致的接口 -------------------------------------------
    #: 网关身份：真实客户端按 base_url 取哈希；桩固定一个值。
    #: 缓存键含它（避免同名模型跨网关复用），所以桩必须也有——否则管线会在取缓存键时抛异常。
    gateway_id = "stub-gateway"

    def check_payload(self, n_frames: int) -> None:
        if n_frames > 45:
            from panoptes.llm.client import PayloadLimitError

            raise PayloadLimitError(f"帧数 {n_frames} 超限")

    def call_vision(self, b64_frames, prompt, *, model, max_tokens=300, timeout=None,
                    disable_thinking=True, temperature=0.0):
        from panoptes.llm.client import LLMResult

        self._inflight += 1
        self.max_concurrent = max(self.max_concurrent, self._inflight)
        try:
            idx = len(self.calls)
            self.calls.append(
                {"model": model, "n_frames": len(b64_frames), "max_tokens": max_tokens,
                 "prompt_head": prompt[:60]}
            )
            if self.truncated_every and idx % self.truncated_every == 0:
                return LLMResult(
                    text="画面中出现", latency_s=0.05, input_tokens=1200,
                    output_tokens=max_tokens, model=model, truncated=True,
                )
            text = self._text_for(prompt)
            return LLMResult(
                text=text,
                latency_s=0.05,
                input_tokens=900 + 40 * len(b64_frames),
                output_tokens=60,
                model=model,
            )
        finally:
            self._inflight -= 1

    # -- 响应构造 ---------------------------------------------------------
    def _text_for(self, prompt: str) -> str:
        """按提示词要求的**输出字段**分派，而不是按开场白分派。

        按开场白匹配很脆：提示词里用了粗体标记（"过程**审核员"），
        字符串包含判断会静默失配并落到默认分支。字段名（biography / dynamics）
        在提示词里是稳定出现的契约。
        """
        if '"biography"' in prompt:
            if self.always_miss:
                return (
                    '{"biography": "画面右侧的浅色车辆全程匀速右移，未与其他目标接近",'
                    ' "verdict": "normal", "artifact_suspected": false,'
                    ' "entities": [], "confidence": 0.6}'
                )
            return (
                '{"biography": "画面右侧的浅色车辆在前半段静止，6 秒后向右移动，'
                '约 8 秒时骤停并保持静止；运动方向全程一致，未出现往复或倒车",'
                ' "verdict": "contact", "artifact_suspected": false,'
                ' "entities": [{"role": "目标1", "desc": "画面右中的白色轿车"},'
                ' {"role": "目标2", "desc": "画面左下的深灰色轿车"}],'
                ' "confidence": 0.78}'
            )
        if '"dynamics"' in prompt:
            if self.always_miss:
                return (
                    '{"dynamics": "两目标保持各自车道直行，间距全程稳定，未出现贴近",'
                    ' "verdict": "normal", "entities": [], "confidence": 0.6}'
                )
            return (
                '{"dynamics": "两目标间距持续缩小，末段贴近并出现停顿，随后间距归零",'
                ' "verdict": "contact",'
                ' "entities": [{"role": "目标1", "desc": "画面右中的白色轿车"},'
                ' {"role": "目标2", "desc": "画面左下的深灰色轿车"}],'
                ' "confidence": 0.74}'
            )
        if "判定：有异常" in prompt or "快速" in prompt:
            if self.always_miss:
                return "画面右侧车辆匀速通过，全程无异常\nt=6s 判定：无异常"
            return "画面右侧车辆发生异常运动与停顿\nt=6s 判定：有异常"
        return '{"verdict": "normal", "confidence": 0.6}'


class NoMeasurementEnv:
    """上下文管理器：临时让 L4 模块不可用，验证"无测量 → 只能疑似"的门禁。"""

    def __enter__(self):
        import panoptes.pipeline.p4_measure as p4

        self._orig = p4._l4_modules
        p4._l4_modules = lambda: None
        return self

    def __exit__(self, *exc):
        import panoptes.pipeline.p4_measure as p4

        p4._l4_modules = self._orig
        return False

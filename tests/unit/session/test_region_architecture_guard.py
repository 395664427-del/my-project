"""055 T007：区域多路联合勘查架构守卫（宪法 X）。

断言 055 的新能力以工具/策略/知识进入，不引入第二执行循环/权威 Writer/RunStore/Planner，
分发冻结符号不变；区域融合归约器零模型调用。所有断言只读，不改生产源码或基线。
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module  # dataclass on Python 3.13 requires registration
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def gate():
    return _load("arch_guard_055", REPO / "scripts" / "check_session_architecture.py")


def test_dispatch_frozen_symbols_unchanged():
    """055 不得触碰 core.handle_turn / loop.dispatch / intent_rules 冻结符号。"""
    df = _load("dispatch_fp_055", REPO / "scripts" / "dispatch_fingerprint.py")
    assert df.main(["--check"]) == 0


def test_architecture_no_unreviewed_growth(gate):
    """055 接线不得新增第二 Writer/RunStore/Planner（count_growth=0）。"""
    assert gate.main(["--check", "--tree", "WORKTREE"]) == 0


def test_region_fusion_reducer_zero_model_calls():
    """区域融合归约器是确定性平台组件，禁模型调用（FR-020）。"""
    fusion = REPO / "src" / "panoptes" / "agent" / "session" / "region_fusion.py"
    if not fusion.exists():
        pytest.skip("region_fusion.py 尚未实现（US5 impl-fusion）")
    src = fusion.read_text(encoding="utf-8")
    banned_imports = (
        "from ..llm",
        "from panoptes.llm",
        "import llm",
        "LLMClient(",
        "model_gateway",
        "chat_completion(",
    )
    for token in banned_imports:
        assert token not in src, f"融合归约器必须零模型调用，发现 {token!r}"


def test_source_spec_helper_is_pure_mapping():
    """T006 元数据助手是纯映射：未知偏移绝不写 0，缺 capture_time 不伪造墙钟。"""
    from panoptes.agent.session.multisource import source_specs_from_videos

    specs = source_specs_from_videos([{"id": "v_unknown"}])
    assert len(specs) == 1
    spec = specs[0]
    assert spec.camera_id == "v_unknown"  # 兜底 video_id，NonEmptyStr
    assert spec.clock_offset_s is None  # 无标定⇒未知，绝不写 0
    assert spec.media_start_wall_time is None  # 缺 capture_time⇒不伪造
    assert spec.timebase_version == "legacy-unverified"  # honest 声明

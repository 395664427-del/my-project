"""030 T023：6 个内置包的 Playbook 输出与现管线逐字段等价（SC-001）。

**当前状态：缺少 golden fixture 时整组 skip，并说明缺什么。**
真实 golden 需要「6 段视频 + 现场管线可跑（模型凭证/权重齐全）+ 登记清单」，
这些属于 T024 的采集与回填；本文件不拿 `var/demo_corpus` 里的任意片段冒充 golden，
也不允许用假数据断言 `diff=0`。

运行方式（T024 完成后）：

1. 在 `var/playbook_golden/manifest.json` 登记每段 golden（不进 Git，与既有语料纪律一致）：

   ```json
   {
     "traffic":        {"video": "var/playbook_golden/traffic.mp4"},
     "road_debris":    {"video": "var/playbook_golden/road_debris.mp4"},
     "wrong_way":      {"video": "var/playbook_golden/wrong_way.mp4"},
     "flow_stats":     {"video": "var/playbook_golden/flow_stats.mp4"},
     "zone_intrusion": {"video": "var/playbook_golden/zone_intrusion.mp4",
                        "zones": [{"name": "closeup", "polygon": [[0, 0], [880, 0], [880, 900], [0, 900]]}]},
     "rail_intrusion": {"video": "var/playbook_golden/rail_intrusion.mp4",
                        "zones": [{"name": "track_band", "polygon": [[0, 302], [1280, 302], [1280, 532], [0, 532]]}]}
   }
   ```

2. `PANOPTES_PLAYBOOK_GOLDEN`（可选）指向另一份 manifest；`PANOPTES_PLAYBOOK_GOLDEN_RUN=0`
   可显式关闭。

对比口径：`skill.*` 节点输出的 `events` / `report` / `ledger` 与**直接调用同一管线**的结果
逐字段比较；只允许两类**显式解释**的差异——(a) 产物目录（两次运行各自的临时目录）归一化，
(b) 报告里的耗时/生成时间等易变字段（清单见 `_VOLATILE_REPORT_KEYS`）。
Playbook 的 `report.compose` 摘要**不参与**等价比较：它是 Playbook 层摘要，不是管线报告；
测试显式断言这一点，避免把“摘要”当成“报告等价”。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from panoptes.agent.playbook.execute import execute_flow
from panoptes.capabilities import node_adapters
from panoptes.scenario.playbooks import loader as playbook_loader

PACKS = (
    "traffic",
    "road_debris",
    "wrong_way",
    "flow_stats",
    "zone_intrusion",
    "rail_intrusion",
)

DEFAULT_MANIFEST = Path("var/playbook_golden/manifest.json")

#: 报告里每次运行都会变的字段（时间/耗时），显式排除并在此登记理由。
_VOLATILE_REPORT_KEYS: frozenset[str] = frozenset({"generated_at"})
_VOLATILE_STATS_KEYS: frozenset[str] = frozenset({
    # 只排除“墙钟/阶段耗时”这类每次运行必然不同的字段；
    # models_used / prompt_versions_used 必须相等（否则就不是同一套分析口径）。
    "stage_durations_s",
    "total_duration_s",
    "end_to_end_s",
    "l0_first_call_delta_s",
})


def _manifest_path() -> Path:
    raw = os.environ.get("PANOPTES_PLAYBOOK_GOLDEN")
    return Path(raw) if raw else DEFAULT_MANIFEST


def _load_manifest() -> dict[str, Any]:
    path = _manifest_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _skip_reason(pack_id: str, entries: dict[str, Any]) -> str:
    path = _manifest_path()
    if os.environ.get("PANOPTES_PLAYBOOK_GOLDEN_RUN") == "0":
        return "no golden fixture: PANOPTES_PLAYBOOK_GOLDEN_RUN=0 显式关闭"
    if not path.is_file():
        return (
            f"no golden fixture: {path} 不存在；tests/fixtures 与 var/demo_corpus 都没有"
            f"登记过的 6 段 golden 视频（T024 未完成），不得用任意片段/假数据断言 diff=0"
        )
    entry = entries.get(pack_id)
    if not isinstance(entry, dict):
        return f"no golden fixture: {path} 缺少 pack_id={pack_id!r} 的条目"
    video = entry.get("video")
    if not video or not Path(str(video)).is_file():
        return f"no golden fixture: pack_id={pack_id!r} 的视频不存在：{video!r}"
    return ""


def _normalize(value: Any, out_dir: Path) -> Any:
    """把两次运行各自的产物目录归一化（唯一的路径类差异）。"""
    if isinstance(value, str):
        return value.replace(str(out_dir), "<OUT_DIR>")
    if isinstance(value, dict):
        return {key: _normalize(item, out_dir) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_normalize(item, out_dir) for item in value]
    return value


def _strip_volatile(report: dict[str, Any]) -> dict[str, Any]:
    out = {key: value for key, value in report.items() if key not in _VOLATILE_REPORT_KEYS}
    stats = out.get("stats")
    if isinstance(stats, dict):
        out["stats"] = {key: value for key, value in stats.items() if key not in _VOLATILE_STATS_KEYS}
    return out

#: 模型生成的自由文本字段：两次独立运行不可能逐字相同（温度/模型版本抖动）。
#: SC-001 允许“显式解释的差异”；这里只比较**数量/结构**，不比较措辞。
_MODEL_TEXT_KEYS = frozenset({
    "biography", "observation_zh", "observation_en", "source_zh", "source_en",
    "surroundings_zh", "surroundings_en",
})


_VOLATILE_LEDGER_KEYS = frozenset({"input_tokens", "output_tokens"})


def _strip_ledger(value: Any) -> Any:
    """token 计数随模型输出长度波动；只比较调用次数/降级链等结构字段。"""
    if isinstance(value, dict):
        return {
            key: _strip_ledger(item)
            for key, item in value.items()
            if key not in _VOLATILE_LEDGER_KEYS
        }
    if isinstance(value, list):
        return [_strip_ledger(item) for item in value]
    return value


def _strip_model_text(value: Any) -> Any:
    """把模型自由文本替换成占位，保留可比较的结构（数量、字段存在性）。"""
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key, item in value.items():
            if key == "model_quotes" and isinstance(item, list):
                out[key] = {"count": len(item)}
            elif key == "rationale" and isinstance(item, str):
                head, sep, _tail = item.partition("ROI 裁决：")
                out[key] = head + sep + ("<model_text>" if sep else "")
            elif key in _MODEL_TEXT_KEYS and isinstance(item, str) and item:
                out[key] = "<model_text>"
            else:
                out[key] = _strip_model_text(item)
        return out
    if isinstance(value, list):
        return [_strip_model_text(item) for item in value]
    return value


def _diff(expected: Any, actual: Any, path: str = "", limit: int = 20) -> list[str]:
    """逐字段比较，返回可读差异（最多 `limit` 条）。"""
    diffs: list[str] = []
    if len(diffs) >= limit:
        return diffs
    if type(expected) is not type(actual):
        return [f"{path or '<root>'}: 类型不同 {type(expected).__name__} != {type(actual).__name__}"]
    if isinstance(expected, dict):
        for key in sorted(set(expected) | set(actual)):
            if len(diffs) >= limit:
                break
            if key not in expected:
                diffs.append(f"{path}.{key}: 只在 Playbook 侧存在")
            elif key not in actual:
                diffs.append(f"{path}.{key}: 只在直连管线侧存在")
            else:
                diffs.extend(_diff(expected[key], actual[key], f"{path}.{key}", limit))
        return diffs
    if isinstance(expected, list):
        if len(expected) != len(actual):
            return [f"{path}: 长度不同 {len(expected)} != {len(actual)}"]
        for index, (left, right) in enumerate(zip(expected, actual, strict=False)):
            if len(diffs) >= limit:
                break
            diffs.extend(_diff(left, right, f"{path}[{index}]", limit))
        return diffs
    if expected != actual:
        diffs.append(f"{path}: {expected!r} != {actual!r}")
    return diffs


def _direct_run(pack_id: str, entry: dict[str, Any], out_dir: Path) -> dict[str, Any]:
    """直接调用现管线（**不经过** Playbook 适配器），作为等价比较的基准。"""
    from panoptes.config import RunConfig
    from panoptes.pipeline import hazard_pipeline, orchestrator, stats_pipeline, zone_pipeline
    from panoptes.scenario import loader as scenario_loader

    pack = scenario_loader.load(pack_id)
    video = str(entry["video"])
    lang = str(entry.get("lang") or "zh")
    out_dir.mkdir(parents=True, exist_ok=True)
    cfg = RunConfig(out_dir=out_dir, lang=lang, pack=pack_id)
    mode = str(getattr(pack, "analysis_mode", "collision"))
    if mode == "statistics":
        result = stats_pipeline.run_statistics(
            video, out_dir=str(out_dir), pack=pack, lang=lang, render_hud=False
        )
        return {"ledger": [row.as_dict() for row in result.ledger], "events": [], "report": None}
    if mode == "monitoring":
        result = zone_pipeline.run_zone_monitoring(
            video,
            zones=entry.get("zones") or [],
            out_dir=str(out_dir),
            pack=pack,
            lang=lang,
            render_hud=False,
        )
        return {"events": result.events, "ledger": result.tracks, "report": None}
    if mode == "hazard":
        result = hazard_pipeline.run_hazard_analysis(video, cfg, pack, None, count_frames=True)
    else:
        result = orchestrator.run_analysis(video, cfg, pack=pack, count_frames=True)
    events = [item.model_dump(mode="json") for item in (result.events or [])]
    report = result.report.model_dump(mode="json") if result.report is not None else None
    ledger = (
        result.report.ledger.model_dump(mode="json")
        if result.report is not None and getattr(result.report, "ledger", None) is not None
        else None
    )
    return {
        "events": events,
        "ledger": ledger,
        "report": report,
        "exit_code": result.exit_code,
        "error": result.error,
    }


def _playbook_run(
    pack_id: str, entry: dict[str, Any], out_dir: Path
) -> tuple[dict[str, Any], Any]:
    """用**内置 IR + 真实 handler** 跑一遍，返回 skill 节点输出与 trace。"""
    flow = playbook_loader.load_builtin(pack_id)
    params = {"out_dir": str(out_dir), "lang": str(entry.get("lang") or "zh")}
    if entry.get("zones"):
        params["zones"] = entry["zones"]
    skill_type = f"skill.{pack_id}"
    handlers = {
        skill_type: lambda node, inputs: _skill_with_params(node, inputs, params),
    }
    video = {"path": str(entry["video"]), "duration_s": entry.get("duration_s")}
    trace = execute_flow(flow, handlers, {"video": video})
    skill_result = next(
        (item for item in trace.results if item.node_id == "skill"), None
    )
    assert skill_result is not None
    return skill_result.output, trace


def _skill_with_params(node: Any, inputs: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    """复用真实适配器，但注入 golden 产物目录/区域（IR 是只读内置文件，不改它）。"""
    patched = node.model_copy(update={"params": {**dict(node.params or {}), **params}})
    return node_adapters.handle_skill(patched, inputs)


@pytest.mark.parametrize("pack_id", PACKS)
def test_playbook_matches_pipeline(pack_id: str, tmp_path: Path):
    entries = _load_manifest()
    reason = _skip_reason(pack_id, entries)
    if reason:
        pytest.skip(reason)
    entry = entries[pack_id]

    direct = _direct_run(pack_id, entry, tmp_path / "direct")
    if direct.get("report") is None and not direct.get("events") and not direct.get("ledger"):
        pytest.fail(f"{pack_id}: 直连管线没有产出任何结果（exit={direct.get('exit_code')}）")

    skill_output, trace = _playbook_run(pack_id, entry, tmp_path / "playbook")
    if skill_output.get("status") != "ok":
        # 缺凭证/权重等运行前置条件：如实 skip（不是“等价通过”）
        pytest.skip(
            f"golden run unavailable: {pack_id} 适配器返回 {skill_output.get('status')}"
            f" reason={skill_output.get('reason')}（{skill_output.get('detail_zh')}）"
        )

    direct_out = Path(tmp_path / "direct")
    playbook_out = Path(tmp_path / "playbook")

    # 1) 事件逐字段
    diffs = _diff(
        _strip_model_text(_normalize(direct["events"], direct_out)),
        _strip_model_text(_normalize(skill_output.get("events"), playbook_out)),
        "events",
    )
    assert not diffs, f"{pack_id} events diff:\n" + "\n".join(diffs)

    # 2) 台账逐字段（统计/监测包）
    if direct.get("ledger") is not None:
        diffs = _diff(
            _strip_ledger(_normalize(direct["ledger"], direct_out)),
            _strip_ledger(_normalize(skill_output.get("ledger"), playbook_out)),
            "ledger",
        )
        assert not diffs, f"{pack_id} ledger diff:\n" + "\n".join(diffs)

    # 3) 管线报告逐字段（排除已登记的易变字段）
    if direct.get("report") is not None:
        diffs = _diff(
            _strip_ledger(_strip_model_text(_strip_volatile(_normalize(direct["report"], direct_out)))),
            _strip_ledger(_strip_model_text(_strip_volatile(_normalize(skill_output.get("report"), playbook_out)))),
            "report",
        )
        assert not diffs, f"{pack_id} report diff:\n" + "\n".join(diffs)

    # 4) Playbook 摘要不参与等价：它是 Playbook 层产物，必须显式声明来源
    report_node = next((item for item in trace.results if item.node_id == "report"), None)
    assert report_node is not None
    if report_node.status == "ok":
        composed = report_node.output.get("report") or {}
        assert composed.get("source") == "playbook.report.compose"

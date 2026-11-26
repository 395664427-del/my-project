"""扫描分析（P0 + L0，零 token）：先给免费结论，再决定要不要花钱。

**为什么单独有这个入口**（宪法 Principle II「免费信号先行」的可执行形态）：

- 它**不读凭证、不发一次模型调用**，却已经能给出一条完整时间轴上的突变分布——
  "哪里变了、哪几个时刻值得花钱看"。这就是 L0 在注意力阶梯上的职责。
- 它是逐帧视图与扫描视图的**零成本数据源**：模型层还在跑（甚至还没决定要不要跑）时，
  界面已经有真实曲线可看，而不是空白等结果。
- 它产出的观影包把未跑的层如实标为 `pending`（`player_package.LayerState`），
  因此"只有免费信号"这件事在界面上是**可见的**，不会被误读成"分析已完成且没有异常"。

统计口径：本命令的耗时/覆盖来自逐帧解码（默认精确计数），时间基准一律 `n_frames/fps`。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

from ..config import RunConfig
from ..media.probe import VideoProbeError
from ..models.profile import AnalysisPlan, VideoProfile
from ..models.signal import FreeSignalResult
from ..scenario import loader as scenario_loader
from ..scenario.schema import ScenarioPack
from . import p0_profile, p1_sweep, player_package as package_mod
from .progress import emit as _progress


@dataclass
class ScanResult:
    out_dir: Path
    profile: VideoProfile | None = None
    plan: AnalysisPlan | None = None
    l0: FreeSignalResult | None = None
    l0_seconds: float = 0.0
    package_path: Path | None = None
    notes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    exit_code: int = 0
    error: str | None = None


def run_scan(
    video_path: str,
    cfg: RunConfig | None = None,
    *,
    pack: ScenarioPack | None = None,
    count_frames: bool = True,
    video_uri: str = "",
) -> ScanResult:
    """跑 P0 素材体检 + L0 免费信号，落盘 `player_package.json`。"""
    from .orchestrator import EXIT_OK, EXIT_UNREADABLE, EXIT_USAGE

    cfg = cfg or RunConfig()
    t_all = time.time()
    notes: list[str] = []
    warnings: list[str] = []
    _progress(cfg, "start", "running", "scan（零 token）")

    try:
        pack = pack or scenario_loader.load(cfg.pack, cfg.scenario_pack_path)
        pack = scenario_loader.apply_overrides(pack, cfg.pack_overrides)
    except Exception as exc:
        _progress(cfg, "end", "failed", str(exc))
        return ScanResult(
            out_dir=Path(cfg.out_dir), exit_code=EXIT_USAGE, error=str(exc)
        )

    _progress(cfg, "P0", "running")
    try:
        profile, plan = p0_profile.build(video_path, cfg, pack, count_frames=count_frames)
    except VideoProbeError as exc:
        _progress(cfg, "P0", "failed", str(exc))
        return ScanResult(
            out_dir=Path(cfg.out_dir), exit_code=EXIT_UNREADABLE, error=str(exc)
        )
    _progress(cfg, "P0", "done", "", plan=plan.model_dump(),
              facts={
                  "width": profile.width, "height": profile.height,
                  "frames": profile.n_frames, "duration_s": round(profile.duration_s, 3),
                  "fps": profile.fps,
                  "window_s": plan.window_s, "stride_s": plan.stride_s,
              })

    notes.append(f"P0 {plan.rationale}")
    if profile.notes:
        warnings.extend(profile.notes)

    _progress(cfg, "L0", "running", "免费信号全量扫描")
    l0, t_l0 = p1_sweep.run_l0(video_path, profile, cfg, pack)
    _progress(cfg, "L0", "done", f"{len(l0.spikes)} 个突变时刻",
              facts={"spikes": len(l0.spikes),
                     "coverage_s": round(l0.coverage_s, 2),
                     "elapsed_s": round(t_l0, 2)})
    notes.append(
        f"L0 免费信号 {t_l0:.2f}s，覆盖 {l0.coverage_s:.1f}s"
        f"（视频 {profile.duration_s:.1f}s 的 "
        f"{100.0 * l0.coverage_s / max(profile.duration_s, 1e-6):.0f}%），"
        f"突变榜 {len(l0.spikes)} 个时刻（零 token）"
    )

    out_dir = Path(cfg.out_dir) / f"{profile.video_id}_{profile.n_frames}"
    out_dir.mkdir(parents=True, exist_ok=True)
    package = package_mod.build(
        profile=profile,
        plan=plan,
        video_uri=video_uri or str(video_path),
        cfg=cfg,
        sweep=p1_sweep.SweepResult(l0=l0, l0_seconds=t_l0),
        scenario_pack=f"{pack.id}@{pack.version}",
        lang=cfg.lang,
        notes=["scan: 仅 P0+L0（零 token）；模型层状态见 layers"],
    )
    path = package_mod.write(out_dir, package)
    notes.append(f"观影包 {path.name}（模型层标 pending——界面必须如实显示「待执行」）")
    notes.append(f"总耗时 {time.time() - t_all:.2f}s")
    _progress(cfg, "end", "done", "scan 完成（零 token）",
              facts={"exit_code": EXIT_OK, "elapsed_s": round(time.time() - t_all, 2),
                     "calls": 0, "events": 0})

    return ScanResult(
        out_dir=out_dir,
        profile=profile,
        plan=plan,
        l0=l0,
        l0_seconds=t_l0,
        package_path=path,
        notes=notes,
        warnings=warnings,
        exit_code=EXIT_OK,
    )

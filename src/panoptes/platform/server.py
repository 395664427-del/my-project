"""平台服务入口：`python -m panoptes.platform serve`。"""

from __future__ import annotations

from .app import VERSION, create_app
from .config import get_settings


def serve(host: str | None = None, port: int | None = None, *, reload: bool = False) -> int:
    import logging
    import os

    import uvicorn

    # 056 LOW：统一应用日志配置——模块 _LOG.info 此前无 handler 被丢弃，INFO 级运维日志不可见。
    # 级别经 PANOPTES_LOG_LEVEL 可配（默认 INFO），生产可设 WARNING 降噪。
    _level = getattr(logging, os.environ.get("PANOPTES_LOG_LEVEL", "INFO").upper(), logging.INFO)
    logging.basicConfig(level=_level,
                        format="%(asctime)s %(levelname)s %(name)s %(message)s")

    settings = get_settings()
    app = create_app(settings)
    boot = app.state.bootstrap
    pol_workers = app.state.runner.pool._max_workers  # 运行参数已在 TaskRunner 里生效

    print(f"▶ Video Arts 平台 v{VERSION}")
    print(f"  控制台: http://{host or settings.host}:{port or settings.port}/web/index.html")
    print(f"  API 文档: http://{host or settings.host}:{port or settings.port}/api/docs")
    print(f"  数据目录: {settings.var_dir}")
    if boot.get("created"):
        print(f"  ✦ 已建立平台管理员：{settings.bootstrap_admin}"
              f"（口令来自 PANOPTES_ADMIN_PASSWORD 或内置默认值；请尽快修改）")
    else:
        print(f"  · 平台管理员已存在：{settings.bootstrap_admin}（未改动口令）")
    if app.state.interrupted:
        print(f"  ⚠️ 启动恢复：把 {app.state.interrupted} 个上次未完成的任务如实标记为失败")
    print(f"  任务执行并发: {pol_workers}（PANOPTES_TASK_CONCURRENCY 可调）")
    print("  Ctrl-C 结束")

    uvicorn.run(app, host=host or settings.host, port=int(port or settings.port), log_level="info")
    return 0

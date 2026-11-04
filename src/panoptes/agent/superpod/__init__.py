"""执行面边界（016）。

允许依赖：`perception/`、`retrieval/`、`llm/`、`evidence/`、`geo/`、`signals/`。
**禁止** import `platform` 的 API/仓储模块：引擎子进程拿不到 DB/S3 凭证，
运行期只写产物；平台在任务收尾时读产物回填索引（`_ENV_PASSTHROUGH` 的边界）。

领域词汇、阈值与提示词不写在这里，一律来自 `scenario/packs/`（宪法 VII / FR-063）。
"""

from __future__ import annotations

__all__ = ["contracts"]

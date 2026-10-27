"""声明式 Recipe（技能）：DAG、预算、检查点、失败策略与版本。

Recipe 不是“把函数串起来”的脚本：它是可检查的数据。执行器只认识 `use` 指向的
已注册处理函数，并强制执行拓扑顺序、预算、重试上限与检查点；未声明的步骤不执行，
未注册的能力不猜测。
"""

from .schema import RecipeSpec, RecipeStep, validate_dag  # noqa: F401

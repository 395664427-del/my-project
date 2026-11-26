"""知识层：带版本的注入物（033 Phase 10 / T101 + T102）。

三件东西，一条边界：

- `units.KnowledgeUnit`：双语正文 + 版本 + 生效范围 + 停用状态 + sha256 正文指纹；
- `registry.KnowledgeRegistry`：内存索引，可选 JSON 持久化（路径由调用方给）；
- `inject.inject()`：确定性排序 + 预算/单条裁剪 + 可声明（`truncated/dropped_ids`）。

一条边界：**只注入提示与策略参数，不参与分发**。本包不 import
`panoptes.agent.core` / `planning` / `intent_rules`，`test_knowledge_injection`
用 AST 断言把这条钉死（宪法 X：新增能力不得改分发；分发指纹由
`scripts/dispatch_fingerprint.py --check` 独立把关）。
"""

from .inject import (
    DECLARATION_FIELDS,
    DEFAULT_MAX_CHARS,
    DEFAULT_PER_UNIT_CHARS,
    LANGS,
    Injection,
    inject,
)
from .registry import KnowledgeRegistry, Registry
from .units import (
    REQUIRED_FIELDS,
    SCOPE_KEYS,
    STATUS_ACTIVE,
    STATUS_DISABLED,
    STATUS_VALUES,
    KnowledgeUnit,
    Scope,
    body_sha256,
    order_units,
    version_key,
)

__all__ = [
    "DECLARATION_FIELDS",
    "DEFAULT_MAX_CHARS",
    "DEFAULT_PER_UNIT_CHARS",
    "Injection",
    "KnowledgeRegistry",
    "KnowledgeUnit",
    "LANGS",
    "REQUIRED_FIELDS",
    "Registry",
    "SCOPE_KEYS",
    "STATUS_ACTIVE",
    "STATUS_DISABLED",
    "STATUS_VALUES",
    "Scope",
    "body_sha256",
    "inject",
    "order_units",
    "version_key",
]

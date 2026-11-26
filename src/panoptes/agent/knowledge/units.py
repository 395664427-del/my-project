"""知识单元（Knowledge Unit）：带版本的注入物（033 T101 / FR-090/091/094）。

知识层在 033 架构里是**三种可扩展路径之一**（工具 / 策略 / 知识，见 design §14.3）。
它的纪律是：只注入**提示与策略参数**，绝不参与分发——所以本包不 import
`panoptes.agent.core` / `panoptes.agent.planning` / `panoptes.agent.intent_rules`，
单测会用 AST 把这条钉死（宪法 X 的"分发模块零改动"）。

一个知识单元必须能回答四个问题，缺一不可：

| 问题 | 字段 |
|---|---|
| 是哪条知识 | `id` |
| 哪一版（产物必须能声明） | `version` |
| 对谁生效 | `scope`（租户 / 场景包 / 媒体类型，`*` = 不限） |
| 还能不能用 | `status`（`active` / `disabled`，停用即回出厂） |

**双语是硬约束**（宪法 IV）：`title_zh/title_en/body_zh/body_en` 任一为空即
`ValueError`，不存在"先单语上线后补翻译"的路径。

`body_sha256` 是**正文指纹**而非签名：它让"同一个版本号被悄悄改了字"暴露出来
（`from_dict` 会校验，注册表拒绝同版本不同正文）。哈希口径固定为：

    sha256(utf-8(json.dumps({"zh": body_zh, "en": body_en},
                            ensure_ascii=False, sort_keys=True,
                            separators=(",", ":"))))

语言标签参与哈希，避免"把中文内容挪到英文槽位"这种改字不被发现。
机器可读口径登记在 `specs/033-agent-capability-system/contracts/knowledge-unit.json`。
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, replace
from typing import Any, Iterable, Mapping

#: 状态枚举（FR-092：停用即回出厂，不删除历史）。
STATUS_ACTIVE = "active"
STATUS_DISABLED = "disabled"
STATUS_VALUES = (STATUS_ACTIVE, STATUS_DISABLED)

#: 生效范围的三个键；`*` 表示该维度不限（FR-090 的"生效范围"）。
SCOPE_KEYS = ("tenant", "pack", "video_type")
WILDCARD = "*"

#: 长度上限（拒绝畸形输入；正文的"注入预算"在 `inject.py`，二者不是一回事）。
ID_MAX = 128
VERSION_MAX = 64
TITLE_MAX = 200
BODY_MAX = 20_000
SOURCE_MAX = 256

#: id / version 允许的字符：可读、可放 JSON、可进文件名（`:` `@` 是既有版本写法）。
ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:@/-]*$")
VERSION_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@+-]*$")
#: 出处：只要求非空（可以是 `pack:xxx` / `manual:ops` / 带日期的修订引用）。
SOURCE_PATTERN = re.compile(r".+", re.S)

#: 契约与 `to_dict()` 共用的字段顺序（`body_sha256` 是派生字段但必须落盘）。
REQUIRED_FIELDS = (
    "id",
    "version",
    "scope",
    "status",
    "title_zh",
    "title_en",
    "body_zh",
    "body_en",
    "source",
    "body_sha256",
)

_VERSION_TOKEN = re.compile(r"\d+|[A-Za-z]+")


def version_key(version: str) -> tuple[tuple[int, int] | tuple[int, str], ...]:
    """版本号的确定性比较键：数字段按数值、字母段按字典序。

    `1.0.10 > 1.0.9`（纯字符串比较会错），`v-gap@1.2` 这类写法也能比。
    只用于**确定性排序与"新版本必须更大"校验**，不是 semver 解析器，
    不做预发布/构建元数据语义。
    """
    return tuple((0, int(token)) if token.isdigit() else (1, token)
                 for token in _VERSION_TOKEN.findall(version))


def _require_text(name: str, value: Any, *, pattern: re.Pattern[str], max_len: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} 必填（非空字符串 / required non-empty string）")
    text = value.strip()
    if len(text) > max_len:
        raise ValueError(f"{name} 超长：{len(text)} > {max_len}")
    if not pattern.fullmatch(text):
        raise ValueError(f"{name} 含非法字符：{value!r}（允许 {pattern.pattern}）")
    return text


def _require_bilingual(name: str, zh: Any, en: Any, *, max_len: int) -> tuple[str, str]:
    """双语字段成对校验：任一侧缺失即拒绝（宪法 IV）。"""
    pair: list[str] = []
    for lang, value in (("zh", zh), ("en", en)):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{name} 缺少{lang}文本 / missing {lang} text")
        text = value.strip()
        if len(text) > max_len:
            raise ValueError(f"{name}_{lang} 超长：{len(text)} > {max_len}")
        pair.append(text)
    return pair[0], pair[1]


def body_sha256(body_zh: str, body_en: str) -> str:
    """正文指纹（见模块文档的固定口径）。"""
    payload = json.dumps(
        {"zh": body_zh, "en": body_en},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Scope:
    """生效范围。未指定的维度默认 `*`（不限）；给定时必须是具体值。

    `matches()` 的语义是"这条知识适不适合这个上下文"：

    - 知识侧 `*` → 总是适配；
    - 上下文侧 `*` → 视为**未知**，不匹配任何限定值（宁可不注入，也不猜）。
    """

    tenant: str = WILDCARD
    pack: str = WILDCARD
    video_type: str = WILDCARD

    def __post_init__(self) -> None:
        for key in SCOPE_KEYS:
            value = getattr(self, key)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"scope.{key} 必填（非空字符串）；不限请写 {WILDCARD!r}")
            if value != value.strip():
                raise ValueError(f"scope.{key} 不得含首尾空白：{value!r}")

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "Scope":
        if not isinstance(data, Mapping):
            raise ValueError("scope 必须是对象 / scope must be an object")
        keys = set(data)
        missing = [key for key in SCOPE_KEYS if key not in keys]
        unknown = sorted(keys - set(SCOPE_KEYS))
        if missing:
            raise ValueError(f"scope 缺键：{', '.join(missing)}（必须同时给 {', '.join(SCOPE_KEYS)}）")
        if unknown:
            raise ValueError(f"scope 含未知键：{', '.join(unknown)}")
        return cls(tenant=data["tenant"], pack=data["pack"], video_type=data["video_type"])

    def to_dict(self) -> dict[str, str]:
        return {key: getattr(self, key) for key in SCOPE_KEYS}

    def matches(self, context: "Scope") -> bool:
        if not isinstance(context, Scope):
            raise ValueError("scope.matches 需要 Scope")
        for key in SCOPE_KEYS:
            mine = getattr(self, key)
            theirs = getattr(context, key)
            if mine != WILDCARD and mine != theirs:
                return False
        return True


@dataclass(frozen=True)
class KnowledgeUnit:
    """一条带版本、带范围、带停用状态的双语知识。

    四段双语文本在构造时 `strip()`（首尾空白不参与指纹），中间内容原样保留。

    直接构造时 `body_sha256` 可省略（`__post_init__` 计算）；从 JSON 装载时
    **必须**给出并由 `from_dict` 校验，指纹不一致即拒绝——这是"版本不可复用"
    的机器保证。
    """

    id: str
    version: str
    scope: Scope
    status: str
    title_zh: str
    title_en: str
    body_zh: str
    body_en: str
    source: str
    body_sha256: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "id", _require_text(
            "id", self.id, pattern=ID_PATTERN, max_len=ID_MAX))
        object.__setattr__(self, "version", _require_text(
            "version", self.version, pattern=VERSION_PATTERN, max_len=VERSION_MAX))
        if not isinstance(self.scope, Scope):
            raise ValueError("scope 必须是 Scope（JSON 装载走 Scope.from_dict）")
        if self.status not in STATUS_VALUES:
            raise ValueError(f"status 必须是 {STATUS_VALUES} 之一，实际 {self.status!r}")
        title_zh, title_en = _require_bilingual(
            "title", self.title_zh, self.title_en, max_len=TITLE_MAX)
        object.__setattr__(self, "title_zh", title_zh)
        object.__setattr__(self, "title_en", title_en)
        body_zh, body_en = _require_bilingual(
            "body", self.body_zh, self.body_en, max_len=BODY_MAX)
        object.__setattr__(self, "body_zh", body_zh)
        object.__setattr__(self, "body_en", body_en)
        object.__setattr__(self, "source", _require_text(
            "source", self.source, pattern=SOURCE_PATTERN, max_len=SOURCE_MAX))

        digest = body_sha256(body_zh, body_en)
        if self.body_sha256:
            if not isinstance(self.body_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", self.body_sha256):
                raise ValueError("body_sha256 必须是 64 位小写十六进制 sha256")
            if self.body_sha256 != digest:
                raise ValueError(
                    f"知识单元 {self.id}@{self.version} 的正文哈希不匹配："
                    f"声明 {self.body_sha256[:12]}… 实际 {digest[:12]}…（正文被改但版本未升）"
                )
        else:
            object.__setattr__(self, "body_sha256", digest)

    # ---- 序列化 -------------------------------------------------------
    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "KnowledgeUnit":
        """严格装载：缺字段、多字段、scope 缺键、哈希不符一律 ValueError。"""
        if not isinstance(data, Mapping):
            raise ValueError("知识单元必须是对象 / knowledge unit must be an object")
        keys = set(data)
        missing = [field for field in REQUIRED_FIELDS if field not in keys]
        unknown = sorted(keys - set(REQUIRED_FIELDS))
        if missing:
            raise ValueError(f"知识单元缺字段：{', '.join(missing)} / missing fields")
        if unknown:
            raise ValueError(f"知识单元含未知字段：{', '.join(unknown)} / unknown fields")
        return cls(
            id=data["id"],
            version=data["version"],
            scope=Scope.from_dict(data["scope"]),
            status=data["status"],
            title_zh=data["title_zh"],
            title_en=data["title_en"],
            body_zh=data["body_zh"],
            body_en=data["body_en"],
            source=data["source"],
            body_sha256=data["body_sha256"],
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "version": self.version,
            "scope": self.scope.to_dict(),
            "status": self.status,
            "title_zh": self.title_zh,
            "title_en": self.title_en,
            "body_zh": self.body_zh,
            "body_en": self.body_en,
            "source": self.source,
            "body_sha256": self.body_sha256,
        }

    # ---- 便捷操作 -----------------------------------------------------
    @property
    def active(self) -> bool:
        return self.status == STATUS_ACTIVE

    def with_status(self, status: str) -> "KnowledgeUnit":
        """返回换状态的新实例（冻结数据类不原地改）。"""
        if status not in STATUS_VALUES:
            raise ValueError(f"status 必须是 {STATUS_VALUES} 之一")
        return replace(self, status=status)

    def matches(self, scope: Scope) -> bool:
        return self.scope.matches(scope)


def order_units(units: Iterable[KnowledgeUnit]) -> tuple[KnowledgeUnit, ...]:
    """注入用的确定性顺序：**版本降序 → id 升序**。

    为什么版本优先：预算不足时要先丢"旧知识"，而不是按调用方传参顺序丢
    （那样回答会随传参顺序变化，不可复现）。同一版本下按 id 升序，保证
    全序、可复现；`inject.py` 与注册表的 `active_units()` 共用本函数。
    """
    ordered = sorted(units, key=lambda unit: unit.id)
    # Python 的 sort 是稳定的：先按 id 升序，再按版本降序，等价于 (版本降序, id 升序)。
    ordered.sort(key=lambda unit: version_key(unit.version), reverse=True)
    return tuple(ordered)

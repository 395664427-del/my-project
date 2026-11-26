"""角色注册表：把 `ROLE_TOOLS` 变成可校验、可枚举的装配清单。

注册表**不执行工具**，只回答三个问题：
1. 这个角色存在吗？
2. 这个工具是否在角色的装配表里？
3. 装配清单长什么样（给 `/api/agent/status` 与审计用）？

执行期的租户/用户收窄与拒绝逻辑在 `policy.py`；两者分开是为了让"能力声明"
可以离线审计，而"调用许可"必须带请求上下文。
"""

from __future__ import annotations

from dataclasses import dataclass

from .specs import ROLE_META, ROLE_TOOLS, TOOL_SPECS, RoleMeta, ToolSpec


class UnknownRole(KeyError):
    """角色未注册。"""


class UnknownTool(KeyError):
    """工具未在 TOOL_SPECS 中声明。"""


class ToolNotAllowed(PermissionError):
    """工具已声明，但不在该角色的装配表里。"""


@dataclass(frozen=True)
class RoleBinding:
    role: RoleMeta
    tools: tuple[ToolSpec, ...]

    def as_dict(self) -> dict:
        return {
            "role": self.role.id,
            "name_zh": self.role.name_zh,
            "name_en": self.role.name_en,
            "responsibility_zh": self.role.responsibility_zh,
            "responsibility_en": self.role.responsibility_en,
            "status": self.role.status,
            "model_tier": self.role.model_tier,
            "tools": [t.as_dict() for t in self.tools],
        }


class RoleRegistry:
    """启动时自检，运行期只做查表。"""

    def __init__(self) -> None:
        problems: list[str] = []
        for role, names in ROLE_TOOLS.items():
            if role not in ROLE_META:
                problems.append(f"role {role!r} has tools but no metadata")
            for name in names:
                if name not in TOOL_SPECS:
                    problems.append(f"role {role!r} references undeclared tool {name!r}")
        for name, spec in TOOL_SPECS.items():
            if name != spec.name:
                problems.append(f"tool key {name!r} != spec.name {spec.name!r}")
            if not spec.description.strip():
                problems.append(f"tool {name!r} has no description")
            if not spec.boundary.strip():
                problems.append(f"tool {name!r} has no boundary statement")
            if spec.cost not in ("zero_token", "model"):
                problems.append(f"tool {name!r} has invalid cost {spec.cost!r}")
        if problems:
            raise ValueError("invalid harness tool catalogue: " + "; ".join(problems))
        self._roles = {
            role: RoleBinding(role=ROLE_META[role],
                              tools=tuple(TOOL_SPECS[n] for n in names))
            for role, names in ROLE_TOOLS.items()
        }

    def roles(self) -> tuple[str, ...]:
        return tuple(self._roles)

    def binding(self, role: str) -> RoleBinding:
        try:
            return self._roles[role]
        except KeyError as exc:
            raise UnknownRole(role) from exc

    def spec(self, name: str) -> ToolSpec:
        try:
            return TOOL_SPECS[name]
        except KeyError as exc:
            raise UnknownTool(name) from exc

    def allows(self, role: str, name: str) -> bool:
        return name in ROLE_TOOLS.get(role, ())

    def require(self, role: str, name: str) -> ToolSpec:
        """角色存在 + 工具已声明 + 在装配表内；任一不满足即拒绝。"""
        self.binding(role)
        spec = self.spec(name)
        if not self.allows(role, name):
            raise ToolNotAllowed(f"role {role!r} may not call {name!r}")
        return spec

    def snapshot(self) -> dict:
        return {
            "roles": [b.as_dict() for b in self._roles.values()],
            "tools": [t.as_dict() for t in TOOL_SPECS.values()],
        }

    def tool_names(self, role: str) -> list[str]:
        return [t.name for t in self.binding(role).tools]


#: 进程级注册表：目录是静态的，启动时校验一次即可。
REGISTRY = RoleRegistry()

"""提示词版本注册表（宪法 Principle VI：提示词必须版本化且报告引用版本号）。

设计约束：
- 提示词以 `名称@版本` 引用，**运行时不内联字符串**；
- 模板必须**领域无关**，领域名词经 `{domain_terms}` 注入位进入——这是宪法
  Principle VII 的反例自检条目："V-gap 的正确形态是间距变化型提示词模板 + 领域名词注入，
  而非 accident 专用提示词"；
- 每次调用的实际版本号进入 `RunStats.prompt_versions_used` 与报告的参数与成本章节。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PromptTemplate:
    """一个版本的提示词模板。"""

    name: str
    version: str
    purpose: str
    body: str
    structured: bool = True
    """是否要求结构化 JSON 输出（FR-042）。"""

    tier: str = "verdict"
    """输出分档（VSS 的 OSL 分档思想，2026-11-04）。

    - `gate`：闸门/初筛，只给一个判定（尽量一个 token），不写解释。成本与延迟最优，
      但结论不可直接引用。
    - `verdict`：结构化裁决，带判据/证据字段，可进报告与审计。
    - `narrative`：叙事档，要求把一段过程读完整（如 P3 连续性校验），输出较长。

    分档决定成本结构：**不要把闸门和复核写成同一种输出形态**，否则每窗都要付
    解释性 token 的钱，而且慢。分档由 `tests/unit/prompts/test_tiers.py` 检查。
    """

    @property
    def qualified(self) -> str:
        """带版本的引用名，如 `v-gap@1.0`。"""
        return f"{self.name}@{self.version}"

    def render(
        self,
        *,
        duration: float = 0.0,
        domain_terms: str = "",
        concern: str = "",
        measurement_summary: str = "",
        prior_verdict: str = "",
        fps: float = 0.0,
        **extra: str,
    ) -> str:
        """渲染模板。占位符缺失时保留原文（便于发现未注入的位）。

        `extra` 让新提示词（如 v-hazard）注入候选摘要/允许类型，而不必为每个
        场景给 registry 增加具名参数；占位符统一写成 `{key}`。
        """
        text = self.body
        repl = {
            "{duration}": f"{duration:.0f}",
            "{fps}": f"{fps:g}",
            "{domain_terms}": domain_terms or "（未指定，按画面中显著目标理解）",
            "{concern}": concern or "（未指定，按通用异常理解）",
            "{measurement_summary}": measurement_summary or "（无测量摘要）",
            "{prior_verdict}": prior_verdict or "（无此前结论）",
        }
        for key, value in extra.items():
            repl[f"{{{key}}}"] = value
        for key, value in repl.items():
            text = text.replace(key, value)
        return text


class PromptRegistry:
    """提示词注册表：按名称取最新版，或按 `名称@版本` 精确取。"""

    def __init__(self) -> None:
        self._by_name: dict[str, dict[str, PromptTemplate]] = {}
        self._used: set[str] = set()

    def register(self, template: PromptTemplate) -> PromptTemplate:
        self._by_name.setdefault(template.name, {})[template.version] = template
        return template

    def get(self, name: str, version: str | None = None) -> PromptTemplate:
        versions = self._by_name.get(name)
        if not versions:
            raise KeyError(f"提示词不存在：{name}")
        if version is None:
            version = sorted(versions)[-1]
        if version not in versions:
            raise KeyError(f"提示词 {name} 无版本 {version}；已有：{sorted(versions)}")
        tpl = versions[version]
        self._used.add(tpl.qualified)
        return tpl

    @property
    def used_versions(self) -> list[str]:
        """本次运行实际用过的版本号（进报告）。"""
        return sorted(self._used)

    def available(self) -> dict[str, list[str]]:
        return {name: sorted(v) for name, v in self._by_name.items()}


def build_default_registry() -> PromptRegistry:
    """装配全部内置提示词版本。"""
    from .versions import v_adjudicate, v_gap, v_hazard, v_sweep, v_track, v_verify

    reg = PromptRegistry()
    for mod in (v_sweep, v_gap, v_track, v_verify, v_hazard, v_adjudicate):
        reg.register(mod.TEMPLATE)
    return reg

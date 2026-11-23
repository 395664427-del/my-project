# Requirements Quality Checklist: 054 勘查精准度、提速、零空转与 30 分钟+ 长视频可扩展性修复

**Purpose**: 评审 `054` 规格、计划与任务清单在移交其他编码/测试模型实施前的完备性、清晰度与宪法合规性。  
**Created**: 2026-11-22  
**Feature**: [spec.md](../spec.md) · [plan.md](../plan.md) · [tasks.md](../tasks.md) · [quickstart.md](../quickstart.md)

**Review Ownership**: 本清单由规格评审者/用户维护；`[x]` 仅表示对应需求质量条目已审定清晰，不代表代码实现已完成。

---

## 1. 范围、红线与宪法一致性

- [ ] CHK001 规格是否明确锁定“**Token 严禁设置硬熔断上限**”（`HarnessBudget.max_input_tokens == 0`、`BudgetLedger.limits.input_tokens is None`）且配有自动化不变量任务（T003 / FR-008）？
- [ ] CHK002 规格与计划是否严格遵守宪法 X（唯一执行循环）：禁止改动 `core.py:handle_turn` 与 `loop/dispatch.py`，且 US5 分片粗筛以标准只读工具接入而非新增第二执行器？
- [ ] CHK003 规格是否已在 `specs/_registry/README.md` 完成 `054` 编号登记与零迁移槽声明（复用 `V30/V31`，不侵占 `V32/V33`）？
- [ ] CHK004 计划是否明确区分 `033` 绝对冻结符号与 `043` 可评审受指纹符号，并给出 `architecture-baseline.json` 更新流程？
- [ ] CHK005 所有新增用户可见错误/状态/压缩声明是否要求 `zh`/`en` 双语完备并通过 `scripts/check_i18n.py`（宪法 IV）？

## 2. 需求完备性与可测试性（D1–D8 全覆盖）

- [ ] CHK006 D1（29×–58× 预算耗尽死循环）是否有明确终止机制与 `额外空转轮数 == 0` 的可判定验收标准（FR-001, SC-001）？
- [ ] CHK007 D2/D3（VWM 90 字套话截断、`win=na`、`[NEG]` 假阴性错标、`WorkingSet.compression` 脱节）是否均落到精确函数锚点与 TDD 回归用例（FR-002–FR-004, SC-002）？
- [ ] CHK008 D4（`coverage_cube` 帧时间戳 3 倍冗余与 Phase-B 52–93s 序列化锁）是否同时覆盖单版本 `< 300 KB` 指标与旧版 `WorkingSet` 快照向后兼容读取（FR-005, SC-003）？
- [ ] CHK009 D5（>45s `detail="high"` 静默降清与 `zoom` 坐标系拒签 23/93）是否在保持宪法 `<= 7 MB` 载荷红线与越界 fail-closed 边界的前提下给出确定解（FR-006–FR-007, SC-004）？
- [ ] CHK010 D6（KV Cache 静态前缀、43 工具裁剪、移除重复 `dossier_view`、重入防倒灌、`consumed/used` 错位、`unknown_balance` 误杀）是否全部具备离线确定性验证指标（FR-009–FR-013, SC-005–SC-006）？
- [ ] CHK011 D7（串行裁判黑洞 51–142s、`24 // N` 帧饥饿、诚实模糊局限被误罚、裁判成本账外黑户）是否兼顾提速、确定性归并、不放松单模型诚实披露与统一 `BudgetLedger` 入账（FR-014–FR-017, SC-006–SC-007）？
- [ ] CHK012 D8（30–60 分钟+ `long_30m` 分桶、分时段局部 L0、顺序接触表抽帧、长片门禁与提示词去冲突、分片并发粗筛工具）是否避免硬编码领域规则并兼容后续 `047`/`048` 演进（FR-018–FR-022, SC-008）？

## 3. 移交可执行性（面向其他编码/测试模型）

- [ ] CHK013 `tasks.md` 中每条任务是否包含精确文件路径、前置依赖、`[P]` 并发标记与先红后绿 TDD 顺序？
- [ ] CHK014 `quickstart.md` 是否提供可直接复制执行的命令、全量硬门禁列表与 2026-11-21/22 真实网关基线对照表（且显式标注无独立 GT 为 `provisional`）？
- [ ] CHK015 全套文档中是否零密钥/零 `.env` 泄漏，且所有代码符号/行号与 DB 实证数字均可追溯核验？

---

## Notes

- 标记 `[x]` 仅代表该项规格质量审查通过；代码实施状态请以 `tasks.md` 复选框与 `validation.md` 实测证据为准。
- 实施模型执行期间不得私自勾选本清单未审定条目，亦不得为求测试通过而弱化宪法 V/VI/X/XI/XII 红线。

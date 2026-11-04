# Playbook 评测记录（030）

本目录只放**可复核的评测记录**，不放宣传材料。规矩只有三条：

1. **没跑就写「未跑」**：任何数字必须有对应的 run / eval_id / 复现命令；
   凭印象、凭 fixture、凭"应该差不多"的数字一律不写。
2. **fixture 与真实视频分开**：fixture/合成样本的结果不能写成召回率/准确率结论。
3. **无效要写无效**：没有人工 GT 的评测，结论只能写"未验证（无 GT）"，
   不得把 `unverified=0` 之外的东西说成已验证。

## 文件

| 文件 | 内容 | 当前状态 |
|---|---|---|
| [golden-2026-11.md](./golden-2026-11.md) | 6 个内置包 golden 视频：现管线 vs Playbook 逐字段 diff（SC-001） | **未跑**，表格待填 |
| [synthesis-eval-2026-11.md](./synthesis-eval-2026-11.md) | SOP lint / 合成 / dry-run / agent 遵守率（SC-004/005/011/012） | **未跑**，指标待填 |
| [eval-template.md](./eval-template.md) | 新评测记录模板（复制后改名） | 模板 |

## 证据从哪来

- Playbook 版本与 `semantic_hash`：`GET /api/playbooks/{flow_id}/versions`
- 运行 pin 信息：`recipe_runs` 的 `flow_id / flow_version / ir_hash / claim_ceiling / face`
- 数据集评测：`playbook_eval_runs` / `playbook_eval_samples`（`unverified` 必须如实保留）
- 审计：`playbook_audit`（发布/回滚/高风险确认）

> 本目录当前**没有**任何实测结论；下方文件里的「待填」不是"跑过但没记录"，
> 而是"确实还没跑"。在 golden 与 synthesis 两份记录补齐之前，不得对外声称
> 「6 个包已由 Playbook 执行」或「SC-001/SC-012 已通过」。

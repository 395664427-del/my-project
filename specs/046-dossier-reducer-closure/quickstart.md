# Quickstart & Verification Guide: `046-dossier-reducer-closure`

## 1. 环境准备（零凭证泄露）

```bash
export PATH="/opt/homebrew/bin:$PATH" PYTHONPATH=src:. NO_PROXY=127.0.0.1,localhost PANOPTES_PLAYBOOK_GOLDEN_RUN=0
```

## 2. SpecKit 门禁与基线检查

```bash
bash .specify/scripts/bash/check-prerequisites.sh --json --require-tasks --include-tasks
ruff check src tests
./scripts/check-secrets.sh
.venv/bin/python scripts/check_i18n.py --check
.venv/bin/python scripts/dispatch_fingerprint.py --check
.venv/bin/python scripts/check_session_architecture.py --check --tree WORKTREE
```

## 3. 按故事/阶段运行的验收测试命令

- **Phase A (US1 + US2：在线工具注册、ReID 实裁、覆盖真相、案卷身份与 `dossier_view`)**:
  ```bash
  .venv/bin/pytest -q \
    tests/unit/session/test_online_tool_wiring_and_coverage.py \
    tests/unit/session/test_dossier_identity_and_view.py \
    tests/unit/session/test_real_model_tool_contract.py \
    tests/integration/test_session_single_loop.py
  ```
- **Phase B (US3：确定性 Reducer、`EntityRegistry T186`、轻量句柄、反事实四门)**:
  ```bash
  .venv/bin/pytest -q \
    tests/unit/session/test_working_set_reducer.py \
    tests/unit/session/test_target_handles.py \
    tests/integration/test_counterfactual_dynamic_workflow.py
  .venv/bin/python scripts/check_session_architecture.py --wiring-only --tree WORKTREE
  ```
- **Phase C (US4：环内 `propose_claim`、去偏复核、`EvidenceUnit` 记忆门槛与 `042` 对照脚手架)**:
  ```bash
  .venv/bin/pytest -q \
    tests/unit/session/test_claim_proposal.py \
    tests/unit/session/test_verification_debias_and_memory_gate.py \
    tests/integration/test_eval_anchor_runner.py
  # 在配置有效模型网关与 MINERVA 素材后实跑 12 题四臂对照：
  # .venv/bin/python scripts/eval_anchor.py run --dataset minerva --limit 12 --arms agent,single_frame,uniform,dense
  ```
- **Phase D (US5 + US6：多机位 `SubagentRail` 协同、长时增量 Trace 压测、跨领域回归)**:
  ```bash
  .venv/bin/pytest -q \
    tests/integration/test_multisource_subagent_coordination.py \
    tests/unit/session/test_incremental_trace_scaling.py
  ```

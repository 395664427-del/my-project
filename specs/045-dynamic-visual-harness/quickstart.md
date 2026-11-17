# Quickstart: 045 Dynamic Visual Harness（开发与验证指引）

## 1. 架构定位速览

- **核心 Spec**: [`specs/045-dynamic-visual-harness/spec.md`](file:///Users/jameswang/Desktop/AIVideoPlatform/specs/045-dynamic-visual-harness/spec.md)
- **实施计划**: [`specs/045-dynamic-visual-harness/plan.md`](file:///Users/jameswang/Desktop/AIVideoPlatform/specs/045-dynamic-visual-harness/plan.md)
- **调研结论**: [`specs/045-dynamic-visual-harness/research.md`](file:///Users/jameswang/Desktop/AIVideoPlatform/specs/045-dynamic-visual-harness/research.md)
- **数据模型与 V32 条款**: [`specs/045-dynamic-visual-harness/data-model.md`](file:///Users/jameswang/Desktop/AIVideoPlatform/specs/045-dynamic-visual-harness/data-model.md)
- **JSON Schema 契约**:
  - [`contracts/wing-a-primitives.schema.json`](file:///Users/jameswang/Desktop/AIVideoPlatform/specs/045-dynamic-visual-harness/contracts/wing-a-primitives.schema.json)
  - [`contracts/wing-b-rails.schema.json`](file:///Users/jameswang/Desktop/AIVideoPlatform/specs/045-dynamic-visual-harness/contracts/wing-b-rails.schema.json)

## 2. 开发前置门禁（任何实现 PR 必跑）

```bash
export PATH="/opt/homebrew/bin:$PATH"
ruff check src tests
./scripts/check-secrets.sh
.venv/bin/python scripts/check_i18n.py --check
.venv/bin/python scripts/check_session_architecture.py --check --tree WORKTREE
.venv/bin/python scripts/dispatch_fingerprint.py --check
NO_PROXY=127.0.0.1,localhost PANOPTES_PLAYBOOK_GOLDEN_RUN=0 .venv/bin/pytest tests/unit tests/contract -q
```

> **架构红线提醒**：若新任务需修改 [`src/panoptes/agent/agent_runtime.py`](file:///Users/jameswang/Desktop/AIVideoPlatform/src/panoptes/agent/agent_runtime.py)（含 `_make_tools`）、[`src/panoptes/agent/core.py`](file:///Users/jameswang/Desktop/AIVideoPlatform/src/panoptes/agent/core.py) 或 `HarnessRuntime` 关键入口，须先显式评审并更新 [`specs/043-unified-investigation-session/contracts/architecture-baseline.json`](file:///Users/jameswang/Desktop/AIVideoPlatform/specs/043-unified-investigation-session/contracts/architecture-baseline.json)，保证 `--tree HEAD` 与 `--tree WORKTREE` 双通。

## 3. 契约 Schema 本地自检

```bash
.venv/bin/python - <<'PY'
import json
from pathlib import Path
from jsonschema import Draft202012Validator

for p in Path("specs/045-dynamic-visual-harness/contracts").glob("*.schema.json"):
    schema = json.loads(p.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    print("OK schema:", p)
PY
```

## 4. 下一步

执行 `/speckit-tasks` 为 `specs/045-dynamic-visual-harness` 拆解 `tasks.md` 并按 **Phase 1（Wing A 开放原语）→ Phase 2（Wing B Rails + Visual Working Memory）→ Phase 3（集成与三臂消融评测）** 落地。
